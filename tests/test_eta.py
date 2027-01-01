"""Real tests for the pure ETA helpers."""
import pytest

from pdfs_to_epub.eta import (
    eta_seconds,
    format_eta,
    history_seconds_per_file,
    pre_run_seconds,
    rolling_avg,
    throughput_eta,
    tier_seconds_per_file,
)


def test_rolling_avg_empty():
    """Tests rolling avg empty."""
    assert rolling_avg([]) is None


def test_rolling_avg_uses_last_five():
    """Tests rolling avg uses last five."""
    assert rolling_avg([10, 10, 10, 10, 10, 100], 5) == 28.0  # last 5 = 10,10,10,10,100
    assert rolling_avg([1, 2, 3, 4, 5, 6], 5) == 4.0


def test_eta_seconds_remaining_zero():
    """Tests eta seconds remaining zero."""
    assert eta_seconds([1, 2], 0) == 0.0


def test_eta_seconds_unknown_without_data():
    """Tests eta seconds unknown without data."""
    assert eta_seconds([], 3) is None


def test_eta_seconds_scales_with_remaining():
    """Tests eta seconds scales with remaining."""
    assert eta_seconds([2.0] * 5, 3) == 6.0


# --- Throughput ETA (roadmap 138) -----------------------------------------

def test_throughput_eta_tracks_aggregate_rate():
    """10 completed in 100 s → rate 0.1/s; 5 remaining → 50 s."""
    assert throughput_eta(10, 100.0, 5) == 50.0


def test_throughput_eta_beats_rolling_average_under_parallelism():
    """Two 100-s books completing concurrently: the throughput ETA for 4
    remaining is 200 s while the rolling average (per-file wall times) would
    say 400 s — bursts finish faster than serial wall times imply (138)."""
    assert throughput_eta(2, 100.0, 4) == 200.0
    assert eta_seconds([100.0, 100.0], 4) == 400.0


def test_throughput_eta_unknown_without_measurement():
    """No completions or zero elapsed → None — best-effort contract, same
    as eta_seconds (callers show "unknown", never an error)."""
    assert throughput_eta(0, 100.0, 3) is None
    assert throughput_eta(2, 0.0, 3) is None


def test_throughput_eta_remaining_zero():
    """remaining <= 0 → 0.0, matching eta_seconds."""
    assert throughput_eta(3, 30.0, 0) == 0.0


def test_format_eta():
    """Tests format eta."""
    assert format_eta(None) == "ETA: —"
    assert format_eta(30) == "~30s"
    assert format_eta(120) == "~2.0 min"
    assert format_eta(7200) == "~2.0 h"


# --- Pre-run ETA (roadmap 39) --------------------------------------------

def test_pre_run_seconds_scales_and_refuses_empty():
    """Pre-run estimate scales with the queue; empty queue / zero rate → None."""
    assert pre_run_seconds(4, 16.0) == 64.0
    assert pre_run_seconds(0, 16.0) is None
    assert pre_run_seconds(4, 0) is None


def test_history_seconds_per_file():
    """History rate = wall/pdfs on this machine's rows, rolling window (roadmap 39)."""
    rows = [
        {"machine": "a", "wall_seconds": 40.0, "pdfs": 2},   # 20.0 s/file
        {"machine": "a", "wall_seconds": 30.0, "pdfs": 2},   # 15.0 s/file
        {"machine": "b", "wall_seconds": 90.0, "pdfs": 3},   # other machine — filtered
        {"machine": "a", "wall_seconds": 0.0, "pdfs": 0},    # unusable — skipped
    ]
    assert history_seconds_per_file(rows, machine="a") == 17.5   # (20+15)/2
    assert history_seconds_per_file(rows) == pytest.approx(21.666666, abs=1e-3)  # all machines
    assert history_seconds_per_file([], machine="a") is None     # no history — not an error
    assert history_seconds_per_file(rows, machine="c") is None   # no rows for this machine


def test_tier_seconds_per_file(monkeypatch):
    """Tier defaults: macOS 40 / ≥20 GB 16 / 12–20 GB 18 / else 30 (roadmap 39).

    Values are fleet-measured (2026-12-28): macOS forced-OCR 37.8–41.5 s/file,
    RX 7900 XTX 15.8–17.1 s/file.
    """
    import pdfs_to_epub.hardware as hw_mod
    import pdfs_to_epub.platform as plat_mod

    monkeypatch.setattr(plat_mod, "detect_platform", lambda: "linux")
    monkeypatch.setattr(hw_mod, "detect_vram_mb", lambda: 24576)
    assert tier_seconds_per_file() == 16.0
    monkeypatch.setattr(hw_mod, "detect_vram_mb", lambda: 16384)
    assert tier_seconds_per_file() == 18.0
    monkeypatch.setattr(hw_mod, "detect_vram_mb", lambda: 0)
    assert tier_seconds_per_file() == 30.0
    monkeypatch.setattr(plat_mod, "detect_platform", lambda: "macos")
    assert tier_seconds_per_file() == 40.0
