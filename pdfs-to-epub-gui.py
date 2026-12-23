#!/usr/bin/env python3
"""pdfs-to-epub-gui.py — Desktop GUI for PDF → EPUB conversion.

Author: Vijay Mahrra — https://github.com/vijinho — vijay@yoyo.org

Uses the shared lib/pipeline.py for all conversion logic:
  OCR → Markdown → Metadata → EPUB3.

The GUI is a thin UI wrapper that delegates to lib/pipeline.py:
  - OCR: runs marker_single (Surya) with configurable parallelism/DPI
  - Metadata: extracts PDF metadata and injects YAML front matter
  - EPUB: converts Markdown to EPUB3 via Pandoc

Configuration (DPI, parallel workers, batch size) can be adjusted
via the GUI Settings dialog, which writes a YAML config file.

Usage:
  ./pdfs-to-epub-gui.py
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path

import yaml
from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton, QLineEdit, QComboBox, QSpinBox,
    QCheckBox, QFileDialog, QListWidget, QListWidgetItem, QProgressBar,
    QTextEdit, QGroupBox, QDialog, QDialogButtonBox,
    QStatusBar, QMessageBox, QFrame,
    QFormLayout,
)

from lib.hardware import detect_cpu_cores
from lib.metadata import extract_pdf_meta, inject_metadata

SETTINGS_FILE = Path(__file__).resolve().parent / "pdfs-to-epub-gui-settings.yaml"
CONDA_ENV = "markerpdf"

# ─── Settings persistence ───

def _default_settings_dict() -> dict:
    # Build the default settings dict, auto-detecting hardware-based values
    vram = detect_vram_mb()
    cores = detect_cpu_cores()
    ram = detect_ram_mb()
    return {
        "running_hours_enabled": False,
        "start_hour": 0,
        "stop_hour": 8,
        "parallel": auto_parallel(vram, cores, ram),
        "dpi": 96,
        "detector_batch_size": auto_batch_size(vram, cores, ram),
        "output_dir": "",
        "save_logs": False,
        "log_file": "",
    }


def _validate_settings(raw: dict) -> dict:
    """Validate a loaded settings dict; fall back to defaults for invalid values."""
    defaults = _default_settings_dict()
    if not isinstance(raw, dict):
        return defaults

    def _int(v, lo, hi, default):
        try:
            n = int(v)
            if lo <= n <= hi:
                return n
        except Exception:
            pass
        return default

    def _bool(v, default):
        if isinstance(v, bool):
            return v
        if isinstance(v, str):
            return v.strip().lower() in ("true", "yes", "1", "on")
        return default

    def _str(v, default):
        if isinstance(v, str):
            return v.strip()
        return default

    return {
        "running_hours_enabled": _bool(raw.get("running_hours_enabled"), defaults["running_hours_enabled"]),
        "start_hour": _int(raw.get("start_hour"), 0, 23, defaults["start_hour"]),
        "stop_hour": _int(raw.get("stop_hour"), 0, 23, defaults["stop_hour"]),
        "parallel": _int(raw.get("parallel"), 1, 64, defaults["parallel"]),
        "dpi": _int(raw.get("dpi"), 50, 1200, defaults["dpi"]),
        "detector_batch_size": _int(raw.get("detector_batch_size"), 1, 256, defaults["detector_batch_size"]),
        "output_dir": _str(raw.get("output_dir"), ""),
        "save_logs": _bool(raw.get("save_logs"), defaults["save_logs"]),
        "log_file": _str(raw.get("log_file"), ""),
    }


def load_settings() -> dict:
    """Load settings from the YAML file. Errors/warnings are ignored; invalid
    values are replaced with defaults."""
    try:
        # Read and validate the YAML settings file
        if SETTINGS_FILE.exists():
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                raw = yaml.safe_load(f)
            return _validate_settings(raw)
    except Exception:
        pass
    return _default_settings_dict()


def save_settings(settings: dict) -> None:
    """Save settings to the YAML file. Errors are ignored."""
    try:
        # Write settings as YAML (best-effort)
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            yaml.safe_dump(settings, f, default_flow_style=False)
    except Exception:
        pass


# ─── Hardware detection ───────────────────────────────────────────────────────

# Process-lifetime cache so repeated calls don't re-probe the GPU/CPU
_HW_CACHE: dict = {}


def detect_vram_mb() -> int:
    """Total VRAM in MB (0 if no GPU). Cached for the process lifetime."""
    if "vram" in _HW_CACHE:
        return _HW_CACHE["vram"]
    # Fall through to detection
    result = 0
    try:
        if shutil.which("nvidia-smi"):
            out = subprocess.check_output(
                ["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
                text=True, stderr=subprocess.DEVNULL)
            result = int(out.strip().splitlines()[0].strip())
        if shutil.which("rocm-smi"):
            out = subprocess.check_output(
                ["rocm-smi", "--showmeminfo", "VRAM"], text=True, stderr=subprocess.DEVNULL)
            m = re.search(r"VRAM Total Memory \(B\):\s*(\d+)", out)
            if m:
                result = int(int(m.group(1)) / 1048576)
        if shutil.which("amdsmi"):
            out = subprocess.check_output(
                ["amdsmi", "--showmeminfo"], text=True, stderr=subprocess.DEVNULL)
            m = re.search(r"VRAM Total Memory \(B\):\s*(\d+)", out)
            if m:
                result = int(int(m.group(1)) / 1048576)
    except Exception:
        pass
    _HW_CACHE["vram"] = result
    return result


def detect_cpu_cores() -> int:
    if "cpu_cores" in _HW_CACHE:
        return _HW_CACHE["cpu_cores"]
    try:
        result = os.cpu_count() or 1
    except Exception:
        result = 1
    _HW_CACHE["cpu_cores"] = result
    return result


def detect_ram_mb() -> int:
    if "ram" in _HW_CACHE:
        return _HW_CACHE["ram"]
    result = 0
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemTotal"):
                result = int(line.split()[1]) // 1024
                break
    except Exception:
        pass
    _HW_CACHE["ram"] = result
    return result


def auto_parallel(vram_mb: int, cpu_cores: int = 1, ram_mb: int = 0) -> int:
    """Parallel inference workers. GPU VRAM is the primary driver; CPU cores cap
    the result; RAM is a secondary consideration for CPU-only systems."""
    # VRAM thresholds: >=16GB -> 8, >=8GB -> 4, >=4GB -> 2, else CPU-based
    if vram_mb >= 16384:
        n = 8
    elif vram_mb >= 8192:
        n = 4
    elif vram_mb >= 4096:
        n = 2
    else:
        # No GPU: base on CPU cores (cap at 4)
        n = min(cpu_cores, 4)
    # Cap by CPU cores
    n = min(n, cpu_cores)
    return max(1, n)


def auto_batch_size(vram_mb: int, cpu_cores: int = 1, ram_mb: int = 0) -> int:
    """Detector batch size. GPU VRAM is the primary driver; RAM is the
    secondary consideration for CPU-only systems."""
    # VRAM thresholds: >=16GB -> 64, >=8GB -> 48, >=4GB -> 32, else RAM-based
    if vram_mb >= 16384:
        n = 64
    elif vram_mb >= 8192:
        n = 48
    elif vram_mb >= 4096:
        n = 32
    else:
        # No GPU: base on RAM
        if ram_mb >= 16384:
            n = 32
        elif ram_mb >= 8192:
            n = 16
        else:
            n = 8
    return n


# ─── Conda activation ─────────────────────────────────────────────────────────

# ─── Conversion worker ────────────────────────────────────────────────────────

class ConversionWorker(QThread):
    # Signals emitted to the UI thread (cross-thread safe via Qt)
    log = Signal(str)
    file_started = Signal(str, int)      # absolute path, index
    file_done = Signal(str, bool)        # absolute path, success
    markdown_created = Signal(str)       # absolute path of generated .md
    overall_progress = Signal(int, int)  # done, total
    finished = Signal(int, int, int)     # converted, skipped, failed

    def __init__(self, pdfs: list[Path], output_dir: Path, settings: dict, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.pdfs = pdfs
        self.output_dir = output_dir
        self.settings = settings
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:
        """Run the conversion pipeline using the shared lib.pipeline module."""
        from lib.pipeline import run_single_pdf
        from lib.hardware import detect_cpu_cores

        pdfs = [p.resolve() for p in self.pdfs]
        # Counters for the final summary
        total = len(pdfs)
        converted = skipped = failed = 0

        if not pdfs:
            self.log.emit("No PDFs to convert.")
            self.finished.emit(0, 0, 0)
            return

        cpu_cores = detect_cpu_cores()
        self.log.emit(f"Processing {total} PDF(s) with parallel workers: {self.settings['parallel']}")
        # Main conversion loop

        try:
            for idx, pdf in enumerate(pdfs, 1):
                if self._cancel.is_set():
                    self.log.emit("Cancellation requested — stopping.")
                    break

                # Skip if the Markdown already exists (already converted)
                md_file = self.output_dir / pdf.stem / pdf.stem / f"{pdf.stem}.md"
                if md_file.exists():
                    skipped += 1
                    self.log.emit(f"  [SKIP] {pdf.name} (already converted)")
                    self.overall_progress.emit(idx, total)
                    continue

                self.file_started.emit(str(pdf), idx)
                self.log.emit(f"  [START] {pdf.name}")

                # OCR the PDF via the shared pipeline (marker_single)
                result = run_single_pdf(
                    pdf, self.output_dir,
                    self.settings["parallel"], self.settings["dpi"],
                    self.settings["detector_batch_size"], cpu_cores,
                )

                if result is None:
                    failed += 1
                    self.log.emit(f"  [FAIL]  {pdf.name}")
                    self.file_done.emit(str(pdf), False)
                    self.overall_progress.emit(idx, total)
                    continue

                converted += 1
                self.log.emit(f"  [DONE] {pdf.name}")
                self.file_done.emit(str(pdf), True)

                # Use the actual output path from the pipeline if available
                actual_md = Path(result.get("path")) if result and result.get("path") else md_file
                md_file = actual_md

                # Inject metadata, then build the EPUB next to the source PDF
                self._inject_metadata(pdf, md_file)
                self.markdown_created.emit(str(md_file))

                epub_file = pdf.parent / pdf.stem / f"{pdf.stem}.epub"
                self._make_epub(md_file, epub_file)

                self.overall_progress.emit(idx, total)

            self.finished.emit(converted, skipped, failed)

        except Exception as e:
            self.log.emit(f"Conversion error: {e}")
            self.finished.emit(converted, skipped, failed)

    def _inject_metadata(self, pdf: Path, md_file: Path) -> None:
        """Inject PDF metadata as YAML front-matter into the Markdown file."""
        try:
            metadata = extract_pdf_meta(pdf)
            inject_metadata(md_file, metadata)
            self.log.emit("  metadata injected")
        except Exception as e:
            self.log.emit(f"  [WARN] metadata injection failed: {e}")

    def _make_epub(self, md_file: Path, epub_file: Path) -> None:
        from lib.epub import make_epub
        if epub_file.exists():
            self.log.emit(f"  [EPUB SKIP] {epub_file.name}")
            return
        self.log.emit(f"  Building EPUB: {epub_file.name}")
        epub_file.parent.mkdir(parents=True, exist_ok=True)
        try:
            ok, messages = make_epub(md_file, epub_file, use_resource_path=True)
            for m in messages:
                if m.strip():
                    self.log.emit(f"  {m}")
            self.log.emit(f"  [EPUB {'✓' if ok else '✗'}] {epub_file.name}")
        except Exception as e:
            self.log.emit(f"  [EPUB ✗] {epub_file.name}: {e}")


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

        self.batch = QSpinBox()
        self.batch.setRange(1, 256)
        self.batch.setValue(settings["detector_batch_size"])
        form.addRow("Detector batch size:", self.batch)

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
        self.start_hour_combo.setVisible(enabled)
        self.stop_hour_combo.setVisible(enabled)

    def _set_log_row_visible(self, enabled: bool) -> None:
        self.log_file_edit.setVisible(enabled)
        self.btn_log_browse.setVisible(enabled)
        if self.log_row_label is not None:
            self.log_row_label.setVisible(enabled)

    def _browse_output(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select output folder", self.output_edit.text().strip() or "")
        if folder:
            self.output_edit.setText(folder)

    def _browse_log_file(self) -> None:
        file, _ = QFileDialog.getSaveFileName(
            self, "Select log file", self.log_file_edit.text().strip() or "pdfs-to-epub.log",
            "Log files (*.log *.txt);;All files (*)")
        if file:
            self.log_file_edit.setText(file)

    def values(self) -> dict:
        return {
            "running_hours_enabled": self.running_hours_check.isChecked(),
            "start_hour": int(self.start_hour_combo.currentText()),
            "stop_hour": int(self.stop_hour_combo.currentText()),
            "parallel": self.parallel.value(),
            "dpi": int(self.dpi.currentText()),
            "detector_batch_size": self.batch.value(),
            "output_dir": self.output_edit.text().strip(),
            "save_logs": self.save_logs.isChecked(),
            "log_file": self.log_file_edit.text().strip(),
        }



class DroppableFrame(QFrame):
    def __init__(self, parent: QWidget | None = None) -> None:
        # Drop zone: accepts dragged PDFs/folders and forwards them to the main window
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setFrameStyle(QFrame.StyledPanel | QFrame.Sunken)
        self.setMinimumHeight(90)
        self.setStyleSheet(
            "QFrame { background: #232323; border: 2px dashed #666; border-radius: 8px; }")
    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
    def dropEvent(self, event) -> None:
        paths = [Path(u.toLocalFile()) for u in event.mimeData().urls()]
        win = self.window()
        if win and hasattr(win, "_add_paths"):
            win._add_paths(paths)
        event.acceptProposedAction()

# ─── File list widget ─────────────────────────────────────────────────────────

class _FileListWidget(QListWidget):
    delete_requested = Signal()

    def keyPressEvent(self, event) -> None:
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

        self._build_ui()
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
        title = QLabel("PDF → EPUB Converter")
        title.setFont(QFont("Sans", 20, QFont.Bold))
        header.addWidget(title)
        header.addStretch()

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
        gpu = "no GPU"
        if shutil.which("nvidia-smi"):
            try:
                gpu = subprocess.check_output(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"], text=True).strip()
            except Exception:
                gpu = "NVIDIA GPU"
        elif shutil.which("rocm-smi") or shutil.which("amdsmi"):
            gpu = "AMD GPU"
        info = QLabel(f"CPU: {cores} cores  |  RAM: {ram} MB  |  GPU: {gpu} ({vram} MB VRAM)")
        info.setStyleSheet("color: #aaa; font-size: 11px;")
        root.addWidget(info)

        # Drop zone
        self.drop_zone = DroppableFrame()
        # Drag & drop area
        drop_layout = QVBoxLayout(self.drop_zone)
        drop_label = QLabel("Drag & drop PDFs or folders here")
        drop_label.setAlignment(Qt.AlignCenter)
        drop_label.setFont(QFont("Sans", 13, QFont.Bold))
        drop_label.setStyleSheet("color: #aaa;")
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
        self.btn_convert.setFont(QFont("Sans", 12, QFont.Bold))
        self.btn_convert.setStyleSheet("background: #2ea02e; color: white; padding: 8px 22px; border-radius: 6px; border: 1px solid #2ea02e;")
        self.btn_convert.clicked.connect(self._start_conversion)
        btn_row.addWidget(self.btn_convert)
        self.btn_cancel = QPushButton("Cancel")
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self._cancel_conversion)
        btn_row.addWidget(self.btn_cancel)
        self.btn_toggle_log = QPushButton("Show Log")
        self.btn_toggle_log.setFixedWidth(110)
        self.btn_toggle_log.clicked.connect(self._toggle_log)
        btn_row.addWidget(self.btn_toggle_log)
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
        root.addWidget(self.overall_bar)

        # Current file progress
        self.current_label = QLabel("No file selected")
        # Per-file progress
        self.current_label.setStyleSheet("color: #e8e8e8;")
        root.addWidget(self.current_label)
        self.current_bar = QProgressBar()
        self.current_bar.setRange(0, 100)
        self.current_bar.setValue(0)
        self.current_bar.setMinimumHeight(14)
        root.addWidget(self.current_bar)

        # Log console
        log_group = QGroupBox("Log")
        # Hidden log console (toggled by Show Log button)
        log_layout = QVBoxLayout(log_group)
        self.log_view = QTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setFont(QFont("Monospace", 9))
        self.log_view.setStyleSheet("background: #1e1e1e; color: #d4d4d4;")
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

    # ── Drag & drop ──

    def _add_paths(self, paths: list[Path]) -> None:
        # Add PDFs from dragged paths (files or folders, recursive)
        for p in paths:
            if p.is_file() and p.suffix.lower() == ".pdf":
                self._add_pdf(p)
            elif p.is_dir():
                for pdf in sorted(p.rglob("*")):
                    if pdf.is_file() and pdf.suffix.lower() == ".pdf":
                        self._add_pdf(pdf)

    def _add_pdf(self, pdf: Path) -> None:
        # Add a PDF to the list (deduplicated)
        pdf = pdf.resolve()
        if pdf in self.pdfs:
            return
        self.pdfs.append(pdf)
        item = QListWidgetItem(str(pdf))
        self.file_list.addItem(item)

    def _add_files(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(self, "Select PDFs", "", "PDF files (*.pdf)")
        for f in files:
            self._add_pdf(Path(f))

    def _add_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Select folder containing PDFs")
        if folder:
            for pdf in sorted(Path(folder).rglob("*")):
                if pdf.is_file() and pdf.suffix.lower() == ".pdf":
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

    def _clear_list(self) -> None:
        self.pdfs.clear()
        self.file_list.clear()
        self.overall_bar.setValue(0)
        self.current_bar.setValue(0)
        self.current_label.setText("No file selected")
        self.status.showMessage("Idle")

    # ── Settings ──

    def _open_settings(self) -> None:
        # Open the settings dialog and persist changes
        dlg = SettingsDialog(self.settings, self)
        if dlg.exec() == QDialog.Accepted:
            self.settings.update(dlg.values())
            save_settings(self.settings)
            self._log(f"Settings updated: running_hours={self.settings['running_hours_enabled']} ({self.settings['start_hour']:02d}–{self.settings['stop_hour']:02d}), dpi={self.settings['dpi']}, parallel={self.settings['parallel']}, batch={self.settings['detector_batch_size']}")

    def _show_help(self) -> None:
        QMessageBox.information(
            self, "Help",
            "PDFs → EPUB Converter\n\n"
            "• Add PDFs or folders (drag & drop, or buttons)\n"
            "• Press Convert to OCR each PDF and build an EPUB\n"
            "• EPUBs are saved next to the source PDFs\n"
            "• Markdown files are intermediate and hidden from the user\n"
            "• Settings: window, parallel workers, DPI, batch size, output folder\n\n"
            "Requires: marker_single (markerpdf conda env), pandoc, python3.\n"
            "Optional: epubcheck, pypdfium2.")

    # ── Conversion ──

    def _start_conversion(self) -> None:
        # Validate, enforce running-hours window, and launch the worker
        if not self.pdfs:
            QMessageBox.warning(self, "No PDFs", "Add at least one PDF first.")
            return
        if self.worker and self.worker.isRunning():
            return

        # Enforce running-hours window
        if self.settings.get("running_hours_enabled"):
            # Wrap midnight windows (e.g. 22–6) are handled
            start = self.settings.get("start_hour", 0)
            stop = self.settings.get("stop_hour", 8)
            now = datetime.now().hour
            if start == stop:
                in_window = True
            elif start < stop:
                in_window = start <= now < stop
            else:  # wraps midnight, e.g. 22–6
                in_window = now >= start or now < stop
            if not in_window:
                QMessageBox.warning(
                    self, "Outside running hours",
                    f"Conversion is only allowed between {start:02d}:00 and {stop:02d}:00.\n"
                    f"Current hour: {now:02d}. Enable 'Run During Set Hours?' or adjust the hours in Settings.")
                return

        # Resolve output dir
        if self.settings.get("output_dir"):
            # Use the configured output folder
            out = Path(self.settings["output_dir"]).expanduser()
        else:
            # Default: <first pdf folder>/output — but EPUBs go next to PDFs
            out = self.pdfs[0].parent / "output"
        out.mkdir(parents=True, exist_ok=True)

        # Disable Convert, enable Cancel, reset progress
        self.btn_convert.setEnabled(False)
        self.btn_cancel.setEnabled(True)
        self.overall_bar.setMaximum(len(self.pdfs))
        self.overall_bar.setValue(0)
        self.current_bar.setValue(0)
        self.status.showMessage("Converting…")
        self._log(f"Starting conversion of {len(self.pdfs)} PDF(s) → EPUB")
        self._log(f"Output folder: {out}")

        # Create the worker and wire up its signals
        self._generated_markdowns: list[Path] = []
        self._log_file_path = self._compute_log_file_path()
        self.worker = ConversionWorker(self.pdfs, out, self.settings, self)
        self.worker.log.connect(self._log)
        self.worker.file_started.connect(self._on_file_started)
        self.worker.file_done.connect(self._on_file_done)
        self.worker.markdown_created.connect(self._on_markdown_created)
        self.worker.overall_progress.connect(self._on_progress)
        self.worker.finished.connect(self._on_finished)
        self.worker.start()

    def _compute_log_file_path(self) -> str | None:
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
        if self.worker:
            self.worker.cancel()
            self._log("Cancellation requested…")

    def _on_file_started(self, path: str, idx: int) -> None:
        self.current_label.setText(f"[{idx}] {path}")
        self.current_bar.setValue(0)

    def _on_file_done(self, path: str, ok: bool) -> None:
        self.current_bar.setValue(100 if ok else 0)

    def _on_markdown_created(self, md_path: str) -> None:
        self._generated_markdowns.append(Path(md_path))

    def _on_progress(self, done: int, total: int) -> None:
        self.overall_bar.setValue(done)

    def _on_finished(self, converted: int, skipped: int, failed: int) -> None:
        self.btn_convert.setEnabled(True)
        self.btn_cancel.setEnabled(False)
        cancelled = self.worker is not None and self.worker._cancel.is_set()
        if cancelled:
            self.current_label.setText("Cancelled")
            self.status.showMessage(f"Cancelled — {converted} converted, {skipped} skipped, {failed} failed")
            self._log(f"Cancelled: {converted} converted, {skipped} skipped, {failed} failed")
            return
        self.current_label.setText("Done")
        self.status.showMessage(f"Done — {converted} converted, {skipped} skipped, {failed} failed")
        self._log(f"Finished: {converted} converted, {skipped} skipped, {failed} failed")
        self._ask_keep_markdown(converted, skipped, failed)

    def _ask_keep_markdown(self, converted: int, skipped: int, failed: int) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle("Conversion complete")
        dlg.setMinimumWidth(440)
        layout = QVBoxLayout(dlg)
        layout.addWidget(QLabel(
            f"Converted: {converted}\nSkipped (already done): {skipped}\nFailed: {failed}"))
        layout.addWidget(QLabel("Keep intermediary markdown files?"))
        btns = QHBoxLayout()
        btn_yes = QPushButton("YES")
        btn_no = QPushButton("NO")
        btn_yes.setStyleSheet("background: #2ea02e; color: white; padding: 8px 22px; border-radius: 6px;")
        btns.addWidget(btn_yes)
        btns.addWidget(btn_no)
        layout.addLayout(btns)
        btn_yes.clicked.connect(lambda: self._finish_keep_markdown(dlg, True))
        btn_no.clicked.connect(lambda: self._finish_keep_markdown(dlg, False))
        dlg.exec()

    def _finish_keep_markdown(self, dlg: QDialog, keep: bool) -> None:
        dlg.accept()
        if keep:
            self._log("Keeping intermediary markdown files.")
        else:
            self._delete_intermediary_markdown()

    def _delete_intermediary_markdown(self) -> None:
        # Dedupe: two PDFs with the same stem share the same intermediary folder.
        folders = {md_file.parent for md_file in self._generated_markdowns}
        deleted = 0
        for folder in folders:
            if folder.is_dir():
                shutil.rmtree(folder, ignore_errors=True)
                deleted += 1
            # Remove the outer <stem> folder if it is now empty
            outer = folder.parent
            if outer.is_dir():
                try:
                    if not any(outer.iterdir()):
                        outer.rmdir()
                except OSError:
                    pass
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
        # Save settings, cancel the worker, then close
        save_settings(self.settings)
        if self.worker and self.worker.isRunning():
            self.worker.cancel()
            if not self.worker.wait(2000):
                # OCR subprocess still running; detach so the QThread is not
                # destroyed while it runs (avoids abort at process exit).
                self.worker.setParent(None)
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
            # Fallback: compute on the fly (e.g. logs before conversion starts)
            path = self._compute_log_file_path()
        if not path:
            return
        try:
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            with open(path, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception as e:
            self.log_view.append(f"[{datetime.now().strftime('%H:%M:%S')}] [WARN] could not write log file: {e}")


def _ensure_marker_in_path() -> None:
    """Prepend the conda env's bin dir to PATH so marker_single is found."""
    if shutil.which("marker_single"):
        return
    home = Path.home()
    for base in [home / "miniconda3", home / "anaconda3", home / "miniforge3", home / "mambaforge"]:
        bin_dir = base / "envs" / CONDA_ENV / "bin"
        if (bin_dir / "marker_single").exists():
            os.environ["PATH"] = str(bin_dir) + os.pathsep + os.environ.get("PATH", "")
            return


def main() -> None:
    # Create the QApplication and apply the dark stylesheet
    app = QApplication(sys.argv)
    app.setApplicationName("PDFs to EPUB")
    app.setOrganizationName("markerpdf")

    # Dark stylesheet (matches dark GTK theme)
    app.setStyleSheet("""
        QMainWindow { background: #2b2b2b; color: #e8e8e8; }
        QWidget { background: #2b2b2b; color: #e8e8e8; }
        QGroupBox { font-weight: bold; margin-top: 8px; border: 1px solid #444; border-radius: 6px; padding: 10px 8px 8px 8px; }
        QGroupBox::title { subcontrol-origin: margin; left: 12px; padding: 0 4px; color: #f0c060; }
        QPushButton { padding: 6px 14px; border-radius: 5px; border: 1px solid #555; background: #3a3a3a; color: #e8e8e8; }
        QPushButton:hover { background: #4a4a4a; }
        QPushButton:disabled { color: #777; background: #333; }
        QProgressBar { border: 1px solid #555; border-radius: 4px; text-align: center; background: #1e1e1e; color: #e8e8e8; }
        QProgressBar::chunk { background: #2ea02e; border-radius: 3px; }
        QListWidget { border: 1px solid #555; border-radius: 5px; background: #1e1e1e; color: #e8e8e8; }
        QListWidget::item { padding: 4px; }
        QListWidget::item:selected { background: #2e5e2e; color: #ffffff; }
        QLineEdit, QComboBox, QSpinBox { padding: 4px; border: 1px solid #555; border-radius: 4px; background: #1e1e1e; color: #e8e8e8; }
        QComboBox::drop-down { border: none; }
        QComboBox QAbstractItemView { background: #1e1e1e; color: #e8e8e8; selection-background-color: #2e5e2e; }
        QCheckBox { color: #e8e8e8; }
        QLabel { color: #e8e8e8; }
        QStatusBar { background: #1e1e1e; color: #cccccc; }
        QScrollBar:vertical { background: #1e1e1e; width: 10px; }
        QScrollBar::handle:vertical { background: #555; border-radius: 5px; min-height: 20px; }
        QScrollBar::handle:horizontal { background: #555; border-radius: 5px; min-width: 20px; }
    """)

    _ensure_marker_in_path()
    win = MainWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
