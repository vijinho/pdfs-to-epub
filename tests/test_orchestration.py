"""Hermetic tests for the shared orchestration layer (D3).

window_hours.in_window / seconds_until_open / settings_bounds, epub_jobs
(make_epub_job argv + EpubJobTracker wait semantics), and the conda
ensure_surya_env facade are all tested here — no real sleeps, no real
subprocesses (Popen/wait are monkeypatched).
"""

import subprocess
import sys
from datetime import datetime
from unittest.mock import MagicMock

import pdfs_to_epub.conda as conda
import pdfs_to_epub.epub_jobs as epub_jobs
from pdfs_to_epub.window_hours import in_window, seconds_until_open, settings_bounds

# ─── in_window ─────────────────────────────────────────────────────────────

def test_in_window_start_equals_stop_covers_all_hours():
    """Tests in window start equals stop covers all hours."""
    assert in_window(7, 7, datetime(2026, 12, 24, 3)) is True
    assert in_window(3, 3, datetime(2026, 12, 24, 22)) is True


def test_in_window_midnight_start():
    """Tests in window midnight start."""
    assert in_window(0, 7, datetime(2026, 12, 24, 3)) is True
    assert in_window(0, 7, datetime(2026, 12, 24, 6, 59)) is True
    assert in_window(0, 7, datetime(2026, 12, 24, 7)) is False
    assert in_window(0, 7, datetime(2026, 12, 24, 23)) is False


def test_in_window_midnight_start_open_ended():
    # off window (start=0, stop=24): always open
    """Tests in window midnight start open ended."""
    assert in_window(0, 24, datetime(2026, 12, 24, 0)) is True
    assert in_window(0, 24, datetime(2026, 12, 24, 23, 59)) is True


def test_in_window_settings_window_no_wrap():
    """Tests in window settings window no wrap."""
    assert in_window(7, 12, datetime(2026, 12, 24, 7)) is True
    assert in_window(7, 12, datetime(2026, 12, 24, 11, 59)) is True
    assert in_window(7, 12, datetime(2026, 12, 24, 12)) is False
    assert in_window(7, 12, datetime(2026, 12, 24, 6)) is False


def test_in_window_wrapping_midnight():
    # 22–6 wrap
    """Tests in window wrapping midnight."""
    assert in_window(22, 6, datetime(2026, 12, 24, 22)) is True
    assert in_window(22, 6, datetime(2026, 12, 24, 3)) is True
    assert in_window(22, 6, datetime(2026, 12, 24, 5, 59)) is True
    assert in_window(22, 6, datetime(2026, 12, 24, 6)) is False
    assert in_window(22, 6, datetime(2026, 12, 24, 12)) is False
    assert in_window(22, 6, datetime(2026, 12, 24, 21)) is False


# ─── seconds_until_open ─────────────────────────────────────────────────────

def test_seconds_until_open_inside_returns_none():
    """Tests seconds until open inside returns none."""
    assert seconds_until_open(0, 7, datetime(2026, 12, 24, 3)) is None
    assert seconds_until_open(22, 6, datetime(2026, 12, 24, 23)) is None


def test_seconds_until_open_midnight_start_outside():
    # outside (10:00), window 0–7: wait until midnight
    """Tests seconds until open midnight start outside."""
    wait = seconds_until_open(0, 7, datetime(2026, 12, 24, 10, 0, 0))
    assert wait == 14 * 3600  # now 10:00 → next midnight is 14h away


def test_seconds_until_open_wrap_outside_past_start():
    # 22–6 wrap, now 23:00 is INSIDE; now 20:00 is outside
    """Tests seconds until open wrap outside past start."""
    wait = seconds_until_open(22, 6, datetime(2026, 12, 24, 20, 0, 0))
    assert wait == 2 * 3600  # 20:00 → 22:00


def test_seconds_until_open_wrap_outside_before_start():
    # 22–6 wrap, now 8:00 → outside (8 >= 6 and < 22)
    """Tests seconds until open wrap outside before start."""
    wait = seconds_until_open(22, 6, datetime(2026, 12, 24, 8, 0, 0))
    assert wait == 14 * 3600  # 8:00 → next 22:00


def test_seconds_until_open_never_negative():
    """Seconds-until-open: None exactly inside the window, positive wait outside."""
    for hour in range(24):
        for start in (0, 7, 22):
            for stop in (0, 6, 8, 12, 24):
                now = datetime(2026, 12, 24, hour, 30)
                wait = seconds_until_open(start, stop, now)
                # B66: pin both branches via the public in_window — inside the
                # window the wait must be None; outside it must be a positive
                # wait (the old `wait is None or wait >= 0` second disjunct is
                # structurally guaranteed by max(0, ...) and never failed).
                if in_window(start, stop, now):
                    assert wait is None
                else:
                    assert wait is not None and wait > 0


# ─── settings_bounds ───────────────────────────────────────────────────────

def test_settings_bounds_disabled_returns_none():
    """Tests settings bounds disabled returns none."""
    assert settings_bounds({"running_hours_enabled": False}) is None
    assert settings_bounds({}) is None


def test_settings_bounds_enabled():
    """Tests settings bounds enabled."""
    assert settings_bounds({"running_hours_enabled": True, "start_hour": 9, "stop_hour": 18}) == (9, 18)


def test_settings_bounds_defaults():
    # missing hours fall back to the same defaults the GUI/CLI use
    """Tests settings bounds defaults."""
    assert settings_bounds({"running_hours_enabled": True}) == (0, 8)


# ─── epub_jobs.make_epub_job ───────────────────────────────────────────────

def test_make_epub_job_argv(monkeypatch, tmp_path):
    """Tests make epub job argv."""
    captured = {}

    def fake_popen(cmd, **kwargs):
        """Test helper: fake_popen."""
        captured["cmd"] = cmd
        captured["kwargs"] = kwargs
        return MagicMock()

    monkeypatch.setattr(epub_jobs.subprocess, "Popen", fake_popen)
    md = tmp_path / "a.md"
    epub = tmp_path / "a.epub"

    proc = epub_jobs.make_epub_job(md, epub, strict_epub=False)

    assert isinstance(proc, MagicMock)
    cmd = captured["cmd"]
    assert cmd[0] == sys.executable
    assert cmd[1:] == ["-m", "pdfs_to_epub.epub", str(md), "--output", str(epub)]
    assert captured["kwargs"]["stdout"] == subprocess.DEVNULL
    assert captured["kwargs"]["stderr"] == subprocess.DEVNULL


def test_make_epub_job_strict_flag(monkeypatch, tmp_path):
    """Tests make epub job strict flag."""
    captured = {}
    monkeypatch.setattr(epub_jobs.subprocess, "Popen",
                        lambda cmd, **kw: captured.update(cmd=cmd) or MagicMock())
    epub = tmp_path / "b.epub"
    epub_jobs.make_epub_job(tmp_path / "b.md", epub, strict_epub=True)
    assert captured["cmd"][-1] == "--strict-epub"


# ─── epub_jobs.EpubJobTracker ──────────────────────────────────────────────

def test_tracker_wait_all_returns_keys_and_rcs():
    """Tests tracker wait all returns keys and rcs."""
    proc_a = MagicMock()
    proc_a.poll = MagicMock(return_value=0)
    proc_b = MagicMock()
    proc_b.poll = MagicMock(return_value=0)

    tracker = epub_jobs.EpubJobTracker()
    tracker.add(proc_a, "a")
    tracker.add(proc_b, "b")
    assert len(tracker) == 2
    assert tracker.wait_all() == [("a", 0), ("b", 0)]
    assert len(tracker) == 0  # wait_all drains the tracker


def test_tracker_wait_all_propagates_nonzero_rc():
    """Tests tracker wait all propagates nonzero rc."""
    proc = MagicMock()
    proc.poll = MagicMock(return_value=3)

    tracker = epub_jobs.EpubJobTracker()
    tracker.add(proc, "x")
    assert tracker.wait_all() == [("x", 3)]


def test_tracker_timeout_marks_rc_minus_one_and_kills():
    """Timeout reports -1, kills and reaps the job (no kill_on_timeout flag)."""
    proc = MagicMock()
    proc.poll = MagicMock(return_value=None)

    tracker = epub_jobs.EpubJobTracker()
    tracker.add(proc, "x")
    assert tracker.wait_all(timeout=0.001) == [("x", -1)]
    proc.kill.assert_called_once()
    proc.wait.assert_called()


def test_tracker_wait_all_stops_kills_and_reaps_remainder():
    """B106: wait_all with is_stopped aborts on a stop request — the
    still-running job is killed+reaped and reported -1 (the kill_all
    semantics, nothing orphaned); a job that already finished keeps its
    outcome."""
    done = MagicMock()
    done.poll = MagicMock(return_value=0)
    running = MagicMock()
    running.poll = MagicMock(return_value=None)

    tracker = epub_jobs.EpubJobTracker()
    tracker.add(done, "a")
    tracker.add(running, "b")
    assert tracker.wait_all(is_stopped=lambda: True) == [("a", 0), ("b", -1)]
    running.kill.assert_called_once()
    running.wait.assert_called()


def test_tracker_wait_all_survives_wait_exception_not_timeout():
    """Tests tracker wait all survives wait exception not timeout."""
    proc = MagicMock()
    proc.poll = MagicMock(side_effect=OSError("boom"))

    tracker = epub_jobs.EpubJobTracker()
    tracker.add(proc, "x")
    assert tracker.wait_all() == [("x", -1)]


# ─── conda.ensure_surya_env ───────────────────────────────────────────────

def test_ensure_surya_env_active_env(monkeypatch):
    """Tests ensure pdfs-to-epub env active env."""
    monkeypatch.setenv("CONDA_DEFAULT_ENV", "pdfs-to-epub")
    assert conda.ensure_surya_env("pdfs-to-epub") is True


def test_ensure_surya_env_surya_ocr_on_path(monkeypatch):
    """Tests ensure pdfs-to-epub env pdfs-to-epub ocr on path."""
    monkeypatch.delenv("CONDA_DEFAULT_ENV", raising=False)
    monkeypatch.setattr(conda.shutil, "which", lambda name: "/usr/bin/surya_ocr")
    assert conda.ensure_surya_env("pdfs-to-epub") is True


def test_ensure_surya_env_delegates(monkeypatch):
    """Tests ensure pdfs-to-epub env delegates."""
    monkeypatch.delenv("CONDA_DEFAULT_ENV", raising=False)
    monkeypatch.setattr(conda.shutil, "which", lambda name: None)
    calls = []
    monkeypatch.setattr(conda, "activate_conda_env", lambda env: calls.append(env) or True)
    assert conda.ensure_surya_env("pdfs-to-epub") is True
    assert calls == ["pdfs-to-epub"]


def test_ensure_surya_env_reports_failure(monkeypatch):
    """Tests ensure pdfs-to-epub env reports failure."""
    monkeypatch.delenv("CONDA_DEFAULT_ENV", raising=False)
    monkeypatch.setattr(conda.shutil, "which", lambda name: None)
    monkeypatch.setattr(conda, "activate_conda_env", lambda env: False)
    assert conda.ensure_surya_env("pdfs-to-epub") is False


def test_default_window_ends_at_06_59():
    """`default` must finish at 06:59 (end hour 7)."""
    from pdfs_to_epub.cli import WINDOWS
    assert WINDOWS["default"] == 7
