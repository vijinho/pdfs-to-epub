"""Stubs for the machine-dependent detection probes in pdfs_to_epub.hardware."""

import pytest

from pdfs_to_epub.hardware import (
    detect_vram_mb, detect_cpu_cores, detect_ram_mb, detect_cpu_model,
    detect_gpu_vendor, detect_gpu_vendor_and_name, detect_hardware,
)


def test_detect_vram_mb():
    pytest.skip("detect_vram_mb probes nvidia-smi/rocm — machine-dependent")


def test_detect_cpu_cores():
    pytest.skip("detect_cpu_cores is machine-dependent")


def test_detect_ram_mb():
    pytest.skip("detect_ram_mb reads /proc or OS memory info — machine-dependent")


def test_detect_cpu_model():
    pytest.skip("detect_cpu_model reads CPU model — machine-dependent")


def test_detect_gpu_vendor():
    pytest.skip("detect_gpu_vendor probes nvidia-smi/rocm — machine-dependent")


def test_detect_gpu_vendor_and_name():
    pytest.skip("detect_gpu_vendor_and_name probes GPU — machine-dependent")


def test_detect_hardware():
    pytest.skip("detect_hardware aggregates machine probes — machine-dependent")


def test_detect_cpu_cores_cgroup_v2(tmp_path, monkeypatch):
    import pdfs_to_epub.hardware as hw
    monkeypatch.setenv("PDFS_TO_EPUB_CGROUP_ROOT", str(tmp_path))
    sub = tmp_path / "scope"
    sub.mkdir()
    (sub / "cpu.max").write_text("200000 100000\n")
    (sub / "memory.max").write_text("1073741824\n")
    monkeypatch.setattr(hw, "_cgroup_self_path", lambda: "/scope")
    hw.detect_cpu_cores.cache_clear()
    hw.detect_ram_mb.cache_clear()
    try:
        assert hw.detect_cpu_cores() == 2
        assert hw.detect_ram_mb() == 1024
    finally:
        hw.detect_cpu_cores.cache_clear()
        hw.detect_ram_mb.cache_clear()


def test_cgroup_max_falls_back_to_host(tmp_path, monkeypatch):
    import pdfs_to_epub.hardware as hw
    monkeypatch.setenv("PDFS_TO_EPUB_CGROUP_ROOT", str(tmp_path))
    monkeypatch.setattr(hw, "_cgroup_self_path", lambda: "/nope")
    hw.detect_cpu_cores.cache_clear()
    try:
        assert hw.detect_cpu_cores() >= 1
    finally:
        hw.detect_cpu_cores.cache_clear()


def test_detect_ram_mb_cgroup_v2_max(tmp_path, monkeypatch):
    import pdfs_to_epub.hardware as hw
    monkeypatch.setenv("PDFS_TO_EPUB_CGROUP_ROOT", str(tmp_path))
    sub = tmp_path / "scope"
    sub.mkdir()
    (sub / "memory.max").write_text("max\n")
    monkeypatch.setattr(hw, "_cgroup_self_path", lambda: "/scope")
    hw.detect_ram_mb.cache_clear()
    try:
        assert hw.detect_ram_mb() >= 0  # falls back to /proc/meminfo
    finally:
        hw.detect_ram_mb.cache_clear()
