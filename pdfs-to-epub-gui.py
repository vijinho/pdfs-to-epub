#!/usr/bin/env python3
"""pdfs-to-epub-gui.py — Desktop GUI for PDF → EPUB conversion.

Author: Vijay Mahrra — https://github.com/vijinho — vijay@yoyo.org

Re-implements the DESIGN in DESIGN-CLI.md (the bash pdfs-to-epub.sh pipeline)
as a PySide6 desktop application.

Pipeline (1:1, EPUB is the only deliverable shown to the user):
  1. Conda activation of the "markerpdf" env (if marker_single not in PATH)
  2. Hardware detection (CPU/RAM/GPU) and auto-detected defaults
  3. Requirements check (marker_single, pandoc, python3, pypdfium2, epubcheck)
  4. Per PDF (sorted): marker_single OCR → Markdown (intermediate)
  5. Metadata injection (YAML front matter via lib/extract_pdf_meta.py)
  6. Pandoc → EPUB3 (background per file)
  7. Progress bars, log console, summary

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
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QFont
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QLabel, QPushButton, QLineEdit, QComboBox, QSpinBox,
    QCheckBox, QFileDialog, QListWidget, QListWidgetItem, QProgressBar,
    QTextEdit, QGroupBox, QFormLayout, QMessageBox, QFrame,
    QDialog, QDialogButtonBox, QStatusBar,
)

SCRIPT_DIR = Path(__file__).resolve().parent
LIB_META = SCRIPT_DIR / "lib" / "extract_pdf_meta.py"
CONDA_ENV = "markerpdf"
SETTINGS_FILE = SCRIPT_DIR / "pdfs-to-epub-gui-settings.yaml"

# ─── Settings persistence ───

def _default_settings_dict() -> dict:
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
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            yaml.safe_dump(settings, f, default_flow_style=False)
    except Exception:
        pass


# ─── Hardware detection ───────────────────────────────────────────────────────

def detect_vram_mb() -> int:
    """Total VRAM in MB (0 if no GPU)."""
    try:
        if shutil.which("nvidia-smi"):
            out = subprocess.check_output(
                ["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
                text=True, stderr=subprocess.DEVNULL)
            return int(out.strip().splitlines()[0].strip())
        if shutil.which("rocm-smi"):
            out = subprocess.check_output(
                ["rocm-smi", "--showmeminfo", "VRAM"], text=True, stderr=subprocess.DEVNULL)
            m = re.search(r"VRAM Total Memory \(B\):\s*(\d+)", out)
            if m:
                return int(int(m.group(1)) / 1048576)
        if shutil.which("amdsmi"):
            out = subprocess.check_output(
                ["amdsmi", "--showmeminfo"], text=True, stderr=subprocess.DEVNULL)
            m = re.search(r"VRAM Total Memory \(B\):\s*(\d+)", out)
            if m:
                return int(int(m.group(1)) / 1048576)
    except Exception:
        pass
    return 0


def detect_cpu_cores() -> int:
    try:
        return os.cpu_count() or 1
    except Exception:
        return 1


def detect_ram_mb() -> int:
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemTotal"):
                return int(line.split()[1]) // 1024
    except Exception:
        pass
    return 0


def auto_parallel(vram_mb: int, cpu_cores: int = 1, ram_mb: int = 0) -> int:
    """Parallel inference workers. GPU VRAM is the primary driver; CPU cores cap
    the result; RAM is a secondary consideration for CPU-only systems."""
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

def ensure_marker_single() -> tuple[bool, str]:
    """Ensure marker_single is available. Returns (ok, message)."""
    if shutil.which("marker_single"):
        return True, "marker_single found in PATH"

    home = Path.home()
    candidates = [
        home / "miniconda3/etc/profile.d/conda.sh",
        home / "anaconda3/etc/profile.d/conda.sh",
        home / "miniforge3/etc/profile.d/conda.sh",
        home / "mambaforge/etc/profile.d/conda.sh",
        home / ".conda/etc/profile.d/conda.sh",
    ]
    conda_sh = next((c for c in candidates if c.exists()), None)
    if conda_sh is None and shutil.which("conda"):
        try:
            base = subprocess.check_output(["conda", "info", "--base"], text=True).strip()
            conda_sh = Path(base) / "etc/profile.d/conda.sh"
        except Exception:
            conda_sh = None

    if conda_sh and conda_sh.exists():
        try:
            # Activate env in a subshell; we don't persist it, so callers use
            # the env's marker_single path directly.
            out = subprocess.check_output(
                ["bash", "-c", f"source {conda_sh} && conda activate {CONDA_ENV} && command -v marker_single"],
                text=True, stderr=subprocess.STDOUT)
            path = out.strip().splitlines()[-1].strip()
            if path and Path(path).exists():
                return True, f"marker_single found: {path}"
        except Exception as e:
            return False, f"conda activation failed: {e}"

    return False, "marker_single not found — activate the markerpdf env manually"


def marker_single_path() -> str | None:
    """Return the absolute path to marker_single (via conda env if needed)."""
    p = shutil.which("marker_single")
    if p:
        return p
    home = Path.home()
    for base in [home / "miniconda3", home / "anaconda3", home / "miniforge3", home / "mambaforge"]:
        candidate = base / "envs" / CONDA_ENV / "bin" / "marker_single"
        if candidate.exists():
            return str(candidate)
    return None


# ─── Conversion worker ────────────────────────────────────────────────────────

class ConversionWorker(QThread):
    log = Signal(str)
    file_started = Signal(str, int)      # rel path, index
    file_done = Signal(str, bool)        # rel path, success
    file_epub = Signal(str, bool)        # rel path, ok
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
        converted = skipped = failed = 0
        total = len(self.pdfs)
        marker = marker_single_path()
        if not marker:
            self.log.emit("ERROR: marker_single not found. Activate the markerpdf conda env.")
            self.finished.emit(0, 0, total)
            return

        for idx, pdf in enumerate(self.pdfs):
            if self._cancel.is_set():
                self.log.emit("Cancelled by user.")
                break

            rel = pdf.name
            self.file_started.emit(rel, idx + 1)
            self.log.emit(f"[{idx+1}/{total}] Converting: {pdf.name}")

            base = pdf.stem
            out_dir = self.output_dir / base
            md_file = out_dir / f"{base}.md"
            # EPUB goes next to the source PDF (default, per DESIGN)
            epub_file = pdf.parent / f"{base}.epub"

            # Skip if Markdown already exists (EPUB still built)
            if md_file.exists():
                skipped += 1
                self.log.emit(f"  [SKIPPED] {pdf.name} (Markdown exists)")
                self.file_done.emit(rel, True)
                self._make_epub(md_file, epub_file, rel)
                self.overall_progress.emit(idx + 1, total)
                continue

            out_dir.mkdir(parents=True, exist_ok=True)

            env = os.environ.copy()
            env["SURYA_INFERENCE_KEEP_ALIVE"] = "true"
            env["SURYA_INFERENCE_PARALLEL"] = str(self.settings["parallel"])
            env["DETECTOR_BATCH_SIZE"] = str(self.settings["detector_batch_size"])
            env["SURYA_OCR_DPI"] = str(self.settings["dpi"])
            env["SURYA_DETECTOR_DPI"] = str(self.settings["dpi"])
            env["SURYA_LAYOUT_DPI"] = str(self.settings["dpi"])
            cores = detect_cpu_cores()
            env.setdefault("OMP_NUM_THREADS", str(cores))
            env.setdefault("MKL_NUM_THREADS", str(cores))
            env.setdefault("OPENBLAS_NUM_THREADS", str(cores))

            cmd = [marker, str(pdf), "--strip_existing_ocr", "--output_dir", str(self.output_dir)]
            self.log.emit(f"  Running marker_single (DPI={self.settings['dpi']}, parallel={self.settings['parallel']})…")
            try:
                proc = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=3600)
                if proc.returncode != 0:
                    self.log.emit(f"  [WARN] marker_single exited {proc.returncode}: {proc.stderr[-500:] if proc.stderr else ''}")
            except subprocess.TimeoutExpired:
                self.log.emit("  [WARN] marker_single timed out (1h)")
            except Exception as e:
                self.log.emit(f"  [WARN] marker_single error: {e}")

            if md_file.exists():
                converted += 1
                self.file_done.emit(rel, True)
                self.markdown_created.emit(str(md_file))
                self._inject_metadata(pdf, md_file)
                self._make_epub(md_file, epub_file, rel)
            else:
                failed += 1
                self.log.emit(f"  [WARN] No Markdown produced for {pdf.name}")
                self.file_done.emit(rel, False)

            self.overall_progress.emit(idx + 1, total)

        self.finished.emit(converted, skipped, failed)

    def _inject_metadata(self, pdf: Path, md_file: Path) -> None:
        try:
            if md_file.read_text(errors="replace").lstrip().startswith("---"):
                return
            out = subprocess.check_output([sys.executable, str(LIB_META), str(pdf)], text=True)
            tmp = md_file.with_suffix(".md.tmp")
            tmp.write_text(out + md_file.read_text(errors="replace"))
            tmp.replace(md_file)
            self.log.emit("  metadata injected")
        except Exception as e:
            self.log.emit(f"  [WARN] metadata injection failed: {e}")

    def _make_epub(self, md_file: Path, epub_file: Path, rel: str) -> None:
        if epub_file.exists():
            self.log.emit(f"  [EPUB SKIP] {epub_file.name}")
            self.file_epub.emit(rel, True)
            return
        self.log.emit(f"  Building EPUB: {epub_file.name}")
        try:
            proc = subprocess.run(
                ["pandoc", str(md_file), "--from=gfm", "--to=epub3",
                 "--output=" + str(epub_file),
                 "--resource-path=" + str(md_file.parent),
                 "--toc", "--toc-depth=2", "--split-level=1"],
                capture_output=True, text=True, timeout=1800)
            ok = proc.returncode == 0 and epub_file.exists()
            if ok and shutil.which("epubcheck"):
                chk = subprocess.run(["epubcheck", str(epub_file)], capture_output=True, text=True)
                if chk.returncode != 0:
                    self.log.emit("  [EPUB ⚠] epubcheck warnings")
            self.file_epub.emit(rel, ok)
            self.log.emit(f"  [EPUB {'✓' if ok else '✗'}] {epub_file.name}")
        except Exception as e:
            self.log.emit(f"  [EPUB ✗] {epub_file.name}: {e}")
            self.file_epub.emit(rel, False)


# ─── Settings dialog ──────────────────────────────────────────────────────────

class SettingsDialog(QDialog):
    def __init__(self, settings: dict, parent: QWidget | None = None) -> None:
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

# ─── Main window ──────────────────────────────────────────────────────────────

class MainWindow(QMainWindow):
    def __init__(self) -> None:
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
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(8)

        # Header
        header = QHBoxLayout()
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
        drop_layout = QVBoxLayout(self.drop_zone)
        drop_label = QLabel("Drag & drop PDFs or folders here")
        drop_label.setAlignment(Qt.AlignCenter)
        drop_label.setFont(QFont("Sans", 13, QFont.Bold))
        drop_label.setStyleSheet("color: #aaa;")
        drop_layout.addWidget(drop_label)
        root.addWidget(self.drop_zone)

        # Buttons row
        btn_row = QHBoxLayout()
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
        self.file_list = QListWidget()
        self.file_list.setMaximumHeight(160)
        self.file_list.setStyleSheet("font-size: 11px;")
        self.file_list.setSelectionMode(QListWidget.ExtendedSelection)
        self.file_list.keyPressEvent = self._file_list_key_press
        root.addWidget(self.file_list)

        # Overall progress
        self.overall_bar = QProgressBar()
        self.overall_bar.setValue(0)
        self.overall_bar.setFormat("Overall: %p% (%v / %m)")
        self.overall_bar.setMinimumHeight(22)
        root.addWidget(self.overall_bar)

        # Current file progress
        self.current_label = QLabel("No file selected")
        self.current_label.setStyleSheet("color: #e8e8e8;")
        root.addWidget(self.current_label)
        self.current_bar = QProgressBar()
        self.current_bar.setRange(0, 100)
        self.current_bar.setValue(0)
        self.current_bar.setMinimumHeight(14)
        root.addWidget(self.current_bar)

        # Log console
        log_group = QGroupBox("Log")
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
        # Precompute window heights with/without the log section
        self._log_height_with_log = self.height()
        self._log_height_without_log = max(320, self.height() - self.log_group.sizeHint().height() - 16)
        self.resize(self.width(), self._log_height_without_log)

        # Status bar
        self.status = QStatusBar()
        self.setStatusBar(self.status)
        self.status.showMessage("Idle")

    # ── Drag & drop ──

    def _add_paths(self, paths: list[Path]) -> None:
        for p in paths:
            if p.is_file() and p.suffix.lower() == ".pdf":
                self._add_pdf(p)
            elif p.is_dir():
                for pdf in sorted(p.rglob("*")):
                    if pdf.is_file() and pdf.suffix.lower() == ".pdf":
                        self._add_pdf(pdf)

    def _add_pdf(self, pdf: Path) -> None:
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

    def _file_list_key_press(self, event) -> None:
        if event.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            self._remove_selected()
            return
        # fall back to default handling
        QListWidget.keyPressEvent(self.file_list, event)

    def _clear_list(self) -> None:
        self.pdfs.clear()
        self.file_list.clear()
        self.overall_bar.setValue(0)
        self.current_bar.setValue(0)
        self.current_label.setText("No file selected")
        self.status.showMessage("Idle")

    # ── Settings ──

    def _open_settings(self) -> None:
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
        if not self.pdfs:
            QMessageBox.warning(self, "No PDFs", "Add at least one PDF first.")
            return
        if self.worker and self.worker.isRunning():
            return

        # Resolve output dir
        if self.settings.get("output_dir"):
            out = Path(self.settings["output_dir"]).expanduser()
        else:
            # Default: <first pdf folder>/output — but EPUBs go next to PDFs
            out = self.pdfs[0].parent / "output"
        out.mkdir(parents=True, exist_ok=True)

        self.btn_convert.setEnabled(False)
        self.btn_cancel.setEnabled(True)
        self.overall_bar.setMaximum(len(self.pdfs))
        self.overall_bar.setValue(0)
        self.current_bar.setValue(0)
        self.status.showMessage("Converting…")
        self._log(f"Starting conversion of {len(self.pdfs)} PDF(s) → EPUB")
        self._log(f"Output folder: {out}")

        self._generated_markdowns: list[Path] = []
        self._log_file_path = self._compute_log_file_path()
        self.worker = ConversionWorker(self.pdfs, out, self.settings, self)
        self.worker.log.connect(self._log)
        self.worker.file_started.connect(self._on_file_started)
        self.worker.file_done.connect(self._on_file_done)
        self.worker.file_epub.connect(self._on_epub_done)
        self.worker.markdown_created.connect(self._on_markdown_created)
        self.worker.overall_progress.connect(self._on_progress)
        self.worker.finished.connect(self._on_finished)
        self.worker.start()

    def _compute_log_file_path(self) -> str | None:
        if not self.settings.get("save_logs"):
            return None
        ts = datetime.now().strftime("%Y-%m-%d-%H%M")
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

    def _on_file_started(self, rel: str, idx: int) -> None:
        self.current_label.setText(f"[{idx}] {rel}")
        self.current_bar.setValue(0)

    def _on_file_done(self, rel: str, ok: bool) -> None:
        self.current_bar.setValue(100)

    def _on_epub_done(self, rel: str, ok: bool) -> None:
        pass

    def _on_markdown_created(self, md_path: str) -> None:
        self._generated_markdowns.append(Path(md_path))

    def _on_progress(self, done: int, total: int) -> None:
        self.overall_bar.setValue(done)

    def _on_finished(self, converted: int, skipped: int, failed: int) -> None:
        self.btn_convert.setEnabled(True)
        self.btn_cancel.setEnabled(False)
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
        deleted = 0
        for md_file in self._generated_markdowns:
            folder = md_file.parent
            if folder.is_dir():
                shutil.rmtree(folder, ignore_errors=True)
                deleted += 1
        self._log(f"Deleted {deleted} intermediary markdown folder(s)")


    # ── Log show/hide ──

    def _toggle_log(self) -> None:
        self.log_view_visible = not self.log_view_visible
        self.log_group.setVisible(self.log_view_visible)
        self.btn_toggle_log.setText("Hide Log" if self.log_view_visible else "Show Log")
        # Shrink/restore window height to reflect the log section
        if self.log_view_visible:
            self.resize(self.width(), self._log_height_with_log)
        else:
            self.resize(self.width(), self._log_height_without_log)

    # ── Logging ──

    def closeEvent(self, event) -> None:
        save_settings(self.settings)
        super().closeEvent(event)

    def _log(self, msg: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        line = f"[{ts}] {msg}"
        self.log_view.append(line)
        sb = self.log_view.verticalScrollBar()
        sb.setValue(sb.maximum())
        self._write_log_file(line)

    def _write_log_file(self, line: str) -> None:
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


def main() -> None:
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

    win = MainWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
