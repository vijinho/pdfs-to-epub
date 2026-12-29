"""Structure-aware born-digital text-layer extraction (roadmap 34).

Purpose:
    The item-18 fast path extracts flat *text* per page; span-level
    *structure* — headings, lists, tables, and the boilerplate that defeats
    EPUB coherence — is what makes born-digital EPUBs good (pdf2epub3's
    published benchmark: 1.5% stray fragments vs Calibre's 18.8%). This
    module derives that structure from the text layer and feeds the same
    Pandoc path.

    Two implementations, per the 2026-12-28 Decision:
    - Baseline (license-clean): pypdfium2 textpage text objects — font
      family/weight, font size x text-matrix scale (effective size), and
      bounds — grouped into spans, lines, and blocks; headings by size tier
      and bold, lists by line-start markers, best-effort column-aligned
      tables, and boilerplate (page numbers, repeated headers/footers) as a
      first-class strip target. Accuracy outranks speed (docs/design.md
      §Overview): boilerplate stripping is not optional.
    - Optional enhancement: pymupdf4llm (AGPL — optional ``structure``
      extra, never required), behind try/except; when importable it produces
      the per-page Markdown directly and the baseline is skipped.

    Per-page fallback: any page the structured path misses falls back to the
    flat text layer (textlayer.extract_text), so the worst case equals the
    pre-item-34 behaviour; the whole path never raises.

Inputs:
    ``extract_structured(pdf_path, pages)`` -> {1-indexed page: markdown};
    pages whose extraction fails entirely are omitted (the caller demotes
    them to OCR, exactly as the flat path did).

Pipeline position:
    Inside the OCR stage's born-digital fast path — surya_worker calls this
    instead of textlayer.extract_text for its text-layer pages. The chosen
    mode per page still rides in quality.json unchanged.

Usage:
    >>> from pdfs_to_epub.structure import extract_structured  # noqa: F401
"""

from __future__ import annotations

import ctypes
import itertools
import logging
import os
import re
from collections import Counter
from pathlib import Path

logger = logging.getLogger(__name__)

# ── Heading tiers (effective size = font size x text-matrix scale) ──────
# The body size is the character-weighted modal effective size per document;
# a line is a heading when it sits clearly above the body — bigger by size,
# or bold at/above body size. Tiers scale with the distance above the body.
HEADING_H1_DELTA = 10   # >= body + 10pt -> H1
HEADING_H2_DELTA = 5    # >= body + 5pt  -> H2
HEADING_H3_DELTA = 3    # >= body + 3pt  -> H3 (any weight)
BOLD_DELTA = 2          # bold at >= body + 2pt -> H3

# Consecutive plain lines closer than this factor x body size are one
# paragraph (wrapped lines); farther apart they start a new one.
PARAGRAPH_GAP_FACTOR = 1.6

# Best-effort table detection: a line qualifies when it carries >= this many
# short cells; a table needs >= MIN_TABLE_ROWS consecutive rows whose column
# x-starts agree within COL_TOL points.
TABLE_MIN_CELLS = 3
TABLE_MAX_CELL_LEN = 60
TABLE_MIN_ROWS = 2
TABLE_COL_TOL = 6.0

# Boilerplate: page-number-only lines ("2", "Page 3 of 9") and lines that
# repeat across pages. A repeated line qualifies when it appears on >= 2
# pages AND (is short or sits in a top/bottom band of the page) — the band
# keeps legitimate repeated prose from being stripped.
# Roadmap 49 — hardened removal: decorated folios ("— 53 —", "[69]") have
# their decoration stripped before the page-number match, and repetition is
# keyed on a normalised fingerprint (_boilerplate_fingerprint) — digit runs
# masked ("Chapter 4 ... 35" vs "... 36") and letter-spaced tokens collapsed
# ("T HE S UFFERING") — so varying running headers fingerprint alike
# (MakeBookFromScans). A boilerplate line that is the page's first line at
# heading size is the chapter's title and is kept (Guiprep).
PAGE_NUMBER_RE = re.compile(
    r"^(?:(?:page|p|pp|no)\.?\s*)?\d{1,4}(?:\s*(?:/|of)\s*\d{1,4})?$",
    re.IGNORECASE)
BOILERPLATE_BAND = 0.15   # top/bottom 15% of the page height
BOILERPLATE_MAX_LEN = 80  # characters — longer repeated lines need the band
# Decoration stripped from both ends of a line before the page-number match:
# dashes (em/en/hyphen/figure), middot, bullet, asterisk, brackets, parens,
# whitespace. Only pure numeric content then matches PAGE_NUMBER_RE.
FOLIO_DECOR = ("\u2014\u2013\u2012\u2015\u2010\u2011-\u00b7\u2022"
               "*()\\[\\] \t\r\n")
# Single-character tokens that trigger letter-spacing collapse in the
# fingerprint ("T HE S UFFERING S ERVANT" carries three: t, s, s).
LETTERSPACED_MIN_SINGLES = 3

# Roadmap 50 — gap-based word reconstruction (glyph-level OCR text layers).
# Measured calibration 2026-12-29 (Death Object page 81: 1,365 glyph objects
# for 1,688 chars; word-end pairs gap median 0.81 em vs within-word 0.11 em —
# a 7x separation, so the gap is authoritative; New Germany word-level:
# ~1.2 em at real boundaries): a space is inserted only when the horizontal
# gap exceeds the line's adaptive threshold, never a global constant
# (PyMuPDF's fixed 0.15 em lost TeX tight-space lines at 0.147 em). Glyph
# level finds the threshold per line by gap clustering; word level joins at
# WORD_SPACE_MIN_EM and merges only clearly tight pairs (OCR-split words).
GLYPH_LEVEL_MAX_TOKEN = 2      # median stripped span length -> glyph-level layer
GLYPH_TIGHT_MAX_EM = 0.25      # tight-band ceiling — kerning/justification gaps
GLYPH_DEFAULT_SPACE_EM = 0.30  # fallback space threshold when no cluster split
WORD_SPACE_MIN_EM = 0.08       # word-level: above this, a gap is a word boundary
# Stacked duplicate copies (triple-strike text layers: the same word drawn
# several times at offset positions) overlap deeply — measured -2.5 to
# -10.4 em on "Untitled - A Fleming", vs >= -0.11 em for genuine intra-word
# kerning (Death Object). Deeper overlap than this is a stacked copy, not
# tight kerning: space it (the pre-item-50 behaviour) instead of merging.
STACKED_OVERLAP_EM = -0.75

# Line-start list markers: numbered ("1.", "2)"), lettered ("A."), bullets,
# and bare numbers ("2 AC Terminal" — the label style in parts lists).
_LIST_NUMBER_RE = re.compile(r"^(\d{1,3}[.)])\s+")
_LIST_LETTER_RE = re.compile(r"^([A-Z][.)])\s+")
_LIST_BULLET_RE = re.compile(r"^([•·▪●◦])\s+")
_LIST_BARE_RE = re.compile(r"^(\d{1,2})\s+(?=[A-Z])")


def extract_structured(pdf_path: Path, pages: list[int]) -> dict[int, str]:
    """Extract structure-aware Markdown for the given 1-indexed pages.

    Tries the optional pymupdf4llm enhancement first, then the license-clean
    pypdfium2 span baseline; pages either path misses fall back to the flat
    text layer. Returns {page: markdown}; never raises — a total failure
    returns {} and the caller demotes those pages to OCR (the flat path's
    contract).
    """
    pages = sorted(pages)
    if not pages:
        return {}
    out: dict[int, str] = {}
    enhanced = _pymupdf4llm_pages(pdf_path, pages)
    if enhanced is not None:
        out.update(enhanced)
    if len(out) < len(pages):
        missing = [p for p in pages if p not in out]
        baseline = _baseline_pages(pdf_path, missing)
        if baseline:
            out.update(baseline)
    # Flat-text fallback for whatever is still missing — the pre-item-34
    # behaviour, so the structured path can never do worse than it did.
    still_missing = [p for p in pages if p not in out]
    if still_missing:
        from .textlayer import extract_text  # lazy — textlayer has no pypdfium2 load cost
        out.update(extract_text(pdf_path, still_missing))
    return {p: out[p] for p in pages if p in out}

def _quiet_call(fn):
    """Run fn with fd 1/2 silenced — pymupdf's parser messages are C-level writes.

    Python stream redirection does not catch them; the extension call produces
    only its return value, so silencing the descriptors around it is safe.
    """
    saved = (os.dup(1), os.dup(2))
    try:
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, 1)
        os.dup2(devnull, 2)
        return fn()
    finally:
        os.dup2(saved[0], 1)
        os.dup2(saved[1], 2)
        os.close(devnull)
        os.close(saved[0])
        os.close(saved[1])


def _pymupdf4llm_pages(pdf_path: Path, pages: list[int]) -> dict[int, str] | None:
    """Optional enhancement: pymupdf4llm's structure-aware Markdown per page.

    One document parse, one extraction per page (the 2.x API concatenates
    without a page separator, so per-page calls are the only way to attribute
    the markdown). Returns None when the extra is not installed (the baseline
    handles it) or the conversion fails — the caller falls through. AGPL stays
    confined here: this module is the only pymupdf4llm consumer.
    """
    try:
        import pymupdf  # AGPL — pulled in by pymupdf4llm
        import pymupdf4llm  # optional AGPL extra — never required
    except ImportError:
        return None
    try:
        doc = pymupdf.open(str(pdf_path))
    except Exception as e:
        logger.warning("pymupdf4llm could not open %s: %s — using baseline", pdf_path.name, e)
        return None
    out: dict[int, str] = {}
    try:
        for p in pages:
            md = _quiet_call(lambda p=p: pymupdf4llm.to_markdown(doc, pages=[p - 1]))
            if md and md.strip():
                out[p] = md.strip() + "\n"
        if len(out) != len(pages):
            logger.warning("pymupdf4llm produced %d of %d page(s) — falling back for the rest",
                           len(out), len(pages))
        return out or None
    except Exception as e:
        logger.warning("pymupdf4llm conversion failed for %s: %s — using baseline",
                       pdf_path.name, e)
        return None
    finally:
        doc.close()


def _baseline_pages(pdf_path: Path, pages: list[int]) -> dict[int, str] | None:
    """License-clean baseline: pypdfium2 spans -> lines -> structured Markdown.

    Returns None when pypdfium2 is unavailable or the document cannot be
    opened (the caller falls back to flat text). Per-page rendering failures
    are logged and skipped, never fatal.
    """
    try:
        import pypdfium2 as pdfium  # optional dependency — same lazy pattern
    except ImportError:
        return None
    pdf_path = Path(pdf_path)
    try:
        doc = pdfium.PdfDocument(str(pdf_path))
    except Exception as e:
        logger.warning("Structure extraction: could not open %s: %s", pdf_path.name, e)
        return None

    try:
        spans_by_page: dict[int, list[dict]] = {}
        heights: dict[int, float] = {}
        for p in pages:
            page = doc[p - 1]
            spans_by_page[p] = _collect_page_spans(page)
            heights[p] = float(page.get_height())
        body = _document_body_size(spans_by_page)
        page_lines = {p: _assemble_lines(spans) for p, spans in spans_by_page.items()}
        _strip_boilerplate(page_lines, heights, body)
        out: dict[int, str] = {}
        for p, lines in page_lines.items():
            try:
                text = _render_page(lines, body)
            except Exception as e:
                logger.warning("Structure render failed on %s page %d: %s", pdf_path.name, p, e)
                continue
            if text.strip():
                out[p] = text
        return out
    finally:
        doc.close()


def _collect_page_spans(page) -> list[dict]:
    """One dict per text object: text, effective size, bold, and bounds.

    Text objects are grouped by their underlying pdfium object address (the
    per-character wrappers are fresh instances but share the raw object);
    each carries the font family/weight, the font size x matrix scale (the
    rendered size — base sizes are frequently 1.0 with the matrix carrying
    the scale), and the (left, bottom, right, top) bounds. Multi-line
    objects are split so each line is its own span at the object's box.
    """
    textpage = page.get_textpage()
    n = textpage.count_chars()
    spans: dict = {}
    for i in range(n):
        obj = textpage.get_textobj(i)
        if obj is None:
            continue
        key = ctypes.cast(obj.raw, ctypes.c_void_p).value  # underlying object address
        if key in spans:
            continue
        try:
            text = obj.extract()
            font = obj.get_font()
            family = (font.get_family_name() if font else "") or ""
            base = (font.get_base_name() if font else "") or ""
            weight = font.get_weight() if font else 0
            size = obj.get_font_size()
            matrix = obj.get_matrix()
            scale = abs(matrix.a) if abs(matrix.a) > 0 else 1.0
            left, bottom, right, top = obj.get_bounds()
            spans[key] = {"text": text, "eff_size": size * scale,
                          # Bold from any signal: weight, resolved family, or the
                          # declared base name (hand-written PDFs resolve to a
                          # generic family — the base name is the only signal).
                          "bold": weight >= 600 or "bold" in family.lower()
                                  or "bold" in base.lower(),
                          "x0": left, "y0": bottom, "x1": right, "y1": top}
        except Exception:
            continue  # unreadable object — skip it, keep the rest
    # Split multi-line objects into one span per line (same box, approximated).
    out: list[dict] = []
    for span in spans.values():
        lines = [ln for ln in span["text"].split("\n") if ln.strip()]
        if len(lines) <= 1:
            out.append(span)
            continue
        for ln in lines:
            piece = dict(span)
            piece["text"] = ln
            out.append(piece)
    return out


def _document_body_size(spans_by_page: dict[int, list[dict]]) -> int:
    """Character-weighted modal effective size across all pages — the body size.

    Rounding to whole points keeps font-size noise (12.8 vs 13.0) out of the
    heading math; an empty document degrades to 0 (every line then reads as
    a heading — harmless, the caller demotes empty pages anyway).
    """
    counter: Counter = Counter()
    for spans in spans_by_page.values():
        for s in spans:
            text_len = len(s["text"].strip())
            if text_len:
                counter[round(s["eff_size"])] += text_len
    if not counter:
        return 0
    return counter.most_common(1)[0][0]


def _is_glyph_level(spans: list[dict]) -> bool:
    """True when a page's text layer is drawn per glyph, not per word.

    Glyph-level layers are OCR overlays that emit one text object per glyph
    (measured: 1,365 objects for 1,688 chars on Death Object page 81) and
    carry word ends as trailing space characters; word-level layers (born
    digital and well-behaved OCR) emit one object per word. The median
    stripped span length separates them: <= GLYPH_LEVEL_MAX_TOKEN means
    glyph-level. Drives the join mode in _join_spans.
    """
    lens = sorted(len(s["text"].strip()) for s in spans if s["text"].strip())
    if not lens:
        return False
    return lens[len(lens) // 2] <= GLYPH_LEVEL_MAX_TOKEN


def _line_space_threshold(gaps: list[float]) -> float | None:
    """Per-line word-boundary threshold (em-normalised), via gap clustering.

    A glyph-level line's gaps split into a tight cluster (kerning and tight
    justification, <= GLYPH_TIGHT_MAX_EM) and a wide cluster (word spacing).
    When both clusters hold at least two members, the threshold is the
    geometric mean of the jump between them. The low side of the split must
    sit inside the tight band, so one outlier (a column boundary at 85 em on
    Death Object page 81) can never seed the split and swallow the word
    spacing. None when no split is found — the caller falls back to
    GLYPH_DEFAULT_SPACE_EM.
    """
    vals = sorted(g for g in gaps if g > 0)
    if len(vals) < 4:
        return None
    best_ratio = 0.0
    best_i = -1
    # Split between vals[i-1] and vals[i]; i >= 2 keeps >= 2 members on the
    # low side, i <= len-2 keeps >= 2 on the high side.
    for i in range(2, len(vals) - 1):
        lo, hi = vals[i - 1], vals[i]
        if lo > GLYPH_TIGHT_MAX_EM:
            continue  # low side must be kerning/justification, not a wide gap
        if hi <= 2.0 * lo:
            continue  # not a real jump between clusters
        if hi / lo > best_ratio:
            best_ratio, best_i = hi / lo, i
    if best_i < 0:
        return None
    return (vals[best_i - 1] * vals[best_i]) ** 0.5


def _is_spaced_header(spans: list[dict], gaps: list[float],
                      threshold: float) -> bool:
    """True for a typographically tracked line: "H E A D I N G" -> "HEADING".

    Mostly single-character spans with EVERY gap above the space threshold and
    uniform (max <= 3x min) — the tracking is typographic (a spaced-out
    header), so the word is intact and must NOT be re-spaced per gap. A body
    line like "A tiny fraction" has tight within-word gaps (0), so min(gaps)
    < threshold rejects it and the gap join handles it. Requires >= 80%
    single characters and <= 40 joined characters; mixed-case letter-spaced
    body text falls through to the threshold join (dictionary assistance or
    OCR demotion is the follow-up, not this heuristic).
    """
    if len(spans) < 3 or len(gaps) < 2:
        return False
    single = sum(1 for s in spans if len(s["text"].strip()) <= 1)
    if single / len(spans) < 0.8:
        return False
    if sum(len(s["text"].strip()) for s in spans) > 40:
        return False
    if min(gaps) < threshold:
        return False  # a tight gap means body text, not uniform tracking
    return max(gaps) <= 3.0 * min(gaps)


def _join_spans(spans: list[dict], glyph_level: bool) -> str:
    """Join one line's x-sorted spans into text, gap-driven (roadmap 50).

    Measured calibration (Death Object page 81, 2026-12-29): word ends carry
    a wide gap (median 0.81 em) while within-word pairs are tight (median
    0.11 em) — a 7x separation — so the horizontal gap is authoritative and
    embedded trailing whitespace is normalised away (pdfium also attributes
    advance space to the preceding object, so the text signal alone over-
    spaces). The old " ".join(strip) re-spaced every glyph of a glyph-level
    layer ("A t i n y"); here a space is inserted at a word-boundary gap or
    at a deep overlap, and tight gaps (kerning) concatenate. Stacked
    duplicate copies — the same word drawn several times at offset positions
    ("Untitled - A Fleming": triple-strike layer, -2.5 to -10.4 em overlap,
    measured 2026-12-29) — overlap deeper than STACKED_OVERLAP_EM and are
    spaced (the pre-item-50 behaviour), not merged. Glyph level: per-line
    gap clustering (_line_space_threshold) with GLYPH_DEFAULT_SPACE_EM as
    the fallback; word level: WORD_SPACE_MIN_EM (TeX tight justification at
    0.147 em stays a space). Em proxy: the line's largest effective size.
    """
    spans = [s for s in spans if s["text"].strip()]
    if not spans:
        return ""
    texts = [s["text"].strip() for s in spans]
    em = max(s["eff_size"] for s in spans)
    gaps = [(b["x0"] - a["x1"]) / em if em > 0 else 0.0
            for a, b in itertools.pairwise(spans)]

    if glyph_level:
        threshold = _line_space_threshold(gaps)
        if threshold is None:
            threshold = GLYPH_DEFAULT_SPACE_EM
        if _is_spaced_header(spans, gaps, threshold):
            return "".join(texts)
    else:
        threshold = WORD_SPACE_MIN_EM

    out: list[str] = []
    for i, t in enumerate(texts):
        if i > 0:
            gap = gaps[i - 1]
            # A space at a word-boundary gap, or at a deep overlap (stacked
            # duplicate copies); a tight gap (kerning, shallow overlap) joins.
            if gap < STACKED_OVERLAP_EM or gap > threshold:
                out.append(" ")
        out.append(t)
    return "".join(out)


def _assemble_lines(spans: list[dict]) -> list[dict]:
    """Group spans into reading-order lines (top first), x-sorted within each.

    Two spans share a line when their vertical ranges overlap by at least
    half of the smaller one — robust against per-glyph baseline jitter
    (ascenders/descenders shift a glyph's box by a few points on one line).
    The line carries the largest effective size and any bold flag of its
    spans (the heading signal), and the gap-driven joined text (_join_spans,
    roadmap 50 — a space only at word-boundary gaps, glyph-level layers
    detected per page).
    """
    lines: list[dict] = []
    for s in sorted(spans, key=lambda s: -s["y0"]):  # top of the page first
        placed = False
        for line in lines:
            lo = max(s["y0"], line["y0"])
            hi = min(s["y1"], line["y1"])
            if hi > lo:
                smaller = min(s["y1"] - s["y0"], line["y1"] - line["y0"])
                if smaller > 0 and (hi - lo) / smaller >= 0.5:
                    line["spans"].append(s)
                    line["y0"] = min(line["y0"], s["y0"])
                    line["y1"] = max(line["y1"], s["y1"])
                    placed = True
                    break
        if not placed:
            lines.append({"y0": s["y0"], "y1": s["y1"], "spans": [s]})
    glyph_level = _is_glyph_level(spans)
    for line in lines:
        line["spans"].sort(key=lambda s: s["x0"])
        line["text"] = _join_spans(line["spans"], glyph_level)
        line["eff_size"] = max(s["eff_size"] for s in line["spans"])
        line["bold"] = any(s["bold"] for s in line["spans"])
    return lines


def _folio_stripped(text: str) -> str:
    """Strip decoration from both ends so folio numbers match (roadmap 49).

    "— 53 —", "[69]", "(69)", "· 53 ·" reduce to their numeric core for
    PAGE_NUMBER_RE; a decorated prose line keeps its words and does not
    match.
    """
    return text.strip().strip(FOLIO_DECOR)


def _boilerplate_fingerprint(text: str) -> str:
    """Normalised repetition key: letter-spacing collapsed, digits masked.

    Running headers vary in their trailing digits ("Chapter 4 ... 35" vs
    "... 36") and letter-spaced headers defeat exact matching; masking
    digit runs and collapsing letter-spaced tokens lets both fingerprint
    to the same line so the repetition check catches them (the
    MakeBookFromScans approach, roadmap 49). The normalisation only
    affects matching — removal still requires the short-or-in-band guard,
    so over-matching cannot delete prose.
    """
    norm = re.sub(r"\s+", " ", text.strip().lower())
    tokens = norm.split(" ")
    singles = sum(1 for t in tokens if len(t) == 1 and t.isalpha())
    if singles >= LETTERSPACED_MIN_SINGLES:
        merged: list[str] = []
        i = 0
        while i < len(tokens):
            tok = tokens[i]
            if len(tok) == 1 and tok.isalpha() and i + 1 < len(tokens):
                merged.append(tok + tokens[i + 1])  # join the spaced glyph
                i += 2
            else:
                merged.append(tok)
                i += 1
        norm = " ".join(merged)
    return re.sub(r"\d+", "#", norm)


def _strip_boilerplate(page_lines: dict[int, list[dict]],
                       heights: dict[int, float], body: int) -> None:
    """Remove page-number lines and repeated headers/footers, in place.

    Page numbers ("2", "Page 3 of 9", decorated folios "— 53 —", "[69]" —
    roadmap 49) go anywhere they appear. A line that repeats across >= 2
    pages is boilerplate when it is short (< MAX_LEN) or sits in the
    top/bottom band of its page — the band keeps legitimately repeated
    prose from being cut. Repetition is also keyed on the normalised
    fingerprint (_boilerplate_fingerprint), so running headers with
    varying digits and letter-spaced headers are caught — but a match
    only the fingerprint produces is removed only inside the band, so
    mid-page content whose digits carry meaning survives. A boilerplate
    line that is the page's first line at heading size is the chapter's
    title and is kept (Guiprep: blind removal loses body text);
    running-header copies at body size are still removed.
    """
    # Pass 1: page-number-only lines (decoration stripped first).
    for lines in page_lines.values():
        lines[:] = [ln for ln in lines
                    if not PAGE_NUMBER_RE.match(_folio_stripped(ln["text"]))]
    # Pass 2: lines repeated across pages, keyed on the exact normalised
    # text and on the normalised fingerprint (_boilerplate_fingerprint).
    # An exact repeat is removed when short or banded (the pre-49 rule);
    # a match that only the fingerprint produces (varying digits,
    # letter-spacing) is removed only inside the band — mid-page content
    # whose digits carry meaning ("Age at impact: 33 years old", a
    # bibliography year) survives.
    seen_exact: dict[str, set] = {}
    seen_fp: dict[str, set] = {}
    banded_exact: dict[str, bool] = {}
    for pno, lines in page_lines.items():
        height = max(heights.get(pno, 0.0), 1.0)
        for line in lines:
            norm = re.sub(r"\s+", " ", line["text"].strip().lower())
            if not norm:
                continue
            fp = _boilerplate_fingerprint(line["text"])
            seen_exact.setdefault(norm, set()).add(pno)
            seen_fp.setdefault(fp, set()).add(pno)
            in_band = line["y0"] / height <= BOILERPLATE_BAND or \
                (height - line["y1"]) / height <= BOILERPLATE_BAND
            banded_exact[norm] = banded_exact.get(norm, False) or in_band
    repeat_exact = {n for n, pgs in seen_exact.items() if len(pgs) >= 2}
    repeat_fp = {f for f, pgs in seen_fp.items() if len(pgs) >= 2}
    for pno, lines in page_lines.items():
        height = max(heights.get(pno, 0.0), 1.0)
        kept: list[dict] = []
        for idx, ln in enumerate(lines):
            norm = re.sub(r"\s+", " ", ln["text"].strip().lower())
            fp = _boilerplate_fingerprint(ln["text"])
            short = len(ln["text"]) <= BOILERPLATE_MAX_LEN
            exact_hit = norm in repeat_exact and (short or banded_exact[norm])
            # Masked/collapsed matches judge the line's own position — a
            # banded footer year must not band a mid-page bibliography line
            # that shares the fingerprint.
            line_banded = ln["y0"] / height <= BOILERPLATE_BAND or \
                (height - ln["y1"]) / height <= BOILERPLATE_BAND
            masked_hit = fp in repeat_fp and fp != norm and line_banded
            if exact_hit or masked_hit:
                # Boilerplate candidate — drop it, unless chapter-title
                # preservation applies (the page's first line at heading
                # size is the chapter's title; Guiprep: blind removal
                # loses body text).
                if idx == 0 and body and \
                        ln["eff_size"] >= body + HEADING_H2_DELTA:
                    kept.append(ln)
            else:
                kept.append(ln)
        lines[:] = kept


def _heading_level(line: dict, body: int) -> int | None:
    """1/2/3 when the line reads as a heading at/above the body size, else None."""
    eff = line["eff_size"]
    if eff >= body + HEADING_H1_DELTA:
        return 1
    if eff >= body + HEADING_H2_DELTA:
        return 2
    if line["bold"] and eff >= body + BOLD_DELTA:
        return 3
    if eff >= body + HEADING_H3_DELTA:
        return 3
    return None


def _list_marker(text: str) -> str | None:
    """The line-start list marker ("1.", "A.", "•", bare "2") when the line is a list item."""
    for rx in (_LIST_NUMBER_RE, _LIST_LETTER_RE, _LIST_BULLET_RE, _LIST_BARE_RE):
        m = rx.match(text)
        if m:
            return m.group(1)
    return None


def _is_table_line(line: dict) -> bool:
    """True when the line reads as a table row: >= MIN_CELLS short cells."""
    cells = [s for s in line["spans"] if s["text"].strip()]
    if len(cells) < TABLE_MIN_CELLS:
        return False
    return all(len(s["text"].strip()) <= TABLE_MAX_CELL_LEN for s in cells)


def _columns_consistent(rows: list[dict]) -> bool:
    """True when every row's column x-starts agree with the first row's (tol)."""
    base = [s["x0"] for s in rows[0]["spans"] if s["text"].strip()]
    for line in rows[1:]:
        xs = [s["x0"] for s in line["spans"] if s["text"].strip()]
        if len(xs) != len(base):
            return False
        if any(abs(a - b) > TABLE_COL_TOL for a, b in zip(xs, base, strict=True)):
            return False
    return True


def _table_row_groups(lines: list[dict]) -> list[list[int]]:
    """Index groups of consecutive table-like lines that form a consistent grid.

    A single table-like line is a nav row, not a table — MIN_ROWS consecutive
    lines with agreeing column x-starts are required (EcoFlow's link row is
    the false positive this guards against).
    """
    groups: list[list[int]] = []
    run: list[int] = []
    for idx, line in enumerate(lines):
        if _is_table_line(line):
            run.append(idx)
        else:
            if len(run) >= TABLE_MIN_ROWS:
                groups.append(run)
            run = []
    if len(run) >= TABLE_MIN_ROWS:
        groups.append(run)
    return [g for g in groups if _columns_consistent([lines[i] for i in g])]


def _render_table(rows: list[dict]) -> str:
    """Render one table group as a Markdown pipe table (first row = header)."""
    def cells(line: dict) -> list[str]:
        """One line's cell texts, pipe-escaped."""
        return [re.sub(r"\s+", " ", s["text"].strip()).replace("|", "\\|")
                for s in line["spans"] if s["text"].strip()]

    header = cells(rows[0])
    lines = ["| " + " | ".join(header) + " |",
             "|" + "|".join([" --- "] * len(header)) + "|"]
    for row in rows[1:]:
        lines.append("| " + " | ".join(cells(row)) + " |")
    return "\n".join(lines)


def _render_page(lines: list[dict], body: int) -> str:
    """Render one page's assembled lines as Markdown (headings/lists/tables/paras)."""
    lines = sorted(lines, key=lambda ln: -ln["y0"])  # reading order: top first
    groups = _table_row_groups(lines)
    group_start = {g[0]: g for g in groups}
    in_group: set[int] = {i for g in groups for i in g}

    blocks: list[str] = []
    para: list[str] = []
    para_prev_y: float | None = None

    def flush() -> None:
        """Close the current paragraph into a block."""
        nonlocal para, para_prev_y
        if para:
            blocks.append(" ".join(para))
            para = []
        para_prev_y = None

    for idx, line in enumerate(lines):
        text = line["text"].strip()
        if not text:
            continue
        if idx in in_group and idx not in group_start:
            continue  # rendered with its table group
        if idx in group_start:
            flush()
            blocks.append(_render_table([lines[i] for i in group_start[idx]]))
            continue
        level = _heading_level(line, body)
        marker = _list_marker(text)
        if marker is not None and (level is None or level == 3):
            # List interpretation wins at the weakest heading tier (a bold
            # body-size "3. Care …" is a list item, not an H3); clear size
            # tiers (H1/H2) keep heading semantics ("1. Introduction" as a
            # chapter title stays a heading).
            flush()
            blocks.append(f"{marker} {text[len(marker):].strip()}")
            continue
        if level is not None:
            flush()
            blocks.append("#" * level + " " + text)
            continue
        # Plain line — join wrapped lines into one paragraph by proximity.
        if para and para_prev_y is not None:
            if (para_prev_y - line["y0"]) > PARAGRAPH_GAP_FACTOR * max(body, 1):
                flush()
        para.append(text)
        para_prev_y = line["y0"]
    flush()
    return "\n\n".join(blocks) + ("\n" if blocks else "")
