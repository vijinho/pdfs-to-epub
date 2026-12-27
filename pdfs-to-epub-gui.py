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
  Thin UI wrapper. All conversion logic lives in the pdfs_to_epub package
  (pipeline/ocr/metadata/epub_jobs/etc.); this file only builds the widgets,
  owns the ConversionWorker QThread, and forwards Qt signals to the UI thread.

Uses the shared lib/pipeline.py for all conversion logic:
  OCR → Markdown → Metadata → EPUB3.

The GUI is a thin UI wrapper that delegates to lib/pipeline.py:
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
import threading
import time
from datetime import datetime
from pathlib import Path

# Qt core: Qt flags, the QThread base for the conversion worker, and Signal for cross-thread events
from PySide6.QtCore import Qt, QThread, Signal

# QtGui: colors, fonts, and the font database used for bundled/system fonts
from PySide6.QtGui import QColor, QFont, QFontDatabase
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QStatusBar,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

# Shared pipeline helpers — kept in the package so CLI and GUI stay consistent
from pdfs_to_epub.cleanup import delete_intermediate_markdown, should_cleanup
from pdfs_to_epub.constants import (
    CONDA_ENV,  # conda env that provides surya_ocr (only needed for the surya backend)
)
from pdfs_to_epub.cover import cover_image
from pdfs_to_epub.epub_jobs import EpubJobTracker, launch_epub_job, wait_with_progress
from pdfs_to_epub.eta import eta_seconds, format_eta, rolling_avg  # ETA math for the progress label
from pdfs_to_epub.metadata import inject_metadata_for
from pdfs_to_epub.settings import SETTINGS_FILE, load_settings, save_settings
from pdfs_to_epub.window_hours import in_window

# ─── Themes ───────────────────────────────────────────────────────────────────

# Colors for the two themes (dark = current look, light = new). Both are
# built from the same dict so the QSS and the inline styles stay in sync.
THEMES = {
    "dark": {
        "bg": "#2b2b2b", "surface": "#3a3a3a", "surface_hover": "#4a4a4a",
        "text": "#e8e8e8", "muted": "#aaa", "border": "#555",
        "input_bg": "#1e1e1e", "progress_bg": "#1e1e1e",
        "list_bg": "#1e1e1e", "list_selected": "#2e5e2e",
        "groupbox_border": "#444", "groupbox_title": "#f0c060",
        "statusbar_bg": "#1e1e1e", "statusbar_text": "#cccccc",
        "log_bg": "#1e1e1e", "log_text": "#d4d4d4",
        "dropzone_bg": "#232323", "dropzone_border": "#666",
        "disabled_text": "#777", "disabled_bg": "#333",
        "scrollbar_bg": "#1e1e1e", "scrollbar_handle": "#555",
        "spinbox_arrow": "#e8e8e8",
    },
    "light": {
        "bg": "#f3f3f3", "surface": "#e6e6e6", "surface_hover": "#d9d9d9",
        "text": "#1e1e1e", "muted": "#666", "border": "#c4c4c4",
        "input_bg": "#ffffff", "progress_bg": "#e4e4e4",
        "list_bg": "#ffffff", "list_selected": "#cde6cd",
        "groupbox_border": "#c8c8c8", "groupbox_title": "#8a6d1a",
        "statusbar_bg": "#e9e9e9", "statusbar_text": "#444",
        "log_bg": "#fafafa", "log_text": "#2a2a2a",
        "dropzone_bg": "#ededed", "dropzone_border": "#b5b5b5",
        "disabled_text": "#a5a5a5", "disabled_bg": "#e9e9e9",
        "scrollbar_bg": "#e4e4e4", "scrollbar_handle": "#b5b5b5",
        "spinbox_arrow": "#1e1e1e",
    },
}


def theme_colors(theme: str) -> dict:
    """Return the color dict for a theme (dark is the default)."""
    return THEMES.get(theme, THEMES["dark"])


def build_qss(theme: str) -> str:
    """Build the app-level QSS string for a theme."""
    # Resolve theme colors and interpolate them into a static QSS string
    c = theme_colors(theme)
    return f"""
        QMainWindow {{ background: {c['bg']}; color: {c['text']}; }}
        QWidget {{ background: {c['bg']}; color: {c['text']}; }}
        QGroupBox {{ font-weight: bold; margin-top: 8px; border: 1px solid {c['groupbox_border']}; border-radius: 6px; padding: 10px 8px 8px 8px; }}
        QGroupBox::title {{ subcontrol-origin: margin; left: 12px; padding: 0 4px; color: {c['groupbox_title']}; }}
        QPushButton {{ padding: 6px 14px; border-radius: 5px; border: 1px solid {c['border']}; background: {c['surface']}; color: {c['text']}; }}
        QPushButton:hover {{ background: {c['surface_hover']}; }}
        QPushButton:disabled {{ color: {c['disabled_text']}; background: {c['disabled_bg']}; }}
        QProgressBar {{ border: 1px solid {c['border']}; border-radius: 4px; text-align: center; background: {c['progress_bg']}; color: {c['text']}; }}
        QProgressBar::chunk {{ background: #2ea02e; border-radius: 3px; }}
        QListWidget {{ border: 1px solid {c['border']}; border-radius: 5px; background: {c['list_bg']}; color: {c['text']}; }}
        QListWidget::item {{ padding: 4px; }}
        QListWidget::item:selected {{ background: {c['list_selected']}; color: {c['text']}; }}
        QLineEdit, QComboBox, QSpinBox {{ padding: 4px; border: 1px solid {c['border']}; border-radius: 4px; background: {c['input_bg']}; color: {c['text']}; }}
        QComboBox::drop-down {{ border: none; }}
        QComboBox QAbstractItemView {{ background: {c['input_bg']}; color: {c['text']}; selection-background-color: {c['list_selected']}; }}
        QCheckBox {{ color: {c['text']}; }}
        QLabel {{ color: {c['text']}; }}
        QStatusBar {{ background: {c['statusbar_bg']}; color: {c['statusbar_text']}; }}
        QScrollBar:vertical {{ background: {c['scrollbar_bg']}; width: 10px; }}
        QScrollBar::handle:vertical {{ background: {c['scrollbar_handle']}; border-radius: 5px; min-height: 20px; }}
        QScrollBar::handle:horizontal {{ background: {c['scrollbar_handle']}; border-radius: 5px; min-width: 20px; }}
    """

# ─── Bundled fonts (OFL) ──────────────────────────────────────────────────────

FONTS_DIR = Path(__file__).resolve().parent / "assets" / "fonts"
BUNDLED_SANS = "Sora"
BUNDLED_MONO = "Intel One Mono"
_loaded_font_paths: set[str] = set()


def load_bundled_fonts() -> None:
    """Add any bundled TTFs to the app's font database (idempotent).

    The bundled fonts (Sora, Intel One Mono) are licensed SIL OFL 1.1 and shipped
    in assets/fonts/ with OFL.txt; adding them makes them available even on machines
    that do not have them installed.
    """
    for ttf in sorted(FONTS_DIR.glob("*.ttf")):
        key = str(ttf)
        if key in _loaded_font_paths:
            continue  # already registered this session
        if QFontDatabase.addApplicationFont(key) != -1:
            _loaded_font_paths.add(key)


def available_families() -> set[str]:
    """Return the set of font family names known to the app (system + bundled)."""
    return set(QFontDatabase.families())


def default_sans() -> str:
    """Default variable-width font: Sora, else the platform Sans."""
    return BUNDLED_SANS if BUNDLED_SANS in available_families() else "Sans"


def default_mono() -> str:
    """Default fixed-width font: Intel One Mono, else the platform Monospace."""
    return BUNDLED_MONO if BUNDLED_MONO in available_families() else "Monospace"


def resolve_font(family: str | None, fallback: str) -> str:
    """Return family if it is installed; otherwise the fallback."""
    return family if (family and family in available_families()) else fallback


# ─── Settings persistence (shared: pdfs_to_epub.settings) ───

# ─── Hardware detection (shared: pdfs_to_epub.hardware) ───

# ─── Conda activation ─────────────────────────────────────────────────────────

# ─── Conversion worker ────────────────────────────────────────────────────────

class ConversionWorker(QThread):
    # Signals emitted to the UI thread (cross-thread safe via Qt).
    # Each signal carries exactly what the UI needs to update its labels/lists.
    log = Signal(str)
    file_started = Signal(str, int)      # absolute path, index
    file_done = Signal(str, bool, float, int) # absolute path, success, elapsed seconds, done count
    file_progress = Signal(str, float)   # absolute path, progress fraction 0..1
    failed = Signal(str, str)            # absolute path, reason
    markdown_created = Signal(str)       # absolute path of generated .md
    overall_progress = Signal(int, int)  # done, total
    finished = Signal(int, int, int)     # converted, skipped, failed
    epub_outcome = Signal(str, bool)     # absolute path, success

    def __init__(self, pdfs: list[Path], output_dir: Path, settings: dict, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.pdfs = pdfs               # resolved PDF list to process
        self.output_dir = output_dir   # resolved output root for md/epub placement
        self.settings = settings       # snapshot of user settings used for the run
        self._cancel = threading.Event()  # set by cancel(); checked between files and in _wait_for_epub_jobs
        self._pause = threading.Event()   # set by pause(); polled between files (wait 0.1s)
        self._epub_jobs = EpubJobTracker()  # tracks background pandoc subprocesses so they can be waited/killed

    def _source_dir(self):
        """Common ancestor of all dragged PDFs — the source root for the preserved layout."""
        # Imported lazily: keeps module import cheap and avoids import cycles.
        from pdfs_to_epub.pipeline import common_ancestor
        return common_ancestor(self.pdfs)

    def _rel_parent(self, pdf):
        """Source-relative parent of the PDF, or None if not under the source root."""
        # Relative_to raises ValueError when the PDF is outside the source root;
        # that case falls back to flat placement (see _md_path_for/_epub_path_for).
        try:
            return Path(pdf).resolve().relative_to(self._source_dir()).parent
        except ValueError:
            return None

    def _preserve_folders(self) -> bool:
        """Whether source-relative subfolder layout is preserved."""
        return bool(self.settings.get("preserve_folders", True))

    def _md_path_for(self, pdf):
        """Markdown path for a PDF.

        preserve_folders=True (default): source-relative subfolder layout when
        the PDF is under the source root (same-stem PDFs in different subfolders
        never collide); falls back to flat <output>/<stem>/ for lone PDFs.
        preserve_folders=False: always flat <output>/<stem>/<stem>.md.
        """
        from pdfs_to_epub.pipeline import md_path_for
        rel = self._rel_parent(pdf)
        if not self._preserve_folders():
            return md_path_for(self.output_dir, Path(pdf).parent, Path(pdf).resolve(), False)
        if rel is not None:
            # PDF lives under the source root: keep the source-relative subfolder
            # so same-stem PDFs in different subfolders never collide.
            return md_path_for(self.output_dir, self._source_dir(), Path(pdf).resolve())
        # Lone PDF (or outside source root): fall back to <output>/<stem>/.
        return md_path_for(self.output_dir, Path(pdf).parent, Path(pdf).resolve())

    def _ocr_out_dir(self, pdf):
        """Directory passed to the OCR stage — matches the md layout: preserved
        subfolder (or the common-ancestor-relative path) or flat root."""
        if not self._preserve_folders():
            # Flat layout: OCR runs into the output root (matches md layout).
            return self.output_dir
        rel = self._rel_parent(pdf)
        if rel is not None:
            # Preserve the source-relative subfolder under the output root.
            return self.output_dir / rel
        # Lone PDF: flat output root (matches the md fallback layout).
        return self.output_dir

    def cancel(self) -> None:
        """Signal the worker to stop; takes effect between files and when waiting on EPUB jobs.

        Also SIGKILLs the in-flight OCR subprocess (if any) so a cancel mid-OCR
        doesn't wait out the 1-hour OCR cap.
        """
        self._cancel.set()
        self.kill_ocr()

    def kill_ocr(self) -> None:
        """SIGKILL the in-flight OCR subprocess (best-effort)."""
        try:
            from pdfs_to_epub.surya_worker import kill_current_ocr
            kill_current_ocr()
        except Exception:
            pass

    def pause(self) -> None:
        """Ask the worker to pause between files (non-blocking, checked in the main loop)."""
        self._pause.set()

    def resume(self) -> None:
        """Clear the pause flag so the worker can continue."""
        self._pause.clear()

    def is_paused(self) -> bool:
        """True while paused — polled by the Convert button to show Resume vs. Pause."""
        return self._pause.is_set()

    def run(self) -> None:
        """Run the conversion pipeline using the shared pdfs_to_epub.pipeline module."""
        from pdfs_to_epub.hardware import detect_cpu_cores
        from pdfs_to_epub.ocr import get_backend, resolve_backend_name
        from pdfs_to_epub.pipeline import run_single_pdf
        from pdfs_to_epub.progress import (
            load_epub_done,
            load_resume_progress,
            progress_corrupt,
            set_epub_done,
            set_status,
        )

        backend = get_backend(resolve_backend_name(self.settings))  # OCR engine for this run

        pdfs = [p.resolve() for p in self.pdfs]
        # Counters used for the final summary emitted to the UI
        total = len(pdfs)
        converted = skipped = failed = 0

        if not pdfs:
            # Nothing to do — emit an empty summary so the UI resets cleanly
            self.log.emit("No PDFs to convert.")
            self.finished.emit(0, 0, 0)
            return

        backend_name = self.settings.get("ocr_backend", "surya")
        # The surya backend ignores the `lang` setting; warn so the user knows
        if backend_name == "surya" and (self.settings.get("lang", "en") or "en") != "en":
            self.log.emit("WARNING: surya backend ignores the `lang` setting — the EPUB tag reflects it, but OCR runs backend-detected.")

        cpu_cores = detect_cpu_cores()  # used for OCR parallelism
        pending_done = []  # (key, epub_file) pairs waiting on background EPUB builds
        # Resume support: load prior progress; a corrupt file is treated as empty
        progress, stale = load_resume_progress(self.output_dir)
        epub_done = load_epub_done(self.output_dir)
        if progress_corrupt(self.output_dir):
            self.log.emit("WARNING: .progress.json is corrupt — treating all PDFs as untracked.")
        else:
            for k in stale:
                self.log.emit(f"WARNING: done-marked {Path(k).name} lacks finished_at — treating as untracked")
        self.log.emit(f"Processing {total} PDF(s) with parallel workers: {self.settings['parallel']}")
        # Main conversion loop

        try:
            for idx, pdf in enumerate(pdfs, 1):
                # Pause between files: wait until resumed or cancelled (poll every 0.1s)
                while self._pause.is_set():
                    if self._cancel.is_set():
                        self.log.emit("Cancellation requested — stopping.")
                        break
                    self._pause.wait(0.1)
                if self._cancel.is_set():
                    self.log.emit("Cancellation requested — stopping.")
                    break

                # Resume strategy: skip PDFs already done; retry pending/failed;
                # fall back to the Markdown-existence check for untracked PDFs
                key = str(pdf)
                status = progress.get(key)
                md_file = self._md_path_for(pdf)
                md_exists = md_file.exists() and md_file.stat().st_size > 0
                epub_file_early = self._epub_path_for(pdf)
                epub_ok = epub_file_early.exists() and epub_file_early.stat().st_size > 0

                epub_done_val = epub_done.get(key)
                if md_exists and epub_ok and epub_done_val is not False:
                    # Both deliverables present — skip entirely
                    skipped += 1
                    self.log.emit(f"  [SKIP] {pdf.name} (already done)")
                    self.overall_progress.emit(idx, total)
                    continue
                if md_exists and (not epub_ok or epub_done_val is False) and status in ("done", None):
                    # Markdown exists but EPUB is missing/stale — do NOT re-run OCR;
                    # only rebuild the EPUB. status None = untracked but md exists.
                    set_status(self.output_dir, key, "pending")
                    converted += 1
                    self.log.emit(f"  [EPUB-REBUILD] {pdf.name} (OCR skipped — md exists)")
                    t0 = time.time()
                    self.file_started.emit(str(pdf), idx)  # per-file bar/ETA start
                    epub_result = self._make_epub(pdf, md_file, epub_file_early)
                    if epub_result == "launched":
                        pending_done.append((key, epub_file_early))
                        self.file_done.emit(str(pdf), True, time.time() - t0, idx)  # per-file bar/ETA done
                    elif epub_result == "skipped":
                        set_status(self.output_dir, key, "done")
                        set_epub_done(self.output_dir, key, True)
                        self.epub_outcome.emit(key, True)
                        self.file_done.emit(str(pdf), True, time.time() - t0, idx)
                    else:
                        converted -= 1
                        failed += 1
                        set_status(self.output_dir, key, "failed", "EPUB build failed to launch")
                        set_epub_done(self.output_dir, key, False)
                        self.file_done.emit(str(pdf), False, time.time() - t0, idx)  # failed: bar→0, ETA out
                        self.failed.emit(str(pdf), "EPUB build failed to launch")
                    self.overall_progress.emit(idx, total)
                    continue
                # Done-marked but deliverable is gone (stale progress) — fall through and re-run
                set_status(self.output_dir, key, "pending")
                self.file_started.emit(str(pdf), idx)
                self.log.emit(f"  [START] {pdf.name}")

                # OCR the PDF via the shared pipeline (selected OCR backend)
                t0 = time.time()
                reason = None
                try:
                    result = run_single_pdf(
                        pdf, self._ocr_out_dir(pdf),
                        self.settings["parallel"], self.settings["dpi"],
                        cpu_cores,
                        progress_cb=lambda frac, p=pdf: self.file_progress.emit(str(p), frac),
                        backend=backend,
                        lang=self.settings.get("lang", "en") or "en",
                        preserve_folders=self._preserve_folders(),
                    )
                except Exception as e:
                    # Per-file failure: record and continue with the next PDF
                    result = None
                    reason = str(e)
                elapsed = time.time() - t0

                if result is None:
                    failed += 1
                    reason = reason or f"OCR failed ({backend.name} returned no result)"
                    set_status(self.output_dir, key, "failed", reason)
                    self.log.emit(f"  [FAIL]  {pdf.name}: {reason}")
                    self.file_done.emit(str(pdf), False, elapsed, idx)
                    self.failed.emit(str(pdf), reason)
                    self.overall_progress.emit(idx, total)
                    continue

                converted += 1
                self.log.emit(f"  [DONE] {pdf.name} ({elapsed:.1f}s)")
                self.file_done.emit(str(pdf), True, elapsed, idx)

                # Inject PDF metadata, then launch the EPUB build as a background job
                self._inject_metadata(pdf, md_file)
                self.markdown_created.emit(str(md_file))

                epub_file = self._epub_path_for(pdf)
                epub_result = self._make_epub(pdf, md_file, epub_file)
                if epub_result == "launched":
                    pending_done.append((key, epub_file))
                elif epub_result == "skipped":
                    # Already built — count as converted, mark done
                    set_status(self.output_dir, key, "done")
                    set_epub_done(self.output_dir, key, True)
                    self.epub_outcome.emit(key, True)
                else:
                    converted -= 1
                    failed += 1
                    set_status(self.output_dir, key, "failed", "EPUB build failed to launch")
                    set_epub_done(self.output_dir, key, False)
                    self.epub_outcome.emit(str(pdf), False)
                    self.failed.emit(str(pdf), "EPUB build failed to launch")

                self.overall_progress.emit(idx, total)

            # All PDFs processed — wait for background EPUB builds
            outcomes = self._wait_for_epub_jobs()
            rc_map = dict(outcomes)
            bad_keys = set()
            for key, epub_file in pending_done:
                rc = rc_map.get(epub_file)
                ok = rc == 0
                set_epub_done(self.output_dir, key, ok)
                if ok:
                    set_status(self.output_dir, key, "done")
                    self.epub_outcome.emit(key, True)
                else:
                    set_status(self.output_dir, key, "failed", "EPUB build failed")
                    self.epub_outcome.emit(key, False)
                    self.failed.emit(key, "EPUB build failed")
                    bad_keys.add(key)
            if bad_keys:
                # Files whose EPUB build failed do not count as converted.
                converted -= len(bad_keys)
                failed += len(bad_keys)
            self.finished.emit(converted, skipped, failed)

        except Exception as e:
            # Top-level guard: never let the thread die silently — log, kill subprocesses, and signal
            self.log.emit(f"Conversion error: {e}")
            try:
                self._epub_jobs.kill_all()
            except Exception:
                pass
            self.finished.emit(converted, skipped, failed)

    def _epub_path_for(self, pdf: Path) -> Path:
        """EPUB path via the shared rule: explicit output folder → output folder;
        default → next to the source PDF."""
        from pdfs_to_epub.pipeline import epub_path_for
        explicit = bool(self.settings.get("output_dir"))  # explicit folder vs. default beside-source
        # Same source_dir rule as the Markdown layout (B1 fix — always
        # source-relative so same-stem PDFs in different subfolders never collide).
        rel = self._rel_parent(pdf)
        preserve = self._preserve_folders()
        if preserve and rel is not None:
            return epub_path_for(Path(pdf).resolve(), self._source_dir(), self.output_dir, explicit)
        return epub_path_for(Path(pdf).resolve(), Path(pdf).parent, self.output_dir, explicit, preserve)

    def _inject_metadata(self, pdf: Path, md_file: Path) -> None:
        """Inject PDF metadata as YAML front-matter into the Markdown file."""
        try:
            inject_metadata_for(pdf, md_file, lang=self.settings.get("lang", "en") or "en")
            self.log.emit("  metadata injected")
        except Exception as e:
            # Non-fatal: conversion still proceeds without front-matter
            self.log.emit(f"  [WARN] metadata injection failed: {e}")

    def _make_epub(self, pdf: Path, md_file: Path, epub_file: Path) -> str:
        """Launch the EPUB build as a background subprocess (like the CLI).

        Returns "launched", "skipped" (already built) or "failed".
        """
        self.log.emit(f"  Building EPUB: {epub_file.name}")
        try:
            epub_file.parent.mkdir(parents=True, exist_ok=True)
            proc, status = launch_epub_job(md_file, epub_file, bool(self.settings.get("strict_epub")), cover=cover_image(pdf, md_file.parent))
            if status == "skipped":
                # Already built — do not relaunch; treat as done, not a failure
                self.log.emit(f"  [EPUB SKIP] {epub_file.name}")
                return "skipped"
            self._epub_jobs.add(proc, epub_file)  # tracked so cancel/wait_all can act on it
            return "launched"
        except Exception as e:
            self.log.emit(f"  [EPUB ✗] {epub_file.name}: {e}")
            return "failed"

    def _wait_for_epub_jobs(self) -> list[tuple]:
        """Wait for background EPUB jobs (tolerating failures) and log the outcome.

        On cancel: kill outstanding jobs immediately instead of waiting — a
        Cancel must never hang on a 3h EPUB job (B7).
        """
        # Cancel: kill outstanding jobs immediately instead of waiting — a
        # Cancel must never hang on a long EPUB job (B7).
        def _on_done(epub_file, rc):
            self.log.emit(f"  [EPUB {'✗' if rc != 0 else '✓'}] {epub_file.name}")

        outcomes = wait_with_progress(
            self._epub_jobs,
            on_done=_on_done,
            kill_on_cancel=self._cancel.is_set(),
        )
        return outcomes


# ─── Settings dialog ──────────────────────────────────────────────────────────

class SettingsDialog(QDialog):
    def __init__(self, settings: dict, parent: QWidget | None = None) -> None:
        # Build the settings form from the current settings dict
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.setMinimumWidth(630)

        form = QFormLayout()

        # Running-hours gate: restricts conversion to a daily window (wrap-aware)
        self.running_hours_check = QCheckBox("Run During Set Hours?")
        self.running_hours_check.setObjectName("runningHoursCheck")
        self.running_hours_check.setChecked(settings.get("running_hours_enabled", False))
        self.running_hours_check.toggled.connect(self._toggle_running_hours)
        form.addRow("", self.running_hours_check)

        # Start hour of the allowed window (00–23, shown as zero-padded text)
        self.start_hour_combo = QComboBox()
        self.start_hour_combo.setObjectName("startHourCombo")
        self.start_hour_combo.addItems([f"{h:02d}" for h in range(24)])
        self.start_hour_combo.setCurrentText(f"{settings.get('start_hour', 0):02d}")
        self.start_hour_combo.setVisible(settings.get("running_hours_enabled", False))
        form.addRow("Start Hour:", self.start_hour_combo)

        # Stop hour of the allowed window (midnight-wrap handled by in_window)
        self.stop_hour_combo = QComboBox()
        self.stop_hour_combo.setObjectName("stopHourCombo")
        self.stop_hour_combo.addItems([f"{h:02d}" for h in range(24)])
        self.stop_hour_combo.setCurrentText(f"{settings.get('stop_hour', 8):02d}")
        self.stop_hour_combo.setVisible(settings.get("running_hours_enabled", False))
        form.addRow("Stop Hour:", self.stop_hour_combo)

        # OCR parallel worker count (1–64)
        self.parallel = QSpinBox()
        self.parallel.setObjectName("parallelSpin")
        self.parallel.setRange(1, 64)
        self.parallel.setValue(settings["parallel"])
        form.addRow("Parallel workers:", self.parallel)

        from pdfs_to_epub.ocr import available_backends
        # Available OCR engines (from the shared ocr module)
        self.ocr_backend = QComboBox()
        self.ocr_backend.setObjectName("ocrBackendCombo")
        self.ocr_backend.addItems(available_backends())
        cur_backend = settings.get("ocr_backend", "surya")
        idx = self.ocr_backend.findText(cur_backend)
        self.ocr_backend.setCurrentIndex(max(idx, 0))
        form.addRow("OCR backend:", self.ocr_backend)

        # Target language for metadata tagging (surya backend ignores it — see run() warning)
        self.lang = QLineEdit(settings.get("lang", "en") or "en")
        self.lang.setObjectName("langEdit")
        self.lang.setPlaceholderText("e.g. en, fr, de")
        form.addRow("Language:", self.lang)

        # DPI for OCR rasterization; uncommon values already saved are preserved
        self.dpi = QComboBox()
        self.dpi.setObjectName("dpiCombo")
        self.dpi.addItems(["50", "64", "96", "128", "150", "200", "300", "400", "500", "600", "1200"])
        cur_dpi = str(settings["dpi"])
        idx = self.dpi.findText(cur_dpi)
        if idx < 0:
            # Settings holds a DPI not in the common list — keep it visible
            # instead of silently rewriting it to a default.
            self.dpi.addItem(cur_dpi)
            idx = self.dpi.count() - 1
        self.dpi.setCurrentIndex(idx)
        form.addRow("DPI:", self.dpi)

        # Optional explicit output folder; empty = default (next to the source PDF)
        self.output_edit = QLineEdit(settings.get("output_dir", ""))
        self.output_edit.setObjectName("outputEdit")
        self.output_edit.setPlaceholderText("(default: <source>/output)")
        self.btn_browse = QPushButton("Browse…")
        self.btn_browse.setObjectName("browseOutputButton")
        self.btn_browse.clicked.connect(self._browse_output)
        out_row = QHBoxLayout()
        out_row.addWidget(self.output_edit)
        out_row.addWidget(self.btn_browse)
        form.addRow("Output folder:", out_row)

        # Persist a timestamped log file for the run
        self.save_logs = QCheckBox("Save logs to a file")
        self.save_logs.setObjectName("saveLogsCheck")
        self.save_logs.setChecked(settings.get("save_logs", False))
        form.addRow("Save logs:", self.save_logs)

        # Keep (or delete after conversion) the intermediate .md files
        self.keep_markdown = QCheckBox("Keep intermediary markdown files")
        self.keep_markdown.setObjectName("keepMarkdownCheck")
        self.keep_markdown.setChecked(settings.get("keep_markdown", True))
        form.addRow("", self.keep_markdown)

        # Preserve the source folder's relative layout under the output root
        self.preserve_folders = QCheckBox("Preserve folder structure")
        self.preserve_folders.setObjectName("preserveFoldersCheck")
        self.preserve_folders.setChecked(settings.get("preserve_folders", True))
        form.addRow("", self.preserve_folders)


        # Fonts (variable-width + fixed-width)
        families = sorted(available_families())
        # Sans-serif (variable-width) font for the UI
        self.font_sans = QComboBox()
        self.font_sans.setObjectName("fontSansCombo")
        default_sans_fam = resolve_font(settings.get("font_sans"), default_sans())
        self.font_sans.addItems([default_sans_fam] + [f for f in families if f != default_sans_fam])
        self.font_sans.setCurrentText(default_sans_fam)
        self.font_preview_sans = QLabel("PDF → EPUB Converter 0123456789")
        self.font_preview_sans.setObjectName("fontPreviewSans")
        self.font_preview_sans.setFont(QFont(default_sans_fam, 13, QFont.Bold))
        form.addRow("Sans font:", self.font_sans)
        form.addRow("", self.font_preview_sans)

        # Monospace font for code/log-like areas
        self.font_mono = QComboBox()
        self.font_mono.setObjectName("fontMonoCombo")
        default_mono_fam = resolve_font(settings.get("font_mono"), default_mono())
        self.font_mono.addItems([default_mono_fam] + [f for f in families if f != default_mono_fam])
        self.font_mono.setCurrentText(default_mono_fam)
        self.font_preview_mono = QLabel("PDF → EPUB Converter 0123456789")
        self.font_preview_mono.setObjectName("fontPreviewMono")
        self.font_preview_mono.setFont(QFont(default_mono_fam, 9))
        form.addRow("Mono font:", self.font_mono)
        form.addRow("", self.font_preview_mono)
        self.font_sans.currentTextChanged.connect(self._update_font_preview)
        self.font_mono.currentTextChanged.connect(self._update_font_preview)

        # Prefix for the timestamped log file (empty = default next to first PDF)
        self.log_file_edit = QLineEdit(settings.get("log_file", ""))
        self.log_file_edit.setObjectName("logFileEdit")
        self.log_file_edit.setPlaceholderText("(default: <source>/pdfs-to-epub.log)")
        self.btn_log_browse = QPushButton("Browse…")
        self.btn_log_browse.setObjectName("browseLogButton")
        self.btn_log_browse.clicked.connect(self._browse_log_file)
        log_row = QHBoxLayout()
        log_row.addWidget(self.log_file_edit)
        log_row.addWidget(self.btn_log_browse)
        self.log_file_row_widget = self.log_file_edit
        form.addRow("Log file:", log_row)
        self.log_row_label = form.labelForField(self.log_file_edit)
        self._set_log_row_visible(settings.get("save_logs", False))
        self.save_logs.toggled.connect(self._set_log_row_visible)

        # Ok applies via accept(); Cancel rejects and discards changes
        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(btns)

    def _toggle_running_hours(self, enabled: bool) -> None:
        """Show/hide the start/stop hour combos with the running-hours toggle."""
        # Hides the window pickers when the gate is disabled so they don't confuse the user
        self.start_hour_combo.setVisible(enabled)
        self.stop_hour_combo.setVisible(enabled)

    def _set_log_row_visible(self, enabled: bool) -> None:
        """Show/hide the log-file row with the save-logs toggle."""
        # Hides the log path field/button/label until logging is enabled
        self.log_file_edit.setVisible(enabled)
        self.btn_log_browse.setVisible(enabled)
        if self.log_row_label is not None:
            self.log_row_label.setVisible(enabled)

    def _browse_output(self) -> None:
        """Pick an output folder via the file dialog and store it."""
        # Picker returns empty string when cancelled — only set on a real selection
        folder = QFileDialog.getExistingDirectory(self, "Select output folder", self.output_edit.text().strip() or "")
        if folder:
            self.output_edit.setText(folder)

    def _browse_log_file(self) -> None:
        """Pick a log file via the save dialog and store it."""
        # Fallback default name shown when no log file is set yet
        file, _ = QFileDialog.getSaveFileName(
            self, "Select log file", self.log_file_edit.text().strip() or "pdfs-to-epub.log",
            "Log files (*.log *.txt);;All files (*)")
        if file:
            self.log_file_edit.setText(file)

    def _update_font_preview(self) -> None:
        """Update the preview labels to the chosen families."""
        sans = self.font_sans.currentText()
        mono = self.font_mono.currentText()
        # Refresh both preview labels to the chosen families
        self.font_preview_sans.setFont(QFont(sans, 13, QFont.Bold))
        self.font_preview_mono.setFont(QFont(mono, 9))

    def values(self) -> dict:
        """Return the current form values as a settings dict.

        Hour/DPI values come from combo text; language defaults to 'en' when blank.
        """
        return {
            "running_hours_enabled": self.running_hours_check.isChecked(),
            "start_hour": int(self.start_hour_combo.currentText()),
            "stop_hour": int(self.stop_hour_combo.currentText()),
            "parallel": self.parallel.value(),
            "dpi": int(self.dpi.currentText()),
            "output_dir": self.output_edit.text().strip(),
            "save_logs": self.save_logs.isChecked(),
            "log_file": self.log_file_edit.text().strip(),
            "keep_markdown": self.keep_markdown.isChecked(),
            "preserve_folders": self.preserve_folders.isChecked(),
            "ocr_backend": self.ocr_backend.currentText(),
            "lang": self.lang.text().strip() or "en",
            "font_sans": self.font_sans.currentText(),
            "font_mono": self.font_mono.currentText(),
        }



class DroppableFrame(QFrame):
    def __init__(self, parent: QWidget | None = None, theme: str = "dark") -> None:
        # Drop zone: accepts dragged PDFs/folders and forwards them to the main window
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setFrameStyle(QFrame.StyledPanel | QFrame.Sunken)
        self.setMinimumHeight(90)
        self.theme = theme
        self._restyle()

    def _restyle(self) -> None:
        """Apply the current theme's colors."""
        c = theme_colors(self.theme)
        self.setStyleSheet(
            f"QFrame {{ background: {c['dropzone_bg']}; border: 2px dashed {c['dropzone_border']}; border-radius: 8px; }}")
    def dragEnterEvent(self, event) -> None:
        """Accept the drop if the drag carries URLs (files/folders)."""
        # Accept only file/folder drags; other mime types are left to the default reject
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
    def dropEvent(self, event) -> None:
        """Forward dropped paths to the main window's add handler."""
        paths = [Path(u.toLocalFile()) for u in event.mimeData().urls()]  # local file/folder URLs
        win = self.window()
        # Forward to the main window (duck-typed) — drop zone is independent of MainWindow
        if win and hasattr(win, "_add_paths"):
            win._add_paths(paths)
        event.acceptProposedAction()

# ─── File list widget ─────────────────────────────────────────────────────────

class _FileListWidget(QListWidget):
    delete_requested = Signal()

    def keyPressEvent(self, event) -> None:
        """Emit delete_requested on Delete/Backspace; otherwise pass through."""
        # Delete/Backspace removes the current selection without touching focus
        if event.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            self.delete_requested.emit()
            return
        super().keyPressEvent(event)


# ─── Main window ──────────────────────────────────────────────────────────────

class MainWindow(QMainWindow):
    def __init__(self) -> None:
        # Build the UI, load settings, and log a ready message
        super().__init__()
        self.setWindowTitle("PDFs → EPUB Converter")
        self.resize(980, 720)

        self.pdfs: list[Path] = []
        self.settings = load_settings()  # persisted user settings (DPI/parallel/fonts/theme/...)
        self.worker: ConversionWorker | None = None  # None between runs
        self.theme = self.settings.get("theme", "dark")
        self._theme_widgets: list[tuple] = []  # (widget, style_fn) for theme re-apply
        self._durations: list[float] = []  # per-file elapsed seconds, drives ETA
        self._active_path: str | None = None  # path of the file currently converting
        self._total = 0  # total files in the current run (ETA denominator)
        self._queue_out: Path | None = None  # output dir of the current run (for re-queue status)

        self._build_ui()
        self._refresh_convert_button()
        self._log("Ready. Drag & drop PDFs or folders onto the drop zone, or use the buttons.")

    # ── UI construction ──

    def _build_ui(self) -> None:
        # Build the main window: header, hardware bar, drop zone, buttons, list, progress, log, status bar
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(8)

        # Header
        header = QHBoxLayout()
        # Title + settings/help buttons (theme toggle, settings, help, YAML pane)
        self.title_label = QLabel("PDF → EPUB Converter")
        self.title_label.setObjectName("titleLabel")
        title = self.title_label
        title.setFont(QFont("Sans", 20, QFont.Bold))
        header.addWidget(title)
        header.addStretch()

        self.btn_theme = QPushButton("☀ Light" if self.theme == "dark" else "🌙 Dark")
        self.btn_theme.setObjectName("themeButton")
        self.btn_theme.setFixedWidth(88)
        self.btn_theme.clicked.connect(self._toggle_theme)
        header.addWidget(self.btn_theme)

        self.btn_settings = QPushButton("⚙ Settings")
        self.btn_settings.setObjectName("settingsButton")
        self.btn_settings.clicked.connect(self._open_settings)
        header.addWidget(self.btn_settings)

        self.btn_help = QPushButton("?")
        self.btn_help.setObjectName("helpButton")
        self.btn_help.setFixedWidth(32)
        self.btn_help.clicked.connect(self._show_help)
        header.addWidget(self.btn_help)

        self.btn_yaml = QPushButton("✎ YAML")
        self.btn_yaml.setObjectName("yamlButton")
        self.btn_yaml.setFixedWidth(88)
        self.btn_yaml.clicked.connect(self._toggle_yaml_pane)
        header.addWidget(self.btn_yaml)
        root.addLayout(header)

        # settings.yml editor pane (compact, collapsible)
        self.yaml_group = QGroupBox("settings.yml")
        self.yaml_group.setObjectName("yamlGroup")
        yaml_layout = QVBoxLayout(self.yaml_group)
        yaml_layout.setContentsMargins(8, 8, 8, 8)
        self.yaml_editor = QPlainTextEdit()
        self.yaml_editor.setObjectName("yamlEditor")
        self.yaml_editor.setPlaceholderText("Loading settings.yml…")
        self.yaml_editor.setMaximumHeight(180)
        yaml_layout.addWidget(self.yaml_editor)
        yaml_btns = QHBoxLayout()
        self.btn_yaml_save = QPushButton("Save")
        self.btn_yaml_save.setObjectName("yamlSaveButton")
        self.btn_yaml_save.clicked.connect(self._save_yaml)
        yaml_btns.addWidget(self.btn_yaml_save)
        self.btn_yaml_reload = QPushButton("Reload")
        self.btn_yaml_reload.setObjectName("yamlReloadButton")
        self.btn_yaml_reload.clicked.connect(self._load_yaml)
        yaml_btns.addWidget(self.btn_yaml_reload)
        yaml_btns.addStretch()
        yaml_layout.addLayout(yaml_btns)
        self.yaml_group.setVisible(False)
        root.addWidget(self.yaml_group)

        # Hardware info bar
        # Show CPU/RAM/GPU summary (best-effort; empty GPU shown as "no GPU")
        from pdfs_to_epub.hardware import hardware_summary
        summary = hardware_summary()
        cores = summary["cores"]
        ram = summary["ram_mb"]
        vram = summary["vram_mb"]
        gpu = summary["gpu_display"]
        info = QLabel(f"CPU: {cores} cores  |  RAM: {ram} MB  |  GPU: {gpu} ({vram} MB VRAM)")
        self._register_theme_widget(info, lambda: f"color: {theme_colors(self.theme)['muted']}; font-size: 11px;")
        self.info_label = info
        self.info_label.setObjectName("infoLabel")
        root.addWidget(info)

        # Drop zone
        self.drop_zone = DroppableFrame(parent=None, theme=self.theme)
        self.drop_zone.setObjectName("dropZone")
        # Drop zone is re-styled via its own _restyle() (theme stored on the widget)
        self._register_theme_widget(self.drop_zone, lambda: None)
        # Drag & drop area
        drop_layout = QVBoxLayout(self.drop_zone)
        drop_label = QLabel("Drag & drop PDFs or folders here")
        drop_label.setAlignment(Qt.AlignCenter)
        drop_label.setFont(QFont("Sans", 13, QFont.Bold))  # family swapped by _apply_fonts
        self._register_theme_widget(drop_label, lambda: f"color: {theme_colors(self.theme)['muted']};")
        self.drop_label = drop_label
        drop_layout.addWidget(drop_label)
        root.addWidget(self.drop_zone)

        # Buttons row
        btn_row = QHBoxLayout()
        # Add/Remove/Clear/Convert/Cancel/Show Log buttons
        self.btn_add_files = QPushButton("Add PDFs…")
        self.btn_add_files.setObjectName("addFilesButton")
        self.btn_add_files.clicked.connect(self._add_files)
        btn_row.addWidget(self.btn_add_files)
        self.btn_add_folder = QPushButton("Add Folder…")
        self.btn_add_folder.setObjectName("addFolderButton")
        self.btn_add_folder.clicked.connect(self._add_folder)
        btn_row.addWidget(self.btn_add_folder)
        self.btn_remove = QPushButton("Remove")
        self.btn_remove.setObjectName("removeButton")
        self.btn_remove.clicked.connect(self._remove_selected)
        btn_row.addWidget(self.btn_remove)
        self.btn_clear = QPushButton("Clear List")
        self.btn_clear.setObjectName("clearButton")
        self.btn_clear.clicked.connect(self._clear_list)
        btn_row.addWidget(self.btn_clear)
        btn_row.addStretch()
        # Convert button — styled green; toggles pause/resume while running
        self.btn_convert = QPushButton("▶ Convert")
        self.btn_convert.setObjectName("convertButton")
        self.btn_convert.setFont(QFont("Sans", 12, QFont.Bold))  # family swapped by _apply_fonts
        self.btn_convert.setStyleSheet("background: #2ea02e; color: white; padding: 8px 22px; border-radius: 6px; border: 1px solid #2ea02e;")
        self.btn_convert.clicked.connect(self._on_convert_clicked)
        btn_row.addWidget(self.btn_convert)
        self.btn_cancel = QPushButton("Cancel")
        self.btn_cancel.setObjectName("cancelButton")
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self._cancel_conversion)
        btn_row.addWidget(self.btn_cancel)
        self.btn_toggle_log = QPushButton("Show Log")
        self.btn_toggle_log.setObjectName("toggleLogButton")
        self.btn_toggle_log.setFixedWidth(110)
        self.btn_toggle_log.clicked.connect(self._toggle_log)
        btn_row.addWidget(self.btn_toggle_log)
        self.btn_requeue = QPushButton("Re-queue Failed")
        self.btn_requeue.setObjectName("requeueButton")
        self.btn_requeue.setEnabled(False)
        self.btn_requeue.clicked.connect(self._requeue_failed)
        btn_row.addWidget(self.btn_requeue)
        root.addLayout(btn_row)

        # File list + per-file progress
        self.file_list = _FileListWidget()
        self.file_list.setObjectName("fileList")
        # List of PDFs to convert
        self.file_list.setMaximumHeight(160)
        self.file_list.setStyleSheet("font-size: 11px;")
        self.file_list.setSelectionMode(QListWidget.ExtendedSelection)
        self.file_list.delete_requested.connect(self._remove_selected)
        root.addWidget(self.file_list)

        # Overall progress
        self.overall_bar = QProgressBar()
        self.overall_bar.setObjectName("overallBar")
        # Overall progress bar (max set to file count at run start)
        self.overall_bar.setValue(0)
        self.overall_bar.setFormat("Overall: %p% (%v / %m)")
        self.overall_bar.setMinimumHeight(22)
        bar_row = QHBoxLayout()
        bar_row.addWidget(self.overall_bar, stretch=1)
        self.eta_label = QLabel("ETA: —")
        self.eta_label.setObjectName("etaLabel")
        self._register_theme_widget(self.eta_label, lambda: f"color: {theme_colors(self.theme)['muted']}; font-size: 11px;")
        bar_row.addWidget(self.eta_label)
        root.addLayout(bar_row)

        # Current file progress
        self.current_label = QLabel("No file selected")
        self.current_label.setObjectName("currentFileLabel")
        # Per-file progress indicator (label + bar)
        self._register_theme_widget(self.current_label, lambda: f"color: {theme_colors(self.theme)['text']};")
        root.addWidget(self.current_label)
        self.current_bar = QProgressBar()
        self.current_bar.setObjectName("currentBar")
        self.current_bar.setRange(0, 100)
        self.current_bar.setValue(0)
        self.current_bar.setMinimumHeight(14)
        root.addWidget(self.current_bar)

        # Failed-files listing
        self.failed_group = QGroupBox("Failed")
        self.failed_group.setObjectName("failedGroup")
        failed_layout = QVBoxLayout(self.failed_group)
        self.failed_list = QListWidget()
        self.failed_list.setObjectName("failedList")
        self.failed_list.setMaximumHeight(140)
        self.failed_list.setSelectionMode(QListWidget.ExtendedSelection)
        failed_layout.addWidget(self.failed_list)
        self.failed_group.setVisible(False)
        root.addWidget(self.failed_group)

        # Log console
        log_group = QGroupBox("Log")
        # Hidden log console (toggled by Show Log button)
        log_layout = QVBoxLayout(log_group)
        self.log_view = QTextEdit()
        self.log_view.setObjectName("logConsole")
        self.log_view.setReadOnly(True)  # log output is append-only
        self.log_view.setFont(QFont("Monospace", 9))
        self._register_theme_widget(self.log_view, lambda: f"background: {theme_colors(self.theme)['log_bg']}; color: {theme_colors(self.theme)['log_text']};")
        log_layout.addWidget(self.log_view)
        self.log_group = log_group
        self.log_group.setObjectName("logGroup")
        self.log_view_visible = False
        # Log hidden by default; toggled by Show Log
        log_group.setVisible(False)
        root.addWidget(log_group, stretch=1)
        # Initial window height (log hidden); heights are computed dynamically in _toggle_log
        self.resize(self.width(), 720)

        # Status bar
        self.status = QStatusBar()
        self.status.setObjectName("statusBar")
        # Bottom status bar — single line feedback (Idle/Converting/Done/...)
        self.setStatusBar(self.status)
        self.status.showMessage("Idle")

        # Apply theme and fonts last so every explicit-styled/font widget gets its values
        # (later _apply_fonts walks the tree, overriding widget-level families)
        self._apply_theme()
        self._apply_fonts()

    # ── Drag & drop ──

    def _add_paths(self, paths: list[Path]) -> None:
        # Add PDFs from dragged paths (files or folders, recursive)
        from pdfs_to_epub.pipeline import find_pdfs
        for p in paths:
            if p.is_file() and p.suffix.lower() == ".pdf":
                # Single PDF dropped — add directly
                self._add_pdf(p)
            elif p.is_dir():
                # Folder — recursively enqueue every PDF inside
                for pdf in find_pdfs(p):
                    self._add_pdf(pdf)

    def _add_pdf(self, pdf: Path) -> None:
        # Add a PDF to the list (deduplicated)
        pdf = pdf.resolve()
        if pdf in self.pdfs:
            return  # dedup — same PDF never appears twice in the queue
        self.pdfs.append(pdf)
        item = QListWidgetItem(str(pdf))
        item.setForeground(QColor(theme_colors(self.theme)["muted"]))
        self.file_list.addItem(item)
        self._refresh_convert_button()

    def _add_files(self) -> None:
        """Pick one or more PDFs via the file dialog and add them."""
        files, _ = QFileDialog.getOpenFileNames(self, "Select PDFs", "", "PDF files (*.pdf)")
        for f in files:
            self._add_pdf(Path(f))

    def _add_folder(self) -> None:
        """Pick a folder and add every PDF inside it (recursive)."""
        folder = QFileDialog.getExistingDirectory(self, "Select folder containing PDFs")
        if folder:
            from pdfs_to_epub.pipeline import find_pdfs
            for pdf in find_pdfs(Path(folder)):
                self._add_pdf(pdf)

    def _remove_selected(self) -> None:
        selected = self.file_list.selectedItems()
        if not selected:
            return
        selected_paths = {Path(item.text()).resolve() for item in selected}
        # Remove from pdfs list (keep order)
        self.pdfs = [p for p in self.pdfs if p.resolve() not in selected_paths]
        # Remove from the list widget (takeItem removes without deleting)
        for item in selected:
            self.file_list.takeItem(self.file_list.row(item))
        self.status.showMessage(f"Removed {len(selected_paths)} file(s)")
        self._refresh_convert_button()

    def _clear_list(self) -> None:
        """Clear the PDF list and reset progress/status."""
        # Reset queue + progress + status bars to idle
        self.pdfs.clear()
        self.file_list.clear()
        self.overall_bar.setValue(0)
        self.current_bar.setValue(0)
        self.current_label.setText("No file selected")
        self.status.showMessage("Idle")
        self.failed_list.clear()
        self._refresh_failed_ui()
        self.eta_label.setText("ETA: —")
        self._refresh_convert_button()

    def _register_theme_widget(self, widget, style_fn) -> None:
        """Track a widget whose inline stylesheet depends on the theme."""
        style = style_fn()
        if style:
            widget.setStyleSheet(style)
        self._theme_widgets.append((widget, style_fn))

    def _apply_theme(self) -> None:
        """Re-apply the app stylesheet and theme-aware inline styles."""
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(build_qss(self.theme))  # app-wide QSS
        for widget, style_fn in self._theme_widgets:
            # Drop zone re-skins itself via _restyle() with the new theme
            if widget is self.drop_zone:
                widget.theme = self.theme
                widget._restyle()
                continue
            style = style_fn()
            if style:
                widget.setStyleSheet(style)
        self.drop_label.setStyleSheet(f"color: {theme_colors(self.theme)['muted']};")
        self.drop_zone._restyle()

    def _apply_fonts(self) -> None:
        """Apply the configured sans/mono families to the app and every widget.

        QApplication.setFont only re-styles widgets created after it — widgets
        constructed earlier keep their explicit family (e.g. "Sans"). So walk
        the widget tree and re-set every widget's family (mono for the log
        view), preserving size/weight/italic.
        """
        sans = resolve_font(self.settings.get("font_sans"), default_sans())
        mono = resolve_font(self.settings.get("font_mono"), default_mono())
        # Cache the resolved families so settings and the next run agree
        self.settings["font_sans"] = sans
        self.settings["font_mono"] = mono
        app = QApplication.instance()
        if app is not None:
            app.setFont(QFont(sans, 10))
        self.title_label.setFont(QFont(sans, 20, QFont.Bold))
        self.drop_label.setFont(QFont(sans, 13, QFont.Bold))
        self.btn_convert.setFont(QFont(sans, 12, QFont.Bold))
        self.log_view.setFont(QFont(mono, 9))
        for w in self.findChildren(QWidget):
            # Log view keeps mono; everything else takes the sans family, preserving size/weight/italic
            if w is self.log_view:
                continue
            f = w.font()
            w.setFont(QFont(sans, f.pointSize() if f.pointSize() > 0 else 10, f.weight(), f.italic()))

    def _toggle_theme(self) -> None:
        """Switch dark/light, persist, and re-apply immediately."""
        # Flip theme, persist, then re-apply both stylesheet and fonts
        self.theme = "light" if self.theme == "dark" else "dark"
        self.settings["theme"] = self.theme
        save_settings(self.settings)
        self._apply_theme()
        self._apply_fonts()
        self.btn_theme.setText("☀ Light" if self.theme == "dark" else "🌙 Dark")
        self._log(f"Theme: {self.theme}")

    def _refresh_convert_button(self) -> None:
        # Idle: Convert enabled only when the queue is non-empty
        # While running, Convert keeps its label/enabled state (pause/resume controls it)
        if self.worker and self.worker.isRunning():
            return
        self.btn_convert.setText("▶ Convert")
        self.btn_convert.setEnabled(bool(self.pdfs))

    # ── Settings ──

    def _open_settings(self) -> None:
        # Open the settings dialog and persist changes
        dlg = SettingsDialog(self.settings, self)
        if dlg.exec() == QDialog.Accepted:
            # Only applied on OK — values replace the current settings dict
            self.settings.update(dlg.values())
            self._apply_fonts()
            save_settings(self.settings)
            self._log(f"Settings updated: running_hours={self.settings['running_hours_enabled']} ({self.settings['start_hour']:02d}–{self.settings['stop_hour']:02d}), dpi={self.settings['dpi']}, parallel={self.settings['parallel']}")

    def _show_help(self) -> None:
        """Show the help dialog."""
        QMessageBox.information(
            self, "Help",
            "PDFs → EPUB Converter\n\n"
            "• Add PDFs or folders (drag & drop, or buttons)\n"
            "• Press Convert to OCR each PDF and build an EPUB\n"
            "• EPUBs are saved next to the source PDFs\n"
            "• Markdown files are intermediate and hidden from the user\n"
            "• Settings: window, parallel workers, DPI, output folder\n\n"
            "Requires: the selected OCR backend (surya conda env for the surya backend), pandoc, python3.\n"
            "Optional: epubcheck, pypdfium2.")

    # ── settings.yml editor pane ──

    def _yaml_path(self) -> Path:
        return Path(SETTINGS_FILE)

    def _load_yaml(self) -> None:
        try:
            text = self._yaml_path().read_text(encoding="utf-8")
        except Exception:
            text = "# settings.yml not found yet — edit and Save to create it\n"
        self.yaml_editor.setPlainText(text)

    def _toggle_yaml_pane(self) -> None:
        visible = not self.yaml_group.isVisible()
        self.yaml_group.setVisible(visible)
        self.btn_yaml.setText("✎ YAML ✕" if visible else "✎ YAML")
        if visible:
            self._load_yaml()

    def _save_yaml(self) -> None:
        try:
            import yaml as _yaml
            # Validate parseable YAML with a mapping at the top level
            data = _yaml.safe_load(self.yaml_editor.toPlainText() or "{}")
            if data is not None and not isinstance(data, dict):
                raise ValueError("top level must be a mapping")
            self._yaml_path().parent.mkdir(parents=True, exist_ok=True)
            self._yaml_path().write_text(self.yaml_editor.toPlainText(), encoding="utf-8")
            # Reload into the in-memory settings so the next convert uses the new file
            self.settings = load_settings()
            self._apply_fonts()
            self._log(f"settings.yml saved: {self._yaml_path()}")
        except Exception as e:
            self._log(f"settings.yml NOT saved: {e}")
            QMessageBox.warning(self, "settings.yml", f"Invalid YAML — not saved:\n{e}")

    # ── Conversion ──

    def _on_convert_clicked(self) -> None:
        # Toggle: idle -> start, running -> pause, paused -> resume
        # (Convert button stays enabled; it is the pause/resume control while running)
        if self.worker and self.worker.isRunning():
            if self.worker.is_paused():
                # Paused -> resume
                self.worker.resume()
                self.btn_convert.setText("Processing…")
                self.status.showMessage("Converting…")
                self._log("Resumed.")
            else:
                # Running -> pause (takes effect between files)
                self.worker.pause()
                self.btn_convert.setText("▶ Resume")
                self.status.showMessage("Paused")
                self._log("Paused — will resume between files.")
            return
        self._start_conversion()

    def _start_conversion(self) -> None:
        # Validate, enforce running-hours window, and launch the worker
        if not self.pdfs:
            # Nothing queued — refuse to start a 0-file run
            QMessageBox.warning(self, "No PDFs", "Add at least one PDF first.")
            return
        if self.worker and self.worker.isRunning():
            # A conversion is already in flight (should be handled by the toggle, but guard anyway)
            return

        # Enforce running-hours window
        if self.settings.get("running_hours_enabled"):
            # Wrap-midnight windows (e.g. 22–6) are handled by the shared predicate
            start = self.settings.get("start_hour", 0)
            stop = self.settings.get("stop_hour", 8)
            now = datetime.now().hour
            if not in_window(start, stop, datetime.now()):
                # Outside the allowed window — warn and abort before any work starts
                QMessageBox.warning(
                    self, "Outside running hours",
                    f"Conversion is only allowed between {start:02d}:00 and {stop:02d}:00.\n"
                    f"Current hour: {now:02d}. Enable 'Run During Set Hours?' or adjust the hours in Settings.")
                return

        # Resolve output dir via the shared facade (D11: one resolution entry)
        from pdfs_to_epub.pipeline import common_ancestor
        from pdfs_to_epub.settings import resolve_context
        # Resolve output dir via the shared facade (D11: one resolution entry)
        source = common_ancestor(self.pdfs)
        try:
            ctx = resolve_context(source, None, settings=self.settings)
        except Exception as e:
            # Output resolution can fail (e.g. invalid folder) — abort with a clear message
            QMessageBox.warning(self, "Invalid output", str(e))
            return
        out = ctx["output_dir"]

        # Per-output-dir run lock: refuse to run when another instance (CLI
        # or another GUI window) is already converting into this folder.
        from pdfs_to_epub.run_lock import acquire_run_lock
        self._run_lock = acquire_run_lock(out)
        if self._run_lock is None:
            QMessageBox.warning(
                self, "Output folder locked",
                f"Another instance is already converting into {out}.\n"
                "Close the other window or use a different output folder.")
            return
        out.mkdir(parents=True, exist_ok=True)  # create before the worker writes into it

        # Button -> Processing, enable Cancel, reset progress bars
        self.btn_convert.setEnabled(True)
        self.btn_convert.setText("Processing…")
        self.btn_cancel.setEnabled(True)
        self.overall_bar.setMaximum(len(self.pdfs))
        self.overall_bar.setValue(0)
        self.current_bar.setValue(0)
        self.status.showMessage("Converting…")
        self._log(f"Starting conversion of {len(self.pdfs)} PDF(s) → EPUB")
        self._log(f"Output folder: {out}")

        # Disable queue-mutating buttons while a conversion is in flight
        self.btn_requeue.setEnabled(False)  # re-queue would race the worker
        self.btn_add_files.setEnabled(False)
        self.btn_add_folder.setEnabled(False)
        self.btn_clear.setEnabled(False)

        # Reset timing/failed tracking and re-populate Failed from prior progress
        self._durations = []
        self._total = len(self.pdfs)
        self._queue_out = out
        self.failed_list.clear()
        self.eta_label.setText("ETA: —")
        self.current_label.setText("No file selected")
        from pdfs_to_epub.progress import load_failures, load_progress
        # Prior run state: failure reasons + per-file statuses (skip non-failed)
        failures = load_failures(out)
        statuses = load_progress(out)
        from pdfs_to_epub.pipeline import common_ancestor, epub_path_for, md_path_for
        src_root = common_ancestor([Path(p).resolve() for p in self.pdfs])
        explicit = bool(self.settings.get("output_dir"))
        for pdf in self.pdfs:
            key = str(pdf.resolve())
            # Only files marked failed in the prior run are re-validated
            if statuses.get(key) != "failed":
                continue
            # Re-validate against current deliverables — a stale failure record
            # whose md+epub now exist is not a real failure.
            md: Path | None
            ep: Path | None
            try:
                md = md_path_for(out, src_root, Path(pdf).resolve())
                ep = epub_path_for(Path(pdf).resolve(), src_root, out, explicit)
            except Exception:
                md = ep = None
            # Re-validate deliverables: a stale failure record whose md+epub now
            # exist is not a real failure — drop it from the Failed list.
            if (md is not None and ep is not None
                    and md.exists() and md.stat().st_size > 0
                    and ep.exists() and ep.stat().st_size > 0):
                continue
            self._add_failed_item(key, failures.get(key, "OCR failed"))
        # Reset all queue items to muted (fresh run)
        for i in range(self.file_list.count()):
            self._set_item_color(self.file_list.item(i).text(), theme_colors(self.theme)["muted"])

        # Create the worker and wire up its signals before start()
        self._generated_markdowns: list[Path] = []
        self._log_file_path = self._compute_log_file_path()
        self.worker = ConversionWorker(self.pdfs, out, self.settings, self)
        self.worker.log.connect(self._log)
        self.worker.file_started.connect(self._on_file_started)
        self.worker.file_done.connect(self._on_file_done)
        self.worker.file_progress.connect(self._on_file_progress)
        self.worker.failed.connect(self._on_failed)
        self.worker.markdown_created.connect(self._on_markdown_created)
        self.worker.overall_progress.connect(self._on_progress)
        self.worker.epub_outcome.connect(self._on_epub_outcome)
        self.worker.finished.connect(self._on_finished)
        self.worker.start()

    def _compute_log_file_path(self) -> str | None:
        """Compute the timestamped log file path (or None if logging disabled)."""
        if not self.settings.get("save_logs"):
            # Logging disabled — no file path needed
            return None
        ts = datetime.now().strftime("%Y-%m-%d-%H%M%S")  # timestamp for unique log files
        path = self.settings.get("log_file", "").strip()
        if path:
            p = Path(path).expanduser()
            # Append timestamp before the extension: mylog.log -> mylog-<ts>.log
            p = p.with_name(f"{p.stem}-{ts}{p.suffix}")
        else:
            # Default: <first pdf folder>/pdfs-to-epub-<ts>.log
            if not self.pdfs:
                return None
            p = self.pdfs[0].parent / f"pdfs-to-epub-{ts}.log"
        return str(p)

    def _cancel_conversion(self) -> None:
        """Ask the worker to stop and log the request."""
        if self.worker:
            self.worker.cancel()  # worker checks the flag between files and when waiting on EPUBs
            self._log("Cancellation requested…")

    def _set_item_color(self, path: str, color: str) -> None:
        """Color a queue-list item by status (muted/active/done/failed)."""
        for i in range(self.file_list.count()):
            item = self.file_list.item(i)
            if item.text() == path:
                item.setForeground(QColor(color))

    def _update_eta(self, done: int, total: int) -> None:
        """Update the ETA label using the shared rolling-average math."""
        remaining = max(0, total - done)  # files still to process
        eta = eta_seconds(self._durations, remaining)
        avg = rolling_avg(self._durations)
        if eta is None:
            # No timing data yet (first file) — keep the placeholder
            self.eta_label.setText("ETA: —")
            return
        suffix = f" (~{avg:.0f}s/file)" if avg else ""
        self.eta_label.setText(f"ETA: {format_eta(eta)}{suffix}")

    def _on_file_started(self, path: str, idx: int) -> None:
        """Update the per-file progress label/bar when a file starts."""
        self._active_path = path  # only this file's progress updates the bar
        self.current_label.setText(f"[{idx}] {path}")
        self.current_bar.setValue(0)
        self._set_item_color(path, "#ffd54f")  # active = amber

    def _on_file_done(self, path: str, ok: bool, elapsed: float, done: int) -> None:
        """Record timing and color the item; per-file bar reflects success."""
        # Record timing (ETA input) and reflect success on the bar/item color
        self._durations.append(elapsed)
        self.current_bar.setValue(100 if ok else 0)
        self._set_item_color(path, "#4caf50" if ok else "#ef5350")  # green / red
        self._update_eta(len(self._durations), self._total)

    def _on_file_progress(self, path: str, fraction: float) -> None:
        """Update the per-file progress bar from the OCR progress signal."""
        if path == self._active_path:
            # Ignore progress events for stale files (out-of-order signals)
            self.current_bar.setValue(int(fraction * 100))

    def _on_epub_outcome(self, path: str, ok: bool) -> None:
        """Color the queue item by the per-file EPUB outcome."""
        # Color the queue item by the final EPUB outcome
        self._set_item_color(path, "#4caf50" if ok else "#ef5350")

    def _on_failed(self, path: str, reason: str) -> None:
        """Add the failed file to the Failed listing and enable Re-queue."""
        self._add_failed_item(path, reason)

    def _add_failed_item(self, path: str, reason: str) -> None:
        """Append (or refresh) a failed entry in the Failed listing."""
        key = str(Path(path).resolve())
        # Refresh the existing entry for this file if it failed earlier
        for i in range(self.failed_list.count()):
            item = self.failed_list.item(i)
            if item.data(Qt.UserRole) == key:
                item.setText(f"{Path(key).name} — {reason}")
                return
        item = QListWidgetItem(f"{Path(key).name} — {reason}")
        item.setData(Qt.UserRole, key)  # hidden identity for re-queue
        item.setForeground(QColor("#ef5350"))
        self.failed_list.addItem(item)
        self._refresh_failed_ui()

    def _refresh_failed_ui(self, force: bool = False) -> None:
        """Show/hide the Failed group and enable Re-queue per selection/content.

        Re-queue stays disabled while a conversion is in flight (force=True
        only at run-end when the finished signal has already been delivered).
        """
        n = self.failed_list.count()
        self.failed_group.setVisible(n > 0)
        self.failed_group.setTitle(f"Failed ({n})" if n else "Failed")
        # Re-queue is only enabled when no conversion is in flight (force=True at run-end)
        running = False if force else (self.worker is not None and self.worker.isRunning())
        self.btn_requeue.setEnabled(n > 0 and not running)

    def _requeue_failed(self) -> None:
        """Move selected failed files back to the queue (status -> pending)."""
        selected = self.failed_list.selectedItems()
        # With nothing selected, re-queue everything in the Failed list
        if not selected:
            selected = [self.failed_list.item(i) for i in range(self.failed_list.count())]
        if not selected:
            return
        out = self._queue_out
        from pdfs_to_epub.progress import set_status
        for item in selected:
            path = Path(item.data(Qt.UserRole))
            key = str(path)
            # Reset the progress record so a fresh run retries this file
            if out is not None:
                set_status(out, key, "pending")
            # Bring the file back into the queue if it was never added here
            if path not in self.pdfs:
                self.pdfs.append(path)
                self.file_list.addItem(QListWidgetItem(str(path)))
                self.file_list.item(self.file_list.count() - 1).setForeground(QColor(theme_colors(self.theme)["muted"]))
            self.failed_list.takeItem(self.failed_list.row(item))
        self._refresh_failed_ui()
        self._refresh_convert_button()
        self._log(f"Re-queued {len(selected)} failed file(s).")

    def _on_markdown_created(self, md_path: str) -> None:
        """Record a generated Markdown file for later cleanup."""
        # Tracked so _delete_intermediary_markdown can clean up after the run
        self._generated_markdowns.append(Path(md_path))

    def _on_progress(self, done: int, total: int) -> None:
        """Update the overall progress bar and ETA."""
        self.overall_bar.setValue(done)
        self._update_eta(done, total)

    def _on_finished(self, converted: int, skipped: int, failed: int) -> None:
        """Re-enable Convert, report the outcome, and ask about keeping Markdown."""
        rl = getattr(self, "_run_lock", None)
        if rl is not None:
            rl.release()
            self._run_lock = None
        # Restore buttons; fail list refreshes with force=True (worker is done)
        self.btn_convert.setText("▶ Convert")
        self.btn_add_files.setEnabled(True)
        self.btn_add_folder.setEnabled(True)
        self.btn_clear.setEnabled(True)
        self._refresh_failed_ui(force=True)
        self.btn_convert.setEnabled(bool(self.pdfs))
        self.btn_cancel.setEnabled(False)
        cancelled = self.worker is not None and self.worker._cancel.is_set()
        if cancelled:
            self.current_label.setText("Cancelled")
            self.status.showMessage(f"Cancelled — {converted} converted, {skipped} skipped, {failed} failed")
            self._log(f"Cancelled: {converted} converted, {skipped} skipped, {failed} failed")
        else:
            self.current_label.setText("Done")
            self.eta_label.setText("ETA: —")
            self.status.showMessage(f"Done — {converted} converted, {skipped} skipped, {failed} failed")
            self._log(f"Finished: {converted} converted, {skipped} skipped, {failed} failed")
        # Delete or keep intermediary markdown per settings
        self._apply_keep_markdown()

    def _apply_keep_markdown(self) -> None:
        """Delete (or keep) the intermediary Markdown files per settings."""
        keep = self.settings.get("keep_markdown", True)
        if not should_cleanup(keep, False, self._generated_markdowns):
            self._log("Keeping intermediary markdown files.")
            return
        self._delete_intermediary_markdown()

    def _delete_intermediary_markdown(self) -> None:
        # Remove the intermediary .md folders generated this run (keeps EPUBs)
        deleted = delete_intermediate_markdown(self._generated_markdowns)
        self._generated_markdowns = []
        self._log(f"Deleted {deleted} intermediary markdown folder(s)")


    # ── Log show/hide ──

    def _toggle_log(self) -> None:
        # Toggle the log console visibility and resize the window
        self.log_view_visible = not self.log_view_visible
        self.log_group.setVisible(self.log_view_visible)
        self.btn_toggle_log.setText("Hide Log" if self.log_view_visible else "Show Log")
        # Compute the height dynamically from the log group's preferred size
        log_h = self.log_group.sizeHint().height()
        if self.log_view_visible:
            self.resize(self.width(), self.height() + log_h + 16)
        else:
            self.resize(self.width(), max(320, self.height() - log_h - 16))

    # ── Logging ──

    def closeEvent(self, event) -> None:
        """Save settings, cancel the worker, then close."""
        # Release the per-output-dir run lock if a run was in flight
        rl = getattr(self, "_run_lock", None)
        if rl is not None:
            rl.release()
            self._run_lock = None
        # Save settings, cancel the worker, then close
        # Persist settings so the next launch restores them
        save_settings(self.settings)
        if self.worker:
            if self.worker.isRunning():
                self.worker.cancel()
                if not self.worker.wait(2000):
                    # OCR subprocess may still be running; kill it explicitly,
                    # then detach so the QThread is not destroyed while it runs.
                    self.worker.kill_ocr()
                    self.worker.setParent(None)
            try:
                # Kill any EPUB subprocesses still in flight
                self.worker._epub_jobs.kill_all()
            except Exception:
                pass
        super().closeEvent(event)

    def _log(self, msg: str) -> None:
        # Append a timestamped line to the log view and the log file
        ts = datetime.now().strftime("%H:%M:%S")
        line = f"[{ts}] {msg}"
        self.log_view.append(line)
        # Stick to the bottom of the log view
        sb = self.log_view.verticalScrollBar()
        sb.setValue(sb.maximum())
        self._write_log_file(line)

    def _write_log_file(self, line: str) -> None:
        # Append the line to the log file (if enabled)
        if not self.settings.get("save_logs"):
            return
        path = getattr(self, "_log_file_path", None)
        if not path:
            # Fallback: compute once and cache (e.g. logs before conversion starts)
            path = self._compute_log_file_path()
            if path:
                self._log_file_path = path
        if not path:
            return
        try:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            with open(path, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception as e:
            self.log_view.append(f"[{datetime.now().strftime('%H:%M:%S')}] [WARN] could not write log file: {e}")


def _ensure_surya_in_path() -> None:
    """Activate the surya conda env so surya_ocr is found (surya backend only)."""
    from pdfs_to_epub.conda import ensure_surya_env

    # Activation is a no-op when the env is already on PATH
    ensure_surya_env(CONDA_ENV)


def main() -> None:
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
    backend_name = resolve_backend_name(load_settings())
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
