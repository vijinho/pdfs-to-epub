"""Hermetic tests for the epub_jobs tracker and job seams (roadmap 149).

Fake procs script the outcome shapes the tracker reports (exit codes, a
still-running job, a raising poll/wait) — nothing spawns a real build. These
pin the EpubJobTracker outcome contract (kill_all / wait_all reap failures),
the retry-job wait seams (_wait_one_job cancel/timeout, _backoff_wait's
cancel-aware wait), the launch argv shape (make_epub_job), and the
warn-only hook's OSError branch (run_completion_hook).
"""

import subprocess
import threading

from helpers import FakeProc

from pdfs_to_epub import epub_jobs


class FakeRunningProc:
    """Subprocess stand-in reporting a still-running job (poll -> None).

    ``wait_rc`` scripts what the reap wait returns; ``wait_raises`` makes the
    reap wait raise instead (the kill+reap best-effort exception path).
    """

    def __init__(self, wait_rc=0, wait_raises=False):
        """Script the reap-wait outcome."""
        self._wait_rc = wait_rc
        self._wait_raises = wait_raises
        self.killed = False

    def poll(self):
        """Report "still running" (rc None) forever."""
        return None

    def kill(self):
        """Record the kill (the tracker's terminate step)."""
        self.killed = True

    def wait(self, timeout=None):
        """Reap the job — return the scripted rc or raise."""
        if self._wait_raises:
            raise OSError("reap failed")
        return self._wait_rc


class FakePollErrorProc:
    """Subprocess stand-in whose poll raises (the tracker's poll-failure path)."""

    def poll(self):
        """Raise — the caller treats a failing poll as a failed job."""
        raise RuntimeError("poll boom")

    def kill(self):
        """No-op."""

    def wait(self, timeout=None):
        """Report 0."""
        return 0


def test_kill_all_reports_exited_live_and_failing_jobs():
    """kill_all: an already-exited job keeps its return code; a live job is
    killed and reported -1 (its reap wait raising is tolerated — best-effort);
    a job whose poll raises is reported -1. The entries are consumed (no
    double-report on a second kill_all), and the outcomes keep insertion
    order."""
    tracker = epub_jobs.EpubJobTracker()
    done = FakeProc(0)                   # already exited — keeps rc 0
    live = FakeRunningProc(wait_raises=True)   # still running — killed, reap raises
    bad = FakePollErrorProc()            # poll raises — reports -1
    tracker.add(done, "a.pdf")
    tracker.add(live, "b.pdf")
    tracker.add(bad, "c.pdf")

    outcomes = tracker.kill_all()
    assert outcomes == [("a.pdf", 0), ("b.pdf", -1), ("c.pdf", -1)]
    assert live.killed                      # the live job was terminated
    assert len(tracker) == 0                # consumed — a second call reports nothing
    assert tracker.kill_all() == []


def test_kill_proc_tolerates_none_and_kill_failure():
    """_kill_proc is best-effort: a None process is a no-op, and a kill that
    raises (already dead/exited) never propagates."""
    epub_jobs._kill_proc(None)              # None guard — returns, never raises

    class ExplodingProc:
        """Stand-in whose kill raises (the process already exited)."""

        def kill(self):
            """Raise — the best-effort contract swallows it."""
            raise OSError("already dead")

    epub_jobs._kill_proc(ExplodingProc())   # the exception path — swallowed


def test_wait_one_job_cancel_and_timeout_report_minus_one():
    """_wait_one_job (the retry-job wait): a set cancel_event kills and
    reports -1; an expired deadline kills, best-effort reaps (a raising reap
    is tolerated), and reports -1. A finished job returns its rc immediately
    (the poll-first contract); a job that stays running for one poll cycle
    returns its rc after the sleep cadence."""
    cancelled = FakeRunningProc()
    event = threading.Event()
    event.set()
    assert epub_jobs._wait_one_job(cancelled, event) == -1
    assert cancelled.killed                 # the cancel killed the job

    timed_out = FakeRunningProc(wait_raises=True)   # the reap wait raises
    assert epub_jobs._wait_one_job(timed_out, None, timeout=0) == -1
    assert timed_out.killed                 # the deadline killed the job

    finished = FakeProc(3)                  # already exited — immediate report
    assert epub_jobs._wait_one_job(finished, None) == 3

    class LatePollProc:
        """Stand-in that reports "still running" once, then exits 0."""

        def __init__(self):
            """Start with zero polls."""
            self.polls = 0

        def poll(self):
            """None on the first poll (the cadence line runs), then 0."""
            self.polls += 1
            return None if self.polls < 2 else 0

        def kill(self):
            """No-op."""

        def wait(self, timeout=None):
            """Report 0."""
            return 0

    assert epub_jobs._wait_one_job(LatePollProc(), None) == 0   # after one sleep cycle


def test_backoff_wait_cancel_event_interrupts():
    """_backoff_wait: with a cancel_event the wait is interruptible — a set
    event returns True immediately (Cancel never hangs on a retry, B7);
    without one it is a plain sleep returning False (the CLI path)."""
    event = threading.Event()
    event.set()
    assert epub_jobs._backoff_wait(event, 30) is True    # set event — immediate True
    assert epub_jobs._backoff_wait(None, 0.01) is False  # no event — plain sleep


def test_wait_all_reap_failures_report_minus_one_in_order():
    """wait_all's timeout and stop aborts kill every still-running job; a
    reap wait that raises is tolerated (best-effort) and the job still
    reports -1. Outcomes keep insertion order in both abort paths."""
    # Timeout path: timeout=0 — the deadline is already expired; the reap
    # wait raises (the tolerate-and-report -1 branch).
    tracker = epub_jobs.EpubJobTracker()
    job = FakeRunningProc(wait_raises=True)
    tracker.add(job, "a.pdf")
    outcomes = tracker.wait_all(timeout=0)
    assert outcomes == [("a.pdf", -1)]
    assert job.killed

    # Stop path (B106): is_stopped True — the same kill+reap semantics.
    tracker2 = epub_jobs.EpubJobTracker()
    job2 = FakeRunningProc(wait_raises=True)
    tracker2.add(job2, "b.pdf")
    outcomes2 = tracker2.wait_all(is_stopped=lambda: True)
    assert outcomes2 == [("b.pdf", -1)]
    assert job2.killed


def test_make_epub_job_argv_shape(tmp_path):
    """make_epub_job builds the argv list: --strict-epub rides only when
    requested; --cover only when the cover file exists (a best-effort cover
    path that may not exist is silently omitted). The Popen is faked —
    nothing spawns."""
    md = tmp_path / "book.md"
    md.write_text("# done\n")
    epub = tmp_path / "book.epub"
    cover = tmp_path / "cover.png"
    cover.write_bytes(b"\x89PNG")

    recorded: list[list[str]] = []

    def fake_popen(cmd, **kw):
        """Test helper: fake_popen — record the argv, stand in for Popen."""
        recorded.append(list(cmd))
        return FakeProc(0)

    original_popen = subprocess.Popen
    subprocess.Popen = fake_popen
    try:
        epub_jobs.make_epub_job(md, epub, strict_epub=True, cover=cover)
        epub_jobs.make_epub_job(md, epub, strict_epub=False,
                                cover=tmp_path / "missing.png")
    finally:
        subprocess.Popen = original_popen

    assert "--strict-epub" in recorded[0]           # strict rides when requested
    assert ["--cover", str(cover)] == recorded[0][-2:]   # existing cover rides
    assert "--cover" not in recorded[1]             # a missing cover is omitted
    assert "--strict-epub" not in recorded[1]


def test_completion_hook_oserror_warns(tmp_path, monkeypatch):
    """run_completion_hook is warn-only on every failure: an OSError from the
    script run (beyond the named FileNotFoundError/PermissionError/timeout
    cases) returns a one-line WARNING and never raises."""
    def boom(args, timeout):
        """Test helper: boom — raise OSError so the catch-all branch runs."""
        raise OSError("not permitted")

    monkeypatch.setattr(epub_jobs, "run_text", boom)
    warning = epub_jobs.run_completion_hook(str(tmp_path / "hook.sh"),
                                            epub_file=tmp_path / "book.epub")
    assert warning is not None
    assert warning.startswith("WARNING: on-complete script could not run")