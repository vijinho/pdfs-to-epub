"""End-to-end tests for the GUI's ConversionWorker — without OCR.

The worker is a QThread that calls run_single_pdf (which invokes marker_single
via subprocess); monkeypatching that one function exercises the worker's full
loop: progress-file resume, skip/done/failed bookkeeping, signals, and the
keep_markdown flow — everything except the actual OCR subprocess.
"""

import importlib.util
import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

GUI_PATH = Path(__file__).resolve().parent.parent / "pdfs-to-epub-gui.py"


def _load_gui_module():
    spec = importlib.util.spec_from_file_location("pdfs_to_epub_gui", GUI_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


gui = _load_gui_module()
from PySide6.QtWidgets import QApplication

_app = None


def app():
    global _app
    if _app is None:
        _app = QApplication.instance() or QApplication(sys.argv)
    return _app


@pytest.fixture
def worker_setup(monkeypatch, tmp_path):
    """Minimal window-free worker + a recording fake run_single_pdf."""
    app()
    src = tmp_path / "src"
    src.mkdir()
    pdf = src / "book.pdf"
    pdf.write_bytes(b"%PDF-1.4")

    out_dir = tmp_path / "out"
    out_dir.mkdir()
    settings = {"parallel": 1, "dpi": 96, "detector_batch_size": 1,
                "keep_markdown": True, "theme": "dark"}

    import pdfs_to_epub.pipeline as pipeline

    def fake_run_single_pdf(pdf_path, output_dir, parallel, dpi, batch, cores):
        # Simulate OCR producing the markdown file for the PDF
        md = Path(output_dir) / pdf_path.stem / pdf_path.stem / f"{pdf_path.stem}.md"
        md.parent.mkdir(parents=True, exist_ok=True)
        md.write_text("# OCR\n")
        return {"success": True, "path": str(md)}

    calls = []

    def spy(pdf_path, output_dir, parallel, dpi, batch, cores):
        calls.append(pdf_path)
        return fake_run_single_pdf(pdf_path, output_dir, parallel, dpi, batch, cores)

    monkeypatch.setattr(pipeline, "run_single_pdf", spy)
    # Never shell out to pandoc in tests
    monkeypatch.setattr(gui.ConversionWorker, "_make_epub", lambda self, md, epub: None)

    worker = gui.ConversionWorker([pdf], out_dir, settings)
    return worker, calls, pdf, out_dir


def test_worker_converts_and_records_done(worker_setup):
    worker, calls, pdf, out_dir = worker_setup
    finished = []
    worker.finished.connect(lambda c, s, f: finished.append((c, s, f)))

    worker.run()

    assert finished == [(1, 0, 0)]
    assert len(calls) == 1
    from pdfs_to_epub.progress import load_progress
    assert load_progress(out_dir) == {str(pdf.resolve()): "done"}


def test_worker_skips_done_pdf(worker_setup):
    worker, calls, pdf, out_dir = worker_setup
    from pdfs_to_epub.progress import set_status
    set_status(out_dir, str(pdf.resolve()), "done")

    finished = []
    worker.finished.connect(lambda c, s, f: finished.append((c, s, f)))
    worker.run()

    assert finished == [(0, 1, 0)]  # skipped
    assert calls == []  # OCR never invoked


def test_worker_records_failure(worker_setup, monkeypatch):
    import pdfs_to_epub.pipeline as pipeline
    monkeypatch.setattr(pipeline, "run_single_pdf", lambda *a, **k: None)  # OCR fails
    worker, calls, pdf, out_dir = worker_setup
    finished = []
    worker.finished.connect(lambda c, s, f: finished.append((c, s, f)))
    worker.run()

    assert finished == [(0, 0, 1)]
    from pdfs_to_epub.progress import load_progress
    assert load_progress(out_dir) == {str(pdf.resolve()): "failed"}
