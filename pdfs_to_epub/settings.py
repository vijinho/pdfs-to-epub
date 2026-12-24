"""Shared settings.yaml handling for pdfs-to-epub.

Both the CLI (pdfs-to-epub.sh via `python3 -m pdfs_to_epub.pipeline --settings`) and the
GUI (pdfs-to-epub-gui.py) read/write the same settings.yaml file. This module
is the single source of truth for:
  - the default settings dict (hardware auto-detection)
  - validation/normalization of loaded values
  - load/save of the YAML file
  - the JSON view the CLI consumes
"""

import logging
from pathlib import Path

import yaml

from .hardware import (
    auto_batch_size,
    auto_parallel,
    detect_cpu_cores,
    detect_ram_mb,
    detect_vram_mb,
)

logger = logging.getLogger(__name__)


def _default_settings_file() -> Path:
    """Return the default settings.yaml path.

    Prefers the user config dir (~/.config/pdfs-to-epub/settings.yaml). Falls
    back to the repo checkout's settings.yaml for development.
    """
    user_path = Path.home() / ".config" / "pdfs-to-epub" / "settings.yaml"
    if user_path.exists():
        return user_path
    # Dev fallback: repo checkout (only when it looks like a checkout)
    repo_path = Path(__file__).resolve().parent.parent / "settings.yaml"
    if repo_path.exists() and (Path(__file__).resolve().parent.parent / "pyproject.toml").exists():
        return repo_path
    return user_path

SETTINGS_FILE = _default_settings_file()

DEFAULTS = {
    "running_hours_enabled": False,
    "start_hour": 0,
    "stop_hour": 8,
    "parallel": 1,
    "dpi": 96,
    "detector_batch_size": 1,
    "output_dir": "",
    "save_logs": False,
    "log_file": "",
    "keep_markdown": True,
    "strict_epub": False,
    "theme": "dark",
    "font_sans": "",
    "font_mono": "",
}


def default_settings() -> dict:
    """Build the default settings dict, auto-detecting hardware-based values."""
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
        "keep_markdown": True,
        "strict_epub": False,
        "ocr_backend": "marker",
        "theme": "dark",
        "font_sans": "",
        "font_mono": "",
    }


def validate_settings(raw) -> dict:
    """Validate a loaded settings dict; fall back to defaults for invalid values."""
    defaults = default_settings()
    if not isinstance(raw, dict):
        return defaults

    def _int(v, lo, hi, default):
        try:
            n = int(v)
            if lo <= n <= hi:
                return n
        except Exception:
            logger.debug('ignored exception', exc_info=True)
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

    def _backend(v, default):
        from .ocr import available_backends
        name = (v or "").strip() if isinstance(v, str) else ""
        if name in available_backends():
            return name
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
        "keep_markdown": _bool(raw.get("keep_markdown"), True),
        "strict_epub": _bool(raw.get("strict_epub"), False),
        "ocr_backend": _backend(raw.get("ocr_backend"), defaults["ocr_backend"]),
        "theme": raw.get("theme") if raw.get("theme") in ("dark", "light") else "dark",
        "font_sans": _str(raw.get("font_sans"), ""),
        "font_mono": _str(raw.get("font_mono"), ""),
    }


def load_settings(settings_file=None) -> dict:
    """Load settings from the YAML file. Errors/warnings are ignored; invalid
    values are replaced with defaults."""
    try:
        path = Path(settings_file) if settings_file else SETTINGS_FILE
        if path.exists():
            with open(path, encoding="utf-8") as f:
                raw = yaml.safe_load(f)
            return validate_settings(raw)
    except Exception:
        logger.debug('ignored exception', exc_info=True)
        pass
    return default_settings()


def save_settings(settings: dict, settings_file=None) -> None:
    """Save settings to the YAML file. Errors are ignored."""
    try:
        path = Path(settings_file) if settings_file else SETTINGS_FILE
        with open(path, "w", encoding="utf-8") as f:
            yaml.safe_dump(settings, f, default_flow_style=False)
    except Exception:
        logger.debug('ignored exception', exc_info=True)
        pass


def cli_settings_json(settings_file=None) -> dict:
    """Return the settings keys the CLI uses: parallel, dpi, detector_batch_size,
    output_dir. Missing or invalid values are omitted."""
    raw = {}
    try:
        path = Path(settings_file) if settings_file else SETTINGS_FILE
        if path.exists():
            raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except Exception:
        logger.debug('ignored exception', exc_info=True)
        raw = {}

    def _int(v):
        try:
            return int(v)
        except Exception:
            logger.debug('ignored exception', exc_info=True)
            return None

    def _bool(v, default=False):
        if isinstance(v, bool):
            return v
        if isinstance(v, str):
            return v.strip().lower() in ("true", "yes", "1", "on")
        return default

    return {
        "parallel": _int(raw.get("parallel")),
        "dpi": _int(raw.get("dpi")),
        "detector_batch_size": _int(raw.get("detector_batch_size")),
        "running_hours_enabled": _bool(raw.get("running_hours_enabled"), False),
        "start_hour": _int(raw.get("start_hour")),
        "stop_hour": _int(raw.get("stop_hour")),
        "output_dir": str(raw.get("output_dir") or "").strip(),
        "ocr_backend": str(raw.get("ocr_backend") or "").strip() or "marker",
        "keep_markdown": raw.get("keep_markdown", True) if isinstance(raw.get("keep_markdown"), bool) else (str(raw.get("keep_markdown", "true")).strip().lower() not in ("false", "no", "0", "off")),
    }