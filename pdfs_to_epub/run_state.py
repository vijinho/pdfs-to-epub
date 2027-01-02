"""RunState — the CLI conversion-loop orchestrator (roadmap 27).

Purpose: the conversion loop that cli.main() carried as closures (_dispatch /
_handle over large captured state) extracted into a testable object. The
behaviour is unchanged — this module is the former loop body, verbatim in
intent: the jobs-semaphore dispatch, the per-result handling (dry-run /
skipped / epub-rebuild / failed / converted), the window wait with the live
window count, the resume checks, and the drain that always joins and
processes dispatched work even on a stop request (bounded under one — B106).
A progress heartbeat (roadmap 65) runs alongside: a timer thread emitting one [HEARTBEAT] progress line per
interval through the emit seam, stopped in the run's finally — the loop can
block on the jobs semaphore for hours while a huge book converts, so an
in-loop check cannot fire.

The extraction is the test seam (roadmap 27's motivation): run_conversion
takes the loop's external dependencies as injected callables — process_pdf,
make_epub_bg, wait_for_window, is_stopped — so tests drive the loop hermetically
with fakes (no monkeypatching). cli.main() passes the real ones.

Pipeline position: below cli.py (the loop body) and above pipeline.process_pdf
(the per-PDF OCR orchestration); the GUI has its own worker (gui/worker.py).

Usage:
    >>> from pdfs_to_epub.run_state import RunConfig, RunState  # noqa: F401
    >>> RunConfig(source=Path("."), output=Path("."), parallel=1, dpi=96, cores=1,
    ...          explicit_output=False, backend=None, backend_name="surya", lang="en",
    ...          preserve_folders=True, strict_epub=False, dry_run=True, verbose=False,
    ...          page_range=None, force_ocr=False, jobs=1, window_end_hour=24,
    ...          settings_start=None, emit=lambda *a, **k: None).output
    PosixPath('.')
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .epub_jobs import EPUB_BUILD_CONCURRENCY, EpubJobTracker
from .liveness import (  # roadmap 132: liveness/throughput telemetry
    LIVENESS_FILE_NAME,
    LIVENESS_STATUS_INTERVAL_S,
    LivenessEmitter,
    LivenessTracker,
)
from .paths import epub_exists_nonempty, md_exists_nonempty, md_path_for
from .pipeline import cover_for
from .progress import (  # map_get/rel_key: portable keys (roadmap 64)
    load_abandon_caps,  # roadmap 89: the per-key abandonment cap hours
    load_progress,
    map_get,
    record_abandonment,  # roadmap 89: the wall-time abandonment writer
    rel_key,
    resolve_resume,
    save_progress,
    set_status,
)
from .retry_policy import record_failure  # roadmap 88: the shared terminal-failure owner
from .surya_worker import (  # roadmap 100/132: the worker-side event seams
    set_liveness_tracker,
    set_progress_hook,
)
from .walltime_policy import DEFAULT_MAX_HOURS, abandon_retry_due  # roadmap 89: the wall-time cap

logger = logging.getLogger(__name__)

# Progress-heartbeat period for long runs (roadmap 65) — seconds between
# [HEARTBEAT] lines. Pure observability: the overnight watch reads stalled
# runs by worker activity; the heartbeat gives it a periodic human-readable
# progress line instead of inferring health from log silence.
HEARTBEAT_INTERVAL_SECONDS = 600.0

# B106: bounded-drain grace — seconds an in-flight worker gets to finish after
# a stop request (SIGINT/SIGTERM) before the drain abandons it (its book stays
# "pending" and resumes from its checkpoint — no retry event, the manager-kill
# semantics). The CLI keeps this default; tests inject a short period via
# RunConfig.interrupt_drain_grace. A stopped run exits on its own instead of
# waiting out a huge book — the fleet watchdog's TERM escalation becomes a
# rare backstop.
INTERRUPT_DRAIN_GRACE_SECONDS = 300.0

# Stop-flag poll slice in seconds (B106) — the dispatch semaphore wait and the
# drain join both poll in this slice so the run-wide SIGINT/SIGTERM handler's
# flag is observed promptly at every blocking point.
_STOP_POLL_S = 0.5


@dataclass
class RunConfig:
    """Immutable run configuration the loop reads — built by cli.main() from
    the resolved context (resolve_context / _window_bounds) and the parsed args.
    """

    source: Path               # source root (PDFs are relative to it)
    output: Path               # output root (markdown + progress live here)
    parallel: int              # OCR inference workers (SURYA_INFERENCE_PARALLEL)
    dpi: int                   # render resolution for OCR input images
    cores: int                 # CPU cores (thread pinning)
    explicit_output: bool      # True when the output dir was given explicitly
    backend: Any               # OCR backend instance (pipeline contract)
    backend_name: str          # backend name for the human output
    lang: str                  # EPUB front-matter language tag
    preserve_folders: bool     # mirror source subfolders under the output root
    strict_epub: bool          # epubcheck-strict EPUB builds
    dry_run: bool              # print the plan, touch nothing
    verbose: bool              # extra debug output
    page_range: list[int] | None  # 1-indexed inclusive page range (None = all)
    force_ocr: bool            # skip the born-digital text-layer fast path
    jobs: int | None           # cross-PDF thread-pool bound (None/0 = serial)
    window_end_hour: int       # processing window end (exclusive)
    settings_start: int | None # settings-defined window start (None = midnight)
    emit: Callable[..., None]  # output sink (cli._emit; tests collect lines)
    force: bool = False        # roadmap 85 --reconvert: ignore done marks + existing Markdown
    consensus: bool = False    # opt-in cross-engine consensus gate (roadmap 37)
    layout: bool = False       # opt-in layout-aware structure pass (roadmap 35)
    allow_mount: bool = False  # /mnt output opt-in (roadmap 133): forwarded to
    # process_pdf so its per-PDF output re-resolution accepts the same named
    # mount the caller resolved (default refusal unchanged when off).
    bench_file: Callable[[Path, str, float], None] | None = None
    # Per-file benchmark row recorder (roadmap 63): called as
    # (pdf, rel_path, seconds) after each converted file completes — by the
    # OCR worker at completion, not by handle() at drain (roadmap 69: the
    # timing survives abnormal termination); None = off (the default — the
    # GUI worker and other callers do not record rows here).
    heartbeat_interval: float = HEARTBEAT_INTERVAL_SECONDS
    # Progress-heartbeat period in seconds (roadmap 65); <= 0 disables the
    # heartbeat thread. The CLI keeps the default; tests inject a short period.
    liveness_interval: float = LIVENESS_STATUS_INTERVAL_S
    # Liveness-record period in seconds (roadmap 132); <= 0 disables the
    # telemetry thread. The CLI keeps the default; tests inject a short
    # period. Records stream as [LIVENESS] lines through the emit seam and
    # append to <output>/.liveness.jsonl (the watchdog surface) — the
    # huge-book rule's trigger readable from the record instead of manual
    # server-CPU sampling. The GUI worker leaves it unset (no wiring).
    retries: str | int = "auto"
    # Cross-resume retry cap (roadmap 88): "auto" = the size-tiered default
    # (<250 pp: 3 · 251–500: 2 · 501–1000: 1 · 1001+: 0 retries); an int is
    # the fixed --retries N override. The cap bounds terminal failure events
    # across resumes (both stages — extraction and EPUB creation); a manager
    # kill or hard crash records no event, so the book resumes for free.
    max_hours: float = DEFAULT_MAX_HOURS
    # Per-book wall-time cap in hours (roadmap 89): the deadline bounds each
    # in-flight attempt (measured from the worker start, not dispatch); an
    # abandoned book records no retry event (the manager-kill semantics) and is
    # deferred on resume unless the current cap is strictly higher. 0 disables.
    # The CLI --max-hours flag overrides; the GUI worker uses the default.
    interrupt_drain_grace: float = INTERRUPT_DRAIN_GRACE_SECONDS
    # B106: bounded-drain grace in seconds — how long in-flight workers get
    # to finish after a stop request before the drain abandons them (their
    # books stay "pending" and resume from the checkpoint). The CLI keeps the
    # default; tests inject a short period (the heartbeat precedent). 0
    # abandons immediately.
    epub_inline: bool = False
    # Roadmap 150: launch each book's EPUB the moment its Markdown is final
    # (the worker-side handoff, the GUI's roadmap-136 shape ported to the
    # CLI) — the pandoc build overlaps the remaining books' OCR. Bounded by
    # EPUB_BUILD_CONCURRENCY; the drain still processes every result in
    # dispatch order and launches anything the handoff did not (the
    # drain-time fallback keeps exactly-once). False (default): the
    # drain-time batching — every EPUB builds after all OCR, accuracy-first
    # with the GPU pipeline uninterrupted. The CLI --epub-inline flag sets
    # it; the GUI's worker always hands off (its own path).


class RunState:
    """Mutable per-run state + the dispatch/handle steps of the loop.

    Counters and collectors are plain attributes — cli.main() reads them after
    run_conversion returns (the downstream EPUB wait / summary stages are
    unchanged). The worker bookkeeping (_results/_threads/_handle_jobs/_sem)
    mirrors the former closure state exactly.
    """

    def __init__(self, config: RunConfig) -> None:
        """Initialise counters, collectors, and worker bookkeeping (zeroed)."""
        self.cfg = config
        # Run-start anchor for the heartbeat ETA (roadmap 65).
        self._t0 = time.time()
        # Counters (the former nonlocal count/skipped/window_count/total_converted)
        self.count = 0
        self.skipped = 0
        # B109: the dispatch-side done-skip family — books skipped at dispatch
        # because they are already done (the inline resolve_resume skip below).
        # These never enter _handle_jobs, so the heartbeat's queued formula
        # subtracts THIS counter (not st.skipped, which also counts the
        # drain-side skips in handle()'s branches — those are already
        # subtracted via len(_handle_jobs)). st.skipped stays the total for
        # the summary/completed formula; each family counts exactly once.
        self.dispatch_skipped = 0
        # Books skipped at resume because their roadmap 88 retry cap is
        # exhausted (status "retries-exhausted") — reported in the summary.
        self.retries_exhausted = 0
        # Books abandoned this run because their roadmap 89 wall-time cap bound
        # (status "abandoned") — no retry event recorded (the manager-kill
        # semantics); reported in the summary.
        self.abandoned = 0
        # Books deferred at resume because they were abandoned at or above the
        # current cap (roadmap 89) — skipped without a new abandonment; reported.
        self.abandoned_deferred = 0
        # Books deferred this run because the inference server was unhealthy at
        # dispatch (roadmap 98, status "deferred") — no retry event recorded
        # (the outage is not the book's fault); the book resumes for free.
        # Reported in the summary.
        self.deferred = 0
        self.window_count = 0
        self.total_converted = 0
        # Roadmap 125: in-memory set of rel_paths whose live "converted"
        # status was written by a worker (the item-124 signal). The
        # heartbeat counts these alongside total_converted so the converted
        # counter advances mid-run instead of reading the drain-only count;
        # handle()'s converted flip discards each path (the book is then
        # counted in total_converted — no double count). set.add/discard and
        # len are atomic under the GIL, so concurrent workers need no lock.
        self.live_converted: set[str] = set()
        # Roadmap 145: the live completion feed — EVERY worker completion
        # (any outcome: converted/failed/abandoned/deferred/skipped/dry-run)
        # adds its rel_path here, so the heartbeat's ETA counts books the
        # moment their worker finishes instead of waiting for the drain
        # (the join-all-then-drain-all template fires handle() only at the
        # end). The formula consumes it only under jobs > 1 (jobs=1
        # behaviour unchanged — the recorded Decision). handle()'s skipped
        # branches discard the key when they flip the book into st.skipped
        # (counted exactly once — the live_converted flip precedent).
        # set.add/len are atomic under the GIL, so concurrent workers need
        # no lock (the live_converted convention above).
        self.live_completed: set[str] = set()
        # Collectors consumed by the downstream summary/EPUB/Calibre stages
        self.per_pdf: list[dict[str, Any]] = []
        self.failures: list[dict[str, str]] = []
        self.generated_markdowns: list[Path] = []
        self.tracked_epubs: dict[str, Path] = {}
        self.rel_to_pdf: dict[str, Path] = {}
        self.epub_tracker = EpubJobTracker()
        # Worker bookkeeping (the former closure state)
        self._results: dict[str, dict[str, Any]] = {}
        self._threads: list[threading.Thread] = []
        self._handle_jobs: list[tuple[Path, str]] = []  # (pdf, key) in dispatch order
        self._sem = threading.Semaphore(max(1, config.jobs) if config.jobs else 1)
        # Serialises per-file benchmark-row appends across concurrent workers
        # (roadmap 69 option (a): the worker records its row at completion, so
        # with --jobs > 1 several workers can reach the recorder together).
        self._bench_lock = threading.Lock()
        # B106: the stop probe the dispatch/drain blocking points poll —
        # run_conversion assigns the caller's is_stopped injectable at run
        # start (single source of truth: the CLI's _stop_requested flag, set
        # by the run-wide SIGINT/SIGTERM handlers). The default never stops —
        # a direct dispatch/handle caller keeps the unconditional behaviour.
        self.stop_probe: Callable[[], bool] = lambda: False
        # Roadmap 150: the worker-side EPUB handoff state. _make_epub_bg is
        # assigned by run_conversion at run start (the same single-assignment
        # shape as stop_probe above); the default None keeps direct
        # dispatch/handle callers (tests) on the drain-time path.
        self._make_epub_bg: Callable[..., Any] | None = None
        # The bounded launch semaphore (EPUB_BUILD_CONCURRENCY — the GUI's
        # roadmap-136 bound, shared canonical home): the worker's handoff
        # holds a slot across the launch only (the spawn returns immediately;
        # the build runs as a background subprocess), so the bound serialises
        # the launch path and a slot frees at each launch — the wait never
        # outlives a cancel by a book's time.
        self._epub_sem = threading.Semaphore(EPUB_BUILD_CONCURRENCY)
        # key -> the handoff outcome ("launched" | "skipped" | "drain").
        # Written by the worker threads inside the handoff, read by the drain
        # after the join (the join is the happens-before edge — the GUI's
        # roadmap-136 contract). "launched"/"skipped" tell handle()'s
        # converted branch not to relaunch; "drain" (or an absent key) means
        # the drain-time fallback launches as today.
        self._inline_epub: dict[str, str] = {}

    def dispatch(self, pdf: Path, key: str,
                 process_pdf: Callable[..., dict[str, Any]]) -> bool:
        """Spawn one OCR worker bounded by the jobs semaphore.

        Exact behaviour of the former _dispatch closure: the per-file wall time
        (item 20) is measured around the whole per-PDF orchestration so failed
        runs are timed too; a worker exception is recorded as a failed result
        so the drain always has something to process; the semaphore release
        runs even if an except handler raised.

        B106: returns False when the stop request landed before a slot was
        taken — the caller breaks to the drain without dispatching; the pdf
        stays "pending" and resumes for free. True when the worker spawned.
        """
        cfg = self.cfg

        def _work() -> None:
            """Worker body: run process_pdf, record the result + wall time."""
            t0 = time.time()
            try:
                self._results[key] = process_pdf(
                    pdf, cfg.source, cfg.output,
                    cfg.parallel, cfg.dpi, cfg.cores,
                    cfg.explicit_output, cfg.dry_run, cfg.verbose,
                    backend=cfg.backend, lang=cfg.lang, page_range=cfg.page_range,
                    preserve_folders=cfg.preserve_folders,
                    force_ocr=cfg.force_ocr, consensus=cfg.consensus, layout=cfg.layout,
                    force=cfg.force, max_hours=cfg.max_hours,
                    allow_mount=cfg.allow_mount,
                )
            except Exception as e:
                self._results[key] = {"status": "failed",
                                     "rel_path": str(pdf.relative_to(cfg.source)),
                                     "stem": pdf.stem, "md_file": "", "epub_file": "",
                                     "already_converted": False, "error": str(e)}
            finally:
                # Record the per-file duration when a result exists (the try
                # and except branches both assign one; the guard keeps the
                # semaphore release running even if an except handler raised).
                res = self._results.get(key)
                if res is not None:
                    res["seconds"] = round(time.time() - t0, 2)
                self._sem.release()
                # Roadmap 69 (option (a)): record the per-file benchmark row
                # here — at worker completion, after the semaphore release so a
                # raising recorder can never stall the pool — so per-file timing
                # survives an abnormal termination (power cut, SIGKILL, OOM)
                # that skips the drain. Policy unchanged (roadmap 63): converted
                # files only, never skipped/failed/dry-run (their statuses are
                # not "converted"); the recorder owns the error policy (the CLI
                # seam is warn-only). The lock serialises appends across
                # concurrent workers (--jobs > 1). handle() no longer records
                # the row — it keeps the done mark + counters.
                if (res is not None and cfg.bench_file is not None
                        and res.get("status") == "converted"):
                    with self._bench_lock:
                        cfg.bench_file(pdf, res["rel_path"], res["seconds"])
                # Roadmap 145: the live completion feed — every completion
                # (any outcome) advances the heartbeat's completed count
                # mid-run (the formula consumes it under jobs > 1). After
                # the semaphore release so a raising add never stalls the
                # pool (the bench recorder's contract above).
                if res is not None:
                    self.live_completed.add(res["rel_path"])
                # Roadmap 124: the live per-book completion state — the OCR
                # finished (a monitoring-only signal; the drain's handle()
                # still flips it to "done" when the EPUB lands, so the
                # resume-skip logic stays keyed off "done" + deliverables and
                # a crash before the drain resumes at the rebuild branch, not
                # a full re-convert). Best-effort and after the semaphore
                # release: a raising status write never stalls the pool or
                # kills the worker (the bench recorder's contract above).
                if res is not None and res.get("status") == "converted":
                    # Roadmap 125: track the live conversion in memory FIRST —
                    # the heartbeat reads this set, and adding before the
                    # status write keeps the count truthful even if the file
                    # write raises below (the bench row above is the durable
                    # tally; this set is the in-process live mirror).
                    self.live_converted.add(res["rel_path"])
                    try:
                        set_status(cfg.output, res["rel_path"], "converted")
                    except Exception:
                        logger.debug("live converted status write failed",
                                     exc_info=True)
                    # Roadmap 150: the worker-side EPUB handoff (--epub-inline)
                    # — launch this book's EPUB now instead of at the drain,
                    # so the pandoc build overlaps the remaining books' OCR
                    # (the GUI's roadmap-136 shape ported to the CLI). Runs on
                    # the worker thread: it touches only the EPUB tracker and
                    # the outcome dict (the drain reads it after the join —
                    # the happens-before edge). The blocking acquire is
                    # bounded: a slot frees at each LAUNCH (the spawn returns
                    # immediately; the build runs as a background subprocess),
                    # never at the build's end, so the wait never outlives a
                    # cancel by a book's time. A stop request observed at the
                    # acquire defers to the drain-time fallback; any handoff
                    # failure records "drain" — the drain launches as it would
                    # without the flag (exactly-once preserved). Metadata
                    # injection is NOT here — the CLI's process_pdf owns it
                    # (handle() never injected either).
                    if (cfg.epub_inline and not cfg.dry_run
                            and self._make_epub_bg is not None):
                        md_file = Path(res["md_file"])
                        epub_file = Path(res["epub_file"])
                        with self._epub_sem:
                            if self.stop_probe():
                                # Stop landed while waiting for a slot — the
                                # drain-time fallback launches instead.
                                self._inline_epub[key] = "drain"
                            else:
                                try:
                                    _proc = self._make_epub_bg(
                                        md_file, epub_file, cfg.strict_epub,
                                        cover=cover_for(pdf, md_file.parent),
                                        force=cfg.force)
                                    if _proc is not None:
                                        self.epub_tracker.add(_proc, res["rel_path"])
                                        self._inline_epub[key] = "launched"
                                    else:
                                        # The EPUB already exists (the launch
                                        # skipped) — the drain treats it as
                                        # built, no relaunch.
                                        self._inline_epub[key] = "skipped"
                                except Exception:
                                    logger.debug("inline EPUB launch failed — "
                                                 "the drain-time fallback will "
                                                 "launch", exc_info=True)
                                    self._inline_epub[key] = "drain"

        # B106: stop-aware acquire — poll in short slices so the stop flag
        # (the run-wide SIGINT/SIGTERM handler) is observed promptly while a
        # huge book holds the slot. The handler means no KeyboardInterrupt
        # arises on this wait; the caller's except-KeyboardInterrupt backstop
        # stays for any raw KI path.
        while True:
            if self.stop_probe():
                return False  # stop requested — leave the slot, break to drain
            if self._sem.acquire(timeout=_STOP_POLL_S):
                if self.stop_probe():
                    self._sem.release()  # stop landed while waiting — don't take the slot
                    return False
                break
        t = threading.Thread(target=_work, daemon=True, name=f"ocr-{pdf.stem}")
        t.start()
        self._threads.append(t)
        return True

    def handle(self, pdf: Path, key: str, make_epub_bg: Callable[..., Any]) -> None:
        """Process one dispatched result — exact behaviour of the former
        _handle closure: the dry-run / skipped / epub-rebuild / failed /
        converted branches, with the same counters, progress writes, output
        lines, and EPUB tracking.
        """
        cfg = self.cfg
        result = self._results.get(key)
        if result is None:
            # The worker thread died before storing a result (crash-resume edge).
            result = {"status": "failed", "rel_path": str(pdf.relative_to(cfg.source)),
                      "stem": pdf.stem, "md_file": "", "epub_file": "",
                      "already_converted": False, "error": "OCR worker died"}
        status = result["status"]
        rel_path = result["rel_path"]
        md_file = result["md_file"]
        epub_file = result["epub_file"]

        cfg.emit()
        cfg.emit("━" * 64)

        if status == "dry-run":
            if result["already_converted"] and not cfg.force:
                # Dry run over an already-converted PDF — count as skipped.
                # force (roadmap 85 --reconvert) turns it into a would-reconvert plan.
                self.skipped += 1
                # Roadmap 145: the book moves into st.skipped — drop the
                # live feed so the heartbeat formula counts it exactly once
                # (the live_converted flip precedent).
                self.live_completed.discard(rel_path)
                self.per_pdf.append({"pdf": rel_path, "status": "skipped"})
                cfg.emit(f"  [DRY-RUN] would skip (already converted) and generate EPUB: {Path(epub_file).name}")
            else:
                self.count += 1
                self.per_pdf.append({"pdf": rel_path, "status": "pending"})
                cfg.emit(f"  [DRY-RUN] would run {cfg.backend_name} OCR on: {rel_path}")
                cfg.emit(f"  [DRY-RUN] would inject PDF metadata into {Path(md_file).name}")
                cfg.emit(f"  [DRY-RUN] would generate EPUB: {Path(epub_file).name}")
            return

        if status == "skipped":
            # Roadmap 123 note: the done-candidate statuses (done/None) never
            # reach "skipped" from dispatch — a truncated deliverable diverts
            # to the rebuild branch or a full re-convert upstream (resolve_resume
            # + process_single_pdf's already_converted integrity check). This
            # branch serves the existence-only statuses (failed, retries-
            # exhausted): their md skips OCR by design; 123 covers done-skips.
            epub_file_path = Path(epub_file)
            md_ok_skip = md_exists_nonempty(md_path_for(cfg.output, cfg.source, pdf, cfg.preserve_folders))
            epub_ok_skip = epub_exists_nonempty(epub_file_path) and md_ok_skip
            if epub_ok_skip:
                # Fully done — count as skipped and record EPUB for the Calibre pass.
                self.skipped += 1
                # Roadmap 145: the book moves into st.skipped — drop the
                # live feed so the heartbeat formula counts it exactly once
                # (the live_converted flip precedent).
                self.live_completed.discard(rel_path)
                set_status(cfg.output, rel_path, "done")  # portable key (roadmap 64)
                self.per_pdf.append({"pdf": rel_path, "status": "skipped"})
                cfg.emit(f"  [SKIPPED] {rel_path}")
                self.tracked_epubs[rel_path] = epub_file_path
                return
            # Markdown exists but EPUB is missing — rebuild EPUB only.
            self.count += 1
            self.window_count += 1
            self.total_converted += 1
            if not cfg.dry_run:
                set_status(cfg.output, rel_path, "done")  # portable key (roadmap 64)
            self.per_pdf.append({"pdf": rel_path, "status": "epub-rebuilt"})
            cfg.emit(f"  [EPUB-REBUILD] {rel_path} (OCR skipped — md exists)")
            if not cfg.dry_run:
                _proc = make_epub_bg(Path(md_file), epub_file_path, cfg.strict_epub,
                                     cover=cover_for(pdf, Path(md_file).parent))
                if _proc is not None:
                    self.epub_tracker.add(_proc, rel_path)
                self.tracked_epubs[rel_path] = epub_file_path
            return

        if status == "abandoned":
            # Wall-time cap bound (roadmap 89) — an abandonment, NOT a failure:
            # record it through the owner (status "abandoned" + the cap in the
            # abandon_caps section) with NO retry-counter increment (the
            # manager-kill semantics — the book resumes for free), and move on.
            record_abandonment(cfg.output, rel_path, cfg.max_hours)
            entry = {"pdf": rel_path, "status": "abandoned"}
            # Attach the measured wall time when the worker recorded one
            # (item 20) — missing when the worker thread died before timing.
            secs = self._results.get(key, {}).get("seconds")
            if secs is not None:
                entry["seconds"] = secs
            self.per_pdf.append(entry)
            self.abandoned += 1
            line = f"  [ABANDONED] {rel_path} (wall-time cap {cfg.max_hours:g}h)"
            if secs is not None:
                line += f" ({secs:.1f}s)"
            cfg.emit(line)
            return

        if status == "deferred":
            # Roadmap 98: the inference server was unhealthy at dispatch — a
            # deferral with a clear report, NOT a failure: NO retry event is
            # recorded (the outage is not the book's fault), and the book
            # resumes for free on the next run. The status rides the portable
            # key so the deferral is visible in .progress.json.
            set_status(cfg.output, rel_path, "deferred")  # portable key (roadmap 64)
            entry = {"pdf": rel_path, "status": "deferred"}
            secs = self._results.get(key, {}).get("seconds")
            if secs is not None:
                entry["seconds"] = secs
            self.per_pdf.append(entry)
            self.deferred += 1
            cfg.emit(f"  [DEFERRED] {rel_path} — {result.get('error', 'server unhealthy')}")
            return

        if status == "failed":
            # OCR failed — record the terminal failure through the shared
            # retry-cap owner (roadmap 88) and move on; no EPUB is produced.
            # The counter increments here and only here: a manager kill or a
            # hard crash records no event (free retry), and at the cap the
            # status becomes "retries-exhausted" — excluded from every resume.
            error = str(result.get("error", "OCR failed"))
            new_status = record_failure(cfg.output, cfg.source, pdf, rel_path,
                                        error, cfg.retries)
            entry = {"pdf": rel_path, "status": new_status}
            # Attach the measured wall time when the worker recorded one
            # (item 20) — missing when the worker thread died before timing.
            secs = self._results.get(key, {}).get("seconds")
            if secs is not None:
                entry["seconds"] = secs
            self.per_pdf.append(entry)
            self.failures.append({"pdf": rel_path, "error": error})
            line = f"  [WARN]    {rel_path} — OCR failed"
            if new_status == "retries-exhausted":
                line += " (retries exhausted)"
            if secs is not None:
                line += f" ({secs:.1f}s)"
            cfg.emit(line)
            return

        # status == "converted"
        self.count += 1
        self.window_count += 1
        self.total_converted += 1
        # Roadmap 125: the flip is counted in total_converted from here on —
        # drop the live-tracking entry so the heartbeat's
        # total_converted + len(live_converted) counts the book exactly once.
        self.live_converted.discard(rel_path)
        set_status(cfg.output, rel_path, "done")  # portable key (roadmap 64)
        entry = {"pdf": rel_path, "status": "converted"}
        # Per-file duration (item 20) — feeds --json, the human summary,
        # and the --benchmark history row.
        secs = self._results.get(key, {}).get("seconds")
        if secs is not None:
            entry["seconds"] = secs
        self.per_pdf.append(entry)
        line = f"  [CONVERT] {rel_path}"
        if secs is not None:
            line += f" ({secs:.1f}s)"
        cfg.emit(line)
        # The per-file benchmark row is recorded by the worker at completion
        # (roadmap 69 option (a) — hard-crash-proof timing), not here: the
        # done mark, counters, and EPUB tracking below are what the drain
        # owns. Skipped/failed files record nothing — the run-end row carries
        # them (roadmap 63 policy, unchanged).
        # Roadmap 150: --epub-inline — the worker-side handoff may already
        # have launched this book's EPUB; the outcome dict records it and the
        # drain reads it after the join (the happens-before edge).
        # "launched"/"skipped" mean no relaunch (exactly-once); "drain" or an
        # absent key falls through to the launch below — the drain-time
        # fallback (a handoff failure, a stop request observed at the acquire,
        # or the flag off).
        inline = self._inline_epub.get(key)
        if inline not in ("launched", "skipped"):
            _proc = make_epub_bg(Path(md_file), Path(epub_file), cfg.strict_epub,
                                 cover=cover_for(pdf, Path(md_file).parent),
                                 force=cfg.force)
            if _proc is not None:
                self.epub_tracker.add(_proc, rel_path)
        self.tracked_epubs[rel_path] = Path(epub_file)
        self.generated_markdowns.append(Path(md_file))


class _Heartbeat(threading.Thread):
    """Periodic progress line for long runs (roadmap 65).

    The main loop blocks on the jobs semaphore while huge books convert —
    an in-loop check cannot fire for hours — so the heartbeat is a timer
    thread that reads the RunState counters and emits one line per interval
    through the emit seam. Pure observability: it writes nothing, changes no
    counters, and swallows its own read errors (a malformed counter is
    logged, never fatal). Queued approximates total − dispatched −
    resume-skipped; EPUBs-built counts existing EPUB files among the
    tracked ones (EpubJobTracker has no completion counter); the ETA
    extrapolates the file rate from the run start (state._t0), with the
    completed count fed by the live completion set under jobs > 1
    (roadmap 145) so it advances through the run instead of at the drain.
    """

    def __init__(self, state: RunState, total: int, interval: float) -> None:
        """Initialise over the run state, the PDF count, and the period."""
        super().__init__(daemon=True, name="heartbeat")
        self._state = state
        self._total = total
        self._interval = interval
        # Named `_done`, NOT `_stop`: CPython <= 3.12's Thread defines an
        # internal `_stop()` method that join() -> _wait_for_tstate_lock()
        # calls on completion — an instance attribute of that name shadows
        # it and join() then calls the Event (TypeError). CI-caught:
        # 3.10/3.12 red, 3.14/3.15 green (the internals were refactored).
        self._done = threading.Event()

    def run(self) -> None:
        """Emit one progress line per interval until stopped."""
        while not self._done.wait(self._interval):
            try:
                self._emit_line()
            except Exception:
                logger.debug("heartbeat emission failed", exc_info=True)

    def stop(self) -> None:
        """Signal the thread to exit and wait for it (bounded)."""
        self._done.set()
        self.join(timeout=5)

    def _emit_line(self) -> None:
        """Build and emit the progress line from the current counters."""
        st = self._state
        in_flight = sum(1 for t in st._threads if t.is_alive())
        # B103/B109: queued subtracts the dispatch-side skip families —
        # done-skips (st.dispatch_skipped) AND resume-skips (retries-exhausted
        # / abandoned-deferred). All three are skipped at dispatch and never
        # enter _handle_jobs, so leaving them in "queued" over-counted it and
        # inflated the ETA denominator on resume runs. B109: the done-skip term
        # is st.dispatch_skipped, NOT st.skipped — st.skipped also counts the
        # drain-side skips in handle()'s branches, which ARE dispatched (already
        # subtracted via len(_handle_jobs)); subtracting st.skipped double-counted
        # that family, reading queued low during/after the drain. Each family
        # counts exactly once at every beat.
        queued = max(0, self._total - len(st._handle_jobs) - st.dispatch_skipped
                     - st.retries_exhausted - st.abandoned_deferred)
        epubs = sum(1 for p in st.tracked_epubs.values() if epub_exists_nonempty(p))
        elapsed = time.time() - st._t0
        # completed counts every book that advanced the queue this run —
        # done, EPUB-rebuilt, failed, abandoned (roadmap 89: it consumed its
        # full wall-time cap and moved on), AND deferred (roadmap 98: the
        # server verdict moved it on without an attempt), AND both resume-skip
        # families (B103 — they are instant, so counting them zeroes the ETA,
        # which is truthful: nothing is left that will consume wall time).
        # `label` is the counter the "converted" field displays: under jobs=1
        # it keeps the converted-only expression (the roadmap-125 display,
        # unchanged); under jobs > 1 it shows the live completion count — the
        # same count the ETA uses, so the two never disagree.
        if st.cfg.jobs is not None and st.cfg.jobs > 1:
            # Roadmap 145: under cross-PDF parallelism the live completion
            # feed counts every book the moment its worker finishes (any
            # outcome) — the ETA advances through the run instead of
            # waiting for the drain (the join-all-then-drain-all template
            # fires handle() only at the end, so the drain-driven terms
            # all read zero mid-run and the ETA stayed "—" throughout
            # a pure-OCR run — the 138 live observation). handle()'s
            # skipped branches discard the key when they flip the book into
            # st.skipped, so every book is counted exactly once (the
            # live_converted flip precedent). The resume-skip families are
            # dispatch-side counters, unchanged.
            completed = (st.skipped + st.retries_exhausted + st.abandoned_deferred
                         + len(st.live_completed))
            label = completed
        else:
            # jobs=1 (serial): the drain-driven formula, unchanged — the
            # live-converted feed keeps converted books live mid-run (the
            # roadmap-125 mechanism), every other outcome counts at the
            # drain. The recorded Decision keeps jobs=1 behaviour as-is.
            completed = (st.skipped + st.retries_exhausted + st.abandoned_deferred
                         + st.total_converted + len(st.live_converted)
                         + st.abandoned + st.deferred
                         + len(st.failures))
            label = st.total_converted + len(st.live_converted)
        if completed >= self._total:
            eta = "ETA 0.0h"
        elif completed > 0 and elapsed > 0:
            eta = f"ETA ~{(self._total - completed) * elapsed / completed / 3600:.1f}h"
        else:
            eta = "ETA —"
        st.cfg.emit(
            # The displayed counter: jobs=1 keeps the roadmap-125 expression
            # (the drain count PLUS the live-converted books — it advances
            # through the OCR phase instead of reading 0 until the drain;
            # no lasting double count: handle()'s flip moves a book from the
            # live set into total_converted — a beat landing between the two
            # updates may count it twice for that one beat, self-correcting
            # on the next — observability, never gating). jobs > 1 shows the
            # live completion count (roadmap 145) — the same number the ETA
            # above computes from.
            f"[HEARTBEAT] converted "
            f"{label}/{self._total} · "
            f"in flight {in_flight} · queued {queued} · "
            f"EPUBs built {epubs} · failures {len(st.failures)} · {eta}"
        )


def _join_stopped(t: threading.Thread, grace: float,
                  stop_probe: Callable[[], bool]) -> None:
    """Join a worker thread, stop-aware (B106).

    Without a stop request the join is unconditional — the worker runs to
    completion (the B83 drain contract). With one the wait is bounded: the
    worker gets `grace` seconds to finish, then the caller abandons it (the
    thread is a daemon — it dies with the process; its book resumes from its
    checkpoint). Polling in short slices keeps the flag observable even when
    the stop request lands mid-join.
    """
    grace_end: float | None = None
    while t.is_alive():
        if not stop_probe():
            t.join(timeout=_STOP_POLL_S)  # unconditional drain — re-check each slice
            continue
        if grace_end is None:
            grace_end = time.monotonic() + grace
        remaining = grace_end - time.monotonic()
        if remaining <= 0:
            return  # grace expired — abandon the worker
        t.join(timeout=min(remaining, _STOP_POLL_S))


def run_conversion(state: RunState, pdfs: list[Path], progress: dict[str, str],
                   epub_done: dict[str, bool],
                   *, is_stopped: Callable[[], bool],
                   process_pdf: Callable[..., dict[str, Any]],
                   make_epub_bg: Callable[..., Any],
                   wait_for_window: Callable[..., None]) -> None:
    """Run the main loop + drain — exact behaviour of the cli.main() loop body.

    The loop waits on the processing window before each PDF (live window count
    = window_count + undispatched jobs), honours the stop request (Ctrl-C),
    applies the resume checks (done-skip / early EPUB rebuild), dispatches the
    rest, then drains: always joins the in-flight workers and processes every
    dispatched result (crash-resume must be exact), flushing progress in a
    finally so an exception still leaves a consistent .progress.json behind.
    A stop request (the run-wide SIGINT/SIGTERM handler's flag, B106) breaks
    the dispatch loop at any blocking point into the same drain: the semaphore
    wait returns False stop-aware, and a raw KeyboardInterrupt on the semaphore
    stays caught as a backstop (B83). The drain is unconditional without a stop
    request (in-flight workers join to completion); with one it is bounded
    (interrupt_drain_grace) — a worker still running at the deadline is
    abandoned (its book stays "pending" and resumes from its checkpoint, no
    retry event — the manager-kill semantics), so a stopped run exits on its
    own instead of waiting out a huge book.

    A progress-heartbeat thread (roadmap 65) runs alongside the loop — one
    [HEARTBEAT] line per `heartbeat_interval` seconds (default 600; <= 0
    disables) through the emit seam, stopped in the run's finally. It exists
    because the loop blocks on the jobs semaphore while huge books convert —
    an in-loop check cannot fire for hours. The chunk-boundary progress hook
    (roadmap 100) is wired to the same emit seam for the run and cleared in
    the same finally: every completed OCR chunk of a chunked book emits one
    [HEARTBEAT] in-flight line, so a long book stays judgeable from the log
    alone without worker probing mid-book. A liveness-telemetry thread
    (roadmap 132) runs alongside both (same lifecycle, `liveness_interval`
    <= 0 disables): the tracker is installed through the worker seam for the
    run and the OCR worker feeds it chunk events for every book shape; each
    interval a JSON record (verdict included) goes through the emit seam and
    appends to <output>/.liveness.jsonl — the huge-book rule's trigger
    readable from the record instead of manual server-CPU sampling.

    The injectables are the extraction's test seam: is_stopped probes the CLI's
    Ctrl-C flag; process_pdf / make_epub_bg / wait_for_window are the real
    callables in production (cli.main() passes them), fakes in tests.
    make_epub_bg feeds both the worker-side handoff (roadmap 150 --epub-inline:
    each book's EPUB launches the moment its Markdown is final, bounded by
    EPUB_BUILD_CONCURRENCY) and the drain-time fallback (the default: every
    EPUB builds at the drain — exactly-once either way).
    """
    cfg = state.cfg
    # B106: the blocking points (the dispatch semaphore wait, the drain join)
    # poll the caller's stop probe — assign it here so the loop, dispatch, and
    # drain share one source of truth (the CLI's _stop_requested flag, set by
    # the run-wide SIGINT/SIGTERM handlers).
    state.stop_probe = is_stopped
    # Roadmap 150: the same single-assignment shape — the worker-side handoff
    # (--epub-inline) launches through this callable; the drain's fallback
    # keeps passing it through handle(). Off (default) the worker never reads
    # it and the drain-time batching is unchanged.
    state._make_epub_bg = make_epub_bg
    total = len(pdfs)
    # Abandonment cap hours (roadmap 89): loaded once at run start (the same
    # read point as the progress/epub_done maps the caller passes in) so the
    # resume loop can decide whether a previously abandoned book is deferred or
    # re-attempted — the current cap must be strictly higher to re-attempt.
    abandon_caps = load_abandon_caps(cfg.output)
    # Progress heartbeat (roadmap 65): the loop blocks on the jobs semaphore
    # while huge books convert — an in-loop check cannot fire for hours — so
    # the heartbeat is a timer thread reading the counters through the emit
    # seam. Started here, stopped in the finally below (also on Ctrl-C and on
    # a loop exception; the daemon flag bounds any leak).
    heartbeat = (_Heartbeat(state, total, cfg.heartbeat_interval)
                 if total and cfg.heartbeat_interval > 0 else None)
    if heartbeat is not None:
        heartbeat.start()
    # Liveness telemetry (roadmap 132): a tracker fed by the OCR worker's
    # chunk events (installed below) plus a timer thread emitting one JSON
    # record per interval through the emit seam AND the status file
    # (<output>/.liveness.jsonl) — the huge-book rule's trigger readable
    # from the record instead of manual server-CPU sampling. Same lifecycle
    # as the heartbeat: started here, stopped in the finally below; the
    # tracker seam carries the worker's events (every book shape, unlike
    # the progress hook — see surya_worker.set_liveness_tracker).
    tracker: LivenessTracker | None = None
    liveness: LivenessEmitter | None = None
    if total and cfg.liveness_interval > 0:
        tracker = LivenessTracker()
        liveness = LivenessEmitter(tracker, cfg.output / LIVENESS_FILE_NAME,
                                   cfg.liveness_interval, cfg.emit)
        liveness.start()
    # Roadmap 100: the chunk-boundary progress hook — the CLI run wires the
    # emit seam so every completed OCR chunk of a chunked book emits one
    # [HEARTBEAT] in-flight line, keeping long books judgeable from the log
    # alone (the fleet tick needs no worker probing mid-book). Cleared in
    # the finally below; every other caller (the GUI worker, the stage-chain
    # entry points) leaves it unset — silent.
    set_progress_hook(cfg.emit)
    set_liveness_tracker(tracker)
    try:
        for pdf in pdfs:
            state.rel_to_pdf[str(pdf.relative_to(cfg.source))] = pdf
            # Live window count: window_count only advances in the rebuild branch
            # (synchronously) and in the drain phase, so add the already-dispatched
            # jobs that haven't reached the drain yet.
            live_window = state.window_count + len(state._handle_jobs)
            wait_for_window(cfg.window_end_hour, cfg.dry_run, live_window, total,
                            state.skipped, cfg.settings_start)
            if is_stopped():
                # User hit Ctrl-C during the window wait — exit the loop.
                cfg.emit("\nInterrupted — exiting.")
                break

            # Resume: skip PDFs marked done; retry pending/failed/deferred
            # (roadmap 98 — a deferred book resumes for free: no cap check, no
            # retry event consumed); skip retries-exhausted (roadmap 88 — the
            # cap is spent); fall back to the Markdown-existence check for
            # untracked PDFs
            key = str(pdf)
            # Portable resume keys (roadmap 64): relative first, legacy
            # absolute fallback — a run resumed under a different source
            # root still matches its done marks.
            status = map_get(progress, pdf, cfg.source)
            if status == "retries-exhausted" and not cfg.force:
                # Roadmap 88: the retry cap is exhausted — skip without
                # recording a new failure (the counter stays as-is; manager
                # kills never consume one either). force (--reconvert)
                # bypasses, like the done mark.
                state.retries_exhausted += 1
                rel_ex = str(pdf.relative_to(cfg.source))
                state.per_pdf.append({"pdf": rel_ex, "status": "retries-exhausted"})
                cfg.emit()
                cfg.emit("━" * 64)
                cfg.emit(f"  [SKIPPED] {rel_ex} (retries exhausted — --retries)")
                continue
            if status == "abandoned" and not cfg.force:
                # Roadmap 89: the book was abandoned at its wall-time cap.
                # Defer it unless the current cap is strictly higher (or the cap
                # is disabled with 0) — raising --max-hours re-attempts it.
                # force (--reconvert) bypasses, like the done mark. A missing
                # recorded cap (anomalous) re-attempts — it is bounded by the
                # current cap anyway, and re-abandoning records one (self-heal).
                cap_recorded = map_get(abandon_caps, pdf, cfg.source)
                if cap_recorded is not None and not abandon_retry_due(cfg.max_hours, cap_recorded):
                    state.abandoned_deferred += 1
                    rel_ab = str(pdf.relative_to(cfg.source))
                    state.per_pdf.append({"pdf": rel_ab, "status": "abandoned"})
                    cfg.emit()
                    cfg.emit("━" * 64)
                    cfg.emit(f"  [SKIPPED] {rel_ab} (abandoned at cap {cap_recorded:g}h — --max-hours)")
                    continue
                # else: cap raised/disabled (or no recorded cap) — fall through
                # and re-attempt; the new attempt is bounded by the current cap.
            resume = resolve_resume(cfg.output, cfg.source, pdf, cfg.explicit_output,
                                    status, map_get(epub_done, pdf, cfg.source),
                                    cfg.preserve_folders)
            epub_file_early = resume["epub_file"]
            if resume["done_skip"] and not cfg.force:
                # Fully done already — skip this PDF. force (roadmap 85
                # --reconvert) bypasses the done mark: a queued source re-runs
                # from scratch and overwrites its deliverables in place.
                state.skipped += 1
                state.dispatch_skipped += 1  # B109: the dispatch-side family
                state.per_pdf.append({"pdf": str(pdf.relative_to(cfg.source)), "status": "skipped"})
                cfg.emit()
                cfg.emit("━" * 64)
                cfg.emit(f"  [SKIPPED] {pdf.relative_to(cfg.source)} (already done)")
                continue
            epub_rebuild_needed = resume["rebuild"]
            # Skip the rebuild branch entirely in dry-run mode — process_pdf handles
            # the dry-run accounting itself; counting here would double-count.
            # force (roadmap 85 --reconvert) bypasses it too — a queued source
            # re-OCRs fully instead of taking the EPUB-only shortcut.
            if epub_rebuild_needed and not cfg.dry_run and not cfg.force:
                # Markdown exists but the EPUB is missing/stale — keep OCR skipped,
                # re-run the EPUB stage only.
                rel_early = str(pdf.relative_to(cfg.source))
                state.count += 1
                state.window_count += 1
                state.total_converted += 1
                if not cfg.dry_run:
                    set_status(cfg.output, rel_early, "done")  # portable key (roadmap 64)
                state.per_pdf.append({"pdf": rel_early, "status": "epub-rebuilt"})
                cfg.emit()
                cfg.emit("━" * 64)
                cfg.emit(f"  [EPUB-REBUILD] {rel_early} (OCR skipped — md exists)")
                if not cfg.dry_run:
                    _md = md_path_for(cfg.output, cfg.source, pdf, cfg.preserve_folders)
                    _proc = make_epub_bg(_md, epub_file_early, cfg.strict_epub,
                                         cover=cover_for(pdf, _md.parent))
                    if _proc is not None:
                        state.epub_tracker.add(_proc, rel_early)
                    state.tracked_epubs[rel_early] = epub_file_early
                continue
            # Done-marked but the deliverable is gone (stale progress file) — fall
            # through and re-run; process_pdf re-checks Markdown existence too.

            if not cfg.dry_run:
                set_status(cfg.output, rel_key(pdf, cfg.source), "pending")  # portable key (roadmap 64)
            try:
                dispatched = state.dispatch(pdf, key, process_pdf)
            except KeyboardInterrupt:
                # B83 backstop: a raw KeyboardInterrupt landing on the jobs
                # semaphore used to propagate raw and skip the drain below:
                # daemon workers died unjoined, completed-but-unhandled jobs
                # lost their done marks/bench rows until resume, and the
                # progress flush was skipped. Break to the drain instead.
                # (B106: the run-wide SIGINT/SIGTERM handlers now set the stop
                # flag instead, so dispatch returns False on this path — this
                # catch stays for any raw KI path.) The pdf above stays
                # "pending" (its worker never started) — resume re-runs it.
                break
            if not dispatched:
                # B106: the stop request landed at the semaphore wait — the
                # pdf stays "pending" (its worker never started); break to the
                # drain, which bounds its join under the stop request and the
                # run exits via the CLI's stop path (exit 130).
                break
            state._handle_jobs.append((pdf, key))

        # ── Drain: always join in-flight workers and process results, even on Ctrl-C
        #    (crash-resume must be exact). Flush progress in finally so an exception
        #    still leaves a consistent .progress.json behind.
        #    B106: the join is stop-aware — without a stop request each worker
        #    joins to completion (the B83 contract); with one the wait is
        #    bounded (interrupt_drain_grace) and a worker still running at the
        #    deadline is abandoned.
        try:
            for t in state._threads:
                _join_stopped(t, cfg.interrupt_drain_grace, state.stop_probe)
            for pdf, key in state._handle_jobs:
                if key not in state._results and state.stop_probe():
                    # Abandoned at the bounded drain — the worker never stored
                    # a result. handle()'s "worker died" branch would record a
                    # failure (a retry event); skip it instead — the book stays
                    # "pending" and resumes free (the manager-kill semantics,
                    # roadmap 88/89).
                    cfg.emit(f"  [INTERRUPTED] {pdf.relative_to(cfg.source)} "
                             f"(in flight at interrupt — resumes next run)")
                    continue
                state.handle(pdf, key, make_epub_bg)
        finally:
            try:
                save_progress(cfg.output, load_progress(cfg.output))
            except Exception:
                logger.debug("progress flush failed", exc_info=True)
    finally:
        set_progress_hook(None)
        set_liveness_tracker(None)
        if heartbeat is not None:
            heartbeat.stop()
        if liveness is not None:
            liveness.stop()