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
