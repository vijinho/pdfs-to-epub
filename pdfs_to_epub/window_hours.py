"""Running-hours window predicates shared by the CLI and the GUI (D3).

Both call sites reason about the same thing: is now inside a start..stop
window (wraps midnight), and if not, how long until it opens. The *policy*
differs by call site — the CLI sleeps until the window opens; the GUI warns
and aborts — but the window math lives here so the two never drift apart.

Pure functions; no I/O, no sleeps, no subprocess calls.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from .settings import DEFAULTS

#: CLI/GUI window name → end hour (exclusive); every window starts at
#: midnight. "default" is 00:00–07:00; "off"/"none" end at 24 = no pause.
#: Single owner (cohesion pass step 8): cli re-exports this map (its
#: --window choices and pause math read WINDOWS), and gui_bridge derives
#: its settings-key map from it — changing a window here moves both.
WINDOWS: dict[str, int] = {
    "default": 7,    # 00:00–07:00 (exclusive end)
    "off": 24,       # no pause
    "none": 24,
}


def in_window(start_hour: int, stop_hour: int, now: datetime | None = None) -> bool:
    """Return True if `now` is inside [start_hour, stop_hour), wrapping midnight.

    start == stop means the window covers all 24 hours. Hour 0 is valid in
    both slots, so a midnight-start window is just in_window(0, end, now).
    """
    now = now or datetime.now()
    if start_hour == stop_hour:
        return True
    if start_hour < stop_hour:
        return start_hour <= now.hour < stop_hour
    return now.hour >= start_hour or now.hour < stop_hour


def seconds_until_open(start_hour: int, stop_hour: int, now: datetime | None = None) -> int | None:
    """Seconds until the window next opens, or None if `now` is already inside it."""
    now = now or datetime.now()
    if in_window(start_hour, stop_hour, now):
        return None
    current = now.hour
    if current < start_hour:
        wait = (start_hour - current) * 3600 - now.minute * 60 - now.second
    else:
        wait = (start_hour - current) % 24 * 3600 - now.minute * 60 - now.second
        if wait < 0:
            wait += 86400
    return max(0, wait)


def settings_bounds(settings: dict[str, Any]) -> tuple[int, int] | None:
    """(start, stop) from running_hours settings, or None when disabled.

    Missing keys fall back to the schema defaults — settings.DEFAULTS is
    the single source of the 0/8 numbers (cohesion pass step 11); the GUI
    and every other surface read bounds through this function.
    """
    if not settings.get("running_hours_enabled"):
        return None
    start = settings.get("start_hour")
    stop = settings.get("stop_hour")
    return (int(start) if start is not None else int(DEFAULTS["start_hour"]),
            int(stop) if stop is not None else int(DEFAULTS["stop_hour"]))
