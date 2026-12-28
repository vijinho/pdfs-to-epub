"""Real tests for the pure-path/orchestration-logic parts of pdfs_to_epub.pipeline.

OCR/subprocess-bound functions are stubbed in test_pipeline_stub.py.
"""

from pathlib import Path

from helpers import touch_pdf as _touch

from pdfs_to_epub.pipeline import epub_path_for, find_pdfs, md_path_for, process_pdf


def test_find_pdfs_recursive_sorted(tmp_path):
    """Tests find pdfs recursive sorted."""
    _touch(tmp_path / "sub" / "b.pdf")
    _touch(tmp_path / "a.pdf")
    _touch(tmp_path / "sub" / "c.PDF")  # case-insensitive
    (tmp_path / "ignore.txt").write_text("x")
    found = find_pdfs(tmp_path)
    assert [p.name for p in found] == ["a.pdf", "b.pdf", "c.PDF"]


def test_find_pdfs_no_pdfs_returns_empty(tmp_path):
    """Tests find pdfs no pdfs returns empty."""
    assert find_pdfs(tmp_path) == []


def test_md_path_for_nested_pdf():
    """Tests md path for nested pdf."""
    out = md_path_for(Path("/out"), Path("/src"), Path("/src/sub/book.pdf"))
    assert out == Path("/out/sub/book/book.md")


def test_epub_path_for_explicit_output():
    """Tests epub path for explicit output."""
    p = epub_path_for(Path("/src/sub/book.pdf"), Path("/src"), Path("/out"), True)
    assert p == Path("/out/sub/book/book.epub")


def test_epub_path_for_default_next_to_pdf():
    """Tests epub path for default next to pdf."""
    p = epub_path_for(Path("/src/sub/book.pdf"), Path("/src"), Path("/out"), False)
    assert p == Path("/src/sub/book.epub")


def test_exists_nonempty_helpers(tmp_path):
    """Tests md/epub exists-non-empty helpers: missing and empty are False, non-empty True."""
    from pdfs_to_epub.paths import epub_exists_nonempty, md_exists_nonempty

    assert md_exists_nonempty(tmp_path / "missing.md") is False
    assert epub_exists_nonempty(tmp_path / "missing.epub") is False

    empty = tmp_path / "empty.epub"
    empty.write_text("")
    assert epub_exists_nonempty(empty) is False

    full = tmp_path / "full.epub"
    full.write_text("x")
    assert epub_exists_nonempty(full) is True
    assert md_exists_nonempty(full) is True


def test_process_pdf_dry_run_no_ocr_touch(tmp_path):
    """Tests process pdf dry run no ocr touch."""
    pdf = tmp_path / "book.pdf"
    _touch(pdf)
    out = tmp_path / "out"
    result = process_pdf(pdf, tmp_path, out, 1, 96, 4, False, dry_run=True)
    assert result["status"] == "dry-run"
    assert result["stem"] == "book"
    assert not (out / "book" / "book.md").exists()  # dry-run writes nothing


def test_process_pdf_already_converted_skips(tmp_path):
    """Tests process pdf already converted skips."""
    pdf = tmp_path / "book.pdf"
    _touch(pdf)
    out = tmp_path / "out"
    md = out / "book" / "book.md"
    md.parent.mkdir(parents=True)
    md.write_text("existing")
    result = process_pdf(pdf, tmp_path, out, 1, 96, 4, False)
    assert result["status"] == "skipped"
    assert result["already_converted"] is True
