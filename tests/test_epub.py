"""Real tests for pdfs_to_epub.epub (sanitize_markdown transforms + pandoc cmd construction)."""

from pathlib import Path

from pdfs_to_epub.epub import sanitize_markdown


def test_sanitize_strips_empty_src_image(tmp_path):
    """Tests sanitize strips empty src image."""
    md = tmp_path / "a.md"
    md.write_text("# Title\n\n![Technical illustration]()DIRECT and press ON/STANDBY\n")
    assert sanitize_markdown(md) is True
    text = md.read_text()
    assert "![" not in text
    assert "*Technical illustration*" in text


def test_sanitize_empty_src_image_no_alt_fully_drops(tmp_path):
    """Tests sanitize empty src image no alt fully drops."""
    md = tmp_path / "a.md"
    md.write_text("# T\n\n![]()\n")
    sanitize_markdown(md)
    assert "![" not in md.read_text()


def test_sanitize_moves_page_spans_out_of_headings(tmp_path):
    """Tests sanitize moves page spans out of headings."""
    md = tmp_path / "a.md"
    md.write_text(
        "# T\n\n## <span id=\"page-1-0\"></span><span id=\"page-1-2\"></span>**Heading**\n\n"
        "Body <span id=\"page-8-0\"></span>![img](_page_8_Diagram_1.jpeg)\n"
    )
    assert sanitize_markdown(md) is True
    text = md.read_text()
    head_line = next(line for line in text.splitlines() if line.startswith("## "))
    assert "<span" not in head_line
    assert "<span id=\"page-1-0\"></span>" in text
    assert "<span id=\"page-1-2\"></span>" in text
    # body spans are preserved
    assert "<span id=\"page-8-0\"></span>" in text


def test_sanitize_strips_fffe_and_ffff(tmp_path):
    """Tests sanitize strips U+FFFE/U+FFFF (XML 1.0 forbids them — B32)."""
    md = tmp_path / "a.md"
    md.write_text("# Title\n\nsolar panels into grid\ufffecompliant AC\uffffmore\n")
    assert sanitize_markdown(md) is True
    text = md.read_text()
    assert "\ufffe" not in text and "\uffff" not in text
    assert "solar panels into gridcompliant ACmore" in text


def test_sanitize_keeps_content(tmp_path):
    """Tests sanitize keeps content."""
    md = tmp_path / "a.md"
    original = "# Title\n\n![real](real.jpeg)\n\n## Heading\n\nBody\n"
    md.write_text(original)
    assert sanitize_markdown(md) is False
    assert md.read_text() == original


def test_sanitize_missing_file_returns_false(tmp_path):
    """Tests sanitize missing file returns false."""
    assert sanitize_markdown(tmp_path / "nope.md") is False


def test_sanitize_cleans_markup_in_front_matter_title(tmp_path):
    """Tests sanitize cleans markup in front matter title."""
    md = tmp_path / "a.md"
    md.write_text("---\ntitle: <span id=\"page-0-0\"></span>[About This Manual](#page-0-0)\ndate: '2026-01-01'\n---\n\nBody\n")
    assert sanitize_markdown(md) is True
    text = md.read_text()
    assert "title: About This Manual" in text
    assert "span" not in text


def test_sanitize_drops_empty_subject_keeps_other_keys(tmp_path):
    """Empty subject/author front-matter keys drop; title + unknown keys survive."""
    md = tmp_path / "a.md"
    md.write_text("---\ntitle: T\nsubject: ''\nauthor: ''\npublisher: Acme\n---\n\nBody\n")
    sanitize_markdown(md)
    text = md.read_text()
    assert "subject:" not in text
    assert "author:" not in text
    assert "title: T" in text
    assert "publisher: Acme" in text  # unknown keys preserved


def test_table_math_passthrough_verbatim():
    """A1: table/math blocks survive _markdown_from_results verbatim and are not stripped by sanitize_markdown."""
    from pdfs_to_epub.surya_worker import _markdown_from_results

    results = {
        "doc": [
            {
                "page": 0,
                "blocks": [
                    {"label": "table", "reading_order": 1, "html": "<table><tr><td>A</td></tr></table>"},
                    {"label": "equation", "reading_order": 2, "html": "<math><mi>x</mi></math>"},
                    {"label": "text", "reading_order": 0, "html": "<p>Hello <b>world</b></p>"},
                ],
            }
        ]
    }
    md = _markdown_from_results(results, "doc")
    assert "<table><tr><td>A</td></tr></table>" in md
    assert "<math><mi>x</mi></math>" in md
    assert "<p>" not in md  # text block cleaned

    # sanitize_markdown must not destroy the table/math blocks
    md_file = None
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as td:
        md_file = Path(td) / "a.md"
        md_file.write_text(md)
        sanitize_markdown(md_file)
        assert "<table><tr><td>A</td></tr></table>" in md_file.read_text()
        assert "<math><mi>x</mi></math>" in md_file.read_text()


def test_inline_formatting_kept_and_other_tags_stripped():
    """A2: only b/i/sup/sub/em/strong survive; all other inline tags are stripped."""
    from pdfs_to_epub.surya_worker import _markdown_from_results

    results = {
        "doc": [
            {
                "page": 0,
                "blocks": [
                    {"label": "text", "reading_order": 0,
                     "html": '<p><b>bold</b> <i>italic</i> <sup>2</sup> <sub>3</sub> <em>em</em> <strong>strong</strong> <u>underline</u> <span class="x">span</span> <a href="#y">link</a></p>'},
                ],
            }
        ]
    }
    md = _markdown_from_results(results, "doc")
    assert "<b>bold</b>" in md
    assert "<i>italic</i>" in md
    assert "<sup>2</sup>" in md
    assert "<sub>3</sub>" in md
    assert "<em>em</em>" in md
    assert "<strong>strong</strong>" in md
    assert "<u>" not in md
    assert "<span" not in md
    assert "<a " not in md
    # text content survives
    assert "bold" in md and "underline" in md and "span" in md and "link" in md


def test_sanitize_drops_img_without_src(tmp_path):
    """Src-less raw <img> tags are dropped, alt kept as italics (RSC-005)."""
    md = tmp_path / "img.md"
    md.write_text('Table <img alt="Battery icon"/>\n<img alt="Eye icon"/>\n<img src="real.png" alt="kept"/>\n')
    assert sanitize_markdown(md) is True
    t = md.read_text()
    assert '<img alt="Battery icon"/>' not in t
    assert '*Battery icon*' in t
    assert 'src="real.png"' in t


def test_sanitize_drops_img_without_src_and_alt(tmp_path):
    """Src-less <img> with no alt is dropped entirely."""
    md = tmp_path / "img2.md"
    md.write_text('Icon <img/>\nrest\n')
    assert sanitize_markdown(md) is True
    assert '<img' not in md.read_text()


def _fake_pandoc_run(captured):
    """Build a subprocess.run fake that records commands and fakes pandoc output.

    pandoc's `--output` names the EPUB path; the fake writes a stub there so
    the post-build existence check (epub.py:301) passes. epubcheck calls carry
    no `--output` — they are recorded and answered with empty output.
    """
    class FakeResult:
        """Minimal stand-in for subprocess.CompletedProcess (rc 0, no output)."""
        returncode = 0
        stdout = ""
        stderr = ""

    def fake_run(cmd, **kwargs):
        """Record the command; create the named output file when present."""
        captured.append(list(cmd))
        if "--output" in cmd:
            Path(cmd[cmd.index("--output") + 1]).write_bytes(b"fake-epub")
        return FakeResult()

    return fake_run


def test_pandoc_build_uses_cover_image_metadata(tmp_path, monkeypatch):
    """B15: the cover is passed to pandoc as `cover-image`, not `cover`.

    pandoc 3.11's EPUB writer reads the `cover-image` metadata key; the old
    `cover` key was silently ignored, so every EPUB shipped cover-less.
    The subprocess is faked out — this pins the command construction only.
    """
    import pdfs_to_epub.epub as epub_mod

    md = tmp_path / "book.md"
    md.write_text("---\ntitle: Cover Test\n---\n\n# Chapter 1\n\nBody.\n")
    cover = tmp_path / "cover.png"
    cover.write_bytes(b"\x89PNG\r\n\x1a\n")  # marker bytes; only existence matters here

    captured: list[list[str]] = []
    monkeypatch.setattr(epub_mod.subprocess, "run", _fake_pandoc_run(captured))
    ok, messages = epub_mod.make_epub(md, tmp_path / "book.epub", cover=cover)
    assert ok, messages
    pairs = [(c[i], c[i + 1]) for c in captured for i in range(len(c) - 1)]
    meta_vals = [v for k, v in pairs if k == "--metadata"]
    assert f"cover-image:{cover}" in meta_vals
    assert not any(v.startswith("cover:") for v in meta_vals)


def test_pandoc_build_missing_cover_skips_metadata(tmp_path, monkeypatch):
    """A cover path that does not exist adds no --metadata arg (pandoc would fail on it)."""
    import pdfs_to_epub.epub as epub_mod

    md = tmp_path / "book.md"
    md.write_text("---\ntitle: No Cover\n---\n\n# Chapter 1\n\nBody.\n")

    captured: list[list[str]] = []
    monkeypatch.setattr(epub_mod.subprocess, "run", _fake_pandoc_run(captured))
    ok, messages = epub_mod.make_epub(md, tmp_path / "book.epub", cover=tmp_path / "missing.png")
    assert ok, messages
    pairs = [(c[i], c[i + 1]) for c in captured for i in range(len(c) - 1)]
    assert not any(k == "--metadata" for k, _ in pairs)
