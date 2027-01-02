"""Surya 2.5 OCR worker (surya_ocr CLI).

Purpose: drive the `surya_ocr` subprocess on a single PDF, parse its results.json
payload, render image blocks as PNGs, and emit one Markdown file per PDF under
<output_dir>/<stem>/<stem>.md (plus quality.json and an images/ folder).

Born-digital fast path (item 18): before OCRing, each page is probed via
pypdfium2 (textlayer.py) — pages with a good embedded text layer skip OCR
entirely and their text is taken from the layer, structure-aware (headings/
lists/tables from the text layer, boilerplate stripped — structure.py,
roadmap 34); image pages still get OCR'd (hybrid PDFs supported). `force_ocr`
overrides the decision; a missing pypdfium2 falls back to full OCR. The
chosen mode per page is recorded in quality.json ("page_modes" + "mode_summary").

Inputs: a PDF path, an output directory, parallel/dpi/cpu_cores/keep_alive
controls, force_ocr. Outputs: <output_dir>/<stem>/<stem>.md (Path) or None on
failure.

Pipeline position: this is the OCR stage of the PDF→EPUB pipeline (see ocr.py).
It is the reference implementation of the OCRBackend interface (SuryaBackend is
registered there as "surya"); module-level functions are re-exported by
__init__.py and imported directly by pipeline/tests. Consumed downstream by the
markdown→EPUB stages; quality.json feeds QA reporting (B2).
"""

import json  # serialize quality.json; parse results.json
import logging  # module-level logger for diagnostics
import os  # environ manipulation + killpg for the hung subprocess group
import re  # tag-stripping regex for inline-HTML cleanup
import shutil  # shutil.which to locate surya_ocr on PATH
import signal  # SIGKILL for timeout kill of the subprocess process group
import subprocess  # Popen/run of the surya_ocr CLI
import sys  # sys.stderr/sys.exit in the CLI entry point
import threading  # reader thread draining subprocess stdout to avoid pipe-buffer deadlock
import time  # wall-time deadline math for the per-book cap (roadmap 89)
from collections.abc import Callable, Sequence  # chunk progress-hook type (roadmap 100)
from pathlib import Path  # path handling for pdf/output_dir
from typing import IO, TYPE_CHECKING, Any, cast  # JSON payload typing + type-only import guard

from .agreement import AgreementRule  # sampled agreement cross-check (roadmap 46)
from .book_quality import BookQualityRule, append_reprocess_queue  # book-level gate (roadmap 47)
from .conda import ensure_surya_env, find_env_bin  # conda env bootstrap + executable lookup
from .consensus import consensus_check  # opt-in cross-engine consensus gate (roadmap 37)
from .cover import _write_png, crop_bitmap_rows, rasterize_page
from .hardware import (
    default_dpi,
    detect_cpu_cores,  # CLI auto-detect
)
from .json_utils import atomic_replace  # crash-durable checkpoint manifest (roadmap 121)
from .layout import (  # layout pass (roadmap 35)
    annotate_pages,
    page_heights_pt,
    refine_roles,
    render_page,
)
from .metadata import is_archaic_era  # era-aware gate bypass (roadmap 57)
from .paths import flat_md_path  # low-level PNG writer for block images
from .pdfium import pdfium_lock
from .quality_rules import (  # quality-rules harness (roadmap 55)
    VERDICT_FAIL,
    VERDICT_FLAG,
    Finding,
    evaluate,
    merge_findings,
)
from .server_health import (  # inference-server health guard (roadmap 98)
    HEALTH_CHECK_INTERVAL_SECONDS,
    ServerMonitor,
    ServerUnhealthy,
    server_health_check,
)
from .structure import extract_structured  # structure-aware text layer (roadmap 34)
from .text_quality import TextLayerRule  # intrinsic text-layer scoring (roadmap 45)
from .textlayer import classify_page, probe_pages  # born-digital fast path (item 18)
from .validation import (  # 1-indexed pages -> 0-indexed surya --page_range
    add_ocr_args,
    pages_to_surya_string,
)
from .walltime_policy import WallTimeAbandoned  # per-book wall-time cap (roadmap 89)

if TYPE_CHECKING:
    from .liveness import LivenessTracker  # the seam's type (runtime-free import)

logger = logging.getLogger(__name__)


# ── Process-group tracking (B2/B9) ─────────────────────────────────────
# Module-level handle so the GUI can kill the in-flight surya_ocr subprocess
# group on cancel/closeEvent (B2). Set at Popen, cleared on every return path.
_current_proc: subprocess.Popen[str] | None = None


def _set_current_proc(proc: subprocess.Popen[str] | None) -> None:
    """Track (or clear) the current surya_ocr subprocess."""
    global _current_proc
    _current_proc = proc


def kill_current_ocr() -> None:
    """Kill the in-flight surya_ocr subprocess (process group). Idempotent."""
    proc = _current_proc
    if proc is None:
        return
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass
    _set_current_proc(None)


_WAIT_SLICE_SECONDS = 10.0  # wait granularity for the in-book health monitor (roadmap 98)


def _kill_ocr_group(proc: subprocess.Popen[str]) -> None:
    """Kill the surya_ocr process group (fallback to a plain kill)."""
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def surya_ocr_path() -> str | None:
    """Return the absolute path to the surya_ocr executable.

    Tries:
      1. `which surya_ocr`
      2. Conda environment paths (miniconda, mambaforge, etc.)

    Returns:
        Absolute path to surya_ocr, or None if not found.
    """
    ocr_path = shutil.which("surya_ocr")  # fast path: already on PATH
    if ocr_path:
        return ocr_path

    env_bin = find_env_bin()  # locate the conda env's bin dir
    if env_bin is not None:
        candidate = env_bin / "surya_ocr"  # candidate location inside that env
        if candidate.exists():
            logger.info("Found surya_ocr at: %s", candidate)
            return str(candidate)

    logger.info("surya_ocr not found in PATH or conda env")
    return None


def ensure_surya_ocr() -> bool:
    """Ensure surya_ocr is available in PATH (bootstraps the conda env if needed)."""
    return ensure_surya_env()




# Inline tags kept in Markdown output (A2). Everything else is stripped.
_KEEP_INLINE_TAGS = {"b", "i", "sup", "sub", "em", "strong"}
# Matches an opening, closing, self-closing or bare tag: <b>, </b>, <i/>, <em class="x">
_TAG_RE = re.compile(r"<(/?)([a-zA-Z][a-zA-Z0-9]*)((?:\s[^<>]*?)?)/?>")


def _filter_inline_tags(html: str) -> str:
    """Keep only inline tags in _KEEP_INLINE_TAGS; strip every other tag."""

    def _repl(m: re.Match[str]) -> str:  # regex match object
        # m.group(1): '/' for closing tag, '' for opening/self-closing
        closing, tag = m.group(1), m.group(2).lower()
        if tag not in _KEEP_INLINE_TAGS:
            return ""  # drop disallowed tags entirely
        if closing:
            return f"</{tag}>"  # preserve closing tag
        if m.group(0).rstrip().endswith("/>"):
            return f"<{tag}/>"  # preserve self-closing form
        return f"<{tag}>"  # opening tag

    return _TAG_RE.sub(_repl, html)  # strip/normalize every tag match


def _clean_block_html(html: str) -> str:
    """Normalize a text/heading block's HTML; fall back to tag-stripping.

    Keeps only the inline tags listed in _KEEP_INLINE_TAGS (A2); all other
    tags are stripped in both the parser and the fallback path.
    """
    try:
        from surya.inference.parsers import clean_block_html  # prefer surya's own normalizer
        cleaned = clean_block_html(html)
    except Exception:
        # surya may be absent (tests/CLI without env) — fall back to our tag strip
        logger.debug("clean_block_html unavailable, falling back to tag strip", exc_info=True)
        cleaned = html
    return _filter_inline_tags(cleaned).strip()


def quality_report(results: dict[str, Any], stem: str, threshold: float = 0.80) -> dict[str, Any]:
    """Aggregate per-block confidence into a quality report (B2).

    Returns a dict with stem, threshold, total_blocks, low_count and a list
    of low-confidence blocks (page + bbox + reading_order + label + confidence).
    """
    pages = results.get(stem) or []  # results keyed by stem; missing key -> no pages
    total = 0
    low = []
    for page in pages:
        pno = page.get("page", 0)
        for b in page.get("blocks", []):
            if b.get("skipped") or b.get("error"):
                continue  # excluded from confidence accounting
            conf = b.get("confidence")
            if conf is None:
                continue  # no confidence signal — do not count or flag
            total += 1
            if conf < threshold:
                # Low-confidence block: record page, label (lowercased), confidence, bbox and reading order
                low.append({
                    "page": pno,
                    "label": (b.get("label") or "").lower(),
                    "confidence": conf,
                    "bbox": b.get("bbox"),
                    "reading_order": b.get("reading_order"),
                })
    return {"stem": stem, "threshold": threshold,
            "total_blocks": total, "low_count": len(low),
            "low_confidence": low}


_IMAGE_LABELS = {"picture", "diagram", "image"}

# Stems whose page has already logged the missing-image_bbox warning (reset per run)
_bbox_warned: set[str] = set()


def _render_block_image(bmp: Any, bbox: Sequence[float] | None, bbox_scale: float,
                        pno: int, order: int, images_dir: Path,
                        images: dict[tuple[int, int], str], stem_label: str) -> str | None:
    """Crop one block's window from the page bitmap and write it as a PNG.

    Returns the relative image path ("images/<name>.png") or None when the block
    is unusable (malformed bbox / degenerate window / write failure).
    """
    if not bbox or len(bbox) != 4:
        return None  # malformed bbox — skip this block
    x0, y0, x1, y1 = bbox
    w, h = x1 - x0, y1 - y0
    if w <= 0 or h <= 0:
        return None  # degenerate box
    # surya's bbox can run a few px short of the actual framed image —
    # pad the window (clamped to the page) so edges are never clipped.
    pad = max(4, round(0.02 * max(w, h)))
    px = max(0, int((x0 - pad) * bbox_scale))
    py = max(0, int((y0 - pad) * bbox_scale))
    pw = min(int((w + 2 * pad) * bbox_scale), bmp.width - px)
    ph = min(int((h + 2 * pad) * bbox_scale), bmp.height - py)
    if pw <= 0 or ph <= 0:
        return None  # window vanished after clamping — nothing to write
    # Rows are padded to stride — reassemble contiguous rows.
    raw = crop_bitmap_rows(bytes(bmp.buffer), bmp.width, bmp.height, bmp.stride,
                           px, py, pw, ph)
    images_dir.mkdir(parents=True, exist_ok=True)
    name = f"p{pno}_{order}.png"
    if f"images/{name}" in images.values():
        # Same filename twice — disambiguate rather than clobber.
        n = 1
        taken = {rel.split('/', 1)[-1] for rel in images.values()}
        while f"p{pno}_{order}_{n}.png" in taken:
            n += 1
        name = f"p{pno}_{order}_{n}.png"
    rel = f"images/{name}"
    try:
        _write_png(images_dir / name, bytes(raw), pw, ph)
        return rel
    except Exception as e:
        logger.warning("Could not render block %s page %d: %s", stem_label, pno, e)
        return None


def extract_block_images(results: dict[str, Any], stem: str, pdf_path: Path,
                         mdc_dir: Path, dpi: int = 96) -> dict[tuple[int, int], str]:
    """Render Picture/Diagram blocks as PNGs next to the Markdown file.

    Args:
        results: results.json payload (keyed by stem).
        stem: PDF filename stem (results key).
        pdf_path: Source PDF (rendered via pypdfium2).
        mdc_dir: Output folder for the PDF (<output_dir>/<stem>/).
        dpi: Render resolution (PDF points at 72/inch → scale = dpi/72).

    Returns:
        Mapping {(page, reading_order): relative image path} — relative to
        mdc_dir, suitable for `![alt](images/…)` markdown embeds. Empty when
        pypdfium2 is unavailable, blocks lack a bbox, or nothing renders.
    """
    images: dict[tuple[int, int], str] = {}
    try:
        import pypdfium2 as pdfium  # optional dependency — skip images if missing
    except ImportError:
        logger.warning("pypdfium2 not available — skipping block images")
        return images
    pdf_path = Path(pdf_path)
    if not pdf_path.exists():
        return images  # nothing to render
    # B116: PDFium is not thread-safe — the whole session (open → render →
    # close) runs under the module-level lock; concurrent worker threads
    # inside PDFium ended in a heap abort.
    with pdfium_lock():
        try:
            doc = pdfium.PdfDocument(str(pdf_path))  # open the source PDF
        except Exception as e:
            logger.warning("Could not open %s for image extraction: %s", pdf_path.name, e)
            return images
        images_dir = Path(mdc_dir) / "images"
        try:
            for page in results.get(stem) or []:
                pno = page.get("page", 0)
                if not pno or pno < 1 or pno > len(doc):
                    continue  # skip pages outside the rendered document
                # Only image-labeled, non-errored blocks are rendered
                page_blocks = [b for b in page.get("blocks", [])
                               if (b.get("label") or "").lower() in _IMAGE_LABELS
                               and not b.get("error")]
                if not page_blocks:
                    continue
                bitmap = rasterize_page(doc, pno - 1, dpi)  # render at dpi-scaled resolution
                if bitmap is None:
                    continue
                # Calibrate the bbox space from the page's image_bbox so the crop is
                # correct regardless of the dpi surya ran at (96-DPI pixels by default).
                image_bbox = page.get("image_bbox") or []
                ib_w = image_bbox[2] if len(image_bbox) == 4 else 0
                if not ib_w or ib_w <= 0:
                    # No image_bbox — the bbox units are unverifiable, so guessing the
                    # scale (dpi/96.0) risks silently wrong crops. Skip this page
                    # loudly — but only warn once per run, not once per page.
                    if stem not in _bbox_warned:
                        _bbox_warned.add(stem)
                        logger.warning("%s: page %d has no image_bbox — skipping block images", pdf_path.name, pno)
                    continue
                bbox_scale = bitmap.width / ib_w  # convert bbox pixels → rendered bitmap pixels
                for img_idx, b in enumerate(page_blocks):
                    rel = _render_block_image(
                        bitmap, b.get("bbox"), bbox_scale, pno,
                        b.get("reading_order", 0), images_dir, images, b.get("label"))
                    if rel is None:
                        continue
                    images[(pno, img_idx)] = rel
        finally:
            getattr(doc, "close", lambda: None)()
    return images


def _page_markdown(page: dict[str, Any],
                   images: dict[tuple[int, int], str] | None = None) -> str:
    """Render one results page (blocks in reading order) to Markdown text.

    Picture/Diagram blocks become `![alt](images/….png)` embeds via the
    optional `images` map from extract_block_images (keyed (page, reading_order));
    blocks without a rendered image are dropped silently. Returns "" for an
    empty page — the caller filters empties before joining.
    """
    pno = page.get("page", 0)
    # blocks emitted in reading order
    blocks = sorted(page.get("blocks", []), key=lambda b: b.get("reading_order", 0))
    img_idx = -1  # running index over rendered image blocks this page
    out_parts: list[str] = []
    for b in blocks:
        label = (b.get("label") or "").lower()
        if label in _IMAGE_LABELS:
            # Picture/Diagram blocks are skipped by the OCR stage by design;
            # errored blocks never render — match extract_block_images' filter.
            if b.get("error"):
                continue
            img_idx += 1
            if images is None:
                continue  # no images map — drop the block
            rel = images.get((pno, img_idx))
            if rel:
                out_parts.append(f"![page {pno} image]({rel})")
            continue
        if b.get("skipped") or b.get("error"):
            continue  # excluded blocks never appear in markdown
        html = (b.get("html") or "").strip()
        if not html:
            continue  # nothing to emit
        if label in ("table", "equation"):
            # tables and math arrive as inline HTML; pass through verbatim
            out_parts.append(html)
        else:
            text = _clean_block_html(html)
            if not text:
                continue  # HTML cleaned to nothing
            if label in ("sectionheader", "pageheader", "header"):
                out_parts.append(f"# {text}")  # promote headers to Markdown H1
            else:
                out_parts.append(text)
    return "\n\n".join(out_parts)


def _markdown_from_results(results: dict[str, Any], stem: str,
                           images: dict[tuple[int, int], str] | None = None) -> str:
    """Convert a results.json payload (keyed by stem) into Markdown text.

    Pages are rendered in document order by _page_markdown and joined with
    blank lines; a trailing newline is added only when there is content.
    """
    pages = results.get(stem) or []
    out_parts = [t for t in (_page_markdown(p, images)
                             for p in sorted(pages, key=lambda p: p.get("page", 0)))
                 if t]
    # Trailing newline only when there is content
    return "\n\n".join(out_parts) + ("\n" if out_parts else "")


def _remap_page_numbers(results: dict[str, Any], stem: str, page_range: list[int]) -> None:
    """Rewrite results[stem][i]["page"] to the original 1-indexed page.

    surya_ocr numbers its output pages 1..N in processed order; the caller's
    page_range lists the original pages in the same order. Results list order
    is assumed to equal processed order (surya processes sequentially).
    """
    pages = sorted(results.get(stem) or [], key=lambda p: p.get("page", 0))
    for i, page in enumerate(pages):
        if i < len(page_range):
            page["page"] = page_range[i]


# OCR subprocess timeout (B45): the fixed 1-hour cap killed large dense
# scans — a 682-page dense scan exceeded it on the MLX laptop backend
# (>3600 s; the same book completes in 2003 s on a CUDA laptop). The cap
# scales with the OCR page count: a floor for ordinary books plus a per-page
# budget that covers dense scans on the slowest fleet backend with margin,
# bounded by book size (the library's largest book is 1088 pages -> 3 h).
# B99: the 10 s/page calibration was set against the MLX laptop rate, but
# a slower M1 Pro machine exceeded it — three dense scans there exceeded it
# (a 314 pp book > 3600 s floor, a 530 pp plan > 5300 s, a 679 pp plan >
# 6790 s); the per-page budget is now 15 s (30–50% margin
# on the observed lower bound). Escalation path: a per-hardware budget if
# retries still time out.
OCR_TIMEOUT_BASE_S = 3600
OCR_TIMEOUT_PER_PAGE_S = 15.0


def ocr_timeout_seconds(n_pages: int) -> float:
    """Page-count-scaled OCR subprocess timeout (B45).

    ``max(OCR_TIMEOUT_BASE_S, n_pages * OCR_TIMEOUT_PER_PAGE_S)`` — small and
    mid-sized books keep the 1-hour floor; large dense scans get a budget
    that scales with their page count (682 pages -> 10230 s; 1088 -> 16320 s;
    the floor binds up to 240 pages). B99: the per-page rate is 15 s, not the
    original 10 s — the slower MLX laptop backend exceeded the 10 s calibration.
    """
    return max(OCR_TIMEOUT_BASE_S, n_pages * OCR_TIMEOUT_PER_PAGE_S)


# ── Mid-book checkpointing (roadmap 97) ─────────────────────────────────
# A killed book (wall-time cap, manager kill, server wedge) used to lose
# all of its in-book progress — Markdown is written at completion only, so
# every resume restarted from page 1. The OCR dispatch is now chunked at
# CHECKPOINT_CHUNK_PAGES pages and each completed chunk's per-page results
# are persisted as checkpoint fragments under <mdc_dir>/.checkpoint/ (one
# JSON per page + a manifest). A resume validates the manifest's page count
# against the source PDF and dispatches only the pages without fragments —
# the wall-time cap turns the redo into a continuation. The fragments hold
# the raw per-page results (the work unit every downstream pass reads:
# images, layout, consensus, quality), so the assembly after the OCR loop
# is unchanged. Fragments are consumed (deleted) when the book completes;
# a stale page count discards the checkpoint (full redo); an undecidable
# current count keeps it (never-a-hard-gate — a failed probe may be
# transient). Chunking applies only above the chunk size — small books keep
# today's single-dispatch shape.
CHECKPOINT_CHUNK_PAGES = 25
CHECKPOINT_DIR_NAME = ".checkpoint"

# ── Chunk-boundary progress hook (roadmap 100) ──────────────────────────
# The CLI run installs one emitter (run_conversion wires the run's emit
# seam through set_progress_hook); every completed OCR chunk of a chunked
# book then emits one `[HEARTBEAT] in flight: <book> — N/M pages OCR'd`
# line through it, so a long book stays judgeable from the log alone —
# the fleet watch tick no longer needs worker probing mid-book (the
# progress-file mtime stalls while the OCR server bursts on huge books).
# None (the default) keeps every other caller — the GUI worker, the
# stage-chain entry points, tests without an install — silent. The hook
# fires only above the chunk size (the roadmap 97 chunk boundaries): a
# single-dispatch book has no boundary to report, and its completion
# line follows immediately anyway.
_progress_hook: Callable[[str], None] | None = None


def set_progress_hook(cb: Callable[[str], None] | None) -> None:
    """Install (or clear with None) the chunk-boundary progress emitter (roadmap 100)."""
    global _progress_hook
    _progress_hook = cb


# ── Liveness tracker seam (roadmap 132) ──────────────────────────────────
# The CLI run installs the tracker (run_conversion wires it); the OCR worker
# then feeds it three event kinds: a book's in-flight anchor at the dispatch
# point (before the chunk loop, after the item-98 health check — a deferred
# book never anchors), one response event per completed chunk (after its
# checkpoint lands), and the anchor's clear when the attempt ends (try/finally
# around the chunk loop — every exit path covered). Unlike the progress hook,
# the events fire for every book shape: single-dispatch books included (the
# hook fires only above the chunk size), and a book wedged BEFORE its first
# chunk boundary still anchors and reads frozen (the prototype's blind spot).
# None (the default) keeps every other caller — the GUI worker, the
# stage-chain entry points, tests without an install — silent. The seam
# mirrors set_progress_hook; the tracker is best-effort (a raising tracker
# never kills the book — same swallow-own-errors contract as the hook).
_liveness_tracker: "LivenessTracker | None" = None


def set_liveness_tracker(tracker: "LivenessTracker | None") -> None:
    """Install (or clear with None) the liveness tracker (roadmap 132)."""
    global _liveness_tracker
    _liveness_tracker = tracker


def _checkpoint_dir(mdc_dir: Path) -> Path:
    """The per-book checkpoint folder (<mdc_dir>/.checkpoint)."""
    return Path(mdc_dir) / CHECKPOINT_DIR_NAME


def _checkpoint_fragment(ckpt_dir: Path, page: int) -> Path:
    """The fragment path for one page (page-000001.json)."""
    return ckpt_dir / f"page-{page:06d}.json"


def _load_checkpoint(ckpt_dir: Path, page_count: int | None) -> dict[int, dict[str, Any]]:
    """Load checkpointed per-page results; {} when absent, stale, or unreadable.

    Roadmap 97 validation: the manifest's page_count must match the source
    PDF's current page count — a mismatch (a different PDF under the same
    stem, or a re-paginated source) discards the checkpoint (full redo). An
    undecidable current count (None — unprobeable) keeps it. Individual
    unreadable or page-mismatched fragments are dropped; the rest survives.
    """
    manifest_path = ckpt_dir / "manifest.json"
    if not manifest_path.exists():
        return {}
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        recorded = manifest.get("page_count")
    except Exception as e:
        logger.warning("Checkpoint manifest unreadable — discarding: %s", e)
        return {}
    if page_count is not None and recorded != page_count:
        logger.warning("Checkpoint page count %s != source %s — discarding "
                       "(full redo)", recorded, page_count)
        shutil.rmtree(ckpt_dir, ignore_errors=True)  # the stale state is dead
        return {}
    pages: dict[int, dict[str, Any]] = {}
    for raw in manifest.get("completed") or []:
        try:
            pno = int(raw)
        except (TypeError, ValueError):
            continue
        try:
            entry = json.loads(_checkpoint_fragment(ckpt_dir, pno)
                               .read_text(encoding="utf-8"))
        except Exception:
            continue  # missing/unreadable fragment — the page re-OCRs
        if entry.get("page") != pno:
            continue  # corrupt fragment — the page re-OCRs
        pages[pno] = entry
    return pages


def _save_checkpoint(ckpt_dir: Path, pages: list[dict[str, Any]],
                     page_count: int | None) -> None:
    """Persist completed pages as checkpoint fragments + update the manifest.

    Called after each OCR chunk (roadmap 97). The manifest's page_count is
    recorded on the first write and kept thereafter (it is the resume
    validation key). Fragments are written first, the manifest last — it is
    the commit point: a crash between the two loses only the unindexed
    fragment (its page re-OCRs), never a half-indexed one.
    """
    ckpt_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = ckpt_dir / "manifest.json"
    completed: list[int] = []
    recorded_count = page_count
    if manifest_path.exists():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            completed = [int(p) for p in manifest.get("completed") or []]
            if manifest.get("page_count") is not None:
                recorded_count = manifest.get("page_count")
        except Exception:
            pass  # corrupt manifest — rewrite from scratch
    for entry in pages:
        pno = entry.get("page", 0)
        if not pno:
            continue
        try:
            _checkpoint_fragment(ckpt_dir, pno).write_text(
                json.dumps(entry), encoding="utf-8")
        except OSError as e:
            logger.warning("Checkpoint fragment write failed for page %d: %s",
                           pno, e)
            continue
        if pno not in completed:
            completed.append(pno)
    completed.sort()
    manifest = {"page_count": recorded_count,
                "completed": completed,
                "updated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    tmp = manifest_path.with_suffix(".json.tmp")
    try:
        # Roadmap 121: crash-durable commit point — the resume reads the
        # manifest back, so a rolled-back commit re-OCRs finished pages.
        # The shared atomic mechanism (json_utils) with fsync; the caller's
        # warning policy stays here, and the tmp cleanup is belt-and-braces
        # on top of atomic_replace's unlink_tmp_on_error.
        atomic_replace(tmp, manifest_path, json.dumps(manifest, indent=2),
                       fsync=True, unlink_tmp_on_error=True)
    except OSError as e:
        logger.warning("Checkpoint manifest write failed: %s", e)
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


def _pdf_page_count(pdf_path: Path) -> int | None:
    """Total page count of a PDF; None when the file cannot be opened.

    Used for the OCR timeout budget when the fast path made no page decision
    (forced/unprobeable) — the timeout falls back to the floor on None.
    Thin delegation to the shared pdfinfo.pdf_page_count owner (cohesion
    pass step 19 / A11); the local name keeps the call site readable.
    """
    from .pdfinfo import pdf_page_count
    return pdf_page_count(pdf_path)


def _run_ocr_subprocess(cmd: list[str], env: dict[str, str], pdf_name: str,
                        timeout: float = 3600,
                        health_probe: Callable[[], str | None] | None = None
                        ) -> tuple[str, int] | None:
    """Spawn surya_ocr, drain stdout, kill on timeout.

    Returns (combined_output, exit_code) on a successful launch. Raises
    ``subprocess.TimeoutExpired`` when the subprocess exceeds `timeout` (killed
    and reaped inside, logged) so the caller can distinguish a timeout from a
    fast failure (roadmap 89: a wall-bound timeout abandons, a per-call timeout
    is a normal failure). When `health_probe` is given (the roadmap 98
    server-health monitor — a callable returning a verdict string or None),
    it runs every HEALTH_CHECK_INTERVAL_SECONDS while the subprocess is alive;
    a verdict kills the process group (killed and reaped inside, logged) and
    raises ``ServerUnhealthy`` so the caller defers the book instead of failing
    it. Returns None when the process could not be started / died before exit
    (logged inside).
    """
    proc = None
    try:
        # start_new_session => own process group so we can kill the whole tree on timeout
        proc = subprocess.Popen(
            cmd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,  # merge stderr into stdout for a single stream
            text=True,
            errors="replace",
            start_new_session=True,
        )
        _set_current_proc(proc)
        output_lines: list[str] = []

        def _reader_thread() -> None:
            """Drain stdout line-by-line into output_lines."""
            try:
                # cast: stdout=PIPE above — the stream is always attached;
                # a None at runtime would raise inside the try, as before.
                for line in cast(IO[str], proc.stdout):
                    output_lines.append(line)
            except Exception:
                pass  # reader exits on pipe close / proc death

        t = threading.Thread(target=_reader_thread, daemon=True)
        t.start()
        # Wait in bounded slices (roadmap 98) so the health monitor can run
        # between them; the total budget matches a single wait(). A slice
        # expiry is not the timeout — only the deadline is.
        deadline = time.monotonic() + timeout
        next_probe = time.monotonic() + HEALTH_CHECK_INTERVAL_SECONDS if health_probe else None
        timed_out = False
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                timed_out = True
                break
            try:
                proc.wait(timeout=min(remaining, _WAIT_SLICE_SECONDS))  # page-count-scaled cap (B45)
                break
            except subprocess.TimeoutExpired as slice_timeout:
                # A slice expiry is not the timeout — only the deadline is.
                # The chained exception is kept for context (B904).
                # cast: next_probe is None only when health_probe is None —
                # unreachable inside this branch (the cast never checks).
                if health_probe is not None and time.monotonic() >= cast(float, next_probe):
                    next_probe = time.monotonic() + HEALTH_CHECK_INTERVAL_SECONDS
                    verdict = health_probe()
                    if verdict:
                        # Server unhealthy mid-book: kill the group, reap it,
                        # and defer — the book is never failed for the server.
                        _kill_ocr_group(proc)
                        t.join(timeout=2)
                        try:
                            proc.wait(timeout=10)
                        except Exception:
                            pass
                        t.join(timeout=5)
                        logger.warning("surya_ocr for %s deferred — %s", pdf_name, verdict)
                        _set_current_proc(None)
                        raise ServerUnhealthy(verdict) from slice_timeout
        if timed_out:
            # Timeout: kill the whole process group (fallback to plain kill)
            _kill_ocr_group(proc)
            # Timeout: output is discarded, so no drain — just reap the child
            # and give the reader thread a chance to exit. Raise so the caller
            # distinguishes the timeout from a fast failure (roadmap 89).
            t.join(timeout=2)
            try:
                proc.wait(timeout=10)
            except Exception:
                pass
            t.join(timeout=5)
            logger.warning("surya_ocr timed out after %ds for %s", timeout, pdf_name)
            _set_current_proc(None)
            raise subprocess.TimeoutExpired(cmd, timeout)
        t.join(timeout=5)

        _set_current_proc(None)
        output = "".join(output_lines)
        # cast: returncode is None only before the process exits; the wait
        # above guarantees it is set by this point.
        return output, cast(int, proc.returncode)
    except FileNotFoundError:
        _set_current_proc(None)
        logger.error("Error: surya_ocr executable not found")
        return None
    except (subprocess.TimeoutExpired, ServerUnhealthy):
        # Cleaned up + logged inside the wait block — propagate to the caller so
        # it can distinguish a wall-bound abandonment from a per-call failure
        # (roadmap 89) and a deferred book from either (roadmap 98).
        raise
    except Exception as e:
        _set_current_proc(None)
        logger.error("surya_ocr error: %s", e)
        return None


def _plan_pages(pdf_path: Path, page_range: list[int] | None,
                force_ocr: bool) -> tuple[dict[int, str], set[int]] | None:
    """Decide per page whether to use the text layer or OCR (item 18).

    Returns ({1-indexed page: "text"|"ocr"}, {1-indexed invisible pages}) for
    the requested pages (page_range restricts the decision to those pages).
    The invisible set marks pages whose text layer renders invisibly (an OCR
    overlay — item 44); the caller passes it to the agreement cross-check
    (item 46), which may rescue a good invisible layer back to text mode.
    Returns None when
    the decision could not be made — force_ocr was given, pypdfium2 is
    unavailable, or the document could not be probed — meaning "OCR every
    page, page set as given by page_range (or unknown)".
    """
    if force_ocr:
        return None  # explicit override: no fast path, OCR everything
    stats = probe_pages(pdf_path)
    if not stats:
        # None = pypdfium2 absent/unreadable PDF; [] = zero-page document
        # (nothing to decide — the caller's full-OCR path handles both).
        if stats is None:
            logger.warning("pypdfium2 unavailable or PDF unreadable — "
                           "born-digital fast path disabled, OCRing all pages")
        return None
    modes: dict[int, str] = {}
    invisible: set[int] = set()
    for s in stats:
        if page_range and s["page"] not in page_range:
            continue  # caller restricted the page set — do not decide outside it
        modes[s["page"]] = classify_page(s["chars"], s["image_coverage"],
                                         s.get("text_invisible", False))
        if s.get("text_invisible", False):
            invisible.add(s["page"])
    return modes, invisible


def run_surya_single(
    pdf_path: Path,
    output_dir: Path,
    parallel: int,
    dpi: int,
    cpu_cores: int | None = None,
    keep_alive: bool = True,
    progress_cb: Callable[[float], None] | None = None,
    lang: str | None = None,
    page_range: list[int] | None = None,
    force_ocr: bool = False,
    consensus: bool = False,
    layout: bool = False,
    deadline: float | None = None,
) -> Path | None:
    """Run surya_ocr on a single PDF file (born-digital fast path aware).

    Pages whose embedded text layer is good enough (textlayer.classify_page)
    skip OCR entirely; their text is taken from the layer instead. Before the
    layer is trusted, each text page is scored with intrinsic checks (roadmap
    45 — text_quality.TextLayerRule): garbled or lexically implausible pages
    are demoted to OCR, and the finding + per-page scores are recorded in
    quality.json ("rules" + "text_scores"). The finished Markdown is scored
    at book level (roadmap 47 — book_quality.BookQualityRule): books below
    the threshold flag in quality.json and join the reprocessing queue
    (.reprocess.jsonl). Hybrid
    PDFs are supported: text pages use the layer, image pages get OCR'd, and
    the merged Markdown is written in document order. The chosen mode per
    page is recorded in quality.json ("page_modes" + "mode_summary").

    Args:
        pdf_path: Path to the input PDF.
        output_dir: Directory where OCR outputs will be written (markdown
            lands at <output_dir>/<stem>/<stem>.md).
        parallel: Client-side SURYA_INFERENCE_PARALLEL (0 = backend default).
        dpi: Image DPI (IMAGE_DPI_HIGHRES).
        cpu_cores: Number of CPU cores for CPU fallback.
        keep_alive: Whether to keep the inference server alive after OCR.
        progress_cb: Optional callable(fraction).
        lang: BCP-47 language tag (e.g. "fr"). surya_ocr has no language flag,
            so this is accepted and surfaced via the EPUB metadata — the
            OCR language itself is detected by the backend.
        page_range: Optional sorted 1-indexed page list — restricts OCR to
            those pages (converted to surya_ocr's 0-indexed --page_range).
            The fast path only decides within this set.
        force_ocr: Skip the born-digital decision and OCR every page.
        consensus: Opt-in cross-engine consensus gate (roadmap 37): OCR pages
            below the confidence floor or degenerate by repetition/length are
            re-transcribed with Tesseract; disagreements flag the page's blocks
            in quality.json ("consensus"). Best-effort — never blocks the run.
        layout: Opt-in layout-aware structure pass (roadmap 35): OCR'd pages
            are rendered from surya's own block labels and heading levels
            (boilerplate stripped, heading levels kept, lists rendered); the
            optional Docling refinement layer (layout extra) adds
            footnote/code/formula roles, predictions cached in the output
            directory. Recorded in quality.json ("layout"). Best-effort.
        deadline: Absolute per-book wall-time cap (roadmap 89). The OCR
            subprocess timeout is the tighter of the per-call (B45/B99) budget
            and the remaining wall time; when the wall time binds the attempt
            raises ``WallTimeAbandoned`` (an abandonment — no retry event),
            otherwise a per-call timeout is a normal failure. None = no cap.

    Returns:
        Path to the generated Markdown file, or None if OCR failed. Raises
        ``WallTimeAbandoned`` when the per-book wall-time cap binds (roadmap
        89) and ``ServerUnhealthy`` when the inference server is unhealthy at
        dispatch or wedges mid-attempt (roadmap 98 — the book is deferred,
        never failed).

    Mid-book checkpointing (roadmap 97): the OCR dispatch is chunked at
    ``CHECKPOINT_CHUNK_PAGES`` pages and each completed chunk persists its
    per-page results under ``<mdc_dir>/.checkpoint/`` (one JSON fragment per
    page + a manifest). A killed book (wall-time cap, manager kill, server
    wedge) resumes from its furthest completed page — the resume validates
    the manifest's page count against the source PDF (mismatch discards the
    checkpoint; undecidable keeps it) and dispatches only the pages without
    fragments. The checkpoint is consumed when the book completes.
    Chunk-boundary progress (roadmap 100): each completed chunk of a
    chunked book emits one ``[HEARTBEAT] in flight`` line through the
    installed ``set_progress_hook`` emitter (best-effort; no hook installed
    → silent), so a long book stays judgeable from the log alone.
    """
    stem = pdf_path.stem
    _bbox_warned.clear()  # reset per-run warning dedup for this PDF's stem
    mdc_dir = flat_md_path(output_dir, stem).parent
    mdc_dir.mkdir(parents=True, exist_ok=True)
    # Roadmap 97: the per-book checkpoint folder (mid-book resume state).
    ck_dir = _checkpoint_dir(mdc_dir)

    # Roadmap 57: era-aware gate bypass — a book published before the
    # archaic-vocabulary cliff (pre-1826) under-scores against the modern
    # reference, so the era-sensitive gates (the dictionary-hit demotion and
    # the book word-form flag) are suppressed for it. Best-effort: no or
    # undecidable date means the standard gates apply.
    archaic = is_archaic_era(pdf_path)
    if archaic:
        logger.info("Archaic era detected for %s — era-sensitive quality "
                    "gates bypassed (roadmap 57)", pdf_path.name)

    # ── Born-digital fast path (item 18) ─────────────────────────────────
    # Per-page decision: text layer vs OCR. modes None = no decision
    # possible (forced / unprobeable) → OCR everything as before. The fast
    # path only ever *removes* work; every fallback lands on full OCR.
    plan = _plan_pages(pdf_path, page_range, force_ocr)
    # Roadmap 45/46 state — filled when the fast path extracts text-layer
    # pages; merged into quality.json at the end of the run.
    text_rule_payload: dict[str, Any] | None = None
    text_findings: list[Finding] = []
    agree_payload: dict[str, Any] | None = None
    agree_findings: list[Finding] = []
    invisible_pages: set[int] = set()
    if plan is None:
        modes = None
        ocr_pages: list[int] | None = list(page_range) if page_range else None
        text_by_page: dict[int, str] = {}
    else:
        modes, invisible_pages = plan
        ocr_pages = sorted(p for p, m in modes.items() if m == "ocr")
        text_mode_pages = {q for q, m in modes.items() if m == "text"}
        # Structure-aware extraction (roadmap 34): headings/lists/tables from
        # the text layer, boilerplate stripped; per-page fallback to flat text
        # keeps the pre-item-34 contract (failed pages omitted -> demoted to OCR).
        text_by_page = extract_structured(pdf_path, sorted(text_mode_pages))
        # Pages whose text layer turned out empty/unreadable demote to OCR.
        for p in sorted(text_mode_pages - set(text_by_page)):
            modes[p] = "ocr"
            ocr_pages.append(p)
        # Roadmap 45: intrinsic quality score before trusting the text layer —
        # garbled encoding (U+FFFD > 10%) or lexical implausibility (dictionary
        # hit < 0.6 on a decidable page) demote the page to OCR; suspect-only
        # signals are recorded as flags. The book-level finding and the
        # per-page scores ride in quality.json ("rules" + "text_scores").
        if text_by_page:
            text_rule_payload = {"pages": dict(text_by_page), "scores": [],
                                 "archaic": archaic}
            text_findings = evaluate([TextLayerRule()], text_rule_payload)
            demoted = [e["page"] for e in text_rule_payload["scores"] if e["demote"]]
            for p in sorted(demoted):
                modes[p] = "ocr"
                ocr_pages.append(p)
                del text_by_page[p]
            if demoted:
                logger.info("Text-layer quality gate demoted %d page(s) to OCR for %s",
                            len(demoted), pdf_path.name)
        # Roadmap 46: sampled agreement cross-check — fresh Tesseract OCR vs
        # the existing layer. Provenance is not destiny (item-44 refinement):
        # an invisible layer that agrees is rescued to text mode, skipping its
        # OCR cost; a layer that disagrees is re-OCR'd. Best-effort — a failed
        # or undecidable check leaves the item-44/45 decisions standing.
        agree_pages = dict(text_by_page)
        agree_modes = {p: "text" for p in text_by_page}
        if invisible_pages:
            # Extract the invisible pages' layer text so the agreement gate —
            # not the render-mode label — decides whether to rescue them.
            inv_text = extract_structured(pdf_path, sorted(invisible_pages))
            agree_pages.update(inv_text)
            agree_modes.update({p: "invisible" for p in inv_text})
        if agree_pages:
            agree_payload = {"pages": agree_pages, "modes": agree_modes,
                             "pdf_path": pdf_path, "scores": []}
            agree_findings = evaluate([AgreementRule()], agree_payload)
            rescued: list[int] = []
            demoted_agree: list[int] = []
            for e in agree_payload["scores"]:
                p = e["page"]
                if e["rescue"]:
                    modes[p] = "text"
                    text_by_page[p] = agree_pages[p]
                    if p in ocr_pages:
                        ocr_pages.remove(p)
                    rescued.append(p)
                elif e["demote"]:
                    modes[p] = "ocr"
                    text_by_page.pop(p, None)
                    ocr_pages.append(p)
                    demoted_agree.append(p)
            ocr_pages.sort()
            if rescued or demoted_agree:
                logger.info("Agreement cross-check for %s: rescued %d invisible "
                            "page(s), demoted %d page(s) to OCR",
                            pdf_path.name, len(rescued), len(demoted_agree))
        if ocr_pages or text_by_page:
            logger.info("Born-digital fast path for %s: %d text-layer page(s), %d OCR page(s)",
                        pdf_path.name, len(text_by_page), len(ocr_pages))

    need_ocr = ocr_pages is None or len(ocr_pages) > 0
    results: dict[str, Any] | None = None

    if need_ocr:
        env = os.environ.copy()  # inherit process env, override tesseract/surya knobs
        if parallel > 0:
            env["SURYA_INFERENCE_PARALLEL"] = str(parallel)  # explicit worker count
        env["IMAGE_DPI_HIGHRES"] = str(dpi)  # render resolution for OCR input images
        if cpu_cores is not None:
            # Cap thread pools so CPU fallback doesn't oversubscribe cores
            env["OMP_NUM_THREADS"] = str(cpu_cores)
            env["MKL_NUM_THREADS"] = str(cpu_cores)
            env["OPENBLAS_NUM_THREADS"] = str(cpu_cores)
        env["SURYA_INFERENCE_KEEP_ALIVE"] = "true" if keep_alive else "false"

        ocr_path = surya_ocr_path()
        if ocr_path is None:
            logger.error("surya_ocr not found. Please install via conda.")
            return None

        # ── Roadmap 97: mid-book checkpointing ─────────────────────────────
        # Chunk the OCR dispatch so a killed book resumes from its furthest
        # completed page: every completed chunk persists its per-page results
        # as checkpoint fragments (<mdc_dir>/.checkpoint/), and a resume
        # dispatches only the pages without fragments. The wall-time cap turns
        # the redo into a continuation — an abandoned book still defers until
        # the cap is raised (item 89 semantics unchanged), then continues
        # instead of restarting from page 1.
        book_page_count = _pdf_page_count(pdf_path)
        ck_pages = _load_checkpoint(ck_dir, book_page_count)
        # The OCR pages this run's plan calls for: the fast-path subset when
        # decided; the whole book when the page count is known; None when
        # both are undecided/unprobeable (no range to chunk — single dispatch).
        if ocr_pages is not None:
            planned_ocr = list(ocr_pages)
        elif book_page_count:
            planned_ocr = list(range(1, book_page_count + 1))
        else:
            planned_ocr = None
        if planned_ocr is None:
            if ck_pages:
                logger.debug("Checkpoint ignored for %s — plan undecided and "
                             "page count unprobeable", pdf_path.name)
            dispatch_chunks: list[list[int] | None] = [None]  # whole book, no range
        else:
            rest = [p for p in planned_ocr if p not in ck_pages]
            if ck_pages and len(rest) < len(planned_ocr):
                logger.info("Checkpoint resume for %s: %d page(s) done, "
                            "%d remaining", pdf_path.name,
                            len(planned_ocr) - len(rest), len(rest))
            if not rest:
                dispatch_chunks = []          # every planned page is checkpointed
            elif len(planned_ocr) <= CHECKPOINT_CHUNK_PAGES:
                dispatch_chunks = [rest]      # one dispatch — today's shape
            else:
                dispatch_chunks = [rest[i:i + CHECKPOINT_CHUNK_PAGES]
                                   for i in range(0, len(rest), CHECKPOINT_CHUNK_PAGES)]
        # Checkpointed pages within this run's scope seed the merged results
        # (a page_range subset never pulls in out-of-scope fragments).
        scope = set(planned_ocr or [])
        merged: dict[str, Any] | None = (
            {stem: [ck_pages[p] for p in sorted(ck_pages) if p in scope]}
            if ck_pages else None)
        # Roadmap 100: in-flight page counters for the chunk-boundary
        # progress hook — checkpointed pages in scope seed the done count
        # (a resumed book reports its resumed position, not zero); the
        # total is this run's planned OCR pages (a None plan means a
        # single dispatch, so no boundary lines fire).
        done_pages = len(scope & set(ck_pages))
        total_pages = len(planned_ocr) if planned_ocr is not None else 0

        # Scale the timeout with the OCR workload (B45): the planned OCR page
        # count when the fast path decided; else the book's own page count
        # (None degrades to the floor — the timeout never gates on a probe).
        n_ocr_pages = len(ocr_pages) if ocr_pages else (book_page_count or 0)
        # Roadmap 98: server health guard — probe the inference server before
        # dispatch. A dead/hung server defers the book with a clear report
        # instead of burning wall time on a doomed attempt; the guard never
        # kills the server (the restart follows the huge-book rule, roadmap 94).
        # A cold start (no keep-alive server recorded) is healthy — surya
        # spawns one on demand and the first book absorbs the model-load cost.
        # B100: probe only when there is something to dispatch — a fully
        # checkpointed book (dispatch_chunks == []) completes from its
        # fragments with zero OCR, so a dead server must not defer it; the
        # wall-time cap already does not gate the zero-dispatch case (its
        # check lives inside the chunk loop), so this makes the gating
        # consistent: both caps bind attempts, not books that need none.
        if dispatch_chunks:
            healthy, detail = server_health_check()
            if not healthy:
                logger.warning("Surya server unhealthy — deferring %s: %s",
                               pdf_path.name, detail)
                raise ServerUnhealthy(f"{pdf_path.name}: {detail}")
        # --page_range is passed when the run has an explicit page set (the
        # fast-path subset — today's shape) or when the chunk is a strict
        # subset of the full-book dispatch (roadmap 97 chunking). A single
        # chunk covering the whole book keeps today's flag-free shape.
        def _needs_range(chunk: list[int] | None) -> bool:
            """Whether this chunk's dispatch carries an explicit --page_range."""
            return (ocr_pages is not None
                    or (planned_ocr is not None and chunk is not None
                        and chunk != planned_ocr))

        # In-book monitor: the same guard runs periodically while the OCR
        # subprocess is alive — a server that dies or wedges mid-book defers
        # the attempt instead of failing it opaquely. One monitor spans the
        # book's chunks (roadmap 97) — the wedge verdict is per attempt.
        monitor = ServerMonitor()
        # Roadmap 132: anchor the book's in-flight time at the OCR dispatch
        # point (after the item-98 health check above — a deferred book never
        # anchors; the frozen predicate's subject). The anchor clears in the
        # finally below when the attempt ends — every exit path (success,
        # failure returns, wall-time abandonment) — so a completed or failed
        # book never reads frozen, and a book wedged before its first chunk
        # boundary still anchors and fires the predicate (the prototype's
        # blind spot — the progress hook only fires above the chunk size).
        if _liveness_tracker is not None:
            try:
                _liveness_tracker.note_book_start(pdf_path.name)
            except Exception:
                logger.debug("liveness book-start note failed", exc_info=True)
        try:
            for chunk in dispatch_chunks:
                cmd = [ocr_path, str(pdf_path), "--output_dir", str(output_dir)]
                if chunk is not None and _needs_range(chunk):
                    # surya_ocr takes a 0-indexed comma string; our pages are 1-indexed.
                    cmd += ["--page_range", pages_to_surya_string(chunk)]
                if keep_alive:
                    cmd.append("--keep_server")  # leave OCR server running for batch efficiency

                logger.info("Running surya_ocr: %s", " ".join(cmd))

                # Per-chunk B45 budget: the chunk's page count; a None chunk
                # (undecided plan) degrades to the book-level budget.
                base_timeout = ocr_timeout_seconds(len(chunk) if chunk else n_ocr_pages)
                # Per-book wall-time cap (roadmap 89): the effective timeout is the
                # tighter of the per-call (B45/B99) budget and the remaining wall time,
                # so one owner bounds the whole attempt exactly under --jobs > 1 with no
                # cross-thread kill race. A wall-bound timeout is an abandonment
                # (WallTimeAbandoned — no retry event); a per-call timeout stays a normal
                # failure that consumes a retry. The check re-runs before every chunk —
                # the cap can expire between chunks, and the checkpointed pages of
                # the attempt survive either way (roadmap 97).
                wall_remaining = (deadline - time.time()) if deadline is not None else None
                if wall_remaining is not None and wall_remaining <= 0:
                    raise WallTimeAbandoned(f"{pdf_path.name}: wall-time cap spent before OCR")
                timeout = min(base_timeout, wall_remaining) if wall_remaining is not None else base_timeout
                wall_bound = wall_remaining is not None and wall_remaining < base_timeout
                try:
                    # Any: the local is rebound to the unwrapped output text below
                    # (the tuple is dead after `output = output[0]`).
                    output: Any = _run_ocr_subprocess(cmd, env, pdf_path.name, timeout=timeout,
                                                      health_probe=monitor.check)
                except subprocess.TimeoutExpired:
                    # Wall-bound timeout -> abandon (roadmap 89, no retry event);
                    # per-call timeout -> normal failure (the B45/B99 budget expired).
                    if wall_bound:
                        raise WallTimeAbandoned(
                            f"{pdf_path.name}: wall-time cap exceeded during OCR") from None
                    return None
                if output is None:
                    return None
                if output[1] != 0:
                    logger.warning("surya_ocr exit code %d: %s", output[1], output[0].strip())
                    return None
                logger.info("surya_ocr succeeded for %s", pdf_path.name)
                output = output[0]

                # results.json lands at <output_dir>/<stem>/results.json — every
                # chunk invocation overwrites it; read it before the next dispatch.
                results_json = mdc_dir / "results.json"
                if not results_json.exists():
                    logger.error("surya_ocr output not found: %s", results_json)
                    return None

                try:
                    with open(results_json, encoding="utf-8") as f:
                        chunk_results = json.load(f)
                except Exception as e:
                    logger.error("Failed to parse results.json for %s: %s", pdf_path.name, e)
                    return None

                # surya_ocr renumbers results pages 1..N within the range; shift them back
                # to original page numbers so images/quality/markdown reflect the source.
                if chunk is not None and _needs_range(chunk):
                    # results pages are numbered 1..N in processed order; map them back to
                    # the original PDF page numbers (results list order == processed order).
                    _remap_page_numbers(chunk_results, stem, chunk)

                chunk_pages = chunk_results.get(stem) or []
                if merged is None:
                    merged = {stem: []}
                merged[stem].extend(chunk_pages)
                # Persist the completed chunk (roadmap 97 — B101): EVERY
                # completed chunk persists its per-page results, not only the
                # multi-chunk case. Under the old `len(dispatch_chunks) > 1`
                # gate a single-chunk-remainder resume (e.g. 50/60 checkpointed,
                # 10 left) completed that chunk without persisting it; a kill
                # between chunk completion and the Markdown write (quality pass +
                # image extraction + md write run after the loop) lost the
                # chunk's work and the next resume redid those pages. The
                # completion consumption (rmtree) still deletes the folder when
                # the book finishes, so a fresh single-dispatch run ends exactly
                # as before.
                _save_checkpoint(ck_dir, chunk_pages, book_page_count)
                done_pages += len(chunk) if chunk is not None else 0
                # Roadmap 132: one response event per completed chunk — every
                # book shape, single-dispatch included (the progress hook below
                # fires only above the chunk size; the liveness record covers
                # both) — best-effort (a raising tracker never kills the book;
                # same swallow-own-errors contract as the hook).
                if _liveness_tracker is not None:
                    try:
                        _liveness_tracker.note_chunk(pdf_path.name, done_pages, total_pages)
                    except Exception:
                        logger.debug("liveness chunk note failed", exc_info=True)
                # Roadmap 100: one in-flight progress line per completed chunk
                # boundary — multi-chunk runs only (a single dispatch has no
                # boundary to report) — through the installed hook (best-effort —
                # a raising emitter never kills the book; same
                # swallow-own-errors contract as the heartbeat thread).
                if len(dispatch_chunks) > 1 and _progress_hook is not None:
                    try:
                        _progress_hook(
                            f"[HEARTBEAT] in flight: {pdf_path.name} — "
                            f"{done_pages}/{total_pages} pages OCR'd")
                    except Exception:
                        logger.debug("chunk progress emission failed",
                                     exc_info=True)
        finally:
            # Roadmap 132: clear the in-flight anchor — the attempt ended
            # (success or failure); the record must not keep reporting it as
            # in flight (the next book anchors fresh at its own dispatch).
            if _liveness_tracker is not None:
                try:
                    _liveness_tracker.note_book_done(pdf_path.name)
                except Exception:
                    logger.debug("liveness book-done note failed", exc_info=True)
        results = merged

    images = extract_block_images(results or {}, stem, pdf_path, mdc_dir, dpi) if results else {}

    # ── Opt-in layout pass (roadmap 35) ──────────────────────────────────
    # surya's own block labels and heading levels restructure the OCR'd
    # pages (boilerplate stripped, heading levels kept, lists rendered).
    # The optional Docling refinement layer adds footnote/code/formula
    # roles; predictions cache in the output directory. Best-effort: a
    # failed annotation layer degrades to the surya-structure core, which
    # never fails. Born-digital pages are untouched (item 34 covers them).
    layout_annotations: dict[int, list[dict[str, Any]]] | None = None
    heights: dict[int, float] = {}
    if layout and results:
        try:
            ocr_page_list = sorted(p.get("page", 0)
                                   for p in (results or {}).get(stem) or [])
            heights = page_heights_pt(pdf_path)
            layout_annotations = annotate_pages(pdf_path, ocr_page_list, cache_dir=mdc_dir)
        except Exception as e:
            logger.warning("Layout annotation pass failed for %s: %s", pdf_path.name, e)
            layout_annotations = None

    # ── Merge text-layer pages and OCR pages in document order ───────────
    # OCR pages render via the per-page path selected by the layout flag;
    # text-layer pages contribute their extracted text verbatim.
    page_texts: dict[int, str] = dict(text_by_page)
    layout_stats: dict[str, Any] | None = None
    for page in (results or {}).get(stem) or []:
        if layout:
            pno = page.get("page", 0)
            items = (layout_annotations or {}).get(pno)
            roles = refine_roles(page, items, heights.get(pno), dpi)
            rendered, stats = render_page(page, images, roles)
            if layout_stats is None:
                layout_stats = {"annotations": layout_annotations is not None, "pages": 0}
                layout_stats.update({k: 0 for k in stats})
            layout_stats["pages"] += 1
            for k, v in stats.items():
                layout_stats[k] = layout_stats.get(k, 0) + v
        else:
            rendered = _page_markdown(page, images)
        if rendered:
            page_texts[page.get("page", 0)] = rendered

    # ── Opt-in consensus gate (roadmap 37) ───────────────────────────────
    # Re-transcribes the least-trusted OCR pages (low mean confidence or
    # degenerate text) with Tesseract; disagreements flag the page's blocks
    # in quality.json. Annotation only — the Markdown keeps the primary
    # engine's text. Best-effort: a failed pass never blocks the conversion.
    consensus_report: dict[str, Any] | None = None
    if consensus and results:
        try:
            consensus_report = consensus_check(results, stem, pdf_path, dpi,
                                               page_texts=page_texts)
        except Exception as e:
            logger.warning("Consensus pass failed for %s: %s", pdf_path.name, e)

    parts = [page_texts[p] for p in sorted(page_texts) if page_texts[p]]
    markdown = "\n\n".join(parts) + ("\n" if parts else "")
    if not markdown.strip():
        logger.error("Empty markdown generated for %s", pdf_path.name)
        return None

    md_file = mdc_dir / f"{stem}.md"
    try:
        md_file.write_text(markdown, encoding="utf-8")
    except Exception as e:
        logger.error("Failed to write markdown for %s: %s", pdf_path.name, e)
        return None
    # Roadmap 97: the checkpoint is consumed when the book completes — the
    # fragments and manifest are resume state for an unfinished book only.
    if ck_dir.is_dir():
        shutil.rmtree(ck_dir, ignore_errors=True)

    # B2: emit per-file quality report (low-confidence blocks with page + bbox)
    # Item 18: the per-page chosen mode (text layer vs OCR) rides along.
    try:
        quality = quality_report(results or {}, stem)
        if modes is not None:
            recorded = modes
        elif page_range:
            # Forced/unprobeable with a known page set: every requested page OCR'd.
            recorded = {p: "ocr" for p in page_range}
        else:
            # Forced/unprobeable, page count unknown: record what was processed.
            recorded = {p.get("page", 0): "ocr" for p in (results or {}).get(stem) or []}
        quality["page_modes"] = [{"page": p, "mode": m} for p, m in sorted(recorded.items())]
        quality["mode_summary"] = {
            "text": sum(1 for m in recorded.values() if m == "text"),
            "ocr": sum(1 for m in recorded.values() if m == "ocr"),
        }
        if text_rule_payload is not None:
            # Roadmap 45: the text-layer quality rule's book-level finding and
            # the per-page score records.
            merge_findings(quality, text_findings)
            quality["text_scores"] = text_rule_payload["scores"]
        if agree_payload is not None:
            # Roadmap 46: the agreement cross-check's book-level finding and
            # per-page score records; a FAIL aggregate queues the book for
            # full-OCR reprocessing (reason "agreement-fail").
            merge_findings(quality, agree_findings)
            quality["agreement_scores"] = agree_payload["scores"]
            for af in agree_findings:
                if af.verdict == VERDICT_FAIL:
                    append_reprocess_queue(output_dir, pdf_path,
                                           {"agreement": af.score},
                                           reason="agreement-fail")
                    logger.warning("Agreement re-OCR flag for %s: %s",
                                   pdf_path.name, af.detail)
                    break
        # Roadmap 47: book-level quality score (OCRQA-style) — is this run's
        # output acceptable? The finished Markdown is scored against the
        # reference vocabulary; books below the threshold flag in quality.json
        # and join the run's reprocessing queue (.reprocess.jsonl), which
        # item 48 (LM correction) and full-OCR reprocessing consume.
        book_payload: dict[str, Any] = {"text": md_file.read_text(encoding="utf-8"),
                                        "archaic": archaic}
        book_findings = evaluate([BookQualityRule()], book_payload)
        merge_findings(quality, book_findings)
        for bf in book_findings:
            if bf.verdict == VERDICT_FLAG:
                append_reprocess_queue(output_dir, pdf_path, book_payload["metrics"])
                logger.warning("Book quality flag for %s: %s", pdf_path.name, bf.detail)
                break
        if consensus_report is not None:
            # Roadmap 37: the consensus gate's findings ride in the same file.
            quality["consensus"] = consensus_report
        if layout_stats is not None:
            # Roadmap 35: what the layout pass did per conversion.
            quality["layout"] = layout_stats
        (mdc_dir / "quality.json").write_text(json.dumps(quality, indent=2), encoding="utf-8")
    except Exception as e:
        logger.warning("Failed to write quality report for %s: %s", pdf_path.name, e)

    if progress_cb is not None:
        try:
            progress_cb(1.0)  # report completion fraction
        except Exception:
            logger.debug("progress_cb raised", exc_info=True)

    logger.info("OCR output: %s", md_file.relative_to(output_dir))
    return md_file


class SuryaBackend:
    """OCRBackend implementation wrapping surya_ocr (Surya 2.5)."""

    name = "surya"

    def is_available(self) -> bool:
        """True when surya_ocr is resolvable in the conda env."""
        return ensure_surya_ocr()

    def run(
        self,
        pdf_path: Path,
        output_dir: Path,
        *,
        parallel: int,
        dpi: int,
        cpu_cores: int | None = None,
        keep_alive: bool = True,
        progress_cb: Callable[[float], None] | None = None,
        lang: str | None = None,
        page_range: list[int] | None = None,
        force_ocr: bool = False,
        consensus: bool = False,
        layout: bool = False,
        deadline: float | None = None,
    ) -> Path | None:
        """Run surya_ocr via the backend wrapper.

        consensus opts into the cross-engine consensus gate (roadmap 37):
        low-confidence/degenerate pages get a Tesseract re-transcription and
        disagreements are flagged in quality.json. layout opts into the
        layout-aware structure pass (roadmap 35): OCR'd pages are rendered
        from surya's own block labels/levels with the optional Docling
        refinement layer.

        deadline is the absolute per-book wall-time cap (roadmap 89): the OCR
        attempt is bounded by it, raising ``WallTimeAbandoned`` when it binds.
        The server health guard (roadmap 98) raises ``ServerUnhealthy`` when
        the inference server is dead/hung at dispatch or wedges mid-attempt —
        the book is deferred, never failed.
        """
        return run_surya_single(
            pdf_path,
            output_dir,
            parallel,
            dpi,
            cpu_cores,
            keep_alive,
            progress_cb,
            lang,
            page_range,
            force_ocr=force_ocr,
            consensus=consensus,
            layout=layout,
            deadline=deadline,
        )


def _auto_parallel() -> int:
    """Detected inference-worker count for the current machine."""
    from .ocr import auto_parallel_for
    return auto_parallel_for("surya")


def process_batch(
    pdf_files: list[Path],
    output_dir: Path,
    parallel: int,
    dpi: int,
    cpu_cores: int | None = None,
) -> list[tuple[Path, Path | None]]:
    """Process a batch of PDFs with surya_ocr (sequentially)."""
    # PDFs are processed strictly sequentially (GPU-bound); the old chunk
    # split bought nothing but a no-op grouping, so it is gone.
    results: list[tuple[Path, Path | None]] = []
    for pdf in pdf_files:
        result = run_surya_single(pdf, output_dir, parallel, dpi, cpu_cores)
        if result is not None and result.exists():
            results.append((pdf, result))
        else:
            logger.error("Failed to process: %s", pdf.name)
    return results


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Run OCR with surya_ocr")
    parser.add_argument("pdf_path", type=Path, help="Path to the input PDF")
    parser.add_argument("--output_dir", type=Path, required=True, help="Output directory")
    add_ocr_args(parser, dpi_default=None)
    parser.add_argument("--cpu-cores", type=int, default=None, help="CPU cores (auto if omitted)")
    parser.add_argument("--no-keep-alive", action="store_true", help="Stop the inference server after this PDF")

    args = parser.parse_args()

    from .validation import check_cpu_cores, check_dpi, check_parallel
    try:
        # Validate explicit user overrides; only validate when provided
        if args.parallel:
            args.parallel = check_parallel(args.parallel)
        args.dpi = check_dpi(args.dpi) if args.dpi is not None else default_dpi()
        if args.cpu_cores is not None:
            args.cpu_cores = check_cpu_cores(args.cpu_cores)
        if not args.pdf_path.is_file():
            raise ValueError(f"pdf_path: not a file: {args.pdf_path}")
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)

    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    cpu_cores = args.cpu_cores or detect_cpu_cores()  # auto-detect when not provided
    parallel = args.parallel or _auto_parallel()       # auto-detect workers when 0/absent

    md_file = run_surya_single(
        args.pdf_path.resolve(),
        output_dir,
        parallel,
        args.dpi,
        cpu_cores,
        keep_alive=not args.no_keep_alive,
        force_ocr=args.force_ocr,
    )

    if md_file:
        print(f"Success: {md_file.relative_to(output_dir)}")
    else:
        print(f"Failed: {args.pdf_path.name}")
        sys.exit(1)
