"""Real tests for the pure ETA helpers."""
from pdfs_to_epub.eta import eta_seconds, format_eta, rolling_avg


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


def test_format_eta():
    """Tests format eta."""
    assert format_eta(None) == "ETA: —"
    assert format_eta(30) == "~30s"
    assert format_eta(120) == "~2.0 min"
    assert format_eta(7200) == "~2.0 h"
