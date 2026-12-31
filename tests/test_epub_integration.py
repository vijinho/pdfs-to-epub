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
    """Tests sanitize then make epub golden."""
    md = tmp_path / "book.md"
    md.write_text(
        "---\ntitle: Golden Test\nsubject: ''\n---\n\n"
        "# Chapter 1\n\n"
        "## Heading <span id=\"page-1-0\"></span>\n\n"
        "Body with an empty-src image ![alt]().\n\n"
        "A real image ![real](real.jpeg).\n"
    )
    (tmp_path / "real.jpeg").write_bytes(b"\xff\xd8\xff\xe0" + b"\x00" * 16)  # tiny JPEG header

    findings = sanitize_markdown(md)
    # The front-matter junk and the heading page-anchor span are both
    # repaired (roadmap 71 findings contract — per-category counts).
    assert findings["front_matter"] == 1
    assert findings["page_spans"] == 1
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
    # B66: a clean epubcheck run prints both summary surfaces — pin each
    # unconditionally (the old disjunct accepted either phrase alone).
    assert "No errors" in combined
    assert "0 errors" in combined


def test_cover_embedded_in_epub(tmp_path):
    """B15: the cover image must land inside the EPUB (cover.xhtml + OPF meta + embedded bytes).

    The cover-`cover` metadata key was silently ignored by pandoc, so this
    asserts the real deliverable, not just the command line.
    """
    import shutil
    import zipfile

    fixture = Path(__file__).resolve().parent / "fixtures" / "assets" / "golden.png"
    md = tmp_path / "book.md"
    md.write_text("---\ntitle: Cover Test\n---\n\n# Chapter 1\n\nBody text.\n")
    cover = tmp_path / "cover.png"
    shutil.copyfile(fixture, cover)
    epub = tmp_path / "book.epub"
    ok, messages = make_epub(md, epub, use_resource_path=True, cover=cover)
    assert ok, messages
    with zipfile.ZipFile(epub) as z:
        names = z.namelist()
        assert any(n.endswith("cover.xhtml") for n in names), names
        # The cover bytes must be embedded as media, not merely referenced.
        assert any(z.read(n) == cover.read_bytes() for n in names if n.endswith(".png")), "cover bytes not embedded"
        opf = next(n for n in names if n.endswith(".opf"))
        content = z.read(opf).decode()
        assert '<meta name="cover"' in content
        assert 'properties="cover-image"' in content


def test_epub33_accessibility_metadata(tmp_path):
    """C2: OPF carries EPUB 3.3 accessibility metadata (accessMode, features, hazard)."""
    import zipfile

    md = tmp_path / "book.md"
    md.write_text("---\ntitle: Acessibility Test\n---\n\n# Chapter 1\n\nBody text.\n")
    epub = tmp_path / "book.epub"
    ok, messages = make_epub(md, epub, use_resource_path=True)
    assert ok, messages
    with zipfile.ZipFile(epub) as z:
        opf = next(n for n in z.namelist() if n.endswith(".opf"))
        content = z.read(opf).decode()
    for expected in ("schema:accessMode", "schema:accessibilityFeature",
                     "schema:accessibilityHazard", "dc:title", "dc:language",
                     "dcterms:modified"):
        assert expected in content, f"missing {expected} in OPF"


def test_make_epub_legacy_emphasis_renders(tmp_path):
    """Magazine lesson: real markdown emphasis in calibre/marker-era input
    renders as <strong>/<em> — the B46 escape no longer destroys it."""
    import zipfile

    md = tmp_path / "book.md"
    md.write_text(
        "---\ntitle: Legacy Test\n---\n\n"
        "# Chapter 1\n\n"
        "**FREDERIC J. HASKIN**\n\n"
        "*Illustrated from photographs taken by*\n\n"
        "**ERNEST HALLEN**\n"
    )
    epub = tmp_path / "book.epub"
    ok, messages = make_epub(md, epub, use_resource_path=True)
    assert ok, messages
    with zipfile.ZipFile(epub) as z:
        text = "\n".join(z.read(n).decode() for n in z.namelist()
                         if n.endswith(".xhtml") and "/text/" in n)
    assert "<strong>FREDERIC J. HASKIN</strong>" in text
    assert "<em>Illustrated from photographs taken by</em>" in text
    assert "*Illustrated" not in text  # no literal asterisks left behind


def test_make_epub_bold_in_b_stays_literal(tmp_path):
    """Magazine lesson (ch213 guard): `<b>**...**</b>` index entries stay
    literal — the escape path is unchanged for that shape."""
    import zipfile

    md = tmp_path / "book.md"
    md.write_text(
        "---\ntitle: Index Test\n---\n\n"
        "# Chapter 1\n\n"
        "sea <b>**-</b>seal (vb.) <b>***</b>seal (n.)\n"
    )
    epub = tmp_path / "book.epub"
    ok, messages = make_epub(md, epub, use_resource_path=True)
    assert ok, messages
    with zipfile.ZipFile(epub) as z:
        text = "\n".join(z.read(n).decode() for n in z.namelist()
                         if n.endswith(".xhtml") and "/text/" in n)
    assert "<b>**-</b>seal" in text    # literal ** inside <b>, as authored
    assert "<b><strong>" not in text   # not parsed as emphasis


def test_heading_math_strict_build(tmp_path):
    """Heading math lands <math> in nav.xhtml; the mathml pass declares the
    property so the strict gate passes (B82 — the archived-EPUB OPF-014 gap)."""
    import re
    import zipfile

    md = tmp_path / "math.md"
    # lang pinned like the golden fixture: pandoc derives xml:lang from the
    # host locale otherwise (measured: LANG=C → xml:lang="C", invalid under
    # epubcheck 5.4.0 strict — the CI runner's locale made this flaky).
    md.write_text("---\ntitle: Math Book\nlang: en\n---\n\n"
                  "# The $E=mc^2$ chapter\n\nBody $a^2$.\n")
    epub = tmp_path / "math.epub"
    ok, messages = make_epub(md, epub, strict_epub=True)
    assert ok, messages
    with zipfile.ZipFile(epub) as z:
        opf = next(z.read(n).decode() for n in z.namelist() if n.endswith(".opf"))
    nav_item = next(m.group(0) for m in re.finditer(r"<item[^>]*>", opf)
                    if "nav.xhtml" in m.group(0))
    assert "mathml" in nav_item  # the nav item carries the property


def test_repair_epub_file_pandoc_output_clean(tmp_path):
    """B87/B88: a pandoc-built EPUB comes back clean through the repair
    path — the structural pass must not churn a healthy book. The --toc
    landmarks entry carries a fragment-only href (#toc — B88: a
    same-document reference, never dangling), and the balancer's
    document-wide gate leaves the well-formed multi-line table untouched
    (B87). Before both fixes this reported findings on a healthy book
    (nav_dangling: 1; block_balance churn on the table)."""
    from pdfs_to_epub.repair import repair_epub_file

    md = tmp_path / "book.md"
    # lang pinned like the golden fixture: pandoc derives xml:lang from the
    # host locale otherwise (the CI runner's locale made the sibling test
    # flaky).
    md.write_text("---\ntitle: Repair Book\nlang: en\n---\n\n"
                  "# Chapter 1\n\n"
                  "| A | B |\n|---|---|\n| 1 | 2 |\n\n"
                  "Body text after the table.\n")
    epub = tmp_path / "book.epub"
    ok, messages = make_epub(md, epub, use_resource_path=True)
    assert ok, messages
    before = epub.read_bytes()
    record = repair_epub_file(epub, backup_ext=None)
    assert record["status"] == "clean"
    assert not any(record["findings"].values())
    assert record["documents"] > 0
    assert epub.read_bytes() == before  # byte-identical, no backup written
    assert record["backup"] == "—"
