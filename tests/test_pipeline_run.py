"""End-to-end tests for pipeline.run_pipeline — the full-batch orchestration.

run_full_pipeline / run_single_pdf are monkeypatched out (subprocess OCR);
the counting/skip logic — the part that's actually ours — runs for real.
"""

import os
import sys
from pathlib import Path

import pytest

import pdfs_to_epub.pipeline as pipeline


@pytest.fixture
def layout(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    out = tmp_path / "out"
    out.mkdir()
    (src / "a.pdf").write_bytes(b"%PDF")
    (src / "b.pdf").write_bytes(b"%PDF")
    (src / "c.PDF").write_bytes(b"%PDF")  # case-insensitive match
    return src, out


def _md(out, stem):
    md = out / stem / stem / f"{stem}.md"
    md.parent.mkdir(parents=True, exist_ok=True)
    md.write_text("# done\n")
    return md


def test_counts_converted_failed_and_skipped(monkeypatch, layout):
    src, out = layout
    _md(out, "a")  # already converted
    calls = []

    def fake_full(pdf, output_dir, parallel, dpi, batch, cores, pipeline_name):
        calls.append(pdf.stem)
        if pdf.stem == "b":
            return {"success": True, "md_file": "x", "epub_file": "y"}
        return None  # OCR failed

    monkeypatch.setattr(pipeline, "run_full_pipeline", fake_full)
    result = pipeline.run_pipeline(src, out, 1, 96, 1, 1)
    assert result == {"total": 3, "converted": 1, "skipped": 1, "failed": 1}
    assert sorted(calls) == ["b", "c"]  # a never re-processed


def test_all_skipped_returns_early(monkeypatch, layout):
    src, out = layout
    _md(out, "a")
    _md(out, "b")
    _md(out, "c")

    def boom(*a, **k):
        raise AssertionError("must not process already-converted PDFs")

    monkeypatch.setattr(pipeline, "run_full_pipeline", boom)
    result = pipeline.run_pipeline(src, out, 1, 96, 1, 1)
    assert result["skipped"] == 3
    assert result["converted"] == 0
    assert result["failed"] == 0


def test_no_pdfs_returns_empty(monkeypatch, tmp_path):
    src = tmp_path / "empty"
    src.mkdir()
    out = tmp_path / "out"
    out.mkdir()

    def boom(*a, **k):
        raise AssertionError("must not process anything")

    monkeypatch.setattr(pipeline, "run_full_pipeline", boom)
    result = pipeline.run_pipeline(src, out, 1, 96, 1, 1)
    assert result == {"total": 0, "converted": 0, "skipped": 0, "failed": 0}


def test_ocr_only_pipeline_uses_single_path(monkeypatch, layout):
    src, out = layout
    (src / "b.pdf").unlink()
    (src / "c.PDF").unlink()
    single = []

    def fake_single(pdf, output_dir, parallel, dpi, batch, cores):
        single.append(pdf.stem)
        return {"success": True, "path": "x"}

    monkeypatch.setattr(pipeline, "run_single_pdf", fake_single)
    result = pipeline.run_pipeline(src, out, 1, 96, 1, 1, pipeline="ocr-only")
    assert result["converted"] == 1
    assert single == ["a"]
