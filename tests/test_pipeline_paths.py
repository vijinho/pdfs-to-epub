"""Real tests for the pure-path/orchestration-logic parts of pdfs_to_epub.pipeline.

OCR/subprocess-bound functions are stubbed in test_pipeline_stub.py.
"""

from pathlib import Path

import pytest

from pdfs_to_epub.pipeline import find_pdfs, md_path_for, epub_path_for, process_pdf


def _touch(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"%PDF-1.4")


def test_find_pdfs_recursive_sorted(tmp_path):
    _touch(tmp_path / "sub" / "b.pdf")
    _touch(tmp_path / "a.pdf")
    _touch(tmp_path / "sub" / "c.PDF")  # case-insensitive
    (tmp_path / "ignore.txt").write_text("x")
    found = find_pdfs(tmp_path)
    assert [p.name for p in found] == ["a.pdf", "b.pdf", "c.PDF"]


def test_find_pdfs_no_pdfs_returns_empty(tmp_path):
    assert find_pdfs(tmp_path) == []


def test_md_path_for_nested_pdf():
    out = md_path_for(Path("/out"), Path("/src"), Path("/src/sub/book.pdf"))
    assert out == Path("/out/sub/book/book.md")


def test_epub_path_for_explicit_output():
    p = epub_path_for(Path("/src/sub/book.pdf"), Path("/src"), Path("/out"), True)
    assert p == Path("/out/sub/book/book.epub")


def test_epub_path_for_default_next_to_pdf():
    p = epub_path_for(Path("/src/sub/book.pdf"), Path("/src"), Path("/out"), False)
    assert p == Path("/src/sub/book.epub")


def test_process_pdf_dry_run_no_ocr_touch(tmp_path):
    pdf = tmp_path / "book.pdf"
    _touch(pdf)
    out = tmp_path / "out"
    result = process_pdf(pdf, tmp_path, out, 1, 96, 1, 4, False, dry_run=True)
    assert result["status"] == "dry-run"
    assert result["stem"] == "book"
    assert not (out / "book" / "book.md").exists()  # dry-run writes nothing


def test_process_pdf_already_converted_skips(tmp_path):
    pdf = tmp_path / "book.pdf"
    _touch(pdf)
    out = tmp_path / "out"
    md = out / "book" / "book.md"
    md.parent.mkdir(parents=True)
    md.write_text("existing")
    result = process_pdf(pdf, tmp_path, out, 1, 96, 1, 4, False)
    assert result["status"] == "skipped"
    assert result["already_converted"] is True
