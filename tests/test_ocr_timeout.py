"""Hermetic tests for the page-count-scaled OCR timeout (B45/B99).

The fixed 1-hour OCR cap killed large dense scans — Egyptian Grammar
(682 pages) exceeded it on the macmini MLX backend (>3600 s; the same
book completes in 2003 s on k12 CUDA). B99 raised the per-page rate
10 → 15 s after three dense m1pro (M1 Pro MLX) scans exceeded it —
Mr Jacobs 314pp (3600 s floor), Catterall Vols 1/2 (530/679-page plans,
5300/6790 s). Pins:

- ``ocr_timeout_seconds`` arithmetic (floor + per-page budget, boundaries,
  the observed m1pro plans),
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
    """Floor up to 240 pages; per-page budget above it (B99: 15 s/page)."""
    assert ocr_timeout_seconds(0) == 3600
    assert ocr_timeout_seconds(120) == 3600      # library mean size
    assert ocr_timeout_seconds(240) == 3600      # boundary: 240 * 15 == floor
    assert ocr_timeout_seconds(241) == 3615
    assert ocr_timeout_seconds(682) == 10230     # Egyptian Grammar on macmini
    assert ocr_timeout_seconds(1088) == 16320    # library's largest book
    # B99 observed plans — the dense m1pro scans that exceeded the old cap
    assert ocr_timeout_seconds(314) == 4710      # Mr Jacobs (lifted off the floor)
    assert ocr_timeout_seconds(530) == 7950      # Catterall Vol 1 plan
    assert ocr_timeout_seconds(679) == 10185     # Catterall Vol 2 plan
    assert ocr_timeout_seconds(777) == 11655     # Catterall Vol 3 plan


def test_run_surya_single_passes_scaled_timeout(tmp_path, monkeypatch):
    """Integration: a 400-page OCR plan dispatches in 25-page chunks
    (roadmap 97) — 16 invocations, each carrying its --page_range subset
    and the chunk-scaled timeout (the B45 floor binds at 25 pages).

    The fast path is bypassed by injecting the page plan (400 OCR pages).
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
    assert len(seen) == 16                        # 400 pages / 25-page chunks
    assert seen_kw[0]["timeout"] == 3600.0        # per-chunk B45 floor
    # The first chunk carries pages 1-25 (surya's 0-indexed range string).
    assert "--page_range" in seen[0]
    assert seen[0][seen[0].index("--page_range") + 1] == "0-24"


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