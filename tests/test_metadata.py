"""Real tests for pdfs_to_epub.metadata (front-matter injection / heading fallback)."""



from pdfs_to_epub.metadata import (
    _first_heading,
    front_matter_for,
    inject_metadata,
    inject_metadata_for,
    read_calibre_opf,
)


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


def _write_opf(book_dir, title=None, creators=(), date=None):
    """Write a minimal Calibre metadata.opf (DC elements) beside the PDF."""
    lines = [
        "<?xml version='1.0' encoding='utf-8'?>",
        '<package xmlns="http://www.idpf.org/2007/opf" version="2.0">',
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/" '
        'xmlns:opf="http://www.idpf.org/2007/opf">',
    ]
    if title:
        lines.append(f"<dc:title>{title}</dc:title>")
    for c in creators:
        lines.append(f'<dc:creator opf:file-as="{c}" opf:role="aut">{c}</dc:creator>')
    if date:
        lines.append(f"<dc:date>{date}</dc:date>")
    lines += ["</metadata>", "</package>"]
    (book_dir / "metadata.opf").write_text("\n".join(lines), encoding="utf-8")


def test_read_calibre_opf_extracts_curated_fields(tmp_path):
    """Tests read calibre opf extracts title, joined creators, truncated date."""
    _write_opf(tmp_path, title="Real Title", creators=["Jane Doe", "John Doe"],
               date="1934-11-09T00:00:00+00:00")
    out = read_calibre_opf(tmp_path / "book.pdf")
    assert out == {"title": "Real Title", "author": "Jane Doe, John Doe",
                   "date": "1934-11-09"}


def test_read_calibre_opf_missing_file_returns_empty(tmp_path):
    """Tests read calibre opf returns empty when no opf beside the PDF."""
    assert read_calibre_opf(tmp_path / "book.pdf") == {}


def test_read_calibre_opf_unparseable_returns_empty(tmp_path):
    """Tests read calibre opf returns empty on malformed XML."""
    (tmp_path / "metadata.opf").write_text("<<<not xml>>>", encoding="utf-8")
    assert read_calibre_opf(tmp_path / "book.pdf") == {}


def test_read_calibre_opf_ignores_contributor(tmp_path):
    """Tests read calibre opf takes dc:creator only — the calibre backer in
    dc:contributor is not an author."""
    (tmp_path / "metadata.opf").write_text(
        '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf">'
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/" '
        'xmlns:opf="http://www.idpf.org/2007/opf">'
        "<dc:title>T</dc:title>"
        '<dc:creator opf:role="aut">Real Author</dc:creator>'
        '<dc:contributor opf:role="bkp">calibre (9.13.0)</dc:contributor>'
        "</metadata></package>", encoding="utf-8")
    assert read_calibre_opf(tmp_path / "book.pdf")["author"] == "Real Author"


def test_front_matter_for_uses_calibre_opf(tmp_path):
    """Tests front matter for reads the OPF beside the PDF (standalone path)."""
    _write_opf(tmp_path, title="Calibre Title", creators=["Real Author"])
    front = front_matter_for(tmp_path / "book.pdf", {})
    assert front["title"] == "Calibre Title"
    assert front["author"] == "Real Author"


def test_inject_metadata_for_prefers_calibre_opf(tmp_path, monkeypatch):
    """Tests inject metadata for merges the OPF over the PDF's embedded dict —
    curated title/author/date win and the heading fallback stays skipped."""
    import pdfs_to_epub.metadata as meta_mod
    monkeypatch.setattr(meta_mod, "extract_pdf_meta", lambda p: {
        "title": "PDF Title", "author": "PDF Author",
        "creationdate": "D:20171204120000"})
    _write_opf(tmp_path, title="Calibre Title", creators=["Real Author"],
               date="1934-11-09T00:00:00+00:00")
    pdf = tmp_path / "book.pdf"
    pdf.write_text("x", encoding="utf-8")
    md = tmp_path / "book.md"
    md.write_text("# H\nbody\n", encoding="utf-8")
    inject_metadata_for(pdf, md)
    text = md.read_text(encoding="utf-8")
    assert "title: Calibre Title" in text
    assert "author: Real Author" in text
    assert "date: '1934-11-09'" in text  # yaml quotes the date-like string
    assert "PDF Title" not in text       # embedded dict loses to the OPF
    assert "title: H" not in text        # heading fallback skipped — OPF has a title


def test_inject_metadata_for_without_opf_unchanged(tmp_path, monkeypatch):
    """Tests inject metadata for off-library keeps the PDF-only chain."""
    import pdfs_to_epub.metadata as meta_mod
    monkeypatch.setattr(meta_mod, "extract_pdf_meta", lambda p: {
        "title": "PDF Title", "author": "PDF Author",
        "creationdate": "D:20171204120000"})
    pdf = tmp_path / "book.pdf"
    pdf.write_text("x", encoding="utf-8")
    md = tmp_path / "book.md"
    md.write_text("# H\nbody\n", encoding="utf-8")
    inject_metadata_for(pdf, md)
    text = md.read_text(encoding="utf-8")
    assert "title: PDF Title" in text
    assert "author: PDF Author" in text
    assert "date: '2017-12-04'" in text
