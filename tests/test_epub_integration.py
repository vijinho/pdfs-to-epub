"""Integration-gated golden test: sanitize_markdown → make_epub via pandoc.

Requires pandoc (and a real fixture). Opt-in via `pytest -m integration`.
"""
import re
import shutil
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


def test_golden_fixture_epubcheck(tmp_path):
    """Checked-in golden markdown → EPUB → epubcheck must report no ERROR/FATAL.

    Opt-in via `pytest -m integration`. Skipped when epubcheck is unavailable.
    """
    import shutil
    import subprocess

    epubcheck = shutil.which("epubcheck")
    if not epubcheck:
        pytest.skip("epubcheck not installed")

    from pdfs_to_epub.epub import make_epub

    golden = Path(__file__).resolve().parent / "fixtures" / "golden.md"
    epub = tmp_path / "golden.epub"
    ok, messages = make_epub(golden, epub, use_resource_path=True)
    assert ok, messages

    out = subprocess.run(
        [epubcheck, str(epub)], capture_output=True, text=True, timeout=120
    )
    combined = out.stdout + out.stderr
    for line in combined.splitlines():
        assert not re.search(r"\b(ERROR|FATAL)\b", line), f"epubcheck: {line}"
    assert "No errors" in combined or "0 errors" in combined
