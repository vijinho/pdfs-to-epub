"""Tests for the calibre startup nudge (roadmap 110).

The push is fire-and-forget at completion (a failure warns, never aborts — by
design), so cli._calibre_warning checks once before any work starts when the
calibre setting/flag is on — report-only, never blocks (mirrors the
_stale_parallel_warning pattern tested in test_settings_warning.py).
"""

import pdfs_to_epub.calibre as calibre_mod
from pdfs_to_epub.cli import _calibre_warning


def _patch(monkeypatch, available):
    """Patch the availability probe (cli imports it at call time)."""
    monkeypatch.setattr(calibre_mod, "calibre_available", lambda library=None: available)


def test_nudge_when_enabled_and_unavailable(monkeypatch):
    """calibre on + unusable target → nudge naming the cause and the fix."""
    _patch(monkeypatch, False)
    warn = _calibre_warning({"calibre": True})
    assert warn is not None
    assert "calibredb not found in PATH" in warn
    assert "turn the" in warn


def test_silent_when_enabled_and_available(monkeypatch):
    """calibre on + usable target → left alone."""
    _patch(monkeypatch, True)
    assert _calibre_warning({"calibre": True}) is None


def test_silent_when_disabled(monkeypatch):
    """calibre off (or absent) → no nudge regardless of the target."""
    _patch(monkeypatch, False)
    assert _calibre_warning({"calibre": False}) is None
    assert _calibre_warning({}) is None