"""End-to-end tests for the GUI's workers — without OCR.

The ConversionWorker is a QThread that calls run_single_pdf (which invokes
surya_ocr via subprocess); monkeypatching that one function exercises the
worker's full loop: progress-file resume, skip/done/failed bookkeeping,
signals, and the keep_markdown flow — everything except the actual OCR
subprocess.

The RepairWorker (roadmap 84 — the GUI surface for the CLI repair modes)
runs the real repair runners through its log signal as the emit seam: the
markdown mode is exercised end-to-end on a fixture tree, and the EPUB
mode's dispatch is pinned by capturing the runner call (the modifiers —
rebuild/jobs/epubcheck/backup_ext/dry_run — must reach it unchanged).
"""

import threading
from pathlib import Path

import pytest
from helpers import (
    DIRTY,
    FakeProc,
    build_epub,
    load_gui_module,
    no_gui_epubs,
    qapp,
    touch_pdf,
    write_md,
)
from PySide6.QtWidgets import QApplication

gui = load_gui_module()


def app():
    """Test helper: app."""
    return qapp()


def _worker_env(monkeypatch, tmp_path, settings_extra=None, fake_epubs=True,
                dry_run=False, lm_correct=False):
    """Shared worker scaffolding: one placeholder PDF, fake OCR, worker + log sink.

    fake_epubs=True neutralizes pandoc spawning (no_gui_epubs); False leaves
    _make_epub/_wait_for_epub_jobs real so tests can patch launch_epub_job
    instead (the retry tests script the EPUB exit codes that way).
    dry_run=True builds a plan-only worker (item 42). lm_correct=True builds
    a worker with the LM post-correction stage on (roadmap 62). Returns
    (worker, logs, calls, out_dir, pdf).
    """
    app()
    src = tmp_path / "src"
    src.mkdir()
    pdf = touch_pdf(src / "book.pdf")
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    settings = {"parallel": 1, "dpi": 96, "keep_markdown": True, "theme": "dark"}
    settings.update(settings_extra or {})

    import pdfs_to_epub.pipeline as pipeline

    calls = []

    def fake_run_single_pdf(pdf_path, output_dir, parallel, dpi, cores, progress_cb=None, backend=None, lang="en", preserve_folders=True, max_hours=3.0):
        """Test helper: fake_run_single_pdf."""
        calls.append(pdf_path)
        md = write_md(output_dir, pdf_path.stem, "# OCR\n")
        return {"success": True, "path": str(md)}

    monkeypatch.setattr(pipeline, "run_single_pdf", fake_run_single_pdf)
    if fake_epubs:
        no_gui_epubs(gui, monkeypatch)

    worker = gui.ConversionWorker([pdf], out_dir, settings, dry_run=dry_run,
                                  lm_correct=lm_correct)
    logs = []
    worker.log.connect(logs.append)
    return worker, logs, calls, out_dir, pdf


@pytest.fixture
def worker_setup(monkeypatch, tmp_path):
    """Minimal window-free worker + a recording fake run_single_pdf."""
    worker, _logs, calls, out_dir, pdf = _worker_env(monkeypatch, tmp_path)
    return worker, calls, pdf, out_dir


def test_worker_converts_and_records_done(worker_setup):
    """Tests worker converts and records done."""
    worker, calls, pdf, out_dir = worker_setup
    finished = []
    worker.finished.connect(lambda c, s, f: finished.append((c, s, f)))

    worker.run()

    assert finished == [(1, 0, 0)]
    assert len(calls) == 1
    from pdfs_to_epub.progress import load_progress
    assert load_progress(out_dir) == {"book.pdf": "done"}  # portable rel key (roadmap 64)


def test_worker_oversubscription_warning(monkeypatch, tmp_path):
    """Roadmap 140: the worker surfaces the soft oversubscription notice
    when jobs×parallel exceeds the hardware's stream budget, and stays
    silent when the product fits — surfaced, never clamped (the book
    converts either way). Hermetic: no context, so the worker's local
    probes are the seam — patched to a fixed 8 GB / 4-core machine
    (tier 4 → budget 8)."""
    import pdfs_to_epub.hardware as hw_mod
    monkeypatch.setattr(hw_mod, "detect_vram_mb", lambda: 8192)
    monkeypatch.setattr(hw_mod, "detect_cpu_cores", lambda: 4)
    monkeypatch.setattr(hw_mod, "detect_ram_mb", lambda: 16384)
    # Over budget: jobs 8 × parallel 2 = 16 > 8 → the notice names both.
    worker, logs, calls, out_dir, pdf = _worker_env(
        monkeypatch, tmp_path, settings_extra={"parallel": 2, "jobs": 8})
    worker.run()
    warn = next((ln for ln in logs if "jobs×parallel" in ln), None)
    assert warn is not None
    assert "16 concurrent OCR streams" in warn
    assert "exceeds the 8-stream budget" in warn
    assert len(calls) == 1  # never clamped — the book converts
    # At budget: jobs 4 × parallel 2 = 8 → silent (boundary inclusive).
    (tmp_path / "b").mkdir()  # _worker_env creates src/out under this root
    worker2, logs2, calls2, _out2, _pdf2 = _worker_env(
        monkeypatch, tmp_path / "b", settings_extra={"parallel": 2, "jobs": 4})
    worker2.run()
    assert not any("jobs×parallel" in ln for ln in logs2)
    assert len(calls2) == 1


def test_worker_jobs_recommendation(monkeypatch, tmp_path):
    """Roadmap 148: the worker surfaces the per-machine jobs recommendation
    when the machine's benchmark history measured a different jobs value
    faster, and stays silent when the current value is already the best —
    guidance, never a clamp (the book converts either way). Hermetic: the
    history resolve is patched to a scripted file and the hostname to a
    fixed machine class."""
    import json
    import socket

    import pdfs_to_epub.benchlog as benchlog

    monkeypatch.setattr(socket, "gethostname", lambda: "testbox")
    hist = tmp_path / "hist.jsonl"
    # One JSON object per line — the JSONL shape load_jsonl parses.
    hist.write_text(json.dumps({"machine": "testbox", "jobs": 2,
                                "wall_seconds": 50.0, "pdfs": 6}) + "\n"
                + json.dumps({"machine": "testbox", "jobs": 4,
                              "wall_seconds": 90.0, "pdfs": 6}) + "\n")
    # The worker lazy-imports the resolve function inside run() — patching
    # the module attribute reaches it.
    monkeypatch.setattr(benchlog, "resolve_history_path", lambda **kw: hist)
    # Current jobs=1 (unmeasured): the notice names the measured best.
    worker, logs, calls, _out, _pdf = _worker_env(
        monkeypatch, tmp_path, settings_extra={"jobs": 1})
    worker.run()
    note = next((ln for ln in logs if "measured jobs=" in ln), None)
    assert note is not None
    assert "jobs=2 fastest" in note
    assert "guidance only" in note
    assert len(calls) == 1  # never clamped — the book converts
    # Current jobs=2 (the measured best): silent.
    (tmp_path / "b").mkdir()
    worker2, logs2, calls2, _o2, _p2 = _worker_env(
        monkeypatch, tmp_path / "b", settings_extra={"jobs": 2})
    worker2.run()
    assert not any("measured jobs=" in ln for ln in logs2)
    assert len(calls2) == 1


def test_worker_epub_handoff_overlaps_next_ocr(monkeypatch, tmp_path):
    """Roadmap 136: a book's EPUB build launches as soon as its Markdown is
    final — under jobs>1 the build overlaps the remaining books' OCR (the
    pre-118 overlap the two-phase shape had lost). Pinned by timing: the
    fast book's EPUB launch lands BEFORE the slow book's OCR finishes.
    Pre-136 the launch happens at the drain (after every join) and the
    timing assertion fails."""
    app()
    src = tmp_path / "src"
    src.mkdir()
    fast = touch_pdf(src / "fast.pdf")
    slow = touch_pdf(src / "slow.pdf")
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    settings = {"parallel": 1, "dpi": 96, "keep_markdown": True, "theme": "dark",
                "jobs": 2}

    import time

    import pdfs_to_epub.pipeline as pipeline

    ocr_done: dict[str, float] = {}
    launches: dict[str, float] = {}

    def scripted_run(pdf_path, output_dir, parallel, dpi, cores, progress_cb=None,
                     backend=None, lang="en", preserve_folders=True, max_hours=3.0):
        """Test helper: scripted_run — the fast book finishes first; the slow
        book keeps the GPU busy afterwards (the overlap window)."""
        time.sleep(0.05 if pdf_path.stem == "fast" else 0.4)
        ocr_done[pdf_path.stem] = time.monotonic()
        md = write_md(output_dir, pdf_path.stem, "# OCR\n")
        return {"success": True, "path": str(md)}

    monkeypatch.setattr(pipeline, "run_single_pdf", scripted_run)

    launched_paths: list = []

    def fake_make_epub(self, pdf_arg, md, epub):
        """Test helper: fake_make_epub — record the launch time per book."""
        launches[Path(epub).stem] = time.monotonic()
        launched_paths.append(epub)
        return "launched"

    def fake_wait(self):
        """Test helper: fake_wait — every tracked job succeeds."""
        return [(f, 0) for f in launched_paths]

    monkeypatch.setattr(gui.ConversionWorker, "_make_epub", fake_make_epub)
    monkeypatch.setattr(gui.ConversionWorker, "_wait_for_epub_jobs", fake_wait)

    worker = gui.ConversionWorker([fast, slow], out_dir, settings)
    worker.run()

    assert set(launches) == {"fast", "slow"}
    # The handoff launched the fast book's EPUB while the slow book's OCR
    # was still running — the overlap, not the drain-time batch.
    assert launches["fast"] < ocr_done["slow"]


def test_worker_epub_handoff_fallback_drains_launch(monkeypatch, tmp_path):
    """Roadmap 136 fallback: when the handoff records no outcome (it did not
    run or raised before recording), the drain launches the EPUB at drain
    time — the pre-136 path — and the run completes identically (the done
    mark lands, the launch happens exactly once)."""
    monkeypatch.setattr(gui.ConversionWorker, "_epub_handoff",
                        lambda self, pdf, key, md_file, epub_sem, epub_outcomes: None)
    worker, logs, calls, out_dir, pdf = _worker_env(monkeypatch, tmp_path,
                                                   fake_epubs=False)
    launches: list = []

    def fake_make_epub(self, pdf_arg, md, epub):
        """Test helper: fake_make_epub — record the drain-time launch."""
        launches.append(epub)
        return "launched"

    def fake_wait(self):
        """Test helper: fake_wait — every tracked job succeeds."""
        return [(f, 0) for f in launches]

    monkeypatch.setattr(gui.ConversionWorker, "_make_epub", fake_make_epub)
    monkeypatch.setattr(gui.ConversionWorker, "_wait_for_epub_jobs", fake_wait)

    worker.run()

    assert len(launches) == 1 and launches[0].name == "book.epub"  # beside the source PDF (default placement)
    from pdfs_to_epub.progress import load_progress
    assert load_progress(out_dir) == {"book.pdf": "done"}  # the run completes identically


def test_worker_skips_done_pdf(worker_setup):
    """Tests worker skips done pdf."""
    worker, calls, pdf, out_dir = worker_setup
    write_md(out_dir, pdf.stem, "# done\n")  # deliverable must exist for a true skip
    build_epub(pdf.parent / f"{pdf.stem}.epub")  # real zip — integrity check passes (roadmap 123)
    from pdfs_to_epub.progress import set_status
    set_status(out_dir, str(pdf.resolve()), "done")

    finished = []
    worker.finished.connect(lambda c, s, f: finished.append((c, s, f)))
    worker.run()

    assert finished == [(0, 1, 0)]  # skipped
    assert calls == []  # OCR never invoked


def test_worker_truncated_epub_rebuilds_not_skips(monkeypatch, tmp_path):
    """Roadmap 123: done-marked + intact Markdown + truncated EPUB → the
    worker takes the EPUB-rebuild branch (OCR skipped, EPUB rebuilt), not the
    silent skip — the GUI's resume decision matches the CLI's."""
    worker, logs, calls, out_dir, pdf = _worker_env(monkeypatch, tmp_path)
    write_md(out_dir, pdf.stem, "# done\n")
    epub = pdf.parent / f"{pdf.stem}.epub"
    build_epub(epub)
    data = epub.read_bytes()
    epub.write_bytes(data[: len(data) // 2])   # truncated zip tail
    from pdfs_to_epub.progress import set_status
    set_status(out_dir, str(pdf.resolve()), "done")

    finished = []
    worker.finished.connect(lambda c, s, f: finished.append((c, s, f)))
    worker.run()

    assert calls == []                        # OCR never re-run
    assert any("[EPUB-REBUILD]" in line for line in logs)
    assert not any("(already done)" in line for line in logs)
    assert finished == [(1, 0, 0)]            # converted (rebuild), not skipped


def test_worker_reruns_stale_done_pdf(worker_setup):
    """A stale "done" (deliverable gone) must not skip the file."""
    worker, calls, pdf, out_dir = worker_setup
    from pdfs_to_epub.progress import set_status
    set_status(out_dir, str(pdf.resolve()), "done")

    finished = []
    worker.finished.connect(lambda c, s, f: finished.append((c, s, f)))
    worker.run()

    assert finished == [(1, 0, 0)]  # re-converted
    assert len(calls) == 1


def test_worker_records_failure(worker_setup, monkeypatch):
    """Tests worker records failure."""
    import pdfs_to_epub.pipeline as pipeline
    monkeypatch.setattr(pipeline, "run_single_pdf", lambda *a, **k: None)  # OCR fails
    worker, calls, pdf, out_dir = worker_setup
    finished = []
    worker.finished.connect(lambda c, s, f: finished.append((c, s, f)))
    worker.run()

    assert finished == [(0, 0, 1)]
    from pdfs_to_epub.progress import load_progress
    assert load_progress(out_dir) == {"book.pdf": "failed"}  # portable rel key (roadmap 64)


def test_worker_emits_file_done_with_elapsed(worker_setup):
    """Tests worker emits file done with elapsed."""
    worker, calls, pdf, out_dir = worker_setup
    done = []
    worker.file_done.connect(lambda p, ok, elapsed: done.append((p, ok, elapsed)))
    worker.run()
    assert len(done) == 1
    path, ok, elapsed = done[0]
    assert ok is True
    assert isinstance(elapsed, float) and elapsed >= 0
    assert path == str(pdf.resolve())


def test_worker_emits_failed_signal_with_reason(worker_setup, monkeypatch):
    """Tests worker emits failed signal with reason."""
    import pdfs_to_epub.pipeline as pipeline
    monkeypatch.setattr(pipeline, "run_single_pdf", lambda *a, **k: None)
    worker, calls, pdf, out_dir = worker_setup
    failed = []
    worker.failed.connect(lambda p, reason: failed.append((p, reason)))
    worker.run()
    assert len(failed) == 1
    path, reason = failed[0]
    assert path == str(pdf.resolve())
    assert reason


def test_worker_captures_exception_as_reason(worker_setup, monkeypatch):
    """Tests worker captures exception as reason."""
    import pdfs_to_epub.pipeline as pipeline

    def boom(*a, **k):
        """Test helper: boom."""
        raise RuntimeError("surya exploded")

    monkeypatch.setattr(pipeline, "run_single_pdf", boom)
    worker, calls, pdf, out_dir = worker_setup
    failed = []
    worker.failed.connect(lambda p, reason: failed.append((p, reason)))
    worker.run()
    assert len(failed) == 1
    assert "surya exploded" in failed[0][1]
    from pdfs_to_epub.progress import load_failures, load_progress
    key = "book.pdf"  # portable rel key (roadmap 64)
    assert load_progress(out_dir) == {key: "failed"}
    assert load_failures(out_dir) == {key: "surya exploded"}


def test_worker_preserve_folders_layout(monkeypatch, tmp_path):
    """preserve_folders=True: OCR runs into the subfolder, markdown + skip land there."""
    import pdfs_to_epub.pipeline as pipeline

    app()
    src = tmp_path / "src"
    (src / "sub").mkdir(parents=True)
    (src / "other").mkdir()
    pdf_a = touch_pdf(src / "sub" / "book.pdf")
    pdf_b = touch_pdf(src / "other" / "x.pdf")
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    settings = {"parallel": 1, "dpi": 96,                 "keep_markdown": True, "preserve_folders": True, "theme": "dark"}
    calls = []

    def spy(pdf_path, output_dir, parallel, dpi, cores, progress_cb=None, backend=None, lang="en", preserve_folders=True, max_hours=3.0):
        """Test helper: spy."""
        calls.append((Path(output_dir), pdf_path.stem))
        md = write_md(output_dir, pdf_path.stem, "# OCR\n")
        return {"success": True, "path": str(md)}

    monkeypatch.setattr(pipeline, "run_single_pdf", spy)
    no_gui_epubs(gui, monkeypatch)
    worker = gui.ConversionWorker([pdf_a, pdf_b], out_dir, settings)
    finished = []
    worker.finished.connect(lambda c, s, f: finished.append((c, s, f)))

    worker.run()

    assert finished == [(2, 0, 0)]
    assert (out_dir / "sub", "book") in calls
    assert (out_dir / "other", "x") in calls
    assert (out_dir / "sub" / "book" / "book.md").exists()
    assert (out_dir / "other" / "x" / "x.md").exists()

    # a second worker run finds markdowns + EPUBs already on disk → both skipped
    build_epub(pdf_a.parent / "book.epub")   # real zips — integrity passes (roadmap 123)
    build_epub(pdf_b.parent / "x.epub")
    worker2 = gui.ConversionWorker([pdf_a, pdf_b], out_dir, settings)
    finished2 = []
    worker2.finished.connect(lambda c, s, f: finished2.append((c, s, f)))
    worker2.run()
    assert finished2 == [(0, 2, 0)]



def test_worker_flat_layout_preserve_folders_false(monkeypatch, tmp_path):
    """preserve_folders=False: OCR runs into the flat output root, md lands flat."""
    import pdfs_to_epub.pipeline as pipeline

    app()
    src = tmp_path / "src"
    (src / "sub").mkdir(parents=True)
    pdf = touch_pdf(src / "sub" / "book.pdf")
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    settings = {"parallel": 1, "dpi": 96,                "keep_markdown": True, "preserve_folders": False, "theme": "dark"}
    calls = []

    def spy(pdf_path, output_dir, parallel, dpi, cores, progress_cb=None, backend=None, lang="en", preserve_folders=True, max_hours=3.0):
        """Test helper: spy."""
        calls.append((Path(output_dir), pdf_path.stem, preserve_folders))
        md = write_md(output_dir, pdf_path.stem, "# OCR\n")
        return {"success": True, "path": str(md)}

    monkeypatch.setattr(pipeline, "run_single_pdf", spy)
    no_gui_epubs(gui, monkeypatch)
    worker = gui.ConversionWorker([pdf], out_dir, settings)
    finished = []
    worker.finished.connect(lambda c, s, f: finished.append((c, s, f)))
    worker.run()

    assert finished == [(1, 0, 0)]
    # flat layout: output_dir is the OCR root, no source-relative subfolder
    assert calls == [(out_dir, "book", False)]
    assert (out_dir / "book" / "book.md").exists()


def test_record_epub_state_owns_outcome_mutations(tmp_path):
    """_record_epub_state owns the shared EPUB outcome state mutations.

    One owner for what both worker branches (EPUB-REBUILD and converted)
    persist: launched parks the pair for the drain phase, skipped marks
    done + epub_done True, failed marks failed with no epub_done marker.
    """
    app()
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    worker = gui.ConversionWorker([], out_dir, {"parallel": 1, "dpi": 96})
    pending: list = []

    # launched → parked for the drain phase; not a failure
    assert worker._record_epub_state("/a.pdf", out_dir / "a.epub", "launched", pending) is False
    assert pending == [("/a.pdf", out_dir / "a.epub")]

    # skipped → done status + epub_done True
    assert worker._record_epub_state("/b.pdf", out_dir / "b.epub", "skipped", pending) is False
    from pdfs_to_epub.progress import load_epub_done, load_progress
    assert load_progress(out_dir)["/b.pdf"] == "done"
    assert load_epub_done(out_dir)["/b.pdf"] is True

    # failed → failed status + no epub_done marker; reported as a failure
    assert worker._record_epub_state("/c.pdf", out_dir / "c.epub", "failed", pending) is True
    assert load_progress(out_dir)["/c.pdf"] == "failed"
    assert "/c.pdf" not in load_epub_done(out_dir)


def _retry_setup(monkeypatch, tmp_path, rc_seq):
    """Shared setup for the worker retry tests: fake OCR + scripted EPUB builds.

    Returns (worker, logs, out_dir, pdf). The worker's launch_epub_job is
    patched to hand out FakeProcs from rc_seq; backoff waits are patched out.
    fake_epubs=False keeps _make_epub real so launch_epub_job is the single
    patched surface (no_gui_epubs would bypass it).
    """
    worker, logs, _calls, out_dir, pdf = _worker_env(monkeypatch, tmp_path, fake_epubs=False)

    import gui.worker as worker_mod
    import pdfs_to_epub.epub_jobs as epub_jobs_mod

    def fake_launch(md, epub, strict_epub=False, cover=None):
        """Launch a fake job with the next scripted exit code."""
        return FakeProc(next(rc_seq)), "launched"

    monkeypatch.setattr(worker_mod, "launch_epub_job", fake_launch)
    # No real backoff waits during the test.
    monkeypatch.setattr(epub_jobs_mod, "_backoff_wait", lambda cancel_event, seconds: False)

    return worker, logs, out_dir, pdf


def test_worker_retries_failed_epub(monkeypatch, tmp_path):
    """Item 25: the worker retries a failed EPUB build (shared owner).

    The first build fails (rc 1); the retry succeeds (rc 0) — the file ends
    done with epub_done True and the log shows the retry. The old behaviour
    (wait once, report failure) would end the file failed.
    """
    worker, logs, out_dir, pdf = _retry_setup(monkeypatch, tmp_path, iter([1, 0]))
    finished = []
    worker.finished.connect(lambda c, s, f: finished.append((c, s, f)))

    worker.run()

    assert finished == [(1, 0, 0)]  # converted stands — the retry built the EPUB
    assert any("[EPUB-RETRY" in m for m in logs)
    from pdfs_to_epub.progress import load_epub_done, load_progress
    key = "book.pdf"  # portable rel key (roadmap 64)
    assert load_progress(out_dir)[key] == "done"
    assert load_epub_done(out_dir)[key] is True


def test_worker_epub_retry_exhausted_marks_failed(monkeypatch, tmp_path):
    """Item 25 + roadmap 92: retries exhausted → the file ends failed
    (epub_done False). The in-run cooldown defers after 2 consecutive
    in-run failures — the initial build failure + the single retry failure
    (the default bound is 1 retry) — the book re-attempts at the next
    resume."""
    worker, logs, out_dir, pdf = _retry_setup(monkeypatch, tmp_path, iter([1, 1]))
    finished = []
    worker.finished.connect(lambda c, s, f: finished.append((c, s, f)))

    worker.run()

    assert finished == [(0, 0, 1)]  # EPUB failed after retries — not converted
    assert any("still failing after 1 attempt" in m for m in logs)
    from pdfs_to_epub.progress import load_epub_done, load_progress
    key = "book.pdf"  # portable rel key (roadmap 64)
    assert load_progress(out_dir)[key] == "failed"
    # epub_done: True = built, absent = not built — a failed build clears the marker.
    assert key not in load_epub_done(out_dir)


def _benchmark_setup(monkeypatch, tmp_path, settings_extra=None, dry_run=False):
    """Shared setup for the benchmark-row tests (item 26).

    Fake OCR + fake EPUBs and a redirected history path so tests never touch
    the repo's benchmarks/history.jsonl. Returns (worker, logs, hist).
    dry_run=True builds a plan-only worker (item 42).
    """
    worker, logs, _calls, _out_dir, _pdf = _worker_env(monkeypatch, tmp_path,
                                                      settings_extra, dry_run=dry_run)

    import pdfs_to_epub.benchlog as benchlog_mod
    hist = tmp_path / "history.jsonl"
    # Redirect the history resolution so the repo's own file stays untouched.
    monkeypatch.setattr(benchlog_mod, "resolve_history_path",
                        lambda explicit=None, output_dir=None, repo_root=None: hist)

    return worker, logs, hist


def test_worker_appends_benchmark_row(monkeypatch, tmp_path):
    """Item 26: with the `benchmark` setting on, a completed run appends one row."""
    worker, logs, hist = _benchmark_setup(monkeypatch, tmp_path,
                                          {"benchmark": True, "jobs": 3})
    finished = []
    worker.finished.connect(lambda c, s, f: finished.append((c, s, f)))

    worker.run()

    assert finished == [(1, 0, 0)]
    from pdfs_to_epub.benchlog import load_rows
    rows = load_rows(hist)
    assert len(rows) == 1
    row = rows[0]
    assert row["total"] == 1
    assert row["converted"] == 1
    assert row["backend"] == "surya"
    assert "book.pdf" in row["durations"]  # rel-path key — the CLI's convention
    assert isinstance(row["wall_seconds"], (int, float))
    assert row["failures"] == []
    assert row["run_id"]  # roadmap 126: the GUI run stamps one id per run
    assert row["jobs"] == 3  # roadmap 137: the GUI stamps its resolved jobs bound
    assert any("Benchmark: appended history row" in m for m in logs)


def test_worker_benchmark_row_carries_power(monkeypatch, tmp_path):
    """Item 43: the GUI run samples power; the row carries the measurements."""
    import pdfs_to_epub.power as power_mod
    worker, logs, hist = _benchmark_setup(monkeypatch, tmp_path, {"benchmark": True})

    class FakeSampler:
        """Test helper: a sampler returning fixed measurements."""

        def start(self) -> None:
            """Test helper: start."""

        def add_inactive(self, seconds: float) -> None:
            """Test helper: add_inactive."""

        def stop(self) -> dict:
            """Test helper: stop."""
            return {"cpu_w": 12.0, "gpu_w": 8.0, "total_w": 20.0,
                    "seconds": 30.0, "source": "powermetrics"}

    monkeypatch.setattr(power_mod, "PowerSampler", FakeSampler)
    worker.run()

    from pdfs_to_epub.benchlog import load_rows
    rows = load_rows(hist)
    assert len(rows) == 1
    row = rows[0]
    assert row["power"]["source"] == "powermetrics"
    assert row["power"]["total_w"] == 20.0
    assert row["power"]["energy_wh"] == pytest.approx(20.0 * 30.0 / 3600.0, abs=0.01)


def test_worker_no_benchmark_row_by_default(monkeypatch, tmp_path):
    """Item 26: the benchmark key is opt-in — no row without it."""
    worker, logs, hist = _benchmark_setup(monkeypatch, tmp_path)
    finished = []
    worker.finished.connect(lambda c, s, f: finished.append((c, s, f)))

    worker.run()

    assert finished == [(1, 0, 0)]
    assert not hist.exists()


def test_worker_cancelled_run_appends_no_benchmark_row(monkeypatch, tmp_path):
    """Item 26: a cancelled run appends no row (mirrors the CLI's interrupt)."""
    worker, logs, hist = _benchmark_setup(monkeypatch, tmp_path, {"benchmark": True})
    worker.cancel()  # set before the run — the loop breaks on the first file
    finished = []
    worker.finished.connect(lambda c, s, f: finished.append((c, s, f)))

    worker.run()

    assert finished == [(0, 0, 0)]
    assert not hist.exists()


def test_worker_dry_run_plans_without_converting(monkeypatch, tmp_path):
    """Item 42: a dry run emits the plan lines and converts nothing.

    No run_single_pdf call, no .progress.json write, no EPUB jobs; the
    summary labels the plan counts. A lone untracked PDF plans the full
    OCR/metadata/EPUB sequence (the GUI's resume semantics).
    """
    app()
    worker, logs, calls, out_dir, pdf = _worker_env(monkeypatch, tmp_path, dry_run=True)
    finished = []
    worker.finished.connect(lambda c, s, f: finished.append((c, s, f)))

    worker.run()

    joined = "\n".join(logs)
    assert "  [DRY-RUN] would run surya OCR on: book.pdf" in joined
    assert "  [DRY-RUN] would inject PDF metadata into book.md" in joined
    assert "  [DRY-RUN] would generate EPUB: book.epub" in joined
    assert "Dry run — nothing was converted. Would convert: 1, would skip: 0." in joined
    assert finished == [(1, 0, 0)]
    assert calls == []                                # OCR never ran
    assert not (out_dir / ".progress.json").exists()  # nothing written


# ── Roadmap 118: cross-PDF parallelism (the `jobs` settings key) ────────────


def test_worker_jobs_two_converts_concurrently(monkeypatch, tmp_path):
    """Roadmap 118: jobs=2 dispatches two books' OCR concurrently — a
    barrier both workers must reach proves it (the serial path would break
    the barrier and fail both). Both convert, and the drain keeps the
    dispatch order and a monotonic overall bar."""
    app()
    src = tmp_path / "src"
    src.mkdir()
    pdf1 = touch_pdf(src / "a.pdf")
    pdf2 = touch_pdf(src / "b.pdf")
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    settings = {"parallel": 1, "dpi": 96, "keep_markdown": True, "jobs": 2}

    import pdfs_to_epub.pipeline as pipeline

    calls: list[Path] = []
    barrier = threading.Barrier(2, timeout=10)

    def fake_run_single_pdf(pdf_path, output_dir, parallel, dpi, cores, progress_cb=None, backend=None, lang="en", preserve_folders=True, max_hours=3.0):
        """Test helper: both OCR workers must be inside it at the same time."""
        calls.append(pdf_path)
        barrier.wait()  # BrokenBarrierError on timeout — the serial path fails both books
        md = write_md(output_dir, pdf_path.stem, "# OCR\n")
        return {"success": True, "path": str(md)}

    monkeypatch.setattr(pipeline, "run_single_pdf", fake_run_single_pdf)
    no_gui_epubs(gui, monkeypatch)
    worker = gui.ConversionWorker([pdf1, pdf2], out_dir, settings)
    logs: list[str] = []
    worker.log.connect(logs.append)
    overall: list[int] = []
    worker.overall_progress.connect(lambda d, t: overall.append(d))
    finished = []
    worker.finished.connect(lambda c, s, f: finished.append((c, s, f)))

    worker.run()

    assert finished == [(2, 0, 0)]              # both converted — the barrier was passed
    assert sorted(p.name for p in calls) == ["a.pdf", "b.pdf"]
    joined = "\n".join(logs)
    assert "Cross-PDF parallelism: 2 books concurrently" in joined  # the pool size is surfaced
    assert joined.index("[DONE] a.pdf") < joined.index("[DONE] b.pdf")  # drain = dispatch order
    assert overall == [1, 2]                    # monotonic, complete


def test_worker_completion_tick_per_completion(monkeypatch, tmp_path):
    """Roadmap 145: every completion advances the live counter and emits
    completion_tick with the new value — under jobs=2 each worker emits at
    its own completion (the app's ETA source for the live jobs>1 path).
    One emission per book, values 1..N exactly once (every book advances
    the queue exactly once); the drain-driven signals are untouched by it."""
    app()
    src = tmp_path / "src"
    src.mkdir()
    pdf1 = touch_pdf(src / "a.pdf")
    pdf2 = touch_pdf(src / "b.pdf")
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    settings = {"parallel": 1, "dpi": 96, "keep_markdown": True, "jobs": 2}

    import pdfs_to_epub.pipeline as pipeline

    def fake_run_single_pdf(pdf_path, output_dir, parallel, dpi, cores, progress_cb=None, backend=None, lang="en", preserve_folders=True, max_hours=3.0):
        """Test helper: instant OCR for both books."""
        md = write_md(output_dir, pdf_path.stem, "# OCR\n")
        return {"success": True, "path": str(md)}

    monkeypatch.setattr(pipeline, "run_single_pdf", fake_run_single_pdf)
    no_gui_epubs(gui, monkeypatch)
    worker = gui.ConversionWorker([pdf1, pdf2], out_dir, settings)
    ticks: list[int] = []
    worker.completion_tick.connect(ticks.append)
    finished = []
    worker.finished.connect(lambda c, s, f: finished.append((c, s, f)))

    worker.run()

    # The tick emits from the worker thread while run()'s drain runs on this
    # thread — Qt queues the delivery to the main thread's event loop (the
    # production app delivers it via its own loop). Flush it here.
    QApplication.processEvents()

    assert finished == [(2, 0, 0)]              # both converted
    assert sorted(ticks) == [1, 2]              # one emission per book, once each


def test_worker_completion_tick_on_resume_skip(worker_setup):
    """Roadmap 145: a dispatch-side resume skip (done-marked book with
    intact deliverables) bumps the live counter inline — the tick fires
    without any worker (the skip never dispatches one), carrying the new
    count. The mechanism the other inline skip sites share."""
    worker, calls, pdf, out_dir = worker_setup
    write_md(out_dir, pdf.stem, "# done\n")
    build_epub(pdf.parent / f"{pdf.stem}.epub")  # intact — the skip branch
    from pdfs_to_epub.progress import set_status
    set_status(out_dir, str(pdf.resolve()), "done")

    ticks: list[int] = []
    worker.completion_tick.connect(ticks.append)
    finished = []
    worker.finished.connect(lambda c, s, f: finished.append((c, s, f)))
    worker.run()

    assert finished == [(0, 1, 0)]  # skipped at dispatch
    assert calls == []              # OCR never invoked — no worker existed
    assert ticks == [1]             # the inline bump emitted the tick


def test_worker_pause_stops_dispatch_inflight_finishes(monkeypatch, tmp_path):
    """Roadmap 118: pause stops dispatch — the in-flight book finishes first.

    jobs=1: the first book's fake OCR pauses mid-flight and holds; the
    second book does not dispatch while pause holds (the dispatch boundary
    blocks); resume + release lets it convert — the between-files contract
    at the dispatch level."""
    app()
    src = tmp_path / "src"
    src.mkdir()
    pdf1 = touch_pdf(src / "a.pdf")
    pdf2 = touch_pdf(src / "b.pdf")
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    settings = {"parallel": 1, "dpi": 96, "keep_markdown": True, "jobs": 1}

    import pdfs_to_epub.pipeline as pipeline

    calls: list[Path] = []
    pause_seen = threading.Event()
    release = threading.Event()
    observations: dict[str, object] = {}

    def fake_run_single_pdf(pdf_path, output_dir, parallel, dpi, cores, progress_cb=None, backend=None, lang="en", preserve_folders=True, max_hours=3.0):
        """Test helper: the first book pauses mid-flight and holds."""
        calls.append(pdf_path)
        if pdf_path.name == "a.pdf":
            worker.pause()           # the user presses Pause while book 1 is in flight
            pause_seen.set()
            assert release.wait(10)  # the coordinator releases; bounded to avoid a CI hang
        md = write_md(output_dir, pdf_path.stem, "# OCR\n")
        return {"success": True, "path": str(md)}

    monkeypatch.setattr(pipeline, "run_single_pdf", fake_run_single_pdf)
    no_gui_epubs(gui, monkeypatch)
    worker = gui.ConversionWorker([pdf1, pdf2], out_dir, settings)
    finished = []
    worker.finished.connect(lambda c, s, f: finished.append((c, s, f)))

    def coordinate():
        """Observe the dispatch boundary under pause, then resume + release.

        While book 1 is in flight and pause holds, book 2 must not have
        dispatched (jobs=1 — the only slot is held by book 1); then clear
        pause and release the hold so book 2 converts."""
        assert pause_seen.wait(10)
        observations["calls_during_pause"] = list(calls)
        worker.resume()
        release.set()

    coord = threading.Thread(target=coordinate, daemon=True)
    coord.start()
    worker.run()
    coord.join(20)

    assert finished == [(2, 0, 0)]
    assert calls == [pdf1, pdf2]
    assert observations["calls_during_pause"] == [pdf1]  # book 2 waited at the boundary


def test_worker_cancel_at_boundary_still_drains_inflight(monkeypatch, tmp_path):
    """Roadmap 118: a cancel landing mid-flight breaks to the drain — the
    in-flight book's result is still handled (the CLI's B83 spirit), and the
    queued book never dispatches (it stays pending; a resume re-runs it)."""
    app()
    src = tmp_path / "src"
    src.mkdir()
    pdf1 = touch_pdf(src / "a.pdf")
    pdf2 = touch_pdf(src / "b.pdf")
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    settings = {"parallel": 1, "dpi": 96, "keep_markdown": True, "jobs": 1}

    import pdfs_to_epub.pipeline as pipeline

    calls: list[Path] = []

    def fake_run_single_pdf(pdf_path, output_dir, parallel, dpi, cores, progress_cb=None, backend=None, lang="en", preserve_folders=True, max_hours=3.0):
        """Test helper: the first book cancels mid-flight."""
        calls.append(pdf_path)
        if pdf_path.name == "a.pdf":
            worker.cancel()          # the user presses Cancel while book 1 is in flight
        md = write_md(output_dir, pdf_path.stem, "# OCR\n")
        return {"success": True, "path": str(md)}

    monkeypatch.setattr(pipeline, "run_single_pdf", fake_run_single_pdf)
    no_gui_epubs(gui, monkeypatch)
    worker = gui.ConversionWorker([pdf1, pdf2], out_dir, settings)
    logs: list[str] = []
    worker.log.connect(logs.append)
    finished = []
    worker.finished.connect(lambda c, s, f: finished.append((c, s, f)))

    worker.run()

    assert finished == [(1, 0, 0)]   # book 1 handled; book 2 never dispatched
    assert calls == [pdf1]           # the dispatch boundary honoured the cancel
    joined = "\n".join(logs)
    assert "Cancellation requested — stopping." in joined
    assert "[DONE] a.pdf" in joined  # the drain processed the in-flight book


def test_worker_lm_correction_backend_absent_warns(monkeypatch, tmp_path):
    """Roadmap 62/67: with the checkbox on and no backend (neither a remote
    endpoint nor mlx-lm), the worker warns in the log exactly as the CLI does
    and the queue stays untouched — never a failure."""
    import pdfs_to_epub.lm_correction as lm_mod

    monkeypatch.setattr(lm_mod, "make_lm_generate", lambda: None)
    ran = []
    monkeypatch.setattr(lm_mod, "run_lm_correction",
                        lambda *a, **k: ran.append((a, k)))
    worker, logs, _calls, _out, _pdf = _worker_env(monkeypatch, tmp_path,
                                                  lm_correct=True)
    worker.run()
    joined = "\n".join(logs)
    assert "no LM backend" in joined
    assert ran == []                                  # the stage was skipped


def test_worker_lm_correction_runs_stage_with_calibre_gating(monkeypatch, tmp_path):
    """Roadmap 62: with a backend present, the worker runs the item-48 pass
    over the queue — emit seam feeds the log, the Calibre push is gated on
    the settings' calibre flag (roadmap 61's convention), and dry runs skip
    the stage entirely."""
    import pdfs_to_epub.lm_correction as lm_mod

    monkeypatch.setattr(lm_mod, "make_lm_generate", lambda: (lambda p: p))
    calls: list[tuple] = []

    def fake_run(output_dir, generate, **kwargs):
        calls.append((output_dir, generate, kwargs))
        return {"corrected": 0}

    monkeypatch.setattr(lm_mod, "run_lm_correction", fake_run)

    # calibre off → no push seam (CLI parity). Phase-isolated directories:
    # _worker_env mkdirs its src/out, so each phase gets its own (pre-created)
    # tmp subfolder.
    (tmp_path / "phase-off").mkdir()
    worker, _logs, _calls, out_dir, _pdf = _worker_env(
        monkeypatch, tmp_path / "phase-off", lm_correct=True)
    worker.run()
    assert len(calls) == 1
    assert calls[0][0] == out_dir
    assert calls[0][2]["push_calibre"] is None
    assert callable(calls[0][2]["emit"])              # the GUI log seam

    # calibre on → push seam present
    calls.clear()
    (tmp_path / "phase-on").mkdir()
    worker2, _logs2, _calls2, _out2, _pdf2 = _worker_env(
        monkeypatch, tmp_path / "phase-on", settings_extra={"calibre": True},
        lm_correct=True)
    worker2.run()
    assert len(calls) == 1
    assert callable(calls[0][2]["push_calibre"])

    # dry run → the stage never fires
    calls.clear()
    (tmp_path / "phase-dry").mkdir()
    worker3, _logs3, _calls3, _out3, _pdf3 = _worker_env(
        monkeypatch, tmp_path / "phase-dry", dry_run=True, lm_correct=True)
    worker3.run()
    assert calls == []


def test_worker_dry_run_already_done_skips(monkeypatch, tmp_path):
    """Item 42: a fully-done file plans a skip, not a rebuild.

    The plan mirrors the GUI's own resume branch (both deliverables present
    + a done mark → skip entirely), not the CLI's already-converted wording.
    """
    app()
    worker, logs, calls, out_dir, pdf = _worker_env(monkeypatch, tmp_path, dry_run=True)
    md_file = worker._md_path_for(pdf)
    epub_file = worker._epub_path_for(pdf)
    md_file.parent.mkdir(parents=True, exist_ok=True)
    md_file.write_text("# done\n")
    epub_file.parent.mkdir(parents=True, exist_ok=True)
    build_epub(epub_file)  # real zip — integrity passes (roadmap 123)
    from pdfs_to_epub.progress import set_epub_done, set_status
    key = str(Path(pdf).resolve())  # the worker keys on the resolved path
    set_status(out_dir, key, "done")
    set_epub_done(out_dir, key, True)

    worker.run()

    joined = "\n".join(logs)
    assert "  [DRY-RUN] would skip (already done): book.pdf" in joined
    assert "Would convert: 0, would skip: 1" in joined
    assert calls == []


def test_worker_dry_run_epub_rebuild_plan(monkeypatch, tmp_path):
    """Item 42: md-present + EPUB-missing plans an EPUB-only rebuild (no OCR)."""
    app()
    worker, logs, calls, out_dir, pdf = _worker_env(monkeypatch, tmp_path, dry_run=True)
    md_file = worker._md_path_for(pdf)
    md_file.parent.mkdir(parents=True, exist_ok=True)
    md_file.write_text("# done\n")

    worker.run()

    joined = "\n".join(logs)
    assert "  [DRY-RUN] would rebuild EPUB only: book.pdf (OCR skipped — md exists)" in joined
    assert "Would convert: 1, would skip: 0" in joined
    assert calls == []


def test_worker_dry_run_skips_benchmark_row(monkeypatch, tmp_path):
    """Item 42: a dry run appends no benchmark history row (CLI parity: --dry-run skips it)."""
    app()
    # B62: assert the effect (no history file), not a mocked call — the old
    # test mocked _append_benchmark_row and asserted rows == [], which passes
    # when the method is never called AND misses writes through other paths.
    # Same pattern as test_worker_no_benchmark_row_by_default.
    worker, logs, hist = _benchmark_setup(monkeypatch, tmp_path, {"benchmark": True},
                                          dry_run=True)

    worker.run()

    assert not hist.exists()


# ── Roadmap 89: the per-book wall-time cap (GUI worker) ──────────────────────


def _abandon_worker_env(monkeypatch, tmp_path, dry_run=False, run_error=None,
                        settings_extra=None):
    """Shared worker scaffolding for the wall-time tests: one placeholder PDF,
    fake OCR (optionally raising `run_error`), fake EPUBs. `settings_extra`
    merges into the base settings (roadmap 96 — the cap tests pass a
    `max_hours` key). Returns (worker, logs, calls, out_dir, pdf)."""
    app()
    src = tmp_path / "src"
    src.mkdir()
    pdf = touch_pdf(src / "book.pdf")
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    settings = {"parallel": 1, "dpi": 96, "keep_markdown": True, "theme": "dark"}
    settings.update(settings_extra or {})

    import pdfs_to_epub.pipeline as pipeline

    calls = []

    def fake_run_single_pdf(pdf_path, output_dir, parallel, dpi, cores, progress_cb=None,
                            backend=None, lang="en", preserve_folders=True, max_hours=3.0):
        """Test helper: fake_run_single_pdf."""
        calls.append(pdf_path)
        if run_error is not None:
            raise run_error
        md = write_md(output_dir, pdf_path.stem, "# OCR\n")
        return {"success": True, "path": str(md)}

    monkeypatch.setattr(pipeline, "run_single_pdf", fake_run_single_pdf)
    no_gui_epubs(gui, monkeypatch)
    worker = gui.ConversionWorker([pdf], out_dir, settings, dry_run=dry_run)
    logs = []
    worker.log.connect(logs.append)
    return worker, logs, calls, out_dir, pdf


def test_worker_defers_abandoned_book(monkeypatch, tmp_path):
    """Roadmap 89: a book abandoned at the current cap is deferred on resume —
    counted as skipped (never failed), never dispatched, [ABANDONED] logged."""
    from pdfs_to_epub.progress import record_abandonment
    worker, logs, calls, out_dir, _pdf = _abandon_worker_env(monkeypatch, tmp_path)
    record_abandonment(out_dir, "book.pdf", 3.0)  # abandoned at the default cap

    finished = []
    worker.finished.connect(lambda c, s, f: finished.append((c, s, f)))
    worker.run()

    assert finished == [(0, 1, 0)]  # skipped, not failed
    assert calls == []              # OCR never invoked
    assert any("[ABANDONED]" in ln and "deferred at cap 3h" in ln for ln in logs)


def test_worker_dry_run_shows_abandon_deferral(monkeypatch, tmp_path):
    """Roadmap 89: the dry-run plan mirrors the abandon deferral branch —
    the plan says the book would be deferred at its recorded cap."""
    from pdfs_to_epub.progress import record_abandonment
    worker, logs, calls, out_dir, _pdf = _abandon_worker_env(monkeypatch, tmp_path, dry_run=True)
    record_abandonment(out_dir, "book.pdf", 3.0)

    finished = []
    worker.finished.connect(lambda c, s, f: finished.append((c, s, f)))
    worker.run()

    assert finished == [(0, 1, 0)]  # would skip
    assert calls == []
    assert any("[DRY-RUN] would defer" in ln and "abandoned at cap 3h" in ln for ln in logs)


def test_worker_records_abandonment_on_wall_time(monkeypatch, tmp_path):
    """Roadmap 89: when run_single_pdf raises WallTimeAbandoned the worker
    records the abandonment (status + cap, NO retry event — the manager-kill
    semantics), counts it as skipped (never failed), and logs [ABANDONED]."""
    from pdfs_to_epub.walltime_policy import WallTimeAbandoned
    worker, logs, calls, out_dir, _pdf = _abandon_worker_env(
        monkeypatch, tmp_path, run_error=WallTimeAbandoned("wall-time cap exceeded during OCR"))

    finished = []
    worker.finished.connect(lambda c, s, f: finished.append((c, s, f)))
    worker.run()

    assert finished == [(0, 1, 0)]  # skipped, not failed
    assert len(calls) == 1          # OCR was attempted
    from pdfs_to_epub.progress import load_abandon_caps, load_progress, load_retry_attempts
    assert load_progress(out_dir) == {"book.pdf": "abandoned"}
    assert load_abandon_caps(out_dir) == {"book.pdf": 3.0}
    assert load_retry_attempts(out_dir) == {}  # manager-kill semantics
    assert any("[ABANDONED]" in ln for ln in logs)


def test_worker_records_deferral_on_server_unhealthy(monkeypatch, tmp_path):
    """Roadmap 98: when run_single_pdf raises ServerUnhealthy the worker
    records the deferral (status "deferred", NO retry event — the outage is
    not the book's fault), counts it as skipped (never failed), and logs
    [DEFERRED]."""
    from pdfs_to_epub.server_health import ServerUnhealthy
    worker, logs, calls, out_dir, _pdf = _abandon_worker_env(
        monkeypatch, tmp_path, run_error=ServerUnhealthy("server unhealthy: /health unreachable"))

    finished = []
    worker.finished.connect(lambda c, s, f: finished.append((c, s, f)))
    worker.run()

    assert finished == [(0, 1, 0)]  # skipped, not failed
    assert len(calls) == 1          # OCR was attempted
    from pdfs_to_epub.progress import load_abandon_caps, load_progress, load_retry_attempts
    assert load_progress(out_dir) == {"book.pdf": "deferred"}
    assert load_abandon_caps(out_dir) == {}   # not an abandonment
    assert load_retry_attempts(out_dir) == {} # no retry event
    assert any("[DEFERRED]" in ln for ln in logs)


def test_worker_max_hours_settings_threads(monkeypatch, tmp_path):
    """Roadmap 96: the `max_hours` settings key replaces the GUI worker's
    hardcoded always-on cap — the value threads into run_single_pdf; an
    absent key keeps the default (DEFAULT_MAX_HOURS = 3.0); 0 passes
    through (the cap is disabled). Separate output dirs per case so each
    run dispatches fresh (a done mark would skip the second run)."""
    import pdfs_to_epub.pipeline as pipeline

    app()
    src = tmp_path / "src"
    src.mkdir()
    pdf = touch_pdf(src / "book.pdf")
    seen: list = []

    def spy(pdf_path, output_dir, parallel, dpi, cores, progress_cb=None, backend=None,
            lang="en", preserve_folders=True, max_hours=3.0):
        """Test helper: spy — record the wall-time cap the worker passes."""
        seen.append(max_hours)
        md = write_md(output_dir, pdf_path.stem, "# OCR\n")
        return {"success": True, "path": str(md)}

    monkeypatch.setattr(pipeline, "run_single_pdf", spy)
    no_gui_epubs(gui, monkeypatch)
    base = {"parallel": 1, "dpi": 96, "keep_markdown": True, "theme": "dark"}

    worker = gui.ConversionWorker([pdf], tmp_path / "out1", {**base, "max_hours": 5.0})
    worker.run()
    assert seen[-1] == 5.0  # the settings key threads into the OCR call

    seen.clear()
    worker = gui.ConversionWorker([pdf], tmp_path / "out2", dict(base))
    worker.run()
    assert seen[-1] == 3.0  # absent key — the always-on default

    seen.clear()
    worker = gui.ConversionWorker([pdf], tmp_path / "out3", {**base, "max_hours": 0})
    worker.run()
    assert seen[-1] == 0.0  # 0 passes through — the cap is disabled


def test_worker_abandonment_records_settings_cap(monkeypatch, tmp_path):
    """Roadmap 96: an abandonment records the settings cap — the abandon
    deferral and the record both ride the `max_hours` key, not the
    hardcoded default (the [ABANDONED] line carries it too)."""
    from pdfs_to_epub.progress import load_abandon_caps
    from pdfs_to_epub.walltime_policy import WallTimeAbandoned
    worker, logs, calls, out_dir, _pdf = _abandon_worker_env(
        monkeypatch, tmp_path,
        run_error=WallTimeAbandoned("wall-time cap spent"),
        settings_extra={"max_hours": 5.0})

    finished = []
    worker.finished.connect(lambda c, s, f: finished.append((c, s, f)))
    worker.run()

    assert finished == [(0, 1, 0)]              # skipped, never failed
    assert load_abandon_caps(out_dir) == {"book.pdf": 5.0}  # the settings cap recorded
    assert any("wall-time cap 5h" in ln for ln in logs)


def test_worker_page_band_filter(monkeypatch, tmp_path):
    """Roadmap 96: the `min_pages`/`max_pages` settings apply the CLI's
    page-count band to the picked list — the same pure filter over the
    item-70 count cache; out-of-band books are never dispatched and the
    band log line mirrors the CLI's shape."""
    import pdfs_to_epub.pipeline as pipeline
    import pdfs_to_epub.progress as progress_mod

    app()
    src = tmp_path / "src"
    src.mkdir()
    small = touch_pdf(src / "small.pdf")
    big = touch_pdf(src / "big.pdf")
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    calls = []

    def spy(pdf_path, output_dir, parallel, dpi, cores, progress_cb=None, backend=None,
            lang="en", preserve_folders=True, max_hours=3.0):
        """Test helper: spy — record the dispatched books."""
        calls.append(pdf_path.stem)
        md = write_md(output_dir, pdf_path.stem, "# OCR\n")
        return {"success": True, "path": str(md)}

    monkeypatch.setattr(pipeline, "run_single_pdf", spy)
    # The item-70 owner returns fixed counts — no PDF probing (hermetic).
    fixed = {small.resolve(): 5, big.resolve(): 500}
    monkeypatch.setattr(progress_mod, "page_counts_for",
                        lambda output, source, pdfs: {p.resolve(): fixed[p.resolve()]
                                                     for p in pdfs})
    no_gui_epubs(gui, monkeypatch)
    settings = {"parallel": 1, "dpi": 96, "keep_markdown": True, "theme": "dark",
                "min_pages": 10}
    worker = gui.ConversionWorker([small, big], out_dir, settings)
    logs = []
    worker.log.connect(logs.append)
    worker.run()

    assert calls == ["big"]  # 5 pp < 10 — filtered out; 500 pp — dispatched
    assert any("Page-count band (>= 10 pages): 1/2 PDF(s) selected." in ln
               for ln in logs)
    assert worker.no_work_reason == ""  # non-empty run — no empty-run reason


def test_worker_empty_run_reports_no_work_reason(monkeypatch, tmp_path):
    """A run whose discovery filters empty the picked list records the reason
    (no_work_reason, 2026-12-31) — the status bar surfaces it instead of the
    bare zero counts (the log console is hidden by default)."""
    import pdfs_to_epub.progress as progress_mod

    app()
    src = tmp_path / "src"
    src.mkdir()
    a = touch_pdf(src / "a.pdf")
    b = touch_pdf(src / "b.pdf")
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    # The item-70 owner returns fixed counts — no PDF probing (hermetic)
    monkeypatch.setattr(progress_mod, "page_counts_for",
                        lambda output, source, pdfs: {p.resolve(): 5 for p in pdfs})
    no_gui_epubs(gui, monkeypatch)
    settings = {"parallel": 1, "dpi": 96, "keep_markdown": True, "theme": "dark",
                "min_pages": 100}
    worker = gui.ConversionWorker([a, b], out_dir, settings)
    finished = []
    worker.finished.connect(lambda c, s, f: finished.append((c, s, f)))
    worker.run()

    assert finished == [(0, 0, 0)]
    assert worker.no_work_reason == (
        "0 of 2 PDF(s) matched — page-count band (>= 100 pages)")


def test_worker_max_size_filter(monkeypatch, tmp_path):
    """Roadmap 96: the `max_size` settings apply the CLI's file-size cap to
    the picked list — books over the ceiling are never dispatched and the
    cap log line mirrors the CLI's shape (a fixed whole-MB ceiling)."""
    import pdfs_to_epub.pipeline as pipeline

    app()
    src = tmp_path / "src"
    src.mkdir()
    small = touch_pdf(src / "small.pdf")
    big = src / "big.pdf"
    big.write_bytes(b"\x00" * (2 * 1024 * 1024))  # 2 MB — over a 1 MB cap
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    calls = []

    def spy(pdf_path, output_dir, parallel, dpi, cores, progress_cb=None, backend=None,
            lang="en", preserve_folders=True, max_hours=3.0):
        """Test helper: spy — record the dispatched books."""
        calls.append(pdf_path.stem)
        md = write_md(output_dir, pdf_path.stem, "# OCR\n")
        return {"success": True, "path": str(md)}

    monkeypatch.setattr(pipeline, "run_single_pdf", spy)
    no_gui_epubs(gui, monkeypatch)
    settings = {"parallel": 1, "dpi": 96, "keep_markdown": True, "theme": "dark",
                "max_size": 1}
    worker = gui.ConversionWorker([small, big], out_dir, settings)
    logs = []
    worker.log.connect(logs.append)
    worker.run()

    assert calls == ["small"]  # 2 MB > 1 MB cap — filtered out
    assert any("File-size cap (<= 1 MB, fixed): 1/2 PDF(s) selected." in ln
               for ln in logs)


# ── RepairWorker (roadmap 84 — the GUI surface for the CLI repair modes) ────

def test_repair_worker_markdown_mode_end_to_end(tmp_path):
    """Roadmap 84: the worker runs the real markdown repair runner — the
    emit seam streams the per-file table into the log signal, the finished
    signal carries the runner's summary, and the backup lands beside the
    file (the CLI's behaviour through the GUI's seam)."""
    md = tmp_path / "book.md"
    md.write_text("# Title\n\nSome  *badly*   fused  text here.\n\n<b>unclosed tag\n")
    worker = gui.RepairWorker("markdown", tmp_path, backup_ext="bak")
    logs: list[str] = []
    out: list[dict] = []
    worker.log.connect(logs.append)
    worker.finished.connect(out.append)
    worker.run()

    assert len(out) == 1 and out[0]["files"] == 1
    assert out[0]["repaired"] == 1 and out[0]["backups_written"] == 1
    assert any("Markdown repair" in line for line in logs)  # the table streamed
    assert (tmp_path / "book.bak").exists()                 # the CLI's backup rule


def test_repair_worker_plain_markdown_keeps_emphasis_raw(tmp_path):
    """Roadmap 147: the markdown worker threads plain_markdown to the runner
    — with it set, a hand-written tree below the legacy-emphasis gate keeps
    its **bold** raw (the emphasis-escape pass is skipped — the CLI's
    --plain-markdown behaviour through the GUI's seam); the default worker
    escapes the same content (the contrast pins the threading end-to-end on
    the real runner)."""
    text = "# Notes\n\n**FREDERIC J. HASKIN** wrote it.\n"
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    (raw_dir / "hand.md").write_text(text)
    worker = gui.RepairWorker("markdown", raw_dir, backup_ext=None,
                              plain_markdown=True)
    worker.run()
    assert "**FREDERIC J. HASKIN**" in (raw_dir / "hand.md").read_text()

    esc_dir = tmp_path / "esc"
    esc_dir.mkdir()
    (esc_dir / "hand.md").write_text(text)
    default_worker = gui.RepairWorker("markdown", esc_dir, backup_ext=None)
    default_worker.run()
    # The default path escapes the pair (one pair is below the
    # legacy-emphasis gate) — the contrast proves the keyword carried.
    assert "\\*\\*FREDERIC J. HASKIN\\*\\*" in (esc_dir / "hand.md").read_text()


def test_repair_worker_undo_mode_end_to_end(tmp_path):
    """Roadmap 103: the worker runs the real undo runner — the backup is
    restored onto its original and removed, the emit seam streams the table
    into the log signal, and the finished signal carries the runner's
    summary (the CLI's --undo behaviour through the GUI's seam)."""
    (tmp_path / "book.bak").write_text("# original\n")
    worker = gui.RepairWorker("undo", tmp_path, backup_ext="bak")
    logs: list[str] = []
    out: list[dict] = []
    worker.log.connect(logs.append)
    worker.finished.connect(out.append)
    worker.run()

    assert len(out) == 1 and out[0]["restored"] == 1
    assert out[0]["failed"] == 0
    assert (tmp_path / "book.md").read_text() == "# original\n"
    assert not (tmp_path / "book.bak").exists()      # the spent backup is removed
    assert any("Undo repairs" in line for line in logs)


def test_repair_worker_cancel_stops_between_files(tmp_path):
    """Roadmap 104: cancel() sets the event the runners check between files
    — a cancel before the pass starts stops it with a cancelled summary and
    zero records; the tree is untouched."""
    (tmp_path / "book.md").write_text(DIRTY)
    worker = gui.RepairWorker("markdown", tmp_path, backup_ext=None)
    out: list[dict] = []
    worker.finished.connect(out.append)
    worker.cancel()          # the event is set before run() — the seam holds
    worker.run()

    assert len(out) == 1 and out[0]["cancelled"] is True
    assert out[0]["files"] == 0
    assert (tmp_path / "book.md").read_text() == DIRTY   # nothing ran


def test_repair_worker_progress_signals(tmp_path):
    """Roadmap 108: the worker surfaces the runner's progress callback as
    file_started + overall_progress signals — at file i's start, i - 1
    files are complete (the ConversionWorker's observable sequence)."""
    (tmp_path / "a.md").write_text(DIRTY)
    (tmp_path / "b.md").write_text(DIRTY)
    worker = gui.RepairWorker("markdown", tmp_path, backup_ext=None)
    started: list[tuple[str, int]] = []
    overall: list[tuple[int, int]] = []
    worker.file_started.connect(lambda p, i: started.append((p, i)))
    worker.overall_progress.connect(lambda d, t: overall.append((d, t)))
    worker.run()

    assert [i for _, i in started] == [1, 2]           # in order
    assert all(t == 2 for _, t in overall)
    assert [d for d, _ in overall] == [0, 1]           # i-1 complete at i's start


def test_repair_worker_usage_error_reports_empty_summary(tmp_path):
    """A bad target (the resolver's ValueError) logs the error and finishes
    with an empty summary — the GUI surfaces it as a failure, never a raise
    (the CLI's usage-exit mapping through the worker)."""
    worker = gui.RepairWorker("markdown", tmp_path / "missing", backup_ext=None)
    logs: list[str] = []
    out: list[dict] = []
    worker.log.connect(logs.append)
    worker.finished.connect(out.append)
    worker.run()

    assert out == [{}]
    assert any(line.startswith("Error:") for line in logs)


def test_repair_worker_epub_mode_passes_modifiers(monkeypatch, tmp_path):
    """Roadmap 84: the EPUB mode dispatches run_fix_epub with the dialog's
    choices — rebuild/jobs/epubcheck/backup_ext/dry_run reach the runner
    unchanged (the CLI's --rebuild / --jobs / --no-epubcheck / --backup /
    --dry-run contract through the GUI)."""
    import pdfs_to_epub.repair as repair_mod

    captured: dict = {}

    def fake_run(path, **kw):
        """Test helper: fake_run — record the dispatch and return a fixed summary."""
        captured["path"] = path
        captured.update(kw)
        return {"files": 0, "findings_total": 0, "queued": 0}

    monkeypatch.setattr(repair_mod, "run_fix_epub", fake_run)
    worker = gui.RepairWorker("epub", tmp_path, backup_ext="orig",
                              dry_run=True, rebuild=True, jobs=4,
                              epubcheck=False)
    out: list[dict] = []
    worker.finished.connect(out.append)
    worker.run()

    assert captured["path"] == tmp_path
    assert captured["backup_ext"] == "orig"
    assert captured["dry_run"] is True
    assert captured["rebuild"] is True
    assert captured["jobs"] == 4
    assert captured["epubcheck"] is False
    assert out == [{"files": 0, "findings_total": 0, "queued": 0}]
