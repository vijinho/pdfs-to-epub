"""Real tests for pdfs_to_epub.progress (crash-resume status tracking)."""


from pdfs_to_epub.progress import (
    PROGRESS_FILE,
    VALID_STATUSES,
    load_failures,
    load_progress,
    save_progress,
    set_status,
)


def test_load_progress_missing_returns_empty(tmp_path):
    """Tests load progress missing returns empty."""
    assert load_progress(tmp_path) == {}


def test_save_and_load_round_trip(tmp_path):
    """Tests save and load round trip."""
    save_progress(tmp_path, {"/abs/a.pdf": "done", "/abs/b.pdf": "failed"})
    assert load_progress(tmp_path) == {"/abs/a.pdf": "done", "/abs/b.pdf": "failed"}


def test_load_progress_filters_invalid_statuses(tmp_path):
    """Tests load progress filters invalid statuses."""
    (tmp_path / PROGRESS_FILE).write_text(
        '{"pdfs": {"/a.pdf": "done", "/b.pdf": "bogus", "/c.pdf": "pending"}}')
    assert load_progress(tmp_path) == {"/a.pdf": "done", "/c.pdf": "pending"}


def test_load_progress_malformed_returns_empty(tmp_path):
    """Tests load progress malformed returns empty."""
    (tmp_path / PROGRESS_FILE).write_text("[not, a, dict]")
    assert load_progress(tmp_path) == {}


def test_set_status_records_and_overwrites(tmp_path):
    """Tests set status records and overwrites."""
    set_status(tmp_path, "/abs/a.pdf", "pending")
    set_status(tmp_path, "/abs/a.pdf", "done")
    assert load_progress(tmp_path) == {"/abs/a.pdf": "done"}


def test_set_status_ignores_invalid_status(tmp_path):
    """Tests set status ignores invalid status."""
    set_status(tmp_path, "/abs/a.pdf", "done")
    set_status(tmp_path, "/abs/a.pdf", "garbage")  # must not raise or overwrite
    assert load_progress(tmp_path) == {"/abs/a.pdf": "done"}


def test_all_valid_statuses_accepted(tmp_path):
    """Tests all valid statuses accepted."""
    assert VALID_STATUSES == {"pending", "done", "failed"}
    for i, status in enumerate(VALID_STATUSES):
        set_status(tmp_path, f"/p{i}.pdf", status)
    assert set(load_progress(tmp_path).values()) == VALID_STATUSES


def test_failed_status_records_reason(tmp_path):
    """Tests failed status records reason."""
    set_status(tmp_path, "/abs/a.pdf", "failed", "OCR boom")
    assert load_failures(tmp_path) == {"/abs/a.pdf": "OCR boom"}


def test_done_status_clears_reason(tmp_path):
    """Tests done status clears reason."""
    set_status(tmp_path, "/abs/a.pdf", "failed", "boom")
    set_status(tmp_path, "/abs/a.pdf", "done")
    assert load_failures(tmp_path) == {}


def test_save_progress_preserves_failures(tmp_path):
    """Tests save progress preserves failures."""
    set_status(tmp_path, "/abs/a.pdf", "failed", "boom")
    save_progress(tmp_path, {"/abs/a.pdf": "done"})  # must not wipe reasons
    assert load_failures(tmp_path) == {"/abs/a.pdf": "boom"}


def test_load_failures_missing_and_malformed_return_empty(tmp_path):
    """Tests load failures missing and malformed return empty."""
    assert load_failures(tmp_path) == {}
    (tmp_path / PROGRESS_FILE).write_text('{"pdfs": {}, "failures": [not, a, dict]}')
    assert load_failures(tmp_path) == {}


def test_set_status_failed_without_reason_records_nothing(tmp_path):
    """Tests set status failed without reason records nothing."""
    set_status(tmp_path, "/abs/a.pdf", "failed")
    assert load_failures(tmp_path) == {}
