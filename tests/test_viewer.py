"""Tests for the live progress TUI (pdfs_to_epub.viewer)."""
import json
import re

from pdfs_to_epub.viewer import _bar, _short, render, watch

_ANSI = re.compile(r"\x1b\[[0-9;]*m")  # strip colour codes so counts can be pinned as plain text


def _write_progress(tmp_path, data):
    (tmp_path / ".progress.json").write_text(json.dumps(data))


def test_short_absolute_key(tmp_path):
    out = _short("/abs/path/book.pdf")
    assert out == "book.pdf"


def test_bar_empty_total():
    assert _bar(0, 0) == "░" * 40


def test_bar_full():
    assert _bar(10, 10) == "█" * 40


def test_render_counts_and_failure(tmp_path, capsys):
    _write_progress(tmp_path, {
        "pdfs": {"/a.pdf": "done", "/b.pdf": "done", "/c.pdf": "pending", "/d.pdf": "failed"},
        "failures": {"/d.pdf": "OCR failed"},
        "timestamps": {"/d.pdf": {"created_at": "2026-12-26T14:00:00+00:00",
                                "finished_at": "2026-12-26T14:05:00+00:00"}},
    })
    render(tmp_path)
    out = _ANSI.sub("", capsys.readouterr().out)
    # Pin the full count line — done/pending/failed/total together (the
    # bare "1" in "2" style checks would pass on almost any output).
    assert "2 done / 1 pending / 1 failed / 4 total" in out
    assert "OCR failed" in out
    assert "d.pdf" in out


def test_watch_once_returns_without_hanging(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    _write_progress(tmp_path, {"pdfs": {"/a.pdf": "done"}, "failures": {}, "timestamps": {}})
    watch(tmp_path, once=True)
    out = _ANSI.sub("", capsys.readouterr().out)
    assert "1 done" in out  # the watch loop renders the same count line
