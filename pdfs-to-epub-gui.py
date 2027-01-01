#!/usr/bin/env python3
"""pdfs-to-epub-gui.py — Desktop GUI for PDF → EPUB conversion.

Author: Vijay Mahrra — https://github.com/vijinho — vijay@yoyo.org

Purpose:
  PySide6 desktop front-end for the PDF → EPUB pipeline. Drag & drop PDFs or
  folders, convert them (OCR → Markdown → Metadata → EPUB3), and track
  progress, ETA, failures, and logs.

Inputs:
  - One or more PDF files (or folders, scanned recursively) via drag & drop
    or the Add PDFs / Add Folder buttons.
  - Settings persisted to a YAML file (DPI, parallel workers, OCR backend,
    language, output folder, fonts, running-hours window, logging).

Outputs:
  - EPUB3 files (and intermediary Markdown files, optionally deleted after
    conversion) written next to the source PDFs or into the configured output
    folder; an optional timestamped log file.

Pipeline position:
  Thin entry point. All conversion logic lives in the pdfs_to_epub package
  (pipeline/ocr/metadata/epub_jobs/etc.); the GUI lives in the gui/ package
  (app/worker/repair_dialog/themes/fonts/settings_panel/widgets) — this file
  imports the public names from gui/ and launches the QApplication.

Conversion is delegated to the shared pipeline:
  OCR → Markdown → Metadata → EPUB3.

The GUI delegates to the same pipeline as the CLI:
  - OCR: runs surya_ocr (Surya 2.5) with configurable parallelism/DPI
  - Metadata: extracts PDF metadata and injects YAML front matter
  - EPUB: converts Markdown to EPUB3 via Pandoc

Configuration (DPI, parallel workers) can be adjusted
via the GUI Settings dialog, which writes a YAML config file.

Usage:
  ./pdfs-to-epub-gui.py
"""

from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication, QMessageBox

from gui import (
    THEMES,
    ConversionWorker,
    DroppableFrame,
    MainWindow,
    RepairDialog,
    RepairWorker,
    SettingsDialog,
    _FileListWidget,
    available_families,
    build_qss,
    default_mono,
    default_sans,
    load_bundled_fonts,
    resolve_font,
    theme_colors,
)
from pdfs_to_epub.constants import CONDA_ENV
from pdfs_to_epub.settings import load_settings

__all__ = [
    "THEMES",
    "ConversionWorker",
    "DroppableFrame",
    "MainWindow",
    "QMessageBox",
    "RepairDialog",
    "RepairWorker",
    "SettingsDialog",
    "_FileListWidget",
    "available_families",
    "build_qss",
    "default_mono",
    "default_sans",
    "load_bundled_fonts",
    "resolve_font",
    "theme_colors",
]


def _ensure_surya_in_path() -> None:
    """Activate the surya conda env so surya_ocr is found (surya backend only)."""
    from pdfs_to_epub.conda import ensure_surya_env

    # Activation is a no-op when the env is already on PATH
    ensure_surya_env(CONDA_ENV)


def main() -> None:
    # Converge settings.yml to the current schema (idempotent, best-effort).
    try:
        from pdfs_to_epub.settings import migrate_settings
        migrate_settings()
    except Exception:
        pass

    # Create the QApplication and apply the configured theme
    app = QApplication(sys.argv)
    app.setApplicationName("PDFs to EPUB")
    app.setOrganizationName("surya")

    # Load bundled OFL fonts, then apply the configured theme app-wide
    load_bundled_fonts()
    settings = load_settings()
    theme = settings.get("theme", "dark")
    app.setStyleSheet(build_qss(theme))

    from pdfs_to_epub.ocr import backend_unavailable_warning, get_backend, resolve_backend_name
    # Reuse the settings dict loaded above — no second disk read, same values.
    backend_name = resolve_backend_name(settings)
    if backend_name == "surya":
        _ensure_surya_in_path()  # needed so surya_ocr is found
    elif (warn := backend_unavailable_warning(backend_name, backend=get_backend(backend_name))):
        # Non-surya backend missing — warn but let the user still try
        print(warn, file=sys.stderr)
    win = MainWindow()
    win.show()
    sys.exit(app.exec())  # Qt event loop (normal exit = 0)


if __name__ == "__main__":
    main()
