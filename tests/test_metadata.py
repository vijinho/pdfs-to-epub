"""Real tests for pdfs_to_epub.metadata (front-matter injection / heading fallback)."""



from pdfs_to_epub.metadata import _first_heading, inject_metadata


def test_first_heading_returns_heading_text(tmp_path):
    """Tests first heading returns heading text."""
    md = tmp_path / "b.md"
    md.write_text("intro line\n## Hello World\nbody\n")
    assert _first_heading(md) == "Hello World"


def test_first_heading_no_heading_returns_empty(tmp_path):
    """Tests first heading no heading returns empty."""
    md = tmp_path / "b.md"
    md.write_text("no headings here\njust text\n")
    assert _first_heading(md) == ""


def test_first_heading_missing_file_returns_empty(tmp_path):
    """Tests first heading missing file returns empty."""
    assert _first_heading(tmp_path / "missing.md") == ""


def test_inject_metadata_writes_front_matter(tmp_path):
    """Tests inject metadata writes front matter."""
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
    """Tests inject metadata falls back to heading."""
    md = tmp_path / "b.md"
    md.write_text("# From Heading\n")
    inject_metadata(md, {})  # no title in metadata
    assert "title: From Heading" in md.read_text()


def test_inject_metadata_idempotent_when_front_matter_present(tmp_path):
    """Tests inject metadata idempotent when front matter present."""
    md = tmp_path / "b.md"
    existing = "---\ntitle: Keep Me\n---\nbody\n"
    md.write_text(existing)
    inject_metadata(md, {"title": "Other"})
    assert md.read_text() == existing  # untouched


def test_inject_metadata_strips_control_characters(tmp_path):
    """Tests inject metadata strips control characters."""
    md = tmp_path / "b.md"
    md.write_text("body with bad char \x01\n")
    inject_metadata(md, {"title": "T"})
    assert "\x01" not in md.read_text()


def test_inject_metadata_strips_fffe_and_ffff(tmp_path):
    """Tests inject metadata strips U+FFFE/U+FFFF (XML 1.0 forbids them — B32)."""
    md = tmp_path / "b.md"
    md.write_text("body with bad chars \ufffe\uffff\n")
    inject_metadata(md, {"title": "T"})
    text = md.read_text()
    assert "\ufffe" not in text and "\uffff" not in text


def test_inject_metadata_writes_sidecars(tmp_path):
    """Tests inject metadata writes sidecars."""
    md = tmp_path / "sub" / "b.md"
    md.parent.mkdir()
    md.write_text("content\n")
    inject_metadata(md, {"title": "T"})
    assert (md.parent / "meta.json").exists()
    assert not (md.parent / "figures.json").exists()


def test_inject_metadata_cleans_markup_in_title(tmp_path):
    """Tests inject metadata cleans markup in title."""
    md = tmp_path / "b.md"
    md.write_text("body\n")
    inject_metadata(md, {"title": "<span id=\"page-0-0\"></span>[About This Manual](#page-0-0)"})
    text = md.read_text()
    assert "title: About This Manual" in text
    assert "span" not in text
    assert "[About" not in text


def test_inject_metadata_cleans_markup_in_values(tmp_path):
    """Tests inject metadata cleans markup in values."""
    md = tmp_path / "b.md"
    md.write_text("body\n")
    inject_metadata(md, {"title": "T", "author": "<b>Acme</b>", "subject": "[x](url) y"})
    text = md.read_text()
    assert "author: Acme" in text
    assert "subject: x y" in text


def test_parse_pdf_date_creationdate():
    """Tests parse pdf date creationdate."""
    from pdfs_to_epub.metadata import parse_pdf_date
    assert parse_pdf_date({"creationdate": "D:20260103120000"}) == "2026-01-03"


def test_parse_pdf_date_moddate_fallback():
    """Tests parse pdf date moddate fallback."""
    from pdfs_to_epub.metadata import parse_pdf_date
    assert parse_pdf_date({"moddate": "D:20240115183000"}) == "2024-01-15"


def test_parse_pdf_date_invalid_returns_empty():
    """Tests parse pdf date invalid returns empty."""
    from pdfs_to_epub.metadata import parse_pdf_date
    assert parse_pdf_date({"creationdate": "not-a-date"}) == ""
    assert parse_pdf_date({}) == ""


def test_front_matter_for_uses_title_and_date():
    """Tests front matter for uses title and date."""
    from pdfs_to_epub.metadata import front_matter_for
    front = front_matter_for("/tmp/my_book.pdf", {"title": "My Book", "creationdate": "D:20260103120000", "author": "Me"})
    assert front["title"] == "My Book"
    assert front["date"] == "2026-01-03"
    assert front["lang"] == "en"
    assert front["author"] == "Me"


def test_front_matter_for_title_fallback_to_stem_and_today():
    """Tests front matter for title fallback to stem and today."""
    from pdfs_to_epub.metadata import front_matter_for
    front = front_matter_for("/tmp/my_book.pdf", {})
    assert front["title"] == "my book"
    from datetime import date
    assert front["date"] == date.today().isoformat()
    assert "author" not in front


def test_front_matter_for_cleans_markup_in_title():
    """Tests front matter for cleans markup in title."""
    from pdfs_to_epub.metadata import front_matter_for
    front = front_matter_for("/tmp/x.pdf", {"title": "<span></span>[About This Manual](#page-0-0)"})
    assert front["title"] == "About This Manual"
