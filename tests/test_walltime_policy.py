"""Hermetic tests for the per-book wall-time cap (roadmap 89 — --max-hours).

A single book's extraction can block the serial queue for hours; this item
bounds the whole attempt (3 h default, always-on) independently of the
per-call (B45/B99) budgets. Pins:

- ``walltime_policy`` units: DEFAULT_MAX_HOURS, make_deadline (0 disables),
  abandon_retry_due truth table, WallTimeAbandoned type.
- ``progress``: record_abandonment / load_abandon_caps round-trip, the
  abandon_caps section surviving other writers, numeric-only validation,
  legacy-key normalization, and the manager-kill semantics (NO retry event).
- ``surya_worker``: the effective subprocess timeout is the tighter of the
  per-call budget and the remaining wall time; a wall-bound timeout raises
  WallTimeAbandoned, a per-call timeout stays a normal failure (None), and a
  spent cap raises before the call.
- ``pipeline``: process_pdf -> status "abandoned"; run_single_pdf re-raises;
  run_full_pipeline -> {"success": False, "abandoned": True}.
"""

import subprocess
import time

import pytest
from helpers import fake_backend, touch_pdf

import pdfs_to_epub.surya_worker as surya_worker
from pdfs_to_epub.pipeline import process_pdf, run_full_pipeline, run_single_pdf
from pdfs_to_epub.progress import (
    PROGRESS_FILE,
    _normalize_legacy_keys,
    load_abandon_caps,
    load_failures,
    load_progress,
    load_retry_attempts,
    load_timestamps,
    record_abandonment,
    save_page_counts,
    set_epub_done,
)
from pdfs_to_epub.walltime_policy import (
    DEFAULT_MAX_HOURS,
    WallTimeAbandoned,
    abandon_retry_due,
    make_deadline,
)

# One-page OCR result shared by the integration tests (the worker only needs
# a parseable results.json to reach the Markdown stage).
_ONE_PAGE_RESULTS = {
    "big": [{"page": 1, "blocks": [
        {"label": "text", "reading_order": 0, "confidence": 0.9, "html": "hello"}]}],
}


# ── Policy units ─────────────────────────────────────────────────────────────


def test_default_max_hours_is_three():
    """The always-on default cap is 3 hours (roadmap 89 decision)."""
    assert DEFAULT_MAX_HOURS == 3.0


def test_make_deadline_bounds_positive_caps_only():
    """make_deadline: positive cap -> now + N hours; 0/negative -> None."""
    now = time.time()
    dl = make_deadline(3.0)
    assert dl is not None and now + 3 * 3600 - 1 <= dl <= now + 3 * 3600 + 1
    assert make_deadline(0) is None   # --max-hours 0 disables the cap
    assert make_deadline(-1) is None  # defensive: negative also off


def test_abandon_retry_due_truth_table():
    """Only a strictly higher current cap (or the disabled cap) re-attempts."""
    assert abandon_retry_due(3.0, 3.0) is False   # same cap -> defer
    assert abandon_retry_due(2.0, 3.0) is False   # lower cap -> defer
    assert abandon_retry_due(4.0, 3.0) is True    # raised cap -> re-attempt
    assert abandon_retry_due(0.0, 3.0) is True    # disabled -> re-attempt
    assert abandon_retry_due(-1.0, 3.0) is True   # defensive
    assert abandon_retry_due(3.0, 2.5) is True    # recorded below current -> due


def test_wall_time_abandoned_is_an_exception():
    """WallTimeAbandoned is a plain Exception subclass (callers catch it)."""
    assert issubclass(WallTimeAbandoned, Exception)


# ── Progress storage ─────────────────────────────────────────────────────────


def test_record_abandonment_round_trip(tmp_path):
    """Roadmap 89: record_abandonment sets status "abandoned" + the cap in
    abandon_caps + a reason + the terminal stamp; load_abandon_caps reads it
    back. NO retry event (the manager-kill semantics — item 88 untouched)."""
    record_abandonment(tmp_path, "a.pdf", DEFAULT_MAX_HOURS)
    assert load_progress(tmp_path) == {"a.pdf": "abandoned"}
    assert load_abandon_caps(tmp_path) == {"a.pdf": 3.0}
    assert "wall-time cap" in load_failures(tmp_path)["a.pdf"]
    assert load_timestamps(tmp_path)["a.pdf"]["finished_at"]  # terminal stamp
    assert load_retry_attempts(tmp_path) == {}                # no retry event


def test_abandon_caps_survive_other_writers(tmp_path):
    """Roadmap 89 + 70 convention: the abandon_caps section is listed in
    _read_all, so every other writer preserves it."""
    record_abandonment(tmp_path, "a.pdf", 3.0)
    save_page_counts(tmp_path, {"a.pdf": 100})
    set_epub_done(tmp_path, "a.pdf", True)
    assert load_abandon_caps(tmp_path) == {"a.pdf": 3.0}


def test_abandon_caps_filters_non_numeric(tmp_path):
    """_read_all keeps only numeric caps — a corrupt value drops, the rest
    survive (the same validation convention as page_counts/retry_attempts)."""
    (tmp_path / PROGRESS_FILE).write_text(
        '{"abandon_caps": {"a.pdf": 3.0, "b.pdf": "bogus", "c.pdf": true}}')
    assert load_abandon_caps(tmp_path) == {"a.pdf": 3.0}


def test_load_abandon_caps_missing_file_empty(tmp_path):
    """A missing or corrupt file yields an empty map — every key reads as
    no recorded cap (the resume re-attempts it, bounded by the current cap)."""
    assert load_abandon_caps(tmp_path) == {}
    (tmp_path / PROGRESS_FILE).write_text("[not, a, dict]")
    assert load_abandon_caps(tmp_path) == {}


def test_normalize_legacy_keys_rewrites_abandon_caps(tmp_path):
    """Roadmap 64 + 89: absolute keys under the source root are rewritten
    to the portable relative form in the abandon_caps section too."""
    from pathlib import Path

    data = {"pdfs": {}, "failures": {}, "timestamps": {}, "epub_done": {},
            "page_counts": {}, "retry_attempts": {}, "abandon_caps": {"/abs/a.pdf": 3.0}}
    assert _normalize_legacy_keys(data, Path("/abs")) is True
    assert data["abandon_caps"] == {"a.pdf": 3.0}


# ── surya enforcement ────────────────────────────────────────────────────────


def _timeout_raising_fake(seen_kw=None):
    """Build a _run_ocr_subprocess fake that always times out (records kwargs).

    The fake exercises the timeout classification in run_surya_single: a
    wall-bound TimeoutExpired becomes WallTimeAbandoned; a per-call one is a
    normal failure (None).
    """
    def fake(cmd, env, pdf_name, timeout=3600, health_probe=None):
        """Test helper: fake — record the timeout and raise TimeoutExpired."""
        if seen_kw is not None:
            seen_kw.append({"timeout": timeout})
        raise subprocess.TimeoutExpired(cmd, timeout)
    return fake


def _plan_400_pages(monkeypatch):
    """Inject a 400-page OCR plan (base timeout 6000 s) + the fake binary."""
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: "/fake/surya_ocr")
    monkeypatch.setattr(
        surya_worker, "_plan_pages",
        lambda pdf_path, page_range, force_ocr: ({p: "ocr" for p in range(1, 401)}, set()))


def test_wall_bound_timeout_raises_abandonment(tmp_path, monkeypatch):
    """Roadmap 89: when the remaining wall time is tighter than the per-call
    budget it binds — the subprocess gets the wall time, and its timeout is
    an abandonment (WallTimeAbandoned), not a normal failure."""
    pdf = touch_pdf(tmp_path / "big.pdf")
    out = tmp_path / "out"
    _plan_400_pages(monkeypatch)
    seen_kw: list = []
    monkeypatch.setattr(surya_worker, "_run_ocr_subprocess", _timeout_raising_fake(seen_kw))
    deadline = time.time() + 60  # 60 s remaining vs the 6000 s per-call budget
    with pytest.raises(WallTimeAbandoned):
        surya_worker.run_surya_single(pdf, out, 1, 96, 4, deadline=deadline)
    # The effective timeout is the tighter (wall) budget — never the full one.
    assert seen_kw[0]["timeout"] == pytest.approx(60, abs=2)


def test_per_call_timeout_stays_a_failure(tmp_path, monkeypatch):
    """Roadmap 89 + B99: when the wall time is looser than the per-call
    budget, the per-call timeout is a normal failure (None — it consumes a
    retry), and the subprocess gets the untouched per-call budget (roadmap
    97: the budget is per-chunk — the floor binds at 25 pages)."""
    pdf = touch_pdf(tmp_path / "big.pdf")
    out = tmp_path / "out"
    _plan_400_pages(monkeypatch)
    seen_kw: list = []
    monkeypatch.setattr(surya_worker, "_run_ocr_subprocess", _timeout_raising_fake(seen_kw))
    deadline = time.time() + 100000  # wall time far above the per-chunk budget
    md = surya_worker.run_surya_single(pdf, out, 1, 96, 4, deadline=deadline)
    assert md is None                # normal failure — no abandonment
    assert seen_kw[0]["timeout"] == 3600.0  # the per-chunk budget, untouched


def test_spent_cap_raises_before_the_call(tmp_path, monkeypatch):
    """Roadmap 89: a cap already spent at the call site raises
    WallTimeAbandoned without spawning the subprocess."""
    pdf = touch_pdf(tmp_path / "big.pdf")
    out = tmp_path / "out"
    _plan_400_pages(monkeypatch)
    seen_kw: list = []
    monkeypatch.setattr(surya_worker, "_run_ocr_subprocess", _timeout_raising_fake(seen_kw))
    deadline = time.time() - 1  # already spent
    with pytest.raises(WallTimeAbandoned):
        surya_worker.run_surya_single(pdf, out, 1, 96, 4, deadline=deadline)
    assert seen_kw == []  # the subprocess never ran


# ── Pipeline ─────────────────────────────────────────────────────────────────


def test_process_pdf_reports_abandonment(tmp_path):
    """Roadmap 89: a backend abandonment surfaces as status "abandoned" —
    not "failed" (the caller records it with no retry event)."""
    pdf = touch_pdf(tmp_path / "book.pdf")
    out = tmp_path / "out"
    result = process_pdf(pdf, tmp_path, out, 1, 96, 4, False,
                         backend=fake_backend(run_error=WallTimeAbandoned("cap")))
    assert result["status"] == "abandoned"
    assert "cap" in result["error"]


def test_run_single_pdf_propagates_abandonment(tmp_path):
    """Roadmap 89: run_single_pdf re-raises WallTimeAbandoned (the GUI worker
    catches it and records the abandonment) instead of returning None."""
    pdf = touch_pdf(tmp_path / "book.pdf")
    out = tmp_path / "out"
    with pytest.raises(WallTimeAbandoned):
        run_single_pdf(pdf, out, 4, 96, 2,
                       backend=fake_backend(run_error=WallTimeAbandoned("cap")))


def test_run_full_pipeline_reports_abandonment(tmp_path):
    """Roadmap 89: run_full_pipeline marks an abandonment in the result dict
    ({"abandoned": True}) instead of a plain OCR failure."""
    pdf = touch_pdf(tmp_path / "book.pdf")
    out = tmp_path / "out"
    result = run_full_pipeline(pdf, out, 4, 96, 2,
                               backend=fake_backend(run_error=WallTimeAbandoned("cap")))
    assert result["success"] is False
    assert result["abandoned"] is True
    assert "cap" in result["error"]