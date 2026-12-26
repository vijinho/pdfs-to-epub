#!/usr/bin/env python3
"""pdfs-to-epub-gui.py — Desktop GUI for PDF → EPUB conversion.

Author: Vijay Mahrra — https://github.com/vijinho — vijay@yoyo.org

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

from PySide6.QtCore import Qt, QThread, Signal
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
    QProgressBar,
    QPushButton,
    QSpinBox,
    QStatusBar,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from pdfs_to_epub.cleanup import delete_intermediate_markdown
from pdfs_to_epub.cover import cover_image
from pdfs_to_epub.epub_jobs import EpubJobTracker, make_epub_job
from pdfs_to_epub.eta import eta_seconds, format_eta, rolling_avg
from pdfs_to_epub.hardware import (
    detect_cpu_cores,
    detect_gpu_vendor_and_name,
    detect_ram_mb,
    detect_vram_mb,
)
from pdfs_to_epub.metadata import extract_pdf_meta, inject_metadata
from pdfs_to_epub.settings import load_settings, save_settings
from pdfs_to_epub.window_hours import in_window

CONDA_ENV = "surya"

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
            continue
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
    # Signals emitted to the UI thread (cross-thread safe via Qt)
    log = Signal(str)
    file_started = Signal(str, int)      # absolute path, index
    file_done = Signal(str, bool, float, int) # absolute path, success, elapsed seconds, done count
    file_progress = Signal(str, float)   # absolute path, progress fraction 0..1
    failed = Signal(str, str)            # absolute path, reason
    markdown_created = Signal(str)       # absolute path of generated .md
    overall_progress = Signal(int, int)  # done, total
    finished = Signal(int, int, int)     # converted, skipped, failed

    def __init__(self, pdfs: list[Path], output_dir: Path, settings: dict, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.pdfs = pdfs
        self.output_dir = output_dir
        self.settings = settings
        self._cancel = threading.Event()
        self._pause = threading.Event()
        self._epub_jobs = EpubJobTracker()

    def _source_dir(self):
        """Common ancestor of all dragged PDFs — the source root for the preserved layout."""
        from pdfs_to_epub.pipeline import common_ancestor
        return common_ancestor(self.pdfs)

    def _rel_parent(self, pdf):
        """Source-relative parent of the PDF, or None if not under the source root."""
        try:
            return Path(pdf).resolve().relative_to(self._source_dir()).parent
        except ValueError:
            return None

    def _md_path_for(self, pdf):
        """Markdown path for a PDF.

        Layout is always namespaced by the source-relative parent when the PDF
        is under the source root (flat mode would collapse same-stem PDFs in
        different subfolders onto one path); otherwise falls back to the
        PDF's own folder so a lone PDF still lands in <output>/<stem>/.
        """
        from pdfs_to_epub.pipeline import md_path_for
        rel = self._rel_parent(pdf)
        if rel is not None:
            return md_path_for(self.output_dir, self._source_dir(), Path(pdf).resolve())
        return md_path_for(self.output_dir, Path(pdf).parent, Path(pdf).resolve())

    def _ocr_out_dir(self, pdf):
        """Directory passed to the OCR stage — matches the md layout: preserved
        subfolder (or the common-ancestor-relative path) or flat root."""
        rel = self._rel_parent(pdf)
        if rel is not None:
            return self.output_dir / rel
        return self.output_dir

    def cancel(self) -> None:
        self._cancel.set()

    def pause(self) -> None:
        self._pause.set()

    def resume(self) -> None:
        self._pause.clear()

    def is_paused(self) -> bool:
        return self._pause.is_set()

    def run(self) -> None:
        """Run the conversion pipeline using the shared pdfs_to_epub.pipeline module."""
        from pdfs_to_epub.hardware import detect_cpu_cores
        from pdfs_to_epub.ocr import get_backend, resolve_backend_name
        from pdfs_to_epub.pipeline import run_single_pdf
        from pdfs_to_epub.progress import load_progress, set_status

        backend = get_backend(resolve_backend_name(self.settings))

        pdfs = [p.resolve() for p in self.pdfs]
        # Counters for the final summary
        total = len(pdfs)
        converted = skipped = failed = 0

        if not pdfs:
            self.log.emit("No PDFs to convert.")
            self.finished.emit(0, 0, 0)
            return

        cpu_cores = detect_cpu_cores()
        pending_done = []
        progress = load_progress(self.output_dir)
        self.log.emit(f"Processing {total} PDF(s) with parallel workers: {self.settings['parallel']}")
        # Main conversion loop

        try:
            for idx, pdf in enumerate(pdfs, 1):
                # Pause between files: wait until resumed or cancelled
                while self._pause.is_set():
                    if self._cancel.is_set():
                        self.log.emit("Cancellation requested — stopping.")
                        break
                    self._pause.wait(0.1)
                if self._cancel.is_set():
                    self.log.emit("Cancellation requested — stopping.")
                    break

                # Resume: skip PDFs marked done; retry pending/failed;
                # fall back to the Markdown-existence check for untracked PDFs
                key = str(pdf)
                status = progress.get(key)
                md_file = self._md_path_for(pdf)
                md_exists = md_file.exists()
                epub_file_early = self._epub_path_for(pdf)
                epub_ok = epub_file_early.exists() and epub_file_early.stat().st_size > 0

                if md_exists and epub_ok:
                    skipped += 1
                    self.log.emit(f"  [SKIP] {pdf.name} (already done)")
                    self.overall_progress.emit(idx, total)
                    continue
                if md_exists and not epub_ok and status in ("done", None):
                    # Markdown exists but EPUB is missing/stale — keep OCR skipped,
                    # rebuild the EPUB only.
                    set_status(self.output_dir, key, "pending")
                    converted += 1
                    self.log.emit(f"  [EPUB-REBUILD] {pdf.name} (OCR skipped — md exists)")
                    self._make_epub(pdf, md_file, epub_file_early)
                    pending_done.append((key, epub_file_early))
                    self.overall_progress.emit(idx, total)
                    continue
                # Done-marked but the deliverable is gone (stale progress file) — fall through and re-run.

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
                    )
                except Exception as e:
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

                # Use the actual output path from the pipeline if available
                actual_md = Path(result.get("path")) if result and result.get("path") else md_file
                md_file = actual_md

                # Inject metadata, then launch the EPUB build as a background job
                self._inject_metadata(pdf, md_file)
                self.markdown_created.emit(str(md_file))

                epub_file = self._epub_path_for(pdf)
                self._make_epub(pdf, md_file, epub_file)
                pending_done.append((key, epub_file))

                self.overall_progress.emit(idx, total)

            outcomes = self._wait_for_epub_jobs()
            rc_map = dict(outcomes)
            for key, epub_file in pending_done:
                rc = rc_map.get(epub_file)
                if rc is None or rc == 0:
                    set_status(self.output_dir, key, "done")
                else:
                    set_status(self.output_dir, key, "failed", "EPUB build failed")
            self.finished.emit(converted, skipped, failed)

        except Exception as e:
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
        explicit = bool(self.settings.get("output_dir"))
        # Same source_dir rule as the Markdown layout (B1 fix — always
        # source-relative so same-stem PDFs in different subfolders never collide).
        rel = self._rel_parent(pdf)
        if rel is not None:
            return epub_path_for(Path(pdf).resolve(), self._source_dir(), self.output_dir, explicit)
        return epub_path_for(Path(pdf).resolve(), Path(pdf).parent, self.output_dir, explicit)

    def _inject_metadata(self, pdf: Path, md_file: Path) -> None:
        """Inject PDF metadata as YAML front-matter into the Markdown file."""
        try:
            metadata = extract_pdf_meta(pdf)
            inject_metadata(md_file, metadata, lang=self.settings.get("lang", "en") or "en")
            self.log.emit("  metadata injected")
        except Exception as e:
            self.log.emit(f"  [WARN] metadata injection failed: {e}")

    def _make_epub(self, pdf: Path, md_file: Path, epub_file: Path) -> None:
        """Launch the EPUB build as a background subprocess (like the CLI)."""
        if epub_file.exists():
            self.log.emit(f"  [EPUB SKIP] {epub_file.name}")
            return
        self.log.emit(f"  Building EPUB: {epub_file.name}")
        epub_file.parent.mkdir(parents=True, exist_ok=True)
        try:
            proc = make_epub_job(md_file, epub_file, bool(self.settings.get("strict_epub")), cover=cover_image(pdf, md_file.parent))
            self._epub_jobs.add(proc, epub_file)
        except Exception as e:
            self.log.emit(f"  [EPUB ✗] {epub_file.name}: {e}")

    def _wait_for_epub_jobs(self) -> list[tuple]:
        """Wait for background EPUB jobs (tolerating failures) and log the outcome.

        On cancel: kill outstanding jobs immediately instead of waiting — a
        Cancel must never hang on a 3h EPUB job (B7).
        """
        if self._cancel.is_set():
            outcomes = self._epub_jobs.kill_all()
        else:
            outcomes = self._epub_jobs.wait_all()
        for epub_file, rc in outcomes:
            if rc != 0:
                self.log.emit(f"  [EPUB ✗] {epub_file.name}")
            else:
                self.log.emit(f"  [EPUB ✓] {epub_file.name}")
        return outcomes


# ─── Settings dialog ──────────────────────────────────────────────────────────

class SettingsDialog(QDialog):
    def __init__(self, settings: dict, parent: QWidget | None = None) -> None:
        # Build the settings form from the current settings dict
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.setMinimumWidth(630)

        form = QFormLayout()

        self.running_hours_check = QCheckBox("Run During Set Hours?")
        self.running_hours_check.setChecked(settings.get("running_hours_enabled", True))
        self.running_hours_check.toggled.connect(self._toggle_running_hours)
        form.addRow("", self.running_hours_check)

        self.start_hour_combo = QComboBox()
        self.start_hour_combo.addItems([f"{h:02d}" for h in range(24)])
        self.start_hour_combo.setCurrentText(f"{settings.get('start_hour', 0):02d}")
        self.start_hour_combo.setVisible(settings.get("running_hours_enabled", True))
        form.addRow("Start Hour:", self.start_hour_combo)

        self.stop_hour_combo = QComboBox()
        self.stop_hour_combo.addItems([f"{h:02d}" for h in range(24)])
        self.stop_hour_combo.setCurrentText(f"{settings.get('stop_hour', 8):02d}")
        self.stop_hour_combo.setVisible(settings.get("running_hours_enabled", True))
        form.addRow("Stop Hour:", self.stop_hour_combo)

        self.parallel = QSpinBox()
        self.parallel.setRange(1, 64)
        self.parallel.setValue(settings["parallel"])
        form.addRow("Parallel workers:", self.parallel)

        from pdfs_to_epub.ocr import available_backends
        self.ocr_backend = QComboBox()
        self.ocr_backend.addItems(available_backends())
        cur_backend = settings.get("ocr_backend", "surya")
        idx = self.ocr_backend.findText(cur_backend)
        self.ocr_backend.setCurrentIndex(max(idx, 0))
        form.addRow("OCR backend:", self.ocr_backend)

        self.lang = QLineEdit(settings.get("lang", "en") or "en")
        self.lang.setPlaceholderText("e.g. en, fr, de")
        form.addRow("Language:", self.lang)

        self.dpi = QComboBox()
        self.dpi.addItems(["50", "64", "96", "128", "150", "200", "300", "400", "500", "600", "1200"])
        cur_dpi = str(settings["dpi"])
        idx = self.dpi.findText(cur_dpi)
        self.dpi.setCurrentIndex(idx if idx >= 0 else self.dpi.findText("96"))
        form.addRow("DPI:", self.dpi)

        self.output_edit = QLineEdit(settings.get("output_dir", ""))
        self.output_edit.setPlaceholderText("(default: <source>/output)")
        self.btn_browse = QPushButton("Browse…")
        self.btn_browse.clicked.connect(self._browse_output)
        out_row = QHBoxLayout()
        out_row.addWidget(self.output_edit)
        out_row.addWidget(self.btn_browse)
        form.addRow("Output folder:", out_row)

        self.save_logs = QCheckBox("Save logs to a file")
        self.save_logs.setChecked(settings.get("save_logs", False))
        form.addRow("Save logs:", self.save_logs)

        self.keep_markdown = QCheckBox("Keep intermediary markdown files")
        self.keep_markdown.setChecked(settings.get("keep_markdown", True))
        form.addRow("", self.keep_markdown)


        # Fonts (variable-width + fixed-width)
        families = sorted(available_families())
        self.font_sans = QComboBox()
        default_sans_fam = resolve_font(settings.get("font_sans"), default_sans())
        self.font_sans.addItems([default_sans_fam] + [f for f in families if f != default_sans_fam])
        self.font_sans.setCurrentText(default_sans_fam)
        self.font_preview_sans = QLabel("PDF → EPUB Converter 0123456789")
        self.font_preview_sans.setFont(QFont(default_sans_fam, 13, QFont.Bold))
        form.addRow("Sans font:", self.font_sans)
        form.addRow("", self.font_preview_sans)

        self.font_mono = QComboBox()
        default_mono_fam = resolve_font(settings.get("font_mono"), default_mono())
        self.font_mono.addItems([default_mono_fam] + [f for f in families if f != default_mono_fam])
        self.font_mono.setCurrentText(default_mono_fam)
        self.font_preview_mono = QLabel("PDF → EPUB Converter 0123456789")
        self.font_preview_mono.setFont(QFont(default_mono_fam, 9))
        form.addRow("Mono font:", self.font_mono)
        form.addRow("", self.font_preview_mono)
        self.font_sans.currentTextChanged.connect(self._update_font_preview)
        self.font_mono.currentTextChanged.connect(self._update_font_preview)

        self.log_file_edit = QLineEdit(settings.get("log_file", ""))
        self.log_file_edit.setPlaceholderText("(default: <source>/pdfs-to-epub.log)")
        self.btn_log_browse = QPushButton("Browse…")
        self.btn_log_browse.clicked.connect(self._browse_log_file)
        log_row = QHBoxLayout()
        log_row.addWidget(self.log_file_edit)
        log_row.addWidget(self.btn_log_browse)
        self.log_file_row_widget = self.log_file_edit
        form.addRow("Log file:", log_row)
        self.log_row_label = form.labelForField(self.log_file_edit)
        self._set_log_row_visible(settings.get("save_logs", False))
        self.save_logs.toggled.connect(self._set_log_row_visible)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(btns)

    def _toggle_running_hours(self, enabled: bool) -> None:
        """Show/hide the start/stop hour combos with the running-hours toggle."""
        self.start_hour_combo.setVisible(enabled)
        self.stop_hour_combo.setVisible(enabled)

    def _set_log_row_visible(self, enabled: bool) -> None:
        """Show/hide the log-file row with the save-logs toggle."""
        self.log_file_edit.setVisible(enabled)
        self.btn_log_browse.setVisible(enabled)
        if self.log_row_label is not None:
            self.log_row_label.setVisible(enabled)

    def _browse_output(self) -> None:
        """Pick an output folder via the file dialog and store it."""
        folder = QFileDialog.getExistingDirectory(self, "Select output folder", self.output_edit.text().strip() or "")
        if folder:
            self.output_edit.setText(folder)

    def _browse_log_file(self) -> None:
        """Pick a log file via the save dialog and store it."""
        file, _ = QFileDialog.getSaveFileName(
            self, "Select log file", self.log_file_edit.text().strip() or "pdfs-to-epub.log",
            "Log files (*.log *.txt);;All files (*)")
        if file:
            self.log_file_edit.setText(file)

    def _update_font_preview(self) -> None:
        """Update the preview labels to the chosen families."""
        sans = self.font_sans.currentText()
        mono = self.font_mono.currentText()
        self.font_preview_sans.setFont(QFont(sans, 13, QFont.Bold))
        self.font_preview_mono.setFont(QFont(mono, 9))

    def values(self) -> dict:
        """Return the current form values as a settings dict."""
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
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
    def dropEvent(self, event) -> None:
        """Forward dropped paths to the main window's add handler."""
        paths = [Path(u.toLocalFile()) for u in event.mimeData().urls()]
        win = self.window()
        if win and hasattr(win, "_add_paths"):
            win._add_paths(paths)
        event.acceptProposedAction()

# ─── File list widget ─────────────────────────────────────────────────────────

class _FileListWidget(QListWidget):
    delete_requested = Signal()

    def keyPressEvent(self, event) -> None:
        """Emit delete_requested on Delete/Backspace; otherwise pass through."""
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
        self.settings = load_settings()
        self.worker: ConversionWorker | None = None
        self.theme = self.settings.get("theme", "dark")
        self._theme_widgets: list[tuple] = []  # (widget, style_fn) for theme re-apply
        self._durations: list[float] = []
        self._active_path: str | None = None
        self._total = 0
        self._queue_out: Path | None = None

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
        # Title + settings/help buttons
        self.title_label = QLabel("PDF → EPUB Converter")
        title = self.title_label
        title.setFont(QFont("Sans", 20, QFont.Bold))
        header.addWidget(title)
        header.addStretch()

        self.btn_theme = QPushButton("☀ Light" if self.theme == "dark" else "🌙 Dark")
        self.btn_theme.setFixedWidth(88)
        self.btn_theme.clicked.connect(self._toggle_theme)
        header.addWidget(self.btn_theme)

        self.btn_settings = QPushButton("⚙ Settings")
        self.btn_settings.clicked.connect(self._open_settings)
        header.addWidget(self.btn_settings)

        self.btn_help = QPushButton("?")
        self.btn_help.setFixedWidth(32)
        self.btn_help.clicked.connect(self._show_help)
        header.addWidget(self.btn_help)
        root.addLayout(header)

        # Hardware info bar
        cores = detect_cpu_cores()
        # Show CPU/RAM/GPU summary
        ram = detect_ram_mb()
        vram = detect_vram_mb()
        gpu = detect_gpu_vendor_and_name()[1]
        if gpu in ("unknown", ""):
            gpu = "no GPU"
        info = QLabel(f"CPU: {cores} cores  |  RAM: {ram} MB  |  GPU: {gpu} ({vram} MB VRAM)")
        self._register_theme_widget(info, lambda: f"color: {theme_colors(self.theme)['muted']}; font-size: 11px;")
        self.info_label = info
        root.addWidget(info)

        # Drop zone
        self.drop_zone = DroppableFrame(parent=None, theme=self.theme)
        self._register_theme_widget(self.drop_zone, lambda: None)  # restyled via _restyle()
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
        self.btn_add_files.clicked.connect(self._add_files)
        btn_row.addWidget(self.btn_add_files)
        self.btn_add_folder = QPushButton("Add Folder…")
        self.btn_add_folder.clicked.connect(self._add_folder)
        btn_row.addWidget(self.btn_add_folder)
        self.btn_remove = QPushButton("Remove")
        self.btn_remove.clicked.connect(self._remove_selected)
        btn_row.addWidget(self.btn_remove)
        self.btn_clear = QPushButton("Clear List")
        self.btn_clear.clicked.connect(self._clear_list)
        btn_row.addWidget(self.btn_clear)
        btn_row.addStretch()
        self.btn_convert = QPushButton("▶ Convert")
        self.btn_convert.setFont(QFont("Sans", 12, QFont.Bold))  # family swapped by _apply_fonts
        self.btn_convert.setStyleSheet("background: #2ea02e; color: white; padding: 8px 22px; border-radius: 6px; border: 1px solid #2ea02e;")
        self.btn_convert.clicked.connect(self._on_convert_clicked)
        btn_row.addWidget(self.btn_convert)
        self.btn_cancel = QPushButton("Cancel")
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self._cancel_conversion)
        btn_row.addWidget(self.btn_cancel)
        self.btn_toggle_log = QPushButton("Show Log")
        self.btn_toggle_log.setFixedWidth(110)
        self.btn_toggle_log.clicked.connect(self._toggle_log)
        btn_row.addWidget(self.btn_toggle_log)
        self.btn_requeue = QPushButton("Re-queue Failed")
        self.btn_requeue.setEnabled(False)
        self.btn_requeue.clicked.connect(self._requeue_failed)
        btn_row.addWidget(self.btn_requeue)
        root.addLayout(btn_row)

        # File list + per-file progress
        self.file_list = _FileListWidget()
        # List of PDFs to convert
        self.file_list.setMaximumHeight(160)
        self.file_list.setStyleSheet("font-size: 11px;")
        self.file_list.setSelectionMode(QListWidget.ExtendedSelection)
        self.file_list.delete_requested.connect(self._remove_selected)
        root.addWidget(self.file_list)

        # Overall progress
        self.overall_bar = QProgressBar()
        # Overall progress bar
        self.overall_bar.setValue(0)
        self.overall_bar.setFormat("Overall: %p% (%v / %m)")
        self.overall_bar.setMinimumHeight(22)
        bar_row = QHBoxLayout()
        bar_row.addWidget(self.overall_bar, stretch=1)
        self.eta_label = QLabel("ETA: —")
        self._register_theme_widget(self.eta_label, lambda: f"color: {theme_colors(self.theme)['muted']}; font-size: 11px;")
        bar_row.addWidget(self.eta_label)
        root.addLayout(bar_row)

        # Current file progress
        self.current_label = QLabel("No file selected")
        # Per-file progress
        self._register_theme_widget(self.current_label, lambda: f"color: {theme_colors(self.theme)['text']};")
        root.addWidget(self.current_label)
        self.current_bar = QProgressBar()
        self.current_bar.setRange(0, 100)
        self.current_bar.setValue(0)
        self.current_bar.setMinimumHeight(14)
        root.addWidget(self.current_bar)

        # Failed-files listing
        self.failed_group = QGroupBox("Failed")
        failed_layout = QVBoxLayout(self.failed_group)
        self.failed_list = QListWidget()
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
        self.log_view.setReadOnly(True)
        self.log_view.setFont(QFont("Monospace", 9))
        self._register_theme_widget(self.log_view, lambda: f"background: {theme_colors(self.theme)['log_bg']}; color: {theme_colors(self.theme)['log_text']};")
        log_layout.addWidget(self.log_view)
        self.log_group = log_group
        self.log_view_visible = False
        log_group.setVisible(False)
        root.addWidget(log_group, stretch=1)
        # Initial window height (log hidden); heights are computed dynamically in _toggle_log
        self.resize(self.width(), 720)

        # Status bar
        self.status = QStatusBar()
        # Bottom status bar
        self.setStatusBar(self.status)
        self.status.showMessage("Idle")

        # Apply theme and fonts last so every explicit-styled/font widget gets its values
        self._apply_theme()
        self._apply_fonts()

    # ── Drag & drop ──

    def _add_paths(self, paths: list[Path]) -> None:
        # Add PDFs from dragged paths (files or folders, recursive)
        from pdfs_to_epub.pipeline import find_pdfs
        for p in paths:
            if p.is_file() and p.suffix.lower() == ".pdf":
                self._add_pdf(p)
            elif p.is_dir():
                for pdf in find_pdfs(p):
                    self._add_pdf(pdf)

    def _add_pdf(self, pdf: Path) -> None:
        # Add a PDF to the list (deduplicated)
        pdf = pdf.resolve()
        if pdf in self.pdfs:
            return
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
        # Remove from list widget
        for item in selected:
            self.file_list.takeItem(self.file_list.row(item))
        self.status.showMessage(f"Removed {len(selected_paths)} file(s)")
        self._refresh_convert_button()

    def _clear_list(self) -> None:
        """Clear the PDF list and reset progress/status."""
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
            app.setStyleSheet(build_qss(self.theme))
        for widget, style_fn in self._theme_widgets:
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
            if w is self.log_view:
                continue  # mono, set explicitly above
            f = w.font()
            w.setFont(QFont(sans, f.pointSize() if f.pointSize() > 0 else 10, f.weight(), f.italic()))

    def _toggle_theme(self) -> None:
        """Switch dark/light, persist, and re-apply immediately."""
        self.theme = "light" if self.theme == "dark" else "dark"
        self.settings["theme"] = self.theme
        save_settings(self.settings)
        self._apply_theme()
        self._apply_fonts()
        self.btn_theme.setText("☀ Light" if self.theme == "dark" else "🌙 Dark")
        self._log(f"Theme: {self.theme}")

    def _refresh_convert_button(self) -> None:
        # Idle: Convert enabled only when the queue is non-empty
        if self.worker and self.worker.isRunning():
            return
        self.btn_convert.setText("▶ Convert")
        self.btn_convert.setEnabled(bool(self.pdfs))

    # ── Settings ──

    def _open_settings(self) -> None:
        # Open the settings dialog and persist changes
        dlg = SettingsDialog(self.settings, self)
        if dlg.exec() == QDialog.Accepted:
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

    # ── Conversion ──

    def _on_convert_clicked(self) -> None:
        # Toggle: idle -> start, running -> pause, paused -> resume
        if self.worker and self.worker.isRunning():
            if self.worker.is_paused():
                self.worker.resume()
                self.btn_convert.setText("Processing…")
                self.status.showMessage("Converting…")
                self._log("Resumed.")
            else:
                self.worker.pause()
                self.btn_convert.setText("▶ Resume")
                self.status.showMessage("Paused")
                self._log("Paused — will resume between files.")
            return
        self._start_conversion()

    def _start_conversion(self) -> None:
        # Validate, enforce running-hours window, and launch the worker
        if not self.pdfs:
            QMessageBox.warning(self, "No PDFs", "Add at least one PDF first.")
            return
        if self.worker and self.worker.isRunning():
            return

        # Enforce running-hours window
        if self.settings.get("running_hours_enabled"):
            # Wrap midnight windows (e.g. 22–6) are handled by the shared predicate
            start = self.settings.get("start_hour", 0)
            stop = self.settings.get("stop_hour", 8)
            now = datetime.now().hour
            if not in_window(start, stop, datetime.now()):
                QMessageBox.warning(
                    self, "Outside running hours",
                    f"Conversion is only allowed between {start:02d}:00 and {stop:02d}:00.\n"
                    f"Current hour: {now:02d}. Enable 'Run During Set Hours?' or adjust the hours in Settings.")
                return

        # Resolve output dir via the shared facade (D11: one resolution entry)
        from pdfs_to_epub.pipeline import common_ancestor
        from pdfs_to_epub.settings import resolve_context
        source = common_ancestor(self.pdfs)
        try:
            ctx = resolve_context(source, None, settings=self.settings)
        except ValueError as e:
            QMessageBox.warning(self, "Invalid output", str(e))
            return
        out = ctx["output_dir"]
        out.mkdir(parents=True, exist_ok=True)

        # Set button to Processing, enable Cancel, reset progress
        self.btn_convert.setEnabled(True)
        self.btn_convert.setText("Processing…")
        self.btn_cancel.setEnabled(True)
        self.overall_bar.setMaximum(len(self.pdfs))
        self.overall_bar.setValue(0)
        self.current_bar.setValue(0)
        self.status.showMessage("Converting…")
        self._log(f"Starting conversion of {len(self.pdfs)} PDF(s) → EPUB")
        self._log(f"Output folder: {out}")

        # Reset timing/failed tracking and populate the Failed list from progress file
        self._durations = []
        self._total = len(self.pdfs)
        self._queue_out = out
        self.failed_list.clear()
        self.eta_label.setText("ETA: —")
        self.current_label.setText("No file selected")
        from pdfs_to_epub.progress import load_failures, load_progress
        failures = load_failures(out)
        statuses = load_progress(out)
        for pdf in self.pdfs:
            key = str(pdf.resolve())
            if statuses.get(key) == "failed":
                self._add_failed_item(key, failures.get(key, "OCR failed"))
        for i in range(self.file_list.count()):
            self._set_item_color(self.file_list.item(i).text(), theme_colors(self.theme)["muted"])

        # Create the worker and wire up its signals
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
        self.worker.finished.connect(self._on_finished)
        self.worker.start()

    def _compute_log_file_path(self) -> str | None:
        """Compute the timestamped log file path (or None if logging disabled)."""
        if not self.settings.get("save_logs"):
            return None
        ts = datetime.now().strftime("%Y-%m-%d-%H%M%S")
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
            self.worker.cancel()
            self._log("Cancellation requested…")

    def _set_item_color(self, path: str, color: str) -> None:
        """Color a queue-list item by status (muted/active/done/failed)."""
        for i in range(self.file_list.count()):
            item = self.file_list.item(i)
            if item.text() == path:
                item.setForeground(QColor(color))

    def _update_eta(self, done: int, total: int) -> None:
        """Update the ETA label using the shared rolling-average math."""
        remaining = max(0, total - done)
        eta = eta_seconds(self._durations, remaining)
        avg = rolling_avg(self._durations)
        if eta is None:
            self.eta_label.setText("ETA: —")
            return
        suffix = f" (~{avg:.0f}s/file)" if avg else ""
        self.eta_label.setText(f"ETA: {format_eta(eta).removeprefix('ETA: ')}{suffix}")

    def _on_file_started(self, path: str, idx: int) -> None:
        """Update the per-file progress label/bar when a file starts."""
        self._active_path = path
        self.current_label.setText(f"[{idx}] {path}")
        self.current_bar.setValue(0)
        self._set_item_color(path, "#ffd54f")  # active = amber

    def _on_file_done(self, path: str, ok: bool, elapsed: float, done: int) -> None:
        """Record timing and color the item; per-file bar reflects success."""
        self._durations.append(elapsed)
        self.current_bar.setValue(100 if ok else 0)
        self._set_item_color(path, "#4caf50" if ok else "#ef5350")  # green / red
        self._update_eta(done, self._total)

    def _on_file_progress(self, path: str, fraction: float) -> None:
        """Update the per-file progress bar from the OCR progress signal."""
        if path == self._active_path:
            self.current_bar.setValue(int(fraction * 100))

    def _on_failed(self, path: str, reason: str) -> None:
        """Add the failed file to the Failed listing and enable Re-queue."""
        self._add_failed_item(path, reason)

    def _add_failed_item(self, path: str, reason: str) -> None:
        """Append (or refresh) a failed entry in the Failed listing."""
        key = str(Path(path).resolve())
        for i in range(self.failed_list.count()):
            item = self.failed_list.item(i)
            if item.data(Qt.UserRole) == key:
                item.setText(f"{Path(key).name} — {reason}")
                return
        item = QListWidgetItem(f"{Path(key).name} — {reason}")
        item.setData(Qt.UserRole, key)
        item.setForeground(QColor("#ef5350"))
        self.failed_list.addItem(item)
        self._refresh_failed_ui()

    def _refresh_failed_ui(self) -> None:
        """Show/hide the Failed group and enable Re-queue per selection/content."""
        n = self.failed_list.count()
        self.failed_group.setVisible(n > 0)
        self.failed_group.setTitle(f"Failed ({n})" if n else "Failed")
        self.btn_requeue.setEnabled(n > 0)

    def _requeue_failed(self) -> None:
        """Move selected failed files back to the queue (status -> pending)."""
        selected = self.failed_list.selectedItems()
        if not selected:
            selected = [self.failed_list.item(i) for i in range(self.failed_list.count())]
        if not selected:
            return
        out = self._queue_out
        from pdfs_to_epub.progress import set_status
        for item in selected:
            path = Path(item.data(Qt.UserRole))
            key = str(path)
            if out is not None:
                set_status(out, key, "pending")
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
        self._generated_markdowns.append(Path(md_path))

    def _on_progress(self, done: int, total: int) -> None:
        """Update the overall progress bar and ETA."""
        self.overall_bar.setValue(done)
        self._update_eta(done, total)

    def _on_finished(self, converted: int, skipped: int, failed: int) -> None:
        """Re-enable Convert, report the outcome, and ask about keeping Markdown."""
        self.btn_convert.setText("▶ Convert")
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
        self._apply_keep_markdown()

    def _apply_keep_markdown(self) -> None:
        """Delete (or keep) the intermediary Markdown files per settings."""
        if self.settings.get("keep_markdown", True):
            self._log("Keeping intermediary markdown files.")
            return
        self._delete_intermediary_markdown()

    def _delete_intermediary_markdown(self) -> None:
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
        # Save settings, cancel the worker, then close
        save_settings(self.settings)
        if self.worker:
            if self.worker.isRunning():
                self.worker.cancel()
                if not self.worker.wait(2000):
                    # OCR subprocess still running; detach so the QThread is not
                    # destroyed while it runs (avoids abort at process exit).
                    self.worker.setParent(None)
            try:
                self.worker._epub_jobs.kill_all()
            except Exception:
                pass
        super().closeEvent(event)

    def _log(self, msg: str) -> None:
        # Append a timestamped line to the log view and the log file
        ts = datetime.now().strftime("%H:%M:%S")
        line = f"[{ts}] {msg}"
        self.log_view.append(line)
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

    ensure_surya_env(CONDA_ENV)


def main() -> None:
    # Create the QApplication and apply the configured theme
    app = QApplication(sys.argv)
    app.setApplicationName("PDFs to EPUB")
    app.setOrganizationName("surya")

    load_bundled_fonts()
    settings = load_settings()
    theme = settings.get("theme", "dark")
    app.setStyleSheet(build_qss(theme))

    from pdfs_to_epub.ocr import get_backend, resolve_backend_name
    backend_name = resolve_backend_name(load_settings())
    if backend_name == "surya":
        _ensure_surya_in_path()
    elif not get_backend(backend_name).is_available():
        print(f"WARNING: OCR backend '{backend_name}' is not available", file=sys.stderr)
    win = MainWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
