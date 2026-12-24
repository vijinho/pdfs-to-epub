"""Integration-gated golden test: sanitize_markdown → make_epub via pandoc.

Requires pandoc (and a real fixture). Opt-in via `pytest -m integration`.
"""
import shutil
import subprocess
from pathlib import Path

import pytest

from pdfs_to_epub.epub import make_epub, sanitize_markdown

pd = shutil.which("pandoc")

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not pd, reason="pandoc not installed"),
]


def test_sanitize_then_make_epub_golden(tmp_path):
    md = tmp_path / "book.md"
    md.write_text(
        "---\ntitle: Golden Test\nsubject: ''\n---\n\n"
        "# Chapter 1\n\n"
        "## Heading <span id=\"page-1-0\"></span>\n\n"
        "Body with an empty-src image ![alt]().\n\n"
        "A real image ![real](real.jpeg).\n"
    )
    (tmp_path / "real.jpeg").write_bytes(b"\xff\xd8\xff\xe0" + b"\x00" * 16)  # tiny JPEG header

    assert sanitize_markdown(md) is True
    text = md.read_text()
    assert "subject:" not in text
    assert "<span" not in text.split("\n", 2)[-1].split("#", 1)[0]  # heading cleaned

    epub = tmp_path / "book.epub"
    ok, messages = make_epub(md, epub, use_resource_path=True)
    assert ok, messages
    assert epub.exists() and epub.stat().st_size > 0
