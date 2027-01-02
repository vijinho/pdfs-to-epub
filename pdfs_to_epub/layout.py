"""Layout-aware structure pass over OCR'd pages (roadmap 35).

Purpose:
    The opt-in structure pass the roadmap item calls for: OCR'd pages get a
    structure pass while surya remains the text source of truth — the
    "OCR is ground truth, the model is structure" split. The 2026-12-28
    evaluation (roadmap item 35) found surya's own OCR output already
    carries the structure: block labels (PageHeader/PageFooter/SectionHeader/
    TableOfContents/ListGroup/Table/Caption) and heading levels inside the
    block HTML (<h1>..<h5>) — richer than the evaluated Docling pipeline,
    whose standard path emits flat section headers and no header/footer
    labels. The layout pass therefore uses surya's labels and levels as the
    primary structure source (zero new dependencies) and Docling as an
    optional refinement layer — footnote/equation/code region detection —
    behind the optional ``layout`` extra (Docling is MIT), the same
    optional-extra pattern as item 34's ``structure`` extra.

Pipeline position:
    surya_worker.run_surya_single(layout=True) renders each OCR page through
    render_page (with refinement roles when the annotation layer produced
    them) instead of _page_markdown, and records what the pass did in
    quality.json under "layout". Born-digital pages are untouched — item 34's
    structure path covers them. The pass is best-effort: an absent or failed
    annotation layer never blocks the conversion (the surya-structure core
    still runs).

Usage:
    >>> from pdfs_to_epub.layout import render_page  # noqa: F401
"""

from __future__ import annotations

import json
import logging
import os
import re
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from .inbox import content_fingerprint  # shared content identity (item 38)
from .json_utils import atomic_replace  # shared tmp+rename write mechanics (cohesion pass)
from .pdfium import pdfium_lock
from .structure import PAGE_NUMBER_RE  # shared page-number rule (item 34)

logger = logging.getLogger(__name__)

# Blocks whose text is boilerplate on a scan — stripped when the layout pass
# runs (the accuracy-outranks-speed constraint: rubbish defeats EPUB
# coherence). surya labels them; Docling's standard path does not.
_BOILERPLATE_LABELS = {"pageheader", "pagefooter"}

# Heading levels come from the block HTML (<h1>..<h5>); a section header
# without a level lands at H2 (the same tier Docling's export uses).
_HEADING_RE = re.compile(r"<h([1-6])>", re.IGNORECASE)
_DEFAULT_HEADING_LEVEL = 2

# List items: surya wraps them in <ol>/<ul> with <li> per item.
_LIST_ITEM_RE = re.compile(r"<li[^>]*>(.*?)</li>", re.IGNORECASE | re.DOTALL)
_TAG_RE_LOCAL = re.compile(r"<[^>]+>")

# Docling roles the refinement layer promotes (the rest surya already
# labels well: section headers, tables, TOC, lists, captions).
_REFINE_ROLES = {"footnote", "code", "formula"}

# Cache file name inside the output directory (document-level, one per PDF).
_CACHE_NAME = ".layout.json"


def render_page(page: dict[str, Any], images: dict[tuple[int, int], str] | None = None,
                roles: dict[int, str] | None = None) -> tuple[str, dict[str, int]]:
    """Render one surya results page with its own structure (layout pass).

    Returns ``(markdown, stats)``. Differences from the base rendering
    (surya_worker._page_markdown): pageheader/pagefooter blocks and
    page-number-only lines are stripped as boilerplate; heading levels are
    taken from the block HTML (<hN>) instead of flattened to H1; ListGroup
    blocks render as Markdown list items; tables, TOC and equations keep the
    base pass-through (pandoc renders the HTML); captions stay text. Image
    blocks follow the base embed rules verbatim.

    ``roles`` (from refine_roles) promotes footnote/code/formula blocks:
    footnotes become inline ``[^fnN]`` references with ``[^fnN]: text``
    definitions appended per page, code blocks become fenced code blocks,
    formula blocks keep their text (counted only). Stats count each category
    for the quality.json "layout" summary.
    """
    from .surya_worker import _IMAGE_LABELS, _clean_block_html  # lazy — avoids the import cycle

    pno = page.get("page", 0)
    roles = roles or {}
    blocks = sorted(page.get("blocks", []), key=lambda b: b.get("reading_order", 0))
    img_idx = -1  # running index over rendered image blocks this page
    out_parts: list[str] = []
    footnotes: list[str] = []
    stats = {"stripped_boilerplate": 0, "headings": 0, "lists": 0,
             "tables": 0, "captions": 0, "footnotes": 0, "code": 0, "formula": 0}
    fn_idx = 0

    for idx, b in enumerate(blocks):
        label = (b.get("label") or "").lower()

        # Image blocks first, exactly as the base path handles them (B40):
        # surya marks image blocks "skipped" by design (skipped as OCR
        # targets, not dropped) — so the skipped guard must not catch them;
        # errored blocks never render, and the images-map index stays
        # aligned. A role never applies here (B36: refine_roles skips image
        # labels), so no role branch precedes the embed.
        if label in _IMAGE_LABELS:
            if b.get("error"):
                continue
            img_idx += 1
            if images is None:
                continue
            rel = images.get((pno, img_idx))
            if rel:
                out_parts.append(f"![page {pno} image]({rel})")
            continue

        # Non-image blocks: skipped/errored never appear (B37) — the guard
        # precedes the role branches so a role can't resurrect them.
        if b.get("skipped") or b.get("error"):
            continue

        role = roles.get(idx)

        if role == "footnote":
            html = (b.get("html") or "").strip()
            text = _clean_block_html(html) if html else ""
            if text:
                fn_idx += 1
                # Page-prefixed names (B38): pages are joined into one document
                # before pandoc — bare per-page numbering collides and the wrong
                # page's footnote text would show.
                out_parts.append(f"[^p{pno}fn{fn_idx}]")
                footnotes.append(f"[^p{pno}fn{fn_idx}]: {text}")
                stats["footnotes"] += 1
            continue

        if role == "code":
            html = (b.get("html") or "").strip()
            text = _TAG_RE_LOCAL.sub("", html).strip() if html else ""
            if text:
                out_parts.append("```\n" + text + "\n```")
                stats["code"] += 1
            continue

        if role == "formula":
            stats["formula"] += 1  # text kept via the base rendering below

        html = (b.get("html") or "").strip()
        if not html:
            continue

        if label in _BOILERPLATE_LABELS:
            stats["stripped_boilerplate"] += 1
            continue

        if label in ("table", "tableofcontents", "equation"):
            out_parts.append(html)  # pandoc renders the HTML (base behaviour)
            if label == "table":
                stats["tables"] += 1
            continue

        text = _clean_block_html(html)
        if not text:
            continue

        if PAGE_NUMBER_RE.match(text.strip()):
            stats["stripped_boilerplate"] += 1
            continue

        if label in ("sectionheader", "header"):
            m = _HEADING_RE.search(html)
            level = int(m.group(1)) if m else _DEFAULT_HEADING_LEVEL
            out_parts.append("#" * level + " " + text)
            stats["headings"] += 1
            continue

        if label == "listgroup":
            items = _LIST_ITEM_RE.findall(html)
            if items:
                rendered = [t for t in (_TAG_RE_LOCAL.sub("", i).strip() for i in items) if t]
                if rendered:
                    out_parts.append("\n".join(rendered))
                    stats["lists"] += 1
                    continue
            # No <li> markup — fall through to plain text (base behaviour).

        if label == "caption":
            stats["captions"] += 1
        out_parts.append(text)

    out_parts.extend(footnotes)
    return "\n\n".join(out_parts), stats


def page_heights_pt(pdf_path: Path) -> dict[int, float]:
    """1-indexed page heights in PDF points (lazy pypdfium2 — runtime dep).

    The surya blocks carry image-pixel bboxes at the OCR DPI; converting
    them to the points space Docling's prov bboxes use needs the page
    height. A missing/failed probe yields {} — the refinement layer then
    skips silently (best-effort).
    """
    try:
        import pypdfium2 as pdfium
    except ImportError:
        return {}
    # B116: PDFium is not thread-safe — the whole session (open → iterate →
    # close) runs under the module-level lock; concurrent worker threads
    # inside PDFium ended in a heap abort.
    with pdfium_lock():
        try:
            doc = pdfium.PdfDocument(str(pdf_path))
        except Exception:
            return {}
        try:
            return {i + 1: float(doc[i].get_height()) for i in range(len(doc))}
        finally:
            doc.close()


def _docling_annotations(pdf_path: Path, pages: list[int]) -> list[dict[str, Any]] | None:
    """Default layout_fn: Docling's standard PDF pipeline (MIT, optional).

    Structure only — ``do_ocr=False`` (surya is the text source of truth;
    Docling's own OCR would duplicate it). The whole document is converted
    and filtered to the requested pages (Docling keeps original page
    numbers). Returns None when Docling is absent or the conversion fails —
    the caller degrades to the surya-structure core. C-level parser output
    is silenced at fd level (the item-34 pattern).
    """
    try:
        from docling.datamodel.pipeline_options import PdfPipelineOptions
        from docling.document_converter import DocumentConverter, PdfFormatOption
        from docling.pipeline.standard_pdf_pipeline import StandardPdfPipeline
    except ImportError:
        return None
    try:
        opts = PdfPipelineOptions()
        opts.do_ocr = False
        conv = DocumentConverter(
            format_options={"pdf": PdfFormatOption(pipeline_cls=StandardPdfPipeline,
                                                  pipeline_options=opts)}
        )
        saved = (os.dup(1), os.dup(2))
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, 1)
        os.dup2(devnull, 2)
        try:
            result = conv.convert(str(pdf_path))
        finally:
            os.dup2(saved[0], 1)
            os.dup2(saved[1], 2)
            os.close(devnull)
            os.close(saved[0])
            os.close(saved[1])
    except Exception as e:
        logger.warning("Docling layout pass failed for %s: %s", pdf_path.name, e)
        return None

    wanted = set(pages)
    out: list[dict[str, Any]] = []
    try:
        for item, _ in result.document.iterate_items():
            prov = getattr(item, "prov", None)
            if not prov:
                continue
            # The page number lives on the provenance entry, not the item.
            page_no = int(getattr(prov[0], "page_no", 0) or 0)
            if page_no not in wanted:
                continue
            bbox = prov[0].bbox  # BoundingBox(l, t, r, b), BOTTOMLEFT origin
            label = str(getattr(item, "label", "") or "")
            out.append({"page": page_no, "label": label,
                        "bbox": [float(bbox.l), float(bbox.b), float(bbox.r), float(bbox.t)]})
    except Exception as e:
        logger.warning("Docling iteration failed for %s: %s", pdf_path.name, e)
        return out or None
    return out or None


def annotate_pages(pdf_path: Path, ocr_pages: list[int], cache_dir: Path | None = None,
                   layout_fn: Callable[[Path, list[int]], list[dict[str, Any]] | None] | None = None) -> dict[int, list[dict[str, Any]]] | None:
    """Docling layout annotations for the OCR'd pages (refinement layer).

    Returns ``{page: [{label, bbox(l,b,r,t)}]}`` or None when the layer is
    unavailable/fails. ``layout_fn`` is the injection seam (tests pass a
    fake; the default runs Docling). Predictions cache in
    ``<cache_dir>/.layout.json`` keyed by the document fingerprint (size +
    sha256 identity, item-38 pattern; mtime recorded as an aid) — a cached
    hit skips Docling entirely; a fingerprint mismatch recomputes and
    rewrites atomically.
    """
    pages = sorted(p for p in ocr_pages if p)
    if not pages:
        return None

    cache_path = (cache_dir / _CACHE_NAME) if cache_dir else None
    if cache_path is not None:
        cached = _load_cache(cache_path, pdf_path)
        if cached is not None:
            # Filter to the requested pages (B39): the cache is document-level
            # and may hold pages outside this run's set (a --pages subset over
            # unchanged content). The contract is {page: items} for the
            # requested pages.
            filtered = {p: cached[p] for p in pages if p in cached}
            logger.debug("Layout annotations for %s loaded from cache", pdf_path.name)
            return filtered or None

    fn = layout_fn if layout_fn is not None else _docling_annotations
    items = fn(pdf_path, pages)
    if items is None:
        return None

    by_page: dict[int, list[dict[str, Any]]] = {}
    for item in items:
        by_page.setdefault(int(item["page"]), []).append(item)
    by_page = {p: by_page[p] for p in pages if p in by_page}

    if cache_path is not None and by_page:
        _save_cache(cache_path, pdf_path, by_page)
    return by_page or None


def _load_cache(cache_path: Path, pdf_path: Path) -> dict[int, list[dict[str, Any]]] | None:
    """Cached annotations when the fingerprint matches, else None."""
    try:
        data = json.loads(cache_path.read_text(encoding="utf-8"))
    except Exception:
        return None
    fp = data.get("fingerprint") or {}
    now = content_fingerprint(pdf_path)
    # Content identity is size + sha256 (item-38 pattern); mtime is an aid.
    if fp.get("size") != now["size"] or fp.get("sha256") != now["sha256"]:
        return None
    pages = data.get("pages") or {}
    return {int(k): v for k, v in pages.items()} or None


def _save_cache(cache_path: Path, pdf_path: Path, by_page: dict[int, list[dict[str, Any]]]) -> None:
    """Write the cache atomically (temp + rename — the quarantine pattern).

    Delegates the tmp+rename mechanics to json_utils.atomic_replace; this site
    keeps its with_suffix(".tmp") convention and its log-and-cleanup error
    policy (the helper unlinks the failed tmp before re-raising).
    """
    payload = {"fingerprint": content_fingerprint(pdf_path),
               "pages": {str(p): items for p, items in sorted(by_page.items())}}
    try:
        atomic_replace(cache_path.with_suffix(".tmp"), cache_path, json.dumps(payload),
                       unlink_tmp_on_error=True)
    except Exception as e:
        logger.debug("Layout cache write failed for %s: %s", pdf_path.name, e)


def refine_roles(page: dict[str, Any], page_items: list[dict[str, Any]] | None,
                 page_height_pts: float | None, dpi: int) -> dict[int, str] | None:
    """Map surya block indexes to refinement roles via Docling regions.

    Returns ``{block index: role}`` (positions follow the reading-order sort
    render_page applies). Surya bboxes are image pixels (top-left origin) at
    the OCR DPI; each pixel coordinate converts to points first (``px * 72 /
    dpi``), then y is flipped against the page height (``b = H - y1_px *
    scale``, ``t = H - y0_px * scale`` — bottom-left origin, the Docling/pypdfium2
    convention; verified empirically on the A-9050 sample against content-
    matched boxes). A block takes a region role when its centre lands inside
    the region (best match wins — robust against OCR bbox jitter); only
    footnote/code/formula are promoted, the rest surya already labels.
    None when the inputs are unusable (the caller renders without roles).
    """
    if not page_items or not page_height_pts or dpi <= 0:
        return None
    scale = 72.0 / dpi
    H = page_height_pts

    def to_points(bbox: Sequence[float]) -> tuple[float, float, float, float]:  # surya [x0, y0, x1, y1] px top-left -> (l, b, r, t) pts
        # Scale each pixel coordinate first, then flip y against the page
        # height (H is in points; y0/y1 are pixels — verified empirically on
        # the A-9050 sample: content-matched surya/docling boxes agree within
        # inter-engine jitter).
        x0, y0, x1, y1 = bbox
        return (x0 * scale, H - y1 * scale, x1 * scale, H - y0 * scale)

    regions = []
    for item in page_items:
        role = (item.get("label") or "").lower().replace("_", "")
        bbox = item.get("bbox")
        if role in _REFINE_ROLES and bbox and len(bbox) == 4:
            regions.append((role, (float(bbox[0]), float(bbox[1]),
                                   float(bbox[2]), float(bbox[3]))))
    if not regions:
        return None

    roles: dict[int, str] = {}
    blocks = sorted(page.get("blocks", []), key=lambda b: b.get("reading_order", 0))
    from .surya_worker import _IMAGE_LABELS  # lazy — avoids the import cycle
    for idx, b in enumerate(blocks):
        # Image blocks keep their base rendering (B36): promoting one would
        # skip render_page's img_idx increment while the images map still
        # holds its key — every later image on the page would embed the
        # wrong crop. Images are never footnotes/code/formulas in practice.
        if (b.get("label") or "").lower() in _IMAGE_LABELS:
            continue
        bbox = b.get("bbox")
        if not bbox or len(bbox) != 4:
            continue
        left, bottom, right, top = to_points(bbox)
        cx, cy = (left + right) / 2, (bottom + top) / 2
        best_role, best_area = None, 0.0
        for role, (rl, rb, rr, rt) in regions:
            # Centre-inside containment: robust against OCR bbox jitter.
            if rl <= cx <= rr and rb <= cy <= rt:
                area = (rr - rl) * (rt - rb)
                if area > best_area:
                    best_role, best_area = role, area
        if best_role is not None:
            roles[idx] = best_role
    return roles or None