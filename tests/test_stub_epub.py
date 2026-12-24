"""Stubs for pdfs_to_epub.epub — EPUB generation (pandoc subprocess)."""

import pytest

from pdfs_to_epub.epub import make_epub


def test_make_epub():
    pytest.skip("make_epub shells out to pandoc — needs pandoc + a Markdown fixture")
