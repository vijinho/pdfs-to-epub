"""DroppableFrame and _FileListWidget."""

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QListWidget, QWidget

from .themes import theme_colors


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
