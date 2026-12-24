"""Stubs for the GPU/subprocess-bound parts of pdfs_to_epub.pipeline.

Real tests for the pure-logic parts (find_pdfs / md_path_for / epub_path_for /
process_pdf dry-run + already-converted paths) live in tests/test_pipeline_paths.py.
"""

import pytest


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
