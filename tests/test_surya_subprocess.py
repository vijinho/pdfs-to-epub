"""Hermetic tests for the surya_ocr process seams (roadmap 149).

Fake procs script the outcome shapes ``_run_ocr_subprocess`` reports (drained
stdout, exit codes, slice timeouts, health verdicts) — no real OCR run. These
pin the spawn/timeout/health/unstartable outcome contract, the kill helpers'
process-group semantics (killpg with a plain-kill fallback), the executable
lookup order (PATH first, conda env bin second), and the ``__main__`` CLI
block end-to-end via runpy (success / failure / validation-error exits).
"""

import io
import json
import runpy
import shutil
import subprocess
import sys
from pathlib import Path
from typing import cast

import pytest
from helpers import fake_ocr_writing_results, touch_pdf

import pdfs_to_epub.conda as conda_mod
import pdfs_to_epub.server_health as server_health
import pdfs_to_epub.surya_worker as surya_worker
from pdfs_to_epub.server_health import ServerUnhealthy


class GroupProc:
    """Stand-in exposing the pid/kill surface of a Popen (kill recorded)."""

    pid = 111

    def __init__(self):
        """Start un-killed."""
        self.killed = False

    def kill(self):
        """Record the kill."""
        self.killed = True


class FakeOCRProc:
    """Subprocess stand-in for ``_run_ocr_subprocess`` (stdout is a StringIO).

    ``slice_timeouts`` scripts how many ``wait()`` calls raise TimeoutExpired
    (a slice expiry — the deadline still bounds the wait); ``wait_rc`` is the
    exit code reported once the slices are spent (or immediately when zero).
    """

    def __init__(self, stdout_text: str = "", wait_rc: int = 0,
                 slice_timeouts: int = 0, pid: int = 424242):
        """Attach a scripted stdout stream and wait behaviour."""
        self.stdout = io.StringIO(stdout_text)
        self._wait_rc = wait_rc
        self._slice_timeouts = slice_timeouts
        self.pid = pid
        self.returncode: int | None = None   # set by wait(), as the real Popen does
        self.killed = False

    def wait(self, timeout=None):
        """Block until the scripted outcome: raise slice timeouts first."""
        if self._slice_timeouts > 0:
            self._slice_timeouts -= 1
            raise subprocess.TimeoutExpired(cmd="surya_ocr", timeout=timeout)
        self.returncode = self._wait_rc      # the real wait() sets returncode
        return self._wait_rc

    def kill(self):
        """Record the kill (the plain-kill fallback of the group kill)."""
        self.killed = True


def _fake_popen(monkeypatch, proc):
    """Point the module's Popen at a scripted fake process."""
    monkeypatch.setattr(surya_worker.subprocess, "Popen",
                        lambda cmd, **kw: proc)


def _subscriptable_popen(proc):
    """Build a Popen stand-in returning `proc`, safe under runpy re-execution.

    The module-level annotation ``subprocess.Popen[str] | None`` (and the
    two function annotations below it) evaluates eagerly on Python < 3.14 —
    PEP 649 defers annotation evaluation only from 3.14 — so a lambda as
    the Popen patch raises TypeError at module execution time on the CI
    matrix (a function is not subscriptable). __class_getitem__ keeps the
    class subscriptable; __new__ hands back the scripted proc.
    """
    class FakePopen:
        """Popen stand-in: subscriptable, instances are the scripted proc."""

        def __class_getitem__(cls, item):
            """Subscript support for the annotation (Popen[str])."""
            return cls

        def __new__(cls, cmd, **kw):
            """Return the scripted fake proc."""
            return proc

    return FakePopen


def test_run_ocr_subprocess_success_drains_stdout(monkeypatch):
    """The success contract: stdout is drained line-by-line by the reader
    thread and joined, the exit code is reported, and the current-proc
    tracker is cleared on every return path."""
    proc = FakeOCRProc(stdout_text="line one\nline two\n", wait_rc=0)
    _fake_popen(monkeypatch, proc)
    out, rc = surya_worker._run_ocr_subprocess(
        ["surya_ocr", "book.pdf"], {"PATH": "/usr/bin"}, "book.pdf", timeout=10)
    assert rc == 0
    assert out == "line one\nline two\n"      # every line drained, in order
    assert surya_worker._current_proc is None  # tracker cleared


def test_run_ocr_subprocess_timeout_kills_group(monkeypatch):
    """The deadline contract (roadmap 89): when the deadline passes while
    the process is alive, the process group is killed, the child reaped, and
    TimeoutExpired propagates so the caller can distinguish a timeout from a
    fast failure. Slice expiries alone never time out — only the deadline."""
    proc = FakeOCRProc(slice_timeouts=10 ** 6)   # every wait times out
    _fake_popen(monkeypatch, proc)
    killed: list[int] = []
    monkeypatch.setattr(surya_worker.os, "killpg", lambda pid, sig: killed.append(pid))
    with pytest.raises(subprocess.TimeoutExpired):
        surya_worker._run_ocr_subprocess(
            ["surya_ocr", "book.pdf"], {}, "book.pdf", timeout=0.05)
    assert killed == [proc.pid]                  # the group was killed once
    assert surya_worker._current_proc is None    # tracker cleared on the raise path


def test_run_ocr_subprocess_health_verdict_defers(monkeypatch):
    """The roadmap 98 seam: a health verdict mid-book kills the group,
    reaps the child, and raises ServerUnhealthy — the book is deferred,
    never failed for the server."""
    proc = FakeOCRProc(slice_timeouts=10 ** 6)
    _fake_popen(monkeypatch, proc)
    killed: list[int] = []
    monkeypatch.setattr(surya_worker.os, "killpg", lambda pid, sig: killed.append(pid))
    # Zero interval: the first slice expiry is already due — the probe fires.
    monkeypatch.setattr(surya_worker, "HEALTH_CHECK_INTERVAL_SECONDS", 0.0)
    probes: list[int] = []

    def probe() -> str | None:
        """Test helper: probe — a verdict string (unhealthy server)."""
        probes.append(1)
        return "server unreachable"

    with pytest.raises(ServerUnhealthy):
        surya_worker._run_ocr_subprocess(
            ["surya_ocr", "book.pdf"], {}, "book.pdf", timeout=30,
            health_probe=probe)
    assert probes                          # the probe ran at least once
    assert killed == [proc.pid]            # the group was killed for the verdict
    assert surya_worker._current_proc is None


def test_run_ocr_subprocess_unstartable_returns_none(monkeypatch):
    """The unstartable contract: a missing executable (FileNotFoundError)
    and any other spawn failure (OSError) both return None — the caller
    fails the book without a traceback."""

    def missing(cmd, **kw):
        """Test helper: missing — raise the not-found shape."""
        raise FileNotFoundError("no surya_ocr")

    monkeypatch.setattr(surya_worker.subprocess, "Popen", missing)
    assert surya_worker._run_ocr_subprocess(["surya_ocr"], {}, "book.pdf") is None

    def boom(cmd, **kw):
        """Test helper: boom — raise a generic spawn failure."""
        raise OSError("fork failed")

    monkeypatch.setattr(surya_worker.subprocess, "Popen", boom)
    assert surya_worker._run_ocr_subprocess(["surya_ocr"], {}, "book.pdf") is None
    assert surya_worker._current_proc is None


def test_kill_current_ocr_semantics(monkeypatch):
    """kill_current_ocr is idempotent and best-effort: no current proc is a
    no-op; the process group kill wins when it works; a killpg failure falls
    back to a plain kill; a kill that also raises is swallowed."""

    # No current proc — the None guard returns without touching anything.
    surya_worker._set_current_proc(None)
    surya_worker.kill_current_ocr()

    # killpg succeeds — the plain kill is not needed, the tracker clears.
    monkeypatch.setattr(surya_worker.os, "killpg", lambda pid, sig: None)
    p = cast(subprocess.Popen, GroupProc())
    surya_worker._set_current_proc(p)
    surya_worker.kill_current_ocr()
    assert surya_worker._current_proc is None

    # killpg raises (no such group) — the plain kill fallback fires.
    def no_group(pid, sig):
        """Test helper: no_group — raise the missing-group shape."""
        raise ProcessLookupError(pid)

    monkeypatch.setattr(surya_worker.os, "killpg", no_group)
    p2 = cast(subprocess.Popen, GroupProc())
    surya_worker._set_current_proc(p2)
    surya_worker.kill_current_ocr()
    assert p2.killed                        # the fallback killed it

    # Both raise — the process is already dead; the exception is swallowed.
    class DeadProc:
        """Stand-in whose kill raises (the process already exited)."""

        pid = 222

        def kill(self):
            """Raise — the best-effort contract swallows it."""
            raise OSError("already dead")

    surya_worker._set_current_proc(cast(subprocess.Popen, DeadProc()))
    surya_worker.kill_current_ocr()         # never raises


def test_kill_ocr_group_falls_back_to_plain_kill(monkeypatch):
    """_kill_ocr_group: the group kill wins when it works; a killpg failure
    falls back to a plain kill (never leaves a job running)."""
    monkeypatch.setattr(surya_worker.os, "killpg", lambda pid, sig: None)
    surya_worker._kill_ocr_group(cast(subprocess.Popen, GroupProc()))  # group path

    def no_group(pid, sig):
        """Test helper: no_group — raise the missing-group shape."""
        raise ProcessLookupError(pid)

    monkeypatch.setattr(surya_worker.os, "killpg", no_group)
    p = GroupProc()
    surya_worker._kill_ocr_group(cast(subprocess.Popen, p))
    assert p.killed                         # the fallback killed it


def test_surya_ocr_path_lookup_order(monkeypatch, tmp_path):
    """The executable lookup (lines 137-149): PATH wins when present; else
    the conda env's bin candidate wins; else None (never a crash)."""
    # PATH hit — returned as-is, the conda scan never runs.
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/surya_ocr")
    assert surya_worker.surya_ocr_path() == "/usr/bin/surya_ocr"

    # No PATH hit — the conda env bin candidate wins.
    monkeypatch.setattr(shutil, "which", lambda name: None)
    bin_dir = tmp_path / "envs" / "surya" / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "surya_ocr").write_text("#!/bin/sh\n")
    monkeypatch.setattr(surya_worker, "find_env_bin", lambda: bin_dir)
    assert surya_worker.surya_ocr_path() == str(bin_dir / "surya_ocr")

    # Neither surface has it — None (the caller logs and fails the book).
    monkeypatch.setattr(surya_worker, "find_env_bin", lambda: None)
    assert surya_worker.surya_ocr_path() is None


def test_ensure_surya_ocr_delegates(monkeypatch):
    """ensure_surya_ocr is a thin delegation to the shared conda bootstrap
    (one canonical home per fact) — its result passes straight through."""
    monkeypatch.setattr(surya_worker, "ensure_surya_env", lambda: True)
    assert surya_worker.ensure_surya_ocr() is True


# ── The __main__ CLI block (runpy re-executes the module under __main__) ────
# Module-attribute patches do not reach the re-executed namespace, so the
# seams are patched at the shared-module level: shutil.which (the executable
# lookup), server_health.server_health_check (the dispatch-time health gate),
# and subprocess.Popen (the OCR spawn). The results.json is pre-written where
# the OCR dispatch expects it.

def _run_surya_main(monkeypatch, argv) -> None:
    """Test helper: _run_surya_main — execute the module's __main__ block."""
    monkeypatch.setattr(sys, "argv", argv)
    runpy.run_module("pdfs_to_epub.surya_worker", run_name="__main__")


def test_surya_main_cli_success(tmp_path, monkeypatch, capsys):
    """The success path end-to-end: a valid PDF dispatches, the OCR result
    is consumed, the Markdown lands, and the CLI prints Success (exit 0)."""
    pdf = touch_pdf(tmp_path / "book.pdf")
    out = tmp_path / "out"
    mdc = out / "book"                       # <output>/<stem>/ — the flat layout
    mdc.mkdir(parents=True)
    (mdc / "results.json").write_text(json.dumps(
        {"book": [{"page": 1, "blocks": [
            {"label": "text", "reading_order": 0, "confidence": 0.9,
             "html": "hello world"}]}]}))

    monkeypatch.setattr(shutil, "which", lambda name: "/fake/surya_ocr")
    monkeypatch.setattr(server_health, "server_health_check", lambda: (True, ""))
    # Subscriptable stand-in: the re-executed module evaluates the
    # Popen[str] annotation eagerly on Python < 3.14 (PEP 649).
    monkeypatch.setattr(surya_worker.subprocess, "Popen",
                        _subscriptable_popen(FakeOCRProc(wait_rc=0)))
    _run_surya_main(monkeypatch, ["surya_worker", str(pdf),
                                  "--output_dir", str(out),
                                  "--parallel", "1", "--cpu-cores", "4"])
    assert "Success:" in capsys.readouterr().out


def test_surya_main_cli_failure(tmp_path, monkeypatch, capsys):
    """The failure path: no executable anywhere — run_surya_single returns
    None and the CLI prints Failed with exit 1 (the book is never lost
    silently)."""
    pdf = touch_pdf(tmp_path / "book.pdf")
    monkeypatch.setattr(shutil, "which", lambda name: None)
    # The re-executed module pulls find_env_bin from the conda module at
    # execution time — patch the shared module, not surya_worker's namespace.
    monkeypatch.setattr(conda_mod, "find_env_bin", lambda: None)
    monkeypatch.setattr(server_health, "server_health_check", lambda: (True, ""))
    with pytest.raises(SystemExit) as exc:
        _run_surya_main(monkeypatch, ["surya_worker", str(pdf),
                                      "--output_dir", str(tmp_path / "out"),
                                      "--parallel", "1", "--cpu-cores", "4"])
    assert exc.value.code == 1
    assert "Failed: book.pdf" in capsys.readouterr().out


def test_surya_main_cli_validation_error(tmp_path, monkeypatch, capsys):
    """The validation seam: a non-file pdf_path exits 2 with the message on
    stderr (the same validation contract the CLI carries)."""
    monkeypatch.setattr(sys, "argv",
                        ["surya_worker", str(tmp_path / "missing.pdf"),
                         "--output_dir", str(tmp_path / "out")])
    with pytest.raises(SystemExit) as exc:
        runpy.run_module("pdfs_to_epub.surya_worker", run_name="__main__")
    assert exc.value.code == 2
    assert "not a file" in capsys.readouterr().err


# ── Coverage pins (roadmap 149) — the checkpoint/reader seams and the
#    run_surya_single failure shapes (fake OCR subprocess, hermetic) ─────────

def test_checkpoint_manifest_write_failure_tolerated(tmp_path, monkeypatch):
    """_save_checkpoint: a failing manifest commit (the crash-durable write)
    is warned and the tmp cleaned up — the fragments survive (their pages
    re-OCR on resume); the failure never propagates."""
    ck = tmp_path / "ckpt"

    def boom(tmp, path, text, **kw):
        """Test helper: boom — raise so the manifest commit fails."""
        raise OSError("disk gone")

    monkeypatch.setattr(surya_worker, "atomic_replace", boom)
    surya_worker._save_checkpoint(ck, [{"page": 1, "blocks": []}], 10)  # never raises
    assert not (ck / "manifest.json").exists()        # the commit did not land
    assert surya_worker._checkpoint_fragment(ck, 1).exists()  # the fragment survived


def test_run_ocr_subprocess_reader_failure_tolerated(monkeypatch):
    """The reader thread swallows its own iteration failures (pipe close /
    proc death) — a raising stdout stream does not kill the wait: the run
    still reports the exit code (nothing drained)."""

    class BrokenStream:
        """stdout stand-in whose iteration raises immediately."""

        def __iter__(self):
            """Raise — the reader thread's except seam runs."""
            raise RuntimeError("pipe closed")

    proc = FakeOCRProc(wait_rc=0)
    proc.stdout = BrokenStream()
    _fake_popen(monkeypatch, proc)
    out, rc = surya_worker._run_ocr_subprocess(
        ["surya_ocr", "book.pdf"], {}, "book.pdf", timeout=10)
    assert rc == 0
    assert out == ""                       # nothing drained — the reader died


def test_run_surya_single_defers_on_unhealthy_server(tmp_path, monkeypatch):
    """run_surya_single: an unhealthy server at dispatch defers the book —
    ServerUnhealthy propagates (no retry event); the OCR never dispatches."""
    pdf = touch_pdf(tmp_path / "book.pdf")
    out = tmp_path / "out"
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: "/fake/surya_ocr")
    monkeypatch.setattr(surya_worker, "server_health_check", lambda: (False, "server dead"))
    seen: list = []
    monkeypatch.setattr(surya_worker, "_run_ocr_subprocess",
                        fake_ocr_writing_results(out, "book", {}, seen=seen))
    with pytest.raises(ServerUnhealthy):
        surya_worker.run_surya_single(pdf, out, 1, 96, 4)
    assert seen == []                        # the OCR never dispatched


def test_run_surya_single_ocr_failure_returns_none(tmp_path, monkeypatch):
    """run_surya_single: the OCR subprocess returning None (spawn failure)
    fails the book — a None result, no Markdown written."""
    pdf = touch_pdf(tmp_path / "book.pdf")
    out = tmp_path / "out"
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: "/fake/surya_ocr")
    monkeypatch.setattr(surya_worker, "server_health_check", lambda: (True, ""))
    monkeypatch.setattr(surya_worker, "_run_ocr_subprocess", lambda *a, **k: None)
    assert surya_worker.run_surya_single(pdf, out, 1, 96, 4) is None


def test_run_surya_single_missing_results_json_fails(tmp_path, monkeypatch):
    """run_surya_single: a successful OCR run with no results.json on disk
    fails the book — the output is not where the pipeline expects it."""
    pdf = touch_pdf(tmp_path / "book.pdf")
    out = tmp_path / "out"
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: "/fake/surya_ocr")
    monkeypatch.setattr(surya_worker, "server_health_check", lambda: (True, ""))
    # (output, 0) — success, but nothing was written to disk.
    monkeypatch.setattr(surya_worker, "_run_ocr_subprocess", lambda *a, **k: ("done", 0))
    assert surya_worker.run_surya_single(pdf, out, 1, 96, 4) is None


def test_run_surya_single_corrupt_results_json_fails(tmp_path, monkeypatch):
    """run_surya_single: a corrupt results.json fails the book — the parse
    error is reported, never swallowed into a success."""
    pdf = touch_pdf(tmp_path / "book.pdf")
    out = tmp_path / "out"
    (out / "book").mkdir(parents=True)
    (out / "book" / "results.json").write_text("{not json")
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: "/fake/surya_ocr")
    monkeypatch.setattr(surya_worker, "server_health_check", lambda: (True, ""))
    monkeypatch.setattr(surya_worker, "_run_ocr_subprocess", lambda *a, **k: ("done", 0))
    assert surya_worker.run_surya_single(pdf, out, 1, 96, 4) is None


def test_run_surya_single_empty_markdown_fails(tmp_path, monkeypatch):
    """run_surya_single: an OCR run producing no text at all fails the book —
    an empty Markdown is never shipped (the caller retries/defers)."""
    pdf = touch_pdf(tmp_path / "book.pdf")
    out = tmp_path / "out"
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: "/fake/surya_ocr")
    monkeypatch.setattr(surya_worker, "server_health_check", lambda: (True, ""))
    monkeypatch.setattr(surya_worker, "_run_ocr_subprocess",
                        fake_ocr_writing_results(out, "book", {"book": []}))
    assert surya_worker.run_surya_single(pdf, out, 1, 96, 4) is None


def test_run_surya_single_md_write_failure_fails(tmp_path, monkeypatch):
    """run_surya_single: a failing Markdown write fails the book — the error
    is reported, never swallowed into a success."""
    pdf = touch_pdf(tmp_path / "book.pdf")
    out = tmp_path / "out"
    (out / "book" / "book.md").mkdir(parents=True)   # a directory in the md's place
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: "/fake/surya_ocr")
    monkeypatch.setattr(surya_worker, "server_health_check", lambda: (True, ""))
    monkeypatch.setattr(surya_worker, "_run_ocr_subprocess",
                        fake_ocr_writing_results(out, "book", {"book": [
                            {"page": 1, "blocks": [
                                {"label": "text", "reading_order": 0,
                                 "confidence": 0.9, "html": "hello"}]}]}))
    assert surya_worker.run_surya_single(pdf, out, 1, 96, 4) is None


def test_run_surya_single_page_modes_recorded(tmp_path, monkeypatch):
    """run_surya_single quality recording: forced OCR with a known page set
    records every requested page as OCR'd (the page_range branch)."""
    pdf = touch_pdf(tmp_path / "book.pdf")
    out = tmp_path / "out"
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: "/fake/surya_ocr")
    monkeypatch.setattr(surya_worker, "server_health_check", lambda: (True, ""))
    monkeypatch.setattr(surya_worker, "_run_ocr_subprocess",
                        fake_ocr_writing_results(out, "book", {"book": [
                            {"page": 1, "blocks": [
                                {"label": "text", "reading_order": 0,
                                 "confidence": 0.9, "html": "hello"}]}]}))
    # force_ocr skips the fast path; the page set is known → recorded as OCR.
    md = surya_worker.run_surya_single(pdf, out, 1, 96, 4, force_ocr=True,
                                       page_range=[1])
    assert md is not None
    quality = json.loads((out / "book" / "quality.json").read_text(encoding="utf-8"))
    assert quality["page_modes"] == [{"page": 1, "mode": "ocr"}]
    assert quality["mode_summary"]["ocr"] == 1


def test_run_surya_single_quality_write_failure_tolerated(tmp_path, monkeypatch):
    """run_surya_single: a failing quality.json write is warned, never fatal —
    the Markdown still ships (quality reporting is best-effort)."""
    pdf = touch_pdf(tmp_path / "book.pdf")
    out = tmp_path / "out"
    (out / "book" / "quality.json").mkdir(parents=True)   # a directory in its place
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: "/fake/surya_ocr")
    monkeypatch.setattr(surya_worker, "server_health_check", lambda: (True, ""))
    monkeypatch.setattr(surya_worker, "_run_ocr_subprocess",
                        fake_ocr_writing_results(out, "book", {"book": [
                            {"page": 1, "blocks": [
                                {"label": "text", "reading_order": 0,
                                 "confidence": 0.9, "html": "hello"}]}]}))
    md = surya_worker.run_surya_single(pdf, out, 1, 96, 4)
    assert md is not None and md.exists()       # the Markdown ships anyway


def test_run_surya_single_progress_cb_raises_tolerated(tmp_path, monkeypatch):
    """run_surya_single: a raising progress_cb at completion is swallowed —
    the book completes normally (progress reporting is best-effort)."""
    pdf = touch_pdf(tmp_path / "book.pdf")
    out = tmp_path / "out"
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: "/fake/surya_ocr")
    monkeypatch.setattr(surya_worker, "server_health_check", lambda: (True, ""))
    monkeypatch.setattr(surya_worker, "_run_ocr_subprocess",
                        fake_ocr_writing_results(out, "book", {"book": [
                            {"page": 1, "blocks": [
                                {"label": "text", "reading_order": 0,
                                 "confidence": 0.9, "html": "hello"}]}]}))

    def cb(fraction):
        """Test helper: cb — raise so the progress seam's except runs."""
        raise RuntimeError("cb boom")

    md = surya_worker.run_surya_single(pdf, out, 1, 96, 4, progress_cb=cb)
    assert md is not None                       # the book completed despite the raise


def test_surya_backend_availability_and_run_delegation(monkeypatch):
    """SuryaBackend: is_available delegates to the conda bootstrap; run
    delegates to run_surya_single with the caller's arguments intact."""
    monkeypatch.setattr(surya_worker, "ensure_surya_env", lambda: True)
    backend = surya_worker.SuryaBackend()
    assert backend.is_available() is True

    seen: list = []

    def fake_single(pdf_path, output_dir, parallel, dpi, cpu_cores, *a, **kw):
        """Test helper: fake_single — record the delegation, return a path."""
        seen.append((pdf_path, output_dir, parallel, dpi, cpu_cores, a, kw))
        return Path("/tmp/book.md")

    monkeypatch.setattr(surya_worker, "run_surya_single", fake_single)
    result = backend.run(Path("/tmp/book.pdf"), Path("/tmp/out"),
                         parallel=2, dpi=96, cpu_cores=4, keep_alive=False)
    assert result == Path("/tmp/book.md")
    pdf_path, out_dir, parallel, dpi, cpu_cores, rest, kw = seen[0]
    assert pdf_path == Path("/tmp/book.pdf") and out_dir == Path("/tmp/out")
    assert (parallel, dpi, cpu_cores) == (2, 96, 4)
    assert rest[0] is False                     # keep_alive rides positionally
    assert kw["force_ocr"] is False             # the opt-in flags ride as kwargs


def test_auto_parallel_delegates_to_ocr_owner(monkeypatch):
    """_auto_parallel delegates to the shared ocr auto-parallel owner with
    the surya backend name (one canonical home per fact)."""
    import pdfs_to_epub.ocr as ocr_mod

    seen: list = []

    def fake_for(name):
        """Test helper: fake_for — record the backend name, return 6."""
        seen.append(name)
        return 6

    monkeypatch.setattr(ocr_mod, "auto_parallel_for", fake_for)
    assert surya_worker._auto_parallel() == 6
    assert seen == ["surya"]


def test_process_batch_collects_successes_skips_failures(tmp_path, monkeypatch):
    """process_batch: strict sequential processing; a failed book (None
    result) is logged and skipped — successful Markdown paths collect in
    order."""
    src = tmp_path / "src"
    src.mkdir()
    a = touch_pdf(src / "a.pdf")
    b = touch_pdf(src / "b.pdf")
    out = tmp_path / "out"
    (out / "a").mkdir(parents=True)
    (out / "a" / "a.md").write_text("# a\n")

    def fake_single(pdf_path, output_dir, parallel, dpi, cpu_cores, **kw):
        """Test helper: fake_single — succeed for a, fail for b."""
        if pdf_path.stem == "a":
            return out / "a" / "a.md"
        return None

    monkeypatch.setattr(surya_worker, "run_surya_single", fake_single)
    results = surya_worker.process_batch([a, b], out, 1, 96, 4)
    assert results == [(a, out / "a" / "a.md")]     # only the successful book