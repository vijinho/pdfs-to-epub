"""Unit tests for the shared archive-path resolver (roadmap 113).

resolve_in_archive is the single canonical implementation both epub.py's
structural pass and corpus_verify.py's checks delegate to (the epub
superset convention: fragments/queries stripped, percent-decoding decoded).
"""

from pdfs_to_epub.archive_paths import resolve_in_archive


def test_exact_match_wins():
    """An exact entry name is returned as-is, ahead of any suffix match."""
    assert resolve_in_archive(
        "cover.xhtml", ["META-INF/cover.xhtml", "cover.xhtml"]) == "cover.xhtml"


def test_suffix_match_across_directory_boundary():
    """A path resolving across a directory boundary matches by suffix."""
    assert resolve_in_archive(
        "images/cover.png", ["META-INF/images/cover.png"]) == "META-INF/images/cover.png"


def test_fragment_and_query_stripped():
    """#fragment and ?query tails never defeat the match."""
    assert resolve_in_archive("text.xhtml#chapter", ["text.xhtml"]) == "text.xhtml"
    assert resolve_in_archive("text.xhtml?x=1", ["text.xhtml"]) == "text.xhtml"


def test_percent_encoding_decoded():
    """Percent-encoded entry references resolve against decoded names."""
    assert resolve_in_archive("my%20cover.xhtml", ["my cover.xhtml"]) == "my cover.xhtml"


def test_empty_target_is_none():
    """Empty and fragment-only targets resolve to None (nothing to match)."""
    assert resolve_in_archive("", ["text.xhtml"]) is None
    assert resolve_in_archive("#frag", ["text.xhtml"]) is None
    assert resolve_in_archive("   ", ["text.xhtml"]) is None


def test_no_match_is_none():
    """An absent entry resolves to None (the dangling/missing signal)."""
    assert resolve_in_archive("missing.xhtml", ["text.xhtml"]) is None


def test_normpath_applied():
    """./ and ../ segments are normalised before matching."""
    assert resolve_in_archive("./images/../cover.xhtml", ["cover.xhtml"]) == "cover.xhtml"