"""ETA / time-remaining math (pure functions, unit-tested)."""

import logging
from typing import Any

logger = logging.getLogger(__name__)

def rolling_avg(durations: list[float], window: int = 5) -> float | None:
    """Average of the last `window` durations, or None when empty."""
    recent = list(durations)[-window:] if window > 0 else list(durations)
    if not recent:
        return None
    return sum(recent) / len(recent)


def eta_seconds(durations: list[float], remaining: int, window: int = 5) -> float | None:
    """Estimated seconds remaining: rolling-average per-file duration × remaining files."""
    if remaining <= 0:
        return 0.0
    avg = rolling_avg(durations, window)
    if avg is None:
        return None
    return avg * remaining


def throughput_eta(completed: int, elapsed_seconds: float, remaining: int) -> float | None:
    """Estimated seconds remaining from aggregate throughput: remaining / rate.

    Roadmap 138: under cross-PDF parallelism (jobs > 1) books finish in
    bursts and each book's wall time includes waiting on peer books, so the
    rolling-average math (eta_seconds) over-estimates the tail — it assumes
    every remaining book costs its own wall time serially. The aggregate rate
    (completed / elapsed) tracks the parallel reality instead. None when
    there is no usable measurement yet (no completions, or zero elapsed) —
    callers show "unknown", never an error (best-effort contract, same as
    eta_seconds). remaining <= 0 returns 0.0, matching eta_seconds.
    """
    if remaining <= 0:
        return 0.0
    if completed <= 0 or elapsed_seconds <= 0:
        return None
    return remaining * elapsed_seconds / completed


def format_eta(seconds: float | None) -> str:
    """Human label: ~Ns / ~N.N min / ~N.N h, or the em dash when unknown."""
    if seconds is None:
        return "ETA: —"
    if seconds < 60:
        return f"~{seconds:.0f}s"
    if seconds < 3600:
        return f"~{seconds / 60:.1f} min"
    return f"~{seconds / 3600:.1f} h"


def pre_run_seconds(n_files: int, seconds_per_file: float) -> float | None:
    """Pre-run total estimate: per-file seconds × queued file count (roadmap 39).

    Returns None when the queue is empty or the per-file rate is unusable —
    callers show "unknown", never an error (best-effort contract).
    """
    if n_files <= 0 or seconds_per_file <= 0:
        return None
    return seconds_per_file * n_files


def history_seconds_per_file(rows: list[dict[str, Any]], machine: str | None = None,
                             window: int = 3) -> float | None:
    """Average per-file seconds from benchmark history rows (roadmap 39).

    Rows carry machine/wall_seconds/pdfs (benchlog.build_row shape); the
    per-file rate = wall_seconds / pdfs on rows with usable values, filtered
    to `machine` when given, averaged over the last `window` rows. None when
    no usable rows — no history is not an error (best-effort contract).
    """
    rates: list[float] = []
    for row in rows:
        if machine is not None and row.get("machine") != machine:
            continue
        pdfs = row.get("pdfs") or 0
        wall = row.get("wall_seconds") or 0
        if pdfs > 0 and wall > 0:
            rates.append(float(wall) / float(pdfs))
    return rolling_avg(rates, window)


def tier_seconds_per_file() -> float:
    """Hardware-tier default per-file seconds when history is unavailable (roadmap 39).

    Fleet-measured defaults (2026-12-28): macOS forced-OCR 37.8–41.5 s/file
    → 40.0; ≥20 GB VRAM (RX 7900 XTX) 15.8–17.1 s/file → 16.0; 12–20 GB
    (RTX 5060 Ti class) → 18.0; everything else (CPU-only/unknown) → 30.0.
    Best-effort estimate only — real history and explicit settings win.
    """
    from .hardware import detect_vram_mb
    from .platform import detect_platform

    if detect_platform() == "macos":
        return 40.0
    vram = detect_vram_mb() or 0
    if vram >= 20480:
        return 16.0
    if vram >= 12288:
        return 18.0
    return 30.0