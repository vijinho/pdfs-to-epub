"""Shared settings.yaml handling for pdfs-to-epub.

Both the CLI (pdfs-to-epub.sh via `python3 -m pdfs_to_epub.pipeline --settings`) and the
GUI (pdfs-to-epub-gui.py) read/write the same settings.yaml file. This module
is the single source of truth for the default settings dict, validation/normalization,
load/save of the YAML file, and the JSON view the CLI consumes.

Inputs: the settings.yaml file (see _default_settings_file) and optional
CLI/GUI override dicts. Outputs: a validated settings dict (defaults <-
settings.yaml <- overrides) consumed by the CLI (via the JSON view from
cli_settings_json), the GUI, and resolve_context — the single place that
produces the run context (backend, cores, dpi, output dir).

Pipeline position: this module sits at the head of the pipeline, providing
the validated configuration that every later stage (hardware detection,
OCR backend selection, pipeline orchestration, GUI) reads. It is the single
source of truth for:
  - the default settings dict (hardware auto-detection)
  - validation/normalization of loaded values
  - load/save of the YAML file
  - the JSON view the CLI consumes
"""

import logging
from pathlib import Path

import yaml

from .hardware import (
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
        # User-installed settings win over any repo-local file.
        return user_path
    # Dev fallback: repo checkout (only when it looks like a checkout)
    repo_path = Path(__file__).resolve().parent.parent / "settings.yaml"
    if repo_path.exists() and (Path(__file__).resolve().parent.parent / "pyproject.toml").exists():
        # Only treat the repo file as a checkout if pyproject.toml is present,
        # avoiding accidental use of a stray settings.yaml in an unrelated tree.
        return repo_path
    return user_path


class _LazySettingsFile:
    """Resolves SETTINGS_FILE on every access so import order / cwd changes
    don't leave a stale path baked in at import time."""

    def __fspath__(self):
        return str(_default_settings_file())

    def __str__(self):
        return str(_default_settings_file())

    def __repr__(self):
        return f"_LazySettingsFile({str(_default_settings_file())!r})"

    def exists(self):
        return Path(self).exists()

    def read_text(self, **kwargs):
        return Path(self).read_text(**kwargs)

    @property
    def parent(self):
        return Path(self).parent

    def __eq__(self, other):
        try:
            return Path(self) == Path(other)
        except Exception:
            return False

    def __hash__(self):
        return hash(str(_default_settings_file()))


SETTINGS_FILE = _LazySettingsFile()


def _parse_int(v, lo, hi, default):
    """Best-effort int within [lo, hi]; return default for anything else."""
    try:
        n = int(v)
        if lo <= n <= hi:
            # Value is a valid integer in range — accept it.
            return n
    except Exception:
        # Any conversion failure (None, non-numeric, bad type) is non-fatal.
        logger.debug('ignored exception', exc_info=True)
    # Out-of-range or unparseable: fall back to the caller's default.
    return default


def _parse_int_loose(v):
    """Best-effort int with no range check; None on failure."""
    try:
        return int(v)
    except Exception:
        logger.debug('ignored exception', exc_info=True)
        return None


def _parse_bool(v, default):
    """Coerce a setting value to bool; strings parse as truthy/falsy tokens."""
    if isinstance(v, bool):
        return v
    if isinstance(v, str):
        # String settings are mapped via a small token set; anything else is falsy.
        return v.strip().lower() in ("true", "yes", "1", "on")
    return default


def _parse_str(v, default):
    """Coerce a setting value to a stripped string."""
    if isinstance(v, str):
        return v.strip()
    return default


def _parse_lang(v, default):
    """Coerce to a validated BCP-47 tag; invalid values fall back to default."""
    from .validation import clean_lang
    return clean_lang(v, default)


def _parse_backend(v, default):
    """Coerce an OCR backend name; unknown names fall back to the default."""
    # Legacy alias: pre-rename backend name "marker" -> "surya"
    if isinstance(v, str) and v.strip().lower() == "marker":
        v = "surya"
    from .ocr import available_backends
    name = (v or "").strip() if isinstance(v, str) else ""
    if name in available_backends():
        return name
    return default


DEFAULTS = {
    "running_hours_enabled": False,
    "start_hour": 0,
    "stop_hour": 8,
    "parallel": 1,
    "dpi": 96,
    "output_dir": "",
    "save_logs": False,
    "log_file": "",
    "keep_markdown": True,
    "lang": "en",
    "calibre": False,
    "strict_epub": False,
    "preserve_folders": False,
    "ocr_backend": "surya",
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
        **DEFAULTS,
        # Override the static parallel default with a hardware-derived value.
        "parallel": auto_parallel(vram, cores, ram),
    }


def validate_settings(raw) -> dict:
    """Validate a loaded settings dict; fall back to defaults for invalid values."""
    defaults = default_settings()
    if not isinstance(raw, dict):
        # Non-dict input (missing/corrupt YAML) -> full defaults.
        return defaults

    return {
        "running_hours_enabled": _parse_bool(raw.get("running_hours_enabled"), defaults["running_hours_enabled"]),
        "start_hour": _parse_int(raw.get("start_hour"), 0, 23, defaults["start_hour"]),
        "stop_hour": _parse_int(raw.get("stop_hour"), 0, 23, defaults["stop_hour"]),
        "parallel": _parse_int(raw.get("parallel"), 1, 64, defaults["parallel"]),
        "dpi": _parse_int(raw.get("dpi"), 50, 1200, defaults["dpi"]),
        "output_dir": _parse_str(raw.get("output_dir"), ""),
        "save_logs": _parse_bool(raw.get("save_logs"), defaults["save_logs"]),
        "log_file": _parse_str(raw.get("log_file"), ""),
        "keep_markdown": _parse_bool(raw.get("keep_markdown"), True),
        "lang": _parse_lang(raw.get("lang"), "en"),
        "calibre": _parse_bool(raw.get("calibre"), False),
        "strict_epub": _parse_bool(raw.get("strict_epub"), False),
        "preserve_folders": _parse_bool(raw.get("preserve_folders"), False),
        "ocr_backend": _parse_backend(raw.get("ocr_backend"), defaults["ocr_backend"]),
        # Theme is a closed choice — anything outside ("dark", "light") -> "dark".
        "theme": raw.get("theme") if raw.get("theme") in ("dark", "light") else "dark",
        "font_sans": _parse_str(raw.get("font_sans"), ""),
        "font_mono": _parse_str(raw.get("font_mono"), ""),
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
        # Missing file, unreadable file, or corrupt YAML — non-fatal; use defaults.
        logger.debug('ignored exception', exc_info=True)
        pass
    return default_settings()


def save_settings(settings: dict, settings_file=None) -> None:
    """Save settings to the YAML file. Errors are ignored."""
    try:
        path = Path(settings_file) if settings_file else SETTINGS_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            yaml.safe_dump(settings, f, default_flow_style=False)
    except Exception:
        # Persistence is best-effort; failures are logged but never raised.
        logger.debug('ignored exception', exc_info=True)
        pass


def parse_settings(settings_file=None, overrides=None) -> dict:
    """Parsed, validated settings: defaults <- settings.yaml <- CLI/GUI overrides.

    Args:
        settings_file: YAML path (default: ~/.config/pdfs-to-epub/settings.yaml
            or the repo checkout fallback).
        overrides: dict of {key: value} forced on top of the file values.
            None values are skipped; unknown keys are ignored.

    Returns:
        Validated settings dict with every key populated. The ocr_backend key
        is preserved verbatim so get_backend() can raise on an unknown name —
        callers rely on that (CLI maps it to exit code 2).
    """
    settings = load_settings(settings_file)
    if overrides:
        # Drop None values and keys not already in the validated settings.
        merged = {k: v for k, v in overrides.items() if v is not None and k in settings}
        settings = validate_settings({**settings, **merged})
        backend_override = overrides.get("ocr_backend")
        if backend_override is not None:
            # Preserve the raw backend name verbatim (with only alias resolution)
            # so get_backend() can raise on an unknown name for CLI exit-code mapping.
            from .ocr import _ALIASES
            settings["ocr_backend"] = _ALIASES.get(str(backend_override).strip().lower(), str(backend_override))
    return settings


def resolve_context(source_dir, output_dir=None, *, settings_file=None,
                    overrides=None, explicit_output=None, settings=None) -> dict:
    """Shared option-resolution facade (D10 + D11).

    Resolves the full run context in one call: hardware defaults, settings,
    OCR backend name/instance, and the validated output directory. Callers
    (CLI, pipeline orchestration, GUI) pass the same arguments and get a
    consistent context back — no per-caller re-resolution.

    Args:
        source_dir: source directory (must exist).
        output_dir: raw output path (None/empty -> settings -> <source>/output).
        settings_file: YAML path (default: user config / repo fallback).
        overrides: CLI/GUI overrides merged onto the loaded settings.
        explicit_output: whether the output folder was explicitly given.
            Defaults to True if raw output is given or settings output_dir is set.
        settings: pre-loaded settings dict — skips re-parsing from disk.

    Returns:
        dict with keys: settings, backend_name, backend, cores, ram_mb, vram_mb,
        gpu_name, model, parallel, dpi, keep_markdown,
        strict_epub, output_dir, explicit_output.

    Raises:
        ValueError: output directory refused by E4 validation (log + exit).
    """
    from .ocr import get_backend, resolve_backend_name
    from .pipeline import hardware_json, resolve_output_dir

    hw = hardware_json()
    cores, ram, vram = hw["cores"], hw["ram_mb"], hw["vram_mb"]
    if settings is not None:
        # Caller supplied pre-loaded settings: merge overrides in place, then
        # re-validate. Backend override is kept verbatim (no alias normalization)
        # so an unknown backend surfaces from get_backend().
        merged = dict(settings)
        if overrides:
            for key, value in overrides.items():
                if value is not None and key in merged:
                    merged[key] = value
        settings = validate_settings(merged)
        backend_override = (overrides or {}).get("ocr_backend")
        if backend_override is not None:
            settings["ocr_backend"] = backend_override
    else:
        # No pre-loaded settings: full parse from disk + overrides.
        settings = parse_settings(settings_file, overrides)

    backend_name = resolve_backend_name(settings)
    backend = get_backend(backend_name)

    raw = str(output_dir).strip() if output_dir is not None else None
    raw = raw or None
    settings_dir = str(settings.get("output_dir") or "").strip()
    if raw is None and settings_dir:
        # CLI output unset: fall back to the output_dir saved in settings.
        raw = settings_dir
    explicit = explicit_output if explicit_output is not None else bool(raw)

    out = resolve_output_dir(raw, Path(source_dir), explicit=explicit)

    return {
        "settings": settings,
        "backend_name": backend_name,
        "backend": backend,
        "cores": cores,
        "ram_mb": ram,
        "vram_mb": vram,
        "gpu_name": hw["gpu_name"],
        "model": hw["model"],
        "parallel": settings["parallel"],
        "dpi": settings["dpi"],
        "keep_markdown": settings["keep_markdown"],
        "strict_epub": settings["strict_epub"],
        "lang": settings.get("lang") or "en",
        "calibre": settings.get("calibre", False),
        "output_dir": out,
        "explicit_output": explicit,
    }


def cli_settings_json(settings_file=None) -> dict:
    """Return the settings keys the CLI uses: parallel, dpi, output_dir. Missing or invalid values are omitted."""
    raw = {}
    try:
        path = Path(settings_file) if settings_file else SETTINGS_FILE
        if path.exists():
            raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except Exception:
        # Unreadable/corrupt file -> empty raw, so CLI falls back to its own defaults.
        logger.debug('ignored exception', exc_info=True)
        raw = {}

    return {
        "parallel": _parse_int_loose(raw.get("parallel")),
        "dpi": _parse_int_loose(raw.get("dpi")),
        "running_hours_enabled": _parse_bool(raw.get("running_hours_enabled"), False),
        "start_hour": _parse_int_loose(raw.get("start_hour")),
        "stop_hour": _parse_int_loose(raw.get("stop_hour")),
        "output_dir": str(raw.get("output_dir") or "").strip(),
        "ocr_backend": str(raw.get("ocr_backend") or "").strip() or "surya",
        # Boolean from bool or string token; default true when unset.
        "keep_markdown": raw.get("keep_markdown", True) if isinstance(raw.get("keep_markdown"), bool) else (str(raw.get("keep_markdown", "true")).strip().lower() not in ("false", "no", "0", "off")),
    }
