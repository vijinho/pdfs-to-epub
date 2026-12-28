"""Tests for the --info hardware report (OS/arch/CPU/GPU detection table)."""

import json

import pdfs_to_epub.hardware as hw_mod
from pdfs_to_epub.cli import main


def test_info_table_exits_zero_and_prints_gpu(capsys):
    rc = main(["--info"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "OS:" in out
    assert "Arch:" in out
    assert "CPU:" in out
    assert "GPU:" in out
    assert "GPU enabled:" in out
    # Accelerator lines always render (none/installed states).
    assert "NPU:" in out
    assert "MLX:" in out


def test_info_json_smoke(capsys):
    rc = main(["--info", "--json"])
    out = capsys.readouterr().out
    assert rc == 0
    data = json.loads(out)
    for key in ("os", "arch", "cpu", "cores", "ram_mb", "gpu", "gpu_vendor",
                "vram_mb", "gpu_enabled", "backend_lib", "npu", "mlx", "python"):
        assert key in data


def test_gpu_enabled_amd_with_hip_lib(monkeypatch):
    monkeypatch.setattr(hw_mod, "gpu_backend_lib", lambda: "/usr/lib/libggml-hip.so")
    monkeypatch.setattr(hw_mod, "detect_gpu_vendor", lambda: "amd")
    import pdfs_to_epub.platform as plat_mod
    monkeypatch.setattr(plat_mod, "detect_platform", lambda: "linux")
    assert hw_mod.gpu_enabled() is True


def test_gpu_enabled_false_without_lib(monkeypatch):
    monkeypatch.setattr(hw_mod, "gpu_backend_lib", lambda: None)
    assert hw_mod.gpu_enabled() is False


def test_gpu_enabled_false_unknown_vendor(monkeypatch):
    monkeypatch.setattr(hw_mod, "gpu_backend_lib", lambda: "/usr/lib/libggml-cuda.so")
    monkeypatch.setattr(hw_mod, "detect_gpu_vendor", lambda: "unknown")
    import pdfs_to_epub.platform as plat_mod
    monkeypatch.setattr(plat_mod, "detect_platform", lambda: "linux")
    assert hw_mod.gpu_enabled() is False


def test_gpu_enabled_macos_with_metal_lib(monkeypatch):
    monkeypatch.setattr(hw_mod, "gpu_backend_lib", lambda: "/opt/homebrew/lib/libggml-metal.dylib")
    import pdfs_to_epub.platform as plat_mod
    monkeypatch.setattr(plat_mod, "detect_platform", lambda: "macos")
    # Vendor probes return "unknown" on macOS — metal lib presence decides.
    monkeypatch.setattr(hw_mod, "detect_gpu_vendor", lambda: "unknown")
    assert hw_mod.gpu_enabled() is True


def test_info_table_matches_table_columns(capsys, monkeypatch):
    """The printed table includes every column of the hardware-profiles table."""
    monkeypatch.setattr(hw_mod, "detect_hardware", lambda: {
        "cores": 12, "model": "Fake CPU", "ram_mb": 16384,
        "vram_mb": 24560, "gpu_name": "Fake GPU", "gpu_vendor": "amd",
        "npu": "AMD XDNA (Ryzen AI)", "mlx": True,
    })
    monkeypatch.setattr(hw_mod, "detect_arch", lambda: "x86_64")
    monkeypatch.setattr(hw_mod, "gpu_enabled", lambda: True)
    monkeypatch.setattr(hw_mod, "gpu_backend_lib", lambda: "/usr/lib/libggml-hip.so")
    import pdfs_to_epub.platform as plat_mod
    monkeypatch.setattr(plat_mod, "detect_platform", lambda: "linux")
    rc = main(["--info"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "Fake CPU" in out
    assert "Fake GPU" in out
    assert "x86_64" in out
    assert "yes" in out
    # Accelerator columns render from the fingerprint (NPU name / MLX state).
    assert "AMD XDNA (Ryzen AI)" in out
    assert "SURYA_INFERENCE_BACKEND=mlx" in out


def test_print_info_npu_mlx_lines(capsys):
    """NPU/MLX lines render both states: none/not-installed and detected/installed."""
    from pdfs_to_epub.cli import _print_info
    base = {"os": "linux", "arch": "x86_64", "cpu": "Ryzen", "cores": 12,
            "ram_mb": 65536, "gpu": "AMD Radeon RX 7900 XTX", "gpu_vendor": "amd",
            "vram_mb": 24564, "gpu_enabled": True, "backend_lib": None}
    _print_info({**base, "npu": None, "mlx": False})
    out_none = capsys.readouterr().out
    assert "NPU:         (none detected)" in out_none
    assert "MLX:         not installed" in out_none
    _print_info({**base, "npu": "NPU accelerator (accel0)", "mlx": True})
    out_some = capsys.readouterr().out
    assert "NPU:         NPU accelerator (accel0)" in out_some
    assert "MLX:         installed" in out_some


def test_print_info_vram_note_macos_unified(capsys):
    """macOS VRAM line labels the unified-memory approximation (roadmap 32)."""
    from pdfs_to_epub.cli import _print_info
    report = {"os": "macos", "arch": "arm64", "cpu": "Apple M1 Pro", "cores": 10,
              "ram_mb": 32768, "gpu": "Apple M1 Pro", "gpu_vendor": "apple",
              "vram_mb": 32768, "gpu_enabled": True,
              "backend_lib": "/opt/homebrew/lib/libggml-metal.dylib"}
    _print_info(report)
    out = capsys.readouterr().out
    assert "VRAM:        32768 MB (unified memory — approximation)" in out


def test_print_info_vram_no_note_linux(capsys):
    """The Linux VRAM line stays plain — the approximation note is macOS-only (roadmap 32)."""
    from pdfs_to_epub.cli import _print_info
    report = {"os": "linux", "arch": "x86_64", "cpu": "Ryzen", "cores": 16,
              "ram_mb": 65536, "gpu": "AMD Radeon RX 7900 XTX", "gpu_vendor": "amd",
              "vram_mb": 24564, "gpu_enabled": True, "backend_lib": None}
    _print_info(report)
    out = capsys.readouterr().out
    assert "VRAM:        24564 MB\n" in out
    assert "approximation" not in out
