"""Bundled OFL fonts: loader, family queries, and resolution helpers."""

from pathlib import Path

from PySide6.QtGui import QFontDatabase

# ─── Bundled fonts (OFL) ──────────────────────────────────────────────────────

FONTS_DIR = Path(__file__).resolve().parents[1] / "assets" / "fonts"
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
            continue  # already registered this session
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
