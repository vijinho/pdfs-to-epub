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


# ── Boilerplate hardening (roadmap 49) ───────────────────────────────────

def test_decorated_folio_numbers_stripped(tmp_path, pypdfium2_available):
    """Decorated folio page numbers are removed anywhere (roadmap 49).

    Each page carries a different folio, so repetition cannot catch them —
    the decoration-stripped page-number match removes them wherever they
    appear. Prose lines carrying decoration are kept.
    """
    pdf = write_pdf(tmp_path, "fol.pdf", [
        {"lines": [{"text": "- 53 -", "size": 10, "y": 72},
                   {"text": BODY, "size": 12}]},
        {"lines": [{"text": "[69]", "size": 10, "y": 72},
                   {"text": BODY.replace("fox", "cat"), "size": 12}]},
    ])
    out = structure.extract_structured(pdf, [1, 2])
    assert "- 53 -" not in out[1]
    assert "[69]" not in out[2]
    assert BODY.strip() in out[1] and BODY.replace("fox", "cat").strip() in out[2]


def test_varying_digit_header_stripped(tmp_path, pypdfium2_available):
    """Running headers with varying digits fingerprint alike (roadmap 49).

    "The Suffering Servant 131" vs "... 132" differ only in the digit —
    the masked fingerprint matches them and the short header is removed
    from both pages (the audit's leak case).
    """
    pdf = write_pdf(tmp_path, "dig.pdf", [
        {"lines": [{"text": "The Suffering Servant 131", "size": 10, "y": 740},
                   {"text": BODY, "size": 12}]},
        {"lines": [{"text": "The Suffering Servant 132", "size": 10, "y": 740},
                   {"text": BODY.replace("fox", "cat"), "size": 12}]},
    ])
    out = structure.extract_structured(pdf, [1, 2])
    assert "The Suffering Servant 131" not in out[1]
    assert "The Suffering Servant 132" not in out[2]
    assert BODY.strip() in out[1] and BODY.replace("fox", "cat").strip() in out[2]


def test_letterspaced_header_stripped(tmp_path, pypdfium2_available):
    """Letter-spaced running headers fingerprint alike (roadmap 49).

    "T HE S UFFERING S ERVANT 131" collapses to "the suffering servant #"
    before matching, so the letter-spaced header and its varying-digit
    copy are both caught (the audit's leak case).
    """
    pdf = write_pdf(tmp_path, "ls.pdf", [
        {"lines": [{"text": "T HE S UFFERING S ERVANT 131", "size": 10, "y": 740},
                   {"text": BODY, "size": 12}]},
        {"lines": [{"text": "T HE S UFFERING S ERVANT 132", "size": 10, "y": 740},
                   {"text": BODY.replace("fox", "cat"), "size": 12}]},
    ])
    out = structure.extract_structured(pdf, [1, 2])
    assert "S ERVANT" not in out[1]
    assert "S ERVANT" not in out[2]
    assert BODY.strip() in out[1] and BODY.replace("fox", "cat").strip() in out[2]


def test_chapter_title_preserved_running_header_removed(tmp_path, pypdfium2_available):
    """A heading-size first line is the chapter title — kept (roadmap 49).

    The same text at body size on a later page is a running header —
    removed. Guiprep: blind first/last-line removal loses the title.
    """
    pdf = write_pdf(tmp_path, "ct.pdf", [
        {"lines": [{"text": "The Sample Chapter", "size": 20, "y": 740},
                   {"text": BODY, "size": 12}]},
        {"lines": [{"text": "The Sample Chapter", "size": 10, "y": 740},
                   {"text": BODY.replace("fox", "cat"), "size": 12}]},
    ])
    out = structure.extract_structured(pdf, [1, 2])
    assert "The Sample Chapter" in out[1]      # chapter title kept
    assert "The Sample Chapter" not in out[2]  # running header removed
    assert BODY.replace("fox", "cat").strip() in out[2]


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


# ── Roadmap 50 — gap-based word reconstruction ─────────────────────────────

def span(text, x0, x1, eff=12.0):
    """One synthetic span dict for the join tests (text + x bounds + size)."""
    return {"text": text, "x0": x0, "x1": x1, "eff_size": eff,
            "y0": 700.0, "y1": 712.0, "bold": False}


def test_glyph_level_detection():
    """Median stripped span length separates glyph-level from word-level layers."""
    glyph = [span("A ", 0, 5), span("t", 5, 8), span("i", 8, 10), span("n", 10, 13)]
    assert structure._is_glyph_level(glyph) is True
    word = [span("Hello", 0, 30), span("world", 35, 65), span("again", 70, 100)]
    assert structure._is_glyph_level(word) is False
    assert structure._is_glyph_level([]) is False


def test_line_space_threshold_finds_cluster_split():
    """Bimodal gaps -> the geometric mean between the tight and wide clusters."""
    gaps = [0.10, 0.12, 0.15, 0.80, 0.90, 1.00]
    thr = structure._line_space_threshold(gaps)
    assert thr is not None
    assert 0.30 < thr < 0.55  # sqrt(0.15 * 0.80) ~ 0.35


def test_line_space_threshold_rejects_outlier_seed():
    """One huge column-boundary gap cannot seed the split (Death Object's 85 em)."""
    gaps = [0.10, 0.12, 0.15, 0.80, 0.90, 85.0]
    thr = structure._line_space_threshold(gaps)
    assert thr is not None
    assert thr < 0.55  # the split stays between 0.15 and 0.80, not 0.90/85


def test_line_space_threshold_unimodal_is_none():
    """Uniform gaps (all tight or all wide) find no split -> None (caller default)."""
    assert structure._line_space_threshold([0.10, 0.11, 0.12, 0.13]) is None
    assert structure._line_space_threshold([0.50, 0.52, 0.55, 0.60]) is None
    assert structure._line_space_threshold([0.1, 0.9]) is None  # too few gaps


def test_join_spans_glyph_word_end_gap_inserts_space():
    """Glyph level: a wide gap at a word end inserts exactly one space;
    tight within-word gaps concatenate. Measured pattern (Death Object):
    word-end gaps ~0.42+ em, within-word ~0-0.22 em."""
    # 12pt em. Gaps: A->t 5pt=0.42em (wide), t->i 0, i->n 2.7pt=0.225em (tight),
    # n->y 0, y->f 5pt=0.42em (wide). Below 4 positive gaps -> clustering
    # returns None -> default threshold 0.30 governs.
    spans = [span("A", 0, 8), span("t", 13, 16.3), span("i", 16.3, 19),
             span("n", 21.7, 28.4), span("y", 28.4, 35.7), span("f", 40.7, 44)]
    assert structure._join_spans(spans, glyph_level=True) == "A tiny f"


def test_join_spans_glyph_tight_gap_concatenates():
    """Glyph level: a tight gap (kerning) never inserts a space ("f|aced")."""
    spans = [span("f", 0, 4), span("aced", 4.5, 20)]  # gap 0.5pt ~ 0.04 em
    assert structure._join_spans(spans, glyph_level=True) == "faced"


def test_join_spans_glyph_advance_artifact_spaces_normalised():
    """Glyph level: pdfium attributes advance space to the preceding object;
    a trailing space over a TIGHT gap is that artefact — normalised away,
    the gap decides (measured: word ends carry wide gaps, not text spaces)."""
    spans = [span("A ", 0, 8), span("t", 8.5, 11.8), span("i", 12, 14.7),
             span("n", 15, 21.7), span("y ", 22, 29.3)]  # all gaps ~0.03 em
    assert structure._join_spans(spans, glyph_level=True) == "Atiny"


def test_join_spans_spaced_header_concatenates():
    """Uniform wide gaps between single characters: a tracked header re-joins."""
    spans = [span(c, i * 10.0, i * 10.0 + 5.0, 12.0) for i, c in enumerate("HEADING")]
    assert structure._join_spans(spans, glyph_level=True) == "HEADING"


def test_join_spans_word_level_boundaries_and_tight_splits():
    """Word level: real gaps keep spaces; tight gaps merge OCR-split words;
    TeX tight justification (0.147 em) stays a space; embedded space + wide
    gap yields exactly one space (never doubled)."""
    real = [span("Hello", 0, 30), span("world", 34.4, 64)]   # 0.37 em > 0.08
    assert structure._join_spans(real, glyph_level=False) == "Hello world"
    tight = [span("f", 0, 4), span("aced", 4.3, 19)]          # 0.025 em < 0.08
    assert structure._join_spans(tight, glyph_level=False) == "faced"
    tex = [span("word1", 0, 30), span("word2", 31.8, 61)]     # 0.15 em TeX-tight
    assert structure._join_spans(tex, glyph_level=False) == "word1 word2"
    embedded = [span("word1 ", 0, 31), span("word2", 35, 66)]  # 0.33 em wide gap
    assert structure._join_spans(embedded, glyph_level=False) == "word1 word2"


def test_join_spans_stacked_duplicates_get_spaces():
    """Stacked duplicate copies overlap deeply -> space them (the pre-item-50
    behaviour), never merge. Measured on "Untitled - A Fleming" (2026-12-29):
    the same word drawn three times at -2.5 to -10.4 em overlap while
    distinct words sit at +0.4 to +0.74 em. Shallow overlap (tight kerning)
    stays a join."""
    # 12pt em; three "Fleming" copies at -31/0/31 offsets (gaps -2.42 em,
    # -2.42 em — both deeper than STACKED_OVERLAP_EM), then a real word at
    # +0.75 em.
    stacked = [span("Fleming", -31, 29), span("Fleming", 0, 60),
               span("Fleming", 31, 91), span("next", 100, 130)]
    assert structure._join_spans(stacked, glyph_level=False) == \
        "Fleming Fleming Fleming next"
    assert structure._join_spans(stacked, glyph_level=True) == \
        "Fleming Fleming Fleming next"
    shallow = [span("f", 0, 4), span("aced", -2, 19)]  # overlap -0.5 em
    assert structure._join_spans(shallow, glyph_level=False) == "faced"


def test_glyph_level_layer_reconstructs_words(tmp_path, pypdfium2_available):
    """End-to-end: a glyph-level OCR-style layer (one object per glyph, tight
    typesetting, wide word-end gaps) reconstructs readable words, not
    letter-spacing. Measured on Death Object page 81 (2026-12-29): 1,365
    glyph objects for 1,688 chars; word-end gap median 0.81 em vs 0.11 em
    within-word."""
    pdf = tmp_path / "glyph.pdf"
    # "A tiny fraction" as per-glyph objects at cumulative Helvetica advances
    # (12pt: A=8.0, t=3.34, i=2.66, n=6.67, y=7.33, f=3.34, r=4.0, a=6.67,
    # c=6.0, o=6.67 pt); word ends add a 5pt gap (0.42 em > 0.30 default).
    xs = [72.0, 85.0, 88.34, 91.0, 97.67, 110.0, 113.34, 117.34,
          124.01, 130.01, 133.35, 136.01, 142.68]
    glyphs = ["A", "t", "i", "n", "y", "f", "r", "a", "c", "t", "i", "o", "n"]
    pdf.write_bytes(make_pdf([{"lines": [
        {"text": g, "size": 12, "x": x, "y": 720} for g, x in zip(glyphs, xs, strict=True)
    ]}]))
    out = structure.extract_structured(pdf, [1])
    text = out[1]
    assert "tiny fraction" in text
    assert "t i n y" not in text  # the letter-spacing artefact is gone


# ── Columns / margin notes (roadmap 51) ──────────────────────────────────

def cspan(text, x0, x1, y0, y1, eff=10.0):
    """Synthetic span with explicit vertical bounds — the column tests place
    bands precisely (the shared `span` helper pins one y band)."""
    return {"text": text, "x0": x0, "x1": x1, "eff_size": eff,
            "y0": y0, "y1": y1, "bold": False}


def _body_margin_spans():
    """Spanish-Constitution-shaped page: a body column (x 34-278) and a right
    margin-note band (x 289-352) sharing baselines with body lines — the
    interleaving failure mode item 51 fixes (measured on p23, 2026-12-29)."""
    body = [cspan(t, 34.0, 278.0, y, y + 9.0, eff=7.5) for y, t in
            ((480.0, "The houses establish their orders and"),
             (470.0, "budgets autonomously and regulate the"),
             (460.0, "personnel statutes of the cortes generally"),
             (450.0, "any alteration shall be subject to vote"))]
    margin = [cspan(t, 289.0, 352.0, y + 1.0, y + 10.0, eff=8.5) for y, t in
              ((480.0, "Standing orders"), (470.0, "of the parliament"),
               (460.0, "and statutes"))]
    return body + margin


def test_column_bands_detects_two_bands():
    """A body column + a margin-note band with a validated gutter yields two
    bands, left to right (the MDPI adjacency test passes)."""
    bands = structure._column_bands(_body_margin_spans(), 383.0, 8)
    assert bands is not None and len(bands) == 2
    (lx0, lx1), (rx0, rx1) = bands
    assert lx0 < lx1 < rx0 < rx1          # ordered, disjoint, guttered
    assert lx0 <= 34.0 and lx1 >= 278.0   # the body band covers the body
    assert rx0 <= 289.0 and rx1 >= 352.0  # the note band covers the notes


def test_column_bands_single_column_none():
    """Dense single-column prose has no gutter — no bands, no reordering."""
    spans = [cspan(f"Line {i} of dense prose text.", 34.0, 300.0,
                   500.0 - i * 12.0, 509.0 - i * 12.0, eff=10.0)
             for i in range(6)]
    assert structure._column_bands(spans, 383.0, 10) is None


def test_column_bands_gutter_below_floor_none():
    """A 5 pt gutter is below the floor (max 1.0 em of body, 6 pt) — prose
    spacing noise, not a column split."""
    spans = [cspan("Left side of a tight gap.", 34.0, 150.0, 480.0, 490.0) for _ in range(4)]
    spans += [cspan("Right side words.", 155.0, 250.0, 480.0, 490.0) for _ in range(4)]
    # 5 pt gutter < max(1.0 x 10, 6) = 10 pt floor
    assert structure._column_bands(spans, 383.0, 10) is None


def test_column_bands_thin_side_none():
    """A side carrying fewer than COLUMN_MIN_SIDE_SPANS spans is not a column
    (a lone figure caption or stray mark does not split the page)."""
    spans = [cspan("Body line one of the text.", 34.0, 250.0, 480.0, 490.0)
             for _ in range(4)]
    spans += [cspan("Note", 289.0, 320.0, 470.0, 480.0),
              cspan("one", 289.0, 310.0, 460.0, 470.0)]  # only 2 spans
    assert structure._column_bands(spans, 383.0, 10) is None


def test_column_bands_vertical_disjoint_none():
    """Sides whose vertical bands overlap by less than COLUMN_SIDE_OVERLAP_MIN
    are not adjacent columns (the MDPI test fails)."""
    spans = [cspan("Body line across the page.", 34.0, 250.0, 300.0, 310.0)
             for _ in range(4)]
    # The right-side spans sit far above the body — overlap ~0.
    spans += [cspan("High note", 289.0, 352.0, 480.0, 490.0) for _ in range(3)]
    assert structure._column_bands(spans, 383.0, 10) is None


def test_assemble_lines_margin_not_interleaved():
    """Roadmap 51: with page dimensions, the margin band reads column-first —
    body lines stay intact and the note text lands in its own lines after
    them. The single-column contrast (no dimensions) interleaves as before."""
    spans = _body_margin_spans()
    lines = structure._assemble_lines(spans, 383.0, 8)
    texts = [ln["text"] for ln in lines]
    lowered = [t.lower() for t in texts]
    body_idx = [i for i, t in enumerate(lowered) if "houses establish" in t]
    note_idx = [i for i, t in enumerate(lowered) if "standing orders" in t]
    assert body_idx and note_idx
    assert max(body_idx) < min(note_idx)        # body first, notes after (EB-387)
    for t in lowered:                            # no line mixes the bands
        mixed = ("houses" in t or "budgets" in t) and ("standing" in t or "parliament" in t)
        assert not mixed, t
    # Contrast: the single-column path keeps the old interleaved grouping.
    plain = structure._assemble_lines(_body_margin_spans())
    assert any(("houses" in ln["text"].lower() and "standing" in ln["text"].lower())
               for ln in plain)


def test_assemble_lines_table_page_not_reordered():
    """Roadmap 51 guard: a table page keeps the single-pass grouping —
    column-first would split aligned rows apart (the existing table groups
    make that call)."""
    spans = []
    for y, row in ((400.0, ("Alpha", "Beta", "Gamma", "Delta")),
                   (378.0, ("One", "Two", "Three", "Four"))):
        for x, cell in zip((72.0, 200.0, 330.0, 460.0), row, strict=True):
            spans.append(cspan(cell, x, x + 60.0, y, y + 12.0, eff=12.0))
    lines = structure._assemble_lines(spans, 612.0, 12)
    rows = [ln["text"] for ln in lines if len(ln["spans"]) >= 3]
    assert rows and all(len(r.split()) >= 4 for r in rows)  # cells stay per row


def test_assemble_lines_spanning_header_reads_first():
    """EB-387 head: a full-width span above the band content is read before
    the columns; a footer below goes after."""
    spans = [cspan("Running header across the top", 40.0, 570.0, 730.0, 742.0, eff=10.0)]
    spans += [cspan(f"Left {i}", 72.0, 200.0, 700.0 - i * 14.0, 710.0 - i * 14.0)
              for i in range(3)]
    spans += [cspan(f"Right {i}", 360.0, 480.0, 700.0 - i * 14.0, 710.0 - i * 14.0)
              for i in range(3)]
    lines = structure._assemble_lines(spans, 612.0, 10)
    assert lines[0]["text"] == "Running header across the top"
    left = [i for i, ln in enumerate(lines) if ln["text"].startswith("Left")]
    right = [i for i, ln in enumerate(lines) if ln["text"].startswith("Right")]
    assert max(left) < min(right)                # left column before right


def test_two_column_pdf_reads_column_first(tmp_path, pypdfium2_available):
    """Integration: a real two-column PDF reads left column then right
    column, each column's lines intact (column-first, roadmap 51)."""
    left = [f"Left column line {i} with enough text to widen the band." for i in range(4)]
    right = [f"Right column line {i} with enough text." for i in range(4)]
    lines = ([{"text": t, "size": 10, "x": 72, "y": 700 - i * 14} for i, t in enumerate(left)] +
             [{"text": t, "size": 10, "x": 360, "y": 700 - i * 14} for i, t in enumerate(right)])
    pdf = write_pdf(tmp_path, "cols.pdf", [{"lines": lines}])
    out = structure.extract_structured(pdf, [1])
    text = out[1]
    assert text.index("Left column line 3") < text.index("Right column line 0")
    for t in left:
        assert t in text                          # lines intact, not interleaved


def test_margin_note_pdf_not_interleaved(tmp_path, pypdfium2_available):
    """Integration: a body column with a right margin band sharing baselines
    keeps the body lines intact and reads the notes after them (the Spanish
    Constitution failure mode, reproduced hermetically)."""
    body = ["The houses establish their own standing orders and adopt",
            "their budgets autonomously and by common agreement regulate",
            "the personnel statutes of the cortes generally and any",
            "alteration thereof shall be subject to a final vote"]
    notes = ["Standing orders", "of the parliament", "and statutes"]
    lines = ([{"text": t, "size": 10, "x": 72, "y": 700 - i * 14} for i, t in enumerate(body)] +
             [{"text": t, "size": 10, "x": 380, "y": 690 - i * 14} for i, t in enumerate(notes)])
    pdf = write_pdf(tmp_path, "notes.pdf", [{"lines": lines}])
    out = structure.extract_structured(pdf, [1])
    text = out[1]
    for t in body:
        assert t in text                          # body lines intact
        # B56: the old `and n in t` conjunct was dead for all 12 pairs (the
        # notes never occur inside the body lines), so any(...) was constant
        # False. The disjunct alone is the fusion check; the ordering pin
        # below is the real structural assertion.
        assert not any(n in text.split(t)[0].split("\n")[-1]
                       for n in notes)            # no note fused into a body line
    assert text.index(body[3]) < text.index(notes[0])   # notes after the body
