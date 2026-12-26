"""Shared test-side helpers.

Common scaffolding reused by the end-to-end test files — tmp source/output
layouts, placeholder PDFs, fake OCR backends, hardware dicts, settings files,
the offscreen GUI module loader, and the EPUB-job kill switch.

Import as `from helpers import ...` (pytest prepends the tests/ dir to sys.path).
"""

import importlib.util
import sys
from pathlib import Path

_GUI_PATH = Path(__file__).resolve().parent.parent / "pdfs-to-epub-gui.py"
_APP = None


def touch_pdf(path, data=b"%PDF-1.4"):
    """Write a placeholder PDF at path (creating parents); return it."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def layout(tmp_path, names=("a.pdf", "b.pdf")):
    """Create src/ + out/ under tmp_path with one placeholder PDF each; return (src, out, [pdfs])."""
    src = tmp_path / "src"
    src.mkdir(exist_ok=True)
    out = tmp_path / "out"
    out.mkdir(exist_ok=True)
    return src, out, [touch_pdf(src / n) for n in names]


def write_md(out, stem, text="# done\n"):
    """Write <out>/<stem>/<stem>.md (the OCR write shape); return the path."""
    md = Path(out) / stem / f"{stem}.md"
    md.parent.mkdir(parents=True, exist_ok=True)
    md.write_text(text)
    return md


def settings_file(tmp_path, content="parallel: 1\ndpi: 96\nkeep_markdown: true\n"):
    """Write a settings.yaml under tmp_path; return the path."""
    f = tmp_path / "settings.yaml"
    f.write_text(content)
    return f


def fake_hw(**overrides):
    """The hardware_json() dict the end-to-end tests inject (all keys present)."""
    hw = {"cores": 4, "model": "test cpu", "ram_mb": 16384, "vram_mb": 8192,
          "gpu_name": "test gpu", "gpu_vendor": "NVIDIA",
          "parallel": 2}
    hw.update(overrides)
    return hw


def fake_backend(record=None, out_lines="# OCR\n"):
    """Return an OCR backend fake that writes the Markdown, records the call
    (stem into `record`), and exposes the full call tuples on `.calls`."""
    class FakeBackend:
        name = "fake"

        def __init__(self):
            self.calls = []

        def is_available(self):
            return True

        def run(self, pdf_path, output_dir, *, parallel, dpi,
                cpu_cores=None, keep_alive=True, progress_cb=None):
            if record is not None:
                record.append("ocr")
            self.calls.append((Path(pdf_path), parallel, dpi, cpu_cores, keep_alive))
            md = Path(output_dir) / Path(pdf_path).stem / f"{Path(pdf_path).stem}.md"
            md.parent.mkdir(parents=True, exist_ok=True)
            md.write_text(out_lines)
            return md

    return FakeBackend()


def no_conda(monkeypatch):
    """Neutralize the CLI's conda activation."""
    import pdfs_to_epub.cli as cli
    monkeypatch.setattr(cli, "_activate_conda", lambda: None)


def no_epubs(monkeypatch):
    """Neutralize background EPUB spawning in the CLI."""
    from unittest.mock import MagicMock

    import pdfs_to_epub.cli as cli
    def fake_job():
        """Test helper: fake_job."""
        job = MagicMock()
        job.poll.return_value = 0
        job.wait.return_value = 0
        job.returncode = 0
        return job

    monkeypatch.setattr(cli, "_make_epub_bg", lambda md, epub, strict_epub=False, cover=None: fake_job())


def no_gui_epubs(gui, monkeypatch):
    """Neutralize pandoc spawning in the GUI worker."""
    monkeypatch.setattr(gui.ConversionWorker, "_make_epub", lambda self, pdf, md, epub: None)


def load_gui_module():
    """Load pdfs-to-epub-gui.py as a module (no Qt import at module level)."""
    spec = importlib.util.spec_from_file_location("pdfs_to_epub_gui", _GUI_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def qapp():
    """Singleton offscreen QApplication for GUI-worker tests."""
    global _APP
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    if _APP is None:
        from PySide6.QtWidgets import QApplication
        _APP = QApplication.instance() or QApplication(sys.argv)
    return _APP
