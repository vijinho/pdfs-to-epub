"""Hermetic tests for epub_jobs.retry_failed_epubs — the shared bounded retry (item 25).

Fake procs script exit codes; the backoff sleep is patched out so no test
actually waits. These pin the retry semantics both front ends share: bounded
attempts, exponential backoff messages, None-relaunch-as-win, cancel abort.
"""

import threading
from pathlib import Path

from pdfs_to_epub import epub_jobs


class FakeProc:
    """A subprocess stand-in whose poll()/wait() report a scripted exit code."""

    def __init__(self, rc):
        """Script the single exit code poll() reports."""
        self._rc = rc

    def poll(self):
        """Report the scripted exit code (job is already finished)."""
        return self._rc

    def kill(self):
        """No-op — the fake job is already done."""

    def wait(self, timeout=None):
        """Report the scripted exit code."""
        return self._rc


def _no_sleep(monkeypatch):
    """Patch the backoff wait so retries don't actually wait."""
    monkeypatch.setattr(epub_jobs, "_backoff_wait", lambda cancel_event, seconds: False)


def test_retry_succeeds_first_attempt(monkeypatch):
    """A retry that exits 0 on the first attempt reports success."""
    _no_sleep(monkeypatch)
    logs = []
    calls = []

    def relaunch(label, md, ef):
        """Test helper: relaunch."""
        calls.append(label)
        return FakeProc(0)

    outcomes = epub_jobs.retry_failed_epubs(
        [("a.pdf", Path("/m.md"), Path("/e.epub"))],
        relaunch=relaunch,
        on_log=lambda label, msg: logs.append((label, msg)),
    )
    assert outcomes == [("a.pdf", True)]
    assert calls == ["a.pdf"]
    assert [m for _, m in logs] == [
        "[EPUB-RETRY] a.pdf (attempt 1/3) — backing off 10s",
        "[EPUB-RETRY ✓] a.pdf",
    ]


def test_retry_succeeds_on_later_attempt(monkeypatch):
    """Failing builds keep retrying until one exits 0."""
    _no_sleep(monkeypatch)
    seq = iter([FakeProc(1), FakeProc(0)])

    outcomes = epub_jobs.retry_failed_epubs(
        [("a.pdf", Path("/m.md"), Path("/e.epub"))],
        relaunch=lambda label, md, ef: next(seq),
    )
    assert outcomes == [("a.pdf", True)]


def test_retry_exhausts_attempts(monkeypatch):
    """All attempts failing reports failure with the ✗ message."""
    _no_sleep(monkeypatch)
    logs = []

    outcomes = epub_jobs.retry_failed_epubs(
        [("a.pdf", Path("/m.md"), Path("/e.epub"))],
        relaunch=lambda label, md, ef: FakeProc(1),
        on_log=lambda label, msg: logs.append(msg),
    )
    assert outcomes == [("a.pdf", False)]
    assert len(logs) == 4  # three attempt messages + the final ✗
    assert "still failing after 3 attempts" in logs[-1]


def test_retry_none_relaunch_is_success_without_log(monkeypatch):
    """relaunch returning None (EPUB already exists) is a win — no ✓ log (matches the CLI)."""
    _no_sleep(monkeypatch)
    logs = []

    outcomes = epub_jobs.retry_failed_epubs(
        [("a.pdf", Path("/m.md"), Path("/e.epub"))],
        relaunch=lambda label, md, ef: None,
        on_log=lambda label, msg: logs.append(msg),
    )
    assert outcomes == [("a.pdf", True)]
    assert len(logs) == 1  # the attempt message only; no ✓
    assert "attempt 1/3" in logs[0]


def test_retry_cancelled_before_attempts(monkeypatch):
    """A set cancel_event abandons retries immediately — items report failure."""
    _no_sleep(monkeypatch)
    cancel = threading.Event()
    cancel.set()
    calls = []

    outcomes = epub_jobs.retry_failed_epubs(
        [("a.pdf", Path("/m.md"), Path("/e.epub"))],
        relaunch=lambda label, md, ef: calls.append(label) or FakeProc(1),
        cancel_event=cancel,
    )
    assert outcomes == [("a.pdf", False)]
    assert calls == []  # cancelled before any relaunch


def test_retry_cancelled_during_backoff(monkeypatch):
    """Cancel during the backoff sleep abandons the remaining attempts."""
    # _backoff_wait reporting True stands in for "cancelled while sleeping".
    monkeypatch.setattr(epub_jobs, "_backoff_wait", lambda cancel_event, seconds: True)
    logs = []

    outcomes = epub_jobs.retry_failed_epubs(
        [("a.pdf", Path("/m.md"), Path("/e.epub"))],
        relaunch=lambda label, md, ef: FakeProc(1),
        on_log=lambda label, msg: logs.append(msg),
        cancel_event=threading.Event(),
    )
    assert outcomes == [("a.pdf", False)]
    assert "backing off 10s" in logs[0]  # first attempt announced, then cancelled
    assert "still failing after 3 attempts" in logs[-1]


def test_retry_multiple_items_report_in_order(monkeypatch):
    """Outcomes keep the caller's order — one entry per failed item."""
    _no_sleep(monkeypatch)
    rc = {"a.pdf": 0, "b.pdf": 1}

    outcomes = epub_jobs.retry_failed_epubs(
        [("a.pdf", Path("/am.md"), Path("/ae.epub")),
         ("b.pdf", Path("/bm.md"), Path("/be.epub"))],
        relaunch=lambda label, md, ef: FakeProc(rc[label]),
    )
    assert outcomes == [("a.pdf", True), ("b.pdf", False)]