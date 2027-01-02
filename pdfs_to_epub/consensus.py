"""Cross-engine consensus gate (roadmap 37) — opt-in second-engine review.

Purpose: catch the failure mode a confidence floor alone cannot see — an OCR
engine fabricating a whole page at high confidence (measured in epubOCR:
fabricated pages at 0.95–0.99). With the CLI's --consensus flag, pages whose
mean block confidence is below the floor — or whose text is degenerate by
repetition/length tests — get re-transcribed by Tesseract; when the two
engines disagree, the page's blocks are flagged in quality.json for review.

The second engine's transcription is preprocessed (roadmap 53 — Tesseract-doc
+ practitioner findings): Otsu binarisation first, a Sauvola adaptive retry
when the mean word confidence is below the floor (keep the better result),
TSV noise-line drop (stamps/show-through/page edges), and deskew when line
angles demand it — see `pdfs_to_epub/ocr_preprocess.py`.

The default single-engine path is untouched: without the flag this module is
never invoked, and a failed/unavailable pass never blocks a conversion.

Inputs: the surya results.json payload + rendered page texts + the PDF path.
Output: a report dict merged into quality.json under "consensus" (engine,
floor, ratio, pages_selected, disagreements with the flagged blocks,
untranscribed pages).

Pipeline position: inside surya_worker.run_surya_single, after the OCR parse
and page-number remap — annotation only; the Markdown keeps the primary
engine's text (the gate flags, it does not replace).
"""

from __future__ import annotations

import difflib
import logging
import re
import shutil
import subprocess
import tempfile
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .ocr_preprocess import (  # roadmap 53 OCR-path preprocessing
    RETRY_CONF_FLOOR,
    binarize,
    bitmap_to_gray,
    drop_noise_lines,
    estimate_deskew_angle,
    gray_to_bgr,
    needs_deskew,
    otsu_threshold,
    sauvola_binarize,
    tsv_mean_confidence,
)
from .pdfium import pdfium_lock
from .subprocess_utils import run_text

logger = logging.getLogger(__name__)

# Pages with mean block confidence below this floor get re-transcribed.
# Mirrors the quality-report threshold (quality_report's 0.80 default).
_CONSENSUS_CONF_FLOOR = 0.80
# SequenceMatcher ratio below which the two engines are considered to disagree.
_CONSENSUS_DISAGREE_RATIO = 0.5
# Per-page Tesseract timeout (seconds) — a hung pass never blocks the run.
_CONSENSUS_TIMEOUT = 120


def tesseract_available() -> bool:
    """True when the tesseract binary is resolvable on PATH.

    Production runs inside the conda env (PATH resolves env binaries first);
    the gate is opt-in, so an absent binary degrades to a warning, not an error.
    """
    return shutil.which("tesseract") is not None


def _normalize(text: str) -> str:
    """Lowercase and collapse whitespace — comparison is case/whitespace-insensitive."""
    return re.sub(r"\s+", " ", (text or "").lower()).strip()


def _similarity(a: str, b: str) -> float:
    """SequenceMatcher ratio between two normalised texts (0.0–1.0)."""
    return difflib.SequenceMatcher(None, _normalize(a), _normalize(b)).ratio()


def _page_mean_confidence(page: dict[str, Any]) -> float | None:
    """Mean confidence of a page's scored blocks; None when there is no signal.

    Skipped, errored, and confidence-less blocks are excluded — the same
    accounting quality_report uses, so the floor and the report never disagree.
    """
    confs = [b["confidence"] for b in page.get("blocks", [])
             if not b.get("skipped") and not b.get("error") and b.get("confidence") is not None]
    return sum(confs) / len(confs) if confs else None


def _degeneracy_reason(text: str) -> str | None:
    """Why a page's text looks fabricated; None when it looks healthy.

    "repetition" — the same line repeated over half the lines, or one word
    over 60% of a page-sized word set (fabricated pages recycle content);
    "short" — fewer than 10 non-whitespace characters (near-empty OCR result).
    """
    text = text or ""
    lines = [ln for ln in (line.strip() for line in text.splitlines()) if ln]
    if len(lines) >= 3:
        # The same line repeated over half the lines — fabricated pages recycle.
        if Counter(lines).most_common(1)[0][1] > len(lines) / 2:
            return "repetition"
    words = _normalize(text).split()
    if len(words) >= 20:
        _, top_word_count = Counter(words).most_common(1)[0]
        if top_word_count / len(words) > 0.6:
            return "repetition"
    if len(re.sub(r"\s", "", text)) < 10:
        return "short"
    return None


def _primary_text(page: dict[str, Any]) -> str:
    """Join a page's text blocks into one plain-text string (consensus input).

    Skipped/errored/image blocks contribute nothing; block HTML is cleaned the
    same way the markdown path does (lazy import — surya_worker imports this
    module at load time, so the reverse edge must stay lazy).
    """
    from .surya_worker import _IMAGE_LABELS, _clean_block_html  # lazy — avoids the import cycle

    parts: list[str] = []
    for b in sorted(page.get("blocks", []), key=lambda b: b.get("reading_order", 0)):
        if b.get("skipped") or b.get("error"):
            continue
        if (b.get("label") or "").lower() in _IMAGE_LABELS:
            continue  # image blocks carry no text to compare
        html = (b.get("html") or "").strip()
        if html:
            cleaned = _clean_block_html(html)
            if cleaned:
                parts.append(cleaned)
    return "\n".join(parts)


def tesseract_transcribe(pdf_path: Path, pno: int, dpi: int) -> str | None:
    """Render one PDF page and transcribe it with the tesseract binary.

    Roadmap 53 preprocessing (Tesseract-doc + practitioner findings): the
    page is grayscaled and binarised (Otsu first), and ``tesseract <png>
    stdout tsv`` returns per-word confidences — when the mean is below
    RETRY_CONF_FLOOR the page retries with Sauvola adaptive thresholding and
    the better result is kept; lines whose mean word confidence is below
    NOISE_LINE_MIN_CONF are dropped (stamps, show-through, page edges). The
    estimated deskew angle triggers ``--deskew`` when line angles demand it.

    Returns the cleaned transcription, or None when the binary/page/
    subprocess is unusable — every failure is a warning, never an exception
    (best-effort gate).
    """
    exe = shutil.which("tesseract")
    if exe is None:
        return None
    try:
        import pypdfium2 as pdfium  # optional dependency — the gate degrades without it

        from .cover import rasterize_page

        # B116: PDFium is not thread-safe — the render session runs under the
        # module-level lock (concurrent worker threads aborted the heap; the
        # nested rasterize_page re-acquires — the lock is re-entrant).
        with pdfium_lock():
            with pdfium.PdfDocument(str(pdf_path)) as doc:
                bmp = rasterize_page(doc, pno - 1, dpi)
        if bmp is None:
            return None
        gray = bitmap_to_gray(bmp)
        deskew = needs_deskew(estimate_deskew_angle(gray, bmp.width, bmp.height))
        with tempfile.TemporaryDirectory(prefix="pdfs2epub-consensus-") as wd:
            # B82: Leptonica (inside tesseract) rewrites /tmp-prefixed paths on
            # macOS — /tmp is a symlink to /private/tmp there — so a "/tmp/..."
            # argv path fails with "image file not found" even though the file
            # exists (tesseract#4333, leptonica#735). Resolving the temp dir
            # strips the symlinked component, handing tesseract a path it opens
            # directly; a no-op where the temp dir is not under a symlinked
            # /tmp (e.g. Linux).
            wd_path = Path(wd).resolve()
            first = _transcribe_variant(exe, bmp, gray, wd_path, pno,
                                        pdf_path.name, use_sauvola=False, deskew=deskew)
            if first is None:
                return None
            text, conf = first
            if conf is None or conf < RETRY_CONF_FLOOR:
                # Adaptive retry: Sauvola on low-confidence pages, keep the
                # better result (roadmap 53 — the phone-photo fix that cut
                # errors one division).
                second = _transcribe_variant(exe, bmp, gray, wd_path, pno,
                                             pdf_path.name, use_sauvola=True, deskew=deskew)
                if second is not None and (
                        conf is None
                        or (second[1] is not None and second[1] > conf)):
                    text = second[0]
            return text
    except Exception as e:
        logger.warning("tesseract transcribe failed for page %d of %s: %s",
                        pno, Path(pdf_path).name, e)
        return None


def _transcribe_variant(exe: str, bmp: Any, gray: bytes, wd: Path, pno: int,
                        pdf_name: str, use_sauvola: bool, deskew: bool
                        ) -> tuple[str, float | None] | None:
    """Binarise one page variant, run tesseract with TSV output, clean it.

    Returns (noise-dropped text, mean word confidence), or None when the
    subprocess fails or times out. B43: tesseract stdout can carry an invalid
    UTF-8 byte on bad scans (observed: 0x89) — decode with replace, never
    raise.
    """
    from .cover import _write_png  # same lazy pattern as the caller

    if use_sauvola:
        processed = sauvola_binarize(gray, bmp.width, bmp.height)
        tag = "sau"
    else:
        processed = binarize(gray, otsu_threshold(gray))
        tag = "ots"
    png = wd / f"p{pno}_{tag}.png"
    _write_png(png, gray_to_bgr(processed), bmp.width, bmp.height)
    cmd = [exe, str(png), "stdout", "tsv"]
    if deskew:
        cmd.append("--deskew")
    try:
        proc = run_text(cmd, _CONSENSUS_TIMEOUT)
    except subprocess.TimeoutExpired:
        logger.warning("tesseract timed out on page %d of %s", pno, pdf_name)
        return None
    if proc.returncode != 0:
        logger.warning("tesseract exit %d on page %d of %s",
                        proc.returncode, pno, pdf_name)
        return None
    return drop_noise_lines(proc.stdout), tsv_mean_confidence(proc.stdout)

def _disagreement_blocks(page: dict[str, Any]) -> list[dict[str, Any]]:
    """The page's review-worthy blocks (skipped/errored excluded) — the flag payload."""
    return [{"reading_order": b.get("reading_order"),
             "label": b.get("label"),
             "confidence": b.get("confidence")}
            for b in page.get("blocks", [])
            if not b.get("skipped") and not b.get("error")]


def consensus_check(results: dict[str, Any], stem: str, pdf_path: Path, dpi: int,
                    page_texts: dict[int, str] | None = None,
                    *, transcribe: Callable[[Path, int, int], str | None] | None = None
                    ) -> dict[str, Any] | None:
    """Run the opt-in consensus gate over one PDF's OCR results.

    Selects pages below the confidence floor or degenerate by the
    repetition/length tests, re-transcribes each with `transcribe` (default:
    the real tesseract pass), and reports disagreements — a page whose
    transcription similarity to the primary text is below the disagree ratio.
    The Markdown keeps the primary engine's text; this report flags blocks in
    quality.json for review.

    Returns None when the tesseract binary is unavailable (the caller records
    nothing — the default single-engine path stays untouched). `transcribe`
    is the test seam: injected callables keep the suite hermetic. `page_texts`
    overrides the per-page primary text (the caller passes its rendered texts;
    otherwise they are derived from the result blocks).
    """
    if transcribe is None and not tesseract_available():
        logger.warning("--consensus requested but tesseract is not on PATH — skipping the consensus gate")
        return None

    pages = (results or {}).get(stem) or []
    selected: list[dict[str, Any]] = []
    disagreements: list[dict[str, Any]] = []
    untranscribed: list[int] = []

    for page in pages:
        if page.get("error"):
            continue  # errored page — nothing to compare
        pno = page.get("page", 0)
        primary = (page_texts or {}).get(pno)
        if primary is None:
            primary = _primary_text(page)
        mean_conf = _page_mean_confidence(page)
        reason: str | None = None
        if mean_conf is not None and mean_conf < _CONSENSUS_CONF_FLOOR:
            reason = "low_confidence"
        else:
            reason = _degeneracy_reason(primary)
        if reason is None:
            continue  # trusted page — no re-transcription needed
        entry = {"page": pno, "reason": reason}
        if mean_conf is not None:
            entry["mean_confidence"] = round(mean_conf, 2)
        selected.append(entry)

        t_text = transcribe(pdf_path, pno, dpi) if transcribe else tesseract_transcribe(pdf_path, pno, dpi)
        if t_text is None:
            untranscribed.append(pno)
            continue
        similarity = _similarity(primary, t_text)
        if similarity < _CONSENSUS_DISAGREE_RATIO:
            # Disagreement wins over the primary's own confidence: flag the
            # page's blocks for human review (epubOCR's fabrication lesson).
            disagreements.append({"page": pno, "reason": reason,
                                  "similarity": round(similarity, 2),
                                  "blocks": _disagreement_blocks(page)})

    logger.info("Consensus gate for %s: %d page(s) checked, %d disagreement(s)",
                stem, len(selected), len(disagreements))
    return {"engine": "tesseract",
            "confidence_floor": _CONSENSUS_CONF_FLOOR,
            "disagree_ratio": _CONSENSUS_DISAGREE_RATIO,
            "pages_selected": selected,
            "disagreements": disagreements,
            "untranscribed": untranscribed}