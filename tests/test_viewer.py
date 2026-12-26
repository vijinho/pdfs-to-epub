"""Tests for the live progress TUI (pdfs_to_epub.viewer)."""
import json
import sys
from pathlib import Path

import pytest

from pdfs_to_epub.viewer import _short, _bar, render, watch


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
    out = capsys.readouterr().out
    assert "2" in out and "1" in out and "1" in out  # done/pending/failed
    assert "4 total" in out
    assert "OCR failed" in out
    assert "d.pdf" in out


def test_watch_once_returns_without_hanging(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda s: None)
    _write_progress(tmp_path, {"pdfs": {"/a.pdf": "done"}, "failures": {}, "timestamps": {}})
    watch(tmp_path, once=True)
    out = capsys.readouterr().out
    assert "1" in out
