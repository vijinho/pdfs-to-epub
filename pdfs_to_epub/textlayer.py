"""Born-digital fast path — per-page text-layer detection and extraction (item 18).

Purpose:
    Digital-native PDFs carry an embedded text layer; OCRing them pays full
    inference cost for text that is already exact. This module probes each
    page with pypdfium2 and decides — per page, so hybrid PDFs are supported —
    whether to use the text layer or fall back to OCR.

Inputs:
    ``probe_pages(pdf_path)`` -> per-page char counts and image coverage, or
    None when pypdfium2 is unavailable (the optional ``metadata`` extra) or
    the document cannot be opened — callers fall back to full OCR.
    ``classify_page(chars, coverage)`` -> "text" or "ocr" for one page.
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


def classify_page(chars: int, image_coverage: float) -> str:
    """Decide one page's source: "text" (embedded layer) or "ocr".

    A page uses the text layer only when it carries at least
    MIN_CHARS_PER_PAGE characters AND its image coverage stays at or below
    MAX_IMAGE_COVERAGE; everything else goes to OCR.
    """
    if chars >= MIN_CHARS_PER_PAGE and image_coverage <= MAX_IMAGE_COVERAGE:
        return "text"
    return "ocr"


def probe_pages(pdf_path: Path) -> list[dict] | None:
    """Per-page char count and image coverage for one PDF.

    Returns a list of {"page": n, "chars": int, "image_coverage": float}
    dicts (1-indexed pages, document order), or None when pypdfium2 is
    unavailable or the document cannot be opened — callers fall back to OCR.
    Image coverage is the sum of image-object bounds areas divided by the
    page area (PDF points), clamped per object.
    """
    try:
        import pypdfium2 as pdfium  # optional dependency — the `metadata` extra
        from pypdfium2.raw import FPDF_PAGEOBJ_IMAGE
    except ImportError:
        logger.debug("pypdfium2 unavailable — born-digital probe skipped")
        return None

    pdf_path = Path(pdf_path)
    try:
        doc = pdfium.PdfDocument(str(pdf_path))
    except Exception as e:
        logger.warning("Born-digital probe: could not open %s: %s", pdf_path.name, e)
        return None

    stats: list[dict] = []
    try:
        for i in range(len(doc)):
            page = doc[i]
            w, h = page.get_size()
            page_area = max(float(w) * float(h), 1.0)  # guard degenerate pages
            # Text layer: extraction failure counts as zero characters.
            try:
                chars = len(page.get_textpage().get_text_range())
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
            stats.append({
                "page": i + 1,
                "chars": chars,
                "image_coverage": round(image_area / page_area, 4),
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