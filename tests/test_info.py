"""Tests for the --info hardware report (OS/arch/CPU/GPU detection table)."""

import json

import pytest

import pdfs_to_epub.hardware as hw_mod
from pdfs_to_epub.cli import main

# Deterministic probe values for the --info tests (B53/B54): every cached
# hardware probe returns a known value, so the report assertions pin the
# plumbing end to end. The old presence-only assertions passed on an all-None
# report and let the real-machine probes cache into the session (@cache).
_PROBE_FAKE = {
    "_macos_gpu_chip": lambda: "Test M-GPU",
    "detect_vram_mb": lambda: 8192,
    "detect_cpu_cores": lambda: 4,
    "detect_ram_mb": lambda: 16384,
    "detect_cpu_model": lambda: "Test CPU 9000",
    "detect_gpu_vendor": lambda: "nvidia",
    "detect_gpu_vendor_and_name": lambda: ("nvidia", "Test GPU"),
    "detect_npu": lambda: "Test NPU",
    "detect_mlx": lambda: False,
    "detect_arch": lambda: "x86_64",
    "_find_lib": lambda name: f"/fake/{name}",
    "gpu_backend_lib": lambda: "/usr/lib/libggml-cuda.so",
}


@pytest.fixture
def info_probes(monkeypatch):
    """Patch every cached hardware probe; clear the caches around the test.

    The pre-test clear removes values cached by earlier tests or import-time
    probes; the post-test clear removes anything the test itself cached, so
    no @cache state leaks across the session (B53's pollution). detect_platform
    is patched so the report's OS row and gpu_enabled's branch are fixed too.
    """
    import pdfs_to_epub.platform as plat_mod

    originals = {name: getattr(hw_mod, name) for name in _PROBE_FAKE}
    for name, fake in _PROBE_FAKE.items():
        monkeypatch.setattr(hw_mod, name, fake)
    monkeypatch.setattr(plat_mod, "detect_platform", lambda: "linux")
    for fn in originals.values():
        fn.cache_clear()
    yield
    for fn in originals.values():
        fn.cache_clear()


def test_info_table_prints_probe_values(capsys, info_probes):
    """B53: the human table renders the probed values, not just labels.

    The label-presence assertions passed on an all-None report; with the
    probes patched to known values the table must carry them.
    """
    rc = main(["--info"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "OS:          linux" in out
    assert "Arch:        x86_64" in out
    assert "CPU:         Test CPU 9000 (4 cores)" in out
    assert "RAM:         16384 MB" in out
    assert "GPU:         Test GPU (nvidia)" in out
    assert "VRAM:        8192 MB" in out
    assert "GPU enabled: yes" in out
    assert "Backend lib: /usr/lib/libggml-cuda.so" in out
    assert "NPU:         Test NPU" in out
    assert "MLX:         not installed" in out


def test_info_json_reports_probe_values(capsys, info_probes):
    """B54: the JSON report carries concrete field values.

    The key-presence assertions passed with no real values; every field is
    now asserted against the patched probe output (python comes from the
    running interpreter — asserted as a non-empty string).
    """
    rc = main(["--info", "--json"])
    out = capsys.readouterr().out
    assert rc == 0
    data = json.loads(out)
    assert data["os"] == "linux"
    assert data["arch"] == "x86_64"
    assert data["cpu"] == "Test CPU 9000"
    assert data["cores"] == 4
    assert data["ram_mb"] == 16384
    assert data["gpu"] == "Test GPU"
    assert data["gpu_vendor"] == "nvidia"
    assert data["vram_mb"] == 8192
    assert data["gpu_enabled"] is True
    assert data["backend_lib"] == "/usr/lib/libggml-cuda.so"
    assert data["npu"] == "Test NPU"
    assert data["mlx"] is False
    assert isinstance(data["python"], str) and data["python"]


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
