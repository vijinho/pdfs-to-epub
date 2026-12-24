"""Stubs for pdfs_to_epub.marker — OCR orchestration (GPU + marker_single subprocess).

Real tests require the markerpdf conda env, a real PDF, and GPU memory — not a unit test.
"""

import pytest

from pdfs_to_epub.marker import marker_single_path, ensure_marker_single, run_marker_single, process_batch


def test_marker_single_path():
    pytest.skip("marker_single_path shells out to conda PATH lookup — needs markerpdf env")


def test_ensure_marker_single():
    pytest.skip("ensure_marker_single needs markerpdf env on PATH")


def test_run_marker_single():
    pytest.skip("run_marker_single invokes marker_single (GPU inference) — not unit-testable")


def test_process_batch():
    pytest.skip("process_batch drives run_marker_single — needs GPU + PDFs")
