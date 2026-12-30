"""Failure-mode tests for the shared test helpers (B48, B49, B50).

The shared fakes in tests/helpers.py were success-only: the unavailable
backend branch, the raising-OCR branch, the non-zero OCR rc, and the failed
EPUB-job branch were unreachable through them. The helpers now carry opt-in
failure modes (defaults keep the historical success behaviour); each test
here pins one previously-unreachable branch end to end.
"""

import json
from pathlib import Path

import pytest
from helpers import (
    FakeProc,
    fake_backend,
    fake_hw,
    fake_ocr_writing_results,
    load_gui_module,
    no_conda,
    no_epubs,
    no_gui_epubs,
    qapp,
    touch_pdf,
    write_md,
)

import pdfs_to_epub.epub_jobs as epub_jobs_mod
import pdfs_to_epub.pipeline as pipeline
import pdfs_to_epub.surya_worker as surya_worker
from pdfs_to_epub.cli import main
from pdfs_to_epub.ocr import backend_unavailable_warning
from pdfs_to_epub.progress import load_progress

gui = load_gui_module()


# ── B48: fake_backend failure modes ───────────────────────────────────────────


def test_backend_fake_unavailable_mode_warns():
    """B48: available=False reaches the unavailable-backend warning branch.

    The shared backend fake reported availability unconditionally, so the
    warning path could never be exercised through it. backend_unavailable_warning
    is the shared owner both front ends use (ocr.py).
    """
    unavailable = fake_backend(available=False)
    warning = backend_unavailable_warning("tesseract", backend=unavailable)
    assert warning is not None
    assert "not available" in warning

    available = fake_backend()
    assert backend_unavailable_warning("tesseract", backend=available) is None
    # The surya backend is handled by the caller (conda bootstrap) — never warned here.
    assert backend_unavailable_warning("surya", backend=unavailable) is None


def test_backend_fake_run_error_fails_pipeline(tmp_path, monkeypatch):
    """B48: run_error makes the backend raise — the OCR stage reports failure.

    run_single_pdf catches stage exceptions and returns None (its failure
    shape). The control run with the default fake returns the success dict —
    the failure branch was unreachable through the success-only fake before.
    """
    pdf = touch_pdf(tmp_path / "book.pdf")
    out = tmp_path / "out"
    out.mkdir()

    monkeypatch.setattr(pipeline, "_backend",
                        lambda backend=None: fake_backend(run_error="ocr boom"))
    result = pipeline.run_single_pdf(pdf, out, 1, 96, 1)
    assert result is None

    monkeypatch.setattr(pipeline, "_backend", lambda backend=None: fake_backend())
    ok = pipeline.run_single_pdf(pdf, out, 1, 96, 1)
    assert ok is not None and ok["success"] is True


# ── B49: fake_ocr_writing_results failure modes ───────────────────────────────

# One-page OCR result (the worker only needs a parseable results.json shape).
_ONE_PAGE_RESULTS = {
    "doc": [{"page": 1, "blocks": [
        {"label": "text", "reading_order": 0, "confidence": 0.9, "html": "hello"}]}],
}


def test_ocr_results_fake_failing_rc_returns_none(tmp_path, monkeypatch):
    """B49: a non-zero rc reaches the caller as a failing OCR run.

    The fake wrote results.json and pinned ("ok\\n", 0), so a failing exit
    code was invisible. With rc=1 the worker's `output[1] != 0` branch fires
    (returns None) even though results.json exists — the rc is not masked by
    the presence of results.
    """
    pdf = touch_pdf(tmp_path / "doc.pdf")
    out = tmp_path / "out"
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: "/fake/surya_ocr")
    monkeypatch.setattr(
        surya_worker, "_run_ocr_subprocess",
        fake_ocr_writing_results(out, "doc", _ONE_PAGE_RESULTS, rc=1, out="boom\n"))

    md = surya_worker.run_surya_single(pdf, out, 1, 96, 4, force_ocr=True)
    assert md is None
    # results.json was still written — the failing rc must be visible anyway.
    assert (out / "doc" / "results.json").exists()


# ── B50: no_epubs / no_gui_epubs failure modes ────────────────────────────────


@pytest.fixture
def fake_pdf(tmp_path):
    """Fixture: placeholder-PDF maker under tmp_path/src."""
    src = tmp_path / "src"
    src.mkdir()

    def _mk(name):
        """Write a placeholder PDF under the source directory."""
        return touch_pdf(src / name)

    return _mk


def _converted_process(md, epub):
    """Build a process_pdf fake reporting a converted book (md + epub paths)."""
    def fake_process(pdf, source, output, *a, **k):
        """Test helper: fake_process."""
        md.parent.mkdir(parents=True, exist_ok=True)
        md.write_text("# Hello\n")
        return {"status": "converted", "rel_path": Path(pdf).name, "stem": Path(pdf).stem,
                "md_file": str(md), "epub_file": str(epub), "already_converted": False}

    return fake_process


def test_cli_failed_epub_job_recorded(monkeypatch, fake_pdf, settings_file, tmp_path, capsys):
    """B50: no_epubs(rc=1) makes every EPUB job fail — the CLI reports it.

    The shared fake's rc parameter flows into the CLI's failed-job branch:
    the build fails, the bounded retry exhausts (backoff patched out), and
    the summary reports one EPUB failure with exit code 1. Before the
    parameter existed this branch was unreachable through the helper.
    """
    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    # No real backoff waits during the test (10s/20s/40s otherwise).
    monkeypatch.setattr(epub_jobs_mod, "_backoff_wait", lambda cancel_event, seconds: False)
    no_epubs(monkeypatch, rc=1)
    fake_pdf("book.pdf")
    out_dir = tmp_path / "out"
    md = out_dir / "book" / "book.md"
    monkeypatch.setattr(pipeline, "process_pdf",
                        _converted_process(md, tmp_path / "book.epub"))

    rc = main(["--json", "--settings", str(settings_file),
               str(tmp_path / "src"), str(out_dir)])
    data = json.loads(capsys.readouterr().out)
    assert rc == 1
    assert data["epub_failures"] == 1
    assert data["converted"] == 1  # OCR succeeded; the EPUB build is the failure


def test_gui_failed_epub_job_marks_failed(monkeypatch, tmp_path):
    """B50: no_gui_epubs(rc=1) makes the worker's failed-job branch reachable.

    The fake wait reports rc=1 for the tracked jobs; retries (launch_epub_job
    scripted to fail, backoff patched out) exhaust — the file ends failed and
    the worker reports one failed book. Before the parameter existed the
    helper could only express the success path.
    """
    qapp()
    src = tmp_path / "src"
    src.mkdir()
    pdf = touch_pdf(src / "book.pdf")
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    settings = {"parallel": 1, "dpi": 96, "keep_markdown": True, "theme": "dark"}

    def fake_run_single_pdf(pdf_path, output_dir, parallel, dpi, cores,
                            progress_cb=None, backend=None, lang="en", preserve_folders=True):
        """Test helper: fake_run_single_pdf."""
        md = write_md(output_dir, pdf_path.stem, "# OCR\n")
        return {"success": True, "path": str(md)}

    monkeypatch.setattr(pipeline, "run_single_pdf", fake_run_single_pdf)
    no_gui_epubs(gui, monkeypatch, rc=1)

    # Retries go through launch_epub_job — script it to fail too (hermetic).
    import gui.worker as worker_mod
    monkeypatch.setattr(worker_mod, "launch_epub_job",
                        lambda md, epub, strict_epub=False, cover=None: (FakeProc(1), "launched"))
    monkeypatch.setattr(epub_jobs_mod, "_backoff_wait", lambda cancel_event, seconds: False)

    worker = gui.ConversionWorker([pdf], out_dir, settings)
    finished = []
    worker.finished.connect(lambda c, s, f: finished.append((c, s, f)))

    worker.run()

    assert finished == [(0, 0, 1)]  # EPUB failed after retries — not converted
    assert load_progress(out_dir)["book.pdf"] == "failed"  # portable rel key (roadmap 64)