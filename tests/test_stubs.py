"""Consolidated skip-stubs for machine/GPU/subprocess-bound code paths.

Each stub is a test that documents why the real code path is not unit-testable
in this hermetic suite. Real tests live in test_epub.py, test_hardware.py,
test_cli_integration.py, etc.
"""

import pytest

# ── cli ──────────────────────────────────────────────────────────────────────

def test_activate_conda():
    """Tests activate conda."""
    pytest.skip("_activate_conda sources conda activation — needs conda env present")


def test_wait_for_window():
    """Tests wait for window."""
    pytest.skip("_wait_for_window sleeps until midnight outside window — no time-jumping in tests")


def test_make_epub_bg():
    """Tests make epub bg."""
    pytest.skip("_make_epub_bg spawns a subprocess — not a unit test")


def test_main():
    """Tests main."""
    pytest.skip("main() runs the full CLI pipeline (conda activation, OCR, EPUB jobs)")


# ── epub ─────────────────────────────────────────────────────────────────────

def test_make_epub():
    """Tests make epub."""
    pytest.skip("make_epub shells out to pandoc — needs pandoc + a Markdown fixture")


# ── extract_pdf_meta / metadata ──────────────────────────────────────────────

def test_extract_pdf_meta_main():
    """Tests extract pdf meta main."""
    pytest.skip("extract_pdf_meta main() needs a real PDF (pypdfium2) — not a unit test")


def test_extract_pdf_meta():
    """Tests extract pdf meta."""
    pytest.skip("extract_pdf_meta needs a real PDF openable by pypdfium2")


# ── surya (OCR orchestration) ───────────────────────────────────────────────

def test_surya_ocr_path():
    """Tests surya ocr path."""
    pytest.skip("surya_ocr_path shells out to conda PATH lookup — needs surya env")


def test_ensure_surya_ocr():
    """Tests ensure surya ocr."""
    pytest.skip("ensure_surya_ocr needs surya env on PATH")


def test_run_surya_single():
    """Tests run surya single."""
    pytest.skip("run_surya_single invokes surya_ocr (GPU inference) — not unit-testable")


def test_process_batch():
    """Tests process batch."""
    pytest.skip("process_batch drives run_surya_single — needs GPU + PDFs")


# ── pipeline orchestration ───────────────────────────────────────────────────

def test_run_pipeline():
    """Tests run pipeline."""
    pytest.skip("run_pipeline is the full orchestration entry (GPU + subprocesses)")


def test_run_single_pdf():
    """Tests run single pdf."""
    pytest.skip("run_single_pdf drives OCR (surya_ocr) — needs GPU + real PDFs")


def test_run_full_pipeline():
    """Tests run full pipeline."""
    pytest.skip("run_full_pipeline orchestration — GPU + subprocesses")


def test_cli_main():
    """Tests cli main."""
    pytest.skip("cli_main subprocess JSON mode — needs surya env + real PDFs")


def test_hardware_json():
    """Tests hardware json."""
    pytest.skip("hardware_json shells out (nvidia-smi/CPU/RAM probes) — machine-dependent")


# ── hardware probes ──────────────────────────────────────────────────────────

def test_detect_vram_mb():
    """Tests detect vram mb."""
    pytest.skip("detect_vram_mb probes nvidia-smi/rocm — machine-dependent")


def test_detect_cpu_cores():
    """Tests detect cpu cores."""
    pytest.skip("detect_cpu_cores is machine-dependent")


def test_detect_ram_mb():
    """Tests detect ram mb."""
    pytest.skip("detect_ram_mb reads /proc or OS memory info — machine-dependent")


def test_detect_cpu_model():
    """Tests detect cpu model."""
    pytest.skip("detect_cpu_model reads CPU model — machine-dependent")


def test_detect_gpu_vendor():
    """Tests detect gpu vendor."""
    pytest.skip("detect_gpu_vendor probes nvidia-smi/rocm — machine-dependent")


def test_detect_gpu_vendor_and_name():
    """Tests detect gpu vendor and name."""
    pytest.skip("detect_gpu_vendor_and_name probes GPU — machine-dependent")


def test_detect_hardware():
    """Tests detect hardware."""
    pytest.skip("detect_hardware aggregates machine probes — machine-dependent")
