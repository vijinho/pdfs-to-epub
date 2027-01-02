"""pytest-qt widget tests for the GUI's real widget tree.

These tests drive MainWindow/SettingsDialog through qtbot + QTest instead of
calling methods directly — clicking buttons, toggling checkboxes and finding
widgets by objectName, exactly what a user does. Heavy parts (OCR, pandoc)
are never started here.

Offscreen platform: pinned process-wide at tests/conftest.py module level
(canonical home — roadmap 111). conftest is imported before every test
module, before any fixture runs, so this file inherits the pin without
carrying its own copy.
"""

import sys
import threading
import time

import pytest
from helpers import count_driven_size, load_gui_module, touch_pdf
from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QSettings, Qt, Signal
from PySide6.QtGui import QCloseEvent, QEnterEvent, QKeySequence, QMouseEvent, QShortcut
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QMessageBox, QStyle, QWidget

pytestmark = pytest.mark.gui


@pytest.fixture(autouse=True)
def auto_confirm_dialogs(monkeypatch):
    """Auto-answer modal question dialogs so the suite never blocks offscreen.

    The 2026-12-31 confirmation features (close-mid-run, Clear List, Remove)
    raise a blocking ``QMessageBox.question``. pytest-qt closes every tracked
    window at test end, so a window whose worker is still "running" would hit
    the close confirmation and block the suite offscreen forever. This fixture
    makes ``question`` return Yes immediately; tests that need a specific
    answer or to observe the prompt re-patch the same attribute in their own
    body, which takes precedence (applied later, undone later).
    """
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *a, **k: QMessageBox.StandardButton.Yes)


@pytest.fixture(autouse=True)
def isolate_ui_settings(monkeypatch, tmp_path):
    """Isolate the persisted GUI state (geometry + queue) between tests.

    QSettings caches per org/app for the process lifetime, and the queue now
    persists across launches (roadmap 106) — a window constructed in one test
    would otherwise see the previous test's queue (an "empty list" test would
    find restored entries). Point XDG_CONFIG_HOME at a per-test tmp dir and
    reset the queue key so every window starts clean. Tests that set their own
    XDG_CONFIG_HOME (or stub save_settings) apply theirs later and win.
    """
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    settings = QSettings("pdfs-to-epub", "gui")
    settings.setValue("queue", [])
    settings.sync()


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
    the ten wired signals plus every attribute/method the UI's hover,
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
    completion_tick = Signal(int)  # roadmap 145: the live completion feed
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
                 "convertButton", "cancelButton", "toggleLogButton", "saveLogButton", "requeueButton",
                 "openOutputButton", "repairButton",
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
                  "user-guide.md", "Dry run", "Inbox", "Repair"):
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
    # Open Output (2026-12-31) carries the themed dir-open icon — same themed
    # icon family as the Cancel button (no emoji label icon).
    assert win.btn_open_output.text() == "Open Output"
    assert not win.btn_open_output.icon().isNull()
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


def test_clear_and_remove_confirmations(gui, monkeypatch, tmp_path):
    """Clear List and Remove confirm before acting (2026-12-31): declining
    keeps the queue, accepting proceeds — the queue is not persisted, so the
    confirm is the only recovery path for an accidental destructive action."""
    module, win = gui
    answer = {"value": module.QMessageBox.StandardButton.Yes}
    prompts = []

    def fake_question(parent, title, text, *a, **k):
        """Test helper: record the prompt and return the scripted answer."""
        prompts.append(title)
        return answer["value"]

    monkeypatch.setattr(module.QMessageBox, "question", fake_question)
    win._add_paths([touch_pdf(tmp_path / "a.pdf"), touch_pdf(tmp_path / "b.pdf")])

    # Decline the clear — the list survives
    answer["value"] = module.QMessageBox.StandardButton.No
    QTest.mouseClick(win.btn_clear, Qt.LeftButton)
    assert win.file_list.count() == 2
    assert prompts[-1] == "Clear list"

    # Accept it — the list empties
    answer["value"] = module.QMessageBox.StandardButton.Yes
    QTest.mouseClick(win.btn_clear, Qt.LeftButton)
    assert win.file_list.count() == 0

    # Remove: decline keeps, accept removes
    win._add_paths([touch_pdf(tmp_path / "c.pdf"), touch_pdf(tmp_path / "d.pdf")])
    win.file_list.item(0).setSelected(True)
    answer["value"] = module.QMessageBox.StandardButton.No
    QTest.mouseClick(win.btn_remove, Qt.LeftButton)
    assert win.file_list.count() == 2
    win.file_list.item(0).setSelected(True)
    answer["value"] = module.QMessageBox.StandardButton.Yes
    QTest.mouseClick(win.btn_remove, Qt.LeftButton)
    assert win.file_list.count() == 1


def test_close_confirm_midrun(gui, monkeypatch, tmp_path):
    """Closing mid-run confirms before cancelling (2026-12-31): declining
    keeps the window and the run alive; accepting proceeds."""
    module, win = gui
    monkeypatch.setattr(sys.modules["gui.app"], "ConversionWorker", FakeRunningWorker)
    win._add_paths([touch_pdf(tmp_path / "a.pdf")])
    win.settings["running_hours_enabled"] = False  # hermetic: no hours gate
    win._start_conversion()
    answer = {"value": module.QMessageBox.StandardButton.No}
    monkeypatch.setattr(module.QMessageBox, "question",
                        lambda *a, **k: answer["value"])

    # Decline — the close event is ignored; the worker keeps running
    ev = QCloseEvent()
    win.closeEvent(ev)
    assert not ev.isAccepted()
    assert win.worker.isRunning()

    # Accept — the close event proceeds and the worker is cancelled
    answer["value"] = module.QMessageBox.StandardButton.Yes
    ev = QCloseEvent()
    win.closeEvent(ev)
    assert ev.isAccepted()
    assert win.worker._cancel.is_set()


def test_file_list_scroll_to_active(gui, tmp_path):
    """The queue list scrolls to the active file when a run reaches it
    (2026-12-31) — the amber item stays visible in long queues."""
    module, win = gui
    win._add_paths([touch_pdf(tmp_path / f"f{i:02d}.pdf") for i in range(20)])
    win.file_list.scrollToTop()
    win._on_file_started(str((tmp_path / "f15.pdf").resolve()), 16)
    sb = win.file_list.verticalScrollBar()
    assert sb.value() > 0  # scrolled down to the active entry


def test_list_entry_shows_size_and_path_data(gui, tmp_path):
    """Queue entries display the file name + human-readable size, with the
    full path in the tooltip and item data (2026-12-31) — the display text
    is free to change; the path stays the internal key every lookup reads."""
    module, win = gui
    pdf = touch_pdf(tmp_path / "book.pdf")
    win._add_paths([pdf])
    item = win.file_list.item(0)
    assert item.text().startswith("book.pdf — ")
    assert item.toolTip() == str(pdf)
    assert item.data(Qt.UserRole) == str(pdf)
    # The size rendering matches the shared display owner
    from gui.app import _format_size
    assert _format_size(pdf.stat().st_size) in item.text()


def test_page_count_annotation(gui, tmp_path):
    """Entries whose page count is cached in the progress file gain " · N pp"
    (2026-12-31, display-only; a missing/malformed cache leaves the entry
    unannotated and never raises into the UI). Roadmap 127: both the legacy
    int entry and the {"pages", "size", "mtime"} dict annotate; an entry
    without a usable count stays unannotated."""
    module, win = gui
    pdf = touch_pdf(tmp_path / "book.pdf")
    pdf2 = touch_pdf(tmp_path / "book2.pdf")
    pdf3 = touch_pdf(tmp_path / "book3.pdf")
    out = tmp_path / "output"
    out.mkdir()
    from pdfs_to_epub.json_utils import save_json
    save_json(out / ".progress.json", {"page_counts": {
        str(pdf): 42,                                        # legacy int
        str(pdf2): {"pages": 7, "size": 1, "mtime": 2},      # roadmap 127 dict
        str(pdf3): {"size": 1, "mtime": 2},                  # no pages — malformed
    }})
    win._add_paths([pdf, pdf2, pdf3])
    assert " · 42 pp" in win.file_list.item(0).text()
    assert " · 7 pp" in win.file_list.item(1).text()
    assert "pp" not in win.file_list.item(2).text()          # malformed — unannotated


def test_open_output_button(gui, tmp_path, monkeypatch):
    """The Open Output button opens the run's output folder via
    QDesktopServices (2026-12-31): disabled until an output folder exists,
    then enabled and opening it."""
    module, win = gui
    assert win.btn_open_output.isEnabled() is False  # nothing configured yet
    opened = []
    app_mod = sys.modules["gui.app"]
    monkeypatch.setattr(app_mod.QDesktopServices, "openUrl",
                        lambda url: (opened.append(url.toLocalFile()), True)[1])
    monkeypatch.setattr(app_mod, "ConversionWorker", FakeRunningWorker)
    win._add_paths([touch_pdf(tmp_path / "a.pdf")])
    win.settings["running_hours_enabled"] = False  # hermetic: no hours gate
    win._start_conversion()
    assert win.btn_open_output.isEnabled() is True  # the run created the output folder
    QTest.mouseClick(win.btn_open_output, Qt.LeftButton)
    assert opened == [str(tmp_path / "output")]
    if win.worker:
        win.worker.cancel()
        win.worker.wait(3000)


def test_keyboard_shortcuts(gui, monkeypatch, tmp_path):
    """Ctrl+Return mirrors the Convert button (start/pause/resume) and
    Escape cancels (2026-12-31) — both wired as window-scoped shortcuts."""
    module, win = gui
    # The shortcuts exist with the pinned key sequences
    keys = {s.key() for s in win.findChildren(QShortcut)}
    assert QKeySequence("Ctrl+Return") in keys
    assert QKeySequence(Qt.Key_Escape) in keys

    monkeypatch.setattr(sys.modules["gui.app"], "ConversionWorker", FakeRunningWorker)
    win._add_paths([touch_pdf(tmp_path / "a.pdf")])
    win.settings["running_hours_enabled"] = False  # hermetic: no hours gate

    # Window-scoped shortcuts only receive key events when the window has
    # focus; xcb drops QTest.keyClick otherwise (offscreen delivers anyway).
    # Grab focus once so the delivery below is faithful on every platform.
    win.activateWindow()
    win.setFocus()
    QApplication.processEvents()

    # Ctrl+Return starts the run
    QTest.keyClick(win, Qt.Key_Return, Qt.ControlModifier)
    assert win.worker is not None and win.worker.isRunning()
    # Ctrl+Return pauses
    QTest.keyClick(win, Qt.Key_Return, Qt.ControlModifier)
    assert win.worker.is_paused()
    # Ctrl+Return resumes
    QTest.keyClick(win, Qt.Key_Return, Qt.ControlModifier)
    assert not win.worker.is_paused()
    # Escape cancels
    QTest.keyClick(win, Qt.Key_Escape)
    assert win.worker._cancel.is_set()


def test_eta_tooltip_explains_the_basis(gui):
    """The ETA label's tooltip explains where the estimate comes from
    (2026-12-31) — the number's provenance is visible on hover. Roadmap 138:
    the parallel clause (aggregate rate under jobs > 1) is part of the
    explanation."""
    module, win = gui
    tip = win.eta_label.toolTip()
    assert "benchmark history" in tip
    assert "rolling average" in tip
    assert "aggregate rate" in tip


def test_eta_throughput_under_parallel_jobs(gui):
    """Roadmap 138: under jobs > 1 the overall ETA comes from aggregate
    throughput (completed / elapsed), not the per-file rolling average —
    two 100-s books done in 100 s with 4 remaining → ~3.3 min (200 s); the
    rolling average would say ~6.7 min (400 s). The per-file suffix keeps
    showing the wall time either way."""
    module, win = gui
    win.settings["jobs"] = 2
    win._run_jobs = 2
    win._run_start = time.monotonic() - 100.0
    win._durations = [100.0, 100.0]
    win._total = 6
    win._update_eta(2, 6)
    text = win.eta_label.text()
    assert "3.3 min" in text
    assert "~100s/file" in text  # the per-file suffix is unchanged


def test_eta_serial_path_unchanged_under_jobs_one(gui):
    """Roadmap 138: jobs = 1 keeps the rolling-average path — the elapsed
    capture is not consulted (a deliberately stale _run_start is ignored):
    2×100 s with 4 remaining → ~6.7 min (400 s)."""
    module, win = gui
    win.settings["jobs"] = 1
    win._run_jobs = 1
    win._run_start = time.monotonic() - 999.0  # stale — must not be used
    win._durations = [100.0, 100.0]
    win._total = 6
    win._update_eta(2, 6)
    assert "6.7 min" in win.eta_label.text()


def test_launch_captures_run_start_and_jobs(gui, monkeypatch, tmp_path):
    """Roadmap 138: the run's launch time and jobs bound are captured at
    launch — the throughput ETA measures completed/elapsed from there, and
    a mid-run settings change does not re-base the run (the worker reads
    jobs once at dispatch)."""
    module, win = gui
    monkeypatch.setattr(sys.modules["gui.app"], "ConversionWorker", FakeRunningWorker)
    win._add_paths([touch_pdf(tmp_path / "book.pdf")])
    win.settings["running_hours_enabled"] = False  # hermetic: no hours gate
    win.settings["jobs"] = 3
    win._start_conversion()
    assert win._run_jobs == 3
    assert win._run_start is not None
    win.settings["jobs"] = 8  # mid-run change must not re-base
    assert win._run_jobs == 3
    win.worker.finished.emit(1, 0, 0)


def test_eta_live_completion_feed_under_parallel_jobs(gui):
    """Roadmap 145: under jobs > 1 the ETA label advances from the live
    completion count — a tick's live count (3 done) must win over the
    lagging drain-driven argument (1 done): 3 done in 100 s with 3
    remaining → ~1.7 min (100 s); the lagging value would say ~8.3 min
    (500 s). The max keeps the label monotonic when both feed it."""
    module, win = gui
    win._run_jobs = 2
    win._run_start = time.monotonic() - 100.0
    win._durations = [100.0, 100.0, 100.0]
    win._total = 6
    win._live_done = 3                # the live feed — three workers done
    win._update_eta(1, 6)             # drain-driven done=1 lags behind
    text = win.eta_label.text()
    assert "1.7 min" in text          # 3 × 100 / 3 = 100 s — the live count won
    assert "~100s/file" in text       # the per-file suffix is unchanged


def test_eta_jobs_one_ignores_live_feed(gui):
    """Roadmap 145 (jobs=1 pin): the live feed is not consulted under
    jobs = 1 — a populated _live_done does not change the rolling-average
    path (the recorded Decision: jobs=1 behaviour unchanged). 2×100 s with
    4 remaining → ~6.7 min (400 s) regardless."""
    module, win = gui
    win._run_jobs = 1
    win._run_start = time.monotonic() - 100.0
    win._durations = [100.0, 100.0]
    win._total = 6
    win._live_done = 5                # a populated feed must not touch the serial path
    win._update_eta(2, 6)
    assert "6.7 min" in win.eta_label.text()


def test_completion_tick_handler_updates_eta(gui):
    """Roadmap 145: the completion-tick handler stores the live count and
    refreshes the ETA under jobs > 1 (the label leaves the placeholder);
    under jobs = 1 it does nothing — neither the stored count nor the
    label change (the drain-driven path is untouched)."""
    module, win = gui
    win._run_jobs = 2
    win._run_start = time.monotonic() - 100.0
    win._durations = [100.0, 100.0, 100.0]
    win._total = 6
    win.overall_bar.setMaximum(6)
    win.overall_bar.setValue(0)
    win._on_completion_tick(3)
    assert win._live_done == 3
    assert win.eta_label.text() != "ETA: —"   # the label advanced live
    assert win.overall_bar.value() == 3       # the bar advanced live (roadmap 146)

    win._run_jobs = 1
    win._live_done = 0
    win.eta_label.setText("ETA: —")
    win.overall_bar.setValue(0)
    win._on_completion_tick(4)
    assert win._live_done == 0                # jobs=1: not stored
    assert win.eta_label.text() == "ETA: —"   # jobs=1: label untouched
    assert win.overall_bar.value() == 0       # jobs=1: bar untouched


def test_completion_tick_bar_never_regresses(gui):
    """Roadmap 146: the bar takes the max with its current (drain-driven)
    value — a lagging or out-of-order tick emission never regresses it (the
    same monotonicity contract `_update_eta` applies to the count)."""
    module, win = gui
    win._run_jobs = 2
    win._run_start = time.monotonic() - 100.0
    win._durations = [100.0, 100.0, 100.0, 100.0, 100.0]
    win._total = 6
    win.overall_bar.setMaximum(6)
    win.overall_bar.setValue(5)      # the drain-driven bar is ahead
    win._on_completion_tick(3)       # a lagging live emission
    assert win.overall_bar.value() == 5   # no regression


def test_on_progress_does_not_regress_live_bar(gui):
    """Roadmap 146: under jobs > 1 the drain-driven overall_progress must
    not regress the bar below the live-feed count — the bar takes the max,
    mirroring the monotonicity `_update_eta` applies to the count. Under
    jobs = 1 the drain-driven path sets the bar directly (untouched)."""
    module, win = gui
    win._run_jobs = 2
    win._run_start = time.monotonic() - 100.0
    win._durations = [100.0, 100.0, 100.0]
    win._total = 6
    win.overall_bar.setMaximum(6)
    win.overall_bar.setValue(5)      # the live feed drove the bar to 5
    win._on_progress(2, 6)           # a lagging drain emission
    assert win.overall_bar.value() == 5   # no regression

    win._run_jobs = 1
    win.overall_bar.setValue(5)
    win._on_progress(2, 6)
    assert win.overall_bar.value() == 2   # jobs=1: drain-driven, direct set


def test_window_geometry_persists(qtbot, monkeypatch, tmp_path):
    """The window size/position survives restarts via QSettings (2026-12-31)
    — UI state, not a settings.yml key. Hermetic: XDG_CONFIG_HOME points at
    a tmp dir and the settings save is stubbed, so nothing real is touched."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    module = load_gui_module()
    monkeypatch.setattr(sys.modules["gui.app"], "save_settings", lambda s: None)

    win1 = module.MainWindow()
    qtbot.addWidget(win1)
    win1.resize(800, 600)
    win1.move(123, 45)
    win1.closeEvent(QCloseEvent())  # saves the geometry

    # The geometry value is persisted in QSettings — the wiring this feature adds
    from PySide6.QtCore import QSettings
    assert QSettings("pdfs-to-epub", "gui").value("geometry")

    win2 = module.MainWindow()
    qtbot.addWidget(win2)
    # Size and position survive the restart. The offscreen platform drops the
    # x coordinate during restoreGeometry (observed); xcb preserves all four —
    # so x is pinned loosely across platforms (123 = preserved, 0 = dropped).
    assert win2.width() == 800
    assert win2.height() == 600
    assert win2.y() == 45
    assert win2.x() in (123, 0)


def test_queue_persists_across_restart(qtbot, monkeypatch, tmp_path):
    """The queued PDF paths survive restarts via QSettings (roadmap 106) —
    every mutation persists, closeEvent syncs, and the next launch restores
    through the existing dedup. Hermetic: XDG_CONFIG_HOME points at a tmp
    dir and the settings save is stubbed, so nothing real is touched."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    module = load_gui_module()
    monkeypatch.setattr(sys.modules["gui.app"], "save_settings", lambda s: None)

    src = tmp_path / "src"
    a = touch_pdf(src / "a.pdf")
    b = touch_pdf(src / "b.pdf")

    win1 = module.MainWindow()
    qtbot.addWidget(win1)
    win1._add_pdf(a)
    win1._add_pdf(b)
    win1._add_pdf(a)                      # dedup — still two entries
    assert len(win1.pdfs) == 2
    win1.closeEvent(QCloseEvent())        # persists the queue

    win2 = module.MainWindow()
    qtbot.addWidget(win2)
    assert sorted(str(p) for p in win2.pdfs) == \
        sorted([str(a.resolve()), str(b.resolve())])
    assert win2.file_list.count() == 2


def test_queue_restore_drops_missing_files(qtbot, monkeypatch, tmp_path):
    """Restore drops queued paths that no longer exist on disk (roadmap 106)
    — a missing file cannot convert, and the drop is logged."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    module = load_gui_module()
    monkeypatch.setattr(sys.modules["gui.app"], "save_settings", lambda s: None)
    from PySide6.QtCore import QSettings

    src = tmp_path / "src"
    a = touch_pdf(src / "a.pdf")
    gone = src / "gone.pdf"               # never created — dropped at restore
    settings = QSettings("pdfs-to-epub", "gui")
    settings.setValue("queue", [str(a), str(gone)])
    settings.sync()

    win = module.MainWindow()
    qtbot.addWidget(win)
    assert [str(p) for p in win.pdfs] == [str(a.resolve())]
    assert win.file_list.count() == 1


def test_queue_removal_persists_across_restart(qtbot, monkeypatch, tmp_path):
    """A removal persists too — the next launch restores the reduced queue
    (roadmap 106). The auto-confirm fixture answers the Remove prompt Yes."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    module = load_gui_module()
    monkeypatch.setattr(sys.modules["gui.app"], "save_settings", lambda s: None)

    src = tmp_path / "src"
    a = touch_pdf(src / "a.pdf")
    b = touch_pdf(src / "b.pdf")

    win1 = module.MainWindow()
    qtbot.addWidget(win1)
    win1._add_pdf(a)
    win1._add_pdf(b)
    win1.file_list.item(0).setSelected(True)
    win1._remove_selected()               # removes a.pdf (auto-confirm Yes)
    assert len(win1.pdfs) == 1
    win1.closeEvent(QCloseEvent())

    win2 = module.MainWindow()
    qtbot.addWidget(win2)
    assert [str(p) for p in win2.pdfs] == [str(b.resolve())]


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


def test_clear_list_resets_state(gui, tmp_path, monkeypatch):
    module, win = gui
    # Confirm destructive clear (2026-12-31): answer Yes for this test
    monkeypatch.setattr(module.QMessageBox, "question",
                        lambda *a, **k: module.QMessageBox.StandardButton.Yes)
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
    monkeypatch.setattr(module.QMessageBox, "question",
                        lambda *a, **k: module.QMessageBox.StandardButton.Yes)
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


def test_save_log_writes_console_contents(gui, tmp_path, monkeypatch):
    """The Save Log button writes the console's current text to the chosen file."""
    module, win = gui
    win._log("line one")
    win._log("line two")
    target = tmp_path / "exported.txt"
    monkeypatch.setattr(QFileDialog, "getSaveFileName",
                        staticmethod(lambda *a, **k: (str(target), "")))
    before = win.log_view.toPlainText()
    QTest.mouseClick(win.btn_save_log, Qt.LeftButton)
    assert target.read_text(encoding="utf-8") == before
    assert "Log saved to" in win.log_view.toPlainText()


def test_save_log_cancel_writes_nothing(gui, tmp_path, monkeypatch):
    """A cancelled save dialog does nothing and adds no warning."""
    module, win = gui
    win._log("only line")
    monkeypatch.setattr(QFileDialog, "getSaveFileName",
                        staticmethod(lambda *a, **k: ("", "")))
    before = win.log_view.toPlainText()
    QTest.mouseClick(win.btn_save_log, Qt.LeftButton)
    assert list(tmp_path.iterdir()) == []
    assert win.log_view.toPlainText() == before


def test_save_log_failure_warns(gui, tmp_path, monkeypatch):
    """A write failure warns in the console without raising."""
    module, win = gui
    win._log("content")
    # Parent folders absent → write_text raises FileNotFoundError (an OSError).
    bad = tmp_path / "missing" / "nested" / "log.txt"
    monkeypatch.setattr(QFileDialog, "getSaveFileName",
                        staticmethod(lambda *a, **k: (str(bad), "")))
    QTest.mouseClick(win.btn_save_log, Qt.LeftButton)
    assert "WARNING: log save failed" in win.log_view.toPlainText()


def test_log_console_context_menu_offers_copy_all(gui):
    """The console routes right-click to a custom menu leading with Copy all."""
    module, win = gui
    assert win.log_view.contextMenuPolicy() == Qt.CustomContextMenu
    menu = win._build_log_context_menu()
    actions = [a.text() for a in menu.actions()]
    assert "Copy all" in actions
    assert actions[0] == "Copy all"  # leads the standard actions
    menu.deleteLater()


def test_log_copy_all_copies_console_to_clipboard(gui):
    """Copy all puts the whole console on the clipboard and reports it."""
    module, win = gui
    win._log("first")
    win._log("second")
    before = win.log_view.toPlainText()
    win._log_copy_all()
    assert QApplication.clipboard().text() == before
    assert "Log copied to clipboard" in win.log_view.toPlainText()


def test_calibre_startup_warning_when_unusable(gui, monkeypatch):
    """Roadmap 110: an enabled calibre target that is unusable warns."""
    module, win = gui
    import pdfs_to_epub.calibre as calibre_mod
    monkeypatch.setattr(calibre_mod, "calibre_available", lambda library=None: False)
    win.settings["calibre"] = True
    win._check_calibre()
    assert "calibre is enabled but the target is unusable" in win.log_view.toPlainText()


def test_calibre_startup_warning_silent_when_usable_or_off(gui, monkeypatch):
    """No new warning when the target is usable, or when calibre is off.

    The count form survives a pre-existing warning from construction (the
    fixture loads the real settings file, which may already carry calibre: true).
    """
    module, win = gui
    import pdfs_to_epub.calibre as calibre_mod
    monkeypatch.setattr(calibre_mod, "calibre_available", lambda library=None: True)
    before = win.log_view.toPlainText().count("unusable")
    win.settings["calibre"] = True
    win._check_calibre()
    win.settings["calibre"] = False
    win._check_calibre()
    assert win.log_view.toPlainText().count("unusable") == before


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


def test_settings_dialog_jobs_spinbox(gui, qtbot):
    """Roadmap 118: the Parallel books spinbox carries the `jobs` key —
    range 1–64 (the CLI's --jobs bound, PARALLEL_MAX), value from settings,
    and round-trips through values(). A settings dict without the key
    (hermetic callers) falls back to the serial default."""
    module, win = gui
    settings = dict(win.settings)
    settings["jobs"] = 4
    dlg = module.SettingsDialog(settings, win)
    qtbot.addWidget(dlg)
    dlg.show()
    assert dlg.jobs.minimum() == 1
    assert dlg.jobs.maximum() == 64
    assert dlg.jobs.value() == 4               # loaded from settings
    assert dlg.values()["jobs"] == 4           # round-trips through the form
    dlg.jobs.setValue(7)
    assert dlg.values()["jobs"] == 7
    # Hermetic caller without the key — the serial default (DEFAULTS["jobs"]).
    from pdfs_to_epub.settings import DEFAULTS
    bare = {k: v for k, v in win.settings.items() if k != "jobs"}
    dlg2 = module.SettingsDialog(bare, win)
    qtbot.addWidget(dlg2)
    assert dlg2.jobs.value() == DEFAULTS["jobs"] == 1


def test_settings_jobs_spinbox_inert_during_repair(gui, monkeypatch):
    """Roadmap 139: during a repair run the conversion `jobs` spinbox is
    inert — repair mode keeps its own knob (the Repair dialog's Parallel
    workers; Markdown repair stays serial under any value). The spinbox
    disables and the tooltip names the repair-mode knob; idle (and a
    conversion run, which leaves _repair_worker None/finished) keeps it
    live."""
    module, win = gui
    captured: list = []

    def fake_exec(self):
        captured.append(self)
        return QDialog.Rejected  # nothing applied — the test only reads state

    monkeypatch.setattr(module.SettingsDialog, "exec", fake_exec)

    # Idle: the spinbox is live (it governs the next conversion run).
    win._open_settings()
    assert captured[-1].jobs.isEnabled()

    # During a repair run: disabled, and the tooltip names the knob.
    class _RunningRepair:
        def isRunning(self):
            return True

    win._repair_worker = _RunningRepair()
    win._open_settings()
    dlg = captured[-1]
    assert not dlg.jobs.isEnabled()
    assert "Repair dialog" in dlg.jobs.toolTip()
    win._repair_worker = None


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
                "keep_markdown", "benchmark", "calibre", "strict_epub",
                "font_sans", "font_mono", "save_logs", "output_dir"):
        assert key in values
    # Item 26: benchmark is opt-in — the checkbox starts unchecked when the
    # settings carry no value (the DEFAULTS do not turn it on).
    assert dlg.benchmark.isChecked() is False


def test_settings_dialog_calibre_strict_epub_roundtrip(gui, qtbot):
    """Roadmap 109: the calibre and strict_epub checkboxes load the settings
    values and write them back through values() — GUI parity with the CLI's
    --calibre / --strict-epub flags."""
    module, win = gui
    win.settings.update({"calibre": True, "strict_epub": True})
    dlg = module.SettingsDialog(win.settings, win)
    qtbot.addWidget(dlg)
    # Load: the settings values tick the checkboxes.
    assert dlg.calibre.isChecked() is True
    assert dlg.strict_epub.isChecked() is True
    # Save: toggling them off round-trips through values().
    dlg.calibre.setChecked(False)
    dlg.strict_epub.setChecked(False)
    values = dlg.values()
    assert values["calibre"] is False
    assert values["strict_epub"] is False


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


def test_inbox_auto_scan_timer_state(gui, tmp_path, monkeypatch):
    """The auto-scan timer (roadmap 107) runs only while the checkbox is
    checked, the pane is visible, and an inbox folder is set — every state
    change re-gates it."""
    import pdfs_to_epub.inbox as inbox_mod
    monkeypatch.setattr(inbox_mod, "_STABILITY_POLL_S", 0.0)  # speed only
    module, win = gui
    app_mod = sys.modules["gui.app"]
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    touch_pdf(inbox / "a.pdf")

    # Checked but no folder — the timer stays stopped.
    win.chk_inbox_auto.setChecked(True)
    assert win._inbox_timer.isActive() is False

    # Open the pane + pick a folder — the timer arms.
    win._toggle_inbox()
    win._set_inbox_folder(inbox)
    assert win._inbox_timer.isActive() is True
    assert win._inbox_timer.interval() == app_mod.INBOX_AUTO_SCAN_SECS * 1000

    # Hiding the pane stops it; showing again re-arms it.
    win._toggle_inbox()
    assert win._inbox_timer.isActive() is False
    win._toggle_inbox()
    assert win._inbox_timer.isActive() is True

    # Unchecking stops it outright.
    win.chk_inbox_auto.setChecked(False)
    assert win._inbox_timer.isActive() is False


def test_close_stops_inbox_auto_scan_timer(gui, tmp_path, monkeypatch):
    """B107: closing the window stops the inbox auto-scan timer — a closed
    window must not keep scanning. A parented QTimer outlives the window
    close unless closeEvent stops it; the leaked window kept firing ticks
    under pytest-qt's session QApplication during every later test's event
    processing, and each tick's synchronous stability-poll sleep saturated
    the loop — slowing the whole suite (~35 min vs the ~4 min baseline)."""
    import pdfs_to_epub.inbox as inbox_mod
    monkeypatch.setattr(inbox_mod, "_STABILITY_POLL_S", 0.0)  # speed only
    module, win = gui

    inbox = tmp_path / "inbox"
    inbox.mkdir()
    touch_pdf(inbox / "a.pdf")
    win._toggle_inbox()
    win._set_inbox_folder(inbox)
    win.chk_inbox_auto.setChecked(True)
    assert win._inbox_timer.isActive() is True

    win.close()
    assert win._inbox_timer.isActive() is False


def test_inbox_auto_scan_timer_fires(qtbot, gui, tmp_path, monkeypatch):
    """A timer-driven tick rescans the inbox (roadmap 107): an arrival after
    the initial scan shows up in the queue without a manual click."""
    import pdfs_to_epub.inbox as inbox_mod
    monkeypatch.setattr(inbox_mod, "_STABILITY_POLL_S", 0.0)  # speed only
    module, win = gui
    # Short interval so the test waits milliseconds, not seconds.
    monkeypatch.setattr(sys.modules["gui.app"], "INBOX_AUTO_SCAN_SECS", 0.05)

    inbox = tmp_path / "inbox"
    inbox.mkdir()
    touch_pdf(inbox / "a.pdf")
    win._toggle_inbox()
    win._set_inbox_folder(inbox)
    assert win.file_list.count() == 1

    touch_pdf(inbox / "b.pdf")                 # an arrival after the scan
    win.chk_inbox_auto.setChecked(True)        # arms the timer
    qtbot.waitUntil(lambda: win.file_list.count() == 2, timeout=3000)
    assert "2 ready" in win.inbox_status_label.text()


def test_inbox_auto_scan_skips_while_worker_running(gui, tmp_path, monkeypatch):
    """The auto-scan tick skips while a conversion is in flight (roadmap 107)
    — the queue mirrors the inbox only between runs — and resumes when idle."""
    import pdfs_to_epub.inbox as inbox_mod
    monkeypatch.setattr(inbox_mod, "_STABILITY_POLL_S", 0.0)  # speed only
    module, win = gui

    inbox = tmp_path / "inbox"
    inbox.mkdir()
    touch_pdf(inbox / "a.pdf")
    win._set_inbox_folder(inbox)
    assert win.file_list.count() == 1

    touch_pdf(inbox / "b.pdf")
    win.worker = FakeRunningWorker()           # a run is "in flight"
    win._auto_scan_tick()
    assert win.file_list.count() == 1          # the arrival is not picked up
    win.worker = None
    win._auto_scan_tick()
    assert win.file_list.count() == 2          # idle — the scan runs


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


# ── Repair surface (roadmap 84 — the GUI counterpart of the CLI repair modes) ──

def test_repair_dialog_defaults_and_mode_toggle(gui):
    """The repair dialog's defaults and mode selector: Markdown mode
    disables the EPUB-only modifiers (rebuild, skip-epubcheck, jobs) and
    EPUB mode disables the plain-Markdown modifier (roadmap 147 — the CLI's
    --plain-markdown applies with --fix-markdown only); undo disables both
    groups. The backup mapping mirrors the CLI's --backup rule
    (off = None; empty = the shared default; a value = stripped of dots)."""
    module, _win = gui
    dlg = module.RepairDialog(default_path="/tmp/x")
    assert dlg.path() == "/tmp/x"
    assert dlg.mode() == "markdown"
    assert dlg.backup_ext() == "bak"          # checked + empty field -> default
    assert dlg.epubcheck() is True
    assert dlg.jobs() == 1
    assert dlg.dry_run() is False
    assert dlg.plain_markdown() is False      # roadmap 147: default off
    # EPUB-only modifiers disabled in Markdown mode (the CLI ignores them there)
    assert not dlg.chk_rebuild.isEnabled()
    assert not dlg.chk_skip_epubcheck.isEnabled()
    assert not dlg.spn_jobs.isEnabled()
    # The plain-Markdown modifier is enabled in Markdown mode (its mode)
    assert dlg.chk_plain_markdown.isEnabled()
    dlg.cmb_mode.setCurrentIndex(1)
    assert dlg.mode() == "epub"
    assert dlg.chk_rebuild.isEnabled()
    assert dlg.chk_skip_epubcheck.isEnabled()
    assert dlg.spn_jobs.isEnabled()
    assert not dlg.chk_plain_markdown.isEnabled()   # EPUB mode: gated off
    # Undo mode (roadmap 103): restores backups — the EPUB-only modifiers
    # disable like in Markdown mode (undo uses backup_ext + dry_run only),
    # and the plain-Markdown modifier gates off likewise (roadmap 147).
    dlg.cmb_mode.setCurrentIndex(2)
    assert dlg.mode() == "undo"
    assert not dlg.chk_rebuild.isEnabled()
    assert not dlg.chk_skip_epubcheck.isEnabled()
    assert not dlg.spn_jobs.isEnabled()
    assert not dlg.chk_plain_markdown.isEnabled()
    dlg.edt_backup_ext.setText(".orig")
    assert dlg.backup_ext() == "orig"
    dlg.chk_backup.setChecked(False)
    assert dlg.backup_ext() is None
    # The accessor reflects the checkbox state (the app reads it at launch)
    dlg.chk_plain_markdown.setChecked(True)
    assert dlg.plain_markdown() is True


def test_repair_button_opens_dialog_prefilled(gui, monkeypatch, tmp_path):
    """Roadmap 84: the Repair button opens the options dialog; with PDFs
    queued the path field prefills with the resolved output folder (the
    same resolution the Convert button uses), and Run hands the dialog to
    _start_repair."""
    module, win = gui
    started = []
    monkeypatch.setattr(win, "_start_repair", lambda dlg: started.append(dlg))
    monkeypatch.setattr(module.RepairDialog, "exec",
                        lambda self: QDialog.Accepted)
    win._add_paths([touch_pdf(tmp_path / "a.pdf")])
    win._open_repair_dialog()
    assert len(started) == 1
    dlg = started[0]
    assert dlg.path() == str(tmp_path / "output")  # prefilled resolved output
    assert dlg.mode() == "markdown"


def test_start_repair_launches_and_reports(gui, monkeypatch, tmp_path):
    """Roadmap 84: _start_repair launches the repair worker with the
    dialog's choices, disables Convert/Repair, and opens the log console
    (the table is the feedback); the finished verdict re-enables everything
    and the status bar carries the triage verdict single-sourced through
    the CLI's exit_code_for — findings vs clean, plus the queued count. An
    empty summary (usage error) reports failure."""
    module, win = gui
    app_mod = sys.modules["gui.app"]

    class FakeRepairWorker(QObject):
        """RepairWorker stand-in: records the construction choices, stays
        "running"; the test drives finished explicitly. Carries the
        surfaces the app now uses — the progress signals (roadmap 108) and
        cancel() (roadmap 104)."""

        log = Signal(str)
        finished = Signal(dict)
        file_started = Signal(str, int)      # roadmap 108
        overall_progress = Signal(int, int)  # roadmap 108

        def __init__(self, mode, path, **kw):
            super().__init__()
            self.kwargs = (mode, path, kw)
            self.running = True
            self.cancelled = False

        def start(self):
            pass  # stay "running"; the test drives finished

        def isRunning(self):
            return self.running

        def cancel(self):
            self.cancelled = True  # roadmap 104: the cancel seam record

        def wait(self, ms):
            return True  # "stopped" — mirrors FakeRunningWorker's close path

    monkeypatch.setattr(app_mod, "RepairWorker", FakeRepairWorker)
    target = tmp_path / "tree"
    target.mkdir()

    dlg = module.RepairDialog()
    dlg.edt_path.setText(str(target))
    win._start_repair(dlg)
    fw = win._repair_worker
    assert isinstance(fw, FakeRepairWorker)
    mode, path, kw = fw.kwargs
    assert mode == "markdown" and path == target
    assert kw["backup_ext"] == "bak" and kw["dry_run"] is False
    assert kw["plain_markdown"] is False      # roadmap 147: default off threads to the worker
    assert win.status.currentMessage() == "Repairing…"
    assert win.btn_convert.isEnabled() is False
    assert win.btn_repair.isEnabled() is False
    assert win.log_view_visible is True

    fw.running = False
    fw.finished.emit({"files": 2, "findings_total": 3, "queued": 1})
    assert win.btn_repair.isEnabled() is True
    status = win.status.currentMessage()
    assert "findings" in status and "queued" in status

    # usage error: empty summary -> failure verdict, controls re-enabled
    dlg2 = module.RepairDialog()
    dlg2.edt_path.setText(str(target))
    win._start_repair(dlg2)
    fw2 = win._repair_worker
    fw2.running = False
    fw2.finished.emit({})
    assert "failed" in win.status.currentMessage().lower()
    assert win.btn_repair.isEnabled() is True


def test_repair_progress_sets_overall_bar(gui):
    """Roadmap 108: the repair overall bar's maximum is set on the first
    progress callback — the repair total is unknown at launch (unlike a
    conversion run, which sets it upfront)."""
    module, win = gui
    win._on_repair_progress(2, 5)
    assert win.overall_bar.maximum() == 5
    assert win.overall_bar.value() == 2


def test_start_repair_validates_path(gui, monkeypatch):
    """An empty or nonexistent path warns and launches nothing — the GUI
    never guesses a cwd target the way the CLI's bare flag does."""
    module, win = gui
    warned: list = []
    monkeypatch.setattr(module.QMessageBox, "warning",
                        lambda *a: warned.append(a))
    dlg = module.RepairDialog()  # empty path
    win._start_repair(dlg)
    assert len(warned) == 1 and win._repair_worker is None
    dlg.edt_path.setText("/definitely/missing/tree")
    win._start_repair(dlg)
    assert len(warned) == 2 and win._repair_worker is None
