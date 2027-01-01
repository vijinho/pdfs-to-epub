"""C3: Calibre library push — no-CLI path returns False, never raises.

§F: the rc==0 duplicate distinction — calibredb add exits 0 on a duplicate
with an "already exist" notice, so the log must say "already in library"
there and "added" only for a genuine add.
"""

import logging
import subprocess

import pdfs_to_epub.calibre as calibre_mod
from pdfs_to_epub.calibre import push_to_library


def test_push_missing_epub_returns_false(tmp_path):
    assert push_to_library(tmp_path / "nope.epub") is False


def test_push_no_cli_returns_false(tmp_path, monkeypatch):
    """No calibre CLI resolvable -> False (never raises)."""
    monkeypatch.setattr("shutil.which", lambda *a, **k: None)
    epub = tmp_path / "book.epub"
    epub.write_bytes(b"PK")
    assert push_to_library(epub) is False


def _fake_add(monkeypatch, epub, library, stdout: str) -> None:
    """Patch the CLI resolution + the add call to report rc 0 with the given
    stdout; build the fixture pair (the library directory must exist — the
    push probes it before invoking the CLI)."""
    monkeypatch.setattr("shutil.which", lambda *a, **k: "/usr/bin/calibredb")
    monkeypatch.setattr(
        calibre_mod, "run_text",
        lambda cmd, timeout: subprocess.CompletedProcess([], 0, stdout, ""))
    epub.write_bytes(b"PK")
    library.mkdir(parents=True, exist_ok=True)


def test_push_duplicate_logs_already_in_library(tmp_path, monkeypatch, caplog):
    """§F: calibredb add exits 0 on a duplicate with an "already exist"
    notice — the rc==0 path logs "already in library" (not "added"); the
    return value stays True either way (the book is in the library)."""
    epub, library = tmp_path / "book.epub", tmp_path / "lib"
    _fake_add(monkeypatch, epub, library,
              "The following books were not added as they already exist in the "
              "database (see --duplicates option)")
    with caplog.at_level(logging.INFO, logger="pdfs_to_epub.calibre"):
        assert push_to_library(epub, library) is True
    assert "already in library" in caplog.text
    assert "Calibre: added" not in caplog.text


def test_push_fresh_add_logs_added(tmp_path, monkeypatch, caplog):
    """A genuine add (rc 0, no duplicate notice) logs "added" as before."""
    epub, library = tmp_path / "book.epub", tmp_path / "lib"
    _fake_add(monkeypatch, epub, library, "Book added in database")
    with caplog.at_level(logging.INFO, logger="pdfs_to_epub.calibre"):
        assert push_to_library(epub, library) is True
    assert "Calibre: added" in caplog.text
    assert "already in library" not in caplog.text
