"""Liveness telemetry unit tests (roadmap 132).

Scenario coverage mirrors the spike selftest (validated live on both
backends before this module landed — see the liveness module docstring),
plus the anchor semantics the implementation added on top of the prototype:

- healthy progressing -> never frozen, busy, rate decidable (>=2 events),
- stalled book -> frozen once the windows pass (the huge-book trigger),
- slow-but-moving -> idle at worst, NEVER frozen (no false alarm),
- recovery after a stall -> progressing on the next response,
- no events -> no-data (the run's startup phase),
- a book anchored at dispatch that never completes a chunk -> frozen past
  the window (the prototype's pre-first-chunk blind spot, fixed by the
  anchor — the age term has no event to measure, so "no response inside
  it" holds trivially),
- a completed/failed book's anchor clears -> never frozen after completion,
- the emitter writes records to the status file AND through the emit seam
  (the [LIVENESS] prefix on both surfaces), swallows its own errors
  (best-effort — the heartbeat's contract).

Hermetic: the tracker scenarios drive a fake clock (no sleeping); the
emitter tests use the real clock with a short period.
"""

import json
import time
from typing import Any

from pdfs_to_epub.liveness import (
    LIVENESS_FILE_NAME,
    LivenessEmitter,
    LivenessTracker,
)


class FakeClock:
    """Injectable clock: advances only when the test advances it."""

    def __init__(self) -> None:
        """Start at an arbitrary anchor (irrelevant — only deltas count)."""
        self.t = 1000000.0

    def __call__(self) -> float:
        """The current fake timestamp."""
        return self.t

    def advance(self, minutes: float) -> None:
        """Move the clock forward."""
        self.t += minutes * 60.0


def _tracker(clock: FakeClock) -> LivenessTracker:
    """Build a tracker on the fake clock with the spike-validated windows
    (busy 3 / frozen 5 / rate 10 min — the prototype's tuning, scaled from
    production so scenarios stay short)."""
    return LivenessTracker(busy_min=3.0, frozen_min=5.0,
                           rate_window_min=10.0, now=clock)


def test_healthy_progressing_never_frozen():
    """Scenario (a): events every 2 min — busy, never frozen, rate decidable."""
    clock = FakeClock()
    t = _tracker(clock)
    t.note_book_start("Healthy Book.pdf")
    for i in range(3):
        clock.advance(2.0)
        t.note_chunk("Healthy Book.pdf", (i + 1) * 25, 300)
    assert t.verdict() == "progressing"
    rec = t.snapshot()
    assert rec["server_busy"] is True
    assert rec["frozen"] is False
    assert rec["book"] == "Healthy Book.pdf"
    assert rec["pages_done"] == 75 and rec["pages_total"] == 300
    assert rec["pages_per_min"] is not None and rec["pages_per_min"] > 0


def test_stalled_book_reads_frozen():
    """Scenario (b): 7 min of silence (frozen window 5 min) — frozen fires,
    busy flips false; the record carries the trigger's inputs."""
    clock = FakeClock()
    t = _tracker(clock)
    t.note_book_start("Big Book.pdf")
    for i in range(2):
        clock.advance(2.0)
        t.note_chunk("Big Book.pdf", (i + 1) * 25, 900)
    clock.advance(7.0)
    assert t.verdict() == "frozen"
    rec = t.snapshot()
    assert rec["last_response_age_min"] is not None
    assert rec["last_response_age_min"] > 5.0
    assert rec["in_flight_min"] is not None
    assert rec["in_flight_min"] > 5.0
    assert rec["server_busy"] is False


def test_slow_but_moving_never_frozen():
    """Scenario (c): an event every 4 min — idle at worst (age past the busy
    window 3 min), NEVER frozen (age under the frozen window 5 min). A slow
    book under contention is not a false alarm (the M1 machine live case)."""
    clock = FakeClock()
    t = _tracker(clock)
    t.note_book_start("Slow Book.pdf")
    clock.advance(4.0)
    t.note_chunk("Slow Book.pdf", 25, 300)
    clock.advance(4.0)
    t.note_chunk("Slow Book.pdf", 30, 300)
    clock.advance(4.0)  # age 4 min: > busy window (3), < frozen window (5)
    assert t.verdict() == "idle"
    rec = t.snapshot()
    assert rec["frozen"] is False
    assert rec["server_busy"] is False
    # The in-flight book is still the frozen candidate on age alone — the
    # anchor is past the window; only the age term keeps it out of frozen.
    assert rec["in_flight_min"] is not None and rec["in_flight_min"] > 5.0


def test_recovery_after_stall():
    """Scenario (d): frozen, then a response lands — progressing again."""
    clock = FakeClock()
    t = _tracker(clock)
    t.note_book_start("Recover Book.pdf")
    clock.advance(2.0)
    t.note_chunk("Recover Book.pdf", 25, 300)
    clock.advance(7.0)
    assert t.verdict() == "frozen"
    clock.advance(1.0)
    t.note_chunk("Recover Book.pdf", 50, 300)
    assert t.verdict() == "progressing"
    assert t.snapshot()["frozen"] is False


def test_no_data_before_any_event():
    """Scenario (e): a fresh tracker — no-data, all-None record (the run's
    startup phase; a single-dispatch failure before any chunk reads the
    same — the CUDA box first-attempt failure case)."""
    clock = FakeClock()
    t = _tracker(clock)
    assert t.verdict() == "no-data"
    rec = t.snapshot()
    assert rec["book"] is None
    assert rec["pages_done"] is None
    assert rec["server_busy"] is False
    assert rec["frozen"] is False


def test_anchored_book_without_chunks_reads_frozen():
    """The prototype's blind spot, fixed by the anchor: a book wedged BEFORE
    its first chunk boundary (no event ever recorded) still reads frozen
    past the window — "no response inside it" holds trivially."""
    clock = FakeClock()
    t = _tracker(clock)
    t.note_book_start("Wedged Book.pdf")
    clock.advance(6.0)
    assert t.verdict() == "frozen"
    rec = t.snapshot()
    assert rec["last_response_age_min"] is None  # no response ever landed
    assert rec["in_flight_min"] == 6.0
    assert rec["book"] == "Wedged Book.pdf"
    assert rec["pages_done"] is None


def test_completed_book_never_reads_frozen():
    """note_book_done clears the anchor: a completed (or failed) book is not
    stuck — long silence after completion reads idle, never frozen, and the
    in-flight field goes None (the next book anchors fresh at its dispatch).
    The completed book's last event still shows (throughput memory)."""
    clock = FakeClock()
    t = _tracker(clock)
    t.note_book_start("Done Book.pdf")
    clock.advance(2.0)
    t.note_chunk("Done Book.pdf", 25, 100)
    t.note_book_done("Done Book.pdf")
    clock.advance(50.0)  # long silence after completion
    rec = t.snapshot()
    assert rec["frozen"] is False
    assert rec["in_flight_min"] is None  # no book in flight
    assert t.verdict() == "idle"
    assert rec["pages_done"] == 25  # the last event's counters remain


def test_liveness_file_name():
    """The status-file name is a constant (hidden — like .progress.json);
    run_state composes it under the output root."""
    assert LIVENESS_FILE_NAME == ".liveness.jsonl"


def test_emitter_records_to_file_and_emit_seam(tmp_path):
    """The emitter appends one [LIVENESS] JSON record per interval to the
    status file AND emits the same line through the emit seam; records carry
    the ts + verdict fields the watchdog reads."""
    status = tmp_path / LIVENESS_FILE_NAME
    emit_lines: list[str] = []
    tracker = LivenessTracker()  # real clock — production windows
    tracker.note_book_start("b.pdf")
    tracker.note_chunk("b.pdf", 25, 100)
    emitter = LivenessEmitter(tracker, status, 0.05, emit_lines.append)
    emitter.start()
    time.sleep(0.25)  # a few records land
    emitter.stop()
    assert not emitter.is_alive()
    lines = status.read_text(encoding="utf-8").strip().splitlines()
    assert lines  # records were written
    for line in lines:
        assert line.startswith("[LIVENESS] ")
        rec = json.loads(line[len("[LIVENESS] "):])
        assert rec["verdict"] in ("no-data", "progressing", "idle", "frozen")
        assert rec["ts"]
        assert rec["book"] == "b.pdf"
    assert any(line.startswith("[LIVENESS] ") for line in emit_lines)


def test_emitter_swallows_its_own_errors():
    """Best-effort contract (the heartbeat's): a raising tracker never kills
    the emitter — it stays alive and emits nothing."""

    class RaisingTracker(LivenessTracker):
        """Test helper: a tracker whose snapshot always raises."""

        def snapshot(self) -> dict[str, Any]:
            """Raise instead of recording."""
            raise RuntimeError("boom")

    emit_lines: list[str] = []
    emitter = LivenessEmitter(RaisingTracker(), None, 0.02, emit_lines.append)
    emitter.start()
    time.sleep(0.1)
    assert emitter.is_alive()  # survived the raising snapshot
    assert emit_lines == []
    emitter.stop()