"""Tests for the GPU-detected-but-disabled warning in the CLI."""


import pdfs_to_epub.hardware as hw_mod
from pdfs_to_epub.cli import _gpu_not_enabled_warning, main


def _patch(monkeypatch, name="Fake GPU", vendor="amd", enabled=False,
           npu=None, mlx=False):
    monkeypatch.setattr(hw_mod, "detect_hardware", lambda: {
        "cores": 4, "model": "test cpu", "ram_mb": 16384,
        "vram_mb": 8192, "gpu_name": name, "gpu_vendor": vendor,
        "npu": npu, "mlx": mlx,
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


def test_warning_mentions_npu_when_detected(monkeypatch):
    """Accelerator context: an NPU is reported as detected-but-unused."""
    _patch(monkeypatch, enabled=False, npu="AMD XDNA (Ryzen AI)")
    warn = _gpu_not_enabled_warning()
    assert warn is not None
    assert "NPU AMD XDNA (Ryzen AI) detected" in warn
    assert "not used by the OCR stack" in warn


def test_warning_mentions_mlx_when_installed(monkeypatch):
    """Accelerator context: an installed MLX stack is the opt-in GPU path
    (docs/surya.md §7) — the warning must not claim CPU-only while it exists."""
    _patch(monkeypatch, enabled=False, mlx=True)
    warn = _gpu_not_enabled_warning()
    assert warn is not None
    assert "MLX is installed" in warn
    assert "SURYA_INFERENCE_BACKEND=mlx" in warn


def test_no_accelerator_context_when_none_present(monkeypatch):
    """No NPU/MLX → no accelerator context (the warning stays as before)."""
    _patch(monkeypatch, enabled=False)  # npu=None, mlx=False defaults
    warn = _gpu_not_enabled_warning()
    assert warn is not None
    assert "NPU" not in warn and "MLX" not in warn


def test_warning_printed_to_stderr_in_main(monkeypatch, capsys, tmp_path):
    """main() prints the warning to stderr on --dry-run, never blocks the run."""
    _patch(monkeypatch, enabled=False)
    from helpers import layout, no_conda, settings_file

    src, out, pdfs = layout(tmp_path, ["a.pdf"])
    sfile = settings_file(tmp_path)
    no_conda(monkeypatch)
    rc = main(["--dry-run", "--settings", str(sfile), str(src), str(out)])
    captured = capsys.readouterr()
    assert rc == 0
    assert "GPU" in captured.err and "not enabled" in captured.err
