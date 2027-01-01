"""Liveness / throughput telemetry (roadmap 132).

Purpose: pipeline-side liveness records derived from the OCR chunk-boundary
events, so the huge-book rule's trigger (frozen worker + idle server >45 min)
is mechanically readable from a record instead of manual server-CPU sampling
(a ~20 s sample per decision; single GPU samples read as noise — the spike
observation that drove this item). The external OCR server is never polled
for internals — three signals come from the worker's own events:

1. Last-OCR-response timestamp — every completed chunk records its response
   time; ``server_busy`` = a response inside the busy window, else idle.
2. Rolling pages/min — the delta between chunk events inside the rate
   window; None when fewer than two events fall inside it (undecidable).
3. Frozen-worker predicate — the huge-book rule's trigger: a book in flight
   past the frozen window AND no chunk response inside it. The in-flight
   anchor is set at the OCR dispatch point and cleared when the attempt
   ends, so a book wedged BEFORE its first chunk boundary still reads
   frozen (the hook-parsing prototype's blind spot), and a completed book
   never reads frozen (its anchor is gone).

Complementary to the item-98 server-health guard, which judges SERVER
health (/health streak, token wedge -> defer the book); this judges WORKER
progress (activity/throughput) and never the verdict — the watchdog still
checks the server per the huge-book rule before acting on a frozen record.

A timer thread (``LivenessEmitter``) appends one JSON record per interval
AND emits a ``[LIVENESS]`` line through the run's emit seam; ``run_conversion``
wires it for the CLI run (the status file lands at ``<output>/.liveness.jsonl``).
Every other caller (the GUI worker, the stage-chain entry points) leaves the
tracker unset — silent. The spike (2027-01-01) validated the record format
live on both backends before this module landed: healthy/frozen/slow-but-
moving on vllm (CUDA box), busy/idle derivation from response recency on
mlx (M1 machine, where GPU/ANE work is invisible to CPU time).

Usage:
    >>> from pdfs_to_epub.liveness import LivenessTracker  # noqa: F401
    >>> t = LivenessTracker()
    >>> t.note_book_start("book.pdf")      # in-flight anchor (dispatch point)
    >>> t.note_chunk("book.pdf", 25, 300)  # one completed chunk's response
    >>> t.verdict()
    'progressing'
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# ── Production windows (roadmap 132 — spike-validated 2027-01-01) ────────
# busy: a chunk response inside this window -> server_busy (the server is
# answering this worker). frozen: a book in flight past this window with no
# response inside it -> the huge-book rule's worker-side trigger; the
# watchdog still checks the server per the rule before acting (the record
# is the trigger, not the verdict). rate: the rolling pages/min window.
LIVENESS_BUSY_MIN = 10.0
LIVENESS_FROZEN_MIN = 45.0
LIVENESS_RATE_WINDOW_MIN = 30.0
LIVENESS_STATUS_INTERVAL_S = 60.0
# Status file name under the output root (hidden — like .progress.json).
LIVENESS_FILE_NAME = ".liveness.jsonl"


def _classify(rec: dict[str, Any]) -> str:
    """Classify a snapshot record: no-data / frozen / idle / progressing.

    no-data = no book in flight and no event ever recorded (nothing to
    judge yet — a run's startup phase, or a book that has not reached the
    OCR dispatch point). frozen = the in-flight anchor is past the frozen
    window AND no chunk response inside it. idle = no response inside the
    busy window but not frozen. progressing = a response inside the busy
    window.
    """
    if rec["book"] is None:
        return "no-data"
    if rec["frozen"]:
        return "frozen"
    if not rec["server_busy"]:
        return "idle"
    return "progressing"


class LivenessTracker:
    """Pipeline-side liveness state derived from chunk-boundary events.

    Three event kinds feed it (the OCR worker calls them — see
    ``surya_worker.set_liveness_tracker``): ``note_book_start`` anchors a
    book's in-flight time at its dispatch point, ``note_chunk`` records one
    completed chunk's response (done/total pages), and ``note_book_done``
    clears the anchor when the attempt ends (success or failure).
    ``snapshot()`` returns the record dict; ``verdict()`` classifies it.
    All time reads go through ``self._now`` so tests inject a fake clock
    and drive scenarios without sleeping. The frozen predicate mirrors the
    huge-book rule's trigger: an in-flight book past the frozen window with
    no chunk response inside it (no event inside the window implies no
    pages completed in it — zero throughput is implied by the age term; the
    rate field can still read >0 from pre-stall events — it is the record's
    throughput field, not the predicate).
    """

    def __init__(self, busy_min: float = LIVENESS_BUSY_MIN,
                 frozen_min: float = LIVENESS_FROZEN_MIN,
                 rate_window_min: float = LIVENESS_RATE_WINDOW_MIN,
                 now: Callable[[], float] = time.time) -> None:
        """Initialise empty state with the window tuning + clock source."""
        self._now = now
        self._busy_s = busy_min * 60.0
        self._frozen_s = frozen_min * 60.0
        self._rate_window_s = rate_window_min * 60.0
        # (ts, book, done, total) per completed chunk — the rate window and
        # the last-response source.
        self._events: list[tuple[float, str, int, int]] = []
        # In-flight books: {book: start_ts} — set at dispatch, popped when
        # the attempt ends. Insertion-ordered: the last key is the most
        # recently started book (the frozen predicate's subject). A book
        # with no entry is not in flight — it can never read frozen.
        self._in_flight: dict[str, float] = {}
        self._lock = threading.Lock()

    def note_book_start(self, book: str) -> None:
        """Anchor a book's in-flight time (the OCR dispatch point)."""
        now = self._now()
        with self._lock:
            self._in_flight[book] = now

    def note_chunk(self, book: str, done: int, total: int) -> None:
        """Record one completed chunk's response (done/total pages).

        The response timestamp is the liveness signal: it refreshes
        ``server_busy`` and resets the frozen predicate's age term.
        """
        now = self._now()
        with self._lock:
            self._events.append((now, book, done, total))

    def note_book_done(self, book: str) -> None:
        """Clear a book's in-flight anchor (the attempt ended — success or
        failure). A book with no anchor never reads frozen: the completed/
        failed book is not stuck, and the next book anchors fresh at its
        own dispatch point."""
        with self._lock:
            self._in_flight.pop(book, None)

    def _pages_per_min(self, now: float) -> float | None:
        """Rolling pages/min over the rate window; None when undecidable."""
        with self._lock:
            window = [e for e in self._events
                      if now - e[0] <= self._rate_window_s]
        if len(window) < 2:
            return None  # one event or none — rate undecidable
        span = window[-1][0] - window[0][0]
        if span <= 0:
            return None
        return (window[-1][2] - window[0][2]) / span * 60.0

    def snapshot(self) -> dict[str, Any]:
        """Build the liveness record from the current state + clock.

        Fields: book (the in-flight book when one exists, else the last
        event's book), pages_done/pages_total (the last event's counters),
        in_flight_min (the in-flight book's anchor age — None when no book
        is in flight), last_response_age_min (None when no response ever
        landed), pages_per_min (None when undecidable), server_busy (a
        response inside the busy window), frozen (the huge-book trigger).
        """
        now = self._now()
        rate = self._pages_per_min(now)
        with self._lock:
            last = self._events[-1] if self._events else None
            current = next(reversed(self._in_flight)) if self._in_flight else None
            start = self._in_flight[current] if current is not None else None
        if last is None and current is None:
            return {"book": None, "pages_done": None, "pages_total": None,
                    "in_flight_min": None, "last_response_age_min": None,
                    "pages_per_min": rate, "server_busy": False,
                    "frozen": False}
        age_s = (now - last[0]) if last is not None else None
        book = current if current is not None else (last[1] if last else None)
        done = last[2] if last is not None else None
        total = last[3] if last is not None else None
        in_flight_s = (now - start) if start is not None else None
        # Busy: a response inside the busy window (None age = no response
        # ever — not busy by the response-recency definition).
        busy = age_s is not None and age_s < self._busy_s
        # Frozen (the huge-book rule's trigger): a book in flight past the
        # frozen window AND no chunk response inside it. No event ever
        # recorded counts as "no response inside it" — a book wedged before
        # its first chunk boundary still fires the predicate.
        no_response_in_window = age_s is None or age_s > self._frozen_s
        frozen = (current is not None and in_flight_s is not None
                  and in_flight_s > self._frozen_s and no_response_in_window)
        return {"book": book, "pages_done": done, "pages_total": total,
                "in_flight_min": round(in_flight_s / 60.0, 1) if in_flight_s is not None else None,
                "last_response_age_min": round(age_s / 60.0, 1) if age_s is not None else None,
                "pages_per_min": round(rate, 2) if rate is not None else None,
                "server_busy": busy, "frozen": frozen}

    def verdict(self) -> str:
        """Classify the current snapshot: no-data / frozen / idle / progressing."""
        return _classify(self.snapshot())


class LivenessEmitter(threading.Thread):
    """Timer thread emitting one liveness record per interval (daemon).

    Same best-effort contract as the progress heartbeat (roadmap 65): it
    writes no counters, changes no state, and swallows its own errors — a
    malformed record is logged, never fatal. Each record goes through the
    run's emit seam (a ``[LIVENESS]`` line in the log — the human surface)
    AND appends to the status file (JSON lines — the watchdog surface);
    the file gets the same ``[LIVENESS] `` prefix so a grep of either
    surface finds the record.
    """

    def __init__(self, tracker: LivenessTracker, status_file: Path | None,
                 interval_s: float,
                 emit: Callable[..., None] | None = None) -> None:
        """Initialise over the tracker, the optional status file, the period,
        and the optional emit seam."""
        super().__init__(daemon=True, name="liveness")
        self._tracker = tracker
        self._file = status_file
        self._interval = interval_s
        self._emit = emit
        # Named `_done`, NOT `_stop`: CPython <= 3.12's Thread defines an
        # internal `_stop()` method that join() -> _wait_for_tstate_lock()
        # calls on completion — an instance attribute of that name shadows
        # it and join() then calls the Event (TypeError). The heartbeat's
        # lesson (run_state.py) applies verbatim.
        self._done = threading.Event()
        self._lock = threading.Lock()

    def run(self) -> None:
        """Emit records until stopped; swallows its own errors (best-effort)."""
        while not self._done.wait(self._interval):
            try:
                rec = self._tracker.snapshot()
                rec["ts"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                rec["verdict"] = _classify(rec)
                line = "[LIVENESS] " + json.dumps(rec, separators=(",", ":"))
                if self._emit is not None:
                    self._emit(line)
                if self._file is not None:
                    with self._lock:
                        with open(self._file, "a", encoding="utf-8") as f:
                            f.write(line + "\n")
            except Exception:
                logger.debug("liveness emission failed", exc_info=True)

    def stop(self) -> None:
        """Signal the thread to exit and wait for it (bounded)."""
        self._done.set()
        self.join(timeout=5)