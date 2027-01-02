"""Real tests for pdfs_to_epub.metadata (front-matter injection / heading fallback)."""



from pathlib import Path

from helpers import touch_pdf, write_opf

from pdfs_to_epub.metadata import (
    ARCHAIC_CUTOFF_YEAR,
    _first_heading,
    front_matter_for,
    inject_metadata,
    inject_metadata_for,
    is_archaic_era,
    publication_year,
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
    # B78: pin the date value, not its presence — the old "date:" substring
    # passed on any date (or a stale one). The front matter is yaml.safe_dump
    # output (quoted strings), so parse the block rather than match quoting.
    from datetime import date

    import yaml
    front = yaml.safe_load(text.split("---")[1])
    assert front["date"] == date.today().isoformat()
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


def test_read_calibre_opf_extracts_curated_fields(tmp_path):
    """Tests read calibre opf extracts title, joined creators, truncated date."""
    write_opf(tmp_path, title="Real Title", creators=["Jane Doe", "John Doe"],
               date="1934-11-09T00:00:00+00:00")
    out = read_calibre_opf(tmp_path / "book.pdf")
    assert out == {"title": "Real Title", "author": "Jane Doe, John Doe",
                   "date": "1934-11-09"}


def test_read_calibre_opf_extracts_language(tmp_path):
    """B83: dc:language is read as the curated language source."""
    write_opf(tmp_path, language="fra")
    out = read_calibre_opf(tmp_path / "book.pdf")
    assert out["language"] == "fra"


def test_front_matter_for_lang_from_curated_opf(tmp_path):
    """B83: the curated dc:language feeds the front matter — the corpus
    default does not override the book's own library metadata."""
    write_opf(tmp_path, language="fra")
    front = front_matter_for(tmp_path / "book.pdf", {})
    assert front["lang"] == "fra"


def test_front_matter_for_lang_from_injected_opf_merge(tmp_path):
    """B83: the curated language survives inject_metadata_for's OPF merge —
    the Markdown sits in the output folder (no OPF beside it), so the value
    must arrive through the merged dict, exactly like the date path."""
    front = front_matter_for(tmp_path / "book.md", {"language": "fr"})
    assert front["lang"] == "fr"


def test_front_matter_for_explicit_lang_outranks_curated(tmp_path):
    """B83: an explicitly supplied lang (non-default) outranks auto-detection
    — the documented precedence chain (CLI > env > settings > auto-detect)."""
    write_opf(tmp_path, language="fra")
    front = front_matter_for(tmp_path / "book.pdf", {}, lang="de")
    assert front["lang"] == "de"


def test_front_matter_for_lang_normalized(tmp_path):
    """B83: the curated tag is normalized through clean_lang (case-folded,
    invalid values fall back to the corpus default)."""
    write_opf(tmp_path, language="EN")
    assert front_matter_for(tmp_path / "book.pdf", {})["lang"] == "en"
    write_opf(tmp_path, language="??")
    assert front_matter_for(tmp_path / "book.pdf", {})["lang"] == "en"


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
    write_opf(tmp_path, title="Calibre Title", creators=["Real Author"])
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
    write_opf(tmp_path, title="Calibre Title", creators=["Real Author"],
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


# ── Era-aware gate bypass (roadmap 57) ────────────────────────────────────

def test_publication_year_from_opf(tmp_path):
    """The curated OPF date is the publication year (roadmap 57 era gate)."""
    pdf = touch_pdf(tmp_path / "book.pdf")
    write_opf(tmp_path, date="1776-07-04")
    assert publication_year(pdf) == 1776


def test_publication_year_none_when_no_date(tmp_path):
    """No OPF and no PDF embedded date — undecidable, None."""
    pdf = touch_pdf(tmp_path / "book.pdf")
    assert publication_year(pdf) is None


def test_is_archaic_era_pre_cutoff(tmp_path):
    """A pre-1826 publication year is archaic — era-sensitive gates bypassed."""
    pdf = touch_pdf(tmp_path / "old.pdf")
    write_opf(tmp_path, date="1776-01-01")
    assert is_archaic_era(pdf) is True


def test_is_archaic_era_post_cutoff(tmp_path):
    """A post-1826 publication year uses the standard gates."""
    pdf = touch_pdf(tmp_path / "new.pdf")
    write_opf(tmp_path, date="1900-01-01")
    assert is_archaic_era(pdf) is False


def test_is_archaic_era_boundary_is_strict(tmp_path):
    """The cutoff is strict — exactly the cutoff year is NOT archaic."""
    pdf = touch_pdf(tmp_path / "edge.pdf")
    write_opf(tmp_path, date=f"{ARCHAIC_CUTOFF_YEAR}-01-01")
    assert is_archaic_era(pdf) is False


def test_is_archaic_era_no_date_false(tmp_path):
    """No parseable date — best-effort False (standard gates apply)."""
    pdf = touch_pdf(tmp_path / "node.pdf")
    assert is_archaic_era(pdf) is False


def test_is_archaic_era_custom_cutoff(tmp_path):
    """The cutoff year is a parameter — the pre-1726 band uses a higher bar."""
    pdf = touch_pdf(tmp_path / "book.pdf")
    write_opf(tmp_path, date="1776-01-01")
    assert is_archaic_era(pdf, cutoff_year=1726) is False   # 1776 >= 1726
    assert is_archaic_era(pdf, cutoff_year=1826) is True    # 1776 < 1826


def test_extract_pdf_meta_shim_prints_yaml_frontmatter(monkeypatch, capsys):
    """The extract_pdf_meta.py shim (roadmap 149 pin): thin over metadata —
    parse_pdf_arg owns the argument preamble and front_matter_for owns the
    extraction (the single implementation); the shim only formats the result
    as YAML front matter on stdout between --- fences."""
    import pdfs_to_epub.extract_pdf_meta as shim

    monkeypatch.setattr(shim, "parse_pdf_arg",
                        lambda argv, usage: Path("/tmp/book.pdf"))
    monkeypatch.setattr(shim, "front_matter_for",
                        lambda p: {"title": "T", "author": "A"})
    shim.main()
    out = capsys.readouterr().out
    assert out.startswith("---\n")            # the front matter fence
    assert "title: T" in out and "author: A" in out
    assert out.rstrip().endswith("---")       # the closing fence
