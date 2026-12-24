"""ETA / time-remaining math (pure functions, unit-tested)."""

import logging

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


def format_eta(seconds: float | None) -> str:
    """Human label: ~Ns / ~N.N min / ~N.N h, or the em dash when unknown."""
    if seconds is None:
        return "ETA: —"
    if seconds < 60:
        return f"~{seconds:.0f}s"
    if seconds < 3600:
        return f"~{seconds / 60:.1f} min"
    return f"~{seconds / 3600:.1f} h"