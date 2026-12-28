"""Real tests for pdfs_to_epub.progress (crash-resume status tracking)."""


from pdfs_to_epub.progress import (
    PROGRESS_FILE,
    VALID_STATUSES,
    ProgressStore,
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


def test_set_status_stamps_timestamps(tmp_path):
    """pending stamps created_at; done stamps finished_at; re-pending clears finished_at."""
    from pdfs_to_epub.progress import load_timestamps, set_status
    set_status(tmp_path, "k", "pending")
    ts = load_timestamps(tmp_path)
    assert "created_at" in ts["k"] and "finished_at" not in ts["k"]
    set_status(tmp_path, "k", "done")
    ts = load_timestamps(tmp_path)
    assert "finished_at" in ts["k"]
    set_status(tmp_path, "k", "pending")
    ts = load_timestamps(tmp_path)
    assert ts["k"].get("finished_at") is None


def test_stale_done_keys_flags_missing_timestamp(tmp_path):
    """done-marked key without finished_at is stale (treated untracked)."""
    # Simulate a pre-v2 progress file: pdfs but no timestamps.
    import json

    from pdfs_to_epub.progress import stale_done_keys
    (tmp_path / ".progress.json").write_text(json.dumps({"pdfs": {"k1": "done"}, "failures": {}}))
    assert stale_done_keys(tmp_path, {"k1": "done"}) == {"k1"}


def test_stale_done_keys_clean_when_finished_at_present(tmp_path):
    """done-marked with finished_at is not stale."""
    from pdfs_to_epub.progress import set_status, stale_done_keys
    set_status(tmp_path, "k", "pending")
    set_status(tmp_path, "k", "done")
    assert stale_done_keys(tmp_path, {"k": "done"}) == set()


def test_progress_store_set_save_roundtrip(tmp_path):
    """ProgressStore: set() stages flips in memory; save() persists them.

    Pins the store contract: invalid statuses ignored, failed records the
    reason, any other status clears it, and nothing reaches disk until save().
    """
    store = ProgressStore(tmp_path)
    store.set("/a.pdf", "done")
    store.set("/b.pdf", "failed", reason="OCR failed")
    store.set("/c.pdf", "bogus")  # invalid status ignored — not staged
    assert store.status("/a.pdf") == "done"
    assert store.status("/c.pdf") is None
    assert load_progress(tmp_path) == {}  # nothing persisted before save()

    store.save()
    assert load_progress(tmp_path) == {"/a.pdf": "done", "/b.pdf": "failed"}
    assert load_failures(tmp_path) == {"/b.pdf": "OCR failed"}

    # A failed→done flip clears the recorded reason on the next save.
    store.set("/b.pdf", "done")
    store.save()
    assert load_failures(tmp_path) == {}


def test_progress_store_save_merges_concurrent_writes(tmp_path):
    """save() re-reads under lock — flips made by other writers since init survive."""
    store = ProgressStore(tmp_path)
    store.set("/a.pdf", "done")
    set_status(tmp_path, "/b.pdf", "done")  # another writer, after this store was created
    store.save()
    loaded = load_progress(tmp_path)
    assert loaded == {"/a.pdf": "done", "/b.pdf": "done"}  # neither clobbered
