"""Tests for the GPU-detected-but-disabled warning in the CLI."""

import pytest

import pdfs_to_epub.hardware as hw_mod
from pdfs_to_epub.cli import _gpu_not_enabled_warning, main


def _patch(monkeypatch, name="Fake GPU", vendor="amd", enabled=False):
    monkeypatch.setattr(hw_mod, "detect_hardware", lambda: {
        "cores": 4, "model": "test cpu", "ram_mb": 16384,
        "vram_mb": 8192, "gpu_name": name, "gpu_vendor": vendor,
    })
    monkeypatch.setattr(hw_mod, "gpu_enabled", lambda: enabled)


def test_warning_when_gpu_detected_but_disabled(monkeypatch):
    _patch(monkeypatch, enabled=False)
    warn = _gpu_not_enabled_warning()
    assert warn is not None
    assert "GPU" in warn and "not enabled" in warn and "CPU" in warn
    assert "Fake GPU" in warn


def test_silent_when_gpu_enabled(monkeypatch):
    _patch(monkeypatch, enabled=True)
    assert _gpu_not_enabled_warning() is None


def test_silent_when_no_gpu_detected(monkeypatch):
    _patch(monkeypatch, name="unknown", vendor="unknown", enabled=False)
    assert _gpu_not_enabled_warning() is None


def test_warning_printed_to_stderr_in_main(monkeypatch, capsys, tmp_path):
    """main() prints the warning to stderr on --dry-run, never blocks the run."""
    _patch(monkeypatch, enabled=False)
    from helpers import layout, settings_file, no_conda, touch_pdf

    src, out, pdfs = layout(tmp_path, ["a.pdf"])
    sfile = settings_file(tmp_path)
    no_conda(monkeypatch)
    rc = main(["--dry-run", "--settings", str(sfile), str(src), str(out)])
    captured = capsys.readouterr()
    assert rc == 0
    assert "GPU" in captured.err and "not enabled" in captured.err
