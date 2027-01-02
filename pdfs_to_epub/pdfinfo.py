"""Document-level PDF facts probed through pypdfium2.

Purpose:
    The shared "open one PDF, read a document fact" primitive. Today that
    is the page count, which three sites need: surya_worker's OCR-timeout
    budget, benchlog's history row, and the CLI's --pages range validation
    (cohesion pass step 19 / A11 — one owner for the duplicated open
    idiom). Callers keep their own policies — range clamping, abort-vs-
    continue, fallbacks — and the probe never raises.

Outputs:
    pdf_page_count -> int page count, or None when pypdfium2 is unavailable
                     (optional dependency) or the document cannot be opened.

Pipeline position:
    Used before OCR (timeout budget), during benchmarking (history row), and
    at CLI argument validation (range check). No pipeline state.

Usage:
    >>> from pdfs_to_epub.pdfinfo import pdf_page_count
    >>> n = pdf_page_count(Path("book.pdf"))  # int or None, never raises
"""

import logging
from pathlib import Path

from .pdfium import pdfium_lock

logger = logging.getLogger(__name__)


def pdf_page_count(pdf_path: Path) -> int | None:
    """Total page count of one PDF; None when it cannot be opened.

    Best-effort probe: pypdfium2 is an optional dependency — an absent
    library or an unreadable document returns None, never raises. Each
    caller decides its own fallback (OCR-timeout floor, omitted page_count
    in a benchmark row, skipped range validation).
    """
    try:
        import pypdfium2 as pdfium  # optional dependency — degrade to None
        # B116: PDFium is not thread-safe — the probe runs under the
        # module-level lock (concurrent worker threads aborted the heap).
        with pdfium_lock():
            with pdfium.PdfDocument(str(pdf_path)) as doc:
                return len(doc)
    except Exception:
        logger.debug("page-count probe failed for %s", pdf_path, exc_info=True)
        return None