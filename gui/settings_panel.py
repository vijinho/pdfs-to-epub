"""SettingsDialog: settings form dialog."""

from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from pdfs_to_epub.settings import DEFAULTS, default_settings
from pdfs_to_epub.validation import PARALLEL_MAX  # the CLI's --jobs bound the spinbox enforces

from .fonts import available_families, default_mono, default_sans, resolve_font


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

        # Start hour of the allowed window (00–23, shown as zero-padded text).
        # Missing-key defaults come from the schema (settings.DEFAULTS —
        # single source, cohesion pass step 11).
        self.start_hour_combo = QComboBox()
        self.start_hour_combo.setObjectName("startHourCombo")
        self.start_hour_combo.addItems([f"{h:02d}" for h in range(24)])
        self.start_hour_combo.setCurrentText(
            f"{settings.get('start_hour', DEFAULTS['start_hour']):02d}")
        self.start_hour_combo.setVisible(settings.get("running_hours_enabled", False))
        form.addRow("Start Hour:", self.start_hour_combo)

        # Stop hour of the allowed window (midnight-wrap handled by in_window)
        self.stop_hour_combo = QComboBox()
        self.stop_hour_combo.setObjectName("stopHourCombo")
        self.stop_hour_combo.addItems([f"{h:02d}" for h in range(24)])
        self.stop_hour_combo.setCurrentText(
            f"{settings.get('stop_hour', DEFAULTS['stop_hour']):02d}")
        self.stop_hour_combo.setVisible(settings.get("running_hours_enabled", False))
        form.addRow("Stop Hour:", self.stop_hour_combo)

        # OCR parallel worker count (1–64)
        self.parallel = QSpinBox()
        self.parallel.setObjectName("parallelSpin")
        self.parallel.setRange(1, 64)
        self.parallel.setValue(settings["parallel"])
        form.addRow("Parallel workers:", self.parallel)

        # Roadmap 118: cross-PDF parallelism — how many books the queue
        # converts concurrently (the CLI's --jobs vocabulary). 1 = serial.
        # The bound is PARALLEL_MAX, the same [1, 64] space check_parallel
        # validates the CLI flag into (the repair_dialog.py precedent);
        # .get keeps hermetic callers without the key working.
        self.jobs = QSpinBox()
        self.jobs.setObjectName("jobsSpin")
        self.jobs.setRange(1, PARALLEL_MAX)
        self.jobs.setValue(int(settings.get("jobs", DEFAULTS["jobs"])))
        form.addRow("Parallel books:", self.jobs)

        # Roadmap 96: the per-book wall-time cap (roadmap 89 — the GUI worker's
        # always-on cap, now a settings key). 0 disables the cap (mirrors the
        # CLI's --max-hours 0). B104: the bound matches the validated settings
        # space (any non-negative float, unbounded above — _parse_max_hours)
        # instead of a GUI-side sanity ceiling that silently clamped valid
        # values on save (200 h -> 96 h broke the round-trip invariant); the
        # ceiling is Qt's integer max, so every realistic value round-trips.
        self.max_hours = QDoubleSpinBox()
        self.max_hours.setObjectName("maxHoursSpin")
        self.max_hours.setRange(0.0, 2147483647.0)
        self.max_hours.setSingleStep(0.5)
        self.max_hours.setDecimals(1)
        self.max_hours.setValue(float(settings.get("max_hours", DEFAULTS["max_hours"])))
        form.addRow("Max hours per book:", self.max_hours)

        # Roadmap 96: the page-count band (CLI --min-pages/--max-pages — item
        # 90). 0 = that side off (the settings keys carry None when off);
        # undecidable page counts ride through at run time (never a hard gate).
        # B104: the bound matches the validated space (_parse_page_bound — any
        # int >= 0, unbounded above); Qt's integer max is the ceiling.
        self.min_pages = QSpinBox()
        self.min_pages.setObjectName("minPagesSpin")
        self.min_pages.setRange(0, 2147483647)
        _min_pages = settings.get("min_pages")
        self.min_pages.setValue(_min_pages if isinstance(_min_pages, int) else 0)
        form.addRow("Min pages (0 = off):", self.min_pages)

        self.max_pages = QSpinBox()
        self.max_pages.setObjectName("maxPagesSpin")
        self.max_pages.setRange(0, 2147483647)
        _max_pages = settings.get("max_pages")
        self.max_pages.setValue(_max_pages if isinstance(_max_pages, int) else 0)
        form.addRow("Max pages (0 = off):", self.max_pages)

        # Roadmap 96: the file-size cap (CLI --max-size — item 91). Off /
        # auto (hardware-calibrated) / a fixed whole-MB ceiling — the same
        # value space the CLI validates; the MB spinbox only applies in Fixed.
        # B104: the range starts at 0 (0 = no filter, _parse_max_size — an
        # integer ceiling of any size is valid); the old 1 MB floor clamped
        # max_size: 0 to 1 on save, flipping no-filter -> skip-everything-over-
        # 1MB and breaking the round-trip invariant.
        self.max_size_mode = QComboBox()
        self.max_size_mode.setObjectName("maxSizeModeCombo")
        self.max_size_mode.addItems(["Off", "Auto (hardware)", "Fixed"])
        _max_size = settings.get("max_size")
        if _max_size == "auto":
            self.max_size_mode.setCurrentIndex(1)
        elif isinstance(_max_size, int):
            self.max_size_mode.setCurrentIndex(2)
        self.max_size_mb = QSpinBox()
        self.max_size_mb.setObjectName("maxSizeMbSpin")
        self.max_size_mb.setRange(0, 2147483647)
        if isinstance(_max_size, int):
            self.max_size_mb.setValue(_max_size)
        self.max_size_mb.setEnabled(self.max_size_mode.currentIndex() == 2)
        self.max_size_mode.currentIndexChanged.connect(
            lambda i: self.max_size_mb.setEnabled(i == 2))
        size_row = QHBoxLayout()
        size_row.addWidget(self.max_size_mode)
        size_row.addWidget(self.max_size_mb)
        form.addRow("Skip PDFs larger than:", size_row)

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
        self.dpi.addItems(["50", "64", "96", "128", "150", "192", "200", "300", "400", "500", "600", "1200"])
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

        # Append one benchmark history row when the run finishes (item 26 —
        # mirrors the CLI's --benchmark; opt-in, default off)
        self.benchmark = QCheckBox("Append benchmark history row")
        self.benchmark.setObjectName("benchmarkCheck")
        self.benchmark.setChecked(settings.get("benchmark", False))
        form.addRow("", self.benchmark)

        # Calibre push (roadmap 109 — GUI parity with the CLI's --calibre):
        # when on, finished EPUBs are pushed into the Calibre library at
        # completion (fire-and-forget). Default off, mirroring the settings
        # default.
        self.calibre = QCheckBox("Add EPUBs to the Calibre library")
        self.calibre.setObjectName("calibreCheck")
        self.calibre.setChecked(settings.get("calibre", False))
        form.addRow("", self.calibre)

        # Strict EPUB output (roadmap 109 — GUI parity with the CLI's
        # --strict-epub): build to strict conformance. Default off, mirroring
        # the settings default.
        self.strict_epub = QCheckBox("Strict EPUB output")
        self.strict_epub.setObjectName("strictEpubCheck")
        self.strict_epub.setChecked(settings.get("strict_epub", False))
        form.addRow("", self.strict_epub)

        # Item 41: on-complete hook — a user script path run after each EPUB
        # build completes (empty = disabled; warn-only on failure, never blocks)
        self.on_complete_edit = QLineEdit(settings.get("on_complete", ""))
        self.on_complete_edit.setObjectName("onCompleteEdit")
        self.on_complete_edit.setPlaceholderText("(empty = disabled; e.g. ~/bin/tts-hook.sh)")
        self.btn_on_complete_browse = QPushButton("Browse…")
        self.btn_on_complete_browse.setObjectName("browseOnCompleteButton")
        self.btn_on_complete_browse.clicked.connect(self._browse_on_complete)
        hook_row = QHBoxLayout()
        hook_row.addWidget(self.on_complete_edit)
        hook_row.addWidget(self.btn_on_complete_browse)
        form.addRow("On-complete script:", hook_row)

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
        # Defaults button (2026-12-31): refills every field with the default
        # settings dict (settings.default_settings — the CLI's no-file defaults
        # with machine-derived parallel/dpi). It only fills the form; OK still
        # applies and Cancel still discards. The 🔄 glyph matches the app's
        # action-button icon convention (restore/reload family).
        self.btn_defaults = QPushButton("🔄 Defaults")
        self.btn_defaults.setObjectName("defaultsButton")
        self.btn_defaults.setToolTip(
            "Fill the form with the default settings (machine-derived values for parallel/DPI). "
            "Click OK to apply.")
        self.btn_defaults.clicked.connect(self._apply_defaults)
        btn_row = QHBoxLayout()
        btn_row.addWidget(self.btn_defaults)
        btn_row.addStretch()
        btn_row.addWidget(btns)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addLayout(btn_row)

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

    def _browse_on_complete(self) -> None:
        """Pick the on-complete script via the file dialog and store it."""
        # Picker returns empty string when cancelled — only set on a real selection
        file, _ = QFileDialog.getOpenFileName(
            self, "Select on-complete script", self.on_complete_edit.text().strip() or "",
            "All files (*);;Shell scripts (*.sh)")
        if file:
            self.on_complete_edit.setText(file)

    def _update_font_preview(self) -> None:
        """Update the preview labels to the chosen families."""
        sans = self.font_sans.currentText()
        mono = self.font_mono.currentText()
        # Refresh both preview labels to the chosen families
        self.font_preview_sans.setFont(QFont(sans, 13, QFont.Bold))
        self.font_preview_mono.setFont(QFont(mono, 9))

    def _apply_defaults(self) -> None:
        """Refill every field with the default settings (2026-12-31).

        The values come from settings.default_settings() — the same dict the
        CLI uses with no settings file: the static schema defaults plus the
        machine-derived parallel/dpi. The dialog is only refilled; OK applies
        and Cancel discards as usual. The theme is not part of the dialog
        (header toggle) and is left untouched.
        """
        d = default_settings()
        self.running_hours_check.setChecked(bool(d["running_hours_enabled"]))
        self.start_hour_combo.setCurrentText(f"{d['start_hour']:02d}")
        self.stop_hour_combo.setCurrentText(f"{d['stop_hour']:02d}")
        self.parallel.setValue(int(d["parallel"]))
        self.jobs.setValue(int(d["jobs"]))  # roadmap 118: cross-PDF jobs default (serial)
        self.max_hours.setValue(float(d["max_hours"]))
        # The page band carries None when off; the form shows 0 = off
        _min = d["min_pages"]
        self.min_pages.setValue(int(_min) if isinstance(_min, int) else 0)
        _max = d["max_pages"]
        self.max_pages.setValue(int(_max) if isinstance(_max, int) else 0)
        self.max_size_mode.setCurrentIndex(0)  # Off
        self.max_size_mb.setValue(0)
        idx = self.ocr_backend.findText(str(d["ocr_backend"]))
        if idx >= 0:
            self.ocr_backend.setCurrentIndex(idx)
        self.lang.setText(str(d["lang"]))
        # DPI: the combo carries the common values; an uncommon auto value is
        # appended rather than silently rewritten (same rule as __init__)
        cur_dpi = str(d["dpi"])
        idx = self.dpi.findText(cur_dpi)
        if idx < 0:
            self.dpi.addItem(cur_dpi)
            idx = self.dpi.count() - 1
        self.dpi.setCurrentIndex(idx)
        self.output_edit.setText(str(d["output_dir"]))
        self.save_logs.setChecked(bool(d["save_logs"]))
        self.keep_markdown.setChecked(bool(d["keep_markdown"]))
        self.preserve_folders.setChecked(bool(d["preserve_folders"]))
        self.benchmark.setChecked(bool(d["benchmark"]))
        self.calibre.setChecked(bool(d["calibre"]))
        self.strict_epub.setChecked(bool(d["strict_epub"]))
        self.on_complete_edit.setText(str(d["on_complete"]))
        # Fonts: the default families (bundled first choice, else platform);
        # setCurrentIndex fires the preview refresh via currentTextChanged
        sans = default_sans()
        idx = self.font_sans.findText(sans)
        if idx >= 0:
            self.font_sans.setCurrentIndex(idx)
        mono = default_mono()
        idx = self.font_mono.findText(mono)
        if idx >= 0:
            self.font_mono.setCurrentIndex(idx)
        self.log_file_edit.setText(str(d["log_file"]))

    def values(self) -> dict:
        """Return the current form values as a settings dict.

        Hour/DPI values come from combo text; language defaults to 'en' when blank.
        Roadmap 96: the cap keys follow the CLI's value space — max_hours a
        non-negative float (0 = disabled), the page bounds ints with 0 mapping
        to None (off), and max_size None/"auto"/whole-MB int per the mode combo.
        """
        return {
            "running_hours_enabled": self.running_hours_check.isChecked(),
            "start_hour": int(self.start_hour_combo.currentText()),
            "stop_hour": int(self.stop_hour_combo.currentText()),
            "parallel": self.parallel.value(),
            "jobs": self.jobs.value(),  # roadmap 118: cross-PDF parallelism
            "dpi": int(self.dpi.currentText()),
            "output_dir": self.output_edit.text().strip(),
            "save_logs": self.save_logs.isChecked(),
            "log_file": self.log_file_edit.text().strip(),
            "keep_markdown": self.keep_markdown.isChecked(),
            "preserve_folders": self.preserve_folders.isChecked(),
            "benchmark": self.benchmark.isChecked(),
            "calibre": self.calibre.isChecked(),
            "strict_epub": self.strict_epub.isChecked(),
            "on_complete": self.on_complete_edit.text().strip(),
            "ocr_backend": self.ocr_backend.currentText(),
            "lang": self.lang.text().strip() or "en",
            "font_sans": self.font_sans.currentText(),
            "font_mono": self.font_mono.currentText(),
            "max_hours": float(self.max_hours.value()),
            "min_pages": self.min_pages.value() or None,
            "max_pages": self.max_pages.value() or None,
            "max_size": (None if self.max_size_mode.currentIndex() == 0
                         else "auto" if self.max_size_mode.currentIndex() == 1
                         else self.max_size_mb.value()),
        }
