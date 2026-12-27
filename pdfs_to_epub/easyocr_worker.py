"""EasyOCR backend — runs easyocr per page and emits Markdown.

Implements the OCRBackend contract (see ocr.py): same interface as the surya
backend; selected via `ocr_backend: easyocr` in settings.yml. easyocr is an
optional dependency — when it (or its native deps) is missing, is_available()
returns False and run() returns None, matching the backend contract.

Pipeline position: this worker sits at the OCR stage of the pdfs-to-epub
pipeline, after the PDF is opened and before Markdown export. Inputs: a PDF
path and an output directory (plus parallel/dpi/cpu_cores/keep_alive/
progress_cb/lang, mirroring the OCRBackend contract). Outputs: a Markdown
file at <output_dir>/<stem>/<stem>.md, or None on any failure (missing
dependency, unreadable PDF, empty OCR result, write failure) — the caller
treats None as "backend unavailable/failed" and falls through or surfaces the
error. `keep_alive`/`parallel`/`cpu_cores` are accepted for contract
compatibility but unused: easyocr is single-threaded, GPU-accelerated.
"""

from __future__ import annotations

import logging
from pathlib import Path

from .paths import flat_md_path

logger = logging.getLogger(__name__)

# Minimum confidence score for a detected text line to be kept.
# Lines below this threshold are almost always noise from the detector.
MIN_CONFIDENCE = 0.3


class EasyOcrBackend:
    """OCRBackend implementation wrapping easyocr."""

    name = "easyocr"

    def is_available(self) -> bool:
        """True when easyocr is importable."""
        try:
            import easyocr  # noqa: F401
        except Exception:
            # Import failure (or any native-lib error) means the backend must
            # be reported unavailable so callers can skip it without crashing.
            return False
        return True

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
        page_range: list[int] | None = None,
    ) -> Path | None:
        """Run easyocr over the PDF; write <output_dir>/<stem>/<stem>.md.

        Returns the Markdown path, or None on any failure (missing easyocr,
        missing pypdfium2, unreadable PDF, empty OCR result).

        Note: easyocr is single-threaded; it uses the GPU when torch reports CUDA available.
        `parallel`/`cpu_cores` are accepted for contract compatibility but
        are unused.
        """
        try:
            # Import lazily so the module imports fine when easyocr is absent.
            import easyocr
            import pypdfium2 as pdfium
            import torch
        except ImportError as e:
            logger.error("easyocr backend unavailable: %s", e)
            return None
        pdf_path = Path(pdf_path)
        if not pdf_path.exists():
            # Fail fast: no point touching the renderer for a missing input.
            return None
        try:
            # Open the PDF with pypdfium2 (lightweight renderer, no poppler needed).
            doc = pdfium.PdfDocument(str(pdf_path))
        except Exception as e:
            logger.error("Could not open %s: %s", pdf_path.name, e)
            return None

        stem = pdf_path.stem

        # Prefer the GPU when torch reports CUDA available (ROCm); fall back to
        # CPU if the GPU reader fails to initialize.
        use_gpu = torch.cuda.is_available()
        try:
            reader = easyocr.Reader([lang or "en"], gpu=use_gpu)
        except Exception as e:
            if not use_gpu:
                getattr(doc, "close", lambda: None)()
                logger.error("Failed to initialize easyocr: %s", e)
                return None
            logger.warning("GPU easyocr init failed (%s) — falling back to CPU", e)
            try:
                reader = easyocr.Reader([lang or "en"], gpu=False)
                use_gpu = False
            except Exception as e2:
                getattr(doc, "close", lambda: None)()
                logger.error("Failed to initialize easyocr: %s", e2)
                return None

        # Output layout: one subdirectory per PDF, holding the Markdown file.
        mdc_dir = flat_md_path(output_dir, stem).parent
        mdc_dir.mkdir(parents=True, exist_ok=True)

        try:
            pages_md: list[str] = []
            total = len(doc)
            wanted = set(p - 1 for p in page_range) if page_range else None  # 1-indexed in -> 0-indexed out
            for i in range(total):
                if wanted is not None and i not in wanted:
                    continue
                try:
                    # Render the page at the requested DPI (72.0 = 1x scale).
                    bitmap = doc[i].render(scale=dpi / 72.0)
                    w, h = bitmap.width, bitmap.height
                    stride = bitmap.stride
                    raw = bytes(bitmap.buffer)
                    # bitmap rows are BGR (stride-padded); easyocr wants contiguous RGB
                    import numpy as np
                    buf = np.frombuffer(raw, dtype=np.uint8).reshape(h, stride)
                    bgr = buf[:, : w * 3].reshape(h, w, 3)
                    rgb = np.ascontiguousarray(bgr[:, :, ::-1])
                    try:
                        results = reader.readtext(rgb)
                    except Exception as e:
                        msg = str(e).lower()
                        if use_gpu and ("out of memory" in msg or "hip" in msg or "cuda" in msg):
                            logger.warning("GPU OCR failed (%s) — falling back to CPU", e)
                            reader = easyocr.Reader([lang or "en"], gpu=False)
                            use_gpu = False
                            results = reader.readtext(rgb)
                        else:
                            raise
                    lines = []
                    for _bbox, text, conf in results:
                        # Drop low-confidence detections — typically detector noise
                        if conf is not None and conf < MIN_CONFIDENCE:
                            continue
                        lines.append(text)
                    if lines:
                        # Per-page Markdown chunk; pages joined with a blank line.
                        pages_md.append("\n".join(lines))
                    if progress_cb is not None:
                        try:
                            # Progress is a best-effort callback; never fail the page over it.
                            progress_cb((i + 1) / total)
                        except Exception:
                            pass
                except Exception as e:
                    # Per-page failure is non-fatal: log and continue with remaining pages
                    logger.warning("easyocr page %d failed: %s", i + 1, e)
                    continue

            markdown = "\n\n".join(pages_md)
            if not markdown.strip():
                # Nothing recovered from any page — treat as failure for the caller.
                logger.error("Empty markdown produced by easyocr for %s", pdf_path.name)
                return None

            md_file = mdc_dir / f"{stem}.md"
            try:
                # Write the final Markdown; UTF-8 keeps OCR text portable.
                md_file.write_text(markdown, encoding="utf-8")
            except Exception as e:
                logger.error("Failed to write markdown for %s: %s", pdf_path.name, e)
                return None
        finally:
            getattr(doc, "close", lambda: None)()
        return md_file


def _auto_parallel() -> int:
    # EasyOCR is effectively serial; report 1 so callers don't over-subscribe.
    from .ocr import auto_parallel_for
    return auto_parallel_for("easyocr")
