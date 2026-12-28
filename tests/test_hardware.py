"""Real tests for pdfs_to_epub.hardware auto-detect threshold logic.

detect_vram_mb / detect_cpu_model / detect_gpu_vendor etc. are machine-dependent
(subprocess / platform probes) and are covered by stubs in test_stubs.py.
"""

import os

import pytest

from pdfs_to_epub.hardware import auto_dpi, auto_parallel


def test_auto_parallel_gpu_thresholds():
    """Tests auto parallel gpu thresholds (docs/surya.md §4 tiers)."""
    assert auto_parallel(24576, 16) == 8   # RX 7900 XTX 24 GB
    assert auto_parallel(20480, 16) == 8
    assert auto_parallel(16384, 16) == 6   # RTX 5060 Ti 16 GB
    assert auto_parallel(8192, 16) == 4
    assert auto_parallel(4096, 16) == 2
    assert auto_parallel(2048, 16) == 1


def test_auto_parallel_no_gpu_macos_tiers(monkeypatch):
    """Tests macOS unified-memory tiers (M1/M1 Pro/M6)."""
    monkeypatch.setattr("pdfs_to_epub.platform.detect_platform", lambda: "macos")
    assert auto_parallel(0, 8) == 1    # M1 (8C)
    assert auto_parallel(0, 10) == 5    # M1 Pro (10C)
    assert auto_parallel(0, 12) == 3    # M6 (12C)


def test_auto_dpi_thresholds(monkeypatch):
    """Tests auto dpi thresholds (docs/surya.md §5 quick reference)."""
    monkeypatch.setattr("pdfs_to_epub.platform.detect_platform", lambda: "linux")
    assert auto_dpi(24576, 16) == 192   # RX 7900 XTX 24 GB
    assert auto_dpi(16384, 16) == 192   # RTX 5060 Ti 16 GB
    assert auto_dpi(8192, 16) == 96
    monkeypatch.setattr("pdfs_to_epub.platform.detect_platform", lambda: "macos")
    assert auto_dpi(0, 10, 32768) == 192   # M1 Pro (32 GB)
    assert auto_dpi(0, 8, 16384) == 96     # M1 (16 GB)
    assert auto_dpi(0, 12, 16384) == 96    # M6 (16 GB)


def test_auto_parallel_caps_at_cpu_cores():
    """Tests auto parallel caps at cpu cores."""
    assert auto_parallel(32000, 2) == 2
    assert auto_parallel(16, 1) == 1


def test_auto_parallel_no_gpu_uses_min_cores_four(monkeypatch):
    """Tests auto parallel no gpu uses min cores four."""
    monkeypatch.setattr("pdfs_to_epub.platform.detect_platform", lambda: "linux")
    assert auto_parallel(0, 16) == 4
    assert auto_parallel(0, 2) == 2
    assert auto_parallel(0, 1) == 1


@pytest.fixture
def cgroup_env(tmp_path, monkeypatch):
    """Test helper: cgroup_env."""
    import pdfs_to_epub.hardware as hw
    monkeypatch.setenv("PDFS_TO_EPUB_CGROUP_ROOT", str(tmp_path))
    sub = tmp_path / "scope"
    sub.mkdir()
    monkeypatch.setattr(hw, "_cgroup_self_path", lambda: "/scope")
    yield sub
    hw.detect_cpu_cores.cache_clear()
    hw.detect_ram_mb.cache_clear()


def test_detect_cpu_cores_cgroup_v2(cgroup_env):
    """Tests detect cpu cores cgroup v2."""
    import pdfs_to_epub.hardware as hw
    (cgroup_env / "cpu.max").write_text("200000 100000\n")
    (cgroup_env / "memory.max").write_text("1073741824\n")
    hw.detect_cpu_cores.cache_clear()
    hw.detect_ram_mb.cache_clear()
    assert hw.detect_cpu_cores() == 2
    assert hw.detect_ram_mb() == 1024


def test_cgroup_max_falls_back_to_host(tmp_path, monkeypatch):
    """Tests cgroup max falls back to host."""
    import pdfs_to_epub.hardware as hw
    monkeypatch.setenv("PDFS_TO_EPUB_CGROUP_ROOT", str(tmp_path))
    monkeypatch.setattr(hw, "_cgroup_self_path", lambda: "/nope")
    hw.detect_cpu_cores.cache_clear()
    try:
        assert hw.detect_cpu_cores() == (os.cpu_count() or 1)
    finally:
        hw.detect_cpu_cores.cache_clear()


