"""Tests for pdfs_to_epub.epub — sanitize_markdown and make_epub."""

import pytest

from pdfs_to_epub.epub import make_epub, sanitize_markdown


def test_make_epub():
    pytest.skip("make_epub shells out to pandoc — needs pandoc + a Markdown fixture")


def test_sanitize_strips_empty_src_image(tmp_path):
    md = tmp_path / "a.md"
    md.write_text("# Title\n\n![Technical illustration]()DIRECT and press ON/STANDBY\n")
    assert sanitize_markdown(md) is True
    text = md.read_text()
    assert "![" not in text
    assert "*Technical illustration*" in text


def test_sanitize_empty_src_image_no_alt_fully_drops(tmp_path):
    md = tmp_path / "a.md"
    md.write_text("# T\n\n![]()\n")
    sanitize_markdown(md)
    assert "![" not in md.read_text()


def test_sanitize_moves_page_spans_out_of_headings(tmp_path):
    md = tmp_path / "a.md"
    md.write_text(
        "# T\n\n## <span id=\"page-1-0\"></span><span id=\"page-1-2\"></span>**Heading**\n\n"
        "Body <span id=\"page-8-0\"></span>![img](_page_8_Diagram_1.jpeg)\n"
    )
    assert sanitize_markdown(md) is True
    text = md.read_text()
    head_line = next(l for l in text.splitlines() if l.startswith("## "))
    assert "<span" not in head_line
    assert "<span id=\"page-1-0\"></span>" in text
    assert "<span id=\"page-1-2\"></span>" in text
    # body spans are preserved
    assert "<span id=\"page-8-0\"></span>" in text


def test_sanitize_strips_empty_subject_front_matter(tmp_path):
    md = tmp_path / "a.md"
    md.write_text("---\ntitle: T\nsubject: ''\nauthor: ''\ndate: '2026-01-01'\n---\n\nBody\n")
    sanitize_markdown(md)
    text = md.read_text()
    assert "subject:" not in text
    assert "author:" not in text
    assert "title: T" in text


def test_sanitize_keeps_content(tmp_path):
    md = tmp_path / "a.md"
    original = "# Title\n\n![real](real.jpeg)\n\n## Heading\n\nBody\n"
    md.write_text(original)
    assert sanitize_markdown(md) is False
    assert md.read_text() == original


def test_sanitize_missing_file_returns_false(tmp_path):
    assert sanitize_markdown(tmp_path / "nope.md") is False


def test_sanitize_cleans_markup_in_front_matter_title(tmp_path):
    md = tmp_path / "a.md"
    md.write_text("---\ntitle: <span id=\"page-0-0\"></span>[About This Manual](#page-0-0)\ndate: '2026-01-01'\n---\n\nBody\n")
    assert sanitize_markdown(md) is True
    text = md.read_text()
    assert "title: About This Manual" in text
    assert "span" not in text


def test_sanitize_drops_empty_subject_keeps_other_keys(tmp_path):
    md = tmp_path / "a.md"
    md.write_text("---\ntitle: T\nsubject: ''\npublisher: Acme\n---\n\nBody\n")
    sanitize_markdown(md)
    text = md.read_text()
    assert "subject:" not in text
    assert "publisher: Acme" in text  # unknown keys preserved
