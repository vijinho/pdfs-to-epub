"""Tests for the GPU-detected-but-disabled warning in the CLI."""


import pdfs_to_epub.hardware as hw_mod
import pdfs_to_epub.platform as platform_mod
from pdfs_to_epub.cli import _gpu_not_enabled_warning, _mlx_not_active_warning, main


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
    (docs/user/surya.md §7) — the warning must not claim CPU-only while it exists."""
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


def _patch_mlx(monkeypatch, os_name="macos", enabled=True, mlx=True):
    """Patch detection for the MLX-not-active warning (Apple Silicon, GPU on).

    Mirrors _patch but forces os_name (the warning is macOS-only) and defaults
    the GPU enabled (the warning covers the GPU-enabled path; the disabled case
    is owned by _gpu_not_enabled_warning).
    """
    monkeypatch.setattr(hw_mod, "detect_hardware", lambda: {
        "cores": 8, "model": "Apple M6", "ram_mb": 16384,
        "vram_mb": 16384, "gpu_name": "Apple M6", "gpu_vendor": "apple",
        "npu": None, "mlx": mlx,
    })
    monkeypatch.setattr(hw_mod, "gpu_enabled", lambda: enabled)
    monkeypatch.setattr(platform_mod, "detect_platform", lambda: os_name)


def test_mlx_warning_when_installed_but_not_opted_in(monkeypatch):
    """Apple Silicon + MLX installed + GPU on + not opted in → nudge to opt in."""
    _patch_mlx(monkeypatch)
    monkeypatch.delenv("SURYA_INFERENCE_BACKEND", raising=False)
    warn = _mlx_not_active_warning()
    assert warn is not None
    assert "MLX is installed but not active" in warn
    assert "SURYA_INFERENCE_BACKEND=mlx" in warn
    assert "2.4x faster" in warn  # the measured machine-class-conditional win


def test_mlx_silent_when_opted_in(monkeypatch):
    """SURYA_INFERENCE_BACKEND=mlx + SURYA_MLX_MODEL → complete opt-in, no warning."""
    _patch_mlx(monkeypatch)
    monkeypatch.setenv("SURYA_INFERENCE_BACKEND", "mlx")
    monkeypatch.setenv("SURYA_MLX_MODEL", "kltng/surya-ocr-2.5-mlx-8bit")
    assert _mlx_not_active_warning() is None


def test_mlx_warns_when_opted_in_without_model(monkeypatch):
    """backend=mlx but SURYA_MLX_MODEL unset → incomplete opt-in warning (B41).

    The MLX backend refuses to start without the model variable (surya raises
    SpawnError per file); the warning must name the missing half and point at
    the docs/user/surya.md §7 recipe instead of silent per-file failures.
    """
    _patch_mlx(monkeypatch)
    monkeypatch.setenv("SURYA_INFERENCE_BACKEND", "mlx")
    monkeypatch.delenv("SURYA_MLX_MODEL", raising=False)
    warn = _mlx_not_active_warning()
    assert warn is not None
    assert "SURYA_MLX_MODEL" in warn
    assert "docs/user/surya.md" in warn


def test_mlx_silent_when_not_installed(monkeypatch):
    """MLX not installed → nothing to nudge about."""
    _patch_mlx(monkeypatch, mlx=False)
    monkeypatch.delenv("SURYA_INFERENCE_BACKEND", raising=False)
    assert _mlx_not_active_warning() is None


def test_mlx_silent_when_gpu_disabled(monkeypatch):
    """GPU disabled → _gpu_not_enabled_warning owns the MLX note, not this one."""
    _patch_mlx(monkeypatch, enabled=False)
    monkeypatch.delenv("SURYA_INFERENCE_BACKEND", raising=False)
    assert _mlx_not_active_warning() is None


def test_mlx_silent_on_linux(monkeypatch):
    """Non-macOS → no MLX nudge (MLX is an Apple Silicon path)."""
    _patch_mlx(monkeypatch, os_name="linux")
    monkeypatch.delenv("SURYA_INFERENCE_BACKEND", raising=False)
    assert _mlx_not_active_warning() is None


def test_mlx_warning_printed_to_stderr_in_main(monkeypatch, capsys, tmp_path):
    """main() prints the MLX nudge to stderr on --dry-run, never blocks the run."""
    _patch_mlx(monkeypatch)
    monkeypatch.delenv("SURYA_INFERENCE_BACKEND", raising=False)
    from helpers import layout, no_conda, settings_file

    src, out, pdfs = layout(tmp_path, ["a.pdf"])
    sfile = settings_file(tmp_path)
    no_conda(monkeypatch)
    rc = main(["--dry-run", "--settings", str(sfile), str(src), str(out)])
    captured = capsys.readouterr()
    assert rc == 0
    assert "MLX is installed but not active" in captured.err
