"""Validation helpers for user-specified command-line option values.

Every CLI entry point (cli.py, pipeline.py, epub.py, surya_worker.py,
metadata.py) funnels through these so a bad value fails loudly (exit 2)
rather than flowing into subprocess args, YAML, or the filesystem.
"""

from __future__ import annotations

import re
from pathlib import Path

# BCP-47 tag: 2-3 letter language, then optional subtags (script/region/variant)
_LANG_RE = re.compile(r"^[a-zA-Z]{2,3}(-[a-zA-Z0-9]{2,8})*$")

DPI_MIN, DPI_MAX = 50, 1200
PARALLEL_MIN, PARALLEL_MAX = 1, 64
TOC_DEPTH_MIN, TOC_DEPTH_MAX = 0, 9
SPLIT_LEVEL_MIN, SPLIT_LEVEL_MAX = 0, 9


def valid_lang(value) -> bool:
    """True when value is a plausible BCP-47 language tag."""
    if not isinstance(value, str):
        return False
    return bool(_LANG_RE.match(value.strip()))


def clean_lang(value, default: str = "en") -> str:
    """Return a normalized BCP-47 tag, or default when invalid."""
    if isinstance(value, str) and valid_lang(value):
        return value.strip().lower()
    return default


def check_dpi(value, name: str = "dpi") -> int:
    """Validate an integer DPI value (50-1200). Raises ValueError."""
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name}: must be an integer (got {value!r})") from None
    if not (DPI_MIN <= n <= DPI_MAX):
        raise ValueError(f"{name}: must be in [{DPI_MIN}, {DPI_MAX}] (got {n})")
    return n


def check_parallel(value, name: str = "parallel", allow_zero: bool = False) -> int:
    """Validate an integer parallelism value. Raises ValueError."""
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name}: must be an integer (got {value!r})") from None
    lo = 0 if allow_zero else PARALLEL_MIN
    if not (lo <= n <= PARALLEL_MAX):
        raise ValueError(f"{name}: must be in [{lo}, {PARALLEL_MAX}] (got {n})")
    return n


def check_cpu_cores(value, name: str = "cpu-cores") -> int:
    """Validate a CPU-core count (>= 1). Raises ValueError."""
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name}: must be an integer (got {value!r})") from None
    if n < 1:
        raise ValueError(f"{name}: must be >= 1 (got {n})")
    return n


def check_int_range(value, lo, hi, name) -> int:
    """Validate an integer in [lo, hi]. Raises ValueError."""
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name}: must be an integer (got {value!r})") from None
    if not (lo <= n <= hi):
        raise ValueError(f"{name}: must be in [{lo}, {hi}] (got {n})")
    return n


def check_lang(value, name: str = "lang") -> str:
    """Validate a BCP-47 language tag; raise ValueError when invalid."""
    if not valid_lang(value):
        raise ValueError(f"{name}: not a valid BCP-47 tag (got {value!r})")
    return value.strip().lower()


def resolve_existing_file(path, name: str, *, must_exist: bool = True) -> Path:
    """Resolve a user-supplied file path; raise ValueError when it cannot be used."""
    p = Path(path).expanduser()
    if not p.is_absolute():
        p = Path.cwd() / p
    p = p.resolve()
    if must_exist and not p.exists():
        raise ValueError(f"{name}: file not found: {p}")
    return p
