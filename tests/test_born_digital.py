"""Born-digital fast path (roadmap item 18) — per-page text-layer vs OCR.

Hermetic: pages are built as minimal hand-written PDFs (real text layers and
real image XObjects, no pypdfium2 rendering needed for the assertions that
matter) and the OCR subprocess is monkeypatched. Pins:

- classify_page thresholds (char count + image coverage) and the invisible-text
  provenance demotion (render mode 3 / OCR overlay),
- probe_pages measurement + the pypdfium2-absent fallback, and the per-page
  text-invisibility flag,
- run_surya_single: all-text PDF skips OCR entirely, hybrid PDFs OCR only
  the image pages (--page_range restricted), quality.json records the mode
  per page, --force-ocr overrides, empty text extraction demotes to OCR,
- the --force-ocr CLI flag reaches process_pdf,
- run_single_pdf threads force_ocr into the backend.
"""

import json
import sys
from pathlib import Path

import pytest
from helpers import fake_backend, fake_hw, fake_ocr_writing_results, make_pdf, no_conda, no_epubs

import pdfs_to_epub.pipeline as pipeline
import pdfs_to_epub.surya_worker as surya_worker
from pdfs_to_epub import textlayer
from pdfs_to_epub.textlayer import classify_page

# A page's text layer must clear MIN_CHARS_PER_PAGE to be born-digital.
_GOOD_TEXT = "The quick brown fox jumps over the lazy dog. " * 8  # 360 chars


@pytest.fixture
def pypdfium2_available():
    """Skip when pypdfium2 is absent (the fast path needs it to probe)."""
    pytest.importorskip("pypdfium2")


def block_pypdfium2(monkeypatch):
    """Make `import pypdfium2` raise ImportError inside the test."""
    monkeypatch.setitem(sys.modules, "pypdfium2", None)
    monkeypatch.setitem(sys.modules, "pypdfium2.raw", None)


# ── Threshold decision ───────────────────────────────────────────────────

def test_classify_page_thresholds():
    """Text layer wins only with enough chars AND low image coverage."""
    assert classify_page(200, 0.0) == "text"     # boundary: chars at minimum
    assert classify_page(199, 0.0) == "ocr"      # one char short -> OCR
    assert classify_page(500, 0.75) == "text"    # boundary: coverage at maximum
    assert classify_page(500, 0.76) == "ocr"     # coverage over the limit -> OCR
    assert classify_page(0, 1.0) == "ocr"        # scanned page: no text, full image
    assert classify_page(0, 0.0) == "ocr"        # empty page -> OCR (nothing to take)


def test_classify_page_invisible_text_demotes_to_ocr():
    """An invisible text layer (OCR overlay) is demoted regardless of the other signals."""
    # Enough chars and low coverage would normally win — invisible means OCR.
    assert classify_page(360, 0.0, text_invisible=True) == "ocr"
    assert classify_page(5000, 0.1, text_invisible=True) == "ocr"
    # The same numbers with a visible layer still win (2-arg call stays compatible).
    assert classify_page(360, 0.0) == "text"
    assert classify_page(360, 0.0, text_invisible=False) == "text"


def test_probe_pages_measures_chars_and_coverage(tmp_path, pypdfium2_available):
    """probe_pages reports real char counts and image coverage per page."""
    pdf = tmp_path / "probe.pdf"
    pdf.write_bytes(make_pdf([{"text": _GOOD_TEXT}, {"text": None, "image": True}]))
    stats = textlayer.probe_pages(pdf)
    assert stats is not None
    assert [s["page"] for s in stats] == [1, 2]
    assert stats[0]["chars"] >= textlayer.MIN_CHARS_PER_PAGE
    assert stats[0]["image_coverage"] == 0.0
    assert classify_page(stats[0]["chars"], stats[0]["image_coverage"]) == "text"
    assert stats[1]["chars"] == 0
    assert stats[1]["image_coverage"] >= 0.9  # full-page image XObject
    assert classify_page(stats[1]["chars"], stats[1]["image_coverage"]) == "ocr"


def test_probe_pages_flags_invisible_text_layer(tmp_path, pypdfium2_available):
    """probe_pages marks an invisible (render-mode 3) layer and not a visible one."""
    pdf = tmp_path / "prov.pdf"
    pdf.write_bytes(make_pdf([{"text": _GOOD_TEXT},
                              {"text": _GOOD_TEXT, "invisible": True}]))
    stats = textlayer.probe_pages(pdf)
    assert stats is not None
    assert stats[0]["text_invisible"] is False   # visible born-digital text
    assert stats[1]["text_invisible"] is True    # invisible OCR overlay
    # The invisible page has enough chars and zero coverage, yet still demotes.
    assert stats[1]["chars"] >= textlayer.MIN_CHARS_PER_PAGE
    assert stats[1]["image_coverage"] == 0.0
    assert classify_page(stats[1]["chars"], stats[1]["image_coverage"],
                         stats[1]["text_invisible"]) == "ocr"
    assert classify_page(stats[0]["chars"], stats[0]["image_coverage"],
                         stats[0]["text_invisible"]) == "text"


def test_probe_pages_without_pypdfium2_returns_none(tmp_path, monkeypatch):
    """No pypdfium2 (bare install) -> None; the caller falls back to full OCR."""
    block_pypdfium2(monkeypatch)
    pdf = tmp_path / "probe.pdf"
    pdf.write_bytes(make_pdf([{"text": _GOOD_TEXT}]))
    assert textlayer.probe_pages(pdf) is None
    assert textlayer.extract_text(pdf, [1]) == {}


# ── run_surya_single behaviour ───────────────────────────────────────────

def test_all_text_pdf_skips_ocr_entirely(tmp_path, monkeypatch, pypdfium2_available):
    """An all-text PDF never invokes surya_ocr; quality.json records mode=text."""
    out = tmp_path / "out"
    pdf = tmp_path / "book.pdf"
    pdf.write_bytes(make_pdf([{"text": _GOOD_TEXT}, {"text": _GOOD_TEXT}]))
    # OCR would fail if invoked — prove the fast path never gets there.
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: None)

    md = surya_worker.run_surya_single(pdf, out, 1, 96, 4)
    assert md is not None
    content = md.read_text(encoding="utf-8")
    # Both pages' text layers present (8 occurrences per page of _GOOD_TEXT).
    assert content.count("quick brown fox") == 2 * _GOOD_TEXT.count("quick brown fox")
    quality = json.loads((md.parent / "quality.json").read_text(encoding="utf-8"))
    assert quality["page_modes"] == [{"page": 1, "mode": "text"}, {"page": 2, "mode": "text"}]
    assert quality["mode_summary"] == {"text": 2, "ocr": 0}


def test_invisible_text_pdf_demoted_to_ocr(tmp_path, monkeypatch, pypdfium2_available):
    """A born-digital-looking PDF whose text layer is invisible is OCR'd, not trusted."""
    out = tmp_path / "out"
    pdf = tmp_path / "overlay.pdf"
    # Enough chars to pass the char gate, but drawn invisibly -> an OCR overlay.
    pdf.write_bytes(make_pdf([{"text": _GOOD_TEXT, "invisible": True}]))
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: "/fake/surya_ocr")
    monkeypatch.setattr(surya_worker, "_run_ocr_subprocess",
                        fake_ocr_writing_results(out, "overlay",
                                                {"overlay": [{"page": 1, "blocks": [
                                                    {"label": "text", "reading_order": 0,
                                                     "confidence": 0.9, "html": "re-ocr'd text"}]}]}))

    md = surya_worker.run_surya_single(pdf, out, 1, 96, 4)
    assert md is not None
    content = md.read_text(encoding="utf-8")
    assert "re-ocr'd text" in content              # OCR ran on the invisible-layer page
    assert content.count("quick brown fox") == 0   # the invisible layer was not trusted
    quality = json.loads((md.parent / "quality.json").read_text(encoding="utf-8"))
    assert quality["page_modes"] == [{"page": 1, "mode": "ocr"}]


def test_hybrid_pdf_ocrs_only_image_pages(tmp_path, monkeypatch, pypdfium2_available):
    """Hybrid PDF: text page from the layer, image page OCR'd with --page_range."""
    out = tmp_path / "out"
    pdf = tmp_path / "hybrid.pdf"
    pdf.write_bytes(make_pdf([{"text": _GOOD_TEXT}, {"text": None, "image": True}]))
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: "/fake/surya_ocr")
    seen: list = []
    # surya renumbers its output pages 1..N; page 2 arrives as page 1.
    monkeypatch.setattr(surya_worker, "_run_ocr_subprocess",
                        fake_ocr_writing_results(out, "hybrid",
                                                {"hybrid": [{"page": 1, "blocks": [
                                                    {"label": "text", "reading_order": 0,
                                                     "confidence": 0.9, "html": "scanned text"}]}]},
                                                seen=seen))

    md = surya_worker.run_surya_single(pdf, out, 1, 96, 4)
    assert md is not None
    content = md.read_text(encoding="utf-8")
    assert "quick brown fox" in content          # page 1 from the text layer
    assert "scanned text" in content             # page 2 from OCR
    assert content.index("quick brown fox") < content.index("scanned text")  # document order
    # OCR ran only on page 2 (1-indexed) -> surya's 0-indexed "1".
    assert "--page_range" in seen[0]
    assert seen[0][seen[0].index("--page_range") + 1] == "1"
    quality = json.loads((md.parent / "quality.json").read_text(encoding="utf-8"))
    assert quality["page_modes"] == [{"page": 1, "mode": "text"}, {"page": 2, "mode": "ocr"}]
    assert quality["mode_summary"] == {"text": 1, "ocr": 1}


def test_page_range_restricts_the_fast_path(tmp_path, monkeypatch, pypdfium2_available):
    """page_range=[1] on a hybrid PDF: only page 1 is decided; no OCR at all."""
    out = tmp_path / "out"
    pdf = tmp_path / "hybrid.pdf"
    pdf.write_bytes(make_pdf([{"text": _GOOD_TEXT}, {"text": None, "image": True}]))
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: None)  # OCR would fail

    md = surya_worker.run_surya_single(pdf, out, 1, 96, 4, page_range=[1])
    assert md is not None
    assert "quick brown fox" in md.read_text(encoding="utf-8")
    quality = json.loads((md.parent / "quality.json").read_text(encoding="utf-8"))
    # Only the requested page is decided/recorded — the image page was not asked for.
    assert quality["page_modes"] == [{"page": 1, "mode": "text"}]


def test_force_ocr_overrides_the_fast_path(tmp_path, monkeypatch, pypdfium2_available):
    """--force-ocr equivalent: every page OCR'd, no --page_range, modes all ocr."""
    out = tmp_path / "out"
    pdf = tmp_path / "book.pdf"
    pdf.write_bytes(make_pdf([{"text": _GOOD_TEXT}]))
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: "/fake/surya_ocr")
    seen: list = []
    monkeypatch.setattr(surya_worker, "_run_ocr_subprocess",
                        fake_ocr_writing_results(out, "book",
                                                {"book": [{"page": 1, "blocks": [
                                                    {"label": "text", "reading_order": 0,
                                                     "confidence": 0.9, "html": "forced ocr"}]}]},
                                                seen=seen))

    md = surya_worker.run_surya_single(pdf, out, 1, 96, 4, force_ocr=True)
    assert md is not None
    assert "forced ocr" in md.read_text(encoding="utf-8")
    assert "quick brown fox" not in md.read_text(encoding="utf-8")  # layer unused
    assert "--page_range" not in seen[0]  # full-document OCR, as before the fast path
    quality = json.loads((md.parent / "quality.json").read_text(encoding="utf-8"))
    assert quality["page_modes"] == [{"page": 1, "mode": "ocr"}]
    assert quality["mode_summary"] == {"text": 0, "ocr": 1}


def test_unprobeable_pdf_falls_back_to_full_ocr(tmp_path, monkeypatch):
    """No pypdfium2 -> decision impossible -> OCR everything (no --page_range)."""
    block_pypdfium2(monkeypatch)
    out = tmp_path / "out"
    pdf = tmp_path / "book.pdf"
    pdf.write_bytes(make_pdf([{"text": _GOOD_TEXT}]))
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: "/fake/surya_ocr")
    seen: list = []
    monkeypatch.setattr(surya_worker, "_run_ocr_subprocess",
                        fake_ocr_writing_results(out, "book",
                                                {"book": [{"page": 1, "blocks": [
                                                    {"label": "text", "reading_order": 0,
                                                     "confidence": 0.9, "html": "fallback ocr"}]}]},
                                                seen=seen))

    md = surya_worker.run_surya_single(pdf, out, 1, 96, 4)
    assert md is not None
    assert "fallback ocr" in md.read_text(encoding="utf-8")
    assert "--page_range" not in seen[0]
    quality = json.loads((md.parent / "quality.json").read_text(encoding="utf-8"))
    assert quality["page_modes"] == [{"page": 1, "mode": "ocr"}]


def test_empty_text_extraction_demotes_to_ocr(tmp_path, monkeypatch, pypdfium2_available):
    """A text-mode page whose extraction yields nothing is demoted to OCR."""
    out = tmp_path / "out"
    pdf = tmp_path / "book.pdf"
    pdf.write_bytes(make_pdf([{"text": _GOOD_TEXT}]))
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: "/fake/surya_ocr")
    # Extraction "fails" — every text page must fall back to OCR.
    monkeypatch.setattr(surya_worker, "extract_structured", lambda p, pages: {})
    seen: list = []
    monkeypatch.setattr(surya_worker, "_run_ocr_subprocess",
                        fake_ocr_writing_results(out, "book",
                                                {"book": [{"page": 1, "blocks": [
                                                    {"label": "text", "reading_order": 0,
                                                     "confidence": 0.9, "html": "demoted ocr"}]}]},
                                                seen=seen))

    md = surya_worker.run_surya_single(pdf, out, 1, 96, 4)
    assert md is not None
    assert "demoted ocr" in md.read_text(encoding="utf-8")
    # Demoted page OCR'd via an explicit range (the page set is known: page 1).
    assert seen[0][seen[0].index("--page_range") + 1] == "0"
    quality = json.loads((md.parent / "quality.json").read_text(encoding="utf-8"))
    assert quality["page_modes"] == [{"page": 1, "mode": "ocr"}]


# ── Wiring: CLI flag and backend threading ──────────────────────────────

def test_run_single_pdf_threads_force_ocr_to_backend(tmp_path):
    """force_ocr reaches the backend through the OCR-only chain (and defaults off)."""
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(make_pdf([{"text": _GOOD_TEXT}]))
    fb = fake_backend()
    pipeline.run_single_pdf(pdf, tmp_path / "out", 1, 96, 4, backend=fb, force_ocr=True)
    assert fb.calls[0]["force_ocr"] is True
    fb2 = fake_backend()
    pipeline.run_single_pdf(pdf, tmp_path / "out", 1, 96, 4, backend=fb2)
    assert fb2.calls[0]["force_ocr"] is False  # default: fast path active


def test_cli_force_ocr_flag_reaches_process_pdf(monkeypatch, tmp_path, capsys):
    """cli.main --force-ocr passes force_ocr=True to process_pdf; off by default."""
    from pdfs_to_epub.cli import main

    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    no_epubs(monkeypatch)
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.pdf").write_bytes(make_pdf([{"text": _GOOD_TEXT}]))
    settings = tmp_path / "settings.yml"
    settings.write_text("parallel: 1\ndpi: 96\nkeep_markdown: true\n")

    recorded: list[bool] = []

    def spy(pdf, source, output, *a, **k):
        """Test helper: spy."""
        recorded.append(k.get("force_ocr", False))
        md = Path(output) / Path(pdf).stem / f"{Path(pdf).stem}.md"
        md.parent.mkdir(parents=True, exist_ok=True)
        md.write_text("# done\n")
        return {"status": "converted", "rel_path": f"{Path(pdf).stem}.pdf", "stem": Path(pdf).stem,
                "md_file": str(md), "epub_file": str(tmp_path / "a.epub"),
                "already_converted": False}

    monkeypatch.setattr(pipeline, "process_pdf", spy)
    rc = main(["--force-ocr", "--settings", str(settings), str(src), str(tmp_path / "out")])
    assert rc == 0
    assert recorded == [True]

    rc = main(["--settings", str(settings), str(src), str(tmp_path / "out")])
    # Second run: the PDF is already converted -> skipped before process_pdf.
    assert rc == 0
    assert recorded == [True]