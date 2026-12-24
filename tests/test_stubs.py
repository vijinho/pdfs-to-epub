"""Consolidated skip-stubs for machine/GPU/subprocess-bound code paths.

Each stub is a test that documents why the real code path is not unit-testable
in this hermetic suite. Real tests live in test_epub.py, test_hardware.py,
test_cli_integration.py, etc.
"""

import pytest

# ── cli ──────────────────────────────────────────────────────────────────────

def test_activate_conda():
    pytest.skip("_activate_conda sources conda activation — needs conda env present")


def test_wait_for_window():
    pytest.skip("_wait_for_window sleeps until midnight outside window — no time-jumping in tests")


def test_make_epub_bg():
    pytest.skip("_make_epub_bg spawns a subprocess — not a unit test")


def test_main():
    pytest.skip("main() runs the full CLI pipeline (conda activation, OCR, EPUB jobs)")


# ── epub ─────────────────────────────────────────────────────────────────────

def test_make_epub():
    pytest.skip("make_epub shells out to pandoc — needs pandoc + a Markdown fixture")


# ── extract_pdf_meta / metadata ──────────────────────────────────────────────

def test_extract_pdf_meta_main():
    pytest.skip("extract_pdf_meta main() needs a real PDF (pypdfium2) — not a unit test")


def test_extract_pdf_meta():
    pytest.skip("extract_pdf_meta needs a real PDF openable by pypdfium2")


# ── marker (OCR orchestration) ───────────────────────────────────────────────

def test_marker_single_path():
    pytest.skip("marker_single_path shells out to conda PATH lookup — needs markerpdf env")


def test_ensure_marker_single():
    pytest.skip("ensure_marker_single needs markerpdf env on PATH")


def test_run_marker_single():
    pytest.skip("run_marker_single invokes marker_single (GPU inference) — not unit-testable")


def test_process_batch():
    pytest.skip("process_batch drives run_marker_single — needs GPU + PDFs")


# ── pipeline orchestration ───────────────────────────────────────────────────

def test_run_pipeline():
    pytest.skip("run_pipeline is the full orchestration entry (GPU + subprocesses)")


def test_run_single_pdf():
    pytest.skip("run_single_pdf drives OCR (marker_single) — needs GPU + real PDFs")


def test_run_full_pipeline():
    pytest.skip("run_full_pipeline orchestration — GPU + subprocesses")


def test_cli_main():
    pytest.skip("cli_main subprocess JSON mode — needs markerpdf env + real PDFs")


def test_hardware_json():
    pytest.skip("hardware_json shells out (nvidia-smi/CPU/RAM probes) — machine-dependent")


# ── hardware probes ──────────────────────────────────────────────────────────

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
