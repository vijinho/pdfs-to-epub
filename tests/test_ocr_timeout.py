"""Hermetic tests for the page-count-scaled OCR timeout (B45).

The fixed 1-hour OCR cap killed large dense scans — Egyptian Grammar
(682 pages) exceeded it on the macmini MLX backend (>3600 s; the same
book completes in 2003 s on k12 CUDA). Pins:

- ``ocr_timeout_seconds`` arithmetic (floor + per-page budget, boundaries),
- ``run_surya_single`` passes the scaled timeout to the OCR subprocess,
- an unprobeable PDF degrades to the floor (the timeout never gates on a
  failed page-count probe).
"""

from helpers import fake_ocr_writing_results, touch_pdf

import pdfs_to_epub.surya_worker as surya_worker
from pdfs_to_epub.surya_worker import ocr_timeout_seconds

# One-page OCR result shared by the integration tests (the worker only needs
# a parseable results.json to reach the Markdown stage).
_ONE_PAGE_RESULTS = {
    "big": [{"page": 1, "blocks": [
        {"label": "text", "reading_order": 0, "confidence": 0.9, "html": "hello"}]}],
    "doc": [{"page": 1, "blocks": [
        {"label": "text", "reading_order": 0, "confidence": 0.9, "html": "hello"}]}],
}


def test_ocr_timeout_floor_and_scaling():
    """Floor up to 360 pages; per-page budget above it."""
    assert ocr_timeout_seconds(0) == 3600
    assert ocr_timeout_seconds(120) == 3600      # library mean size
    assert ocr_timeout_seconds(360) == 3600      # boundary: 360 * 10 == floor
    assert ocr_timeout_seconds(361) == 3610
    assert ocr_timeout_seconds(682) == 6820      # Egyptian Grammar on macmini
    assert ocr_timeout_seconds(1088) == 10880    # library's largest book


def test_run_surya_single_passes_scaled_timeout(tmp_path, monkeypatch):
    """Integration: a 400-page OCR plan gets 4000 s (400 * 10), not the floor.

    The fast path is bypassed by injecting the page plan (400 OCR pages);
    the worker must scale the subprocess timeout with that workload.
    """
    pdf = touch_pdf(tmp_path / "big.pdf")
    out = tmp_path / "out"
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: "/fake/surya_ocr")
    seen: list = []
    seen_kw: list = []
    monkeypatch.setattr(
        surya_worker, "_plan_pages",
        lambda pdf_path, page_range, force_ocr: ({p: "ocr" for p in range(1, 401)}, set()))
    monkeypatch.setattr(
        surya_worker, "_run_ocr_subprocess",
        fake_ocr_writing_results(out, "big", _ONE_PAGE_RESULTS,
                                 seen=seen, seen_kw=seen_kw))

    md = surya_worker.run_surya_single(pdf, out, 1, 96, 4)
    assert md is not None
    assert len(seen) == 1
    assert seen_kw[0]["timeout"] == 4000.0


def test_unprobeable_pdf_degrades_to_timeout_floor(tmp_path, monkeypatch):
    """B45: when the page count cannot be probed (forced, unopenable file),
    the timeout degrades to the 1-hour floor — never gates on the probe."""
    pdf = touch_pdf(tmp_path / "doc.pdf")  # placeholder bytes — unopenable
    out = tmp_path / "out"
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: "/fake/surya_ocr")
    seen_kw: list = []
    monkeypatch.setattr(
        surya_worker, "_run_ocr_subprocess",
        fake_ocr_writing_results(out, "doc", _ONE_PAGE_RESULTS, seen_kw=seen_kw))

    md = surya_worker.run_surya_single(pdf, out, 1, 96, 4, force_ocr=True)
    assert md is not None
    assert seen_kw[0]["timeout"] == 3600.0