"""Real tests for pdfs_to_epub.metadata (front-matter injection / heading fallback)."""

from datetime import date

import pytest
import yaml

from pdfs_to_epub.metadata import inject_metadata, _first_heading


def test_first_heading_returns_heading_text(tmp_path):
    md = tmp_path / "b.md"
    md.write_text("intro line\n## Hello World\nbody\n")
    assert _first_heading(md) == "Hello World"


def test_first_heading_no_heading_returns_empty(tmp_path):
    md = tmp_path / "b.md"
    md.write_text("no headings here\njust text\n")
    assert _first_heading(md) == ""


def test_first_heading_missing_file_returns_empty(tmp_path):
    assert _first_heading(tmp_path / "missing.md") == ""


def test_inject_metadata_writes_front_matter(tmp_path):
    md = tmp_path / "b.md"
    md.write_text("# Title\nbody\n")
    inject_metadata(md, {"title": "My Title", "author": "Me"})
    text = md.read_text()
    assert text.startswith("---\n")
    assert "title: My Title" in text
    assert "author: Me" in text
    assert "lang: en" in text
    assert "date:" in text  # today's date
    assert "body" in text  # original content preserved


def test_inject_metadata_falls_back_to_heading(tmp_path):
    md = tmp_path / "b.md"
    md.write_text("# From Heading\n")
    inject_metadata(md, {})  # no title in metadata
    assert "title: From Heading" in md.read_text()


def test_inject_metadata_idempotent_when_front_matter_present(tmp_path):
    md = tmp_path / "b.md"
    existing = "---\ntitle: Keep Me\n---\nbody\n"
    md.write_text(existing)
    inject_metadata(md, {"title": "Other"})
    assert md.read_text() == existing  # untouched


def test_inject_metadata_strips_control_characters(tmp_path):
    md = tmp_path / "b.md"
    md.write_text("body with bad char \x01\n")
    inject_metadata(md, {"title": "T"})
    assert "\x01" not in md.read_text()


def test_inject_metadata_writes_sidecars(tmp_path):
    md = tmp_path / "sub" / "b.md"
    md.parent.mkdir()
    md.write_text("content\n")
    inject_metadata(md, {"title": "T"})
    assert (md.parent / "meta.json").exists()
    assert not (md.parent / "figures.json").exists()


def test_inject_metadata_cleans_markup_in_title(tmp_path):
    md = tmp_path / "b.md"
    md.write_text("body\n")
    inject_metadata(md, {"title": "<span id=\"page-0-0\"></span>[About This Manual](#page-0-0)"})
    text = md.read_text()
    assert "title: About This Manual" in text
    assert "span" not in text
    assert "[About" not in text


def test_inject_metadata_cleans_markup_in_values(tmp_path):
    md = tmp_path / "b.md"
    md.write_text("body\n")
    inject_metadata(md, {"title": "T", "author": "<b>Acme</b>", "subject": "[x](url) y"})
    text = md.read_text()
    assert "author: Acme" in text
    assert "subject: x y" in text
