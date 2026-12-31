"""pytest-qt widget tests for the GUI's real widget tree.

These tests drive MainWindow/SettingsDialog through qtbot + QTest instead of
calling methods directly — clicking buttons, toggling checkboxes and finding
widgets by objectName, exactly what a user does. Heavy parts (OCR, pandoc)
are never started here.
"""

import sys
import threading

import pytest
from helpers import count_driven_size, load_gui_module, touch_pdf
from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, Qt, Signal
from PySide6.QtGui import QEnterEvent, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QStyle, QWidget

pytestmark = pytest.mark.gui


@pytest.fixture
def gui(qtbot):
    """Construct a real MainWindow offscreen, tracked by qtbot."""
    module = load_gui_module()
    win = module.MainWindow()
    qtbot.addWidget(win)
    win.show()
    return module, win


class FakeRunningWorker(QObject):
    """ConversionWorker stand-in shared by the interaction tests (2026-12-31):
    the nine wired signals plus every attribute/method the UI's hover,
    pause/resume, finish, and close paths read. start() keeps it "running" —
    the finish path is driven explicitly by the test emitting finished, so
    mid-run state stays observable. no_work_reason carries the empty-run
    reason the status bar surfaces ("" = a normal run)."""

    log = Signal(str)
    file_started = Signal(str, int)
    file_done = Signal(str, bool, float, int)
    file_progress = Signal(str, float)
    failed = Signal(str, str)
    markdown_created = Signal(str)
    overall_progress = Signal(int, int)
    epub_outcome = Signal(str, bool)
    finished = Signal(int, int, int)

    def __init__(self, *args, **kwargs):
        super().__init__()
        self._cancel = threading.Event()
        self.dry_run = kwargs.get("dry_run", False)
        self.running = True
        self.paused = False
        self.pause_calls = 0
        self.resume_calls = 0
        self.no_work_reason = ""

    def start(self):
        pass  # stay "running"; the test drives finished explicitly

    def isRunning(self):
        return self.running

    def is_paused(self):
        return self.paused

    def pause(self):
        self.paused = True
        self.pause_calls += 1

    def resume(self):
        self.paused = False
        self.resume_calls += 1

    def cancel(self):
        self._cancel.set()

    def wait(self, ms):
        return True


def test_window_constructs_and_idle(gui):
    module, win = gui
    assert win.windowTitle() == "PDFs → EPUB Converter"
    assert win.status.currentMessage() == "Idle"
    # B61: the old disjunct (text() == "▶ Convert") was always true, so the
    # assertion never failed; the idle-state contract is the disabled button.
    assert win.btn_convert.isEnabled() is False


def test_object_names_findable(gui):
    module, win = gui
    for name in ("themeButton", "settingsButton", "helpButton", "yamlButton", "dropZone",
                 "addFilesButton", "addFolderButton", "removeButton", "clearButton",
                 "convertButton", "cancelButton", "toggleLogButton", "requeueButton",
                 "fileList", "overallBar", "etaLabel", "currentFileLabel", "currentBar",
                 "failedGroup", "failedList", "logConsole", "statusBar",
                 # Inbox watcher pane (roadmap 40)
                 "inboxButton", "inboxGroup", "inboxFolderLabel", "inboxFolderButton",
                 "inboxRefreshButton", "inboxStatus", "inboxQuarantineButton",
                 "inboxRetryButton"):
        assert win.findChild(QWidget, name) is not None, name


def test_help_button_far_right(gui):
    """The Help button is the last (far-right) widget of the header row, labelled "?"."""
    module, win = gui
    assert win.btn_help.text() == "?"
    root = win.centralWidget().layout()
    header = root.itemAt(0).layout()  # the header row is the root layout's first item
    assert header is not None, "root layout's first item is not a layout"
    assert header.itemAt(header.count() - 1).widget() is win.btn_help


def test_help_dialog_about_panel(gui, monkeypatch):
    """The Help dialog is rich text: identity block (version, project link, MIT,
    author) plus a short usage summary — the feature wall moved to the user guide.
    """
    module, win = gui
    captured: dict = {}

    def fake_exec(self):
        """Capture the dialog's properties instead of running the event loop."""
        captured["title"] = self.windowTitle()
        captured["text"] = self.text()
        captured["format"] = self.textFormat()
        return module.QMessageBox.Accepted

    # B51 pattern: monkeypatch, not a bare assignment — a plain assignment
    # mutates the shared PySide6 class and leaks across the session.
    monkeypatch.setattr(module.QMessageBox, "exec", fake_exec)
    win._show_help()
    assert captured["title"] == "Help"
    assert captured["format"] == Qt.RichText
    text = captured["text"]
    for token in ("PDFs → EPUB Converter",
                  "https://github.com/vijinho/pdfs-to-epub/tree/main",
                  "MIT", "Vijay Mahrra", "vijay@yoyo.org",
                  "user-guide.md", "Dry run", "Inbox"):
        assert token in text, f"help dialog is missing {token!r}"


def test_action_button_icons(gui):
    """Action buttons carry leading icons (2026-12-31); the YAML button
    reads "Config". Labels keep their text; the log toggle keeps the icon in
    both of its states."""
    module, win = gui
    assert win.btn_add_files.text() == "📄 Add PDFs…"
    assert win.btn_add_folder.text() == "📁 Add Folder…"
    assert win.btn_remove.text() == "- Remove"
    assert win.btn_clear.text() == "🗑 Clear List"
    assert win.btn_toggle_log.text() == "📜 Show Log"
    assert win.btn_cancel.text() == "Cancel"
    # Cancel carries the themed dialog-cancel icon — the same icon source the
    # settings dialog's standard Cancel button uses (SP_DialogCancelButton; on
    # a real display both resolve to the themed "dialog-cancel" icon). The pin
    # compares rendered content (QImage ==, a deep comparison), not cacheKey:
    # QIcon cache keys are per-instance and differ across separate
    # standardIcon() calls on the offscreen platform, and QPixmap == is
    # identity-based, not content-based.
    std = win.style().standardIcon(QStyle.SP_DialogCancelButton)
    assert not win.btn_cancel.icon().isNull()
    assert win.btn_cancel.icon().pixmap(16, 16).toImage() \
        == std.pixmap(16, 16).toImage()
    assert win.btn_requeue.text() == "⚠️ Re-queue Failed"
    assert win.btn_yaml.text() == "✎ Config"
    # The pane buttons carry the same icon treatment (2026-12-31 icon pass).
    assert win.btn_inbox_folder.text() == "📂 Choose…"
    assert win.btn_inbox_refresh.text() == "🔄 Refresh"
    assert win.btn_inbox_quarantine.text() == "🦠 Quarantine Failed"
    assert win.btn_inbox_retry.text() == "🔁 Retry Failed"
    assert win.btn_yaml_save.text() == "💾 Save"
    assert win.btn_yaml_reload.text() == "🔄 Reload"
    # Both log-toggle states keep the icon (the fixed width covers both).
    win._toggle_log()
    assert win.btn_toggle_log.text() == "📜 Hide Log"
    win._toggle_log()
    assert win.btn_toggle_log.text() == "📜 Show Log"


def test_log_console_autoscroll_and_scrollbar(gui):
    """The log console keeps the automatic scrollbar (2026-12-31 pin):
    content taller than the viewport scrolls, and _log sticks to the
    bottom."""
    module, win = gui
    # Show the pane, then overflow it: the scrollbar appears (AsNeeded) and
    # stays pinned to the newest line.
    QTest.mouseClick(win.btn_toggle_log, Qt.LeftButton)
    for i in range(200):
        win._log(f"line {i}")
    assert win.log_view.verticalScrollBarPolicy() == Qt.ScrollBarAsNeeded
    sb = win.log_view.verticalScrollBar()
    assert sb.maximum() > 0
    assert sb.value() == sb.maximum()


def test_yaml_editor_keeps_mono_font(gui):
    """The settings.yml editor uses the monospace font at construction and
    survives _apply_fonts (2026-12-31) — YAML reads column-aligned."""
    module, win = gui
    # Construction-time font matches the log console's (both "Monospace")
    assert win.yaml_editor.font().family() == win.log_view.font().family()
    # Re-applying fonts: empty settings fall back to the platform defaults,
    # whose sans and mono paths always differ — the editor must stay on the
    # mono family like the log console, not take the sans one
    win.settings["font_sans"] = ""
    win.settings["font_mono"] = ""
    win._apply_fonts()
    assert win.yaml_editor.font().family() == win.log_view.font().family()
    assert win.yaml_editor.font().family() != win.btn_add_files.font().family()


def test_convert_hover_shows_pause_while_running(gui, tmp_path):
    """While a conversion runs, the Convert button reveals "Pause" under the
    pointer and reverts on leave (2026-12-31); clicking it pauses."""
    module, win = gui
    # A queued PDF keeps the Convert button enabled (idle with an empty
    # queue it is disabled, and disabled buttons swallow clicks)
    win._add_paths([touch_pdf(tmp_path / "a.pdf")])

    fw = FakeRunningWorker()
    win.worker = fw

    def hover(event_type):
        """Deliver a real enter/leave event through the app's event
        dispatch. QTest.mouseMove does not synthesize enter/leave on xcb,
        so the events are sent directly (works on every platform)."""
        b = win.btn_convert
        g = b.mapToGlobal(QPoint(5, 5))
        if event_type == "enter":
            QApplication.sendEvent(b, QEnterEvent(QPoint(5, 5), QPoint(5, 5), g))
        else:
            QApplication.sendEvent(b, QMouseEvent(QEvent.Leave, QPointF(5, 5),
                                                  QPointF(g), Qt.LeftButton,
                                                  Qt.LeftButton, Qt.NoModifier))

    # Hover reveals "Pause" while running
    hover("enter")
    assert win.btn_convert.text() == "Pause"
    # Leaving reverts to the running label
    hover("leave")
    assert win.btn_convert.text() == "Processing…"
    # Clicking pauses (the click wins over the hover label)
    QTest.mouseClick(win.btn_convert, Qt.LeftButton)
    assert fw.pause_calls == 1
    assert win.btn_convert.text() == "▶ Resume"
    # Hovering while paused leaves "▶ Resume" alone
    fw.paused = True
    win.btn_convert.setText("▶ Resume")
    hover("enter")
    assert win.btn_convert.text() == "▶ Resume"
    # Idle: hover changes nothing
    win.worker = None
    win.btn_convert.setText("▶ Convert")
    hover("enter")
    assert win.btn_convert.text() == "▶ Convert"


def test_cancel_red_while_running(gui, monkeypatch, tmp_path):
    """The Cancel button carries a red background while a conversion is in
    flight and reverts when the run ends (2026-12-31) — driven through the
    real start/finish paths with a stand-in worker."""
    module, win = gui

    # Patch the module _start_conversion actually resolves in (gui.app —
    # the entry module only re-exports the name)
    monkeypatch.setattr(sys.modules["gui.app"], "ConversionWorker", FakeRunningWorker)
    pdf = touch_pdf(tmp_path / "book.pdf")
    win._add_paths([pdf])
    win.settings["running_hours_enabled"] = False  # hermetic: no hours gate
    assert win.btn_cancel.styleSheet() == ""  # idle: theme QSS only
    win._start_conversion()
    # Running: Cancel enabled and red (start() leaves the worker running;
    # the finish path is driven explicitly below)
    assert win.btn_cancel.isEnabled()
    assert "d9534f" in win.btn_cancel.styleSheet()
    # Drive the finish path: the worker reports completion
    win.worker.finished.emit(1, 0, 0)
    assert not win.btn_cancel.isEnabled()
    assert win.btn_cancel.styleSheet() == ""


def test_cancel_stopping_indication_while_running(gui, monkeypatch, tmp_path):
    """Clicking Cancel mid-run flips the button to a yellow "Stopping…"
    state and the status bar explains that the current file finishes first
    (2026-12-31); the label and theme styling revert at run end."""
    module, win = gui
    # Patch the module _start_conversion actually resolves in (gui.app —
    # the entry module only re-exports the name)
    monkeypatch.setattr(sys.modules["gui.app"], "ConversionWorker", FakeRunningWorker)
    win._add_paths([touch_pdf(tmp_path / "book.pdf")])
    win.settings["running_hours_enabled"] = False  # hermetic: no hours gate
    win._start_conversion()
    # Cancel requested: the worker's cancel flag is set and the button shows
    # the stopping state (Cancel takes effect between files)
    QTest.mouseClick(win.btn_cancel, Qt.LeftButton)
    assert win.worker._cancel.is_set()
    assert win.btn_cancel.text() == "Stopping…"
    assert "f0ad4e" in win.btn_cancel.styleSheet()
    assert win.status.currentMessage() == "Cancelling — the current file finishes first"
    # Run end: the label and the theme styling revert
    win.worker.finished.emit(1, 0, 0)
    assert win.btn_cancel.text() == "Cancel"
    assert win.btn_cancel.styleSheet() == ""


def test_empty_run_reason_surfaces_in_status(gui, monkeypatch, tmp_path):
    """A run that filters everything out names the reason in the status bar
    (2026-12-31): the discovery filters emptied the queue, so the bare zero
    counts would leave the user guessing (the log console is hidden)."""
    module, win = gui
    # Patch the module _start_conversion actually resolves in (gui.app —
    # the entry module only re-exports the name)
    monkeypatch.setattr(sys.modules["gui.app"], "ConversionWorker", FakeRunningWorker)
    win._add_paths([touch_pdf(tmp_path / "a.pdf"), touch_pdf(tmp_path / "b.pdf")])
    win.settings["running_hours_enabled"] = False  # hermetic: no hours gate
    win._start_conversion()
    # The worker reports the empty-run reason (as the discovery filters set it)
    reason = "0 of 2 PDF(s) matched — page-count band (>= 100 pages)"
    win.worker.no_work_reason = reason
    win.worker.finished.emit(0, 0, 0)
    assert win.status.currentMessage() == f"Done — {reason}"


def test_convert_disabled_with_empty_list(gui):
    module, win = gui
    assert win.btn_convert.isEnabled() is False


def test_add_pdf_enables_convert_and_lists(gui, tmp_path):
    module, win = gui
    pdf = touch_pdf(tmp_path / "a.pdf")
    win._add_paths([pdf])
    assert win.file_list.count() == 1
    assert win.btn_convert.isEnabled() is True
    assert "a.pdf" in win.file_list.item(0).text()


def test_clear_list_resets_state(gui, tmp_path):
    module, win = gui
    win._add_paths([touch_pdf(tmp_path / "a.pdf")])
    QTest.mouseClick(win.btn_clear, Qt.LeftButton)
    assert win.file_list.count() == 0
    assert win.status.currentMessage() == "Idle"
    assert win.btn_convert.isEnabled() is False


def test_pre_run_eta_shows_estimate_and_clears(gui, tmp_path, monkeypatch):
    """Pre-run ETA (roadmap 39): estimate next to Convert on file-list change.

    The per-file rate is pinned via the history lookup so the assertion is
    deterministic (2 files × 16 s = ~32s); clearing the queue resets it.
    """
    module, win = gui
    monkeypatch.setattr(win, "_pre_run_seconds_per_file", lambda: 16.0)
    win._add_paths([touch_pdf(tmp_path / "a.pdf"), touch_pdf(tmp_path / "b.pdf")])
    assert win.eta_label.text() == "ETA: ~32s (estimate)"
    QTest.mouseClick(win.btn_clear, Qt.LeftButton)
    assert win.eta_label.text() == "ETA: —"


def test_theme_toggle_flips_icon_and_theme(gui):
    module, win = gui
    before = win.theme
    QTest.mouseClick(win.btn_theme, Qt.LeftButton)
    assert win.theme != before
    # Button label flips with the theme (☀️/🌙 toggle)
    assert ("Light" in win.btn_theme.text()) == (win.theme == "dark")


def test_toggle_log_hides_shows(gui):
    module, win = gui
    assert win.log_group.isVisible() is False
    QTest.mouseClick(win.btn_toggle_log, Qt.LeftButton)
    assert win.log_group.isVisible() is True
    QTest.mouseClick(win.btn_toggle_log, Qt.LeftButton)
    assert win.log_group.isVisible() is False


def test_settings_dialog_toggles_running_hours(gui, qtbot):
    module, win = gui
    dlg = module.SettingsDialog(win.settings, win)
    qtbot.addWidget(dlg)
    dlg.show()
    dlg.running_hours_check.setChecked(True)
    assert dlg.start_hour_combo.isVisible() is True
    dlg.running_hours_check.setChecked(False)
    assert dlg.start_hour_combo.isVisible() is False


def test_settings_dialog_save_logs_row_visibility(gui, qtbot):
    module, win = gui
    dlg = module.SettingsDialog(win.settings, win)
    qtbot.addWidget(dlg)
    dlg.show()
    dlg.save_logs.setChecked(True)
    assert dlg.log_file_edit.isVisible() is True
    dlg.save_logs.setChecked(False)
    assert dlg.log_file_edit.isVisible() is False


def test_settings_dialog_on_complete_roundtrip(gui, qtbot):
    """Item 41: the on-complete script field round-trips through the dialog."""
    module, win = gui
    win.settings["on_complete"] = "/tmp/hook.sh"
    dlg = module.SettingsDialog(win.settings, win)
    qtbot.addWidget(dlg)
    dlg.show()
    assert dlg.on_complete_edit.text() == "/tmp/hook.sh"
    assert dlg.values()["on_complete"] == "/tmp/hook.sh"


def test_settings_defaults_button_refills_form(gui):
    """The Defaults button refills every field from settings.default_settings()
    (2026-12-31) — the CLI's no-file defaults with machine-derived
    parallel/dpi. It only refills the form; OK still applies, Cancel discards."""
    module, win = gui
    from gui.fonts import default_mono, default_sans
    from pdfs_to_epub.settings import default_settings
    # Non-default starting values so the refill is observable
    settings = dict(win.settings)
    settings.update({"min_pages": 2000000, "max_pages": 3000000, "lang": "fr",
                     "keep_markdown": False, "output_dir": "/tmp/out",
                     "max_hours": 0.5, "on_complete": "/tmp/hook.sh"})
    dlg = module.SettingsDialog(settings, win)
    # The button carries the app's action-button icon convention (🔄 = restore)
    assert dlg.btn_defaults.text() == "🔄 Defaults"
    QTest.mouseClick(dlg.btn_defaults, Qt.LeftButton)
    expected = default_settings()
    # Fonts resolve to installed families — DEFAULTS carry "" (= auto-resolve);
    # the form stores the resolved family name
    expected["font_sans"] = default_sans()
    expected["font_mono"] = default_mono()
    actual = dlg.values()
    # Every field the dialog carries matches the defaults (nothing skipped)
    for key, got in actual.items():
        assert got == expected[key], key


def test_dry_run_checkbox_defaults_unchecked(gui, qtbot):
    """Item 42 + roadmap 62: the Dry run and LM post-correction checkboxes
    sit next to Convert and start unchecked.

    Both are transient per-run state — not settings.yml keys (the decision
    record in docs/roadmap.md item 42 explains why).
    """
    module, win = gui
    assert win.chk_dry_run.text() == "Dry run"
    assert win.chk_dry_run.isChecked() is False
    # Roadmap 62: the LM post-correction checkbox sits next to it and starts
    # unchecked — same transient per-run state (not a settings.yml key).
    assert win.chk_lm_correct.text() == "LM post-correction"
    assert win.chk_lm_correct.isChecked() is False


def test_settings_dialog_values_roundtrip(gui, qtbot):
    module, win = gui
    dlg = module.SettingsDialog(win.settings, win)
    qtbot.addWidget(dlg)
    values = dlg.values()
    for key in ("running_hours_enabled", "parallel", "dpi", "ocr_backend", "lang",
                "keep_markdown", "benchmark", "font_sans", "font_mono", "save_logs", "output_dir"):
        assert key in values
    # Item 26: benchmark is opt-in — the checkbox starts unchecked when the
    # settings carry no value (the DEFAULTS do not turn it on).
    assert dlg.benchmark.isChecked() is False


def test_settings_dialog_cap_controls_roundtrip(gui, qtbot):
    """Roadmap 96: the wall-time cap, page band, and file-size cap controls
    round-trip through the dialog — the widgets load the settings values,
    values() writes them back in the CLI's value space, and 0/Off map to
    the disabled settings values (None / 0)."""
    module, win = gui
    win.settings.update({"max_hours": 5.0, "min_pages": 10, "max_pages": 500,
                         "max_size": "auto"})
    dlg = module.SettingsDialog(win.settings, win)
    qtbot.addWidget(dlg)
    dlg.show()
    # Load: the settings values populate the controls.
    assert dlg.max_hours.value() == 5.0
    assert dlg.min_pages.value() == 10
    assert dlg.max_pages.value() == 500
    assert dlg.max_size_mode.currentIndex() == 1  # Auto (hardware)
    # Save: values() carries them back in the CLI's value space.
    values = dlg.values()
    assert values["max_hours"] == 5.0
    assert values["min_pages"] == 10
    assert values["max_pages"] == 500
    assert values["max_size"] == "auto"
    # Off semantics: switching the size mode to Off yields None and disables
    # the MB spinbox; 0 page bounds yield None (the disabled settings values).
    dlg.max_size_mode.setCurrentIndex(0)
    assert dlg.max_size_mb.isEnabled() is False
    assert dlg.values()["max_size"] is None
    dlg.min_pages.setValue(0)
    dlg.max_pages.setValue(0)
    values = dlg.values()
    assert values["min_pages"] is None
    assert values["max_pages"] is None
    # Fixed mode: the MB spinbox value is the ceiling.
    dlg.max_size_mode.setCurrentIndex(2)
    assert dlg.max_size_mb.isEnabled() is True
    dlg.max_size_mb.setValue(2048)
    assert dlg.values()["max_size"] == 2048


def test_settings_dialog_cap_controls_preserve_out_of_range_values(gui, qtbot):
    """B104: valid out-of-range cap values round-trip through the dialog
    unchanged — the spin ranges match the validated settings space (any
    non-negative value, unbounded above; 0 MB = no filter). Before B104 the
    dialog silently clamped on save: max_hours 200 -> 96.0, page bounds over
    1 000 000 -> 1 000 000, and sharpest max_size 0 -> 1, flipping
    no-filter -> skip-everything-over-1MB — violating the settings
    round-trip invariant (load -> save -> load identical)."""
    module, win = gui
    win.settings.update({"max_hours": 200.0, "min_pages": 2000000,
                         "max_pages": 3000000, "max_size": 0})
    dlg = module.SettingsDialog(win.settings, win)
    qtbot.addWidget(dlg)
    dlg.show()
    # Load: the out-of-range values populate the controls unclamped.
    assert dlg.max_hours.value() == 200.0
    assert dlg.min_pages.value() == 2000000
    assert dlg.max_pages.value() == 3000000
    assert dlg.max_size_mode.currentIndex() == 2  # Fixed — 0 is an int cap
    assert dlg.max_size_mb.value() == 0           # 0 = no filter, not clamped to 1
    # Save: values() returns exactly the inputs — the round-trip invariant.
    values = dlg.values()
    assert values["max_hours"] == 200.0
    assert values["min_pages"] == 2000000
    assert values["max_pages"] == 3000000
    assert values["max_size"] == 0


def test_empty_list_conversion_warns(gui, monkeypatch, qtbot):
    module, win = gui
    calls = []
    # B51: monkeypatch, not a bare assignment — the plain assignment mutated
    # the shared PySide6 class and leaked across the session.
    monkeypatch.setattr(module.QMessageBox, "warning",
                        lambda *a, **k: calls.append(a) or 0)
    win._on_convert_clicked()
    assert calls  # warning shown, no crash


def test_repopulate_failed_honours_preserve_folders_setting(gui, tmp_path):
    """B30: the Failed re-population validates against the worker's layout.

    With preserve_folders=False the worker places Markdown flat
    (<out>/<stem>/<stem>.md); a stale failure whose deliverables exist at
    the flat layout must be dropped — the old hardcoded True checked the
    preserved layout and kept it listed. Without the deliverables the
    failure stays listed (both directions pinned).
    """
    import json

    module, win = gui
    pdf = touch_pdf(tmp_path / "src" / "a" / "book.pdf")
    pdf = pdf.resolve()
    out = tmp_path / "out"
    out.mkdir()
    # Flat layout (preserve_folders=False): md under out/<stem>/, epub beside the PDF
    flat_md = out / "book" / "book.md"
    flat_md.parent.mkdir(parents=True)
    flat_md.write_text("# t\n")
    (tmp_path / "src" / "a" / "book.epub").write_bytes(b"x")
    win.pdfs = [pdf]
    win.settings = dict(win.settings, preserve_folders=False, output_dir="")
    (out / ".progress.json").write_text(json.dumps({
        "pdfs": {str(pdf): "failed"},
        "failures": {str(pdf): "OCR failed"},
    }))

    win._repopulate_failed(out)
    # Both deliverables exist at the flat layout → stale failure dropped
    assert win.failed_list.count() == 0

    # Without the deliverables the failure stays listed
    flat_md.unlink()
    (tmp_path / "src" / "a" / "book.epub").unlink()
    win.failed_list.clear()
    win._repopulate_failed(out)
    assert win.failed_list.count() == 1


# ── Inbox watcher pane (roadmap 40) — drain-aligned GUI surface ──

def test_inbox_pane_hidden_by_default_and_toggles(gui):
    """The inbox pane is hidden until the header button toggles it."""
    module, win = gui
    assert win.inbox_group.isVisible() is False
    QTest.mouseClick(win.btn_inbox, Qt.LeftButton)
    assert win.inbox_group.isVisible() is True
    QTest.mouseClick(win.btn_inbox, Qt.LeftButton)
    assert win.inbox_group.isVisible() is False


def test_set_inbox_folder_populates_queue_and_status(gui, tmp_path, monkeypatch):
    """Choosing an inbox folder scans it: the queue mirrors the inbox, the
    quarantine folder is excluded, and the status line reports the counts."""
    import pdfs_to_epub.inbox as inbox_mod
    monkeypatch.setattr(inbox_mod, "_STABILITY_POLL_S", 0.0)  # speed only — verdict is the polled sizes (B68)
    module, win = gui
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    touch_pdf(inbox / "a.pdf")
    touch_pdf(inbox / "b.pdf")
    touch_pdf(inbox / "quarantine" / "q.pdf")  # quarantined name — never re-scanned
    win._set_inbox_folder(inbox)
    assert win.inbox_folder == inbox
    assert win.inbox_folder_label.text() == str(inbox)
    assert win.file_list.count() == 2
    texts = [win.file_list.item(i).text() for i in range(win.file_list.count())]
    assert all("q.pdf" not in t for t in texts)  # quarantine folder excluded
    assert "2 ready" in win.inbox_status_label.text()
    assert win.btn_convert.isEnabled() is True


def test_inbox_scan_skips_partial_files_with_note(gui, tmp_path, monkeypatch):
    """The size-stability guard applies at scan time: a growing file is
    skipped and counted in the status line (Refresh re-checks later).
    Stability is count-driven (B68): the scripted _size sequence marks the
    growing file — no sleep side effect."""
    import pdfs_to_epub.inbox as inbox_mod
    module, win = gui
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    touch_pdf(inbox / "stable.pdf")
    touch_pdf(inbox / "growing.pdf")

    # Count-driven stability (B68): growing.pdf's scripted size changes
    # between the two polls; stable.pdf reads real sizes. Zero spacing for
    # speed — the verdict comes from the sequence, not the timing.
    count_driven_size(monkeypatch, inbox_mod, {(inbox / "growing.pdf"): [7, 8]})
    monkeypatch.setattr(inbox_mod, "_STABILITY_POLL_S", 0.0)
    win._set_inbox_folder(inbox)
    assert win.file_list.count() == 1  # only the stable file queued
    assert "1 skipped" in win.inbox_status_label.text()


def test_pick_inbox_folder_sets_folder_via_dialog(gui, tmp_path, monkeypatch):
    """The Choose… button drives the directory dialog into the same scan path."""
    import pdfs_to_epub.inbox as inbox_mod
    monkeypatch.setattr(inbox_mod, "_STABILITY_POLL_S", 0.0)  # speed only — verdict is the polled sizes (B68)
    module, win = gui
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    touch_pdf(inbox / "a.pdf")
    monkeypatch.setattr(QFileDialog, "getExistingDirectory",
                        staticmethod(lambda *a, **k: str(inbox)))
    QTest.mouseClick(win.btn_inbox_folder, Qt.LeftButton)
    assert win.inbox_folder == inbox
    assert win.inbox_folder_label.text() == str(inbox)
    assert win.file_list.count() == 1


def test_quarantine_failed_moves_files_and_records(gui, tmp_path, monkeypatch):
    """Quarantine Failed moves each failed inbox file to <inbox>/quarantine
    with the fingerprint record, and prunes queue + Failed listing."""
    import pdfs_to_epub.inbox as inbox_mod
    from pdfs_to_epub.inbox import load_record
    monkeypatch.setattr(inbox_mod, "_STABILITY_POLL_S", 0.0)  # speed only — verdict is the polled sizes (B68)
    module, win = gui
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    pdf = touch_pdf(inbox / "broken.pdf")
    win._set_inbox_folder(inbox)
    win._on_failed(str(pdf), "OCR exploded")
    assert win.btn_inbox_quarantine.isEnabled() is True
    QTest.mouseClick(win.btn_inbox_quarantine, Qt.LeftButton)
    assert not pdf.exists()  # moved out of the watched folder
    assert (inbox / "quarantine" / "broken.pdf").is_file()
    rec = load_record(inbox / "quarantine")
    assert rec["broken.pdf"]["reason"] == "OCR exploded"
    assert win.failed_list.count() == 0
    assert win.file_list.count() == 0  # pruned from the queue
    assert win.btn_inbox_quarantine.isEnabled() is False  # no failures remain


def test_retry_failed_requeues_and_starts_drain(gui, tmp_path, monkeypatch):
    """Retry Failed re-queues the failed files and starts the drain immediately
    (one-shot retry — pinned via the conversion entry point)."""
    import pdfs_to_epub.inbox as inbox_mod
    monkeypatch.setattr(inbox_mod, "_STABILITY_POLL_S", 0.0)  # speed only — verdict is the polled sizes (B68)
    module, win = gui
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    pdf = touch_pdf(inbox / "broken.pdf")
    win._set_inbox_folder(inbox)
    win._on_failed(str(pdf), "OCR exploded")
    started = []
    monkeypatch.setattr(win, "_start_conversion", lambda: started.append(True))
    assert win.btn_inbox_retry.isEnabled() is True
    QTest.mouseClick(win.btn_inbox_retry, Qt.LeftButton)
    assert started == [True]  # the drain starts immediately
    assert win.failed_list.count() == 0  # re-queued
    assert win.file_list.count() == 1  # back in the queue


def test_inbox_actions_disabled_without_folder_or_failures(gui, tmp_path, monkeypatch):
    """Quarantine/retry stay disabled until an inbox folder is set AND a
    failure exists (both conditions required)."""
    import pdfs_to_epub.inbox as inbox_mod
    monkeypatch.setattr(inbox_mod, "_STABILITY_POLL_S", 0.0)  # speed only — verdict is the polled sizes (B68)
    module, win = gui
    assert win.btn_inbox_quarantine.isEnabled() is False
    assert win.btn_inbox_retry.isEnabled() is False
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    win._set_inbox_folder(inbox)
    assert win.btn_inbox_quarantine.isEnabled() is False  # folder set, no failures
    pdf = touch_pdf(inbox / "a.pdf")
    win._on_failed(str(pdf), "boom")
    assert win.btn_inbox_quarantine.isEnabled() is True
    assert win.btn_inbox_retry.isEnabled() is True
