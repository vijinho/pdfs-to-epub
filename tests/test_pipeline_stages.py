"""Hermetic tests for the pipeline stage/orchestrator failure seams (roadmap 149).

The OCR backend is faked (helpers.fake_backend + a None-returning stand-in),
so no real OCR runs: these pin the batch runner's handled-failure counting
plus its auto-detect seam, the run_full_pipeline deferral / un-creatable-
output-dir / metadata-error seams, the process_pdf failed / deferred /
metadata paths, run_single_pdf's ServerUnhealthy propagation, the _backend
default resolution, resolve_output_dir's containment guard, cover_for's
resolve fallback, and the cli_main help / list-refusal branches.
"""

import json
import runpy
import sys
from pathlib import Path

import pytest
from helpers import fake_backend, touch_pdf

import pdfs_to_epub.cover as cover_mod
import pdfs_to_epub.pipeline as pipeline
from pdfs_to_epub.ocr import _BACKENDS, register_backend
from pdfs_to_epub.pipeline import StageContext, cli_main, resolve_output_dir, run_full_pipeline
from pdfs_to_epub.server_health import ServerUnhealthy


def test_batch_counts_handled_failures_and_auto_detects(tmp_path, monkeypatch):
    """run_pipeline: a handled failure (success=False, no abandonment/
    deferral) counts as failed with its error text — and parallel=0 /
    cpu_cores=None auto-detect before the run."""
    src = tmp_path / "src"
    src.mkdir()
    touch_pdf(src / "a.pdf")
    out = tmp_path / "out"
    out.mkdir()

    register_backend(fake_backend(run_error=RuntimeError("boom")))
    monkeypatch.setattr(pipeline, "resolve_backend_name", lambda: "fake")
    try:
        # pipeline="full" — the backend raises at OcrStage, so the EpubStage
        # never runs and no pandoc is needed.
        stats = pipeline.run_pipeline(src, out, 0, 96, None, pipeline="full")
        assert stats["failed"] == 1
        assert stats["failures"][0]["pdf"] == "a.pdf"
        assert stats["failures"][0]["error"] == "boom"
    finally:
        _BACKENDS.pop("fake", None)


def test_run_full_pipeline_defers_on_server_unhealthy(tmp_path):
    """run_full_pipeline: ServerUnhealthy from the OCR stage is a deferral
    (deferred: True) — never a failure, no retry event."""
    src = tmp_path / "src"
    src.mkdir()
    pdf = touch_pdf(src / "a.pdf")
    out = tmp_path / "out"
    out.mkdir()

    result = run_full_pipeline(pdf, out, 1, 96, 2, pipeline="full",
                               backend=fake_backend(run_error=ServerUnhealthy("server down")))
    assert result["success"] is False
    assert result["deferred"] is True
    assert "server down" in result["error"]


def test_run_full_pipeline_metadata_error_surfaced(tmp_path, monkeypatch):
    """run_full_pipeline: a failing metadata injection is surfaced as
    metadata_error without failing the conversion — the best-effort stance."""
    src = tmp_path / "src"
    src.mkdir()
    pdf = touch_pdf(src / "a.pdf")
    out = tmp_path / "out"
    out.mkdir()

    def boom(pdf_arg, md_file, **kw):
        """Test helper: boom — raise so the MetadataStage's except seam runs."""
        raise RuntimeError("opf unreadable")

    monkeypatch.setattr(pipeline, "inject_metadata_for", boom)
    # pipeline != "full" → the chain is (OcrStage, MetadataStage) — no EpubStage.
    result = run_full_pipeline(pdf, out, 1, 96, 2, pipeline="metadata",
                               backend=fake_backend())
    assert result["success"] is True                 # the conversion itself succeeded
    assert result["metadata_error"] == "opf unreadable"


def test_run_full_pipeline_mkdir_failure_errors(tmp_path, monkeypatch):
    """run_full_pipeline: an un-creatable EPUB parent directory is reported
    as an error result — the run never crashes on the output layout."""
    src = tmp_path / "src"
    src.mkdir()
    pdf = touch_pdf(src / "a.pdf")
    out = tmp_path / "out"
    out.mkdir()
    blocker = out / "blocker"                        # a regular file in the EPUB parent's place
    blocker.write_text("x")

    def fake_make_ctx(pdf_path, output_dir, parallel, dpi, cpu_cores, **kw):
        """Test helper: fake_make_ctx — a context whose EPUB parent is a file."""
        return StageContext(pdf_path=pdf_path, output_dir=output_dir,
                            parallel=parallel, dpi=dpi, cpu_cores=cpu_cores,
                            md_file=output_dir / "a" / "a.md",
                            epub_file=blocker / "a.epub",
                            backend=kw.get("backend"))

    monkeypatch.setattr(pipeline, "_make_ctx", fake_make_ctx)
    result = run_full_pipeline(pdf, out, 1, 96, 2, pipeline="full",
                               backend=fake_backend())
    assert result["success"] is False
    assert "cannot create output dir" in result["error"]


def test_process_pdf_backend_none_reports_failed(tmp_path):
    """process_pdf: the backend returning None is a failed result with the
    "OCR failed" error — the _OcrFailed control flow surfaces."""

    class NoneBackend:
        """Backend whose run returns None — the OCR-failure shape."""

        name = "none"

        def is_available(self):
            """Report available (the failure is at run time)."""
            return True

        def run(self, pdf_path, output_dir, **kw):
            """Return None — OCR failed."""
            return None

    src = tmp_path / "src"
    src.mkdir()
    pdf = touch_pdf(src / "a.pdf")
    out = tmp_path / "out"
    out.mkdir()

    register_backend(NoneBackend())
    try:
        result = pipeline.process_pdf(pdf, src, out, 1, 96, 2, True, False, False,
                                      backend="none")
        assert result["status"] == "failed"
        assert result["error"] == "OCR failed"
    finally:
        _BACKENDS.pop("none", None)


def test_process_pdf_server_unhealthy_defers(tmp_path):
    """process_pdf: an unhealthy server at dispatch is a deferral (status
    "deferred") — no retry event; the book resumes for free."""
    src = tmp_path / "src"
    src.mkdir()
    pdf = touch_pdf(src / "a.pdf")
    out = tmp_path / "out"
    out.mkdir()

    register_backend(fake_backend(run_error=ServerUnhealthy("server down")))
    try:
        result = pipeline.process_pdf(pdf, src, out, 1, 96, 2, True, False, False,
                                      backend="fake")
        assert result["status"] == "deferred"
        assert "server down" in result["error"]
    finally:
        _BACKENDS.pop("fake", None)


def test_process_pdf_metadata_error_surfaced(tmp_path, monkeypatch):
    """process_pdf: a failing metadata injection rides the result as
    metadata_error — the conversion itself still succeeds."""
    src = tmp_path / "src"
    src.mkdir()
    pdf = touch_pdf(src / "a.pdf")
    out = tmp_path / "out"
    out.mkdir()

    def boom(pdf_arg, md_file, **kw):
        """Test helper: boom — raise so the MetadataStage's except seam runs."""
        raise RuntimeError("opf unreadable")

    monkeypatch.setattr(pipeline, "inject_metadata_for", boom)
    register_backend(fake_backend())
    try:
        result = pipeline.process_pdf(pdf, src, out, 1, 96, 2, True, False, False,
                                      backend="fake")
        assert result["status"] == "converted"
        assert result["metadata_error"] == "opf unreadable"
    finally:
        _BACKENDS.pop("fake", None)


def test_run_single_pdf_reraises_server_unhealthy(tmp_path):
    """run_single_pdf: ServerUnhealthy propagates to the caller (which
    defers the book) instead of being flattened to a None result."""
    from pdfs_to_epub.pipeline import run_single_pdf

    src = tmp_path / "src"
    src.mkdir()
    pdf = touch_pdf(src / "a.pdf")
    out = tmp_path / "out"
    out.mkdir()

    with pytest.raises(ServerUnhealthy):
        run_single_pdf(pdf, out, 1, 96, 2,
                       backend=fake_backend(run_error=ServerUnhealthy("down")))


def test_backend_resolution_shapes(monkeypatch):
    """_backend: None resolves the configured default through the factory,
    a string instantiates by name, and an instance passes through unchanged —
    the no-backend path never leaves the stage unbound."""
    fb = fake_backend()
    register_backend(fb)
    monkeypatch.setattr(pipeline, "resolve_backend_name", lambda: "fake")
    try:
        assert pipeline._backend(None) is fb         # the registered default instance
        assert pipeline._backend("fake") is fb       # the name resolves the same instance
        assert pipeline._backend(fb) is fb           # an instance passes through
    finally:
        _BACKENDS.pop("fake", None)


def test_cli_main_list_refuses_system_output(tmp_path, capsys):
    """cli_main --list: a refused output directory is a usage error (exit 2,
    message on stderr) before the PDF scan runs."""
    src = tmp_path / "src"
    src.mkdir()
    rc = cli_main(["--list", "--source", str(src), "--output", "/usr/share/refused"])
    assert rc == 2
    assert "refusing output directory" in capsys.readouterr().err


def test_cli_main_no_mode_prints_help(capsys):
    """cli_main with no mode prints the help and returns 2 (usage error)."""
    rc = cli_main([])
    assert rc == 2
    assert "usage:" in capsys.readouterr().out


def test_pipeline_main_entry(monkeypatch, capsys):
    """The __main__ entry runs cli_main over sys.argv and exits with its
    code — the module-level entry mirrors the console script."""
    monkeypatch.setattr(sys, "argv", ["pipeline", "--detect"])
    with pytest.raises(SystemExit) as exc:
        runpy.run_module("pdfs_to_epub.pipeline", run_name="__main__")
    assert exc.value.code == 0
    assert json.loads(capsys.readouterr().out)["cores"] > 0


def test_resolve_output_default_escape_raises(monkeypatch, tmp_path):
    """resolve_output_dir: the default <source>/output that escapes the
    resolved source is refused — the containment guard."""
    src = tmp_path / "src"
    src.mkdir()
    # Force the containment check to fail deterministically.
    monkeypatch.setattr(Path, "is_relative_to", lambda self, other: False)
    with pytest.raises(ValueError, match="escapes source directory"):
        resolve_output_dir(None, src)


def test_cover_for_resolve_failure_falls_back_to_str_keys(monkeypatch, tmp_path):
    """cover_for: a raising Path.resolve falls back to the unresolved string
    keys — the per-run cache still keys and fills correctly."""
    src = tmp_path / "src"
    src.mkdir()
    pdf = touch_pdf(src / "a.pdf")
    out = tmp_path / "out"
    out.mkdir()

    def boom(self):
        """Test helper: boom — raise so the key fallback path runs."""
        raise OSError("resolve failed")

    calls: list = []

    def fake_cover_image(pdf_arg, out_dir):
        """Test helper: fake_cover_image — record the call, return a cover path."""
        calls.append((pdf_arg, out_dir))
        return out_dir / "cover.png"

    monkeypatch.setattr(Path, "resolve", boom)
    monkeypatch.setattr(cover_mod, "cover_image", fake_cover_image)
    pipeline._COVER_CACHE.clear()
    try:
        result = pipeline.cover_for(pdf, out)
        assert result == out / "cover.png"
        assert calls == [(pdf, out)]                 # the str keys carried the call through
    finally:
        pipeline._COVER_CACHE.clear()