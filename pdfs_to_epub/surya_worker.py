"""Surya 2.5 OCR worker (surya_ocr CLI).

Handles the surya_ocr subprocess, environment variables, results.json parsing
and Markdown generation, and the <output_dir>/<stem>/<stem>.md layout. This is
the reference implementation of the OCRBackend interface (see ocr.py);
SuryaBackend is registered there as "surya". Module-level functions are
re-exported by __init__.py and imported directly by pipeline/tests.
"""

import json
import logging
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
from pathlib import Path

from .conda import ensure_surya_env, find_env_bin
from .cover import _write_png
from .hardware import detect_cpu_cores, detect_ram_mb, detect_vram_mb

logger = logging.getLogger(__name__)


def surya_ocr_path() -> str | None:
    """Return the absolute path to the surya_ocr executable.

    Tries:
      1. `which surya_ocr`
      2. Conda environment paths (miniconda, mambaforge, etc.)

    Returns:
        Absolute path to surya_ocr, or None if not found.
    """
    ocr_path = shutil.which("surya_ocr")
    if ocr_path:
        return ocr_path

    env_bin = find_env_bin()
    if env_bin is not None:
        candidate = env_bin / "surya_ocr"
        if candidate.exists():
            logger.info("Found surya_ocr at: %s", candidate)
            return str(candidate)

    logger.info("surya_ocr not found in PATH or conda env")
    return None


def ensure_surya_ocr() -> bool:
    """Ensure surya_ocr is available in PATH."""
    return ensure_surya_env()




# Inline tags kept in Markdown output (A2). Everything else is stripped.
_KEEP_INLINE_TAGS = {"b", "i", "sup", "sub", "em", "strong"}
_TAG_RE = re.compile(r"<(/?)([a-zA-Z][a-zA-Z0-9]*)((?:\s[^<>]*)?)>")


def _filter_inline_tags(html: str) -> str:
    """Keep only inline tags in _KEEP_INLINE_TAGS; strip every other tag."""

    def _repl(m):
        closing, tag = m.group(1), m.group(2).lower()
        if tag not in _KEEP_INLINE_TAGS:
            return ""
        if closing:
            return f"</{tag}>"
        if m.group(0).rstrip().endswith("/>"):
            return f"<{tag}/>"
        return f"<{tag}>"

    return _TAG_RE.sub(_repl, html)


def _clean_block_html(html: str) -> str:
    """Normalize a text/heading block's HTML; fall back to tag-stripping.

    Keeps only the inline tags listed in _KEEP_INLINE_TAGS (A2); all other
    tags are stripped in both the parser and the fallback path.
    """
    try:
        from surya.inference.parsers import clean_block_html
        cleaned = clean_block_html(html)
    except Exception:
        logger.debug("clean_block_html unavailable, falling back to tag strip", exc_info=True)
        cleaned = html
    return _filter_inline_tags(cleaned).strip()


def quality_report(results: dict, stem: str, threshold: float = 0.80) -> dict:
    """Aggregate per-block confidence into a quality report (B2).

    Returns a dict with stem, threshold, total_blocks, low_count and a list
    of low-confidence blocks (page + bbox + reading_order + label + confidence).
    """
    pages = results.get(stem) or []
    total = 0
    low = []
    for page in pages:
        pno = page.get("page", 0)
        for b in page.get("blocks", []):
            if b.get("skipped") or b.get("error"):
                continue
            conf = b.get("confidence")
            if conf is None:
                continue
            total += 1
            if conf < threshold:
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


def extract_block_images(results: dict, stem: str, pdf_path: Path, mdc_dir: Path, dpi: int = 96) -> dict:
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
    images: dict = {}
    try:
        import pypdfium2 as pdfium
    except ImportError:
        logger.warning("pypdfium2 not available — skipping block images")
        return images
    pdf_path = Path(pdf_path)
    if not pdf_path.exists():
        return images
    try:
        doc = pdfium.PdfDocument(str(pdf_path))
    except Exception as e:
        logger.warning("Could not open %s for image extraction: %s", pdf_path.name, e)
        return images
    scale = dpi / 72.0
    images_dir = Path(mdc_dir) / "images"
    for page in results.get(stem) or []:
        pno = page.get("page", 0)
        if not pno or pno < 1 or pno > len(doc):
            continue
        page_blocks = [b for b in page.get("blocks", [])
                       if (b.get("label") or "").lower() in _IMAGE_LABELS
                       and not b.get("error")]
        if not page_blocks:
            continue
        try:
            bitmap = doc[pno - 1].render(scale=scale)
        except Exception as e:
            logger.warning("Could not render page %d of %s: %s", pno, pdf_path.name, e)
            continue
        # Calibrate the bbox space from the page's image_bbox so the crop is
        # correct regardless of the dpi surya ran at (96-DPI pixels by default).
        image_bbox = page.get("image_bbox") or []
        ib_w = image_bbox[2] if len(image_bbox) == 4 else 0
        bbox_scale = (bitmap.width / ib_w) if ib_w and ib_w > 0 else (dpi / 96.0)
        for b in page_blocks:
            bbox = b.get("bbox")
            if not bbox or len(bbox) != 4:
                continue
            x0, y0, x1, y1 = bbox
            w, h = x1 - x0, y1 - y0
            if w <= 0 or h <= 0:
                continue
            # surya's bbox can run a few px short of the actual framed image —
            # pad the window (clamped to the page) so edges are never clipped.
            pad = max(4, round(0.02 * max(w, h)))
            px = max(0, int((x0 - pad) * bbox_scale))
            py = max(0, int((y0 - pad) * bbox_scale))
            pw = min(int((w + 2 * pad) * bbox_scale), bitmap.width - px)
            ph = min(int((h + 2 * pad) * bbox_scale), bitmap.height - py)
            if pw <= 0 or ph <= 0:
                continue
            # Rows are padded to stride — reassemble contiguous rows.
            raw = bytearray()
            for row in range(ph):
                base = (py + row) * bitmap.stride + px * 3
                raw.extend(bytes(bitmap.buffer)[base: base + pw * 3])
            images_dir.mkdir(parents=True, exist_ok=True)
            rel = f"images/p{pno}_{b.get('reading_order', 0)}.png"
            try:
                _write_png(images_dir / f"p{pno}_{b.get('reading_order', 0)}.png", bytes(raw), pw, ph)
                images[(pno, b.get("reading_order", 0))] = rel
            except Exception as e:
                logger.warning("Could not render block %s page %d: %s", b.get("label"), pno, e)
    return images


def _markdown_from_results(results: dict, stem: str, images: dict | None = None) -> str:
    """Convert a results.json payload (keyed by stem) into Markdown text.

    Picture/Diagram blocks become `![alt](images/….png)` embeds via the
    optional `images` map from extract_block_images (keyed (page, reading_order));
    blocks without a rendered image are dropped silently.
    """
    pages = results.get(stem) or []
    out_parts: list[str] = []
    for page in sorted(pages, key=lambda p: p.get("page", 0)):
        pno = page.get("page", 0)
        blocks = sorted(page.get("blocks", []), key=lambda b: b.get("reading_order", 0))
        for b in blocks:
            label = (b.get("label") or "").lower()
            if label in _IMAGE_LABELS:
                # Picture/Diagram blocks are skipped by the OCR stage by design;
                # still emit them when an image was rendered.
                if b.get("error"):
                    continue
                if images is None:
                    continue
                rel = images.get((pno, b.get("reading_order", 0)))
                if rel:
                    out_parts.append(f"![page {pno} image]({rel})")
                continue
            if b.get("skipped") or b.get("error"):
                continue
            html = (b.get("html") or "").strip()
            if not html:
                continue
            if label in ("table", "equation"):
                # tables and math arrive as inline HTML; pass through verbatim
                out_parts.append(html)
            else:
                text = _clean_block_html(html)
                if not text:
                    continue
                if label in ("sectionheader", "pageheader", "header"):
                    out_parts.append(f"# {text}")
                else:
                    out_parts.append(text)
    return "\n\n".join(out_parts) + ("\n" if out_parts else "")


def run_surya_single(
    pdf_path: Path,
    output_dir: Path,
    parallel: int,
    dpi: int,
    cpu_cores: int | None = None,
    keep_alive: bool = True,
    progress_cb=None,
    lang: str | None = None,
) -> Path | None:
    """Run surya_ocr on a single PDF file.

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

    Returns:
        Path to the generated Markdown file, or None if OCR failed.
    """
    env = os.environ.copy()
    if parallel > 0:
        env["SURYA_INFERENCE_PARALLEL"] = str(parallel)
    env["IMAGE_DPI_HIGHRES"] = str(dpi)
    if cpu_cores is not None:
        env["OMP_NUM_THREADS"] = str(cpu_cores)
        env["MKL_NUM_THREADS"] = str(cpu_cores)
        env["OPENBLAS_NUM_THREADS"] = str(cpu_cores)
    env["SURYA_INFERENCE_KEEP_ALIVE"] = "true" if keep_alive else "false"

    ocr_path = surya_ocr_path()
    if ocr_path is None:
        logger.error("surya_ocr not found. Please install via conda.")
        return None

    stem = pdf_path.stem
    mdc_dir = output_dir / stem
    mdc_dir.mkdir(parents=True, exist_ok=True)

    cmd = [ocr_path, str(pdf_path), "--output_dir", str(output_dir)]
    if keep_alive:
        cmd.append("--keep_server")

    logger.info("Running surya_ocr: %s", " ".join(cmd))

    proc = None
    try:
        proc = subprocess.Popen(
            cmd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            start_new_session=True,
        )
        output_lines: list[str] = []

        def _reader_thread():
            """Drain stdout line-by-line into output_lines."""
            try:
                for line in proc.stdout:
                    output_lines.append(line)
            except Exception:
                pass

        t = threading.Thread(target=_reader_thread, daemon=True)
        t.start()
        try:
            proc.wait(timeout=3600)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
            try:
                if proc.stdout:
                    while True:
                        line = proc.stdout.readline()
                        if not line:
                            break
                        output_lines.append(line)
            except Exception:
                pass
            try:
                proc.wait(timeout=10)
            except Exception:
                pass
            t.join(timeout=5)
            logger.warning("surya_ocr timed out after 1 hour for %s", pdf_path.name)
            return None
        t.join(timeout=5)

        output = "".join(output_lines)
        if proc.returncode != 0:
            logger.warning("surya_ocr exit code %d: %s", proc.returncode, output.strip())
            return None

        logger.info("surya_ocr succeeded for %s", pdf_path.name)
    except FileNotFoundError:
        logger.error("Error: surya_ocr executable not found")
        return None
    except Exception as e:
        logger.error("surya_ocr error: %s", e)
        return None

    # results.json lands at <output_dir>/<stem>/results.json
    results_json = mdc_dir / "results.json"
    if not results_json.exists():
        logger.error("surya_ocr output not found: %s", results_json)
        return None

    try:
        with open(results_json, encoding="utf-8") as f:
            results = json.load(f)
    except Exception as e:
        logger.error("Failed to parse results.json for %s: %s", pdf_path.name, e)
        return None

    images = extract_block_images(results, stem, pdf_path, mdc_dir, dpi)
    markdown = _markdown_from_results(results, stem, images)
    if not markdown.strip():
        logger.error("Empty markdown generated for %s", pdf_path.name)
        return None

    md_file = mdc_dir / f"{stem}.md"
    try:
        md_file.write_text(markdown, encoding="utf-8")
    except Exception as e:
        logger.error("Failed to write markdown for %s: %s", pdf_path.name, e)
        return None

    # B2: emit per-file quality report (low-confidence blocks with page + bbox)
    try:
        quality = quality_report(results, stem)
        (mdc_dir / "quality.json").write_text(json.dumps(quality, indent=2), encoding="utf-8")
    except Exception as e:
        logger.warning("Failed to write quality report for %s: %s", pdf_path.name, e)

    if progress_cb is not None:
        try:
            progress_cb(1.0)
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
        progress_cb=None,
        lang: str | None = None,
    ) -> Path | None:
        """Run surya_ocr via the backend wrapper."""
        return run_surya_single(
            pdf_path,
            output_dir,
            parallel,
            dpi,
            cpu_cores,
            keep_alive,
            progress_cb,
            lang,
        )


def _auto_parallel() -> int:
    """Detected inference-worker count for the current machine."""
    from .hardware import auto_parallel
    return auto_parallel(detect_vram_mb(), detect_cpu_cores(), detect_ram_mb())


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
    results = []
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
    parser.add_argument("--parallel", type=int, default=0, help="Inference workers (0 = auto)")
    parser.add_argument("--dpi", type=int, default=96, help="OCR DPI")
    parser.add_argument("--cpu-cores", type=int, default=None, help="CPU cores (auto if omitted)")
    parser.add_argument("--no-keep-alive", action="store_true", help="Stop the inference server after this PDF")

    args = parser.parse_args()

    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    cpu_cores = args.cpu_cores or detect_cpu_cores()
    parallel = args.parallel or _auto_parallel()

    md_file = run_surya_single(
        args.pdf_path.resolve(),
        output_dir,
        parallel,
        args.dpi,
        cpu_cores,
        keep_alive=not args.no_keep_alive,
    )

    if md_file:
        print(f"Success: {md_file.relative_to(output_dir)}")
    else:
        print(f"Failed: {args.pdf_path.name}")
        sys.exit(1)
