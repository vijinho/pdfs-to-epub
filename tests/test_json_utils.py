"""Real tests for pdfs_to_epub.json_utils (load_json / save_json / emit_json)."""

import json

import pdfs_to_epub.json_utils as json_utils
from pdfs_to_epub.json_utils import (
    atomic_replace,
    emit_json,
    load_json,
    save_json,
)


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


# ── Crash durability opt-in (roadmap 121) ────────────────────────────────────


def test_atomic_replace_default_never_fsyncs(tmp_path, monkeypatch):
    """Roadmap 121: fsync defaults off — the non-fsync path keeps the
    original mechanics (write_text + os.replace) and never fsyncs."""
    calls = []
    monkeypatch.setattr(json_utils.os, "fsync", lambda fd: calls.append(fd))
    tmp = tmp_path / "t.tmp"
    atomic_replace(tmp, tmp_path / "out.json", '{"a": 1}')
    assert json.loads((tmp_path / "out.json").read_text()) == {"a": 1}
    assert calls == []


def test_atomic_replace_fsync_orders_file_before_rename(tmp_path, monkeypatch):
    """Roadmap 121: fsync=True fsyncs the file BEFORE the rename and the
    parent directory AFTER it — the recorded durability sequence (the data
    must be on disk before the directory entry points at it; the rename
    itself must persist)."""
    events = []
    monkeypatch.setattr(json_utils.os, "fsync",
                        lambda fd: events.append("fsync"))
    real_replace = json_utils.os.replace

    def spy_replace(a, b):
        events.append("replace")
        return real_replace(a, b)

    monkeypatch.setattr(json_utils.os, "replace", spy_replace)
    tmp = tmp_path / "t.tmp"
    atomic_replace(tmp, tmp_path / "out.json", '{"a": 1}', fsync=True)
    assert json.loads((tmp_path / "out.json").read_text()) == {"a": 1}
    assert events == ["fsync", "replace", "fsync"]


def test_save_json_fsync_forwards(tmp_path, monkeypatch):
    """Roadmap 121: save_json forwards the opt-in to atomic_replace (the
    done-mark writers reach it through progress._atomic_save)."""
    calls = []
    monkeypatch.setattr(json_utils.os, "fsync", lambda fd: calls.append(fd))
    save_json(tmp_path / "d.json", {"x": 1}, fsync=True)
    assert len(calls) == 2  # file fsync + directory fsync
    calls.clear()
    save_json(tmp_path / "d2.json", {"x": 1})
    assert calls == []  # default stays off


def test_fsync_file_and_dir_helpers(tmp_path, monkeypatch):
    """Roadmap 121: the binary-write helpers fsync once each — the file
    helper on the file, the dir helper on its parent."""
    calls = []
    monkeypatch.setattr(json_utils.os, "fsync", lambda fd: calls.append(fd))
    f = tmp_path / "f.bin"
    f.write_bytes(b"zipdata")
    json_utils.fsync_file(f)
    assert len(calls) == 1
    json_utils.fsync_dir(f)
    assert len(calls) == 2
