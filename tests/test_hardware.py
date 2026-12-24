"""Real tests for pdfs_to_epub.hardware auto-detect threshold logic.

detect_vram_mb / detect_cpu_model / detect_gpu_vendor etc. are machine-dependent
(subprocess / platform probes) and are covered by stubs in test_stubs.py.
"""

import pytest

from pdfs_to_epub.hardware import auto_batch_size, auto_parallel


def test_auto_parallel_gpu_thresholds():
    assert auto_parallel(20000, 16) == 8
    assert auto_parallel(16384, 16) == 8
    assert auto_parallel(8192, 16) == 4
    assert auto_parallel(4096, 16) == 2
    assert auto_parallel(2048, 16) == 2


def test_auto_parallel_caps_at_cpu_cores():
    assert auto_parallel(32000, 2) == 2
    assert auto_parallel(16, 1) == 1


def test_auto_parallel_no_gpu_uses_min_cores_four():
    assert auto_parallel(0, 16) == 4
    assert auto_parallel(0, 2) == 2
    assert auto_parallel(0, 1) == 1


def test_auto_batch_size_gpu_thresholds():
    assert auto_batch_size(16384) == 64
    assert auto_batch_size(8192) == 48
    assert auto_batch_size(4096) == 32
    assert auto_batch_size(1024) == 16


def test_auto_batch_size_no_gpu_uses_ram_proxy():
    assert auto_batch_size(0, 4, 32768) == 32
    assert auto_batch_size(0, 4, 16384) == 32
    assert auto_batch_size(0, 4, 8192) == 16
    assert auto_batch_size(0, 4, 4096) == 8


def test_auto_parallel_never_zero():
    # smallest possible GPU budget still yields >= 1
    assert auto_parallel(1, 1) >= 1


@pytest.fixture
def cgroup_env(tmp_path, monkeypatch):
    import pdfs_to_epub.hardware as hw
    monkeypatch.setenv("PDFS_TO_EPUB_CGROUP_ROOT", str(tmp_path))
    sub = tmp_path / "scope"
    sub.mkdir()
    monkeypatch.setattr(hw, "_cgroup_self_path", lambda: "/scope")
    yield sub
    hw.detect_cpu_cores.cache_clear()
    hw.detect_ram_mb.cache_clear()


def test_detect_cpu_cores_cgroup_v2(cgroup_env):
    import pdfs_to_epub.hardware as hw
    (cgroup_env / "cpu.max").write_text("200000 100000\n")
    (cgroup_env / "memory.max").write_text("1073741824\n")
    hw.detect_cpu_cores.cache_clear()
    hw.detect_ram_mb.cache_clear()
    assert hw.detect_cpu_cores() == 2
    assert hw.detect_ram_mb() == 1024


def test_cgroup_max_falls_back_to_host(tmp_path, monkeypatch):
    import pdfs_to_epub.hardware as hw
    monkeypatch.setenv("PDFS_TO_EPUB_CGROUP_ROOT", str(tmp_path))
    monkeypatch.setattr(hw, "_cgroup_self_path", lambda: "/nope")
    hw.detect_cpu_cores.cache_clear()
    try:
        assert hw.detect_cpu_cores() >= 1
    finally:
        hw.detect_cpu_cores.cache_clear()


def test_detect_ram_mb_cgroup_v2_max(cgroup_env):
    import pdfs_to_epub.hardware as hw
    (cgroup_env / "memory.max").write_text("max\n")
    hw.detect_ram_mb.cache_clear()
    assert hw.detect_ram_mb() >= 0  # falls back to /proc/meminfo
