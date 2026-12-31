"""Per-book wall-time cap policy (roadmap 89).

A single book's extraction can block the serial queue for hours: the B99
budget caps one ``surya_ocr`` call, not the whole book, and the frozen-worker
rule is monitoring judgment, not an automatic ceiling (observed: giant books
~1.5 h on the CUDA laptop, longer on the MLX laptop; a genuinely stuck book
blocks indefinitely).
This module owns the whole-book ceiling — the per-book wall-time cap
(``--max-hours``).

Policy (roadmap 89 Decision 2026-12-31): a 3 h default cap, always-on, applied
to every run including the GUI worker (roadmap 96 landed the ``max_hours``
settings key — default 3.0; the GUI worker and the CLI-without-flag read it,
and the CLI ``--max-hours`` flag overrides per run). ``--max-hours N`` overrides the cap for that run; ``0``
disables it. When an in-flight book exceeds its cap without completing, the
attempt is abandoned — the OCR subprocess is killed (bounded; B7: the cancel
never hangs on a retry) and the next book dispatches.

Abandonment semantics (the manager-kill convention — cross-references roadmap
88): an abandoned book records NO terminal failure event, so the item-88 retry
counter stays unchanged and the book resumes for free. It is marked
``abandoned`` in ``.progress.json`` with the cap that abandoned it recorded in
the ``abandon_caps`` section (``progress.record_abandonment``). On every resume
the book is deferred (never blocks the queue) unless the current cap is
strictly higher than the recorded one — raising ``--max-hours`` (or disabling
it with ``0``) re-attempts it; ``--reconvert`` bypasses like the done mark.

Enforcement (the deadline is threaded through the OCR path — StageContext →
OCRBackend.run → run_surya_single → the OCR subprocess): the effective
subprocess timeout is the tighter of the per-call (B45/B99) budget and the
remaining wall time, so one owner enforces the cap exactly under ``--jobs > 1``
with no cross-thread kill race. A wall-bound timeout raises ``WallTimeAbandoned``;
a per-call timeout stays a normal failure that consumes a retry.
"""

from __future__ import annotations

import time

# The always-on default per-book wall-time cap (roadmap 89) — hours. Applies to
# every run including the GUI worker; the CLI --max-hours flag overrides it per
# run (0 disables). The `max_hours` settings key (roadmap 96) defaults to it —
# the GUI worker and the CLI-without-flag read that key.
DEFAULT_MAX_HOURS = 3.0


class WallTimeAbandoned(Exception):
    """A book's in-flight OCR attempt exceeded its wall-time cap (roadmap 89).

    Raised by the OCR backend when the wall-time deadline binds — a wall-bound
    subprocess timeout, or the cap already spent before the call. Callers treat
    it as an abandonment, NOT a failure: no retry event is recorded (the
    manager-kill semantics), the book is marked ``abandoned``, and the next book
    dispatches. Distinct from a per-call (B45/B99) timeout, which is a normal
    failure that consumes a retry.
    """


def make_deadline(max_hours: float) -> float | None:
    """Absolute deadline timestamp for one book's OCR, or None when the cap is off.

    ``make_deadline(3.0)`` -> now + 3 h; ``max_hours <= 0`` (the ``--max-hours 0``
    disable) -> None (no cap). Measured from call time — the cap bounds the
    in-flight attempt, not queue wait (the worker computes it when the book
    starts, so a queued book is never penalised for waiting).
    """
    if max_hours <= 0:
        return None
    return time.time() + max_hours * 3600


def abandon_retry_due(cap_now: float, cap_recorded: float) -> bool:
    """True when the current cap permits re-attempting an abandoned book.

    ``cap_now <= 0`` (the cap disabled) always re-attempts; otherwise only a
    strictly higher cap re-attempts. A recorded cap at or above the current one
    abandoned the book at that budget, so a retry would burn the same budget
    and stall again — defer it (the user decision: skip until the cap is raised).
    """
    return cap_now <= 0 or cap_now > cap_recorded
