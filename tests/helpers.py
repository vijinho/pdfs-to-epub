"""Shared test-side helpers.

Purpose: common scaffolding reused by the end-to-end test files.

Inputs: a pytest tmp_path (and fakes/monkeypatches where noted); each helper
takes small explicit arguments rather than sharing state.

Outputs: placeholder PDFs, src/out layouts, settings files, hardware dicts,
fake OCR backends, and the loaded GUI module — everything the end-to-end
tests need to drive the real pipeline without real subprocesses or Qt display.

Pipeline position: these helpers sit at the top of the test stack. They
occupy the same inputs the CLI/GUI would consume (a src/ dir of PDFs, a
settings.yml, a hardware_json dict, an OCR backend), then let the tests
exercise the real OCR -> Markdown -> EPUB chain with the external side
effects (conda activation, EPUB/pandoc spawning) neutralized.

Import as `from helpers import ...` (pytest prepends the tests/ dir to sys.path).
"""

import importlib.util
import json
import sys
from pathlib import Path

# Absolute path to the GUI script, resolved from this file's location so the
# helper works regardless of the pytest invocation directory.
_GUI_PATH = Path(__file__).resolve().parent.parent / "pdfs-to-epub-gui.py"
# Lazily-created singleton holding the offscreen QApplication (see qapp()).
_APP = None


def touch_pdf(path, data=b"%PDF-1.4"):
    """Write a placeholder PDF at path (creating parents); return it."""
    path = Path(path)  # Accept both str and Path callers uniformly.
    path.parent.mkdir(parents=True, exist_ok=True)  # Ensure intermediate dirs exist; never fail on present dirs.
    path.write_bytes(data)  # Write the placeholder bytes — content is irrelevant, only the path matters.
    return path


def layout(tmp_path, names=("a.pdf", "b.pdf")):
    """Create src/ + out/ under tmp_path with one placeholder PDF each; return (src, out, [pdfs])."""
    src = tmp_path / "src"
    src.mkdir(exist_ok=True)  # exist_ok: tmp_path is fresh but the layout may be built twice in one test.
    out = tmp_path / "out"
    out.mkdir(exist_ok=True)
    # Touch each named PDF via touch_pdf so placeholder bytes + parent creation stay consistent.
    return src, out, [touch_pdf(src / n) for n in names]


def write_md(out, stem, text="# done\n"):
    """Write <out>/<stem>/<stem>.md (the OCR write shape); return the path."""
    md = Path(out) / stem / f"{stem}.md"  # Match the OCR backend's output layout exactly.
    md.parent.mkdir(parents=True, exist_ok=True)
    md.write_text(text)
    return md


def settings_file(tmp_path, content="parallel: 1\ndpi: 96\nkeep_markdown: true\n"):
    """Write a settings.yml under tmp_path; return the path."""
    f = tmp_path / "settings.yml"
    f.write_text(content)  # Minimal valid settings: parallelism, dpi, keep-markdown toggle.
    return f


def fake_hw(**overrides):
    """The hardware_json() dict the end-to-end tests inject (all keys present)."""
    hw = {"cores": 4, "model": "test cpu", "ram_mb": 16384, "vram_mb": 8192,
          "gpu_name": "test gpu", "gpu_vendor": "NVIDIA",
          "parallel": 2}
    hw.update(overrides)  # Callers override individual keys (e.g. parallel, vram_mb).
    return hw


def fake_backend(record=None, out_lines="# OCR\n"):
    """Return an OCR backend fake that writes the Markdown, records the call
    (stem into `record`), and exposes the full call tuples on `.calls`."""
    class FakeBackend:
        name = "fake"  # Mirror the real backend's `name` attribute so dispatch checks pass.

        def __init__(self):
            self.calls = []  # Full call tuples, for assertions on parallel/dpi/cores.

        def is_available(self):
            return True  # Report availability so the pipeline does not fall back or error.

        def run(self, pdf_path, output_dir, *, parallel, dpi,
                cpu_cores=None, keep_alive=True, progress_cb=None, page_range=None,
                force_ocr=False):
            # Record the call when the caller asked for one — the token
            # is appended to `record` (a list) before the tuple is logged.
            if record is not None:
                record.append("ocr")
            # Log the full invocation signature so tests can assert on each argument.
            self.calls.append((Path(pdf_path), parallel, dpi, cpu_cores, keep_alive,
                               page_range, force_ocr))
            # Write the Markdown in the pipeline's expected shape, keyed off the PDF stem.
            md = Path(output_dir) / Path(pdf_path).stem / f"{Path(pdf_path).stem}.md"
            md.parent.mkdir(parents=True, exist_ok=True)
            md.write_text(out_lines)
            return md  # Return the markdown path, matching the real backend's contract.

    return FakeBackend()  # Fresh instance per call so tests cannot leak .calls across each other.


def fake_ocr_writing_results(out_dir, stem, results, seen=None):
    """Build a _run_ocr_subprocess stand-in that writes `results` to results.json.

    Returns the fake; `seen` (a list, when given) receives each cmd so tests
    can assert on --page_range presence/values and on which flags the worker
    passes to surya_ocr (e.g. that `lang` never leaks into the argv).
    """
    def fake(cmd, env, pdf_name, timeout=3600):
        """Test helper: fake."""
        if seen is not None:
            seen.append(cmd)
        mdc = Path(out_dir) / stem
        mdc.mkdir(parents=True, exist_ok=True)
        (mdc / "results.json").write_text(json.dumps(results), encoding="utf-8")
        return ("ok\n", 0)
    return fake


def no_conda(monkeypatch):
    """Neutralize the CLI's conda activation."""
    import pdfs_to_epub.cli as cli  # Import inside the function so test-time import stays lazy.
    monkeypatch.setattr(cli, "_activate_conda", lambda: None)  # Skip conda activation; tests must not touch the environment.


def no_epubs(monkeypatch):
    """Neutralize background EPUB spawning in the CLI."""
    from unittest.mock import MagicMock

    import pdfs_to_epub.cli as cli

    def fake_job():
        """Test helper: fake_job."""
        job = MagicMock()  # Stand-in for the subprocess handle the CLI uses.
        job.poll.return_value = 0  # poll() reports a clean exit for the done-checking path.
        job.wait.return_value = 0
        job.returncode = 0
        return job

    # Replace the CLI's EPUB spawner: every caller gets a terminated fake job,
    # so the CLI's completion/wait path is exercised without launching pandoc.
    monkeypatch.setattr(cli, "_make_epub_bg", lambda md, epub, strict_epub=False, cover=None: fake_job())


def no_gui_epubs(gui, monkeypatch):
    """Neutralize pandoc spawning in the GUI worker.

    _make_epub launches a fake job (returns "launched") and _wait_for_epub_jobs is
    patched to report every tracked job as rc=0 — the worker's done-marking
    path is then exercised end to end.
    """
    launched = []  # Track epub paths passed to fake_make_epub so fake_wait can report them done.

    def fake_make_epub(self, pdf, md, epub):
        launched.append(epub)
        return "launched"  # Report success so the worker proceeds to its done-marking path.

    def fake_wait(self):
        return [(f, 0) for f in launched]  # Report every tracked job as exit code 0.

    monkeypatch.setattr(gui.ConversionWorker, "_make_epub", fake_make_epub)
    monkeypatch.setattr(gui.ConversionWorker, "_wait_for_epub_jobs", fake_wait)


def load_gui_module():
    """Load pdfs-to-epub-gui.py as a module (no Qt import at module level)."""
    # spec_from_file_location loads the GUI script without importing it as a
    # package module — it must not execute Qt-bound top-level code at import time.
    root = str(_GUI_PATH.parent)
    if root not in sys.path:
        sys.path.insert(0, root)
    spec = importlib.util.spec_from_file_location("pdfs_to_epub_gui", _GUI_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # Execute the module body; Qt stays lazy inside methods.
    return module


def qapp():
    """Singleton offscreen QApplication for GUI-worker tests."""
    global _APP
    import os
    # Set the platform before any Qt widget import; setdefault avoids clobbering an explicit override.
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    if _APP is None:
        from PySide6.QtWidgets import QApplication
        # Reuse an existing instance if one was created elsewhere (e.g. by another test).
        _APP = QApplication.instance() or QApplication(sys.argv)
    return _APP
