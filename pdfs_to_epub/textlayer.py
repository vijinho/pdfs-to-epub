"""Born-digital fast path — per-page text-layer detection and extraction (item 18).

Purpose:
    Digital-native PDFs carry an embedded text layer; OCRing them pays full
    inference cost for text that is already exact. This module probes each
    page with pypdfium2 and decides — per page, so hybrid PDFs are supported —
    whether to use the text layer or fall back to OCR.

Inputs:
    ``probe_pages(pdf_path)`` -> per-page char counts, image coverage, and a
    text-invisibility flag, or None when pypdfium2 is unavailable (the
    optional ``metadata`` extra) or the document cannot be opened — callers
    fall back to full OCR.
    ``classify_page(chars, coverage, text_invisible)`` -> "text" or "ocr" for
    one page.
    ``extract_text(pdf_path, pages)`` -> {page: text} for the given
    1-indexed pages (pages that fail extraction are omitted).

Outputs:
    Plain dicts only; no pipeline state. structure.py (roadmap 34) is the
    consumer — extract_structured adds headings/lists/tables on top of these
    probes and falls back to extract_text per page; surya_worker calls
    extract_structured for its text-layer pages and records the chosen mode
    per page in quality.json.

Pipeline position:
    Sits in front of the OCR stage. It never raises: every failure mode
    returns an empty/None result so the caller degrades to full OCR.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from .pdfium import pdfium_lock

logger = logging.getLogger(__name__)

# A page with at least this many extracted characters is treated as carrying a
# usable text layer. Below it the page is likely a scan or an image page, where
# the (absent or partial) text layer is not worth trusting over OCR.
MIN_CHARS_PER_PAGE = 200

# Image coverage above this fraction of the page area (sum of image-object
# bounds areas / page area) marks the page image-dominated — a full-page
# background or a re-OCR'd scan makes the text layer unreliable even when it
# is present. Pages at or below the threshold with enough characters win.
MAX_IMAGE_COVERAGE = 0.75

# pdfium text render mode 3 = invisible text (FPDF_TEXTRENDERMODE_INVISIBLE).
# This is the signature of an OCR text layer stamped over a scan: the engine
# writes the recognized text as invisible glyphs so the scan image shows
# through (born-digital text paints instead — render mode 0 fill / 1 stroke).
# A page whose text layer is predominantly invisible is a scan carrying a
# machine-generated layer, so it is demoted to OCR rather than trusted.
INVISIBLE_TEXT_RENDER_MODE = 3

# Cap on the number of characters sampled per page when reading render modes.
# OCR overlays are uniform, so any spread sample detects them; the cap bounds
# the probe cost on large pages.
INVISIBLE_SAMPLE_CAP = 64

# Majority share of sampled characters that must render invisibly before the
# page is treated as carrying an invisible (OCR-overlay) text layer. The
# majority rule keeps born-digital pages with a few hidden glyphs as "text".
INVISIBLE_MAJORITY = 0.5


def classify_page(chars: int, image_coverage: float, text_invisible: bool = False) -> str:
    """Decide one page's source: "text" (embedded layer) or "ocr".

    A page uses the text layer only when its text layer is visible (not an
    invisible OCR overlay), it carries at least MIN_CHARS_PER_PAGE characters,
    AND its image coverage stays at or below MAX_IMAGE_COVERAGE; everything
    else goes to OCR. An invisible text layer (render mode 3) is the signature
    of a machine-generated layer stamped over a scan, so it is never trusted
    as born-digital regardless of character count (roadmap item 44 / B44).
    """
    if text_invisible:
        return "ocr"  # OCR overlay over a scan — re-OCR rather than trust the layer
    if chars >= MIN_CHARS_PER_PAGE and image_coverage <= MAX_IMAGE_COVERAGE:
        return "text"
    return "ocr"


def _textpage_invisible(textpage: Any) -> bool:
    """Whether a text page's layer is drawn invisibly (an OCR overlay).

    Samples up to INVISIBLE_SAMPLE_CAP characters — evenly spread so a
    position-dependent overlay is still caught — and reads each character's
    text-object render mode via pdfium. Returns True when a majority of the
    sampled characters render invisibly (render mode 3); born-digital text
    paints (mode 0 fill / 1 stroke). ``textpage`` None (no extractable text)
    and any failure mean "not detected as invisible", so the caller keeps the
    existing decision.
    """
    if textpage is None:
        return False
    try:
        from pypdfium2.raw import FPDFTextObj_GetTextRenderMode

        n = textpage.count_chars()
        if n == 0:
            return False
        cap = min(n, INVISIBLE_SAMPLE_CAP)
        step = max(n // cap, 1)
        invisible = 0
        checked = 0
        for i in range(0, n, step):
            if checked >= cap:
                break
            obj = textpage.get_textobj(i)
            if obj is None:
                continue
            checked += 1
            if FPDFTextObj_GetTextRenderMode(obj.raw) == INVISIBLE_TEXT_RENDER_MODE:
                invisible += 1
        return checked > 0 and invisible / checked > INVISIBLE_MAJORITY
    except Exception:
        logger.debug("render-mode probe failed on a page", exc_info=True)
        return False


def probe_pages(pdf_path: Path) -> list[dict[str, Any]] | None:
    """Per-page char count, image coverage, and text-invisibility for one PDF.

    Returns a list of {"page": n, "chars": int, "image_coverage": float,
    "text_invisible": bool} dicts (1-indexed pages, document order), or None
    when pypdfium2 is unavailable or the document cannot be opened — callers
    fall back to OCR. Image coverage is the sum of image-object bounds areas
    divided by the page area (PDF points), clamped per object. text_invisible
    marks a page whose text layer is drawn invisibly (an OCR overlay over a
    scan) — the provenance signal that keeps machine-generated layers from
    masquerading as born-digital (roadmap item 44 / B44).
    """
    try:
        import pypdfium2 as pdfium  # optional dependency — the `metadata` extra
        from pypdfium2.raw import FPDF_PAGEOBJ_IMAGE
    except ImportError:
        logger.debug("pypdfium2 unavailable — born-digital probe skipped")
        return None

    pdf_path = Path(pdf_path)
    # B116: PDFium is not thread-safe — the whole session (open → iterate →
    # close) runs under the module-level lock: concurrent worker threads
    # inside PDFium (a probe racing an inline handoff's cover render) ended
    # in a heap abort.
    with pdfium_lock():
        try:
            doc = pdfium.PdfDocument(str(pdf_path))
        except Exception as e:
            logger.warning("Born-digital probe: could not open %s: %s", pdf_path.name, e)
            return None

        stats: list[dict[str, Any]] = []
        try:
            for i in range(len(doc)):
                page = doc[i]
                w, h = page.get_size()
                page_area = max(float(w) * float(h), 1.0)  # guard degenerate pages
                # Text layer: extraction failure counts as zero characters. The
                # textpage handle is reused for the render-mode (provenance) check
                # below — get_textpage() builds a fresh handle per call.
                textpage = None
                try:
                    textpage = page.get_textpage()
                    chars = len(textpage.get_text_range())
                except Exception:
                    chars = 0
                # Image coverage: sum of image-object bounds areas / page area.
                image_area = 0.0
                try:
                    for obj in page.get_objects(filter=[FPDF_PAGEOBJ_IMAGE]):
                        try:
                            left, bottom, right, top = obj.get_bounds()
                        except Exception:
                            continue  # unreadable bounds — ignore this object
                        image_area += max(right - left, 0.0) * max(top - bottom, 0.0)
                except Exception:
                    # Object iteration failure: keep whatever coverage was summed.
                    logger.debug("image probe failed on page %d", i + 1, exc_info=True)
                # Provenance: an invisible text layer marks an OCR overlay over a
                # scan (roadmap item 44 / B44) — recorded so classify_page can demote.
                stats.append({
                    "page": i + 1,
                    "chars": chars,
                    "image_coverage": round(image_area / page_area, 4),
                    "text_invisible": _textpage_invisible(textpage),
                })
        finally:
            doc.close()
    return stats


def extract_text(pdf_path: Path, pages: list[int]) -> dict[int, str]:
    """Extract the embedded text layer for the given 1-indexed pages.

    Returns {page: text}; pages whose extraction fails or yields no text are
    omitted, so callers can demote them to OCR. Returns {} when pypdfium2 is
    unavailable or the document cannot be opened — never raises.
    """
    try:
        import pypdfium2 as pdfium  # optional dependency — same lazy pattern
    except ImportError:
        return {}

    pdf_path = Path(pdf_path)
    # B116: the whole PDFium session runs under the module-level lock (same
    # race shape as the probe — two threads inside PDFium aborted the heap).
    with pdfium_lock():
        try:
            doc = pdfium.PdfDocument(str(pdf_path))
        except Exception as e:
            logger.warning("Text extraction: could not open %s: %s", pdf_path.name, e)
            return {}

        out: dict[int, str] = {}
        try:
            for p in pages:
                try:
                    text = doc[p - 1].get_textpage().get_text_range().strip()
                except Exception as e:
                    logger.warning("Text extraction failed on %s page %d: %s", pdf_path.name, p, e)
                    continue
                if text:
                    out[p] = text
        finally:
            doc.close()
    return out