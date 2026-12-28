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


def test_info_json_smoke(capsys):
    rc = main(["--info", "--json"])
    out = capsys.readouterr().out
    assert rc == 0
    data = json.loads(out)
    for key in ("os", "arch", "cpu", "cores", "ram_mb", "gpu", "gpu_vendor",
                "vram_mb", "gpu_enabled", "backend_lib", "python"):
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
