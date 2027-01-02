"""ConversionWorker: QThread that runs the OCR → Markdown → EPUB pipeline."""

import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import QWidget

from pdfs_to_epub.epub_jobs import (
    EPUB_BUILD_CONCURRENCY,
    EpubJobTracker,
    launch_epub_job,
    retry_failed_epubs,
    run_completion_hook,
    wait_with_progress,
)
from pdfs_to_epub.metadata import inject_metadata_for
from pdfs_to_epub.pipeline import cover_for

# Roadmap 136: the bound on concurrent EPUB builds during a run — the size
# of the handoff semaphore (EPUB_BUILD_CONCURRENCY, imported from the shared
# epub_jobs module — the canonical home; the CLI's --epub-inline mode —
# roadmap 150 — uses the same bound). The EPUB build (CPU-bound pandoc)
# overlaps the remaining books' OCR (GPU-bound) via the worker-side handoff;
# this bound keeps completed books from piling up concurrent builds. Small
# and fixed: a settings key would add surface without a measured need.


class ConversionWorker(QThread):
    # Signals emitted to the UI thread (cross-thread safe via Qt).
    # Each signal carries exactly what the UI needs to update its labels/lists.
    log = Signal(str)
    file_started = Signal(str, int)      # absolute path, index
    file_done = Signal(str, bool, float, int) # absolute path, success, elapsed seconds, done count
    file_progress = Signal(str, float)   # absolute path, progress fraction 0..1
    failed = Signal(str, str)            # absolute path, reason
    markdown_created = Signal(str)       # absolute path of generated .md
    overall_progress = Signal(int, int)  # done, total
    # Roadmap 145: the live completion count — a worker finished its book
    # (any outcome) mid-run; the app refreshes the jobs>1 ETA from it
    # (the drain-driven signals keep their dispatch-order semantics).
    completion_tick = Signal(int)
    finished = Signal(int, int, int)     # converted, skipped, failed
    epub_outcome = Signal(str, bool)     # absolute path, success

    def __init__(self, pdfs: list[Path], output_dir: Path, settings: dict, parent: QWidget | None = None,
                 dry_run: bool = False, lm_correct: bool = False,
                 context: dict | None = None) -> None:
        super().__init__(parent)
        self.pdfs = pdfs               # resolved PDF list to process
        self.output_dir = output_dir   # resolved output root for md/epub placement
        self.settings = settings       # snapshot of user settings used for the run
        self.dry_run = dry_run         # item 42: plan-only pass — emit the plan lines, convert nothing
        self.lm_correct = lm_correct   # roadmap 62: run the LM post-correction stage after the EPUB stage
        # Pre-resolved run context (resolve_context output). The production
        # path (gui/app.py) passes it so the worker uses the backend/cores the
        # context already resolved instead of re-deriving them (cohesion pass
        # step 12 / D5). None for hermetic/test callers — the worker derives.
        self._context = context
        self._cancel = threading.Event()  # set by cancel(); checked between files and in _wait_for_epub_jobs
        self._pause = threading.Event()   # set by pause(); polled between files (wait 0.1s)
        self._epub_jobs = EpubJobTracker()  # tracks background pandoc subprocesses so they can be waited/killed
        # Why a run produced 0/0/0 — set when the discovery filters (page band
        # / file-size cap) empty the picked list, so the status bar can name
        # the reason instead of the bare zero counts (2026-12-31).
        self.no_work_reason = ""

    def _source_dir(self):
        """Common ancestor of all dragged PDFs — the source root for the preserved layout."""
        # Imported lazily: keeps module import cheap and avoids import cycles.
        from pdfs_to_epub.pipeline import common_ancestor
        return common_ancestor(self.pdfs)

    def _rel_parent(self, pdf):
        """Source-relative parent of the PDF, or None if not under the source root."""
        # Relative_to raises ValueError when the PDF is outside the source root;
        # that case falls back to flat placement (see _md_path_for/_epub_path_for).
        try:
            return Path(pdf).resolve().relative_to(self._source_dir()).parent
        except ValueError:
            return None

    def _preserve_folders(self) -> bool:
        """Whether source-relative subfolder layout is preserved."""
        return bool(self.settings.get("preserve_folders", True))

    def _md_path_for(self, pdf):
        """Markdown path for a PDF.

        preserve_folders=True (default): source-relative subfolder layout when
        the PDF is under the source root (same-stem PDFs in different subfolders
        never collide); falls back to flat <output>/<stem>/ for lone PDFs.
        preserve_folders=False: always flat <output>/<stem>/<stem>.md.
        """
        from pdfs_to_epub.pipeline import md_path_for
        rel = self._rel_parent(pdf)
        if not self._preserve_folders():
            return md_path_for(self.output_dir, Path(pdf).parent, Path(pdf).resolve(), False)
        if rel is not None:
            # PDF lives under the source root: keep the source-relative subfolder
            # so same-stem PDFs in different subfolders never collide.
            return md_path_for(self.output_dir, self._source_dir(), Path(pdf).resolve())
        # Lone PDF (or outside source root): fall back to <output>/<stem>/.
        return md_path_for(self.output_dir, Path(pdf).parent, Path(pdf).resolve())

    def _ocr_out_dir(self, pdf):
        """Directory passed to the OCR stage — matches the md layout: preserved
        subfolder (or the common-ancestor-relative path) or flat root."""
        if not self._preserve_folders():
            # Flat layout: OCR runs into the output root (matches md layout).
            return self.output_dir
        rel = self._rel_parent(pdf)
        if rel is not None:
            # Preserve the source-relative subfolder under the output root.
            return self.output_dir / rel
        # Lone PDF: flat output root (matches the md fallback layout).
        return self.output_dir

    def cancel(self) -> None:
        """Signal the worker to stop; takes effect between files and when waiting on EPUB jobs.

        Also SIGKILLs the in-flight OCR subprocess (if any) so a cancel mid-OCR
        doesn't wait out the 1-hour OCR cap.
        """
        self._cancel.set()
        self.kill_ocr()

    def kill_ocr(self) -> None:
        """SIGKILL the in-flight OCR subprocess (best-effort)."""
        try:
            from pdfs_to_epub.surya_worker import kill_current_ocr
            kill_current_ocr()
        except Exception:
            pass

    def pause(self) -> None:
        """Ask the worker to pause between files (non-blocking, checked in the main loop)."""
        self._pause.set()

    def resume(self) -> None:
        """Clear the pause flag so the worker can continue."""
        self._pause.clear()

    def is_paused(self) -> bool:
        """True while paused — polled by the Convert button to show Resume vs. Pause."""
        return self._pause.is_set()

    def run(self) -> None:
        """Run the conversion pipeline using the shared pdfs_to_epub.pipeline module."""
        from pdfs_to_epub.hardware import detect_cpu_cores
        from pdfs_to_epub.ocr import get_backend, resolve_backend_name
        from pdfs_to_epub.pipeline import run_single_pdf
        from pdfs_to_epub.progress import (
            epub_rebuild_due,
            fresh_deliverables,
            init_resume,
            load_abandon_caps,
            map_get,
            record_abandonment,
            rel_key,
            resume_existence,
            set_epub_done,
            set_status,
        )
        from pdfs_to_epub.server_health import (
            ServerUnhealthy,  # roadmap 98: the server health guard
        )
        from pdfs_to_epub.walltime_policy import (  # roadmap 89: the wall-time cap
            DEFAULT_MAX_HOURS,
            WallTimeAbandoned,
            abandon_retry_due,
        )

        if self._context is not None:
            # Production path: gui/app.py resolved the full context via
            # resolve_context — use it wholesale instead of re-deriving
            # (cohesion pass step 12 / D5). backend_name normalises a falsy
            # ocr_backend to "surya" (the owner's rule) instead of passing it
            # through raw.
            backend_name = self._context["backend_name"]
            backend = self._context["backend"]
            cpu_cores = self._context["cores"]
        else:
            # Hermetic/test callers construct without a context — derive as before.
            backend = get_backend(resolve_backend_name(self.settings))  # OCR engine for this run
            backend_name = self.settings.get("ocr_backend", "surya")
            cpu_cores = detect_cpu_cores()  # used for OCR parallelism

        pdfs = [p.resolve() for p in self.pdfs]
        src_dir = self._source_dir()
        # Discovery-refiner bookkeeping (2026-12-31): the pre-filter count and
        # the list of filters that ran — drives the empty-result reason the
        # status bar surfaces (the log console is hidden by default).
        n_queued = len(pdfs)
        ran_filters: list[str] = []
        # Roadmap 96: the GUI mirrors the CLI's discovery refiners — the
        # page-count band (item 90) and the file-size cap (item 91) restrict
        # the picked list before dispatch, through the same pure filters and
        # the item-70 count cache. Bounds come from the settings keys
        # (None = that side off; max_size "auto" resolves the hardware-
        # calibrated ceiling). Undecidable counts and unreadable sizes ride
        # through (the never-a-hard-gate convention); the band/cap steer
        # discovery only — resume state is unchanged.
        min_pages = self.settings.get("min_pages")
        max_pages = self.settings.get("max_pages")
        if min_pages is not None or max_pages is not None:
            from pdfs_to_epub.paths import filter_pdfs_by_page_count
            from pdfs_to_epub.progress import page_counts_for
            before = len(pdfs)
            counts = page_counts_for(self.output_dir, src_dir, pdfs)
            pdfs = filter_pdfs_by_page_count(pdfs, counts, min_pages, max_pages)
            bounds = []
            if min_pages is not None:
                bounds.append(f">= {min_pages}")
            if max_pages is not None:
                bounds.append(f"<= {max_pages}")
            self.log.emit(f"Page-count band ({' and '.join(bounds)} pages): "
                          f"{len(pdfs)}/{before} PDF(s) selected.")
            ran_filters.append(f"page-count band ({' and '.join(bounds)} pages)")
        max_size = self.settings.get("max_size")
        if max_size is not None:
            from pdfs_to_epub.hardware import max_size_default_mb
            from pdfs_to_epub.paths import filter_pdfs_by_size
            cap_mb = max_size_default_mb() if max_size == "auto" else max_size
            if cap_mb > 0:
                before = len(pdfs)
                pdfs = filter_pdfs_by_size(pdfs, cap_mb * 1024 * 1024)
                origin = "auto" if max_size == "auto" else "fixed"
                self.log.emit(f"File-size cap (<= {cap_mb} MB, {origin}): "
                              f"{len(pdfs)}/{before} PDF(s) selected.")
                ran_filters.append(f"file-size cap (<= {cap_mb} MB, {origin})")
        # Roadmap 96: the per-book wall-time cap is a settings key (default
        # DEFAULT_MAX_HOURS — the always-on CLI cap); 0 disables it. The
        # settings loader validates the range; coerce defensively so a raw
        # dict cannot break the cap math.
        raw_cap = self.settings.get("max_hours")
        max_hours = DEFAULT_MAX_HOURS if raw_cap is None else float(raw_cap)
        if max_hours < 0:
            max_hours = DEFAULT_MAX_HOURS
        # Counters used for the final summary emitted to the UI
        total = len(pdfs)
        converted = skipped = failed = 0
        # Benchmark bookkeeping (item 26, opt-in `benchmark` setting) —
        # durations keyed by relative path (the CLI's rel_path convention),
        # failures mirroring the CLI's failures list; t_start is the wall-time origin.
        t_start = time.time()
        durations: dict[str, float] = {}
        failures: list[dict] = []

        if not pdfs:
            # Nothing to do — emit an empty summary so the UI resets cleanly
            self.log.emit("No PDFs to convert.")
            # Name the filters that emptied the list (2026-12-31): _on_finished
            # surfaces this in the status bar so an all-filtered run explains
            # itself without opening the hidden log console.
            self.no_work_reason = (
                f"0 of {n_queued} PDF(s) matched — {'; '.join(ran_filters)}"
                if ran_filters else "No PDFs to convert.")
            self.finished.emit(0, 0, 0)
            return

        # Energy sampling (item 43) — wraps the conversion loop like the
        # CLI's --benchmark window; the history row below carries the
        # measurement. Same gate as the row write (benchmark setting on,
        # not a dry run) — the GUI has no window pause, so no inactive
        # time to subtract.
        _power_sampler = None
        if self.settings.get("benchmark") and not self.dry_run:
            from pdfs_to_epub.power import PowerSampler
            _power_sampler = PowerSampler()
            _power_sampler.start()
        # The surya backend ignores the `lang` setting; warn so the user knows
        if backend_name == "surya" and (self.settings.get("lang", "en") or "en") != "en":
            self.log.emit("WARNING: surya backend ignores the `lang` setting — the EPUB tag reflects it, but OCR runs backend-detected.")
        pending_done: list[tuple[str, Path]] = []  # (key, epub_file) pairs waiting on background EPUB builds
        # Resume support: load prior progress (src_dir resolved above for the
        # roadmap 96 discovery filters); a corrupt file is treated as empty.
        # Shared resume init (same sequence the CLI runs): prune stale
        # failures, reconcile done-marks, load epub_done + corrupt flag.
        resume = init_resume(self.output_dir, src_dir, self._preserve_folders())
        progress, stale = resume["progress"], resume["stale"]
        epub_done = resume["epub_done"]
        # Roadmap 89: the per-key abandonment cap hours (the same read point as
        # the progress/epub_done maps) so the resume loop can defer books
        # abandoned at or above the current cap. Roadmap 96: the current cap
        # comes from the `max_hours` settings key (resolved above — default
        # DEFAULT_MAX_HOURS, 0 disables).
        abandon_caps = load_abandon_caps(self.output_dir)
        if resume["corrupt"]:
            self.log.emit("WARNING: .progress.json is corrupt — treating all PDFs as untracked.")
        else:
            for k in stale:
                self.log.emit(f"WARNING: done-marked {Path(k).name} has missing deliverables — treating as untracked")
        self.log.emit(f"Processing {total} PDF(s) with parallel workers: {self.settings['parallel']}")
        # Roadmap 118: GUI cross-PDF parallelism — the queue dispatches
        # through the CLI's semaphore pattern (run_state: bounded dispatch,
        # dispatch-order-preserving, serial drain). The bound is the `jobs`
        # settings key (serial default 1 = CLI parity); the worker settings
        # snapshot may lack the key (hermetic/test callers), so it is read
        # with a default. Pause stops dispatch — books already in flight
        # finish first (the between-files contract at the dispatch level);
        # cancel breaks to the drain at the dispatch boundary (the CLI's B83
        # spirit — in-flight workers are joined and their results handled).
        jobs = max(1, int(self.settings.get("jobs", 1)))
        if jobs > 1:
            # Roadmap 118: surface the active pool size — the line above
            # reports intra-book OCR workers only.
            self.log.emit(f"  Cross-PDF parallelism: {jobs} books concurrently")
        # Roadmap 140: soft oversubscription guidance — the product of the
        # two knobs (jobs × parallel) is the real GPU pressure (concurrent
        # OCR streams); beyond the hardware's tier budget, per-book durations
        # stretch (the roadmap-119 A/B). Surfaced, never clamped. The probe
        # values follow the worker's existing context-vs-derivation pattern
        # (cpu_cores above): the resolved context when present, the local
        # probes for hermetic callers.
        from pdfs_to_epub.hardware import detect_ram_mb, detect_vram_mb, oversubscription_warning
        if self._context is not None:
            _vram = int(self._context["vram_mb"])
            _ram = int(self._context["ram_mb"])
        else:
            _vram = detect_vram_mb()
            _ram = detect_ram_mb()
        _ow = oversubscription_warning(jobs, int(self.settings["parallel"]),
                                       _vram, cpu_cores, _ram)
        if _ow:
            self.log.emit(_ow)
        # Roadmap 148: per-machine jobs recommendation — the machine's own
        # measured best variant from its benchmark history (the same history
        # the worker's benchmark mirror writes: shared resolve order with
        # this worker's output dir). Guidance, never a clamp (the roadmap-
        # 119 stance); silent when the history is thin or the current value
        # is already the best. Best-effort: a history problem is silent.
        try:
            import socket

            from pdfs_to_epub.benchlog import jobs_recommendation, load_rows, resolve_history_path
            _jr = jobs_recommendation(
                load_rows(resolve_history_path(output_dir=self.output_dir)),
                socket.gethostname(), jobs)
            if _jr:
                self.log.emit(f"  {_jr}")
        except Exception:
            pass  # silent best-effort: never let a history problem break the run
        sem = threading.Semaphore(jobs)
        threads: list[threading.Thread] = []
        # (pdf, key, md_file) in dispatch order — the drain processes
        # results in this order, so the signals/counters stay deterministic.
        handle_jobs: list[tuple[Path, str, Path]] = []
        # key -> (kind, reason, result, elapsed); written by the worker
        # threads, read by the drain after the join (the join is the
        # happens-before edge — no lock needed). Named to avoid colliding
        # with the EPUB-wait `outcomes` below.
        ocr_outcomes: dict[str, tuple[str, str | None, Any, float]] = {}
        # Roadmap 136: the bounded EPUB launch path + the handoff outcomes
        # (key -> the raw _make_epub result). Written by the worker threads
        # inside the handoff, read by the drain after the join (the same
        # happens-before edge as ocr_outcomes). The bound keeps completed
        # books from piling up concurrent pandoc builds.
        epub_sem = threading.Semaphore(EPUB_BUILD_CONCURRENCY)
        epub_outcomes: dict[str, str] = {}
        # Files finished processing — the overall bar's "done" count. A
        # counter (not the queue index) keeps the bar monotonic when in-loop
        # resume skips interleave with dispatched results; at jobs=1 it
        # equals the index at every emission, so serial behaviour is
        # unchanged.
        completed = 0
        # Roadmap 145: the live completion feed — the counter every
        # completion advances at the dispatch point: a resume-skip below
        # bumps it inline AND emits the value (the app hears every event —
        # an all-skips run produces ticks too), and each OCR worker's
        # finally does the same at completion (right after the slot
        # release). The app computes the jobs>1 ETA from the live count
        # during the run (the drain-driven signals keep their
        # dispatch-order semantics unchanged). Every book advances the
        # queue exactly once, so the counter is the completed count made
        # live — the same events as `completed` above. The lock guards the
        # read-modify-write across the QThread and worker threads; the app
        # gates the refresh on its launch-captured jobs value (jobs=1
        # behaviour unchanged).
        live_done = 0
        eta_lock = threading.Lock()

        def _bump_done() -> int:
            """Advance the live completion counter and return its new value.

            One owner for every increment site (the dispatch-loop resume
            skips and the workers' finally) so the concurrency contract
            lives in one place; the returned value feeds the
            completion_tick emission (roadmap 145).
            """
            nonlocal live_done
            with eta_lock:
                live_done += 1
                return live_done

        def _progress_cb(pdf: Path) -> Callable[[float], None]:
            """Bind the per-file progress callback to one dispatched PDF.

            Worker threads run concurrently, so a bare loop-variable lambda
            would late-bind to the last PDF; the factory binds at dispatch
            time (the B023 late-binding case — roadmap 118 removes the
            inline noqa).
            """
            return lambda frac: self.file_progress.emit(str(pdf), frac)

        def _work(pdf: Path, key: str, md_file: Path) -> None:
            """OCR one dispatched PDF; store its outcome and release the slot.

            The run_state._work shape: the wall time is measured around the
            OCR call, the exceptions classify into the outcome kind
            (abandoned / deferred / failed), and the semaphore release runs
            in finally so a raising handler never stalls the pool (the CLI's
            convention). All mutable UI state stays on the QThread — this
            worker only fills `ocr_outcomes`, so the drain has no races.

            Roadmap 136: on success the worker additionally hands its final
            Markdown to the bounded EPUB launch path (the producer/consumer
            handoff below), overlapping this book's EPUB build with the
            remaining books' OCR — the overlap roadmap 118's two-phase shape
            had lost.

            Roadmap 145: at completion (any outcome) the worker bumps the
            live completion counter and emits completion_tick, so the app's
            jobs>1 ETA computes from the live count during the run instead
            of at the drain.
            """
            t0 = time.time()
            kind = "converted"
            reason: str | None = None
            result: dict[str, Any] | None = None
            try:
                result = run_single_pdf(
                    pdf, self._ocr_out_dir(pdf),
                    self.settings["parallel"], self.settings["dpi"],
                    cpu_cores,
                    progress_cb=_progress_cb(pdf),
                    backend=backend,
                    lang=self.settings.get("lang", "en") or "en",
                    preserve_folders=self._preserve_folders(),
                    max_hours=max_hours,  # roadmap 96: the settings key (default = the always-on cap; 0 disables)
                )
            except WallTimeAbandoned as e:
                # Roadmap 89: the wall-time cap bound — an abandonment, NOT
                # a failure; the drain records it (manager-kill semantics).
                kind, reason = "abandoned", str(e)
            except ServerUnhealthy as e:
                # Roadmap 98: the inference server is dead/hung/wedged — a
                # deferral, NOT a failure; the drain defers the book (resumes
                # for free, no retry event).
                kind, reason = "deferred", str(e)
            except Exception as e:
                # Per-file failure: the drain records it and moves on.
                kind, reason = "failed", str(e)
            finally:
                ocr_outcomes[key] = (kind, reason, result, round(time.time() - t0, 2))
                sem.release()
                # Roadmap 145: the live completion feed — every completion
                # (any outcome) bumps the counter and notifies the app so
                # the jobs>1 ETA computes from the live count during the
                # run instead of at the drain. Right after the slot
                # release (before the handoff below): a bounded handoff
                # acquire never delays the completion notification.
                self.completion_tick.emit(_bump_done())

            # Roadmap 136: the producer/consumer handoff — a non-None result
            # is exactly the converted case (the exception branches above
            # leave it None), so this is the only point the Markdown is
            # final. The handoff runs after the slot release: the next book's
            # OCR dispatches immediately while this book's EPUB launches.
            # A raising handoff records no outcome — the drain falls back to
            # its own launch (the pre-136 path), so no failure mode is new.
            if result is not None:
                try:
                    self._epub_handoff(pdf, key, md_file, epub_sem, epub_outcomes)
                except Exception:
                    pass  # the drain's fallback launch covers any handoff failure

        # Main conversion loop

        try:
            for idx, pdf in enumerate(pdfs, 1):
                # Pause between files: wait until resumed or cancelled (poll every 0.1s)
                while self._pause.is_set():
                    if self._cancel.is_set():
                        self.log.emit("Cancellation requested — stopping.")
                        break
                    self._pause.wait(0.1)
                if self._cancel.is_set():
                    self.log.emit("Cancellation requested — stopping.")
                    break

                # Resume strategy: skip PDFs already done; retry pending/failed;
                # fall back to the Markdown-existence check for untracked PDFs
                key = str(pdf)  # internal bookkeeping; progress keys are portable
                status = map_get(progress, pdf, src_dir)  # relative first, legacy absolute fallback (roadmap 64)
                md_file = self._md_path_for(pdf)
                epub_file_early = self._epub_path_for(pdf)
                # Roadmap 123: existence + integrity demotion via the shared
                # owner (progress.resume_existence) — a truncated deliverable
                # re-converts/rebuilds instead of silently skipping, and the
                # GUI's resume decision stays identical to the CLI's.
                md_exists, epub_ok = resume_existence(md_file, epub_file_early, status)

                epub_done_val = map_get(epub_done, pdf, src_dir)  # portable key (roadmap 64)

                # Roadmap 89: an abandoned book is deferred unless the current
                # cap permits re-attempting (strictly higher, or disabled with
                # 0). Roadmap 96: the current cap is the `max_hours` settings
                # key (resolved above). A missing recorded cap re-attempts
                # (self-heal: it is bounded by the current cap anyway).
                cap_recorded = map_get(abandon_caps, pdf, src_dir)
                abandon_deferred = (
                    status == "abandoned"
                    and cap_recorded is not None
                    and not abandon_retry_due(max_hours, cap_recorded)
                )

                if self.dry_run:
                    # Dry-run plan (item 42): mirror this loop's own four resume
                    # branches — print what WOULD happen, convert nothing. No
                    # progress-status writes, no EPUB jobs, no hook (the shared
                    # tail below is inert: pending_done stays empty). The GUI's
                    # resume semantics differ subtly from the CLI's (a fully-done
                    # file skips entirely here), so the plan mirrors the GUI's
                    # branches, not the CLI's run_state wording.
                    if fresh_deliverables(md_exists, epub_ok, epub_done_val):
                        skipped += 1
                        self.log.emit(f"  [DRY-RUN] would skip (already done): {pdf.name}")
                    elif epub_rebuild_due(md_exists, epub_ok, epub_done_val, status):
                        converted += 1
                        self.log.emit(f"  [DRY-RUN] would rebuild EPUB only: {pdf.name} (OCR skipped — md exists)")
                    elif abandon_deferred:
                        # Roadmap 89: deferred at its recorded cap — mirrors the
                        # real branch's [ABANDONED] skip below.
                        skipped += 1
                        self.log.emit(f"  [DRY-RUN] would defer (abandoned at cap {cap_recorded:g}h): {pdf.name}")
                    else:
                        converted += 1
                        self.log.emit(f"  [DRY-RUN] would run {backend_name} OCR on: {pdf.name}")
                        self.log.emit(f"  [DRY-RUN] would inject PDF metadata into {md_file.name}")
                        self.log.emit(f"  [DRY-RUN] would generate EPUB: {epub_file_early.name}")
                    completed += 1
                    self.completion_tick.emit(_bump_done())  # live completion feed (roadmap 145)
                    self.overall_progress.emit(completed, total)
                    continue

                if fresh_deliverables(md_exists, epub_ok, epub_done_val):
                    # Both deliverables present — skip entirely
                    skipped += 1
                    self.log.emit(f"  [SKIP] {pdf.name} (already done)")
                    completed += 1
                    self.completion_tick.emit(_bump_done())  # live completion feed (roadmap 145)
                    self.overall_progress.emit(completed, total)
                    continue
                if epub_rebuild_due(md_exists, epub_ok, epub_done_val, status):
                    # Markdown exists but EPUB is missing/stale — do NOT re-run OCR;
                    # only rebuild the EPUB. status None = untracked but md exists.
                    set_status(self.output_dir, rel_key(pdf, src_dir), "pending")  # portable key (roadmap 64)
                    converted += 1
                    self.log.emit(f"  [EPUB-REBUILD] {pdf.name} (OCR skipped — md exists)")
                    t0 = time.time()
                    self.file_started.emit(str(pdf), idx)  # per-file bar/ETA start
                    epub_result = self._make_epub(pdf, md_file, epub_file_early)
                    completed += 1  # this file's processing is done (roadmap 118 counter)
                    self.completion_tick.emit(_bump_done())  # live completion feed (roadmap 145)
                    if self._record_epub_state(key, epub_file_early, epub_result, pending_done):
                        converted -= 1
                        failed += 1
                        failures.append({"pdf": self._rel_key(pdf), "error": "EPUB build failed to launch"})
                        self.file_done.emit(str(pdf), False, time.time() - t0, completed)  # failed: bar→0, ETA out
                        self.failed.emit(str(pdf), "EPUB build failed to launch")
                    elif epub_result == "skipped":
                        self.epub_outcome.emit(key, True)
                        self.file_done.emit(str(pdf), True, time.time() - t0, completed)
                    else:
                        self.file_done.emit(str(pdf), True, time.time() - t0, completed)  # per-file bar/ETA done
                    self.overall_progress.emit(completed, total)
                    continue
                if abandon_deferred:
                    # Roadmap 89: the book was abandoned at its recorded cap —
                    # deferred on this resume, never blocks the queue. Counted
                    # as skipped, never failed (an abandonment is not a failure).
                    skipped += 1
                    self.log.emit(f"  [ABANDONED] {pdf.name} (deferred at cap {cap_recorded:g}h)")
                    completed += 1
                    self.completion_tick.emit(_bump_done())  # live completion feed (roadmap 145)
                    self.overall_progress.emit(completed, total)
                    continue
                # Done-marked but deliverable is gone (stale progress) — fall through and re-run
                set_status(self.output_dir, rel_key(pdf, src_dir), "pending")  # portable key (roadmap 64)
                self.file_started.emit(str(pdf), idx)
                self.log.emit(f"  [START] {pdf.name}")

                # Roadmap 118: acquire a worker slot, honouring pause/cancel
                # while waiting (the dispatch boundary). Cancel wins over
                # dispatch: the book stays "pending" (its worker never
                # started) and a resume re-runs it — the CLI's B83 semantics.
                acquired = False
                while not acquired:
                    if self._cancel.is_set():
                        break
                    acquired = sem.acquire(blocking=False)
                    if acquired:
                        break
                    while self._pause.is_set() and not self._cancel.is_set():
                        self._pause.wait(0.1)
                if not acquired:
                    self.log.emit("Cancellation requested — stopping.")
                    break

                # Spawn the OCR worker (the CLI's dispatch shape) and record
                # it in dispatch order — the drain below processes the results
                # in this order, so the log and the signals stay deterministic.
                # md_file rides the dispatch (roadmap 136: the handoff needs
                # it — the same path the drain would compute, single source).
                t = threading.Thread(target=_work, args=(pdf, key, md_file),
                                     daemon=True, name=f"ocr-{pdf.stem}")
                threads.append(t)
                handle_jobs.append((pdf, key, md_file))
                t.start()

            # ── Drain: join the in-flight workers, then process every
            #    dispatched result in dispatch order (the CLI's
            #    run_conversion serial-drain template). All mutable state
            #    (counters, durations, failures, pending_done, signals,
            #    status writes) stays on the QThread — the worker threads
            #    only fill ocr_outcomes and the roadmap-136 epub_outcomes
            #    handoff outcomes, so there are no races (the join is the
            #    happens-before edge for both). The overall bar's "done"
            #    is the completed counter (monotonic under parallelism;
            #    equals the queue index at jobs=1). Roadmap 136: the EPUB
            #    launches already happened on the worker side (the handoff)
            #    — the drain reads their outcomes and falls back to a
            #    drain-time launch only when none was recorded.
            for t in threads:
                t.join()
            for pdf, key, md_file in handle_jobs:
                kind, reason, result, elapsed = ocr_outcomes[key]

                if kind == "abandoned":
                    # Counted as skipped — never failed. The abandonment record
                    # (status + cap hours) is what a later resume defers against.
                    record_abandonment(self.output_dir, rel_key(pdf, src_dir), max_hours)
                    skipped += 1
                    durations[self._rel_key(pdf)] = elapsed
                    self.log.emit(f"  [ABANDONED] {pdf.name} ({elapsed:.1f}s — wall-time cap {max_hours:g}h)")
                    completed += 1
                    self.file_done.emit(str(pdf), True, elapsed, completed)
                    self.overall_progress.emit(completed, total)
                    continue

                if kind == "deferred":
                    # Counted as skipped — never failed (the outage is not the
                    # book's fault). The deferral status is what a later resume
                    # re-attempts for free.
                    set_status(self.output_dir, rel_key(pdf, src_dir), "deferred")
                    skipped += 1
                    durations[self._rel_key(pdf)] = elapsed
                    self.log.emit(f"  [DEFERRED] {pdf.name} ({elapsed:.1f}s — {reason})")
                    completed += 1
                    self.file_done.emit(str(pdf), True, elapsed, completed)
                    self.overall_progress.emit(completed, total)
                    continue

                if result is None:
                    failed += 1
                    reason = reason or f"OCR failed ({backend.name} returned no result)"
                    set_status(self.output_dir, rel_key(pdf, src_dir), "failed", reason)  # portable key (roadmap 64)
                    # Benchmark bookkeeping (item 26): failed files carry their
                    # measured wall time + failure reason — the CLI's row shape.
                    durations[self._rel_key(pdf)] = elapsed
                    failures.append({"pdf": self._rel_key(pdf), "error": reason})
                    self.log.emit(f"  [FAIL]  {pdf.name}: {reason}")
                    completed += 1
                    self.file_done.emit(str(pdf), False, elapsed, completed)
                    self.failed.emit(str(pdf), reason)
                    self.overall_progress.emit(completed, total)
                    continue

                converted += 1
                # Benchmark bookkeeping (item 26): converted files carry their
                # measured wall time (the CLI's durations convention).
                durations[self._rel_key(pdf)] = elapsed
                self.log.emit(f"  [DONE] {pdf.name} ({elapsed:.1f}s)")
                completed += 1
                self.file_done.emit(str(pdf), True, elapsed, completed)

                # Roadmap 136: the worker's handoff may already have injected
                # the metadata and launched this book's EPUB (overlapping the
                # remaining books' OCR) — its recorded outcome below replaces
                # the launch here. A missing outcome means the handoff did not
                # run (or raised before recording) — launch at the drain, the
                # pre-136 path. Either way the record, counters, and signals
                # stay on this thread.
                epub_file = self._epub_path_for(pdf)
                if key not in epub_outcomes:
                    # Inject PDF metadata, then launch the EPUB build as a
                    # background job (the pre-136 drain-time launch). Written
                    # back to the shared dict (per-key — the worker threads
                    # write their own keys only, so no race).
                    self._inject_metadata(pdf, md_file)
                    epub_outcomes[key] = self._make_epub(pdf, md_file, epub_file)
                epub_result = epub_outcomes[key]
                self.markdown_created.emit(str(md_file))
                if self._record_epub_state(key, epub_file, epub_result, pending_done):
                    converted -= 1
                    failed += 1
                    failures.append({"pdf": self._rel_key(pdf), "error": "EPUB build failed to launch"})
                    self.epub_outcome.emit(str(pdf), False)
                    self.failed.emit(str(pdf), "EPUB build failed to launch")
                elif epub_result == "skipped":
                    # Already built — count as converted, mark done
                    self.epub_outcome.emit(key, True)

                self.overall_progress.emit(completed, total)

            if self.dry_run:
                # Dry-run summary (item 42): nothing was converted — label the
                # plan counts for the user; the shared tail below stays inert
                # (no EPUB jobs were launched, no hook fires without a build).
                self.log.emit(f"Dry run — nothing was converted. "
                              f"Would convert: {converted}, would skip: {skipped}.")

            # All PDFs processed — wait for background EPUB builds
            outcomes = self._wait_for_epub_jobs()
            rc_map = dict(outcomes)
            # Item 25: failed builds get the same bounded retry the CLI runs
            # (shared owner epub_jobs.retry_failed_epubs) instead of a single
            # wait-and-report; Cancel abandons remaining attempts (B7).
            initial_ok: dict[str, bool] = {}
            failed_items: list[tuple[str, Path, Path]] = []
            for key, epub_file in pending_done:
                ok = rc_map.get(epub_file) == 0
                initial_ok[key] = ok
                if not ok:
                    # Retry input: recompute the markdown path (same rule as
                    # conversion time — deterministic from settings + key).
                    retry_md = self._md_path_for(Path(key))
                    if retry_md.exists():
                        failed_items.append((key, retry_md, epub_file))
            retry_ok: dict[str, bool] = {}
            if failed_items:
                def _relaunch(label, md_file, epub_file):
                    """Relaunch a failed EPUB build; None when it already exists."""
                    proc, status = self._launch_epub(
                        md_file, epub_file, cover_for(Path(label), md_file.parent))
                    if status == "skipped":
                        return None  # already built — treated as a win
                    self.log.emit(f"  Building EPUB (retry): {epub_file.name}")
                    return proc

                for label, ok in retry_failed_epubs(
                    failed_items,
                    relaunch=_relaunch,
                    on_log=lambda label, msg: self.log.emit(f"  {msg}"),
                    cancel_event=self._cancel,
                ):
                    retry_ok[label] = ok
            bad_keys = set()
            # Item 41: on-complete hook — one user script path for the whole
            # run (settings `on_complete`); fired per successfully built EPUB
            # below (initial builds and successful retries alike). Warn-only.
            hook_script = str(self.settings.get("on_complete") or "").strip()
            for key, _epub_file in pending_done:
                # Final outcome: initial success, or a successful retry (item 25).
                ok = initial_ok[key] or retry_ok.get(key, False)
                # Progress keys are source-relative (roadmap 64 — portable
                # across hosts); `key` stays absolute for the internal maps,
                # the retry paths, and the signals below.
                rk = rel_key(Path(key), src_dir)
                set_epub_done(self.output_dir, rk, ok)
                if ok:
                    set_status(self.output_dir, rk, "done")
                    self.epub_outcome.emit(key, True)
                    if hook_script:
                        warn = run_completion_hook(
                            hook_script, Path(_epub_file),
                            self._md_path_for(Path(key)), Path(key))
                        if warn:
                            self.log.emit(warn)
                else:
                    set_status(self.output_dir, rk, "failed", "EPUB build failed")
                    self.epub_outcome.emit(key, False)
                    self.failed.emit(key, "EPUB build failed")
                    # Benchmark bookkeeping (item 26): EPUB failures ride the
                    # row's failures list — the CLI's post-retry shape.
                    failures.append({"pdf": self._rel_key(Path(key)), "error": "EPUB build failed"})
                    bad_keys.add(key)
            if bad_keys:
                # Files whose EPUB build failed (even after retries) do not count as converted.
                converted -= len(bad_keys)
                failed += len(bad_keys)
            # Item 26: opt-in benchmark history row (settings `benchmark`) —
            # mirrors the CLI's --benchmark collection. Skipped on cancel
            # (an interrupt — the CLI never reaches its row write either) and
            # on dry runs (item 42 — CLI parity: --dry-run skips the row).
            if self.settings.get("benchmark") and not self._cancel.is_set() and not self.dry_run:
                power_measurements = _power_sampler.stop() if _power_sampler is not None else None
                self._append_benchmark_row(pdfs, backend_name, durations, failures,
                                           total, converted, skipped, failed, t_start,
                                           power=power_measurements)
            # Roadmap 62: opt-in LM post-correction stage — the GUI surface for
            # the CLI's --lm-correct. Runs after the EPUB jobs settle and the
            # benchmark row, mirroring the CLI's ordering; dry runs and cancels
            # skip it (an interrupt — the CLI never reaches its stage either).
            if self.lm_correct and not self.dry_run and not self._cancel.is_set():
                self._run_lm_correction()
            self.finished.emit(converted, skipped, failed)

        except Exception as e:
            # Top-level guard: never let the thread die silently — log, kill subprocesses, and signal
            self.log.emit(f"Conversion error: {e}")
            try:
                self._epub_jobs.kill_all()
            except Exception:
                pass
            self.finished.emit(converted, skipped, failed)

    def _run_lm_correction(self) -> None:
        """Run the opt-in LM post-correction stage (roadmap 62).

        Mirrors the CLI's --lm-correct wiring: the backend is optional —
        ``make_lm_generate`` (roadmap 67: a remote OpenAI-compatible endpoint
        via ``PDFS_EPUB_LM_BASE_URL`` or the local mlx-lm adapter) returns
        None when neither is available, the warning surfaces in the log
        exactly as it does on the CLI, and the queue stays untouched (never a
        failure). Otherwise the reprocessing queue is consumed by the item-48
        pass (the emit seam feeds the GUI log), with the Calibre push gated on
        the settings' ``calibre`` flag (roadmap 61 — same convention as the
        CLI's C3 stage).
        """
        from pdfs_to_epub import lm_correction

        self.log.emit("  LM post-correction pass (roadmap 48)")
        generate = lm_correction.make_lm_generate()
        if generate is None:
            self.log.emit("  [WARN] LM post-correction: no LM backend — "
                          "skipping (install mlx-lm in the env, or set "
                          "PDFS_EPUB_LM_BASE_URL for a remote endpoint)")
            return
        from pdfs_to_epub.calibre import push_to_library
        lm_correction.run_lm_correction(
            self.output_dir, generate, source_dir=self._source_dir(),
            preserve_folders=self._preserve_folders(),
            explicit_output=bool(self.settings.get("output_dir")),
            strict_epub=bool(self.settings.get("strict_epub")),
            emit=self.log.emit,
            push_calibre=(push_to_library if self.settings.get("calibre") else None))

    def _epub_path_for(self, pdf: Path) -> Path:
        """EPUB path via the shared rule: explicit output folder → output folder;
        default → next to the source PDF."""
        from pdfs_to_epub.pipeline import epub_path_for
        explicit = bool(self.settings.get("output_dir"))  # explicit folder vs. default beside-source
        # Same source_dir rule as the Markdown layout (B1 fix — always
        # source-relative so same-stem PDFs in different subfolders never collide).
        rel = self._rel_parent(pdf)
        preserve = self._preserve_folders()
        if preserve and rel is not None:
            return epub_path_for(Path(pdf).resolve(), self._source_dir(), self.output_dir, explicit)
        return epub_path_for(Path(pdf).resolve(), Path(pdf).parent, self.output_dir, explicit, preserve)

    def _rel_key(self, pdf) -> str:
        """Relative-path key for benchmark bookkeeping (the CLI's rel_path convention).

        Relative to the source root when the PDF is under it; the file name
        otherwise (lone PDFs outside the source root — the same fallback the
        layout helpers use).
        """
        try:
            return str(Path(pdf).resolve().relative_to(self._source_dir()))
        except ValueError:
            return Path(pdf).resolve().name

    def _append_benchmark_row(self, pdfs: list[Path], backend_name: str,
                              durations: dict[str, float], failures: list[dict],
                              total: int, converted: int, skipped: int, failed: int,
                              t_start: float, power: dict | None = None) -> None:
        """Append one benchmark history row (item 26 — mirrors the CLI's --benchmark).

        Best-effort: a benchmark failure never breaks the run (logged as a
        warning). The collection flow is the shared benchlog.record_history_row
        (cohesion pass step 13); the history location follows the shared
        resolve order (repo-root benchmarks/history.jsonl in a checkout, else
        beside the output folder) — the same file `--bench-report` reads, so
        GUI runs appear in trend reports (item 26 motivation).

        power (item 43) is the PowerSampler measurement for the run window,
        None when unmeasured — passed through to the row like the CLI.
        """
        try:
            # Roadmap 126: one run id for this GUI run — the row carries it so
            # monitoring/reporting can scope to this run (the worker writes one
            # row per run, so generating here is one id per run).
            import uuid

            from pdfs_to_epub.benchlog import record_history_row
            from pdfs_to_epub.version import (
                version as _version,  # canonical version owner (moved out of cli)
            )
            hist = record_history_row(
                version=_version(), backend=backend_name,
                source=str(self._source_dir()), output_dir=self.output_dir,
                pages="all",  # the GUI has no page-range flag
                pdfs=pdfs, durations=durations,
                wall_seconds=time.time() - t_start,
                total=total, converted=converted, skipped=skipped, failed=failed,
                failures=failures, power=power, run_id=uuid.uuid4().hex,
                # Roadmap 137: the resolved jobs bound — same resolution as
                # the worker's thread-pool bound (settings key, floor 1).
                jobs=max(1, int(self.settings.get("jobs", 1))),
            )
            self.log.emit(f"  Benchmark: appended history row to {hist}")
        except Exception as e:
            # Never let a benchmark failure break the run's completion.
            self.log.emit(f"  [WARN] benchmark row failed: {e}")

    def _inject_metadata(self, pdf: Path, md_file: Path) -> None:
        """Inject PDF metadata as YAML front-matter into the Markdown file."""
        try:
            inject_metadata_for(pdf, md_file, lang=self.settings.get("lang", "en") or "en")
            self.log.emit("  metadata injected")
        except Exception as e:
            # Non-fatal: conversion still proceeds without front-matter
            self.log.emit(f"  [WARN] metadata injection failed: {e}")

    def _record_epub_state(self, key: str, epub_file: Path, epub_result: str,
                           pending_done: list[tuple[str, Path]]) -> bool:
        """Persist the EPUB build outcome shared by both worker branches.

        One owner for the state mutations the EPUB-REBUILD and converted
        branches both perform: "launched" parks the (key, epub_file) pair
        for the drain phase, "skipped" marks the file done with a successful
        EPUB, and anything else ("failed") records the launch failure.
        Returns True when the outcome is a failure — counters and UI signals
        stay with the caller because the two branches emit different signals.
        """
        # Lazy import: keeps module import cheap (file-wide pattern).
        from pdfs_to_epub.progress import set_epub_done, set_status

        if epub_result == "launched":
            pending_done.append((key, epub_file))
        elif epub_result == "skipped":
            set_status(self.output_dir, key, "done")
            set_epub_done(self.output_dir, key, True)
        else:
            set_status(self.output_dir, key, "failed", "EPUB build failed to launch")
            set_epub_done(self.output_dir, key, False)
        return epub_result not in ("launched", "skipped")

    def _epub_handoff(self, pdf: Path, key: str, md_file: Path,
                      epub_sem: threading.Semaphore,
                      epub_outcomes: dict[str, str]) -> None:
        """Launch this book's EPUB as soon as its Markdown is final (roadmap 136).

        The producer/consumer handoff: the OCR worker (producer) hands a
        final Markdown to the bounded launch path (consumer) instead of
        waiting for the drain after ALL OCR — the EPUB build (CPU-bound
        pandoc) overlaps the remaining books' OCR (GPU-bound), restoring the
        pre-118 overlap roadmap 118's two-phase shape had lost. Runs on the
        OCR worker thread: it touches only file operations, the EPUB tracker
        (via _make_epub), and the shared outcome dict — every counter,
        signal, progress write, and pending_done append stays on the QThread
        (the drain reads the outcome after the join). The blocking acquire
        is bounded: a slot frees at each LAUNCH (the spawn), never at the
        build's end, so the wait never outlives a cancel by a book's time —
        a cancelled run's outstanding builds die at _wait_for_epub_jobs
        (B7). The recorded outcome (the raw _make_epub result) lets the
        drain apply its consequences without relaunching.
        """
        with epub_sem:
            self._inject_metadata(pdf, md_file)
            epub_file = self._epub_path_for(pdf)
            epub_outcomes[key] = self._make_epub(pdf, md_file, epub_file)

    def _launch_epub(self, md_file: Path, epub_file: Path,
                     cover: Path | None) -> tuple:
        """mkdir + launch via the shared owner (cohesion pass step 14 / D2).

        The worker's single launch adapter: both _make_epub and the retry
        _relaunch closure need the same mechanics — create the EPUB's parent
        folder, read the strict-epub setting, and hand off to
        epub_jobs.launch_epub_job (the one launch owner; the test patchable
        module attribute). Return shapes, logging, tracking, and error
        policies stay with the callers — they legitimately differ.
        """
        epub_file.parent.mkdir(parents=True, exist_ok=True)
        return launch_epub_job(md_file, epub_file,
                               bool(self.settings.get("strict_epub")), cover=cover)

    def _make_epub(self, pdf: Path, md_file: Path, epub_file: Path) -> str:
        """Launch the EPUB build as a background subprocess (like the CLI).

        Returns "launched", "skipped" (already built) or "failed".
        """
        self.log.emit(f"  Building EPUB: {epub_file.name}")
        try:
            proc, status = self._launch_epub(md_file, epub_file,
                                             cover_for(pdf, md_file.parent))
            if status == "skipped":
                # Already built — do not relaunch; treat as done, not a failure
                self.log.emit(f"  [EPUB SKIP] {epub_file.name}")
                return "skipped"
            self._epub_jobs.add(proc, epub_file)  # tracked so cancel/wait_all can act on it
            return "launched"
        except Exception as e:
            self.log.emit(f"  [EPUB ✗] {epub_file.name}: {e}")
            return "failed"

    def _wait_for_epub_jobs(self) -> list[tuple]:
        """Wait for background EPUB jobs (tolerating failures) and log the outcome.

        On cancel: kill outstanding jobs immediately instead of waiting — a
        Cancel must never hang on a 3h EPUB job (B7).
        """
        # Cancel: kill outstanding jobs immediately instead of waiting — a
        # Cancel must never hang on a long EPUB job (B7).
        def _on_done(epub_file, rc):
            self.log.emit(f"  [EPUB {'✗' if rc != 0 else '✓'}] {epub_file.name}")

        outcomes = wait_with_progress(
            self._epub_jobs,
            on_done=_on_done,
            kill_on_cancel=self._cancel.is_set(),
        )
        return outcomes


class RepairWorker(QThread):
    """Run one repair mode off the GUI thread (roadmap 84).

    The GUI surface for the CLI repair modes: the same runners
    (repair.run_fix_markdown / repair.run_fix_epub / repair.run_undo) with
    this worker's log signal as the emit seam — the per-file table and
    summary stream into the GUI log exactly as they print on the CLI. The
    worker never raises: a
    usage error (ValueError — bad path, wrong file type, nothing found) or
    an IO failure (OSError) is logged and the finished signal carries an
    empty summary (the CLI maps these to its usage exit code; the GUI
    surfaces them in the log and the status bar). Otherwise the finished
    signal carries the runner's summary dict. The caller (RepairDialog via
    app.py) enforces the option ranges — jobs within [1, PARALLEL_MAX]
    through the spinbox, as the CLI validates --jobs. Cancel seam (roadmap
    104): cancel() sets the event the runners check between files — the
    current file finishes first, then the pass stops. Progress seam
    (roadmap 108): the runners' progress callback surfaces as the
    file_started / overall_progress signals — the app wires them to the
    bars, mirroring ConversionWorker.
    """

    log = Signal(str)
    finished = Signal(dict)  # the runner's summary; {} on a usage error
    # Progress seam (roadmap 108): the runners' per-file progress callback
    # surfaced as signals — file_started drives the per-file label/bar,
    # overall_progress drives the overall bar (mirrors ConversionWorker).
    file_started = Signal(str, int)      # path, 1-based index
    overall_progress = Signal(int, int)  # completed, total

    def __init__(self, mode: str, path: Path, *, backup_ext: str | None,
                 dry_run: bool = False, rebuild: bool = False,
                 jobs: int = 1, epubcheck: bool = True,
                 plain_markdown: bool = False,
                 parent: QWidget | None = None) -> None:
        """Record the pass's options; nothing runs until start()."""
        super().__init__(parent)
        self.mode = mode              # "markdown" | "epub" | "undo" — the runner dispatch
        self.path = path              # repair target (file or directory)
        self.backup_ext = backup_ext  # None = no backup; extension otherwise
        self.dry_run = dry_run        # plan-only pass — writes nothing
        self.rebuild = rebuild        # EPUB mode: rebuild from source Markdown
        self.jobs = jobs              # EPUB mode: per-file thread pool bound
        self.epubcheck = epubcheck    # EPUB mode: run the epubcheck probes
        # Markdown mode: treat the tree as hand-written — the emphasis-escape
        # opt-out (roadmap 147, the CLI's --plain-markdown; the runner keyword
        # exists since 135). Only the markdown dispatch reads it — the other
        # modes never receive it, mirroring the CLI modifier semantics.
        self.plain_markdown = plain_markdown
        self._cancel = threading.Event()  # set by cancel(); checked between files (roadmap 104)

    def cancel(self) -> None:
        """Signal the repair pass to stop; takes effect between files (roadmap 104).

        Mirrors ConversionWorker.cancel — the current file finishes first,
        then the pass stops and the finished signal carries the partial
        summary (``cancelled: True``). No OCR subprocess to kill here: the
        runner's per-file work is bounded by the repair write / epubcheck
        probe, not an hour-scale OCR pass.
        """
        self._cancel.set()

    def _file_progress(self, index: int, total: int, path: str) -> None:
        """Surface a runner progress callback as signals (roadmap 108).

        At file index i's start, i - 1 files are complete — file_started
        drives the per-file label/bar and overall_progress reports the
        completed count, the same observable sequence ConversionWorker's
        post-file overall emission produces.
        """
        self.file_started.emit(path, index)
        self.overall_progress.emit(index - 1, total)

    def run(self) -> None:
        """Run the selected repair mode; log the table, report the summary."""
        from pdfs_to_epub import repair

        try:
            if self.mode == "epub":
                summary = repair.run_fix_epub(
                    self.path, backup_ext=self.backup_ext,
                    dry_run=self.dry_run, emit=self.log.emit,
                    rebuild=self.rebuild, jobs=self.jobs,
                    epubcheck=self.epubcheck, cancel=self._cancel,
                    progress=self._file_progress)
            elif self.mode == "undo":
                # Undo a completed repair pass (roadmap 103) — the same
                # runner the CLI's --undo calls; the backup extension and
                # dry-run carry over (the other modifiers are EPUB-only).
                summary = repair.run_undo(
                    self.path, backup_ext=self.backup_ext,
                    dry_run=self.dry_run, emit=self.log.emit,
                    cancel=self._cancel, progress=self._file_progress)
            else:
                # Markdown repair (roadmap 147) — the plain-markdown modifier
                # rides here only (the CLI's --plain-markdown applies with
                # --fix-markdown only; the other modes never receive it).
                summary = repair.run_fix_markdown(
                    self.path, backup_ext=self.backup_ext,
                    dry_run=self.dry_run, emit=self.log.emit,
                    cancel=self._cancel, progress=self._file_progress,
                    plain_markdown=self.plain_markdown)
        except (ValueError, OSError) as e:
            # The CLI's usage-error mapping (exit 2) — the GUI surfaces it in
            # the log; an empty summary tells the app nothing ran.
            self.log.emit(f"Error: {e}")
            self.finished.emit({})
            return
        self.finished.emit(summary)
