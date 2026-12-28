"""Hermetic tests for the structure-aware born-digital extraction (roadmap 34).

The baseline heuristic runs on hand-written PDFs (make_pdf's lines: size/
bold/x/y variation, no pypdfium2 needed to build); the optional pymupdf4llm
enhancement is tested with a stub module. Pins: heading tiers, list markers,
boilerplate stripping (page numbers + repeated headers/footers), paragraph
joining, table detection, the flat-text fallback, and the run_surya_single
integration (the fast path emits structured Markdown).
"""

import sys

import pytest
from helpers import make_pdf

import pdfs_to_epub.structure as structure
import pdfs_to_epub.surya_worker as surya_worker


@pytest.fixture
def pypdfium2_available():
    """Skip when pypdfium2 is absent (the baseline needs it to read spans)."""
    pytest.importorskip("pypdfium2")


@pytest.fixture(autouse=True)
def block_enhancement(monkeypatch):
    """Keep the baseline deterministic: block pymupdf4llm/pymupdf imports.

    The optional extra changes the output when installed (local dev venvs may
    carry it); every baseline test pins the license-clean path, and the two
    enhancement tests replace these stubs with their own fakes.
    """
    monkeypatch.setitem(sys.modules, "pymupdf4llm", None)
    monkeypatch.setitem(sys.modules, "pymupdf", None)


def block_pypdfium2(monkeypatch):
    """Make `import pypdfium2` raise ImportError inside the test."""
    monkeypatch.setitem(sys.modules, "pypdfium2", None)
    monkeypatch.setitem(sys.modules, "pypdfium2.raw", None)


def write_pdf(tmp_path, name, pages):
    """Write a make_pdf document and return its path."""
    pdf = tmp_path / name
    pdf.write_bytes(make_pdf(pages))
    return pdf


BODY = "The quick brown fox jumps over the lazy dog. " * 8  # 360 chars, one line


class _FakeDoc:
    """Test helper: _FakeDoc — sentinel document object with the close() contract."""

    def close(self):
        """Test helper: close."""


# ── Headings ─────────────────────────────────────────────────────────────

def test_heading_tiers(tmp_path, pypdfium2_available):
    """Size tiers above the body size produce H1/H2/H3; bold at body+2 is H3."""
    pdf = write_pdf(tmp_path, "h.pdf", [{"lines": [
        {"text": "Main Title", "size": 30, "bold": True},     # +18 -> H1
        {"text": "Section Title", "size": 20, "bold": True},  # +8  -> H2
        {"text": "Subsection", "size": 14, "bold": True},     # +2  -> H3
        {"text": BODY, "size": 12},                           # body
    ]}])
    out = structure.extract_structured(pdf, [1])
    text = out[1]
    assert "# Main Title" in text
    assert "## Section Title" in text
    assert "### Subsection" in text
    assert BODY.strip() in text  # body survives verbatim


def test_uniform_layer_fabricates_no_headings(tmp_path, pypdfium2_available):
    """An OCR-style uniform text layer (all one size) yields no headings."""
    pdf = write_pdf(tmp_path, "u.pdf", [{"lines": [
        {"text": "Chapter one of the manual.", "size": 12},
        {"text": "Some body text here.", "size": 12},
        {"text": "More body text here.", "size": 12},
    ]}])
    out = structure.extract_structured(pdf, [1])
    assert "#" not in out[1]  # no heading promoted from a uniform layer


# ── Lists ────────────────────────────────────────────────────────────────

def test_list_markers_preserved(tmp_path, pypdfium2_available):
    """Numbered, lettered, and bulleted line-starts render as list items."""
    pdf = write_pdf(tmp_path, "l.pdf", [{"lines": [
        {"text": BODY, "size": 12},
        {"text": "1. First numbered item", "size": 12},
        {"text": "2. Second numbered item", "size": 12},
        {"text": "A. Lettered item", "size": 12},
        {"text": "• Bulleted item", "size": 12},
    ]}])
    out = structure.extract_structured(pdf, [1])
    text = out[1]
    assert "1. First numbered item" in text
    assert "2. Second numbered item" in text
    assert "A. Lettered item" in text
    assert "• Bulleted item" in text


# ── Boilerplate ──────────────────────────────────────────────────────────

def test_page_number_stripped(tmp_path, pypdfium2_available):
    """A bare page-number line is removed wherever it appears."""
    pdf = write_pdf(tmp_path, "pn.pdf", [{"lines": [
        {"text": BODY, "size": 12},
        {"text": "7", "size": 10},
    ]}])
    out = structure.extract_structured(pdf, [1])
    assert "\n7\n" not in out[1]
    assert out[1].strip().splitlines()[-1].strip() != "7"
    assert BODY.strip() in out[1]


def test_repeated_footer_stripped(tmp_path, pypdfium2_available):
    """A short line repeated across pages is boilerplate — removed from all.

    The body lines differ per page (the realistic case) so only the footer
    repeats; identical pages would make the body itself "repeat" and trip
    the band rule too.
    """
    pdf = write_pdf(tmp_path, "rf.pdf", [
        {"lines": [{"text": BODY, "size": 12}, {"text": "Copyright Acme 2025", "size": 10}]},
        {"lines": [{"text": BODY.replace("fox", "cat"), "size": 12},
                   {"text": "Copyright Acme 2025", "size": 10}]},
    ])
    out = structure.extract_structured(pdf, [1, 2])
    assert "Copyright Acme 2025" not in out[1]
    assert "Copyright Acme 2025" not in out[2]
    assert BODY.strip() in out[1] and BODY.replace("fox", "cat").strip() in out[2]


def test_repeated_long_line_kept(tmp_path, pypdfium2_available):
    """A long repeated line outside the bands is prose, not boilerplate."""
    long_line = "This sentence is deliberately long enough to exceed the boilerplate length cap. "
    pdf = write_pdf(tmp_path, "rl.pdf", [
        {"lines": [{"text": long_line, "size": 12, "y": 400},
                   {"text": long_line, "size": 12, "y": 300}]},
        {"lines": [{"text": long_line, "size": 12, "y": 400},
                   {"text": long_line, "size": 12, "y": 300}]},
    ])
    out = structure.extract_structured(pdf, [1, 2])
    assert long_line.strip() in out[1]  # kept on both pages


# ── Paragraphs ───────────────────────────────────────────────────────────

def test_wrapped_lines_join_one_paragraph(tmp_path, pypdfium2_available):
    """Close consecutive plain lines are one paragraph (joined with spaces)."""
    pdf = write_pdf(tmp_path, "p1.pdf", [{"lines": [
        {"text": "This sentence wraps onto", "size": 12, "y": 400},
        {"text": "the next line closely.", "size": 12, "y": 386},   # 14pt gap < 1.6*12
    ]}])
    out = structure.extract_structured(pdf, [1])
    assert "This sentence wraps onto the next line closely." in out[1]


def test_far_lines_split_paragraphs(tmp_path, pypdfium2_available):
    """A gap beyond the factor starts a new paragraph."""
    pdf = write_pdf(tmp_path, "p2.pdf", [{"lines": [
        {"text": "First paragraph text.", "size": 12, "y": 500},
        {"text": "Second paragraph text.", "size": 12, "y": 400},   # 100pt gap
    ]}])
    out = structure.extract_structured(pdf, [1])
    assert "First paragraph text.\n\nSecond paragraph text." in out[1]

# ── Tables ───────────────────────────────────────────────────────────────

def test_aligned_columns_render_table(tmp_path, pypdfium2_available):
    """Two consecutive rows of >=3 short cells with agreeing x-starts -> pipe table."""
    pdf = write_pdf(tmp_path, "t.pdf", [{"lines": [
        {"text": "Parameter", "size": 12, "x": 72, "y": 400},
        {"text": "Value", "size": 12, "x": 240, "y": 400},
        {"text": "Unit", "size": 12, "x": 400, "y": 400},
        {"text": "Voltage", "size": 12, "x": 72, "y": 378},
        {"text": "230", "size": 12, "x": 240, "y": 378},
        {"text": "V AC", "size": 12, "x": 400, "y": 378},
    ]}])
    out = structure.extract_structured(pdf, [1])
    text = out[1]
    assert "| Parameter | Value | Unit |" in text
    assert "| --- |" in text
    assert "| Voltage | 230 | V AC |" in text


def test_single_short_row_is_not_a_table(tmp_path, pypdfium2_available):
    """One table-like line (a nav row) stays a plain paragraph."""
    pdf = write_pdf(tmp_path, "n.pdf", [{"lines": [
        {"text": "FAQ", "size": 12, "x": 72, "y": 400},
        {"text": "Support", "size": 12, "x": 240, "y": 400},
        {"text": "Community", "size": 12, "x": 400, "y": 400},
    ]}])
    out = structure.extract_structured(pdf, [1])
    assert "|" not in out[1]
    assert "FAQ Support Community" in out[1]


# ── Optional enhancement (pymupdf4llm) ───────────────────────────────────

def test_pymupdf4llm_used_when_importable(monkeypatch, tmp_path):
    """The stub module's per-page markdown is used; one call per page, 0-indexed."""
    seen: list = []

    class Fake4llm:
        """Test helper: Fake4llm — records each call's pages, returns one page's markdown."""

        @staticmethod
        def to_markdown(doc, pages=None):
            """Test helper: to_markdown."""
            seen.append(list(pages or []))
            return f"## Page {pages[0] + 1}\n\ntext\n"

    class FakePymupdf:
        """Test helper: FakePymupdf — open() returns a sentinel document object."""

        @staticmethod
        def open(path):
            """Test helper: open."""
            return _FakeDoc()  # sentinel with the close() contract

    monkeypatch.setitem(sys.modules, "pymupdf", FakePymupdf)
    monkeypatch.setitem(sys.modules, "pymupdf4llm", Fake4llm)
    pdf = write_pdf(tmp_path, "e.pdf", [{"text": BODY}, {"text": BODY}])
    out = structure.extract_structured(pdf, [1, 2])
    assert seen == [[0], [1]]  # one call per page, 1-indexed pages converted
    assert out[1].startswith("## Page 1")
    assert out[2].startswith("## Page 2")


def test_pymupdf4llm_partial_falls_back_per_page(monkeypatch, tmp_path, pypdfium2_available):
    """A stub producing one empty page leaves that page to the baseline."""

    class Fake4llm:
        """Test helper: Fake4llm — empty markdown for the second page."""

        @staticmethod
        def to_markdown(doc, pages=None):
            """Test helper: to_markdown."""
            return "## Stub\n" if pages[0] == 0 else ""

    class FakePymupdf:
        """Test helper: FakePymupdf — open() returns a sentinel document object."""

        @staticmethod
        def open(path):
            """Test helper: open."""
            return _FakeDoc()  # sentinel with the close() contract

    monkeypatch.setitem(sys.modules, "pymupdf", FakePymupdf)
    monkeypatch.setitem(sys.modules, "pymupdf4llm", Fake4llm)
    pdf = write_pdf(tmp_path, "m.pdf", [{"text": BODY}, {"text": BODY}])
    out = structure.extract_structured(pdf, [1, 2])
    assert out[1].startswith("## Stub")          # enhanced page kept
    assert not out[2].startswith("## Stub")      # empty page fell back to baseline
    assert BODY.strip() in out[2]


# ── Fallback contract ────────────────────────────────────────────────────

def test_flat_fallback_without_pypdfium2(monkeypatch, tmp_path):
    """No pypdfium2 and no pymupdf4llm -> {} (the caller demotes to OCR)."""
    block_pypdfium2(monkeypatch)
    monkeypatch.setitem(sys.modules, "pymupdf4llm", None)
    pdf = write_pdf(tmp_path, "f.pdf", [{"text": BODY}])
    assert structure.extract_structured(pdf, [1]) == {}


# ── run_surya_single integration ─────────────────────────────────────────

def test_fast_path_emits_structured_markdown(tmp_path, monkeypatch, pypdfium2_available):
    """The born-digital fast path writes structured Markdown (heading + list kept,
    page number stripped) and never invokes OCR."""
    out = tmp_path / "out"
    pdf = tmp_path / "book.pdf"
    pdf.write_bytes(make_pdf([{"lines": [
        {"text": "Chapter One", "size": 24, "bold": True},   # body 12 -> H1 (+12)
        {"text": BODY, "size": 12},                          # the body text
        {"text": "1. First item", "size": 12},
        {"text": "9", "size": 10},                           # page number
    ]}]))
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: None)  # OCR must not run

    md = surya_worker.run_surya_single(pdf, out, 1, 96, 4)
    assert md is not None
    content = md.read_text(encoding="utf-8")
    assert "# Chapter One" in content
    assert "1. First item" in content
    assert BODY.strip() in content
    assert "\n9\n" not in content  # page number stripped

    import json
    quality = json.loads((md.parent / "quality.json").read_text(encoding="utf-8"))
    assert quality["page_modes"] == [{"page": 1, "mode": "text"}]  # mode recording unchanged
