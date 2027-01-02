"""MainWindow: the primary GUI window."""

from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QPoint, QSettings, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QFont, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QStatusBar,
    QStyle,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from pdfs_to_epub.cleanup import delete_intermediate_markdown, should_cleanup
from pdfs_to_epub.eta import (
    eta_seconds,
    format_eta,
    history_seconds_per_file,
    pre_run_seconds,
    rolling_avg,
    throughput_eta,
    tier_seconds_per_file,
)
from pdfs_to_epub.settings import SETTINGS_FILE, load_settings, save_settings
from pdfs_to_epub.version import version
from pdfs_to_epub.window_hours import in_window, settings_bounds

from .fonts import default_mono, default_sans, resolve_font
from .repair_dialog import RepairDialog
from .settings_panel import SettingsDialog
from .themes import build_qss, theme_colors
from .widgets import DroppableFrame, _FileListWidget
from .worker import ConversionWorker, RepairWorker

# Inbox auto-scan interval (roadmap 107): seconds between timer-driven inbox
# scans while the Auto-scan checkbox is checked, the pane is open, and an inbox
# folder is set. The scan itself reuses _scan_inbox (apply_inbox_policy carries
# the size-stability guard — partial files are skipped until they settle).
INBOX_AUTO_SCAN_SECS = 10


class HoverButton(QPushButton):
    """QPushButton that reports mouse enter/leave (2026-12-31).

    The Convert button uses this to reveal "Pause" while the pointer is
    over it during a running conversion and to revert its label on leave.
    """

    def __init__(self, *args, on_enter=None, on_leave=None, **kwargs):
        """Forward text/parent to QPushButton; store the hover hooks."""
        super().__init__(*args, **kwargs)
        self._on_enter = on_enter
        self._on_leave = on_leave

    def enterEvent(self, event):
        """Mouse entered the button — forward to the hover hook."""
        super().enterEvent(event)
        if self._on_enter is not None:
            self._on_enter()

    def leaveEvent(self, event):
        """Mouse left the button — forward to the hover hook."""
        super().leaveEvent(event)
        if self._on_leave is not None:
            self._on_leave()


def _format_size(nbytes: int) -> str:
    """Human-readable file size for queue-list entries (2026-12-31).

    Display-only helper for _add_pdf: under 1 KB prints whole bytes, larger
    sizes with one decimal (e.g. "1.2 MB"), B → PB steps of 1024.
    """
    size = float(nbytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024.0:
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{size:.1f} PB"


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        # Build the UI, load settings, and log a ready message
        super().__init__()
        self.setWindowTitle("PDFs → EPUB Converter")
        self.resize(980, 720)

        self.pdfs: list[Path] = []
        self.settings = load_settings()  # persisted user settings (DPI/parallel/fonts/theme/...)
        self.worker: ConversionWorker | None = None  # None between runs
        # Repair worker (roadmap 84): None between repairs. The single-worker
        # state machine — a repair and a conversion never overlap (a repair
        # may touch the same tree the converter writes into).
        self._repair_worker: RepairWorker | None = None
        self.theme = self.settings.get("theme", "dark")
        self._theme_widgets: list[tuple] = []  # (widget, style_fn) for theme re-apply
        self._durations: list[float] = []  # per-file elapsed seconds, drives ETA
        # Roadmap 138: throughput-based ETA under cross-PDF parallelism —
        # the run's launch wall time and the jobs bound it dispatches with,
        # both captured at launch (the worker reads `jobs` once at dispatch,
        # so a mid-run settings change must not re-base the ETA).
        self._run_start: float | None = None
        self._run_jobs = 1
        # Roadmap 145/146: the live completion count under jobs > 1 — the
        # worker bumps a shared counter at every completion and emits it via
        # completion_tick; the ETA label and the overall bar advance from it
        # during the run (jobs=1 keeps the drain-driven path, per 145's
        # recorded Decision).
        self._live_done = 0
        self._active_path: str | None = None  # path of the file currently converting
        self._total = 0  # total files in the current run (ETA denominator)
        self._queue_out: Path | None = None  # output dir of the current run (for re-queue status)
        # Inbox watcher mode (roadmap 40): the watched folder and the last
        # scan's skip notes (partial files / unchanged re-drops). Drain-aligned —
        # one-shot scans, no resident watcher (item 38's daemon toggle is deferred).
        self.inbox_folder: Path | None = None
        self._inbox_notes: list[dict] = []
        # Inbox auto-scan timer (roadmap 107): driven by the Auto-scan
        # checkbox; _update_inbox_timer decides when it runs.
        self._inbox_timer = QTimer(self)
        self._inbox_timer.timeout.connect(self._auto_scan_tick)

        self._build_ui()
        self._refresh_convert_button()
        self._log("Ready. Drag & drop PDFs or folders onto the drop zone, or use the buttons.")
        # Early calibre validation (roadmap 110): warn before any work when the
        # enabled target is unusable — the run starts regardless.
        self._check_calibre()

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
        # Title + header buttons (theme toggle, settings, Config pane, inbox, help —
        # help sits at the far right, conventional placement)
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

        # "Config" (renamed from "YAML", 2026-12-31) — the pane still edits
        # settings.yml; width raised for the longer label.
        self.btn_yaml = QPushButton("✎ Config")
        self.btn_yaml.setObjectName("yamlButton")
        self.btn_yaml.setFixedWidth(104)
        self.btn_yaml.clicked.connect(self._toggle_yaml_pane)
        header.addWidget(self.btn_yaml)

        # Inbox watcher pane toggle (roadmap 40) — mirrors the Config pane pattern
        self.btn_inbox = QPushButton("📥 Inbox")
        self.btn_inbox.setObjectName("inboxButton")
        self.btn_inbox.setFixedWidth(88)
        self.btn_inbox.clicked.connect(self._toggle_inbox)
        header.addWidget(self.btn_inbox)

        # Help button last (far right) — conventional placement; opens the
        # compact About panel (_show_help).
        self.btn_help = QPushButton("?")
        self.btn_help.setObjectName("helpButton")
        self.btn_help.setFixedWidth(32)
        self.btn_help.clicked.connect(self._show_help)
        header.addWidget(self.btn_help)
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
        # settings.yml is YAML — a fixed-width font keeps the keys aligned
        # (2026-12-31); _apply_fonts keeps it mono like the log console.
        self.yaml_editor.setFont(QFont("Monospace", 9))
        yaml_layout.addWidget(self.yaml_editor)
        yaml_btns = QHBoxLayout()
        # Pane buttons carry leading icons (2026-12-31 icon pass): 💾 save, 🔄 reload.
        self.btn_yaml_save = QPushButton("💾 Save")
        self.btn_yaml_save.setObjectName("yamlSaveButton")
        self.btn_yaml_save.clicked.connect(self._save_yaml)
        yaml_btns.addWidget(self.btn_yaml_save)
        self.btn_yaml_reload = QPushButton("🔄 Reload")
        self.btn_yaml_reload.setObjectName("yamlReloadButton")
        self.btn_yaml_reload.clicked.connect(self._load_yaml)
        yaml_btns.addWidget(self.btn_yaml_reload)
        yaml_btns.addStretch()
        yaml_layout.addLayout(yaml_btns)
        self.yaml_group.setVisible(False)
        root.addWidget(self.yaml_group)

        # Inbox watcher pane (roadmap 40) — drain-aligned GUI surface for the
        # item-38 watcher: folder picker, queue status, and quarantine/retry
        # actions on failures. Hidden by default; toggled by the header button
        # (same pattern as the Config pane). No resident watcher — each scan is a
        # one-shot snapshot; Convert drains whatever the scan queued.
        self.inbox_group = QGroupBox("Inbox watcher")
        self.inbox_group.setObjectName("inboxGroup")
        inbox_layout = QVBoxLayout(self.inbox_group)
        inbox_layout.setContentsMargins(8, 8, 8, 8)
        inbox_row1 = QHBoxLayout()
        self.inbox_folder_label = QLabel("No inbox folder selected")
        self.inbox_folder_label.setObjectName("inboxFolderLabel")
        self._register_theme_widget(self.inbox_folder_label,
                                     lambda: f"color: {theme_colors(self.theme)['text']};")
        inbox_row1.addWidget(self.inbox_folder_label, stretch=1)
        self.btn_inbox_folder = QPushButton("📂 Choose…")
        self.btn_inbox_folder.setObjectName("inboxFolderButton")
        self.btn_inbox_folder.clicked.connect(self._pick_inbox_folder)
        inbox_row1.addWidget(self.btn_inbox_folder)
        self.btn_inbox_refresh = QPushButton("🔄 Refresh")
        self.btn_inbox_refresh.setObjectName("inboxRefreshButton")
        self.btn_inbox_refresh.clicked.connect(self._scan_inbox)
        inbox_row1.addWidget(self.btn_inbox_refresh)
        # Auto-scan opt-in (roadmap 107): a timer re-runs the same scan while
        # checked, the pane is open, and an inbox folder is set — the pane then
        # reflects arrivals without a manual click. Session-only state (the
        # CLI --inbox mode watches continuously; this is the GUI convenience).
        self.chk_inbox_auto = QCheckBox(f"Auto-scan ({INBOX_AUTO_SCAN_SECS}s)")
        self.chk_inbox_auto.setObjectName("inboxAutoScan")
        self.chk_inbox_auto.toggled.connect(self._update_inbox_timer)
        inbox_row1.addWidget(self.chk_inbox_auto)
        inbox_layout.addLayout(inbox_row1)
        # Queue status line — arrivals/ready/skipped counts from the last scan
        self.inbox_status_label = QLabel("—")
        self.inbox_status_label.setObjectName("inboxStatus")
        self._register_theme_widget(self.inbox_status_label,
                                    lambda: f"color: {theme_colors(self.theme)['muted']}; font-size: 11px;")
        inbox_layout.addWidget(self.inbox_status_label)
        inbox_row2 = QHBoxLayout()
        # Failure actions — quarantine moves failed files out of the watched
        # folder; retry re-queues them and starts the drain immediately. Icons
        # (2026-12-31 icon pass): 🦠 quarantine, 🔁 retry; the picker/refresh
        # pair carries 📂/🔄.
        self.btn_inbox_quarantine = QPushButton("🦠 Quarantine Failed")
        self.btn_inbox_quarantine.setObjectName("inboxQuarantineButton")
        self.btn_inbox_quarantine.setEnabled(False)
        self.btn_inbox_quarantine.clicked.connect(self._quarantine_inbox_failures)
        inbox_row2.addWidget(self.btn_inbox_quarantine)
        self.btn_inbox_retry = QPushButton("🔁 Retry Failed")
        self.btn_inbox_retry.setObjectName("inboxRetryButton")
        self.btn_inbox_retry.setEnabled(False)
        self.btn_inbox_retry.clicked.connect(self._retry_inbox_failures)
        inbox_row2.addWidget(self.btn_inbox_retry)
        inbox_row2.addStretch()
        inbox_layout.addLayout(inbox_row2)
        self.inbox_group.setVisible(False)
        root.addWidget(self.inbox_group)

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
        # Add/Remove/Clear/Convert/Cancel/Show Log buttons — each action button
        # carries a leading icon to the left of its unchanged label (2026-12-31):
        # 📄 add files, 📁 add folder, "-" remove, 🗑 clear, 📜 log,
        # ⚠️ re-queue. Cancel carries the themed dialog-cancel icon
        # (matches the settings dialog). The log toggle keeps its icon in
        # both label states.
        self.btn_add_files = QPushButton("📄 Add PDFs…")
        self.btn_add_files.setObjectName("addFilesButton")
        self.btn_add_files.clicked.connect(self._add_files)
        btn_row.addWidget(self.btn_add_files)
        self.btn_add_folder = QPushButton("📁 Add Folder…")
        self.btn_add_folder.setObjectName("addFolderButton")
        self.btn_add_folder.clicked.connect(self._add_folder)
        btn_row.addWidget(self.btn_add_folder)
        self.btn_remove = QPushButton("- Remove")
        self.btn_remove.setObjectName("removeButton")
        self.btn_remove.clicked.connect(self._remove_selected)
        btn_row.addWidget(self.btn_remove)
        self.btn_clear = QPushButton("🗑 Clear List")
        self.btn_clear.setObjectName("clearButton")
        self.btn_clear.clicked.connect(self._clear_list)
        btn_row.addWidget(self.btn_clear)
        btn_row.addStretch()
        # Dry-run checkbox (item 42) — transient per-run state, NOT persisted in
        # settings.yml (a per-run action like rsync -n; a persisted toggle invites
        # the "why did nothing convert?" footgun). Checked → Convert runs a
        # plan-only pass. Read once at worker construction.
        self.chk_dry_run = QCheckBox("Dry run")
        self.chk_dry_run.setToolTip("Plan-only pass — show what would happen per file without converting anything")
        btn_row.addWidget(self.chk_dry_run)
        # LM post-correction checkbox (roadmap 62 — the GUI surface for the
        # CLI's --lm-correct) — transient per-run state, NOT persisted in
        # settings.yml (same precedent as the dry-run checkbox above: a
        # per-run action). Checked → after the EPUB stage, the flagged
        # reprocessing queue is repaired by a small local LM (item 48); the
        # mlx-lm backend is optional — absent means a log warning and an
        # untouched queue, never a failure. Read once at worker construction.
        self.chk_lm_correct = QCheckBox("LM post-correction")
        self.chk_lm_correct.setToolTip("After conversion, repair flagged books with a small local LM (optional mlx-lm backend; absent backend warns and skips)")
        btn_row.addWidget(self.chk_lm_correct)
        # Convert button — styled green; toggles pause/resume while running
        self.btn_convert = HoverButton("▶ Convert",
                                       on_enter=self._convert_hover_enter,
                                       on_leave=self._convert_hover_leave)
        self.btn_convert.setObjectName("convertButton")
        self.btn_convert.setFont(QFont("Sans", 12, QFont.Bold))  # family swapped by _apply_fonts
        self.btn_convert.setStyleSheet("background: #2ea02e; color: white; padding: 8px 22px; border-radius: 6px; border: 1px solid #2ea02e;")
        self.btn_convert.clicked.connect(self._on_convert_clicked)
        btn_row.addWidget(self.btn_convert)
        self.btn_cancel = QPushButton("Cancel")
        self.btn_cancel.setObjectName("cancelButton")
        # Cancel icon matches the settings dialog's standard Cancel button:
        # SP_DialogCancelButton is the themed "dialog-cancel" icon (replaces
        # the earlier ⏹ emoji, 2026-12-31).
        self.btn_cancel.setIcon(self.style().standardIcon(QStyle.SP_DialogCancelButton))
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self._cancel_conversion)
        btn_row.addWidget(self.btn_cancel)
        self.btn_toggle_log = QPushButton("📜 Show Log")
        self.btn_toggle_log.setObjectName("toggleLogButton")
        # Width raised for the icon (both label states keep it).
        self.btn_toggle_log.setFixedWidth(130)
        self.btn_toggle_log.clicked.connect(self._toggle_log)
        btn_row.addWidget(self.btn_toggle_log)
        # Save Log button (roadmap 105): writes the console's current contents
        # to a user-chosen file — long runs produce logs worth keeping (attaching
        # a run log when reporting an issue, debugging a fleet run) without
        # select-by-hand or re-running with output redirected. Complements the
        # automatic per-run log file (save_logs setting).
        self.btn_save_log = QPushButton("💾 Save Log")
        self.btn_save_log.setObjectName("saveLogButton")
        self.btn_save_log.setToolTip("Save the log console contents to a file")
        self.btn_save_log.clicked.connect(self._save_log)
        btn_row.addWidget(self.btn_save_log)
        self.btn_requeue = QPushButton("⚠️ Re-queue Failed")
        self.btn_requeue.setObjectName("requeueButton")
        self.btn_requeue.setEnabled(False)
        self.btn_requeue.clicked.connect(self._requeue_failed)
        btn_row.addWidget(self.btn_requeue)
        # Open Output button (2026-12-31): opens the run's output folder in the
        # system file manager (QDesktopServices — xdg-open on Linux, open on
        # macOS). Themed dir-open icon (same family as the Cancel icon).
        # Enabled once an output folder exists (_update_output_button).
        self.btn_open_output = QPushButton("Open Output")
        self.btn_open_output.setObjectName("openOutputButton")
        self.btn_open_output.setIcon(self.style().standardIcon(QStyle.SP_DirOpenIcon))
        self.btn_open_output.setToolTip("Open the output folder in the file manager")
        self.btn_open_output.setEnabled(False)
        self.btn_open_output.clicked.connect(self._open_output_folder)
        btn_row.addWidget(self.btn_open_output)
        # Repair button (roadmap 84 — the GUI surface for the CLI repair
        # modes): opens the repair options dialog (path picker + mode
        # selector + backup options) and runs the same repair runners
        # through a RepairWorker on the same log console. Disabled while a
        # conversion or a repair is in flight — the single-worker state
        # machine (a repair may touch the tree the converter writes into).
        self.btn_repair = QPushButton("🔧 Repair…")
        self.btn_repair.setObjectName("repairButton")
        self.btn_repair.setToolTip(
            "Repair Markdown or EPUB trees in place — the CLI repair modes "
            "(path picker, backup options, dry run, rebuild)")
        self.btn_repair.clicked.connect(self._open_repair_dialog)
        btn_row.addWidget(self.btn_repair)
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
        # ETA basis tooltip (2026-12-31): the number's provenance is otherwise
        # opaque — the label states where the estimate comes from (eta.py owns
        # the math; this only explains it).
        self.eta_label.setToolTip(
            "Before the first file completes: the hardware-tier default "
            "(~N s/file), refined by this machine's benchmark history when one "
            "exists. During a run: the rolling average of the last 5 completed "
            "files × the files still to process — or, when more than one book "
            "converts at once, the aggregate rate of completed books (books "
            "finish in bursts, so per-file wall times over-estimate the tail).")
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
        # Right-click context menu (roadmap 105): the standard menu plus a
        # Copy-all action — one click puts the whole log on the clipboard
        # (attaching it to an issue report) without select-by-hand.
        self.log_view.setContextMenuPolicy(Qt.CustomContextMenu)
        self.log_view.customContextMenuRequested.connect(self._log_context_menu)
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

        # Keyboard shortcuts (2026-12-31): Ctrl+Return mirrors the Convert
        # button (start / pause / resume); Escape cancels while a run is in
        # flight (no-op when idle). Window-scoped — modal dialogs keep their
        # own key handling. (Explicit connect rather than the activated=
        # keyword: the PySide6 stubs do not accept it.)
        ctrl_return = QShortcut(QKeySequence("Ctrl+Return"), self)
        ctrl_return.activated.connect(self._on_convert_clicked)
        escape_key = QShortcut(QKeySequence(Qt.Key_Escape), self)
        escape_key.activated.connect(self._escape_cancel)

        # Window geometry persistence (2026-12-31): the window's size and
        # position survive restarts via QSettings — UI state, deliberately NOT
        # a settings.yml key (the product config stays untouched). closeEvent
        # saves it; a missing/invalid saved value leaves the default geometry.
        # The queued PDF paths persist the same way (roadmap 106) — see
        # _restore_queue/_persist_queue below.
        self._ui_settings = QSettings("pdfs-to-epub", "gui")
        saved_geometry = self._ui_settings.value("geometry")
        if saved_geometry:
            self.restoreGeometry(bytes(saved_geometry))
        self._restore_queue()

        # Open Output button state: enabled when an output folder exists (the
        # settings key pointing at an existing folder, before any run)
        self._update_output_button()

    def showEvent(self, event) -> None:
        """Re-assert the console fonts after Qt's style polish (2026-12-31).

        Under the app-wide theme QSS, showing a window that is not the first
        in the process resets the settings.yml editor's font to the platform
        monospace alias (observed on both offscreen and xcb); re-applying the
        configured mono family here keeps both consoles correct in every
        window. Single-window runs (the normal case) are unaffected — the
        re-apply sets the same values _apply_fonts already applied.
        """
        super().showEvent(event)
        mono = resolve_font(self.settings.get("font_mono"), default_mono())
        self.yaml_editor.setFont(QFont(mono, 9))
        self.log_view.setFont(QFont(mono, 9))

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
        self._annotate_page_counts()

    def _annotate_page_counts(self) -> None:
        """Append cached page counts to queue entries when known (display only).

        The item-70 progress cache (.progress.json) records page counts per
        PDF; entries whose count is cached gain " · N pp" so large libraries
        can be triaged at a glance (2026-12-31). The lookup is the single
        owner — ``progress.page_count_for_path`` (roadmap 144: this used to
        re-implement it and read the raw file, so roadmap 127's shape change
        needed a separate GUI-side fix). The owner never raises into the UI —
        a missing or malformed cache simply leaves the entry unannotated.
        """
        from pdfs_to_epub.progress import page_count_for_path
        for i in range(self.file_list.count()):
            item = self.file_list.item(i)
            if " pp" in item.text():
                continue  # already annotated (re-adds are idempotent)
            path = Path(self._item_path(item))
            count = page_count_for_path(path.parent / "output", path)
            if count is not None:
                item.setText(f"{item.text()} · {count} pp")

    def _queue_item(self, pdf: Path) -> QListWidgetItem:
        """Build a configured queue-list item for a PDF (2026-12-31).

        Single owner of the queue-item shape so every fill path (drag & drop,
        Add PDFs, Add Folder, inbox scan) renders identically: display is the
        file name + human-readable size, the full path travels in the tooltip
        and item data (Qt.UserRole) so path-keyed lookups never depend on the
        display text, and the foreground is the muted queue colour. An
        unreadable size (race with deletion) degrades to the bare name.
        """
        try:
            size_text = f" — {_format_size(pdf.stat().st_size)}"
        except OSError:
            size_text = ""
        item = QListWidgetItem(f"{pdf.name}{size_text}")
        item.setToolTip(str(pdf))
        item.setData(Qt.UserRole, str(pdf))
        item.setForeground(QColor(theme_colors(self.theme)["muted"]))
        return item

    def _add_pdf(self, pdf: Path) -> None:
        # Add a PDF to the list (deduplicated)
        pdf = pdf.resolve()
        if pdf in self.pdfs:
            return  # dedup — same PDF never appears twice in the queue
        self.pdfs.append(pdf)
        self.file_list.addItem(self._queue_item(pdf))
        self._refresh_convert_button()
        self._persist_queue()

    def _persist_queue(self) -> None:
        """Persist the queued PDF paths to QSettings (roadmap 106).

        Called after every queue mutation (add/remove/clear/re-queue) and
        from closeEvent, which then syncs. The queue is UI state — it lives
        beside the window geometry, not in settings.yml. A write failure is
        non-fatal: the queue simply won't survive the restart.
        """
        try:
            self._ui_settings.setValue("queue", [str(p) for p in self.pdfs])
        except Exception:
            pass

    def _restore_queue(self) -> None:
        """Restore the persisted queue from QSettings (roadmap 106).

        Re-adds the saved paths through _add_pdf (existing dedup + item
        rendering). Paths that no longer exist on disk are dropped — a
        missing file cannot convert — and the drop is logged. Restore policy:
        every launch restores (the queue is the user's working set, not a
        per-run artifact); clearing is the user's explicit action.
        """
        saved = self._ui_settings.value("queue")
        if not saved:
            return
        restored = 0
        dropped = 0
        for entry in saved:
            path = Path(str(entry))
            if not path.is_file():
                dropped += 1
                continue
            if path in self.pdfs:
                continue
            self._add_pdf(path)
            restored += 1
        if restored:
            self._log(f"Restored {restored} queued file(s) from the last session.")
        if dropped:
            self._log(f"Dropped {dropped} queued file(s) that no longer exist.")

    def _add_files(self) -> None:
        """Pick one or more PDFs via the file dialog and add them."""
        files, _ = QFileDialog.getOpenFileNames(self, "Select PDFs", "", "PDF files (*.pdf)")
        for f in files:
            self._add_pdf(Path(f))
        self._annotate_page_counts()

    def _add_folder(self) -> None:
        """Pick a folder and add every PDF inside it (recursive)."""
        folder = QFileDialog.getExistingDirectory(self, "Select folder containing PDFs")
        if folder:
            from pdfs_to_epub.pipeline import find_pdfs
            for pdf in find_pdfs(Path(folder)):
                self._add_pdf(pdf)
            self._annotate_page_counts()

    def _item_path(self, item: QListWidgetItem) -> str:
        """The queue entry's PDF path — the internal key every lookup reads.

        The display text (name + size) changed in 2026-12-31, so the path now
        travels in item data (Qt.UserRole); the text is the fallback for any
        item constructed without the data (defensive — all producers set it).
        """
        data = item.data(Qt.UserRole)
        return str(data) if data else item.text()

    def _remove_selected(self) -> None:
        selected = self.file_list.selectedItems()
        if not selected:
            return
        # Confirm destructive removal (2026-12-31) — an in-session removal is
        # not undoable, so it confirms first (the queue persists across
        # restarts via QSettings, roadmap 106, but not within the session).
        answer = QMessageBox.question(
            self, "Remove files",
            f"Remove {len(selected)} selected file(s) from the list?")
        if answer != QMessageBox.StandardButton.Yes:
            return
        selected_paths = {Path(self._item_path(item)).resolve() for item in selected}
        # Remove from pdfs list (keep order)
        self.pdfs = [p for p in self.pdfs if p.resolve() not in selected_paths]
        # Remove from the list widget (takeItem removes without deleting)
        for item in selected:
            self.file_list.takeItem(self.file_list.row(item))
        self.status.showMessage(f"Removed {len(selected_paths)} file(s)")
        self._refresh_convert_button()
        self._persist_queue()

    def _clear_list(self) -> None:
        """Clear the PDF list and reset progress/status."""
        # Confirm destructive clear (2026-12-31) — an in-session clear is not
        # undoable, so it confirms first (the queue persists across restarts
        # via QSettings, roadmap 106, but the cleared state is what persists).
        # An empty list needs no confirmation.
        if self.pdfs:
            answer = QMessageBox.question(
                self, "Clear list",
                f"Clear {len(self.pdfs)} file(s) from the list?")
            if answer != QMessageBox.StandardButton.Yes:
                return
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
        # Inbox mode (roadmap 40): the emptied queue is reflected in the status line
        if self.inbox_folder is not None:
            self._update_inbox_status()
        self._refresh_convert_button()
        self._persist_queue()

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
        view and the settings.yml editor), preserving size/weight/italic.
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
        # The settings.yml editor stays mono too — YAML is read column-aligned
        self.yaml_editor.setFont(QFont(mono, 9))
        for w in self.findChildren(QWidget):
            # Log view and the YAML editor keep mono; everything else takes
            # the sans family, preserving size/weight/italic
            if w is self.log_view or w is self.yaml_editor:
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
        if self._repair_worker is not None and self._repair_worker.isRunning():
            # A repair is in flight (roadmap 84) — Convert stays disabled; the
            # single-worker state machine outlives queue edits mid-repair.
            return
        self.btn_convert.setText("▶ Convert")
        self.btn_convert.setEnabled(bool(self.pdfs))
        # Pre-run ETA refresh (roadmap 39): every file-list change routes
        # through here; the early return above keeps it idle-only, so the
        # in-run rolling-average ETA (_update_eta) is never clobbered.
        self._update_pre_run_eta()

    def _pre_run_seconds_per_file(self) -> float:
        """Per-file seconds for the pre-run estimate: this machine's benchmark
        history when available, hardware-tier default otherwise (roadmap 39).

        Best-effort — any failure (no repo, unreadable history, probe error)
        falls through to the tier default; never raises into the UI.
        """
        try:
            import socket

            from pdfs_to_epub.benchlog import load_rows, resolve_history_path
            rows = load_rows(resolve_history_path())
            avg = history_seconds_per_file(rows, machine=socket.gethostname())
            if avg:
                return avg
        except Exception:
            pass  # history unavailable — the tier default below covers it
        return tier_seconds_per_file()

    def _update_pre_run_eta(self) -> None:
        """Pre-run ETA (roadmap 39): estimated total time for the queued files.

        Shown next to Convert while idle — the machine's own benchmark history
        when available, the hardware-tier default otherwise. No history is
        not an error, and this never blocks conversion (best-effort).
        """
        if not self.pdfs:
            self.eta_label.setText("ETA: —")
            return
        seconds = pre_run_seconds(len(self.pdfs), self._pre_run_seconds_per_file())
        self.eta_label.setText(
            f"ETA: {format_eta(seconds)} (estimate)" if seconds is not None else "ETA: —"
        )

    # ── Settings ──

    def _check_calibre(self) -> None:
        """Warn at startup when calibre is enabled but the target is unusable.

        Early validation (roadmap 110): the push is fire-and-forget at
        completion, so an unusable target (calibredb missing from PATH, library
        folder missing) would otherwise surface only after a long conversion,
        when every push fails. Warn-only — the run starts regardless.
        """
        if not self.settings.get("calibre"):
            return
        from pdfs_to_epub.calibre import calibre_available
        if not calibre_available():
            self._log("WARNING: calibre is enabled but the target is unusable — "
                      "calibredb not found in PATH, or the library folder is "
                      "missing. EPUB pushes will warn at completion.")

    def _open_settings(self) -> None:
        """Open the settings dialog and persist changes on OK.

        Roadmap 139: during a repair run the conversion `jobs` key is
        inert — repair mode keeps its own knob (the Repair dialog's
        Parallel workers, and Markdown repair stays serial under any
        value), so the spinbox disables and its tooltip names the
        repair-mode knob instead of inviting a change that does nothing.
        """
        dlg = SettingsDialog(self.settings, self)
        if self._repair_worker is not None and self._repair_worker.isRunning():
            dlg.jobs.setEnabled(False)
            dlg.jobs.setToolTip(
                "Inert during a repair run — repair mode keeps its own knob "
                "(the Repair dialog's Parallel workers); this key governs "
                "conversion only.")
        if dlg.exec() == QDialog.Accepted:
            # Only applied on OK — values replace the current settings dict
            self.settings.update(dlg.values())
            self._apply_fonts()
            save_settings(self.settings)
            self._log(f"Settings updated: running_hours={self.settings['running_hours_enabled']} ({self.settings['start_hour']:02d}–{self.settings['stop_hour']:02d}), dpi={self.settings['dpi']}, parallel={self.settings['parallel']}")

    def _show_help(self) -> None:
        """Show the help dialog — a compact About panel plus a short usage summary.

        Slimmed from the old feature wall (2026-12-31): the full feature and
        settings detail lives in docs/user/user-guide.md (one canonical home
        per fact), so the dialog carries the identity block (name + version via
        the canonical version() derivation, project page link, MIT license,
        author) and five usage bullets. Rich text so the project link is
        clickable — QMessageBox opens external links on click.
        """
        dlg = QMessageBox(self)
        dlg.setWindowTitle("Help")
        dlg.setIcon(QMessageBox.Icon.Information)
        dlg.setTextFormat(Qt.RichText)
        dlg.setText(
            f"<b>PDFs → EPUB Converter {version()}</b><br>"
            "Converts scanned PDFs into reflowable EPUBs (OCR + pandoc).<br><br>"
            '<a href="https://github.com/vijinho/pdfs-to-epub/tree/main">Project page</a><br>'
            "License: MIT<br>"
            "Author: Vijay Mahrra — https://github.com/vijinho — vijay@yoyo.org"
            "<br><br>"
            "<b>Quick help</b><br>"
            "• Add PDFs or folders (drag &amp; drop, or the buttons), then press Convert<br>"
            "• Dry run: plan-only pass — nothing is written; LM post-correction repairs "
            "flagged books after conversion<br>"
            "• 🔧 Repair: run the CLI repair modes (Markdown/EPUB) over a folder — "
            "backup options, dry run, rebuild<br>"
            "• EPUBs are saved next to the source PDF (or into an output folder)<br>"
            "• 📥 Inbox: choose a folder, Refresh checks arrivals, Convert drains it<br><br>"
            "Full guide: docs/user/user-guide.md"
        )
        dlg.exec()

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
        self.btn_yaml.setText("✎ Config ✕" if visible else "✎ Config")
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

    # ── Inbox watcher (roadmap 40) ──

    def _toggle_inbox(self) -> None:
        """Show/hide the inbox watcher pane (header button toggle)."""
        visible = not self.inbox_group.isVisible()
        self.inbox_group.setVisible(visible)
        self.btn_inbox.setText("📥 Inbox ✕" if visible else "📥 Inbox")
        # The auto-scan timer only runs while the pane is open (roadmap 107)
        self._update_inbox_timer()

    def _update_inbox_timer(self) -> None:
        """Start/stop the inbox auto-scan timer from the live state (roadmap 107).

        The timer runs only while all three hold: the Auto-scan checkbox is
        checked, the inbox pane is visible, and an inbox folder is set. Any
        change to those (checkbox toggle, pane toggle, folder pick) calls this;
        the tick itself additionally skips while a run/repair is in flight.
        """
        active = (self.chk_inbox_auto.isChecked()
                  and self.inbox_group.isVisible()
                  and self.inbox_folder is not None)
        if active:
            self._inbox_timer.start(INBOX_AUTO_SCAN_SECS * 1000)
        else:
            self._inbox_timer.stop()

    def _auto_scan_tick(self) -> None:
        """One timer-driven inbox scan (roadmap 107).

        Skips while a conversion or repair is in flight — the queue mirrors the
        inbox only between runs, and a mid-flight scan would reshuffle the next
        run's queue without disturbing the current one. The scan reuses
        _scan_inbox, whose apply_inbox_policy carries the size-stability guard
        (partial files are skipped until they settle, then picked up).
        """
        if self.worker is not None and self.worker.isRunning():
            return
        if self._repair_worker is not None and self._repair_worker.isRunning():
            return
        self._scan_inbox()

    def _pick_inbox_folder(self) -> None:
        """Pick the watched inbox folder via the directory dialog and scan it."""
        folder = QFileDialog.getExistingDirectory(self, "Select inbox folder")
        if folder:
            self._set_inbox_folder(Path(folder))

    def _set_inbox_folder(self, folder: Path) -> None:
        """Set the watched inbox folder (validated) and scan its contents."""
        folder = Path(folder)
        if not folder.is_dir():
            QMessageBox.warning(self, "Inbox", f"'{folder}' is not a directory.")
            return
        self.inbox_folder = folder
        self.inbox_folder_label.setText(str(folder))
        self._scan_inbox()
        # The new folder can arm the auto-scan timer if the checkbox is set
        self._update_inbox_timer()

    def _scan_inbox(self) -> None:
        """One-shot inbox scan: apply the item-38 policies and repopulate the queue.

        Drain-aligned (roadmap 40): no resident watcher — every scan (choose or
        Refresh) is a fresh one-shot snapshot of what the inbox holds now;
        Convert then drains whatever the scan queued. The queue mirrors the
        inbox contents (replace — the watched folder is the source of truth):
        the quarantine folder is excluded, partial files are skipped, and
        unchanged re-drops are skipped (all via the shared apply_inbox_policy,
        the same machinery the CLI --inbox mode runs).
        """
        if self.inbox_folder is None:
            self.inbox_status_label.setText("No inbox folder selected")
            return
        if not self.inbox_folder.is_dir():
            self.inbox_status_label.setText(f"Inbox folder gone: {self.inbox_folder}")
            self._log(f"WARNING: inbox folder no longer exists: {self.inbox_folder}")
            return
        from pdfs_to_epub.inbox import apply_inbox_policy
        from pdfs_to_epub.pipeline import find_pdfs
        pdfs = find_pdfs(self.inbox_folder)
        convert, notes = apply_inbox_policy(pdfs, self.inbox_folder)
        # Replace the queue with the inbox snapshot (inbox is the source of truth)
        self.pdfs = [p.resolve() for p in convert]
        self.file_list.clear()
        for p in self.pdfs:
            self.file_list.addItem(self._queue_item(p))
        self._annotate_page_counts()
        self._inbox_notes = notes
        for n in notes:
            self._log(f"  [SKIP] {n['rel']} — {n['note']}")
        self._update_inbox_status()
        self._refresh_convert_button()
        self._log(f"Inbox scan: {len(self.pdfs)} ready, {len(notes)} skipped.")

    def _update_inbox_status(self, force: bool = False) -> None:
        """Refresh the queue-status line and the inbox action buttons.

        force propagates to the action-button refresh (run-end semantics, see
        _refresh_inbox_actions) — callers at run-end pass force=True so the
        buttons enable regardless of the worker thread's reported state.
        """
        if self.inbox_folder is None:
            self.inbox_status_label.setText("No inbox folder selected")
            self._refresh_inbox_actions(force=force)
            return
        ready = len(self.pdfs)
        skipped = len(self._inbox_notes)
        text = f"Queue: {ready} ready"
        if skipped:
            text += f" — {skipped} skipped (partial/unchanged re-drops; Refresh re-checks)"
        self.inbox_status_label.setText(text)
        self._refresh_inbox_actions(force=force)

    def _refresh_inbox_actions(self, force: bool = False) -> None:
        """Enable quarantine/retry only when an inbox folder is set, failures
        exist, and no conversion is in flight.

        force=True only at run-end (the finished signal is already delivered),
        mirroring _refresh_failed_ui — the worker thread can still report
        isRunning() while the UI handles its last signals.
        """
        running = False if force else (self.worker is not None and self.worker.isRunning())
        enabled = (self.inbox_folder is not None and self.failed_list.count() > 0
                   and not running)
        self.btn_inbox_quarantine.setEnabled(enabled)
        self.btn_inbox_retry.setEnabled(enabled)

    def _remove_from_queue(self, path: Path) -> None:
        """Drop a PDF from the queue list (used after quarantine moves it out)."""
        target = Path(path).resolve()
        self.pdfs = [p for p in self.pdfs if p.resolve() != target]
        for i in range(self.file_list.count()):
            item = self.file_list.item(i)
            if Path(self._item_path(item)).resolve() == target:
                self.file_list.takeItem(i)
                break
        self._persist_queue()

    def _quarantine_inbox_failures(self) -> None:
        """Quarantine the failed inbox PDFs (selected, or all when none selected).

        Moves each failed file that still lives under the watched inbox to
        <inbox>/quarantine via the shared item-38 machinery (fingerprint
        record + containment guard), then prunes it from the queue and the
        Failed listing. GUI-side quarantine is a user action (the CLI --inbox
        mode quarantines automatically after the run — docs/dev/design.md).
        """
        if self.inbox_folder is None:
            return
        selected = self.failed_list.selectedItems()
        if not selected:
            # With nothing selected, quarantine everything in the Failed list
            selected = [self.failed_list.item(i) for i in range(self.failed_list.count())]
        if not selected:
            return
        from pdfs_to_epub.inbox import QUARANTINE_DIRNAME, quarantine_pdf
        quarantined = 0
        for item in selected:
            key = item.data(Qt.UserRole)
            path = Path(key)
            reason = item.data(Qt.UserRole + 1) or "OCR failed"
            # Only files still under the watched inbox are quarantineable
            inside = False
            try:
                inside = path.resolve().is_relative_to(self.inbox_folder.resolve())
            except OSError:
                inside = False
            if inside and path.is_file():
                try:
                    quarantine_pdf(path, self.inbox_folder, reason)
                    quarantined += 1
                except (ValueError, OSError) as e:
                    self._log(f"  [WARN] quarantine failed for {path.name}: {e}")
                    continue
            self._remove_from_queue(path)
            self.failed_list.takeItem(self.failed_list.row(item))
        self._update_inbox_status()
        self._refresh_failed_ui(force=True)
        self._refresh_convert_button()
        self._log(f"Quarantined {quarantined} file(s) into {self.inbox_folder / QUARANTINE_DIRNAME}.")

    def _retry_inbox_failures(self) -> None:
        """Retry the failed inbox files: re-queue them and start the drain.

        Reuses the shared re-queue path (selection semantics identical:
        selected, or all when none selected) and then converts immediately —
        a true one-shot retry, drain-aligned (no resident watcher).
        """
        if self.failed_list.count() == 0:
            return
        self._requeue_failed()
        if self.pdfs:
            self._on_convert_clicked()

    # ── Conversion ──

    def _convert_hover_enter(self) -> None:
        """Hover affordance (2026-12-31): while a conversion is running
        (not paused), the Convert button shows "Pause" under the pointer —
        clicking it pauses between files."""
        if self.worker is not None and self.worker.isRunning() \
                and not self.worker.is_paused():
            self.btn_convert.setText("Pause")

    def _convert_hover_leave(self) -> None:
        """Revert the Convert button to its state-correct label when the
        pointer leaves it (hover only ever overrides the running state)."""
        if self.worker is not None and self.worker.isRunning():
            if self.worker.is_paused():
                self.btn_convert.setText("▶ Resume")
            else:
                self.btn_convert.setText("Processing…")
        else:
            self.btn_convert.setText("▶ Convert")

    def _set_cancel_running(self, active: bool) -> None:
        """Cancel button visual state (2026-12-31): red background while a
        run is in flight (conversion or repair — roadmap 104 shares the
        button), and on run end the plain "Cancel" label + theme styling
        (this also reverts the yellow "Stopping…" state set by
        _cancel_conversion). The widget-level stylesheet overrides the app-wide
        QSS and survives a theme switch mid-run."""
        self.btn_cancel.setText("Cancel")
        if active:
            self.btn_cancel.setStyleSheet(
                "background: #d9534f; color: white; border: 1px solid #d9534f;")
        else:
            self.btn_cancel.setStyleSheet("")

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
        if self._repair_worker is not None and self._repair_worker.isRunning():
            # A repair is in flight (roadmap 84) — the single-worker state
            # machine: refuse until it finishes (the button is disabled; guard).
            return

        # Enforce running-hours window — the bounds come from the shared
        # owner (window_hours.settings_bounds, cohesion pass step 11) and
        # the wrap-midnight check from in_window.
        bounds = settings_bounds(self.settings)
        if bounds is not None:
            start, stop = bounds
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

        # Button -> Processing, enable Cancel (red while running), reset bars
        self.btn_convert.setEnabled(True)
        self.btn_convert.setText("Processing…")
        self.btn_cancel.setEnabled(True)
        self._set_cancel_running(True)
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
        self.btn_repair.setEnabled(False)  # a repair would race the worker (roadmap 84)
        # Inbox folder/refresh are disabled too — a mid-run scan would race the worker
        self.btn_inbox_folder.setEnabled(False)
        self.btn_inbox_refresh.setEnabled(False)

        # Reset timing/failed tracking and re-populate Failed from prior progress
        self._durations = []
        # Roadmap 138: capture the run's launch time and jobs bound — the
        # throughput ETA (jobs > 1) measures completed/elapsed from here; the
        # worker reads `jobs` once at dispatch, so this capture must happen
        # before start() and stay fixed for the run.
        self._run_start = time.monotonic()
        self._run_jobs = max(1, int(self.settings.get("jobs", 1)))
        # Roadmap 145: fresh live completion count for this run — the worker's
        # counter starts at zero at dispatch, and completion_tick emissions
        # replace this value during the run (jobs > 1 only).
        self._live_done = 0
        self._total = len(self.pdfs)
        self._queue_out = out
        self._update_output_button()  # the run's output folder now exists — enable Open Output
        self.failed_list.clear()
        self.eta_label.setText("ETA: —")
        self.current_label.setText("No file selected")
        self._repopulate_failed(out)
        # Reset all queue items to muted (fresh run)
        for i in range(self.file_list.count()):
            self._set_item_color(self._item_path(self.file_list.item(i)),
                                 theme_colors(self.theme)["muted"])

        # Create the worker and wire up its signals before start()
        self._generated_markdowns: list[Path] = []
        self._log_file_path = self._compute_log_file_path()
        # context=ctx hands the worker the resolve_context output wholesale —
        # backend/cores come from the context, not a re-derivation (D5, step 12).
        self.worker = ConversionWorker(self.pdfs, out, self.settings, self,
                                       dry_run=self.chk_dry_run.isChecked(),
                                       lm_correct=self.chk_lm_correct.isChecked(),
                                       context=ctx)
        self.worker.log.connect(self._log)
        self.worker.file_started.connect(self._on_file_started)
        self.worker.file_done.connect(self._on_file_done)
        self.worker.file_progress.connect(self._on_file_progress)
        self.worker.failed.connect(self._on_failed)
        self.worker.markdown_created.connect(self._on_markdown_created)
        self.worker.overall_progress.connect(self._on_progress)
        # Roadmap 145/146: the live completion feed — every worker completion
        # (and dispatch-side resume skip) emits its count; the app advances
        # the jobs>1 ETA label and overall bar from it during the run.
        self.worker.completion_tick.connect(self._on_completion_tick)
        self.worker.epub_outcome.connect(self._on_epub_outcome)
        self.worker.finished.connect(self._on_finished)
        self.worker.start()

    # ── Repair surface (roadmap 84 — the GUI counterpart of the CLI
    # repair modes: --fix-markdown / --fix-epub and their modifiers) ──

    def _open_repair_dialog(self) -> None:
        """Open the repair options dialog and run the chosen repair (roadmap 84).

        The path field prefills with the run's output folder when one
        resolves from the queue — the same resolution the Convert button
        uses (the repair target is usually the conversion output) — else it
        starts empty. Transient per the item-42/62 precedent: no settings.yml
        persistence, a fresh dialog with defaults each open. A run in flight
        leaves the button disabled; the guard here is belt and braces.
        """
        if self.worker is not None and self.worker.isRunning():
            return
        if self._repair_worker is not None and self._repair_worker.isRunning():
            return
        default_path = ""
        if self.pdfs:
            try:
                from pdfs_to_epub.pipeline import common_ancestor
                from pdfs_to_epub.settings import resolve_context
                ctx = resolve_context(common_ancestor(self.pdfs), None,
                                      settings=self.settings)
                default_path = str(ctx["output_dir"])
            except Exception:
                default_path = ""  # unresolvable output — the user picks the path
        dlg = RepairDialog(self, default_path=default_path)
        if dlg.exec() == QDialog.Accepted:
            self._start_repair(dlg)

    def _start_repair(self, dlg: RepairDialog) -> None:
        """Launch the repair worker from the dialog's choices (roadmap 84).

        Validates the path (empty or nonexistent → a warning, nothing
        launched — the GUI never guesses a cwd target the way the CLI's
        bare flag does), then runs the selected mode through a
        RepairWorker: the same runner the CLI calls, the worker's log signal
        as the emit seam, so the per-file table and summary stream into the
        GUI log. The log console opens (the table is the feedback) and
        Convert/Repair disable until the pass finishes — the single-worker
        state machine.
        """
        path_text = dlg.path()
        if not path_text:
            QMessageBox.warning(self, "Repair", "Choose a repair path first.")
            return
        target = Path(path_text).expanduser()
        if not target.exists():
            QMessageBox.warning(self, "Repair",
                                f"Repair path does not exist:\n{target}")
            return
        if self.worker is not None and self.worker.isRunning():
            return  # a conversion is in flight — refuse (button disabled; guard)

        self._repair_worker = RepairWorker(
            dlg.mode(), target, backup_ext=dlg.backup_ext(),
            dry_run=dlg.dry_run(), rebuild=dlg.rebuild(),
            jobs=dlg.jobs(), epubcheck=dlg.epubcheck(),
            plain_markdown=dlg.plain_markdown(), parent=self)
        self._repair_worker.log.connect(self._log)
        self._repair_worker.finished.connect(self._on_repair_finished)
        # Progress seam (roadmap 108): the bars track the pass — the
        # per-file label/bar reuse the conversion handler (its queue-item
        # colour/scroll steps no-op for files outside the queue), and the
        # overall bar's maximum is set on the first callback (the repair
        # total is unknown at launch).
        self._repair_worker.file_started.connect(self._on_file_started)
        self._repair_worker.overall_progress.connect(self._on_repair_progress)

        # Button state — the run is in flight (mirrors the conversion launch).
        self.btn_convert.setEnabled(False)
        self.btn_repair.setEnabled(False)
        # Cancel seam (roadmap 104): the repair pass is cancellable between
        # files — the button mirrors the conversion run's state.
        self.btn_cancel.setEnabled(True)
        self._set_cancel_running(True)
        self.status.showMessage("Repairing…")
        self._log(f"Repair pass started — {dlg.mode()} repair of {target}"
                  + (" (dry run)" if dlg.dry_run() else ""))
        if not self.log_view_visible:
            self._toggle_log()  # the per-file table is the feedback
        self._repair_worker.start()

    def _on_repair_progress(self, done: int, total: int) -> None:
        """Update the overall bar during a repair pass (roadmap 108).

        The repair total is unknown at launch, so the bar's maximum is set
        here on the first callback (unlike a conversion run, which sets it
        upfront at launch); the per-file feedback comes through the shared
        _on_file_started handler. The bar keeps its final completed count
        when the pass ends (no reset here — _on_repair_finished resets the
        per-file bar).
        """
        self.overall_bar.setMaximum(total)
        self.overall_bar.setValue(done)

    def _on_repair_finished(self, summary: dict) -> None:
        """Re-enable the run controls and surface the repair verdict (roadmap 84).

        An empty summary is the usage-error case (bad path, wrong file type,
        nothing found — the worker logged the error). A cancelled summary
        (roadmap 104) reports the processed-file counts without a verdict.
        Otherwise the status
        bar carries a compact verdict single-sourced through the CLI's triage
        mapping (repair.exit_code_for — findings versus clean), with the
        reprocessing-queue count when needs-reconversion records were
        queued. The full per-file table is in the log. The per-file bar
        resets (roadmap 108); the overall bar keeps its final count.
        """
        self._repair_worker = None
        self.btn_convert.setEnabled(bool(self.pdfs))
        self.btn_repair.setEnabled(True)
        # The run ended — restore the cancel button (roadmap 104 mirrors
        # the conversion run's _on_finished restoration).
        self.btn_cancel.setEnabled(False)
        self._set_cancel_running(False)
        # Roadmap 108: reset the per-file bar (the repair pass has no
        # intra-file fraction — the overall bar keeps its final count).
        self.current_bar.setValue(0)
        if not summary:
            self.status.showMessage("Repair failed — see the log")
            return
        from pdfs_to_epub.repair import exit_code_for
        if summary.get("cancelled"):
            # A cancelled pass reports what ran (roadmap 104) — the counts
            # cover the processed files only.
            msg = (f"Repair cancelled — {summary.get('files', 0)} file(s) "
                   f"processed, {summary.get('findings_total', 0)} finding(s)")
        else:
            verdict = "clean" if exit_code_for(summary) == 0 else "findings"
            msg = (f"Repair done — {summary.get('files', 0)} file(s), "
                   f"{verdict}, {summary.get('findings_total', 0)} finding(s)")
        queued = summary.get("queued", 0)
        if queued:
            msg += f" — {queued} queued for reprocessing (.reprocess.jsonl)"
        self.status.showMessage(msg)

    def _repopulate_failed(self, out: Path) -> None:
        """Re-populate the Failed list from the prior run's progress file.

        Only PDFs marked failed are re-validated against current deliverables:
        a stale failure record whose Markdown and EPUB now exist and are
        non-empty is not a real failure and is dropped (shared check via
        progress.deliverables_ok — same owner as the CLI resume path). The
        layout matches the worker's placement: preserve_folders comes from
        settings, so a flat-layout run validates the flat paths (B30).
        """
        from pdfs_to_epub.pipeline import common_ancestor
        from pdfs_to_epub.progress import deliverables_ok, load_failures, load_progress
        # Prior run state: failure reasons + per-file statuses (skip non-failed)
        failures = load_failures(out)
        statuses = load_progress(out)
        src_root = common_ancestor([Path(p).resolve() for p in self.pdfs])
        explicit = bool(self.settings.get("output_dir"))
        preserve = bool(self.settings.get("preserve_folders", True))
        for pdf in self.pdfs:
            key = str(pdf.resolve())
            if statuses.get(key) != "failed":
                continue
            try:
                ok = deliverables_ok(Path(pdf).resolve(), src_root, out, preserve, explicit)
            except Exception:
                ok = False  # path resolution failed — treat as still failed
            if ok:
                continue
            self._add_failed_item(key, failures.get(key, "OCR failed"))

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
        """Ask the running worker to stop and log the request (roadmap 104).

        Covers both surfaces: the conversion worker and the repair worker —
        both cancels take effect between files (the current file finishes
        first). The button feedback is shared (_cancel_feedback).
        """
        if self.worker and self.worker.isRunning():
            self.worker.cancel()  # worker checks the flag between files and when waiting on EPUBs
            self._cancel_feedback()
        elif self._repair_worker is not None and self._repair_worker.isRunning():
            self._repair_worker.cancel()  # checked between files (roadmap 104)
            self._cancel_feedback()

    def _cancel_feedback(self) -> None:
        """Shared cancel feedback: log the request + the yellow "Stopping…" state.

        Stopping indication (2026-12-31): Cancel takes effect between
        files, so the button turns yellow "Stopping…" — the current file
        finishes first. _on_finished / _on_repair_finished revert both the
        label and the styling when the run ends.
        """
        self._log("Cancellation requested…")
        self.btn_cancel.setText("Stopping…")
        self.btn_cancel.setStyleSheet(
            "background: #f0ad4e; color: white; border: 1px solid #f0ad4e;")
        self.status.showMessage("Cancelling — the current file finishes first")

    def _escape_cancel(self) -> None:
        """Escape cancels the run — no-op when idle (2026-12-31 shortcut).

        Covers both surfaces (roadmap 104): the conversion and the repair
        worker — _cancel_conversion dispatches on whichever is running.
        """
        if ((self.worker is not None and self.worker.isRunning())
                or (self._repair_worker is not None
                    and self._repair_worker.isRunning())):
            self._cancel_conversion()

    def _update_output_button(self) -> None:
        """Enable the Open Output button when an output folder exists (2026-12-31).

        The folder is the current run's output dir (_queue_out) once a run has
        started, else the settings output_dir key when it points at an existing
        folder — so the button is usable before any run on a configured machine.
        """
        out = self._queue_out
        if not out:
            out_dir = str(self.settings.get("output_dir") or "").strip()
            out = Path(out_dir) if out_dir else None
        enabled = out is not None and Path(out).is_dir()
        self.btn_open_output.setEnabled(enabled)

    def _open_output_folder(self) -> None:
        """Open the output folder in the system file manager."""
        out = self._queue_out
        if out is None or not Path(out).is_dir():
            self.status.showMessage("No output folder yet — it appears after a conversion")
            return
        if QDesktopServices.openUrl(QUrl.fromLocalFile(str(out))):
            self.status.showMessage(f"Opened {out}")
        else:
            self.status.showMessage(f"Could not open {out}")

    def _set_item_color(self, path: str, color: str) -> None:
        """Color a queue-list item by status (muted/active/done/failed)."""
        # The item's path travels in data (display text carries name + size)
        target = Path(path)
        for i in range(self.file_list.count()):
            item = self.file_list.item(i)
            if Path(self._item_path(item)) == target:
                item.setForeground(QColor(color))

    def _update_eta(self, done: int, total: int) -> None:
        """Update the ETA label using the shared eta math (roadmaps 138/145).

        jobs = 1: the rolling average of the last 5 per-file wall times ×
        remaining (unchanged). jobs > 1: books finish in bursts and each
        wall time includes waiting on peer books, so the rolling average
        over-estimates the tail — the ETA comes from aggregate throughput
        (completed / elapsed) instead. Roadmap 145: under parallelism the
        `done` argument is drain-driven and lags reality (the drain fires
        after the join-all), so the live completion feed replaces it — the
        label advances through the run instead of staying at "—" until the
        end. The per-file suffix keeps showing the per-file wall time
        either way.
        """
        if self._run_jobs > 1 and self._run_start is not None:
            # Roadmap 145: the live count is the more advanced truth — the
            # drain-driven `done` (and `_on_file_done`'s durations length)
            # both lag it mid-run, so the max keeps the label monotonic and
            # exact (both counters count the same events; the live one
            # advances first).
            done = max(done, self._live_done)
        remaining = max(0, total - done)  # files still to process
        if self._run_jobs > 1 and self._run_start is not None:
            eta = throughput_eta(done, time.monotonic() - self._run_start, remaining)
        else:
            eta = eta_seconds(self._durations, remaining)
        avg = rolling_avg(self._durations)
        if eta is None:
            # No timing data yet (first file) — keep the placeholder
            self.eta_label.setText("ETA: —")
            return
        suffix = f" (~{avg:.0f}s/file)" if avg else ""
        self.eta_label.setText(f"ETA: {format_eta(eta)}{suffix}")

    def _on_completion_tick(self, live_done: int) -> None:
        """Advance the ETA and overall bar from the live completion count
        (roadmaps 145/146).

        Emitted by the worker at every completion (any outcome) — workers
        under jobs > 1 finish mid-run, so the drain-driven signals would
        otherwise leave the ETA and the overall bar frozen until the end.
        jobs = 1 keeps the drain-driven path untouched (the recorded
        Decision of 145 governs both surfaces). The bar takes the max with
        its current (drain-driven) value so out-of-order or lagging
        emissions never regress it — the same monotonicity contract
        `_update_eta` applies to the count.
        """
        if self._run_jobs > 1:
            self._live_done = live_done
            self.overall_bar.setValue(max(self.overall_bar.value(), live_done))
            self._update_eta(live_done, self._total)

    def _on_file_started(self, path: str, idx: int) -> None:
        """Update the per-file progress label/bar when a file starts."""
        self._active_path = path  # only this file's progress updates the bar
        self.current_label.setText(f"[{idx}] {path}")
        self.current_bar.setValue(0)
        self._set_item_color(path, "#ffd54f")  # active = amber
        # Scroll the queue list to the active entry (2026-12-31) — in long
        # queues the amber item can be off-screen when the run reaches it.
        for i in range(self.file_list.count()):
            item = self.file_list.item(i)
            if Path(self._item_path(item)) == Path(path):
                self.file_list.scrollToItem(item)
                break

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
                item.setData(Qt.UserRole + 1, reason)  # keep the stored reason current
                return
        item = QListWidgetItem(f"{Path(key).name} — {reason}")
        item.setData(Qt.UserRole, key)  # hidden identity for re-queue
        # Reason stored alongside the key so the inbox quarantine action can
        # record it in the fingerprint record (roadmap 40).
        item.setData(Qt.UserRole + 1, reason)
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
        # Inbox action buttons track the same failure state (roadmap 40)
        self._refresh_inbox_actions(force=force)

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
        self._persist_queue()
        self._log(f"Re-queued {len(selected)} failed file(s).")

    def _on_markdown_created(self, md_path: str) -> None:
        """Record a generated Markdown file for later cleanup."""
        # Tracked so _delete_intermediary_markdown can clean up after the run
        self._generated_markdowns.append(Path(md_path))

    def _on_progress(self, done: int, total: int) -> None:
        """Update the overall progress bar and ETA.

        Roadmap 146: under jobs > 1 the overall bar is driven by the live
        completion feed (``_on_completion_tick`` advances it as workers
        finish mid-run), so a drain-driven emission must not regress it
        below the live count — the bar takes the max, mirroring the
        monotonicity ``_update_eta`` applies to the count. jobs = 1 keeps
        the drain-driven path untouched (the recorded Decision of 145
        governs both surfaces).
        """
        if self._run_jobs > 1:
            self.overall_bar.setValue(max(self.overall_bar.value(), done))
        else:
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
        self.btn_repair.setEnabled(True)  # the repair button outlives the run (roadmap 84)
        self.btn_inbox_folder.setEnabled(True)
        self.btn_inbox_refresh.setEnabled(True)
        self._refresh_failed_ui(force=True)
        # Inbox mode (roadmap 40): refresh the queue-status line and the action
        # buttons — failures from the drain become quarantine/retryable here
        # (force=True: the worker is done; its thread may still report running).
        if self.inbox_folder is not None:
            self._update_inbox_status(force=True)
        self.btn_convert.setEnabled(bool(self.pdfs))
        self.btn_cancel.setEnabled(False)
        self._set_cancel_running(False)
        self._update_output_button()  # output folder state may have changed (created during the run)
        cancelled = self.worker is not None and self.worker._cancel.is_set()
        dry = self.worker is not None and getattr(self.worker, "dry_run", False)
        if cancelled:
            self.current_label.setText("Cancelled")
            self.status.showMessage(f"Cancelled — {converted} converted, {skipped} skipped, {failed} failed")
            self._log(f"Cancelled: {converted} converted, {skipped} skipped, {failed} failed")
        elif dry:
            # Dry run (item 42): nothing was converted — label the plan counts.
            self.current_label.setText("Dry run")
            self.eta_label.setText("ETA: —")
            self.status.showMessage(f"Dry run — would convert {converted}, would skip {skipped}")
            self._log(f"Dry run finished — would convert {converted}, would skip {skipped}")
        else:
            self.current_label.setText("Done")
            self.eta_label.setText("ETA: —")
            # Empty run — the worker names the discovery filters that excluded
            # everything (no_work_reason, 2026-12-31); surface it instead of
            # the bare zero counts (the log console is hidden by default).
            reason = getattr(self.worker, "no_work_reason", "") if self.worker else ""
            if converted == 0 and skipped == 0 and failed == 0 and reason:
                self.status.showMessage(f"Done — {reason}")
                self._log(f"Finished: {reason}")
            else:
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
        self.btn_toggle_log.setText("📜 Hide Log" if self.log_view_visible else "📜 Show Log")
        # Compute the height dynamically from the log group's preferred size
        log_h = self.log_group.sizeHint().height()
        if self.log_view_visible:
            self.resize(self.width(), self.height() + log_h + 16)
        else:
            self.resize(self.width(), max(320, self.height() - log_h - 16))

    # ── Logging ──

    def closeEvent(self, event) -> None:
        """Save settings, cancel the workers, then close."""
        # Confirm before killing an in-flight run (2026-12-31) — a stray close
        # must not silently cancel a long conversion. Declining keeps the
        # window (and the run) alive.
        if self.worker is not None and self.worker.isRunning():
            answer = QMessageBox.question(
                self, "Conversion in flight",
                "A conversion is in flight — cancel it and close?\n"
                "The current file finishes first, then the run stops.")
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        # Confirm before closing on an in-flight repair pass (roadmap 84;
        # the cancel seam is roadmap 104) — declining keeps the window and
        # the repair alive.
        rw = self._repair_worker
        if rw is not None and rw.isRunning():
            answer = QMessageBox.question(
                self, "Repair in flight",
                "A repair pass is in flight — cancel it and close?\n"
                "The current file finishes first, then the pass stops.")
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        # Release the per-output-dir run lock if a run was in flight
        rl = getattr(self, "_run_lock", None)
        if rl is not None:
            rl.release()
            self._run_lock = None
        # Persist the window geometry (2026-12-31) and the queued paths
        # (roadmap 106) so the next launch restores the size, position, and
        # the working queue the user left behind
        try:
            self._ui_settings.setValue("geometry", self.saveGeometry())
            self._persist_queue()
            self._ui_settings.sync()
        except Exception:
            pass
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
        if rw is not None and rw.isRunning():
            # Roadmap 104: cancel first — the runner stops between files —
            # then a short grace period, then detach (roadmap 84: never
            # destroy a running QThread).
            rw.cancel()
            rw.wait(2000)
            if rw.isRunning():
                rw.setParent(None)
        # B107: stop the inbox auto-scan timer — a closed window must not
        # keep scanning. Without this the timer outlives the window (close
        # does not stop a parented QTimer): a closed-but-referenced window
        # keeps firing ticks, and under pytest-qt's session QApplication the
        # leaked ticks run during every later test's event processing — each
        # tick's synchronous stability-poll sleep saturated the loop and
        # slowed the whole suite (~35 min vs ~4 min baseline).
        self._inbox_timer.stop()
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

    def _save_log(self) -> None:
        """Write the console contents to a user-chosen file (roadmap 105).

        A timestamped default name avoids clobbering a previous save. A
        cancelled dialog does nothing; a write failure warns in the console
        without disturbing the run (the log stays on screen either way).
        """
        default = f"pdfs-to-epub-log-{datetime.now():%Y%m%d-%H%M%S}.txt"
        path, _ = QFileDialog.getSaveFileName(
            self, "Save log", default, "Text files (*.txt);;All files (*)")
        if not path:
            return  # cancelled — nothing to write
        try:
            Path(path).write_text(self.log_view.toPlainText(), encoding="utf-8")
        except OSError as e:
            self._log(f"WARNING: log save failed: {e}")
            return
        self._log(f"Log saved to {path}")

    def _log_context_menu(self, pos: QPoint) -> None:
        """Show the log console's context menu at the cursor (roadmap 105)."""
        menu = self._build_log_context_menu()
        menu.exec(self.log_view.mapToGlobal(pos))

    def _build_log_context_menu(self) -> QMenu:
        """Build the console's context menu: standard actions plus Copy all.

        Copy all leads the menu (insertAction moves it above the standard
        actions) — one click copies the whole console to the clipboard.
        """
        menu = self.log_view.createStandardContextMenu()
        copy_all = menu.addAction("Copy all")
        menu.insertAction(menu.actions()[0], copy_all)
        copy_all.triggered.connect(self._log_copy_all)
        return menu

    def _log_copy_all(self) -> None:
        """Copy the entire console to the clipboard (roadmap 105)."""
        text = self.log_view.toPlainText()
        QApplication.clipboard().setText(text)
        self._log(f"Log copied to clipboard ({len(text)} characters)")
