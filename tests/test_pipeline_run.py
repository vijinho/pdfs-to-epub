"""End-to-end tests for pipeline.run_pipeline — the full-batch orchestration.

run_full_pipeline / run_single_pdf are monkeypatched out (subprocess OCR);
the counting/skip logic — the part that's actually ours — runs for real.
"""

import pytest
from helpers import layout as _layout
from helpers import write_md

import pdfs_to_epub.pipeline as pipeline


@pytest.fixture
def layout(tmp_path):
    """Test helper: layout."""
    return _layout(tmp_path, ("a.pdf", "b.pdf", "c.PDF"))


def test_counts_converted_failed_and_skipped(monkeypatch, layout):
    """Tests counts converted failed and skipped."""
    src, out, pdfs = layout
    write_md(out, "a")  # already converted
    calls = []

    def fake_full(pdf, output_dir, parallel, dpi, cores, pipeline_name, **kw):
        """Test helper: fake_full."""
        calls.append(pdf.stem)
        if pdf.stem == "b":
            return {"success": True, "md_file": "x", "epub_file": "y"}
        return None  # OCR failed

    monkeypatch.setattr(pipeline, "run_full_pipeline", fake_full)
    result = pipeline.run_pipeline(src, out, 1, 96, 1)
    assert result["total"] == 3
    assert result["converted"] == 1
    assert result["skipped"] == 1
    assert result["failed"] == 1
    assert sorted(calls) == ["b", "c"]  # a never re-processed
    # Item 20: per-PDF durations + failure details ride along with the counts.
    assert set(result["durations"]) == {"b.pdf", "c.PDF"}
    assert all(isinstance(v, float) for v in result["durations"].values())
    assert result["failures"] == [{"pdf": "c.PDF", "error": "OCR failed"}]


def test_all_skipped_returns_early(monkeypatch, layout):
    """Tests all skipped returns early."""
    src, out, pdfs = layout
    write_md(out, "a")
    write_md(out, "b")
    write_md(out, "c")

    def boom(*a, **k):
        """Test helper: boom."""
        raise AssertionError("must not process already-converted PDFs")

    monkeypatch.setattr(pipeline, "run_full_pipeline", boom)
    result = pipeline.run_pipeline(src, out, 1, 96, 1)
    assert result["skipped"] == 3
    assert result["converted"] == 0
    assert result["failed"] == 0
    # Item 20: the all-skipped short-circuit still carries the new keys.
    assert result["durations"] == {}
    assert result["failures"] == []


def test_zero_byte_md_reruns_ocr(monkeypatch, layout):
    """B31: a zero-byte Markdown does not count as already converted.

    The pre-scan skip count and the unconverted filter use the non-empty
    rule (md_exists_nonempty — same owner as resolve_resume); a zero-byte
    md (crash mid-write) is reprocessed instead of skipped.
    """
    src, out, pdfs = layout
    write_md(out, "a")  # non-empty → skipped
    empty_md = out / "b" / "b.md"  # zero-byte → reprocessed
    empty_md.parent.mkdir(parents=True)
    empty_md.write_text("")
    calls = []

    def fake_full(pdf, output_dir, parallel, dpi, cores, pipeline_name, **kw):
        """Test helper: fake_full."""
        calls.append(pdf.stem)
        return {"success": True, "md_file": "x", "epub_file": "y"}

    monkeypatch.setattr(pipeline, "run_full_pipeline", fake_full)
    result = pipeline.run_pipeline(src, out, 1, 96, 1)
    assert result["skipped"] == 1  # only the non-empty md
    assert result["converted"] == 2
    assert sorted(calls) == ["b", "c"]  # the zero-byte md is re-OCRed


def test_no_pdfs_returns_empty(monkeypatch, tmp_path):
    """Tests no pdfs returns empty."""
    src = tmp_path / "empty"
    src.mkdir()
    out = tmp_path / "out"
    out.mkdir()

    def boom(*a, **k):
        """Test helper: boom."""
        raise AssertionError("must not process anything")

    monkeypatch.setattr(pipeline, "run_full_pipeline", boom)
    result = pipeline.run_pipeline(src, out, 1, 96, 1)
    assert result == {"total": 0, "converted": 0, "skipped": 0, "failed": 0,
                      "durations": {}, "failures": []}


def test_ocr_only_pipeline_uses_single_path(monkeypatch, layout):
    """Tests ocr only pipeline uses single path."""
    src, out, pdfs = layout
    (src / "b.pdf").unlink()
    (src / "c.PDF").unlink()
    single = []

    def fake_single(pdf, output_dir, parallel, dpi, cores, **kw):
        """Test helper: fake_single."""
        single.append(pdf.stem)
        return {"success": True, "path": "x"}

    monkeypatch.setattr(pipeline, "run_single_pdf", fake_single)
    result = pipeline.run_pipeline(src, out, 1, 96, 1, pipeline="ocr-only")
    assert result["converted"] == 1
    assert single == ["a"]
