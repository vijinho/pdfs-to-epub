"""Stubs for pdfs_to_epub.cli — console-script orchestration."""

import pytest

from pdfs_to_epub.cli import _version, _activate_conda, _wait_for_window, _make_epub_bg, main


def test_version():
    # Real: prints the version from package metadata without touching conda/GPU
    import subprocess
    result = subprocess.run(
        ["python3", "-m", "pdfs_to_epub.cli", "--version"],
        capture_output=True, text=True,
    )
    assert result.returncode == 0
    assert "pdfs-to-epub" in result.stdout


def test_activate_conda():
    pytest.skip("_activate_conda sources conda activation — needs conda env present")


def test_wait_for_window():
    pytest.skip("_wait_for_window sleeps until midnight outside window — no time-jumping in tests")


def test_make_epub_bg():
    pytest.skip("_make_epub_bg spawns a subprocess — not a unit test")


def test_main():
    pytest.skip("main() runs the full CLI pipeline (conda activation, OCR, EPUB jobs)")
