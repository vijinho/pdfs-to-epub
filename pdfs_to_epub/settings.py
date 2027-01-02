"""Shared settings.yml handling for pdfs-to-epub.

Both the CLI (pdfs-to-epub.sh via `python3 -m pdfs_to_epub.pipeline --settings`) and the
GUI (pdfs-to-epub-gui.py) read/write the same settings.yml file. This module
is the single source of truth for the default settings dict, validation/normalization,
load/save of the YAML file, and the JSON view the CLI consumes.

Inputs: the settings.yml file (see _default_settings_file) and optional
CLI/GUI override dicts. Outputs: a validated settings dict (defaults <-
settings.yml <- overrides) consumed by the CLI (via the JSON view from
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
from typing import Any, cast

import yaml

from .hardware import (
    default_dpi,
    parallel_default,
)
from .json_utils import atomic_replace
from .walltime_policy import DEFAULT_MAX_HOURS  # roadmap 96: the cap's default owner

logger = logging.getLogger(__name__)


def _default_settings_file() -> Path:
    """Return the default settings.yml path.

    Prefers the user config dir (~/.config/pdfs-to-epub/settings.yml). Falls
    back to the repo checkout's settings.yml for development.
    """
    user_path = Path.home() / ".config" / "pdfs-to-epub" / "settings.yml"
    if user_path.exists():
        # User-installed settings win over any repo-local file.
        return user_path
    # Dev fallback: repo checkout (only when it looks like a checkout)
    repo_path = Path(__file__).resolve().parent.parent / "settings.yml"
    if repo_path.exists() and (Path(__file__).resolve().parent.parent / "pyproject.toml").exists():
        # Only treat the repo file as a checkout if pyproject.toml is present,
        # avoiding accidental use of a stray settings.yml in an unrelated tree.
        return repo_path
    return user_path


class _LazySettingsFile:
    """Resolves SETTINGS_FILE on every access so import order / cwd changes
    don't leave a stale path baked in at import time."""

    def __fspath__(self) -> str:
        return str(_default_settings_file())

    def __str__(self) -> str:
        return str(_default_settings_file())

    def __repr__(self) -> str:
        return f"_LazySettingsFile({str(_default_settings_file())!r})"

    def exists(self) -> bool:
        return Path(self).exists()

    def read_text(self, **kwargs: Any) -> str:
        return Path(self).read_text(**kwargs)

    @property
    def parent(self) -> Path:
        return Path(self).parent

    def __eq__(self, other: object) -> bool:
        try:
            return Path(self) == Path(cast(str, other))
        except Exception:
            return False

    def __hash__(self) -> int:
        return hash(str(_default_settings_file()))


SETTINGS_FILE = _LazySettingsFile()


def _parse_int(v: Any, lo: int, hi: int, default: int) -> int:
    """Best-effort int within [lo, hi]; return default for anything else."""
    from .validation import check_int_range
    try:
        return check_int_range(v, lo, hi, "settings value")
    except ValueError:
        return default


def _parse_int_loose(v: Any) -> int | None:  # returns int | None
    """Best-effort int with no range check; None on failure."""
    from .validation import check_int_range
    try:
        return check_int_range(v, -(2**31), 2**31, "settings value")
    except ValueError:
        return None


def _parse_bool(v: Any, default: bool) -> bool:
    """Coerce a setting value to bool; strings parse as truthy/falsy tokens."""
    from .validation import check_bool
    return check_bool(v, default)


def _parse_str(v: Any, default: str) -> str:
    """Coerce a setting value to a stripped string."""
    if isinstance(v, str):
        return v.strip()
    return default


def _parse_lang(v: Any, default: str) -> str:
    """Coerce to a validated BCP-47 tag; invalid values fall back to default."""
    from .validation import clean_lang
    return clean_lang(v, default)


def _parse_backend(v: Any, default: str) -> str:
    """Coerce an OCR backend name; unknown names fall back to the default."""
    from .ocr import available_backends
    name = (v or "").strip() if isinstance(v, str) else ""
    if name in available_backends():
        return name
    return default


def _parse_max_hours(v: Any, default: float) -> float:
    """Coerce the per-book wall-time cap (roadmap 89/96); invalid -> default.

    Any non-negative number is kept verbatim (0 disables the cap — the
    ``--max-hours`` semantics); negative or unparseable values fall back to
    the default (the schema convention: invalid -> default, never clamped).
    """
    try:
        n = float(v)
    except (TypeError, ValueError):
        return default
    return n if n >= 0 else default


def _parse_page_bound(v: Any) -> int | None:
    """Coerce a page-band bound (roadmap 90/96): None (off) or a non-negative int.

    Invalid values fall back to None — the bound's default (off), so a corrupt
    file never silently narrows the run's page band.
    """
    if v is None:
        return None
    try:
        n = int(v)
    except (TypeError, ValueError):
        return None
    return n if n >= 0 else None


def _parse_max_size(v: Any) -> int | str | None:
    """Coerce the file-size cap (roadmap 91/96): None (off), 'auto', or a non-negative int MB.

    'auto' selects the hardware-calibrated ceiling (hardware.max_size_default_mb
    at run time); an integer is a fixed whole-MB ceiling (0 = no filter).
    Anything else falls back to None — the cap's default (off).
    """
    if v is None:
        return None
    if isinstance(v, str) and v.strip() == "auto":
        return "auto"
    try:
        n = int(v)
    except (TypeError, ValueError):
        return None
    return n if n >= 0 else None


def _parse_copy_back_choice(v: Any, allowed: tuple[str, ...]) -> str:
    """Coerce a copy-back choice key; invalid values fall back to "".

    "" means unset — the CLI's built-in default ("path" for the resolver,
    "foldered" for the layout) then applies. Same invalid -> default
    convention as every other key (never raises).
    """
    s = v.strip() if isinstance(v, str) else ""
    return s if s in allowed else ""


def _parse_load_window(v: Any, default: float) -> float:
    """Coerce the health-monitor load window (roadmap 152); invalid -> default.

    Any non-negative number is kept verbatim (0 disables the B113 tolerance
    entirely — the pre-B113 strict behaviour); negative or unparseable values
    fall back to the default (the schema convention: invalid -> default,
    never clamped — same rule as _parse_max_hours).
    """
    try:
        n = float(v)
    except (TypeError, ValueError):
        return default
    return n if n >= 0 else default


# Heterogeneous schema: values are bool/int/str/None per key — Any keeps the
# dict honest for mypy (cohesion pass step 11); consumers coerce at the point
# of use (settings_bounds does so for the running-hours defaults).
DEFAULTS: dict[str, Any] = {
    "running_hours_enabled": False,
    "start_hour": 0,
    "stop_hour": 8,
    "parallel": 1,
    "jobs": 1,  # cross-PDF parallelism (roadmap 118): static serial default = CLI parity; a hardware-derived default is the parked item 119's evaluation
    "dpi": None,  # hardware-derived; overridden in default_settings()
    "output_dir": "",
    # Roadmap 133: the /mnt output opt-in — an explicitly named output under
    # /mnt is accepted instead of refused by the system-path check. The
    # default refusal is unchanged when off; the CLI --allow-mount-output
    # flag overrides this key for one run (settings precedence chain).
    "allow_mount_output": False,
    "save_logs": False,
    "log_file": "",
    "keep_markdown": True,
    "lang": "en",
    "calibre": False,
    "on_complete": "",  # item 41: user script path run after each EPUB build (empty = disabled)
    "strict_epub": False,
    "preserve_folders": True,
    "benchmark": False,
    "ocr_backend": "surya",
    "max_hours": DEFAULT_MAX_HOURS,  # per-book wall-time cap in hours; 0 disables (roadmap 89/96)
    "min_pages": None,  # page-band lower bound (roadmap 90/96); None = off
    "max_pages": None,  # page-band upper bound (roadmap 90/96); None = off
    "max_size": None,  # file-size cap: None (off) / "auto" / whole-MB int (roadmap 91/96)
    # Roadmap 152: the in-book health monitor's post-spawn load window in
    # seconds (the B113 tolerance — a cold start's model-load time varies per
    # machine; the fleet-measured docker window is ~2-5 min). 0 disables the
    # tolerance (the pre-B113 strict behaviour). Applied at resolve_context —
    # both frontends pass through it, so one key covers CLI + GUI.
    "health_load_window_seconds": 300.0,
    # Roadmap 159: the copy-back defaults — the stable deployment values a
    # scheduled --copy-back invocation would otherwise repeat as flags (the
    # production output root, the library root, the resolver, the layout).
    # Empty string = unset (the CLI's built-in defaults then apply); the CLI
    # flags still win (CLI > settings). The source/stage stay arguments —
    # they are per-run, per-host values.
    "copy_back_output": "",
    "copy_back_library": "",
    "copy_back_resolver": "",
    "copy_back_layout": "",
    "theme": "dark",
    "font_sans": "",
    "font_mono": "",
}

# Stamp-only internal keys the tool writes into settings.yml — not part of
# DEFAULTS (not user-editable) and not the schema view validate_settings
# returns. unknown_keys recognises them so the report-only nudge stays about
# genuine typos (roadmap 134): migrate_settings stamps _version on every
# migration and existing files carry it, so without this every saved file
# warned on the next run. save_settings carries them over on save (the
# settings dict it receives is the schema view — it has no internal keys).
INTERNAL_KEYS: frozenset[str] = frozenset({"_version"})


def default_settings() -> dict[str, Any]:
    """Build the default settings dict, auto-detecting hardware-based values."""
    return {
        **DEFAULTS,
        # Override the static parallel default with a hardware-derived value.
        "parallel": parallel_default(),
        # Override the static dpi default with a hardware-derived one.
        "dpi": default_dpi(),
    }


def validate_settings(raw: Any) -> dict[str, Any]:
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
        # Roadmap 118: the cross-PDF jobs key — the same [1, 64] space
        # check_parallel validates the CLI --jobs flag into. Static default
        # (serial), not auto-derived: _strip_auto_derived leaves it alone, so
        # the save/load round-trip is value-preserving.
        "jobs": _parse_int(raw.get("jobs"), 1, 64, defaults["jobs"]),
        "dpi": _parse_int(raw.get("dpi"), 50, 1200, defaults["dpi"]),
        "output_dir": _parse_str(raw.get("output_dir"), ""),
        "allow_mount_output": _parse_bool(raw.get("allow_mount_output"),
                                          defaults["allow_mount_output"]),
        "save_logs": _parse_bool(raw.get("save_logs"), defaults["save_logs"]),
        "log_file": _parse_str(raw.get("log_file"), ""),
        "keep_markdown": _parse_bool(raw.get("keep_markdown"), True),
        "lang": _parse_lang(raw.get("lang"), "en"),
        "calibre": _parse_bool(raw.get("calibre"), False),
        "on_complete": _parse_str(raw.get("on_complete"), ""),
        "strict_epub": _parse_bool(raw.get("strict_epub"), False),
        "preserve_folders": _parse_bool(raw.get("preserve_folders"), defaults["preserve_folders"]),
        "benchmark": _parse_bool(raw.get("benchmark"), defaults["benchmark"]),
        "ocr_backend": _parse_backend(raw.get("ocr_backend"), defaults["ocr_backend"]),
        # Roadmap 96: the GUI-surface caps — the wall-time key (the CLI flag's
        # settings counterpart) and the page-band/file-size discovery keys.
        "max_hours": _parse_max_hours(raw.get("max_hours"), defaults["max_hours"]),
        "min_pages": _parse_page_bound(raw.get("min_pages")),
        "max_pages": _parse_page_bound(raw.get("max_pages")),
        "max_size": _parse_max_size(raw.get("max_size")),
        # Roadmap 152: the health-monitor load window — the same
        # non-negative-number rule as max_hours (0 disables the tolerance).
        "health_load_window_seconds": _parse_load_window(
            raw.get("health_load_window_seconds"), defaults["health_load_window_seconds"]),
        # Roadmap 159: the copy-back defaults — stripped strings for the roots
        # (empty = unset) and closed choices for the resolver/layout (like
        # theme; empty = unset → the CLI built-ins apply).
        "copy_back_output": _parse_str(raw.get("copy_back_output"), ""),
        "copy_back_library": _parse_str(raw.get("copy_back_library"), ""),
        "copy_back_resolver": _parse_copy_back_choice(
            raw.get("copy_back_resolver"), ("", "path", "match")),
        "copy_back_layout": _parse_copy_back_choice(
            raw.get("copy_back_layout"), ("", "flat", "foldered")),
        # Theme is a closed choice — anything outside ("dark", "light") -> "dark".
        "theme": raw.get("theme") if raw.get("theme") in ("dark", "light") else "dark",
        "font_sans": _parse_str(raw.get("font_sans"), ""),
        "font_mono": _parse_str(raw.get("font_mono"), ""),
    }


def load_settings(settings_file: str | Path | None = None) -> dict[str, Any]:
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



def _strip_auto_derived(settings: dict[str, Any]) -> dict[str, Any]:
    """Drop auto-derived keys (parallel, dpi) carrying the hardware-detected value."""
    out = dict(settings)
    if out.get("parallel") == parallel_default():
        out.pop("parallel", None)
    if out.get("dpi") == default_dpi():
        out.pop("dpi", None)
    return out


def save_settings(settings: dict[str, Any],
                  settings_file: str | Path | None = None) -> None:
    """Save settings to the YAML file. Errors are ignored.

    Auto-derived keys (parallel, dpi) that carry exactly the hardware-detected
    value are omitted from the file: they are meant to track the hardware, not
    go stale. Explicit user overrides (value != auto) are persisted and still
    win on load.
    """
    out = _strip_auto_derived(settings)
    try:
        path = Path(settings_file) if settings_file else SETTINGS_FILE
        # Roadmap 134: carry stamp-only internal keys (_version) over from
        # the existing file — the settings dict is the schema view (it has
        # no internal keys), so without this every save erases the stamp
        # from files that carry it. Best-effort: a missing/unreadable file
        # reads as empty and nothing is carried.
        existing = _read_raw(_resolve_settings_path(settings_file))
        for key in INTERNAL_KEYS:
            if key in existing:
                out[key] = existing[key]
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            yaml.safe_dump(out, f, default_flow_style=False)
    except Exception:
        # Persistence is best-effort; failures are logged but never raised.
        logger.debug('ignored exception', exc_info=True)
        pass


def explicit_parallel(settings_file: str | Path | None = None) -> int | None:
    """Return the settings.yml's explicit parallel pin, or None when absent/invalid.

    Only the file's own key counts: auto-derived values are stripped on save
    (_strip_auto_derived), so a present key means deliberate user intent. Used by
    the CLI's stale-override nudge (cli._stale_parallel_warning — report-only,
    never blocks). Range mirrors validate_settings (1-64).
    """
    try:
        path = Path(settings_file) if settings_file else SETTINGS_FILE
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except Exception:
        return None  # missing/unreadable/corrupt file — nothing to nudge about.
    if not isinstance(raw, dict):
        return None
    pin = raw.get("parallel")
    # bool is a subclass of int — exclude it so `parallel: true` is not a pin.
    if isinstance(pin, bool) or not isinstance(pin, int):
        return None
    return pin if 1 <= pin <= 64 else None


def unknown_keys(settings_file: str | Path | None = None) -> list[str]:
    """Names of settings.yml keys the schema doesn't recognize.

    validate_settings silently drops unknown keys and the next save erases
    them, so a typo'd key (e.g. 'parallelism' for 'parallel') does nothing
    with no feedback. This surfaces them so callers can nudge before the
    erase (cli._unknown_keys_warning — report-only, never blocks; roadmap
    114). Internal keys (INTERNAL_KEYS — the stamp-only _version) are
    recognized, never named (roadmap 134). Best-effort: missing/unreadable/
    corrupt file -> empty list.
    """
    raw = _read_raw(_resolve_settings_path(settings_file))
    return sorted(k for k in raw if k not in DEFAULTS and k not in INTERNAL_KEYS)


def parse_settings(settings_file: str | Path | None = None,
                   overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    """Parsed, validated settings: defaults <- settings.yml <- CLI/GUI overrides.

    Args:
        settings_file: YAML path (default: ~/.config/pdfs-to-epub/settings.yml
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
            # Preserve the raw backend name verbatim so get_backend() can raise
            # on an unknown name for CLI exit-code mapping.
            settings["ocr_backend"] = backend_override
    return settings


def resolve_context(source_dir: Path, output_dir: str | Path | None = None, *,
                    settings_file: str | Path | None = None,
                    overrides: dict[str, Any] | None = None,
                    explicit_output: bool | None = None,
                    settings: dict[str, Any] | None = None) -> dict[str, Any]:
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

    # Roadmap 152: apply the health-monitor load window from the settings key.
    # resolve_context is the single run-context owner both frontends pass
    # through (the CLI's main and the GUI's run start), so one key covers
    # CLI + GUI; the window is a run-wide constant, set once here (the
    # module-level override in server_health — same class as the liveness
    # tracker / progress-hook globals).
    from .server_health import set_load_window
    set_load_window(float(settings.get("health_load_window_seconds", 300.0)))

    backend_name = resolve_backend_name(settings)
    backend = get_backend(backend_name)

    raw = str(output_dir).strip() if output_dir is not None else None
    raw = raw or None
    settings_dir = str(settings.get("output_dir") or "").strip()
    if raw is None and settings_dir:
        # CLI output unset: fall back to the output_dir saved in settings.
        raw = settings_dir
    explicit = explicit_output if explicit_output is not None else bool(raw)

    out = resolve_output_dir(raw, Path(source_dir), explicit=explicit,
                             # Roadmap 133: the settings key carries the /mnt
                             # opt-in (the CLI --allow-mount-output flag rides
                             # the same key through overrides above).
                             allow_mount=bool(settings.get("allow_mount_output")))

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


def cli_settings_json(settings_file: str | Path | None = None) -> dict[str, Any]:
    """Return the settings keys the CLI uses: parallel, dpi, output_dir. Missing or invalid values are omitted."""
    raw: dict[str, Any] = {}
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
        # B29: the canonical check_bool owner (_parse_bool) — the same rule
        # validate_settings applies to every other boolean key. This was an
        # inline falsy-token variant (false/no/0/off) that disagreed with
        # validate_settings on unparseable strings ("bogus": True here,
        # False there) and on non-bool truthy values.
        "keep_markdown": _parse_bool(raw.get("keep_markdown"), True),
    }


SCHEMA_VERSION = 3  # bump when the settings schema changes; migrate_settings() converges older files
# v2 (2027-01-02): added health_load_window_seconds (roadmap 152).
# v3 (2027-01-02): added copy_back_output/copy_back_library/copy_back_resolver/copy_back_layout (roadmap 159).


def _resolve_settings_path(settings_file: str | Path | None = None) -> Path:
    """Resolve the settings path (explicit arg wins, else default file)."""
    return Path(settings_file) if settings_file else Path(SETTINGS_FILE)


def _read_raw(path: Path) -> dict[str, Any]:
    """Load raw YAML front-matter; {} on any failure."""
    import yaml
    try:
        if path.exists():
            raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            return raw if isinstance(raw, dict) else {}
    except Exception:
        pass
    return {}


def _write_raw(path: Path, raw: dict[str, Any]) -> None:
    """Atomically write raw YAML (tmp + rename); never raises.

    Delegates the tmp+rename mechanics to json_utils.atomic_replace; this site
    keeps its with_suffix(suffix+".tmp") convention, its default_flow_style
    payload, and its swallow policy.
    """
    import yaml
    try:
        atomic_replace(path.with_suffix(path.suffix + ".tmp"), path,
                       yaml.safe_dump(raw, default_flow_style=False), mkdir=True)
    except Exception:
        logger.debug("settings write failed", exc_info=True)



def persist_backend(name: str, settings_file: str | Path | None = None) -> None:
    """Persist ocr_backend into settings.yml (writes the single key, keeps the rest)."""
    path = _resolve_settings_path(settings_file)
    raw = _read_raw(path)
    raw["ocr_backend"] = name
    _write_raw(path, raw)


def migrate_settings(settings_file: str | Path | None = None) -> dict[str, Any]:
    """Idempotent settings-file migration (item 11).

    Drops unknown keys, fills missing keys with defaults, rewrites the file
    atomically, and stamps a schema version. Returns the migrated settings.
    Never raises — best-effort persistence.
    """
    path = _resolve_settings_path(settings_file)
    raw = _read_raw(path)
    known = {k: v for k, v in raw.items() if k in DEFAULTS}
    merged = {**default_settings(), **known}
    merged = _strip_auto_derived(merged)
    merged["_version"] = SCHEMA_VERSION
    _write_raw(path, merged)
    return validate_settings(merged)
