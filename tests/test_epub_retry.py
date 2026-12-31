"""Hermetic tests for epub_jobs.retry_failed_epubs — the shared bounded retry (item 25).

Fake procs script exit codes; the backoff sleep is patched out so no test
actually waits. These pin the retry semantics both front ends share: bounded
attempts, exponential backoff messages, None-relaunch-as-win, cancel abort.
"""

import threading
from pathlib import Path

from helpers import FakeProc

from pdfs_to_epub import epub_jobs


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
        "[EPUB-RETRY] a.pdf (attempt 1/1) — backing off 10s",
        "[EPUB-RETRY ✓] a.pdf",
    ]


def test_retry_succeeds_on_later_attempt(monkeypatch):
    """The mechanism honours an explicit `attempts` bound — a failing build
    keeps retrying until one exits 0 (roadmap 92 changed the DEFAULT to 1;
    the loop itself still supports more)."""
    _no_sleep(monkeypatch)
    seq = iter([FakeProc(1), FakeProc(0)])

    outcomes = epub_jobs.retry_failed_epubs(
        [("a.pdf", Path("/m.md"), Path("/e.epub"))],
        relaunch=lambda label, md, ef: next(seq),
        attempts=2,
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
    assert len(logs) == 2  # the single attempt message + the final ✗
    assert "still failing after 1 attempt" in logs[-1]


def test_default_attempts_defer_after_two_failures(monkeypatch):
    """Roadmap 92: the in-run cooldown — the default bound is 1 retry, so a
    persistently failing build is deferred after 2 consecutive in-run
    failures (the initial build failure + the retry failure) instead of
    consuming item 25's three in-run retries."""
    assert epub_jobs.EPUB_RETRY_ATTEMPTS == 1
    _no_sleep(monkeypatch)
    calls = []
    logs = []

    outcomes = epub_jobs.retry_failed_epubs(
        [("a.pdf", Path("/m.md"), Path("/e.epub"))],
        relaunch=lambda label, md, ef: calls.append(label) or FakeProc(1),
        on_log=lambda label, msg: logs.append(msg),
    )
    assert outcomes == [("a.pdf", False)]
    assert calls == ["a.pdf"]            # exactly one in-run retry, then defer
    assert "attempt 1/1" in logs[0]
    assert "still failing after 1 attempt" in logs[-1]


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
    assert "attempt 1/1" in logs[0]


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
    assert "still failing after 1 attempt" in logs[-1]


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

def test_launch_epub_job_force_bypasses_exists_skip(tmp_path, monkeypatch):
    """Roadmap 85: force=True launches even when the EPUB already exists
    (overwrite in place); without force the exists-skip returns (None, "skipped")."""
    md = tmp_path / "book.md"
    md.write_text("# t\n")
    epub = tmp_path / "book.epub"
    epub.write_bytes(b"epub")
    launched: list = []
    monkeypatch.setattr(epub_jobs, "make_epub_job",
                        lambda *a, **k: launched.append((a, k)) or object())
    assert epub_jobs.launch_epub_job(md, epub) == (None, "skipped")
    proc, status = epub_jobs.launch_epub_job(md, epub, force=True)
    assert status == "launched" and proc is not None
    assert len(launched) == 1
