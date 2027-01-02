"""Hermetic tests for the extracted conversion-loop orchestrator (roadmap 27).

RunState/run_conversion are driven with injected callables — process_pdf,
make_epub_bg, wait_for_window, is_stopped — no monkeypatching (the point of
the extraction). The filesystem is real (tmp_path): progress bookkeeping,
resolve_resume, and set_status run for real, exactly as in production. The
behaviour pinned here is the former cli.main() loop body — the CLI
integration tests pin the same behaviour end-to-end through main(). The
roadmap-150 --epub-inline worker-side handoff (bounded launch, drain-time
fallback, stop-at-acquire deferral) is pinned here too.
"""

import json
import threading
import time
from pathlib import Path

from helpers import build_epub, make_pdf, touch_pdf

import pdfs_to_epub.surya_worker as surya_worker
from pdfs_to_epub.paths import epub_path_for, md_path_for
from pdfs_to_epub.progress import (
    init_resume,
    load_abandon_caps,
    load_page_counts,
    load_progress,
    load_retry_attempts,
    record_abandonment,
    set_status,
)
from pdfs_to_epub.run_state import RunConfig, RunState, _Heartbeat, run_conversion


def make_env(tmp_path, **over):
    """Build (config, source, output, emit_lines) with sane loop-test defaults.

    emit_lines collects the orchestrator's output so tests can pin the human
    lines; over rides any RunConfig field. The sink mirrors cli._emit's
    print(*a) semantics — including the zero-argument blank-line call.
    """
    source = tmp_path / "src"
    source.mkdir(exist_ok=True)
    output = tmp_path / "out"
    output.mkdir(exist_ok=True)
    emit_lines: list[str] = []

    def emit(*a, **k):
        """Test helper: emit — join the args like print(*a) would."""
        emit_lines.append(" ".join(str(x) for x in a))

    base = dict(source=source, output=output, parallel=1, dpi=96, cores=4,
                explicit_output=False, backend=object(), backend_name="surya",
                lang="en", preserve_folders=True, strict_epub=False,
                dry_run=False, verbose=False, page_range=None, force_ocr=False,
                jobs=1, window_end_hour=24, settings_start=None,
                emit=emit)
    base.update(over)
    return RunConfig(**base), source, output, emit_lines


def fake_process(result_factory):
    """Build a process_pdf fake (matching the pipeline signature) returning
    per-PDF results from result_factory; records the calls. Returns (fake, calls).
    """
    calls: list[Path] = []

    def fake(pdf, source_dir, output_dir, parallel, dpi, cpu_cores,
             explicit_output, dry_run=False, verbose=False, backend=None,
             lang="en", page_range=None, preserve_folders=True, force_ocr=False,
             consensus=False, layout=False, force=False, max_hours=3.0,
             allow_mount=False):
        """Test helper: fake — record and return the factory's result."""
        calls.append(Path(pdf))
        return result_factory(Path(pdf))

    return fake, calls


def fake_make(record):
    """Build a _make_epub_bg fake that records (md, epub, strict, cover, force)
    and returns a sentinel process (the tracker records it; nothing spawns).
    """
    def fake(md_file, epub_file, strict_epub=False, cover=None, force=False):
        """Test helper: fake — record the EPUB launch."""
        record.append((Path(md_file), Path(epub_file), strict_epub, cover, force))
        return object()  # sentinel: EpubJobTracker.add accepts any object

    return fake


def fake_wait(record, stop_after=None, stop_flag=None):
    """Build a _wait_for_window fake that records the call tuple; when
    stop_after=N the Nth call sets stop_flag["v"]=True (interrupt simulation).
    """
    def fake(window_end_hour, dry_run, count, total, skipped, start_hour=None):
        """Test helper: fake — record the window-wait invocation."""
        record.append((window_end_hour, dry_run, count, total, skipped, start_hour))
        if stop_after is not None and stop_flag is not None and len(record) == stop_after:
            stop_flag["v"] = True

    return fake


def test_converted_path_counters_and_progress(tmp_path):
    """Converted result: counters, per_pdf entry with measured seconds, EPUB
    tracking, markdown tracking, progress done, and the human [CONVERT] line.
    """
    cfg, source, output, emit_lines = make_env(tmp_path)
    pdf = touch_pdf(source / "book.pdf")
    md = md_path_for(output, source, pdf, True)  # not on disk pre-run — the OCR creates it
    epub = epub_path_for(pdf, source, output, False, True)

    def result_factory(p):
        """Test helper: result_factory — a converted result."""
        return {"status": "converted", "rel_path": p.name, "stem": p.stem,
                "md_file": str(md), "epub_file": str(epub), "already_converted": False}

    fake, calls = fake_process(result_factory)
    make_calls: list = []
    wait_calls: list = []
    state = RunState(cfg)
    run_conversion(state, [pdf], {}, {}, is_stopped=lambda: False,
                   process_pdf=fake, make_epub_bg=fake_make(make_calls),
                   wait_for_window=fake_wait(wait_calls))
    assert state.count == 1 and state.window_count == 1 and state.total_converted == 1
    assert state.failures == []
    entry = state.per_pdf[0]
    assert entry["pdf"] == "book.pdf" and entry["status"] == "converted"
    assert isinstance(entry["seconds"], float)  # measured around the worker (item 20)
    assert state.tracked_epubs["book.pdf"] == Path(epub)
    assert state.generated_markdowns == [Path(md)]
    assert load_progress(output).get("book.pdf") == "done"  # portable rel key (roadmap 64)
    assert len(make_calls) == 1  # the EPUB job was launched for the converted file
    assert any("[CONVERT] book.pdf" in line for line in emit_lines)


# ── Roadmap 150: --epub-inline worker-side handoff ────────────────────────────

def _converted_result(p, md, epub):
    """Test helper: a converted result dict (the inline-handoff tests)."""
    return {"status": "converted", "rel_path": p.name, "stem": p.stem,
            "md_file": str(md), "epub_file": str(epub), "already_converted": False}


def test_epub_inline_handoff_launches_once_no_relaunch(tmp_path):
    """Roadmap 150: --epub-inline — the worker-side handoff launches the book's
    EPUB; the drain reads the outcome after the join and does not relaunch
    (exactly-once). Counters, tracking, and the [CONVERT] line are unchanged."""
    cfg, source, output, emit_lines = make_env(tmp_path, epub_inline=True)
    pdf = touch_pdf(source / "book.pdf")
    md = md_path_for(output, source, pdf, True)
    epub = epub_path_for(pdf, source, output, False, True)

    fake, calls = fake_process(lambda p: _converted_result(p, md, epub))
    make_calls: list = []
    state = RunState(cfg)
    run_conversion(state, [pdf], {}, {}, is_stopped=lambda: False,
                   process_pdf=fake, make_epub_bg=fake_make(make_calls),
                   wait_for_window=fake_wait([]))
    assert len(make_calls) == 1               # launched once (handoff) — no drain relaunch
    assert state._inline_epub[str(pdf)] == "launched"
    assert state.count == 1 and state.total_converted == 1
    assert state.tracked_epubs["book.pdf"] == Path(epub)
    assert state.generated_markdowns == [Path(md)]
    assert any("[CONVERT] book.pdf" in line for line in emit_lines)


def test_epub_inline_off_drains_as_before(tmp_path):
    """Roadmap 150: the default (flag off) is unchanged — the worker never
    hands off; the drain-time batching launches every EPUB exactly once."""
    cfg, source, output, emit_lines = make_env(tmp_path)   # no epub_inline — default False
    pdf = touch_pdf(source / "book.pdf")
    md = md_path_for(output, source, pdf, True)
    epub = epub_path_for(pdf, source, output, False, True)

    fake, calls = fake_process(lambda p: _converted_result(p, md, epub))
    make_calls: list = []
    state = RunState(cfg)
    run_conversion(state, [pdf], {}, {}, is_stopped=lambda: False,
                   process_pdf=fake, make_epub_bg=fake_make(make_calls),
                   wait_for_window=fake_wait([]))
    assert state._inline_epub == {}           # the handoff never ran
    assert len(make_calls) == 1               # the drain launched it (unchanged shape)


def test_epub_inline_overlaps_ocr(tmp_path):
    """Roadmap 150: the handoff runs on the worker thread — book B's EPUB
    launches while book A's OCR is still in flight (the overlap the flag
    buys). The order recording pins it: make-b lands before A's OCR completes."""
    cfg, source, output, emit_lines = make_env(tmp_path, epub_inline=True, jobs=2)
    a = touch_pdf(source / "a.pdf")
    b = touch_pdf(source / "b.pdf")
    release = threading.Event()
    order: list[str] = []

    def process(pdf, source_dir, output_dir, parallel, dpi, cpu_cores,
                explicit_output, dry_run=False, verbose=False, backend=None,
                lang="en", page_range=None, preserve_folders=True, force_ocr=False,
                consensus=False, layout=False, force=False, max_hours=3.0,
                allow_mount=False):
        """Test helper: process — A blocks until B's handoff releases it."""
        p = Path(pdf)
        order.append(f"ocr-{p.stem}")
        if p.stem == "a":
            release.wait(5)
            order.append("ocr-a-done")
        return _converted_result(p, md_path_for(output, source, p, True),
                                 epub_path_for(p, source, output, False, True))

    def make_rec(md_file, epub_file, strict_epub=False, cover=None, force=False):
        """Test helper: make_rec — record the launch; B's launch releases A."""
        order.append(f"make-{Path(md_file).stem}")
        if Path(md_file).stem == "b":
            release.set()
        return object()

    state = RunState(cfg)
    run_conversion(state, [a, b], {}, {}, is_stopped=lambda: False,
                   process_pdf=process, make_epub_bg=make_rec,
                   wait_for_window=fake_wait([]))
    # B's EPUB launched while A's OCR was still in flight (the overlap), and
    # every book launched exactly once (handoff + drain no-relaunch).
    assert order.index("make-b") < order.index("ocr-a-done")
    assert order.count("make-a") == 1 and order.count("make-b") == 1
    assert state.count == 2 and state.total_converted == 2


def test_epub_inline_handoff_failure_falls_back_to_drain(tmp_path):
    """Roadmap 150: a handoff failure records "drain" — the drain's fallback
    launches as it would without the flag (exactly-once preserved)."""
    cfg, source, output, emit_lines = make_env(tmp_path, epub_inline=True)
    pdf = touch_pdf(source / "book.pdf")
    md = md_path_for(output, source, pdf, True)
    epub = epub_path_for(pdf, source, output, False, True)
    record: list = []

    def flaky_make(md_file, epub_file, strict_epub=False, cover=None, force=False):
        """Test helper: flaky_make — raise once (the handoff), succeed after."""
        record.append((Path(md_file), Path(epub_file)))
        if len(record) == 1:
            raise OSError("launch failed")
        return object()

    fake, calls = fake_process(lambda p: _converted_result(p, md, epub))
    state = RunState(cfg)
    run_conversion(state, [pdf], {}, {}, is_stopped=lambda: False,
                   process_pdf=fake, make_epub_bg=flaky_make,
                   wait_for_window=fake_wait([]))
    assert state._inline_epub[str(pdf)] == "drain"
    assert len(record) == 2               # handoff raised + the drain launched
    assert state.count == 1 and state.total_converted == 1
    assert state.tracked_epubs["book.pdf"] == Path(epub)


def test_epub_inline_existing_epub_records_skipped(tmp_path):
    """Roadmap 150: the handoff's launch skips an existing EPUB (None handle)
    — the outcome records "skipped" and the drain does not relaunch."""
    cfg, source, output, emit_lines = make_env(tmp_path, epub_inline=True)
    pdf = touch_pdf(source / "book.pdf")
    md = md_path_for(output, source, pdf, True)
    epub = epub_path_for(pdf, source, output, False, True)
    record: list = []

    def none_make(md_file, epub_file, strict_epub=False, cover=None, force=False):
        """Test helper: none_make — the exists-skip shape (None handle)."""
        record.append(Path(epub_file))
        return None

    fake, calls = fake_process(lambda p: _converted_result(p, md, epub))
    state = RunState(cfg)
    run_conversion(state, [pdf], {}, {}, is_stopped=lambda: False,
                   process_pdf=fake, make_epub_bg=none_make,
                   wait_for_window=fake_wait([]))
    assert state._inline_epub[str(pdf)] == "skipped"
    assert len(record) == 1                # no drain relaunch
    assert state.tracked_epubs["book.pdf"] == Path(epub)
    assert state.count == 1


def test_epub_inline_stop_at_acquire_defers_to_drain(tmp_path):
    """Roadmap 150: a stop request observed at the handoff's bounded acquire
    defers the launch to the drain-time fallback — the outcome records
    "drain" and the drain launches exactly once. The two EPUB slots stay
    occupied by blocking launches while the third book's handoff waits."""
    cfg, source, output, emit_lines = make_env(tmp_path, epub_inline=True, jobs=1)
    pdfs = [touch_pdf(source / n) for n in ("a.pdf", "b.pdf", "c.pdf")]
    stop = {"v": False}
    release = threading.Event()
    record: list[str] = []

    def quick_process(pdf, *a, **k):
        """Test helper: quick_process — every book converts immediately; book
        c's conversion first waits until b's handoff has taken its EPUB slot
        (make-b recorded), so c's handoff always finds both slots occupied and
        the stop-at-acquire deferral is deterministic (B115: without the gate,
        c's worker can race b's handoff for the second slot, or the dispatch
        loop's stop probe can break before c is dispatched at all)."""
        p = Path(pdf)
        if p.stem == "c":
            deadline = time.time() + 5
            while time.time() < deadline and "make-b" not in record:
                time.sleep(0.01)
            record.append("conv-c")
        return _converted_result(p, md_path_for(output, source, p, True),
                                 epub_path_for(p, source, output, False, True))

    def blocking_make(md_file, epub_file, strict_epub=False, cover=None, force=False):
        """Test helper: blocking_make — the first two launches hold the EPUB
        slots until released; later calls (the drain's fallback) return."""
        stem = Path(md_file).stem
        record.append(f"make-{stem}")
        if stem in ("a", "b"):
            release.wait(5)
        return object()

    state = RunState(cfg)

    def run():
        """Test helper: run — drive the loop on its own thread so the test can
        observe the mid-run handoff state (the stop flag is set between)."""
        run_conversion(state, pdfs, {}, {}, is_stopped=lambda: stop["v"],
                       process_pdf=quick_process, make_epub_bg=blocking_make,
                       wait_for_window=fake_wait([]))

    t = threading.Thread(target=run, daemon=True)
    t.start()
    # Wait until both EPUB slots are occupied (a and b launched, both blocked)
    # AND book c has passed the dispatch loop's stop probe (conv-c — recorded
    # after b's handoff holds its slot, B115). The stop may then land without
    # racing the loop-level probe (run_state.py's `if is_stopped(): break`) or
    # the EPUB-slot ordering — c's handoff always finds both slots occupied
    # and observes the stop at the bounded acquire → "drain".
    deadline = time.time() + 5
    while time.time() < deadline and not ("make-a" in record and "make-b" in record
                                          and "conv-c" in record):
        time.sleep(0.01)
    assert "make-a" in record and "make-b" in record
    assert "conv-c" in record
    # Stop lands; release the two blocking launches — the third handoff
    # acquires a free slot and observes the stop → "drain".
    stop["v"] = True
    release.set()
    t.join(20)
    assert not t.is_alive()
    assert state._inline_epub[str(pdfs[0])] == "launched"
    assert state._inline_epub[str(pdfs[1])] == "launched"
    assert state._inline_epub[str(pdfs[2])] == "drain"
    assert record.count("make-c") == 1    # the drain's fallback launched it once


def test_chunk_progress_hook_wired_to_emit_seam(tmp_path):
    """Roadmap 100: run_conversion wires the chunk-boundary progress hook
    to the run's emit seam and clears it in the finally — the CLI's long
    books emit [HEARTBEAT] in-flight lines; every other caller (the GUI
    worker, the stage-chain entry points) leaves the hook unset — silent."""
    cfg, source, output, emit_lines = make_env(tmp_path)
    pdf = touch_pdf(source / "book.pdf")
    md = md_path_for(output, source, pdf, True)  # not on disk pre-run — the OCR creates it
    epub = epub_path_for(pdf, source, output, False, True)
    seen: list = []

    def recording_process(pdf_arg, *a, **k):
        """Test helper: fake — record the hook visible during the OCR."""
        seen.append(surya_worker._progress_hook)
        return {"status": "converted", "rel_path": Path(pdf_arg).name,
                "stem": Path(pdf_arg).stem, "md_file": str(md),
                "epub_file": str(epub), "already_converted": False}

    make_calls: list = []
    wait_calls: list = []
    state = RunState(cfg)
    run_conversion(state, [pdf], {}, {}, is_stopped=lambda: False,
                   process_pdf=recording_process, make_epub_bg=fake_make(make_calls),
                   wait_for_window=fake_wait(wait_calls))
    assert seen == [cfg.emit]                    # installed during the run
    assert surya_worker._progress_hook is None   # cleared in the finally


def test_liveness_tracker_wired_and_records(tmp_path):
    """Roadmap 132: run_conversion installs the liveness tracker around the
    run and clears it in the finally; the emitter writes one [LIVENESS]
    record per interval to <output>/.liveness.jsonl and emits the same line
    through the emit seam. The fake process_pdf feeds no chunk events, so
    the records read no-data — this pins the wiring (install/clear/file/
    seam); the event flow is pinned in test_surya_checkpoint.py and the
    verdict logic in test_liveness.py."""
    cfg, source, output, emit_lines = make_env(tmp_path, liveness_interval=0.05)
    pdf = touch_pdf(source / "book.pdf")
    md = md_path_for(output, source, pdf, True)  # not on disk pre-run — the OCR creates it
    epub = epub_path_for(pdf, source, output, False, True)
    seen: list = []

    def recording_process(pdf_arg, *a, **k):
        """Test helper: fake — record the tracker visible during the OCR and
        hold the run open long enough for a few liveness records to land."""
        seen.append(surya_worker._liveness_tracker)
        time.sleep(0.2)
        return {"status": "converted", "rel_path": Path(pdf_arg).name,
                "stem": Path(pdf_arg).stem, "md_file": str(md),
                "epub_file": str(epub), "already_converted": False}

    make_calls: list = []
    wait_calls: list = []
    state = RunState(cfg)
    run_conversion(state, [pdf], {}, {}, is_stopped=lambda: False,
                   process_pdf=recording_process, make_epub_bg=fake_make(make_calls),
                   wait_for_window=fake_wait(wait_calls))
    assert len(seen) == 1 and seen[0] is not None       # installed during the run
    assert surya_worker._liveness_tracker is None       # cleared in the finally
    status_file = output / ".liveness.jsonl"
    assert status_file.exists()
    lines = status_file.read_text(encoding="utf-8").strip().splitlines()
    assert lines                                        # records were written
    for line in lines:
        assert line.startswith("[LIVENESS] ")
        rec = json.loads(line[len("[LIVENESS] "):])
        assert rec["verdict"] == "no-data"              # no chunk events fed
        assert rec["book"] is None
    assert any(line.startswith("[LIVENESS] ") for line in emit_lines)


def test_liveness_disabled_by_zero_interval(tmp_path):
    """Roadmap 132: liveness_interval <= 0 disables the telemetry thread —
    no tracker installed, no status file, no [LIVENESS] lines (the escape
    hatch, like the heartbeat's <= 0 disable)."""
    cfg, source, output, emit_lines = make_env(tmp_path, liveness_interval=0)
    pdf = touch_pdf(source / "book.pdf")
    md = md_path_for(output, source, pdf, True)
    epub = epub_path_for(pdf, source, output, False, True)

    def quiet_process(pdf_arg, *a, **k):
        """Test helper: fake — a converted result."""
        return {"status": "converted", "rel_path": Path(pdf_arg).name,
                "stem": Path(pdf_arg).stem, "md_file": str(md),
                "epub_file": str(epub), "already_converted": False}

    make_calls: list = []
    wait_calls: list = []
    state = RunState(cfg)
    run_conversion(state, [pdf], {}, {}, is_stopped=lambda: False,
                   process_pdf=quiet_process, make_epub_bg=fake_make(make_calls),
                   wait_for_window=fake_wait(wait_calls))
    assert surya_worker._liveness_tracker is None
    assert not (output / ".liveness.jsonl").exists()
    assert not any(line.startswith("[LIVENESS] ") for line in emit_lines)


def test_live_converted_status_written_and_drain_flips_to_done(tmp_path, monkeypatch):
    """Roadmap 124: a converted book gets the live 'converted' status when
    its OCR finishes (mid-run, in the worker — before the drain), and the
    drain's handle() still flips it to 'done' when the EPUB lands. The
    resume-skip stays keyed off 'done': the converted write is recorded
    strictly before the done write and the final file shows 'done'. The
    recording wrapper runs the real set_status (the filesystem stays real —
    the only seam is the recording)."""
    cfg, source, output, emit_lines = make_env(tmp_path)
    pdf = touch_pdf(source / "book.pdf")
    md = md_path_for(output, source, pdf, True)
    epub = epub_path_for(pdf, source, output, False, True)

    from pdfs_to_epub import run_state as run_state_module
    real_set = run_state_module.set_status
    writes: list[tuple[str, str]] = []

    def recording_set(output_dir, key, status, reason=None):
        """Test helper: record the write, then run the real set_status."""
        writes.append((key, status))
        return real_set(output_dir, key, status, reason)

    monkeypatch.setattr(run_state_module, "set_status", recording_set)

    converted_process, _ = fake_process(
        lambda p: {"status": "converted", "rel_path": p.name, "stem": p.stem,
                   "md_file": str(md), "epub_file": str(epub),
                   "already_converted": False})
    make_calls: list = []
    wait_calls: list = []
    state = RunState(cfg)
    run_conversion(state, [pdf], {}, {}, is_stopped=lambda: False,
                   process_pdf=converted_process, make_epub_bg=fake_make(make_calls),
                   wait_for_window=fake_wait(wait_calls))
    assert ("book.pdf", "converted") in writes   # the live mid-run write
    assert ("book.pdf", "done") in writes        # the drain's flip
    assert ([s for (_, s) in writes].index("converted")
            < [s for (_, s) in writes].index("done"))
    assert load_progress(output) == {"book.pdf": "done"}  # the skip stays keyed off done


def test_no_converted_status_for_failed_result(tmp_path, monkeypatch):
    """Roadmap 124: the live write fires only for converted results — a
    failed book records its terminal failure through the retry-cap owner,
    never the live 'converted' status."""
    cfg, source, output, emit_lines = make_env(tmp_path)
    pdf = touch_pdf(source / "book.pdf")
    md = md_path_for(output, source, pdf, True)
    epub = epub_path_for(pdf, source, output, False, True)

    from pdfs_to_epub import run_state as run_state_module
    real_set = run_state_module.set_status
    writes: list[tuple[str, str]] = []

    def recording_set(output_dir, key, status, reason=None):
        """Test helper: record the write, then run the real set_status."""
        writes.append((key, status))
        return real_set(output_dir, key, status, reason)

    monkeypatch.setattr(run_state_module, "set_status", recording_set)

    failed_process, _ = fake_process(
        lambda p: {"status": "failed", "rel_path": p.name, "stem": p.stem,
                   "md_file": str(md), "epub_file": str(epub),
                   "already_converted": False, "error": "OCR boom"})
    make_calls: list = []
    wait_calls: list = []
    state = RunState(cfg)
    run_conversion(state, [pdf], {}, {}, is_stopped=lambda: False,
                   process_pdf=failed_process, make_epub_bg=fake_make(make_calls),
                   wait_for_window=fake_wait(wait_calls))
    assert not any(s == "converted" for (_, s) in writes)
    assert load_progress(output)["book.pdf"] in ("failed", "retries-exhausted")


def test_live_converted_write_is_best_effort(tmp_path, monkeypatch):
    """Roadmap 124: the live write is best-effort — a raising set_status on
    the 'converted' status never kills the worker or the run (the drain's
    done write still lands through the real path)."""
    cfg, source, output, emit_lines = make_env(tmp_path)
    pdf = touch_pdf(source / "book.pdf")
    md = md_path_for(output, source, pdf, True)
    epub = epub_path_for(pdf, source, output, False, True)

    from pdfs_to_epub import run_state as run_state_module
    real_set = run_state_module.set_status

    def flaky_set(output_dir, key, status, reason=None):
        """Test helper: raise on the live status, pass through everything else."""
        if status == "converted":
            raise RuntimeError("boom")
        return real_set(output_dir, key, status, reason)

    monkeypatch.setattr(run_state_module, "set_status", flaky_set)

    converted_process, calls = fake_process(
        lambda p: {"status": "converted", "rel_path": p.name, "stem": p.stem,
                   "md_file": str(md), "epub_file": str(epub),
                   "already_converted": False})
    make_calls: list = []
    wait_calls: list = []
    state = RunState(cfg)
    run_conversion(state, [pdf], {}, {}, is_stopped=lambda: False,
                   process_pdf=converted_process, make_epub_bg=fake_make(make_calls),
                   wait_for_window=fake_wait(wait_calls))
    assert len(calls) == 1                    # the worker ran (not killed)
    assert len(make_calls) == 1               # the drain processed the result
    assert load_progress(output) == {"book.pdf": "done"}  # the done write landed


def test_worker_tracks_live_converted_at_the_status_write(tmp_path, monkeypatch):
    """Roadmap 125: the worker adds the rel_path to live_converted at the
    live status-write site, BEFORE set_status runs — the heartbeat's
    in-memory mirror is populated by the time the 'converted' write lands,
    and the drain's flip discards it (the set is empty after the run)."""
    cfg, source, output, emit_lines = make_env(tmp_path)
    pdf = touch_pdf(source / "book.pdf")
    md = md_path_for(output, source, pdf, True)
    epub = epub_path_for(pdf, source, output, False, True)

    from pdfs_to_epub import run_state as run_state_module
    real_set = run_state_module.set_status
    holder: dict = {}
    memberships: list[bool] = []

    def recording_set(output_dir, key, status, reason=None):
        """Test helper: record whether live_converted already holds the key
        at the moment of a 'converted' write, then run the real set_status."""
        st = holder.get("state")
        if st is not None and status == "converted":
            memberships.append(key in st.live_converted)
        return real_set(output_dir, key, status, reason)

    monkeypatch.setattr(run_state_module, "set_status", recording_set)

    converted_process, _ = fake_process(
        lambda p: {"status": "converted", "rel_path": p.name, "stem": p.stem,
                   "md_file": str(md), "epub_file": str(epub),
                   "already_converted": False})
    state = RunState(cfg)
    holder["state"] = state
    run_conversion(state, [pdf], {}, {}, is_stopped=lambda: False,
                   process_pdf=converted_process, make_epub_bg=fake_make([]),
                   wait_for_window=fake_wait([]))
    assert memberships == [True]              # tracked before the write landed
    assert state.live_converted == set()      # the drain's flip discarded it


def test_live_tracking_survives_a_raising_status_write(tmp_path, monkeypatch):
    """Roadmap 125: the live_converted add happens before set_status — a
    raising 'converted' write (the best-effort contract of roadmap 124)
    never loses the in-memory count the heartbeat reads."""
    cfg, source, output, emit_lines = make_env(tmp_path)
    pdf = touch_pdf(source / "book.pdf")
    md = md_path_for(output, source, pdf, True)
    epub = epub_path_for(pdf, source, output, False, True)

    from pdfs_to_epub import run_state as run_state_module
    real_set = run_state_module.set_status
    holder: dict = {}
    seen_at_raise: list[bool] = []

    def flaky_set(output_dir, key, status, reason=None):
        """Test helper: record the live_converted membership, then raise on
        the live 'converted' write (everything else passes through)."""
        if status == "converted":
            st = holder.get("state")
            seen_at_raise.append(st is not None and key in st.live_converted)
            raise RuntimeError("boom")
        return real_set(output_dir, key, status, reason)

    monkeypatch.setattr(run_state_module, "set_status", flaky_set)

    converted_process, calls = fake_process(
        lambda p: {"status": "converted", "rel_path": p.name, "stem": p.stem,
                   "md_file": str(md), "epub_file": str(epub),
                   "already_converted": False})
    state = RunState(cfg)
    holder["state"] = state
    run_conversion(state, [pdf], {}, {}, is_stopped=lambda: False,
                   process_pdf=converted_process, make_epub_bg=fake_make([]),
                   wait_for_window=fake_wait([]))
    assert seen_at_raise == [True]            # counted despite the raising write
    assert len(calls) == 1                    # the worker survived


def test_handle_converted_flip_moves_live_count_to_drained(tmp_path):
    """Roadmap 125: handle()'s converted branch discards the live-tracking
    entry as it flips the book to done — the heartbeat's
    total_converted + len(live_converted) counts the book exactly once
    across the flip (no double count)."""
    cfg, source, output, emit_lines = make_env(tmp_path)
    pdf = touch_pdf(source / "book.pdf")
    md = md_path_for(output, source, pdf, True)
    epub = epub_path_for(pdf, source, output, False, True)

    state = RunState(cfg)
    state.live_converted.add("book.pdf")
    key = "book.pdf"
    state._results[key] = {"status": "converted", "rel_path": "book.pdf",
                           "stem": "book", "md_file": str(md),
                           "epub_file": str(epub), "already_converted": False}
    make_calls: list = []
    state.handle(pdf, key, fake_make(make_calls))
    assert state.live_converted == set()      # the live entry is dropped
    assert state.total_converted == 1         # counted by the drain now
    assert load_progress(output) == {"book.pdf": "done"}
    assert len(make_calls) == 1               # the EPUB build launched once


def test_bench_file_fires_on_converted_only(tmp_path):
    """Roadmap 63: the per-file benchmark recorder fires as (pdf, rel_path,
    seconds) after each converted file; failed files record nothing (the
    run-end row carries them). Since roadmap 69 (option (a)) the row is
    recorded by the worker at completion, not by handle() at drain — this test
    pins that a full run records exactly one row per converted file (no
    double-write from handle()). The None default (the other callers) stays
    untouched — every other test in this file runs with it."""
    calls: list = []
    cfg, source, output, emit_lines = make_env(
        tmp_path, bench_file=lambda p, r, s: calls.append((Path(p), r, s)))
    good = touch_pdf(source / "book.pdf")
    bad = touch_pdf(source / "bad.pdf")
    md = md_path_for(output, source, good, True)
    epub = epub_path_for(good, source, output, False, True)

    def result_factory(p):
        """Test helper: result_factory — converted for book.pdf, failed for bad.pdf."""
        if p.name == "book.pdf":
            return {"status": "converted", "rel_path": p.name, "stem": p.stem,
                    "md_file": str(md), "epub_file": str(epub), "already_converted": False}
        return {"status": "failed", "rel_path": p.name, "stem": p.stem,
                "md_file": "", "epub_file": "", "already_converted": False,
                "error": "OCR boom"}

    fake, _calls = fake_process(result_factory)
    state = RunState(cfg)
    run_conversion(state, [good, bad], {}, {}, is_stopped=lambda: False,
                   process_pdf=fake, make_epub_bg=fake_make([]),
                   wait_for_window=fake_wait([]))
    assert [r for _, r, _ in calls] == ["book.pdf"]  # only the converted file fired
    p, rel, secs = calls[0]
    assert p == good and rel == "book.pdf"
    assert isinstance(secs, float)  # the worker-measured duration (item 20)


def test_keyboard_interrupt_during_dispatch_still_drains(tmp_path):
    """B83: a KeyboardInterrupt landing on the dispatch semaphore wait (Ctrl-C
    during a huge book — the signal handlers only cover the window sleep) breaks
    to the drain instead of propagating raw: the in-flight job keeps its done
    mark + bench row + EPUB tracking, and progress is flushed. The interrupted
    pdf stays pending — resume re-runs it from scratch."""
    bench_calls: list = []
    cfg, source, output, emit_lines = make_env(
        tmp_path, bench_file=lambda p, r, s: bench_calls.append((Path(p), r, s)))
    a = touch_pdf(source / "a.pdf")
    b = touch_pdf(source / "b.pdf")
    md = md_path_for(output, source, a, True)
    epub = epub_path_for(a, source, output, False, True)

    def result_factory(p):
        """Test helper: result_factory — a converted result for a.pdf."""
        return {"status": "converted", "rel_path": p.name, "stem": p.stem,
                "md_file": str(md), "epub_file": str(epub), "already_converted": False}

    fake, _calls = fake_process(result_factory)
    make_calls: list = []
    state = RunState(cfg)
    real_dispatch = state.dispatch
    dispatch_n = {"n": 0}

    def dispatch(pdf, key, fn):
        """Test helper: dispatch — honours the bool contract (B106): delegates
        the first call, then raises KeyboardInterrupt on the second (simulating
        Ctrl-C on the semaphore wait while the first book is in flight)."""
        dispatch_n["n"] += 1
        if dispatch_n["n"] == 2:
            raise KeyboardInterrupt
        return real_dispatch(pdf, key, fn)

    state.dispatch = dispatch
    run_conversion(state, [a, b], {}, {}, is_stopped=lambda: False,
                   process_pdf=fake, make_epub_bg=fake_make(make_calls),
                   wait_for_window=fake_wait([]))
    # a.pdf went through the drain: done mark, bench row, EPUB tracking.
    assert load_progress(output).get("a.pdf") == "done"
    assert [r for _, r, _ in bench_calls] == ["a.pdf"]
    assert state.tracked_epubs.get("a.pdf") == Path(epub)
    assert len(make_calls) == 1
    assert any("[CONVERT] a.pdf" in line for line in emit_lines)
    # b.pdf was marked pending before its dispatch and never ran.
    assert load_progress(output).get("b.pdf") == "pending"


def test_dispatch_returns_false_when_stop_precedes(tmp_path):
    """B106: a stop request already set when dispatch runs returns False
    without taking a worker slot — the loop breaks to the drain and the pdf
    stays "pending" (resume re-runs it). The slot is demonstrably untaken:
    the very next dispatch (stop cleared) still acquires it."""
    cfg, source, output, _emit = make_env(tmp_path)
    pdf = touch_pdf(source / "book.pdf")
    md = md_path_for(output, source, pdf, True)
    epub = epub_path_for(pdf, source, output, False, True)

    def result_factory(p):
        """Test helper: result_factory — a converted result."""
        return {"status": "converted", "rel_path": p.name, "stem": p.stem,
                "md_file": str(md), "epub_file": str(epub), "already_converted": False}

    fake, calls = fake_process(result_factory)
    state = RunState(cfg)
    state.stop_probe = lambda: True
    assert state.dispatch(pdf, str(pdf), fake) is False
    assert calls == [] and state._threads == []  # no worker spawned, no slot taken
    state.stop_probe = lambda: False
    assert state.dispatch(pdf, str(pdf), fake) is True  # the slot was still free
    for t in state._threads:
        t.join()
    assert calls == [pdf]


def test_bounded_drain_abandons_worker_on_stop(tmp_path):
    """B106: under a stop request the drain join is bounded — the in-flight
    worker gets interrupt_drain_grace to finish, then the drain abandons it:
    handle() is skipped (no done mark, no retry event, no EPUB launch), the
    book stays "pending" and resumes for free (the manager-kill semantics),
    and an [INTERRUPTED] line is emitted. The worker sets the stop flag on
    entry (the handler analogue) and then blocks past the deadline."""
    cfg, source, output, emit_lines = make_env(tmp_path, interrupt_drain_grace=0.2)
    a = touch_pdf(source / "a.pdf")
    stop = {"v": False}
    release = threading.Event()

    def blocking_process(pdf, source_dir, output_dir, parallel, dpi, cpu_cores,
                         explicit_output, dry_run=False, verbose=False, backend=None,
                         lang="en", page_range=None, preserve_folders=True, force_ocr=False,
                         consensus=False, layout=False, force=False, max_hours=3.0,
                         allow_mount=False):
        """Test helper: blocking_process — set the stop flag on entry, then
        block until released (bounded: the daemon worker outlives no test)."""
        stop["v"] = True
        release.wait(2)
        return {"status": "converted", "rel_path": Path(pdf).name, "stem": Path(pdf).stem,
                "md_file": str(md_path_for(output, source, Path(pdf), True)),
                "epub_file": str(epub_path_for(Path(pdf), source, output, False, True)),
                "already_converted": False}

    make_calls: list = []
    state = RunState(cfg)
    run_conversion(state, [a], {}, {}, is_stopped=lambda: stop["v"],
                   process_pdf=blocking_process, make_epub_bg=fake_make(make_calls),
                   wait_for_window=fake_wait([]))
    # Assert before releasing the worker (B114): the abandoned worker writes
    # the live-conversion status ("converted") the moment release lands, so
    # releasing first raced that write against the "pending" assertion below
    # (the flake — an occasional -n auto failure, reproduced under stress as
    # 'converted' == 'pending'). The worker stays blocked until every
    # assertion has read its state, then finishes cleanly — no lingering thread.
    # Abandoned at the bounded drain — no result was stored, so handle() was
    # skipped: no done mark, no retry event, no EPUB launch; the book stays
    # "pending" and the [INTERRUPTED] line tells the operator why.
    assert load_progress(output).get("a.pdf") == "pending"
    assert state.per_pdf == []
    assert make_calls == []
    assert load_retry_attempts(output) == {}
    assert any("[INTERRUPTED] a.pdf" in line for line in emit_lines)
    release.set()


def test_bench_row_recorded_by_worker_without_drain(tmp_path):
    """Roadmap 69 (option (a)): the per-file benchmark row is written by the
    worker at completion — not by handle() at drain — so per-file timing
    survives an abnormal termination (power cut, SIGKILL, OOM) that never
    reaches the drain. Dispatch one file, let the worker finish, and assert
    the row exists with no run_conversion/handle involved — and that no done
    mark was written (that still lands at drain only)."""
    calls: list = []
    cfg, source, output, emit_lines = make_env(
        tmp_path, bench_file=lambda p, r, s: calls.append((Path(p), r, s)))
    pdf = touch_pdf(source / "book.pdf")
    md = md_path_for(output, source, pdf, True)
    epub = epub_path_for(pdf, source, output, False, True)

    def result_factory(p):
        """Test helper: result_factory — a converted result."""
        return {"status": "converted", "rel_path": p.name, "stem": p.stem,
                "md_file": str(md), "epub_file": str(epub), "already_converted": False}

    fake, _calls = fake_process(result_factory)
    state = RunState(cfg)
    state.dispatch(pdf, str(pdf), fake)
    for t in state._threads:
        t.join()
    assert [r for _, r, _ in calls] == ["book.pdf"]
    p, rel, secs = calls[0]
    assert p == pdf and rel == "book.pdf" and isinstance(secs, float)
    # Roadmap 124: the worker also wrote the LIVE "converted" status here —
    # but the drain never ran, so there is no done mark yet.
    assert load_progress(output).get("book.pdf") == "converted"


def test_bench_rows_recorded_for_concurrent_workers(tmp_path):
    """Roadmap 69: with --jobs 2 every worker still records its row — the
    bench lock serialises appends across concurrent workers, and handle()
    adds no second row (exactly one row per converted file)."""
    calls: list = []
    cfg, source, output, emit_lines = make_env(
        tmp_path, jobs=2, bench_file=lambda p, r, s: calls.append((Path(p), r, s)))
    a = touch_pdf(source / "a.pdf")
    b = touch_pdf(source / "b.pdf")
    md_a = md_path_for(output, source, a, True)
    epub_a = epub_path_for(a, source, output, False, True)
    md_b = md_path_for(output, source, b, True)
    epub_b = epub_path_for(b, source, output, False, True)

    def result_factory(p):
        """Test helper: result_factory — a converted result per file."""
        md = md_a if p.name == "a.pdf" else md_b
        epub = epub_a if p.name == "a.pdf" else epub_b
        return {"status": "converted", "rel_path": p.name, "stem": p.stem,
                "md_file": str(md), "epub_file": str(epub), "already_converted": False}

    fake, _calls = fake_process(result_factory)
    state = RunState(cfg)
    run_conversion(state, [a, b], {}, {}, is_stopped=lambda: False,
                   process_pdf=fake, make_epub_bg=fake_make([]),
                   wait_for_window=fake_wait([]))
    assert sorted(r for _, r, _ in calls) == ["a.pdf", "b.pdf"]  # exactly one row each
    # Done marks land at drain for both files.
    assert load_progress(output).get("a.pdf") == "done"
    assert load_progress(output).get("b.pdf") == "done"


def test_heartbeat_emits_progress_lines(tmp_path):
    """Roadmap 65: the heartbeat thread emits progress lines through the
    emit seam while the loop runs; interval <= 0 disables the thread."""
    cfg, source, output, emit_lines = make_env(tmp_path, heartbeat_interval=0.05)
    pdf = touch_pdf(source / "book.pdf")
    md = md_path_for(output, source, pdf, True)
    epub = epub_path_for(pdf, source, output, False, True)

    def result_factory(p):
        """Test helper: result_factory — a slow converted result (the
        heartbeat must fire while it runs)."""
        time.sleep(0.35)
        md.parent.mkdir(parents=True, exist_ok=True)
        md.write_text("# Hello\n")
        return {"status": "converted", "rel_path": p.name, "stem": p.stem,
                "md_file": str(md), "epub_file": str(epub), "already_converted": False}

    fake, _calls = fake_process(result_factory)
    state = RunState(cfg)
    run_conversion(state, [pdf], {}, {}, is_stopped=lambda: False,
                   process_pdf=fake, make_epub_bg=fake_make([]),
                   wait_for_window=fake_wait([]))
    lines = [ln for ln in emit_lines if "[HEARTBEAT]" in ln]
    assert lines, "the heartbeat must fire while the loop runs"
    line = lines[0]
    assert "converted " in line and "/1" in line  # 0/1 mid-flight, 1/1 at the seam
    assert "in flight" in line and "queued" in line
    assert "EPUBs built" in line and "failures 0" in line and "ETA" in line

    # Disabled: interval <= 0 starts no thread — no lines at all.
    (tmp_path / "off").mkdir()
    cfg2, source2, output2, emit2 = make_env(tmp_path / "off", heartbeat_interval=0)
    pdf2 = touch_pdf(source2 / "book.pdf")
    md2 = md_path_for(output2, source2, pdf2, True)
    epub2 = epub_path_for(pdf2, source2, output2, False, True)

    def result_factory2(p):
        """Test helper: result_factory2 — the same slow converted result."""
        time.sleep(0.35)
        md2.parent.mkdir(parents=True, exist_ok=True)
        md2.write_text("# Hello\n")
        return {"status": "converted", "rel_path": p.name, "stem": p.stem,
                "md_file": str(md2), "epub_file": str(epub2), "already_converted": False}

    fake2, _ = fake_process(result_factory2)
    state2 = RunState(cfg2)
    run_conversion(state2, [pdf2], {}, {}, is_stopped=lambda: False,
                   process_pdf=fake2, make_epub_bg=fake_make([]),
                   wait_for_window=fake_wait([]))
    assert not [ln for ln in emit2 if "[HEARTBEAT]" in ln]


def test_heartbeat_converted_count_includes_live_books(tmp_path):
    """Roadmap 125: the heartbeat's converted counter is the drain count
    PLUS the live-converted books (the item-124 in-memory signal) — it
    advances through the OCR phase instead of reading 0 until the drain
    (observed on the Mac mini: "converted 0/4936 … ETA —" while work was
    plainly progressing). Deterministic: one direct _emit_line call over
    pinned counters — no thread timing."""
    cfg, source, output, emit_lines = make_env(tmp_path)
    state = RunState(cfg)
    state.total_converted = 2                    # drained conversions
    state.live_converted = {"a.pdf", "b.pdf"}    # live-converted, mid-run
    hb = _Heartbeat(state, 10, 0)                # total=10; interval unused
    hb._emit_line()
    line = emit_lines[-1]
    assert "converted 4/10" in line              # 2 drained + 2 live, once each
    assert "ETA ~" in line                       # completed=4 > 0 → a real ETA


def test_heartbeat_jobs_gt1_completed_uses_live_feed(tmp_path):
    """Roadmap 145: under jobs > 1 the heartbeat's completed count comes
    from the live completion feed — every book whose worker has finished
    (any outcome) counts mid-run, so the ETA advances through the run
    instead of reading 0 until the drain (the join-all-then-drain-all
    template fires handle() only at the end — the 138 live observation:
    "converted 0/N … ETA —" while books were plainly finishing). The
    displayed counter is the same live count (label == ETA input). The
    drain-driven terms read zero mid-run and are not needed. Deterministic:
    one direct _emit_line call over pinned counters — no thread timing."""
    cfg, source, output, emit_lines = make_env(tmp_path, jobs=3)
    state = RunState(cfg)
    state.skipped = 1                     # done-skips (flipped at the drain)
    state.retries_exhausted = 1           # dispatch-side resume-skip family
    state.live_completed = {"a.pdf", "b.pdf", "c.pdf"}  # workers finished
    # Everything drain-driven stays zero mid-run (the whole point).
    hb = _Heartbeat(state, 10, 0)                # total=10; interval unused
    hb._emit_line()
    line = emit_lines[-1]
    assert "converted 5/10" in line              # 1 + 1 + 3 live, once each
    assert "ETA ~" in line                       # completed=5 > 0 → a real ETA


def test_heartbeat_jobs1_live_completed_does_not_count(tmp_path):
    """Roadmap 145 (jobs=1 pin): the live completion feed is consumed only
    under jobs > 1 — a worker that finished but has not drained does NOT
    advance the jobs=1 counter (the drain-driven formula is unchanged, per
    the recorded Decision). Deterministic: one direct _emit_line call."""
    cfg, source, output, emit_lines = make_env(tmp_path)  # jobs=1 default
    state = RunState(cfg)
    state.live_completed = {"a.pdf"}       # a worker finished, not drained
    state.total_converted = 1              # a drained conversion
    hb = _Heartbeat(state, 10, 0)
    hb._emit_line()
    line = emit_lines[-1]
    assert "converted 1/10" in line        # live_completed NOT counted
    assert "ETA ~" in line


def test_failed_path_records_failure_with_seconds(tmp_path):
    """Failed result: the failure entry carries the error, per_pdf carries the
    measured seconds, progress records failed, and [WARN] is emitted.
    """
    cfg, source, output, emit_lines = make_env(tmp_path)
    pdf = touch_pdf(source / "bad.pdf")

    def result_factory(p):
        """Test helper: result_factory — a failed result."""
        return {"status": "failed", "rel_path": p.name, "stem": p.stem,
                "md_file": "", "epub_file": "", "already_converted": False,
                "error": "OCR boom"}

    fake, _calls = fake_process(result_factory)
    make_calls: list = []
    state = RunState(cfg)
    run_conversion(state, [pdf], {}, {}, is_stopped=lambda: False,
                   process_pdf=fake, make_epub_bg=fake_make(make_calls),
                   wait_for_window=fake_wait([]))
    assert state.count == 0
    assert state.failures == [{"pdf": "bad.pdf", "error": "OCR boom"}]
    entry = state.per_pdf[0]
    assert entry["status"] == "failed" and "seconds" in entry
    assert load_progress(output).get("bad.pdf") == "failed"  # portable rel key (roadmap 64)
    assert make_calls == []  # no EPUB for a failed file
    assert any("[WARN]" in line and "OCR failed" in line for line in emit_lines)


def test_dry_run_counts_pending_and_skips_converted(tmp_path):
    """Dry-run: never touches progress, never launches EPUBs; unconverted
    counts as pending, already-converted as skipped.
    """
    cfg, source, output, _emit = make_env(tmp_path, dry_run=True)
    a = touch_pdf(source / "a.pdf")
    b = touch_pdf(source / "b.pdf")

    def result_factory(p):
        """Test helper: result_factory — dry-run results (b already converted)."""
        return {"status": "dry-run", "rel_path": p.name, "stem": p.stem,
                "md_file": "", "epub_file": "",
                "already_converted": p.stem == "b"}

    fake, calls = fake_process(result_factory)
    make_calls: list = []
    state = RunState(cfg)
    run_conversion(state, [a, b], {}, {}, is_stopped=lambda: False,
                   process_pdf=fake, make_epub_bg=fake_make(make_calls),
                   wait_for_window=fake_wait([]))
    assert state.count == 1 and state.skipped == 1
    statuses = {e["pdf"]: e["status"] for e in state.per_pdf}
    assert statuses == {"a.pdf": "pending", "b.pdf": "skipped"}
    assert load_progress(output) == {}  # dry-run writes no progress
    assert make_calls == []
    assert len(calls) == 2


def test_early_epub_rebuild_branch(tmp_path):
    """Markdown present + EPUB missing + untracked: the early rebuild branch
    runs (OCR skipped, EPUB relaunched, counters advanced, progress done).
    """
    cfg, source, output, emit_lines = make_env(tmp_path)
    pdf = touch_pdf(source / "book.pdf")
    md = md_path_for(output, source, pdf, True)
    md.parent.mkdir(parents=True, exist_ok=True)
    md.write_text("# t\n")  # md exists, epub missing → rebuild

    fake, calls = fake_process(lambda p: {"status": "converted"})
    make_calls: list = []
    state = RunState(cfg)
    run_conversion(state, [pdf], {}, {}, is_stopped=lambda: False,
                   process_pdf=fake, make_epub_bg=fake_make(make_calls),
                   wait_for_window=fake_wait([]))
    assert state.count == 1 and state.window_count == 1 and state.total_converted == 1
    assert state.per_pdf == [{"pdf": "book.pdf", "status": "epub-rebuilt"}]
    assert load_progress(output).get("book.pdf") == "done"  # portable rel key (roadmap 64)
    assert len(make_calls) == 1  # the EPUB stage relaunched
    assert calls == []  # OCR was skipped entirely
    assert any("[EPUB-REBUILD]" in line for line in emit_lines)


def test_done_skip_branch(tmp_path):
    """Done-marked PDF with both deliverables: skipped without OCR or EPUB."""
    cfg, source, output, emit_lines = make_env(tmp_path)
    pdf = touch_pdf(source / "book.pdf")
    md = md_path_for(output, source, pdf, True)
    md.parent.mkdir(parents=True, exist_ok=True)
    md.write_text("# t\n")
    epub = epub_path_for(pdf, source, output, False, True)
    epub.parent.mkdir(parents=True, exist_ok=True)
    build_epub(epub)  # real zip — the roadmap-123 integrity check passes

    fake, calls = fake_process(lambda p: {"status": "converted"})
    make_calls: list = []
    state = RunState(cfg)
    run_conversion(state, [pdf], {str(pdf): "done"}, {str(pdf): True},
                   is_stopped=lambda: False,
                   process_pdf=fake, make_epub_bg=fake_make(make_calls),
                   wait_for_window=fake_wait([]))
    assert state.skipped == 1 and state.count == 0
    assert state.per_pdf == [{"pdf": "book.pdf", "status": "skipped"}]
    assert calls == [] and make_calls == []
    assert any("(already done)" in line for line in emit_lines)


def test_truncated_epub_triggers_rebuild_branch(tmp_path):
    """Roadmap 123: done-marked PDF with intact Markdown and a truncated
    (non-empty, not a valid zip) EPUB: the resume demotes the EPUB to missing,
    so the early rebuild branch runs — the EPUB rebuilds from the Markdown,
    OCR skipped — instead of the truncated file silently skipping."""
    cfg, source, output, emit_lines = make_env(tmp_path)
    pdf = touch_pdf(source / "book.pdf")
    md = md_path_for(output, source, pdf, True)
    md.parent.mkdir(parents=True, exist_ok=True)
    md.write_text("# t\n")
    epub = epub_path_for(pdf, source, output, False, True)
    build_epub(epub)
    data = epub.read_bytes()
    epub.write_bytes(data[: len(data) // 2])   # truncated zip tail

    fake, calls = fake_process(lambda p: {"status": "converted"})
    make_calls: list = []
    state = RunState(cfg)
    run_conversion(state, [pdf], {str(pdf): "done"}, {str(pdf): True},
                   is_stopped=lambda: False,
                   process_pdf=fake, make_epub_bg=fake_make(make_calls),
                   wait_for_window=fake_wait([]))
    assert state.count == 1 and state.total_converted == 1
    assert state.per_pdf == [{"pdf": "book.pdf", "status": "epub-rebuilt"}]
    assert len(make_calls) == 1       # the EPUB stage relaunched
    assert calls == []                # OCR was skipped entirely
    assert any("[EPUB-REBUILD]" in line for line in emit_lines)


def test_force_bypasses_done_skip(tmp_path):
    """Roadmap 85 (--reconvert): force=True re-runs a done-marked PDF with
    both deliverables — the done skip is bypassed, OCR runs, and the EPUB job
    is relaunched with force (overwrite in place)."""
    cfg, source, output, emit_lines = make_env(tmp_path, force=True)
    pdf = touch_pdf(source / "book.pdf")
    md = md_path_for(output, source, pdf, True)
    md.parent.mkdir(parents=True, exist_ok=True)
    md.write_text("# t\n")
    epub = epub_path_for(pdf, source, output, False, True)
    epub.parent.mkdir(parents=True, exist_ok=True)
    epub.write_bytes(b"epub")

    def result_factory(p):
        """Test helper: result_factory — converted over the existing deliverables."""
        return {"status": "converted", "rel_path": p.name, "stem": p.stem,
                "md_file": str(md), "epub_file": str(epub), "already_converted": True}

    fake, calls = fake_process(result_factory)
    make_calls: list = []
    state = RunState(cfg)
    run_conversion(state, [pdf], {str(pdf): "done"}, {str(pdf): True},
                   is_stopped=lambda: False,
                   process_pdf=fake, make_epub_bg=fake_make(make_calls),
                   wait_for_window=fake_wait([]))
    assert state.skipped == 0 and state.count == 1
    assert calls == [pdf]                               # OCR ran despite the done mark
    assert state.per_pdf[0]["status"] == "converted"
    assert len(make_calls) == 1 and make_calls[0][4] is True  # EPUB relaunched with force
    assert not any("(already done)" in line for line in emit_lines)


def test_force_bypasses_rebuild_branch(tmp_path):
    """force=True with Markdown present + EPUB missing: the early rebuild
    branch is bypassed — the source re-OCRs fully instead of an EPUB-only
    rebuild."""
    cfg, source, output, emit_lines = make_env(tmp_path, force=True)
    pdf = touch_pdf(source / "book.pdf")
    md = md_path_for(output, source, pdf, True)
    md.parent.mkdir(parents=True, exist_ok=True)
    md.write_text("# t\n")

    def result_factory(p):
        """Test helper: result_factory — a converted result."""
        return {"status": "converted", "rel_path": p.name, "stem": p.stem,
                "md_file": str(md_path_for(output, source, p, True)),
                "epub_file": str(epub_path_for(p, source, output, False, True)),
                "already_converted": True}

    fake, calls = fake_process(result_factory)
    make_calls: list = []
    state = RunState(cfg)
    run_conversion(state, [pdf], {}, {}, is_stopped=lambda: False,
                   process_pdf=fake, make_epub_bg=fake_make(make_calls),
                   wait_for_window=fake_wait([]))
    assert calls == [pdf]                               # full re-OCR, not a rebuild
    entry = state.per_pdf[0]
    assert entry["pdf"] == "book.pdf" and entry["status"] == "converted"
    assert isinstance(entry["seconds"], float)          # measured around the worker (item 20)
    assert len(make_calls) == 1 and make_calls[0][4] is True


def test_window_interrupt_breaks_loop_and_drains(tmp_path):
    """Stop requested during the window wait: the loop breaks, the dispatched
    file is still drained, and the interrupt line is emitted.
    """
    cfg, source, output, emit_lines = make_env(tmp_path)
    a = touch_pdf(source / "a.pdf")
    b = touch_pdf(source / "b.pdf")
    stop = {"v": False}

    def result_factory(p):
        """Test helper: result_factory — converted results."""
        md = md_path_for(output, source, p, True)
        return {"status": "converted", "rel_path": p.name, "stem": p.stem,
                "md_file": str(md), "epub_file": str(epub_path_for(p, source, output, False, True)),
                "already_converted": False}

    fake, calls = fake_process(result_factory)
    make_calls: list = []
    state = RunState(cfg)
    run_conversion(state, [a, b], {}, {}, is_stopped=lambda: stop["v"],
                   process_pdf=fake, make_epub_bg=fake_make(make_calls),
                   wait_for_window=fake_wait([], stop_after=2, stop_flag=stop))
    assert len(state.per_pdf) == 1  # only the first file was dispatched
    assert state.per_pdf[0]["pdf"] == "a.pdf"
    assert calls == [a]  # b never reached OCR
    assert state.count == 1
    assert any("Interrupted — exiting." in line for line in emit_lines)
    # B63: pin the drain the docstring claims — the dispatched file is still
    # drained after the interrupt: its EPUB is launched and its progress is
    # flushed (cf. test_drain_processes_all_dispatched_in_order).
    assert len(make_calls) == 1  # a.pdf's EPUB was dispatched (drained)
    assert make_calls[0][1].stem == "a"
    progress = load_progress(output)
    assert progress.get("a.pdf") == "done"  # drain flushed progress for a.pdf (rel key, roadmap 64)


def test_drain_processes_all_dispatched_in_order(tmp_path):
    """Drain handles every dispatched result in dispatch order (crash-resume
    contract) and flushes progress for all of them.
    """
    cfg, source, output, _emit = make_env(tmp_path)
    a = touch_pdf(source / "a.pdf")
    b = touch_pdf(source / "b.pdf")

    def result_factory(p):
        """Test helper: result_factory — converted results."""
        md = md_path_for(output, source, p, True)
        return {"status": "converted", "rel_path": p.name, "stem": p.stem,
                "md_file": str(md), "epub_file": str(epub_path_for(p, source, output, False, True)),
                "already_converted": False}

    fake, calls = fake_process(result_factory)
    state = RunState(cfg)
    run_conversion(state, [a, b], {}, {}, is_stopped=lambda: False,
                   process_pdf=fake, make_epub_bg=fake_make([]),
                   wait_for_window=fake_wait([]))
    assert [e["pdf"] for e in state.per_pdf] == ["a.pdf", "b.pdf"]
    assert state.count == 2 and state.window_count == 2 and state.total_converted == 2
    progress = load_progress(output)
    assert progress.get("a.pdf") == "done" and progress.get("b.pdf") == "done"  # rel keys (roadmap 64)


def test_empty_pdfs_run_clean(tmp_path):
    """No PDFs: counters stay zero, nothing is emitted per file, no crash."""
    cfg, source, output, emit_lines = make_env(tmp_path)
    state = RunState(cfg)
    run_conversion(state, [], {}, {}, is_stopped=lambda: False,
                   process_pdf=fake_process(lambda p: {})[0],
                   make_epub_bg=fake_make([]), wait_for_window=fake_wait([]))
    assert state.count == 0 and state.skipped == 0 and state.window_count == 0
    assert state.per_pdf == [] and state.failures == []


def test_resume_matches_across_source_roots(tmp_path):
    """Roadmap 64: a done mark written under one source root skips a PDF
    discovered under a different root — the source-relative key matches
    regardless of the root (the cross-host resume contract)."""
    cfg, source, output, emit_lines = make_env(tmp_path)
    pdf = touch_pdf(source / "book.pdf")
    # The mark was written on "another host" under the same relative key —
    # the key carries no root, so it matches here unchanged.
    set_status(output, "book.pdf", "done")
    # Deliverables exist so the done-skip is a true skip (resolve_resume
    # checks md + epub existence against the CURRENT source root).
    md = md_path_for(output, source, pdf, True)
    md.parent.mkdir(parents=True, exist_ok=True)
    md.write_text("# Hello\n")
    epub = epub_path_for(pdf, source, output, False, True)
    epub.parent.mkdir(parents=True, exist_ok=True)
    build_epub(epub)  # real zip — the roadmap-123 integrity check passes

    resume = init_resume(output, source)  # normalizes + reconciles (real path)
    assert resume["progress"].get("book.pdf") == "done"

    def result_factory(p):
        """Test helper: result_factory — must never run (the file is done)."""
        raise AssertionError("the done PDF must not be processed")

    fake, calls = fake_process(result_factory)
    state = RunState(cfg)
    run_conversion(state, [pdf], resume["progress"], resume["epub_done"],
                   is_stopped=lambda: False, process_pdf=fake,
                   make_epub_bg=fake_make([]), wait_for_window=fake_wait([]))
    assert state.skipped == 1 and calls == []  # skipped, OCR never invoked
    assert any("[SKIPPED]" in line for line in emit_lines)


def test_resume_skips_retries_exhausted(tmp_path):
    """Roadmap 88: a book marked "retries-exhausted" is skipped at resume —
    counted separately, reported, and never dispatched (no new failure event;
    the counter stays as-is)."""
    cfg, source, output, emit_lines = make_env(tmp_path)
    pdf = touch_pdf(source / "book.pdf")
    set_status(output, "book.pdf", "retries-exhausted")

    def result_factory(p):
        """Test helper: result_factory — must never run (the cap is spent)."""
        raise AssertionError("the exhausted PDF must not be processed")

    fake, calls = fake_process(result_factory)
    state = RunState(cfg)
    run_conversion(state, [pdf], load_progress(output), {}, is_stopped=lambda: False,
                   process_pdf=fake, make_epub_bg=fake_make([]),
                   wait_for_window=fake_wait([]))
    assert state.retries_exhausted == 1
    assert state.count == 0 and state.skipped == 0
    assert calls == []
    assert state.per_pdf[0]["status"] == "retries-exhausted"
    assert any("retries exhausted" in line for line in emit_lines)
    assert load_progress(output)["book.pdf"] == "retries-exhausted"  # unchanged


def test_force_bypasses_retries_exhausted(tmp_path):
    """Roadmap 88 + roadmap 85: --reconvert (force) bypasses the exhausted
    mark like the done mark — the book re-runs from scratch."""
    cfg, source, output, _emit = make_env(tmp_path, force=True)
    pdf = touch_pdf(source / "book.pdf")
    set_status(output, "book.pdf", "retries-exhausted")
    md = md_path_for(output, source, pdf, True)

    def result_factory(p):
        """Test helper: result_factory — a converted result."""
        return {"status": "converted", "rel_path": p.name, "stem": p.stem,
                "md_file": str(md), "epub_file": str(epub_path_for(p, source, output, False, True)),
                "already_converted": False}

    fake, calls = fake_process(result_factory)
    state = RunState(cfg)
    run_conversion(state, [pdf], load_progress(output), {}, is_stopped=lambda: False,
                   process_pdf=fake, make_epub_bg=fake_make([]),
                   wait_for_window=fake_wait([]))
    assert state.retries_exhausted == 0
    assert calls == [pdf]
    assert load_progress(output)["book.pdf"] == "done"


def test_ocr_failure_exhausts_at_fixed_cap(tmp_path):
    """Roadmap 88: with --retries 0 the first OCR failure is terminal — the
    status becomes "retries-exhausted", the counter is 1, the human line
    reports the exhaustion, and the failure is still recorded (the run that
    exhausts a book reports it)."""
    cfg, source, output, emit_lines = make_env(tmp_path, retries=0)
    pdf = touch_pdf(source / "book.pdf")

    def result_factory(p):
        """Test helper: result_factory — a failed result."""
        return {"status": "failed", "rel_path": p.name, "stem": p.stem,
                "md_file": "", "epub_file": "", "already_converted": False,
                "error": "OCR timed out"}

    fake, calls = fake_process(result_factory)
    state = RunState(cfg)
    run_conversion(state, [pdf], {}, {}, is_stopped=lambda: False,
                   process_pdf=fake, make_epub_bg=fake_make([]),
                   wait_for_window=fake_wait([]))
    assert load_progress(output)["book.pdf"] == "retries-exhausted"
    assert load_retry_attempts(output) == {"book.pdf": 1}
    assert state.failures[0]["error"] == "OCR timed out"
    assert state.per_pdf[0]["status"] == "retries-exhausted"
    assert any("retries exhausted" in line for line in emit_lines)


def test_interrupt_consumes_no_retry(tmp_path):
    """Roadmap 88 refinement: a book interrupted by the manager (the Ctrl-C
    drain — SIGTERM restart, hard crash — records no failure event) leaves
    the counter empty; the book resumes for free."""
    cfg, source, output, _emit = make_env(tmp_path)
    a = touch_pdf(source / "a.pdf")
    b = touch_pdf(source / "b.pdf")

    def result_factory(p):
        """Test helper: result_factory — converted results."""
        md = md_path_for(output, source, p, True)
        return {"status": "converted", "rel_path": p.name, "stem": p.stem,
                "md_file": str(md), "epub_file": str(epub_path_for(p, source, output, False, True)),
                "already_converted": False}

    fake, calls = fake_process(result_factory)
    stop = {"v": False}
    state = RunState(cfg)
    run_conversion(state, [a, b], {}, {}, is_stopped=lambda: stop["v"],
                   process_pdf=fake, make_epub_bg=fake_make([]),
                   wait_for_window=fake_wait([], stop_after=2, stop_flag=stop))
    assert calls == [a]  # b never reached OCR (the interrupt pattern)
    assert load_retry_attempts(output) == {}  # no failure event — free retry
    assert load_progress(output).get("a.pdf") == "done"


def test_auto_tier_reads_the_real_page_count(tmp_path):
    """Roadmap 88: the OCR-failure branch hands the retry-cap owner the
    (source, pdf) pair in the correct order — 'auto' resolves the size tier
    through the item-70 page-count cache. A 260-page book (cap 2) exhausts
    on its THIRD terminal failure; a swapped pair would probe the source
    directory instead (unmeasured → cap 3) and leave it retryable."""
    cfg, source, output, emit_lines = make_env(tmp_path)
    pdf = touch_pdf(source / "book.pdf", make_pdf([{}] * 260))

    def result_factory(p):
        """Test helper: result_factory — a failed result."""
        return {"status": "failed", "rel_path": p.name, "stem": p.stem,
                "md_file": "", "epub_file": "", "already_converted": False,
                "error": "OCR boom"}

    fake, _calls = fake_process(result_factory)
    for _ in range(3):  # three terminal failure events — the tier cap is 2
        state = RunState(cfg)
        run_conversion(state, [pdf], load_progress(output), {}, is_stopped=lambda: False,
                       process_pdf=fake, make_epub_bg=fake_make([]),
                       wait_for_window=fake_wait([]))
    assert load_page_counts(output)["book.pdf"]["pages"] == 260  # the real file was probed
    assert load_retry_attempts(output)["book.pdf"] == 3
    assert load_progress(output)["book.pdf"] == "retries-exhausted"

# ── Roadmap 89: the per-book wall-time cap (--max-hours) ─────────────────────


def test_abandoned_result_records_without_retry_event(tmp_path):
    """Roadmap 89: an abandoned result records the abandonment (status
    "abandoned" + the cap in abandon_caps) with NO retry event — the
    manager-kill semantics; the counter advances and the book never enters
    the failures map."""
    cfg, source, output, emit_lines = make_env(tmp_path)
    pdf = touch_pdf(source / "book.pdf")

    def result_factory(p):
        """Test helper: result_factory — an abandoned result."""
        return {"status": "abandoned", "rel_path": p.name, "stem": p.stem,
                "md_file": "", "epub_file": "", "already_converted": False,
                "error": "wall-time cap exceeded"}

    fake, calls = fake_process(result_factory)
    state = RunState(cfg)
    run_conversion(state, [pdf], {}, {}, is_stopped=lambda: False,
                   process_pdf=fake, make_epub_bg=fake_make([]),
                   wait_for_window=fake_wait([]))
    assert state.abandoned == 1
    assert state.abandoned_deferred == 0
    assert len(state.failures) == 0          # not a failure
    assert state.per_pdf[0]["status"] == "abandoned"
    assert any("[ABANDONED]" in ln for ln in emit_lines)
    # The owner's record: status + cap written, retry counter untouched.
    assert load_progress(output)["book.pdf"] == "abandoned"
    assert load_abandon_caps(output) == {"book.pdf": 3.0}
    assert load_retry_attempts(output) == {}  # manager-kill semantics


def test_resume_defers_abandoned_book(tmp_path):
    """Roadmap 89: a book abandoned at the current cap is deferred on resume —
    counted, emitted, never dispatched (it never blocks the queue)."""
    cfg, source, output, emit_lines = make_env(tmp_path)
    pdf = touch_pdf(source / "book.pdf")
    record_abandonment(output, "book.pdf", 3.0)  # abandoned at the default cap

    def result_factory(p):
        """Test helper: result_factory — converted (must NOT run)."""
        return {"status": "converted", "rel_path": p.name, "stem": p.stem,
                "md_file": "", "epub_file": "", "already_converted": False}

    fake, calls = fake_process(result_factory)
    state = RunState(cfg)
    run_conversion(state, [pdf], load_progress(output), {}, is_stopped=lambda: False,
                   process_pdf=fake, make_epub_bg=fake_make([]),
                   wait_for_window=fake_wait([]))
    assert state.abandoned_deferred == 1
    assert calls == []  # never dispatched
    assert any("abandoned at cap 3h" in ln for ln in emit_lines)


def test_resume_retries_when_cap_raised(tmp_path):
    """Roadmap 89: raising --max-hours above the recorded cap converts the
    book — it re-attempts (bounded by the new cap)."""
    cfg, source, output, emit_lines = make_env(tmp_path, max_hours=4.0)
    pdf = touch_pdf(source / "book.pdf")
    record_abandonment(output, "book.pdf", 3.0)  # abandoned below the new cap

    def result_factory(p):
        """Test helper: result_factory — converted."""
        return {"status": "converted", "rel_path": p.name, "stem": p.stem,
                "md_file": "", "epub_file": "", "already_converted": False}

    fake, calls = fake_process(result_factory)
    state = RunState(cfg)
    run_conversion(state, [pdf], load_progress(output), {}, is_stopped=lambda: False,
                   process_pdf=fake, make_epub_bg=fake_make([]),
                   wait_for_window=fake_wait([]))
    assert state.abandoned_deferred == 0
    assert len(calls) == 1  # re-attempted


def test_resume_retries_when_cap_disabled(tmp_path):
    """Roadmap 89: --max-hours 0 disables the cap — abandoned books become
    due for re-attempt (the disabled cap never re-stalls)."""
    cfg, source, output, emit_lines = make_env(tmp_path, max_hours=0.0)
    pdf = touch_pdf(source / "book.pdf")
    record_abandonment(output, "book.pdf", 3.0)

    def result_factory(p):
        """Test helper: result_factory — converted."""
        return {"status": "converted", "rel_path": p.name, "stem": p.stem,
                "md_file": "", "epub_file": "", "already_converted": False}

    fake, calls = fake_process(result_factory)
    state = RunState(cfg)
    run_conversion(state, [pdf], load_progress(output), {}, is_stopped=lambda: False,
                   process_pdf=fake, make_epub_bg=fake_make([]),
                   wait_for_window=fake_wait([]))
    assert state.abandoned_deferred == 0
    assert len(calls) == 1  # re-attempted


def test_force_bypasses_abandon_deferral(tmp_path):
    """Roadmap 89 + 85: --reconvert (force) bypasses the abandon deferral
    like the done mark — the book re-attempts regardless of the cap."""
    cfg, source, output, emit_lines = make_env(tmp_path, force=True)
    pdf = touch_pdf(source / "book.pdf")
    record_abandonment(output, "book.pdf", 3.0)  # recorded at the current cap

    def result_factory(p):
        """Test helper: result_factory — converted."""
        return {"status": "converted", "rel_path": p.name, "stem": p.stem,
                "md_file": "", "epub_file": "", "already_converted": False}

    fake, calls = fake_process(result_factory)
    state = RunState(cfg)
    run_conversion(state, [pdf], load_progress(output), {}, is_stopped=lambda: False,
                   process_pdf=fake, make_epub_bg=fake_make([]),
                   wait_for_window=fake_wait([]))
    assert state.abandoned_deferred == 0
    assert len(calls) == 1  # re-attempted despite the deferral rule


def test_heartbeat_counts_abandoned_as_completed(tmp_path):
    """Roadmap 89: an abandoned book consumed its cap and moved on — the
    heartbeat counts it as completed (the ETA denominator includes it)."""
    cfg, source, output, emit_lines = make_env(tmp_path)
    touch_pdf(source / "book.pdf")
    state = RunState(cfg)
    state.abandoned = 1
    hb = _Heartbeat(state, 1, 60)  # total 1 — abandoned is the whole queue
    hb._emit_line()
    lines = [ln for ln in emit_lines if "[HEARTBEAT]" in ln]
    assert lines and "ETA 0.0h" in lines[0]  # completed >= total -> no ETA

# ── Roadmap 98: the surya server health guard (deferred status) ──────────────


def test_deferred_result_records_without_retry_event(tmp_path):
    """Roadmap 98: a deferred result records the deferral (status
    "deferred", NO retry event — the outage is not the book's fault) with no
    abandonment record either; the counter advances and the book never enters
    the failures map."""
    cfg, source, output, emit_lines = make_env(tmp_path)
    pdf = touch_pdf(source / "book.pdf")

    def result_factory(p):
        """Test helper: result_factory — a deferred result."""
        return {"status": "deferred", "rel_path": p.name, "stem": p.stem,
                "md_file": "", "epub_file": "", "already_converted": False,
                "error": "server unhealthy at dispatch"}

    fake, calls = fake_process(result_factory)
    state = RunState(cfg)
    run_conversion(state, [pdf], {}, {}, is_stopped=lambda: False,
                   process_pdf=fake, make_epub_bg=fake_make([]),
                   wait_for_window=fake_wait([]))
    assert state.deferred == 1
    assert state.abandoned == 0
    assert len(state.failures) == 0          # not a failure
    assert state.per_pdf[0]["status"] == "deferred"
    assert any("[DEFERRED]" in ln for ln in emit_lines)
    # The status rides the portable key; neither owner records an event.
    assert load_progress(output)["book.pdf"] == "deferred"
    assert load_abandon_caps(output) == {}   # not an abandonment
    assert load_retry_attempts(output) == {} # no retry event


def test_resume_retries_deferred_book(tmp_path):
    """Roadmap 98: a deferred book resumes for free — no cap check, no retry
    event consumed (any non-done status is retried)."""
    cfg, source, output, emit_lines = make_env(tmp_path)
    pdf = touch_pdf(source / "book.pdf")
    set_status(output, "book.pdf", "deferred")  # deferred on the previous run

    def result_factory(p):
        """Test helper: result_factory — converted."""
        return {"status": "converted", "rel_path": p.name, "stem": p.stem,
                "md_file": "", "epub_file": "", "already_converted": False}

    fake, calls = fake_process(result_factory)
    state = RunState(cfg)
    run_conversion(state, [pdf], load_progress(output), {}, is_stopped=lambda: False,
                   process_pdf=fake, make_epub_bg=fake_make([]),
                   wait_for_window=fake_wait([]))
    assert state.deferred == 0
    assert state.total_converted == 1
    assert len(calls) == 1  # re-attempted for free


def test_heartbeat_counts_deferred_as_completed(tmp_path):
    """Roadmap 98: a deferred book moved on without an attempt — the
    heartbeat counts it as completed (the ETA denominator includes it)."""
    cfg, source, output, emit_lines = make_env(tmp_path)
    touch_pdf(source / "book.pdf")
    state = RunState(cfg)
    state.deferred = 1
    hb = _Heartbeat(state, 1, 60)  # total 1 — the deferral is the whole queue
    hb._emit_line()
    lines = [ln for ln in emit_lines if "[HEARTBEAT]" in ln]
    assert lines and "ETA 0.0h" in lines[0]  # completed >= total -> no ETA


def test_heartbeat_resume_skips_leave_queue_and_zero_eta(tmp_path):
    """B103: the resume-skips (retries-exhausted / abandoned-deferred) are
    skipped at dispatch and never enter _handle_jobs — the heartbeat
    subtracts them from queued AND counts them as completed (they are
    instant, so counting them zeroes the ETA, which is truthful). Before
    B103 they sat in "queued" forever and inflated the ETA denominator on
    resume runs; the docstring's promise (total - dispatched -
    resume-skipped) now holds in both terms."""
    cfg, source, output, emit_lines = make_env(tmp_path)
    touch_pdf(source / "book.pdf")
    state = RunState(cfg)
    state.skipped = 1               # a done-skip (dispatch-side — counts in
    state.dispatch_skipped = 1      # the summary AND the queued subtraction)
    state.retries_exhausted = 1     # resume-skip — roadmap 88 cap spent
    state.abandoned_deferred = 1    # resume-skip — roadmap 89 deferral
    hb = _Heartbeat(state, 3, 60)   # total 3 — all three resolved at dispatch
    hb._emit_line()
    lines = [ln for ln in emit_lines if "[HEARTBEAT]" in ln]
    assert lines
    assert "queued 0" in lines[0]   # all three skip families subtracted
    assert "ETA 0.0h" in lines[0]   # completed 3/3 -> no ETA


def test_heartbeat_queued_drain_side_skip_counts_once(tmp_path):
    """B109: st.skipped conflates two families — the dispatch-side inline
    done-skip (never dispatched; the queued formula subtracts it via
    st.dispatch_skipped) and the drain-side skips in handle()'s branches
    (dispatched — already subtracted via len(_handle_jobs)). Before B109 the
    formula subtracted st.skipped for both, double-counting the drain-side
    family and reading queued low during/after the drain. Deterministic: two
    direct _emit_line calls — one before the drain flip, one after — queued
    must be identical (each family counts exactly once at every beat)."""
    cfg, source, output, emit_lines = make_env(tmp_path)
    state = RunState(cfg)
    # total 4: A = dispatch-side done-skip (st.skipped + dispatch_skipped,
    # never dispatched); B = dispatched (in _handle_jobs) — its handle() flip
    # at the drain adds to st.skipped only; C, D unresolved.
    state.skipped = 1
    state.dispatch_skipped = 1          # A — the dispatch-side family
    state._handle_jobs.append((source / "b.pdf", str(source / "b.pdf")))
    hb = _Heartbeat(state, 4, 0)
    hb._emit_line()
    before = [ln for ln in emit_lines if "[HEARTBEAT]" in ln][-1]
    # The drain flip: B's handle() branch moves it into st.skipped (the
    # drain-side family — already counted via len(_handle_jobs)); its
    # live-feed entry is discarded (145). dispatch_skipped is unchanged.
    state.skipped += 1
    hb._emit_line()
    after = [ln for ln in emit_lines if "[HEARTBEAT]" in ln][-1]
    assert "queued 2 ·" in before   # 4 - 1 dispatched - 1 dispatch-side skip
    assert "queued 2 ·" in after    # same — the drain-side family counts once


# ── Coverage pins (roadmap 149) — the handle() skip/rebuild branches and the
#    worker/heartbeat error seams, hermetic per this file's contract ──────────

def test_handle_skipped_status_both_deliverables_present(tmp_path):
    """handle()'s "skipped" branch (the existence-only statuses — a failed
    book whose Markdown survives) with BOTH deliverables present: counts as
    skipped, records the EPUB for the Calibre pass, drops the live-feed entry
    (roadmap 145 — exactly-once counting), and marks the book done. No EPUB
    build launches (both exist). The drain-side skip family — already
    subtracted via len(_handle_jobs) in the heartbeat's queued formula."""
    cfg, source, output, emit_lines = make_env(tmp_path)
    pdf = touch_pdf(source / "book.pdf")
    md = md_path_for(output, source, pdf, True)
    epub = epub_path_for(pdf, source, output, False, True)
    md.parent.mkdir(parents=True, exist_ok=True)
    md.write_text("# done\n")
    epub.write_bytes(b"PK\x03\x04")   # non-empty placeholder — the existence contract

    state = RunState(cfg)
    state.live_completed.add("book.pdf")
    key = "book.pdf"
    state._results[key] = {"status": "skipped", "rel_path": "book.pdf",
                           "stem": "book", "md_file": str(md),
                           "epub_file": str(epub), "already_converted": False}
    make_calls: list = []
    state.handle(pdf, key, fake_make(make_calls))
    assert state.skipped == 1
    assert state.live_completed == set()          # dropped (145 — exact counting)
    assert load_progress(output) == {"book.pdf": "done"}
    assert state.per_pdf[-1] == {"pdf": "book.pdf", "status": "skipped"}
    assert any("[SKIPPED] book.pdf" in ln for ln in emit_lines)
    assert state.tracked_epubs["book.pdf"] == epub  # recorded for the Calibre pass
    assert make_calls == []                        # no EPUB build — both exist


def test_handle_skipped_status_md_only_rebuilds_epub(tmp_path):
    """handle()'s "skipped" branch with the Markdown present and the EPUB
    missing: an EPUB-only rebuild — counted as converted, the book marked
    done, and the EPUB build launches on the existing Markdown (OCR stays
    skipped). The rebuild branch of the existence-only statuses."""
    cfg, source, output, emit_lines = make_env(tmp_path)
    pdf = touch_pdf(source / "book.pdf")
    md = md_path_for(output, source, pdf, True)
    epub = epub_path_for(pdf, source, output, False, True)
    md.parent.mkdir(parents=True, exist_ok=True)
    md.write_text("# done\n")
    # no EPUB file — the rebuild branch fires

    state = RunState(cfg)
    key = "book.pdf"
    state._results[key] = {"status": "skipped", "rel_path": "book.pdf",
                           "stem": "book", "md_file": str(md),
                           "epub_file": str(epub), "already_converted": False}
    make_calls: list = []
    state.handle(pdf, key, fake_make(make_calls))
    assert state.count == 1 and state.window_count == 1
    assert state.total_converted == 1
    assert load_progress(output) == {"book.pdf": "done"}
    assert state.per_pdf[-1] == {"pdf": "book.pdf", "status": "epub-rebuilt"}
    assert any("[EPUB-REBUILD] book.pdf" in ln for ln in emit_lines)
    assert len(make_calls) == 1                    # the EPUB build launched once
    assert state.tracked_epubs["book.pdf"] == epub


def test_handle_missing_result_records_worker_died_failure(tmp_path):
    """Crash-resume edge: the worker thread died before storing a result —
    handle() synthesises an "OCR worker died" failure and records it through
    the retry-cap owner (the book is never lost silently)."""
    cfg, source, output, emit_lines = make_env(tmp_path)
    pdf = touch_pdf(source / "book.pdf")
    state = RunState(cfg)
    # no _results entry — the worker died before storing
    state.handle(pdf, "book.pdf", fake_make([]))
    assert state.failures == [{"pdf": "book.pdf", "error": "OCR worker died"}]
    assert state.per_pdf[-1]["status"] == "failed"


def test_worker_exception_records_failure_result(tmp_path):
    """The worker's except seam: process_pdf raises mid-book — the exception
    message is recorded as a failed result (the book is never lost; the drain
    reports it as an OCR failure)."""
    cfg, source, output, emit_lines = make_env(tmp_path)
    pdf = touch_pdf(source / "book.pdf")

    def boom(pdf_arg, *a, **k):
        """Test helper: boom — raise so the worker's except seam runs."""
        raise RuntimeError("OCR boom")

    state = RunState(cfg)
    run_conversion(state, [pdf], {}, {}, is_stopped=lambda: False,
                   process_pdf=boom, make_epub_bg=fake_make([]),
                   wait_for_window=fake_wait([]))
    assert state.failures == [{"pdf": "book.pdf", "error": "OCR boom"}]
    assert state.count == 0                        # no conversion counted


def test_stop_landing_at_semaphore_releases_slot(tmp_path):
    """B106 seam: the stop request lands while the dispatch waits on the jobs
    semaphore — the slot is released (not taken) and the book stays pending
    (its worker never started); the loop breaks to the drain and the run
    completes normally. Deterministic: a counting stop probe — the window
    check and the pre-acquire probe read False, the post-acquire probe True."""
    cfg, source, output, emit_lines = make_env(tmp_path)
    pdf = touch_pdf(source / "book.pdf")
    probe = {"n": 0}

    def counting_stop() -> bool:
        """Test helper: counting_stop — False twice, True from the third call."""
        probe["n"] += 1
        return probe["n"] >= 3

    state = RunState(cfg)
    run_conversion(state, [pdf], {}, {}, is_stopped=counting_stop,
                   process_pdf=lambda *a, **k: {"status": "converted"},
                   make_epub_bg=fake_make([]), wait_for_window=fake_wait([]))
    assert not any("[CONVERT]" in ln for ln in emit_lines)   # the worker never ran
    assert state.per_pdf == []                   # no per-file entry — nothing drained
    assert load_progress(output) == {"book.pdf": "pending"}  # it stays pending
    assert probe["n"] >= 3                       # the seam fired


def test_heartbeat_swallows_emission_failure(tmp_path, monkeypatch):
    """The heartbeat thread swallows its own emission errors (a malformed
    counter is logged, never fatal) — an emission that raises does not kill
    the thread; it keeps ticking and stops cleanly."""
    cfg, source, output, emit_lines = make_env(tmp_path)
    state = RunState(cfg)
    hb = _Heartbeat(state, 3, 0.01)   # total 3; a 10 ms interval so several emissions land

    def boom(_hb: _Heartbeat) -> None:
        """Test helper: boom — raise so the swallow path runs."""
        raise RuntimeError("emit boom")

    monkeypatch.setattr(_Heartbeat, "_emit_line", boom)
    hb.start()
    time.sleep(0.05)
    hb.stop()
    assert not hb.is_alive()          # the thread survived and stopped cleanly


def test_progress_flush_failure_is_tolerated(tmp_path, monkeypatch):
    """The drain's finally flush tolerates a failing save — logged, never
    fatal: the run completes normally (the progress file is a best-effort
    consistency record; a failing filesystem never loses the run)."""
    import pdfs_to_epub.run_state as rs_mod

    def boom(*a, **k):
        """Test helper: boom — raise so the flush's except seam runs."""
        raise OSError("disk gone")

    monkeypatch.setattr(rs_mod, "save_progress", boom)
    cfg, source, output, emit_lines = make_env(tmp_path)
    pdf = touch_pdf(source / "book.pdf")
    md = md_path_for(output, source, pdf, True)
    epub = epub_path_for(pdf, source, output, False, True)

    def result_factory(p):
        """Test helper: result_factory — a converted result."""
        return {"status": "converted", "rel_path": p.name, "stem": p.stem,
                "md_file": str(md), "epub_file": str(epub),
                "already_converted": False}

    fake, _calls = fake_process(result_factory)
    state = RunState(cfg)
    run_conversion(state, [pdf], {}, {}, is_stopped=lambda: False,
                   process_pdf=fake, make_epub_bg=fake_make([]),
                   wait_for_window=fake_wait([]))
    assert state.count == 1 and state.total_converted == 1   # the run completed
