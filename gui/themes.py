"""Theme colors and QSS builder for the GUI."""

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
