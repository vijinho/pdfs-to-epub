"""C3: Calibre library push — no-CLI path returns False, never raises."""

from pdfs_to_epub.calibre import push_to_library


def test_push_missing_epub_returns_false(tmp_path):
    assert push_to_library(tmp_path / "nope.epub") is False


def test_push_no_cli_returns_false(tmp_path, monkeypatch):
    """No calibre CLI resolvable -> False (never raises)."""
    monkeypatch.setattr("shutil.which", lambda *a, **k: None)
    epub = tmp_path / "book.epub"
    epub.write_bytes(b"PK")
    assert push_to_library(epub) is False
