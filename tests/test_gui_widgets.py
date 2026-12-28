"""pytest-qt widget tests for the GUI's real widget tree.

These tests drive MainWindow/SettingsDialog through qtbot + QTest instead of
calling methods directly — clicking buttons, toggling checkboxes and finding
widgets by objectName, exactly what a user does. Heavy parts (OCR, pandoc)
are never started here.
"""

import pytest
from helpers import load_gui_module, touch_pdf
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QWidget

pytestmark = pytest.mark.gui


@pytest.fixture
def gui(qtbot):
    """Construct a real MainWindow offscreen, tracked by qtbot."""
    module = load_gui_module()
    win = module.MainWindow()
    qtbot.addWidget(win)
    win.show()
    return module, win


def test_window_constructs_and_idle(gui):
    module, win = gui
    assert win.windowTitle() == "PDFs → EPUB Converter"
    assert win.status.currentMessage() == "Idle"
    assert win.btn_convert.isEnabled() is False or win.btn_convert.text() == "▶ Convert"


def test_object_names_findable(gui):
    module, win = gui
    for name in ("themeButton", "settingsButton", "helpButton", "yamlButton", "dropZone",
                 "addFilesButton", "addFolderButton", "removeButton", "clearButton",
                 "convertButton", "cancelButton", "toggleLogButton", "requeueButton",
                 "fileList", "overallBar", "etaLabel", "currentFileLabel", "currentBar",
                 "failedGroup", "failedList", "logConsole", "statusBar"):
        assert win.findChild(QWidget, name) is not None, name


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


def test_empty_list_conversion_warns(gui, monkeypatch, qtbot):
    module, win = gui
    calls = []
    module.QMessageBox.warning = lambda *a, **k: calls.append(a) or 0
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
