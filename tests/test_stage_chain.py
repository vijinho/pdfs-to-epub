"""Stage-chain tests (D8): composition, order, and legacy result shapes."""

import pdfs_to_epub.pipeline as pipeline
from pdfs_to_epub.pipeline import (
    FULL_CHAIN,
    OCR_ONLY_CHAIN,
    EpubStage,
    MetadataStage,
    OcrStage,
    StageContext,
    _run_stages,
    run_full_pipeline,
    run_single_pdf,
)


def test_chains_compose():
    assert OCR_ONLY_CHAIN == (OcrStage,)
    assert FULL_CHAIN == (OcrStage, MetadataStage, EpubStage)


def _fake_backend(monkeypatch, record):
    class FakeBackend:
        def run(self, pdf, mdc_dir, parallel, dpi, detector_batch_size, cpu_cores,
                keep_alive=True, progress_cb=None):
            record.append("ocr")
            md = mdc_dir / pdf.stem / f"{pdf.stem}.md"
            md.parent.mkdir(parents=True, exist_ok=True)
            md.write_text("# out\n")
            return md

    monkeypatch.setattr(pipeline, "_backend", lambda backend=None: FakeBackend())


def _fake_metadata(monkeypatch, record):
    monkeypatch.setattr(pipeline, "extract_pdf_meta", lambda p: {"title": "T"} if record.append("meta") else {})
    monkeypatch.setattr(pipeline, "inject_metadata", lambda md, meta: record.append("inject"))


def _fake_epub(monkeypatch, record, fail=False):
    def fake_make_epub(md, out, use_resource_path=False):
        record.append("epub")
        if fail:
            raise RuntimeError("boom")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"PK")
    monkeypatch.setattr(pipeline, "make_epub", fake_make_epub)


def test_run_single_pdf_success_shape(tmp_path, monkeypatch):
    record = []
    _fake_backend(monkeypatch, record)
    pdf = tmp_path / "book.pdf"
    pdf.write_bytes(b"%PDF")
    out = tmp_path / "out"
    out.mkdir()
    result = run_single_pdf(pdf, out, 1, 96, 1, 1)
    assert result["success"] is True
    assert result["path"].name == "book.md"
    assert record == ["ocr"]


def test_run_single_pdf_ocr_failure_returns_none(tmp_path, monkeypatch):
    class FailBackend:
        def run(self, *a, **k):
            return None
    monkeypatch.setattr(pipeline, "_backend", lambda backend=None: FailBackend())
    pdf = tmp_path / "book.pdf"
    pdf.write_bytes(b"%PDF")
    out = tmp_path / "out"
    out.mkdir()
    assert run_single_pdf(pdf, out, 1, 96, 1, 1) is None


def test_run_full_pipeline_full_shape_and_order(tmp_path, monkeypatch):
    record = []
    _fake_backend(monkeypatch, record)
    _fake_metadata(monkeypatch, record)
    _fake_epub(monkeypatch, record)
    pdf = tmp_path / "book.pdf"
    pdf.write_bytes(b"%PDF")
    out = tmp_path / "out"
    out.mkdir()

    result = run_full_pipeline(pdf, out, 1, 96, 1, 1)
    assert result["success"] is True
    assert result["md_file"] == "book/book/book.md"
    assert result["epub_file"] == "book.epub"
    assert record == ["ocr", "meta", "inject", "epub"]
    assert (pdf.parent / "book" / "book.epub").exists()


def test_run_full_pipeline_ocr_failure_skips_metadata_and_epub(tmp_path, monkeypatch):
    record = []
    class FailBackend:
        def run(self, *a, **k):
            record.append("ocr")
            return None
    monkeypatch.setattr(pipeline, "_backend", lambda backend=None: FailBackend())

    def boom(*a, **k):
        raise AssertionError("metadata/epub must not run when OCR fails")
    monkeypatch.setattr(pipeline, "extract_pdf_meta", boom)
    monkeypatch.setattr(pipeline, "inject_metadata", boom)
    monkeypatch.setattr(pipeline, "make_epub", boom)

    pdf = tmp_path / "book.pdf"
    pdf.write_bytes(b"%PDF")
    out = tmp_path / "out"
    out.mkdir()

    result = run_full_pipeline(pdf, out, 1, 96, 1, 1)
    assert result["success"] is False
    assert result["error"] == "OCR failed"
    assert record == ["ocr"]


def test_run_full_pipeline_epub_failure_continues(tmp_path, monkeypatch):
    record = []
    _fake_backend(monkeypatch, record)
    _fake_metadata(monkeypatch, record)
    _fake_epub(monkeypatch, record, fail=True)
    pdf = tmp_path / "book.pdf"
    pdf.write_bytes(b"%PDF")
    out = tmp_path / "out"
    out.mkdir()

    result = run_full_pipeline(pdf, out, 1, 96, 1, 1)
    assert result["success"] is True
    assert record == ["ocr", "meta", "inject", "epub"]


def test_run_full_pipeline_ocr_only_mode_skips_epub(tmp_path, monkeypatch):
    record = []
    _fake_backend(monkeypatch, record)
    _fake_metadata(monkeypatch, record)
    _fake_epub(monkeypatch, record)
    pdf = tmp_path / "book.pdf"
    pdf.write_bytes(b"%PDF")
    out = tmp_path / "out"
    out.mkdir()

    result = run_full_pipeline(pdf, out, 1, 96, 1, 1, pipeline="ocr-only")
    assert result["success"] is True
    assert record == ["ocr", "meta", "inject"]  # no epub


def test_run_stages_executes_chain_in_declared_order(tmp_path):
    calls = []
    class S1:
        def __call__(self, ctx):
            calls.append("a")
    class S2:
        def __call__(self, ctx):
            calls.append("b")
    ctx = StageContext(pdf_path=tmp_path / "b.pdf", output_dir=tmp_path, parallel=1,
                       dpi=96, detector_batch_size=1, cpu_cores=1)
    _run_stages(ctx, (S1, S2))
    assert calls == ["a", "b"]
