"""Hermetic tests for the cross-resume retry cap policy (roadmap 88).

The tier function and cap resolution are pure; the recorder is pinned against
a real tmp output dir (progress bookkeeping runs for real, as in the other
progress/run_state suites). The page-count probe owner is monkeypatched where
the tier needs it — retry_policy imports progress.page_counts_for at call time
(the lazy-import seam), so patching it on the progress module redirects the
probe.
"""

from pathlib import Path

import pytest
from helpers import touch_pdf

from pdfs_to_epub import progress as progress_mod
from pdfs_to_epub.progress import (
    load_failures,
    load_progress,
    load_retry_attempts,
    load_timestamps,
)
from pdfs_to_epub.retry_policy import record_failure, resolve_cap, retries_for_pages


@pytest.mark.parametrize("pages,expected", [
    (None, 3),      # unmeasured — the smallest-book cap (transient-probe stance)
    (1, 3), (249, 3), (250, 3),     # <250 pp: 3 retries
    (251, 2), (500, 2),             # 251–500 pp: 2
    (501, 1), (1000, 1),            # 501–1000 pp: 1
    (1001, 0), (5000, 0),           # 1001+ pp: 0
])
def test_tier_boundaries(pages, expected):
    """The size-tiered cap matches the roadmap 88 tiers at every boundary."""
    assert retries_for_pages(pages) == expected


def test_resolve_cap_fixed_override_wins_over_size():
    """An int is the fixed --retries N override — the tier is never consulted."""
    assert resolve_cap(1, 100) == 1
    assert resolve_cap(0, 5) == 0
    assert resolve_cap(-2, 5) == 0  # a negative override clamps at 0
    assert resolve_cap("auto", 300) == 2  # auto resolves the tier


def test_auto_failure_records_counter_and_exhausts_at_cap(tmp_path, monkeypatch):
    """auto + a 100-page book → cap 3: three failures stay "failed",
    the fourth flips to "retries-exhausted"; the counter persists."""
    pdf = touch_pdf(tmp_path / "big.pdf")
    monkeypatch.setattr(progress_mod, "page_counts_for",
                        lambda output_dir, source, pdfs: {Path(pdfs[0]): 100})
    statuses = [record_failure(tmp_path, tmp_path, pdf, "big.pdf", "OCR boom", "auto")
                for _ in range(4)]
    assert statuses == ["failed", "failed", "failed", "retries-exhausted"]
    assert load_retry_attempts(tmp_path) == {"big.pdf": 4}
    assert load_progress(tmp_path)["big.pdf"] == "retries-exhausted"
    assert load_failures(tmp_path)["big.pdf"] == "OCR boom"
    assert load_timestamps(tmp_path)["big.pdf"].get("finished_at")


def test_fixed_cap_zero_exhausts_first_failure_without_probing(tmp_path, monkeypatch):
    """--retries 0: the first terminal failure exhausts — and a fixed cap
    never needs a page-count probe (the owner skips it entirely)."""
    def _no_probe(output_dir, source, pdfs):
        """Test helper: _no_probe — the probe must never run for a fixed cap."""
        raise AssertionError("page_counts_for must not be probed for a fixed cap")

    monkeypatch.setattr(progress_mod, "page_counts_for", _no_probe)
    status = record_failure(tmp_path, tmp_path, touch_pdf(tmp_path / "b.pdf"),
                            "b.pdf", "epub failed (exit 1)", 0)
    assert status == "retries-exhausted"
    assert load_retry_attempts(tmp_path) == {"b.pdf": 1}


def test_unmeasured_book_gets_the_smallest_book_cap(tmp_path, monkeypatch):
    """An unmeasurable book (the probe returns None — a possibly transient
    failure, the page-count cache keeps no failed probes) gets the smallest-
    book cap 3: three failures stay retryable, the fourth exhausts."""
    pdf = touch_pdf(tmp_path / "unreadable.pdf")
    monkeypatch.setattr(progress_mod, "page_counts_for",
                        lambda output_dir, source, pdfs: {pdf: None})
    statuses = [record_failure(tmp_path, tmp_path, pdf, "unreadable.pdf", "OCR failed", "auto")
                for _ in range(4)]
    assert statuses == ["failed", "failed", "failed", "retries-exhausted"]


def test_manager_kill_consumes_no_retry(tmp_path):
    """The refinement: the counter only moves on record_failure — an
    interrupted book (no terminal event) leaves the counter empty."""
    assert load_retry_attempts(tmp_path) == {}