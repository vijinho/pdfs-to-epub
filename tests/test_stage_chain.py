"""Stage-chain tests (D8): composition, order, and legacy result shapes."""

from helpers import fake_backend, write_md, write_opf
from helpers import touch_pdf as _touch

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
    """Tests chains compose."""
    assert OCR_ONLY_CHAIN == (OcrStage,)
    assert FULL_CHAIN == (OcrStage, MetadataStage, EpubStage)


def _fake_backend(monkeypatch, record):
    """Route the pipeline to the shared fake OCR backend (records the stage)."""
    monkeypatch.setattr(pipeline, "_backend", lambda backend=None: fake_backend(record=record, out_lines="# out\n"))


def _fake_metadata(monkeypatch, record):
    """Test helper: route the shared metadata path (B42: MetadataStage now calls
    inject_metadata_for — one call, not extract+inject separately)."""
    monkeypatch.setattr(pipeline, "inject_metadata_for",
                        lambda pdf, md, lang="en": (record.append("meta-inject"), {"title": "T"})[1])


def _fake_epub(monkeypatch, record, fail=False):
    """Test helper: _fake_epub."""
    def fake_make_epub(md, out, use_resource_path=False, cover=None):
        """Test helper: fake_make_epub."""
        record.append("epub")
        if fail:
            raise RuntimeError("boom")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"PK")
    monkeypatch.setattr(pipeline, "make_epub", fake_make_epub)


def test_run_single_pdf_success_shape(tmp_path, monkeypatch):
    """Tests run single pdf success shape."""
    record = []
    _fake_backend(monkeypatch, record)
    pdf = _touch(tmp_path / "book.pdf", b"%PDF")
    out = tmp_path / "out"
    out.mkdir()
    result = run_single_pdf(pdf, out, 1, 96, 1)
    assert result["success"] is True
    assert result["path"].name == "book.md"
    assert record == ["ocr"]


def test_run_single_pdf_ocr_failure_returns_none(tmp_path, monkeypatch):
    """Tests run single pdf ocr failure returns none."""
    class FailBackend:
        """Test helper/fake: FailBackend."""
        def run(self, *a, **k):
            """Test helper: run."""
            return None
    monkeypatch.setattr(pipeline, "_backend", lambda backend=None: FailBackend())
    pdf = _touch(tmp_path / "book.pdf", b"%PDF")
    out = tmp_path / "out"
    out.mkdir()
    assert run_single_pdf(pdf, out, 1, 96, 1) is None


def test_run_full_pipeline_full_shape_and_order(tmp_path, monkeypatch):
    """Tests run full pipeline full shape and order."""
    record = []
    _fake_backend(monkeypatch, record)
    _fake_metadata(monkeypatch, record)
    _fake_epub(monkeypatch, record)
    pdf = _touch(tmp_path / "book.pdf", b"%PDF")
    out = tmp_path / "out"
    out.mkdir()

    result = run_full_pipeline(pdf, out, 1, 96, 1, explicit_output=True)
    assert result["success"] is True
    assert result["md_file"] == "book/book.md"
    assert result["epub_file"] == "book.epub"
    assert record == ["ocr", "meta-inject", "epub"]
    assert (out / "book" / "book.epub").exists()


def test_run_full_pipeline_ocr_failure_skips_metadata_and_epub(tmp_path, monkeypatch):
    """Tests run full pipeline ocr failure skips metadata and epub."""
    record = []
    class FailBackend:
        """Test helper/fake: FailBackend."""
        def run(self, *a, **k):
            """Test helper: run."""
            record.append("ocr")
            return None
    monkeypatch.setattr(pipeline, "_backend", lambda backend=None: FailBackend())

    def boom(*a, **k):
        """Test helper: boom."""
        raise AssertionError("metadata/epub must not run when OCR fails")
    monkeypatch.setattr(pipeline, "inject_metadata_for", boom)
    monkeypatch.setattr(pipeline, "make_epub", boom)

    pdf = _touch(tmp_path / "book.pdf", b"%PDF")
    out = tmp_path / "out"
    out.mkdir()

    result = run_full_pipeline(pdf, out, 1, 96, 1, explicit_output=True)
    assert result["success"] is False
    assert result["error"] == "OCR failed"
    assert record == ["ocr"]


def test_run_full_pipeline_epub_failure_continues(tmp_path, monkeypatch):
    """Tests run full pipeline epub failure continues."""
    record = []
    _fake_backend(monkeypatch, record)
    _fake_metadata(monkeypatch, record)
    _fake_epub(monkeypatch, record, fail=True)
    pdf = _touch(tmp_path / "book.pdf", b"%PDF")
    out = tmp_path / "out"
    out.mkdir()

    result = run_full_pipeline(pdf, out, 1, 96, 1, explicit_output=True)
    assert result["success"] is False
    assert "epub_error" in result
    assert record == ["ocr", "meta-inject", "epub"]


def test_run_full_pipeline_ocr_only_mode_skips_epub(tmp_path, monkeypatch):
    """Tests run full pipeline ocr only mode skips epub."""
    record = []
    _fake_backend(monkeypatch, record)
    _fake_metadata(monkeypatch, record)
    _fake_epub(monkeypatch, record)
    pdf = _touch(tmp_path / "book.pdf", b"%PDF")
    out = tmp_path / "out"
    out.mkdir()

    result = run_full_pipeline(pdf, out, 1, 96, 1, pipeline="ocr-only")
    assert result["success"] is True
    assert record == ["ocr", "meta-inject"]  # no epub


def test_run_stages_executes_chain_in_declared_order(tmp_path):
    """Tests run stages executes chain in declared order."""
    calls = []
    class S1:
        """Test helper/fake: S1."""
        def __call__(self, ctx):
            calls.append("a")
    class S2:
        """Test helper/fake: S2."""
        def __call__(self, ctx):
            calls.append("b")
    ctx = StageContext(pdf_path=tmp_path / "b.pdf", output_dir=tmp_path, parallel=1,
                       dpi=96, cpu_cores=1,
                       md_file=tmp_path / "b" / "b.md", epub_file=tmp_path / "b" / "b.epub")
    _run_stages(ctx, (S1, S2))
    assert calls == ["a", "b"]


def test_metadata_stage_merges_calibre_opf(tmp_path, monkeypatch):
    """Tests metadata stage merges calibre opf — B42 regression pin: the CLI
    pipeline path routes through inject_metadata_for, so a Calibre library's
    curated metadata.opf beside the source PDF wins over the PDF's embedded
    dict (the former direct extract+inject wiring bypassed the merge)."""
    import pdfs_to_epub.metadata as meta_mod
    monkeypatch.setattr(meta_mod, "extract_pdf_meta", lambda p: {
        "title": "PDF Title", "author": "['PDF Author']",
        "creationdate": "D:20171204120000"})
    src = tmp_path / "src"
    src.mkdir()  # The book directory — the OPF sits beside the source PDF.
    pdf = _touch(src / "book.pdf")
    write_opf(src, title="Calibre Title", creators=["Real Author"],
              date="1934-11-09T00:00:00+00:00")
    out = tmp_path / "out"
    md = write_md(out, "book")  # The OCR-shaped Markdown the stage injects into.
    ctx = StageContext(pdf_path=pdf, output_dir=out, parallel=1, dpi=96,
                       cpu_cores=1, md_file=md, epub_file=out / "book" / "book.epub")
    MetadataStage()(ctx)
    text = md.read_text(encoding="utf-8")
    assert "title: Calibre Title" in text   # OPF title wins over the PDF's
    assert "author: Real Author" in text    # OPF creators win over the PDF's list
    assert "date: '1934-11-09'" in text     # curated date beats CreationDate
    assert "PDF Title" not in text          # embedded dict fully loses to the OPF
    assert ctx.metadata_error is None       # clean run — no recorded failure
