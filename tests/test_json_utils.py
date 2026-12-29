"""Real tests for pdfs_to_epub.json_utils (load_json / save_json / emit_json)."""

import json

from pdfs_to_epub.json_utils import emit_json, load_json, save_json


def test_load_json_missing_returns_default(tmp_path):
    """Tests load json missing returns default."""
    assert load_json(tmp_path / "nope.json", default={"a": 1}) == {"a": 1}


def test_load_json_parses_valid_file(tmp_path):
    """Tests load json parses valid file."""
    f = tmp_path / "ok.json"
    f.write_text('{"total": 4, "pdfs": {}}')
    assert load_json(f) == {"total": 4, "pdfs": {}}


def test_load_json_malformed_returns_default(tmp_path):
    """Tests load json malformed returns default."""
    f = tmp_path / "bad.json"
    f.write_text("{ not json")
    assert load_json(f, default=[]) == []


def test_save_json_creates_parents_and_writes_json(tmp_path):
    """Tests save json creates parents and writes json."""
    f = tmp_path / "deep" / "nested" / "data.json"
    save_json(f, {"x": 42})
    assert json.loads(f.read_text()) == {"x": 42}


def test_save_json_swallows_errors(tmp_path):
    # A path whose parent is a *file* cannot be created — must not raise
    """Tests save json swallows errors."""
    f = tmp_path / "file"
    f.write_text("x")
    save_json(f / "child.json", {"y": 1})  # should not raise
    # The failure leaves nothing behind — no partial file, no stale tmp.
    assert not (f / "child.json").exists()
    assert not (f / "child.json.tmp").exists()


def test_emit_json_prints_one_line_json(capsys):
    """Tests emit json prints one line json."""
    emit_json({"a": [1, 2]})
    out = capsys.readouterr().out.strip()
    assert json.loads(out) == {"a": [1, 2]}
    assert "\n" not in out  # single line
