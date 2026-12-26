"""Unlimited OCR backend — Baidu's Unlimited-OCR (vision-language OCR).

Implements the OCRBackend contract (see ocr.py): same interface as the surya
and easyocr backends; selected via `ocr_backend: unlimited_ocr` in settings.yml.
The model loads lazily on first run and is cached per process; a missing model
dependency, absent GPU, or inference failure all return None, matching the
backend contract.

Pipeline position: OCR stage, after the PDF is opened and before Markdown
export. Inputs: a PDF path and an output directory (parallel/dpi/cpu_cores/
keep_alive/progress_cb/page_range, mirroring the OCRBackend contract). Outputs:
a Markdown file at <output_dir>/<stem>/<stem>.md, or None on any failure.

Notes:
- GPU-only. The model is bf16, ~3B params, requires CUDA-capable torch
  (ROCm builds work via torch.cuda). `is_available()` checks torch + CUDA
  presence and lazy-imports transformers without loading weights.
- Multi-page documents are parsed in ONE request (infer_multi) where the model
  supports it, giving cross-page context; otherwise per-page `infer` is used
  with per-page chunks joined by blank lines. Single pages take the single-page
  path.
- `parallel`/`cpu_cores`/`keep_alive` are accepted for contract compatibility
  but unused — inference is serialized through the cached model.
"""

from __future__ import annotations

import logging
import os
import tempfile
from pathlib import Path

from .paths import flat_md_path

logger = logging.getLogger(__name__)

DEFAULT_MODEL = "baidu/Unlimited-OCR"

# Cached (tokenizer, model) per model name. Module-level so repeated runs in
# one process don't reload weights.
_MODEL_CACHE: dict[str, tuple] = {}


def _model_name() -> str:
    return os.environ.get("UNLIMITED_OCR_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL


def _load(model_name: str):
    """Load (tokenizer, model); cached. Returns None on failure."""
    cached = _MODEL_CACHE.get(model_name)
    if cached is not None:
        return cached
    try:
        import torch
        from transformers import AutoModel, AutoTokenizer
    except ImportError as e:
        logger.error("unlimited_ocr backend unavailable: %s", e)
        return None
    if not torch.cuda.is_available():
        logger.error("unlimited_ocr backend requires a CUDA-capable GPU")
        return None
    try:
        tokenizer = AutoTokenizer.from_pretrained(model_name, trust_remote_code=True)
        model = (
            AutoModel.from_pretrained(
                model_name, trust_remote_code=True, use_safetensors=True,
                torch_dtype=torch.bfloat16,
            )
            .eval()
            .cuda()
        )
    except Exception as e:
        logger.error("Failed to load %s: %s", model_name, e)
        return None
    _MODEL_CACHE[model_name] = (tokenizer, model)
    return tokenizer, model


def _render_pages(pdf_path: Path, output_dir: Path, dpi: int, page_range: list[int] | None):
    """Render pages to PNGs in a temp dir. Returns (paths, total_pages) or (None, n)."""
    try:
        import pypdfium2 as pdfium
    except ImportError:
        logger.error("unlimited_ocr backend requires pypdfium2")
        return None, 0
    try:
        doc = pdfium.PdfDocument(str(pdf_path))
    except Exception as e:
        logger.error("Could not open %s: %s", pdf_path.name, e)
        return None, 0
    total = len(doc)
    wanted = set(p - 1 for p in page_range) if page_range else None
    tmp = Path(tempfile.mkdtemp(prefix="unl_ocr_", dir=output_dir)) if output_dir.exists() else Path(tempfile.mkdtemp(prefix="unl_ocr_"))
    paths = []
    try:
        for i in range(total):
            if wanted is not None and i not in wanted:
                continue
            bitmap = doc[i].render(scale=dpi / 72.0)
            path = tmp / f"page_{i + 1:04d}.png"
            bitmap.to_pil().save(path)
            paths.append(path)
    except Exception as e:
        logger.warning("page render failed in %s: %s", pdf_path.name, e)
    finally:
        getattr(doc, "close", lambda: None)()
    return paths, total


class UnlimitedOcrBackend:
    """OCRBackend implementation wrapping Baidu's Unlimited-OCR model."""

    name = "unlimited_ocr"

    def is_available(self) -> bool:
        try:
            import pypdfium2  # noqa: F401
            import torch
            from transformers import AutoModel, AutoTokenizer  # noqa: F401
        except Exception:
            return False
        # Weights availability is not checked here — that needs a network fetch;
        # lazy failure at run() reports it.
        return torch.cuda.is_available()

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
        pdf_path = Path(pdf_path)
        if not pdf_path.exists():
            return None
        loaded = _load(_model_name())
        if loaded is None:
            return None
        tokenizer, model = loaded

        page_paths, _total = _render_pages(pdf_path, output_dir, dpi, page_range)
        if not page_paths:
            logger.error("unlimited_ocr: no pages rendered for %s", pdf_path.name)
            return None

        try:
            out_dir = str(page_paths[0].parent)
            if len(page_paths) == 1:
                text = model.infer(tokenizer, prompt="<image>\nExtract the text in the image. ", image_file=str(page_paths[0]), output_path=out_dir)
            elif hasattr(model, "infer_multi"):
                text, _ntok = model.infer_multi(tokenizer, prompt="<image>Multi page parsing.", image_files=[str(p) for p in page_paths], output_path=out_dir)
            else:
                chunks = []
                for p in page_paths:
                    try:
                        t = model.infer(tokenizer, prompt="<image>\nExtract the text in the image. ", image_file=str(p), output_path=str(page_paths[0].parent))
                        if t:
                            chunks.append(t)
                    except Exception as e:
                        logger.warning("unlimited_ocr page %s failed: %s", p.name, e)
                    if progress_cb is not None:
                        try:
                            progress_cb(len(chunks) / len(page_paths))
                        except Exception:
                            pass
                text = "\n\n".join(chunks)
        except Exception as e:
            logger.error("unlimited_ocr inference failed for %s: %s", pdf_path.name, e)
            return None
        finally:
            import shutil
            for p in page_paths:
                try:
                    p.unlink()
                except Exception:
                    pass
            tmp = page_paths[0].parent
            try:
                shutil.rmtree(tmp, ignore_errors=True)
            except Exception:
                pass

        if not text or not text.strip():
            logger.error("unlimited_ocr produced empty markdown for %s", pdf_path.name)
            return None

        stem = pdf_path.stem
        md_file = flat_md_path(output_dir, stem)
        md_file.parent.mkdir(parents=True, exist_ok=True)
        try:
            md_file.write_text(text, encoding="utf-8")
        except Exception as e:
            logger.error("Failed to write markdown for %s: %s", pdf_path.name, e)
            return None
        if progress_cb is not None:
            try:
                progress_cb(1.0)
            except Exception:
                pass
        return md_file


def _auto_parallel() -> int:
    from .ocr import auto_parallel_for
    return auto_parallel_for("unlimited_ocr")
