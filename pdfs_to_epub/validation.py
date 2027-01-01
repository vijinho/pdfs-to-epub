"""Validation helpers for user-specified command-line option values.

Every CLI entry point (cli.py, pipeline.py, epub.py, surya_worker.py,
metadata.py) funnels through these so a bad value fails loudly (exit 2)
rather than flowing into subprocess args, YAML, or the filesystem.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path
from typing import Any, cast

# BCP-47 tag: 2-3 letter language, then optional subtags (script/region/variant)
_LANG_RE = re.compile(r"^[a-zA-Z]{2,3}(-[a-zA-Z0-9]{2,8})*$")

DPI_MIN, DPI_MAX = 50, 1200
PARALLEL_MIN, PARALLEL_MAX = 1, 64
TOC_DEPTH_MIN, TOC_DEPTH_MAX = 0, 9
SPLIT_LEVEL_MIN, SPLIT_LEVEL_MAX = 0, 9


def valid_lang(value: Any) -> bool:
    """True when value is a plausible BCP-47 language tag."""
    if not isinstance(value, str):
        return False
    return bool(_LANG_RE.match(value.strip()))


def clean_lang(value: Any, default: str = "en") -> str:
    """Return a normalized BCP-47 tag, or default when invalid."""
    if isinstance(value, str) and valid_lang(value):
        return value.strip().lower()
    return default


def check_dpi(value: Any, name: str = "dpi") -> int:
    """Validate an integer DPI value (50-1200). Raises ValueError."""
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name}: must be an integer (got {value!r})") from None
    if not (DPI_MIN <= n <= DPI_MAX):
        raise ValueError(f"{name}: must be in [{DPI_MIN}, {DPI_MAX}] (got {n})")
    return n


def check_parallel(value: Any, name: str = "parallel",
                   allow_zero: bool = False) -> int:
    """Validate an integer parallelism value. Raises ValueError."""
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name}: must be an integer (got {value!r})") from None
    lo = 0 if allow_zero else PARALLEL_MIN
    if not (lo <= n <= PARALLEL_MAX):
        raise ValueError(f"{name}: must be in [{lo}, {PARALLEL_MAX}] (got {n})")
    return n


def check_max_hours(value: Any, name: str = "max-hours") -> float:
    """Validate the per-book wall-time cap (roadmap 89/96). Raises ValueError.

    Any non-negative number is accepted (0 disables the cap — the ``--max-hours``
    semantics); the shared check_* convention raises on anything else so callers
    warn-and-skip (the GUI bridge) or fall back (the settings loader).
    """
    try:
        n = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name}: must be a non-negative number of hours (got {value!r})") from None
    if n < 0:
        raise ValueError(f"{name}: must be >= 0 (got {n})")
    return n


def check_page_bound(value: Any, name: str = "pages") -> int:
    """Validate a page-band bound (roadmap 90/96): a non-negative integer. Raises ValueError."""
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name}: must be a non-negative integer (got {value!r})") from None
    if n < 0:
        raise ValueError(f"{name}: must be >= 0 (got {n})")
    return n


def check_max_size(value: Any, name: str = "max-size") -> str | int:
    """Validate the file-size cap (roadmap 91/96): 'auto' or a non-negative whole-MB int. Raises ValueError."""
    if isinstance(value, str) and value.strip() == "auto":
        return "auto"
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name}: must be 'auto' or a non-negative integer MB (got {value!r})") from None
    if n < 0:
        raise ValueError(f"{name}: must be >= 0 (got {n})")
    return n


def check_cpu_cores(value: Any, name: str = "cpu-cores") -> int:
    """Validate a CPU-core count (>= 1). Raises ValueError."""
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name}: must be an integer (got {value!r})") from None
    if n < 1:
        raise ValueError(f"{name}: must be >= 1 (got {n})")
    return n


def check_int_range(value: Any, lo: int, hi: int, name: str) -> int:
    """Validate an integer in [lo, hi]. Raises ValueError."""
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name}: must be an integer (got {value!r})") from None
    if not (lo <= n <= hi):
        raise ValueError(f"{name}: must be in [{lo}, {hi}] (got {n})")
    return n


def check_lang(value: Any, name: str = "lang") -> str:
    """Validate a BCP-47 language tag; raise ValueError when invalid."""
    if not valid_lang(value):
        raise ValueError(f"{name}: not a valid BCP-47 tag (got {value!r})")
    # valid_lang accepted it, so the str cast is sound (mypy cannot see that).
    return cast(str, value).strip().lower()


def resolve_existing_file(path: Any, name: str, *, must_exist: bool = True) -> Path:
    """Resolve a user-supplied file path; raise ValueError when it cannot be used."""
    p = Path(path).expanduser()
    if not p.is_absolute():
        p = Path.cwd() / p
    p = p.resolve()
    if must_exist and not p.exists():
        raise ValueError(f"{name}: file not found: {p}")
    return p


def parse_pages_range(value: Any) -> list[int]:
    """Parse a 1-indexed inclusive page range like "1-50,83" into a sorted,
    de-duplicated list of 1-indexed page numbers. Raises ValueError on bad input.
    """
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"pages: must be a non-empty range string (got {value!r})")
    pages: set[int] = set()
    for token in value.split(","):
        token = token.strip()
        if not token:
            continue
        if "-" in token:
            parts = token.split("-", 1)
            try:
                start, end = int(parts[0]), int(parts[1])
            except ValueError:
                raise ValueError(f"pages: invalid range token {token!r}") from None
            if start < 1 or end < start:
                raise ValueError(f"pages: invalid range token {token!r} (need 1 <= start <= end)")
            pages.update(range(start, end + 1))
        else:
            try:
                n = int(token)
            except ValueError:
                raise ValueError(f"pages: invalid page token {token!r}") from None
            if n < 1:
                raise ValueError(f"pages: page numbers are 1-indexed (got {n})")
            pages.add(n)
    if not pages:
        raise ValueError("pages: range selected no pages")
    return sorted(pages)


def pages_to_surya_string(pages: list[int]) -> str:
    """Convert 1-indexed pages to surya_ocr's 0-indexed comma string ("0-49,82")."""
    if not pages:
        raise ValueError("pages: empty page list")
    zeros = [p - 1 for p in pages]
    tokens = []
    i = 0
    while i < len(zeros):
        start = zeros[i]
        end = zeros[i]
        while i + 1 < len(zeros) and zeros[i + 1] == end + 1:
            end = zeros[i + 1]
            i += 1
        tokens.append(f"{start}-{end}" if end > start else str(start))
        i += 1
    return ",".join(tokens)


def add_ocr_args(parser: argparse.ArgumentParser, *,
                 parallel_default: int = 0,
                 dpi_default: int | None = None) -> None:
    """Add the shared OCR CLI args: --parallel (0 = auto), --dpi, --force-ocr."""
    parser.add_argument("--parallel", type=int, default=parallel_default,
                        help="Inference workers (0 = auto)")
    parser.add_argument("--dpi", type=int, default=dpi_default,
                        help="OCR DPI")
    parser.add_argument("--force-ocr", action="store_true",
                        help="OCR every page (skip the born-digital text-layer fast path)")


def check_bool(value: Any, default: bool = False) -> bool:
    """Coerce a value to bool; strings parse as truthy/falsy tokens.

    Pure coercion: never raises — anything unparseable falls back to default.
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("true", "yes", "1", "on")
    return default
