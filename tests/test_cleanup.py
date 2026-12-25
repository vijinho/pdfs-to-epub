"""Unit tests for cleanup.delete_intermediate_markdown (B-fix: EPUBs survive)."""

from pdfs_to_epub.cleanup import delete_intermediate_markdown


def _layout(tmp_path, stem, with_epub=True):
    folder = tmp_path / "out" / stem
    folder.mkdir(parents=True)
    md = folder / f"{stem}.md"
    md.write_text("# x", encoding="utf-8")
    epub = folder / f"{stem}.epub"
    if with_epub:
        epub.write_bytes(b"fake-epub")
    return md, epub if with_epub else None


def test_deletes_only_markdown_and_keeps_epub(tmp_path):
    """EPUBs/covers in the same <stem> folder must survive the cleanup."""
    md, epub = _layout(tmp_path, "book")
    assert delete_intermediate_markdown([md]) == 1
    assert not md.exists()
    assert epub.exists()  # the bug: whole folder was rmtree'd
    assert md.parent.exists()  # non-empty folder is left alone


def test_empty_stem_folder_removed(tmp_path):
    """A folder left empty after deletion is rmdir'd."""
    md, _ = _layout(tmp_path, "bare", with_epub=False)
    assert delete_intermediate_markdown([md]) == 1
    assert not md.parent.exists()


def test_missing_and_duplicate_paths_are_tolerated(tmp_path):
    """Missing files and duplicated paths do not error out."""
    md, epub = _layout(tmp_path, "dup")
    assert delete_intermediate_markdown([md, md, tmp_path / "nope.md"]) == 1
    assert epub.exists()
