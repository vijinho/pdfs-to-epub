"""Real tests for pdfs_to_epub.hardware auto-detect threshold logic.

detect_vram_mb / detect_cpu_cores / detect_ram_mb etc. are machine-dependent
(subprocess / platform probes) and are covered by stubs in test_hardware_detect.py.
"""

from pdfs_to_epub.hardware import auto_parallel, auto_batch_size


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
