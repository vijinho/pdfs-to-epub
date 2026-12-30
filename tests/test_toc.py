"""B1: toc.chapterize demotes non-chapter headings to keep TOC tight."""

from pdfs_to_epub.toc import chapterize


def test_most_frequent_headings_kept_as_chapters():
    text = "# Alpha\n\nbody\n\n# Beta\n\nbody\n\n# Alpha\n\nbody\n\n# Beta\n\nbody\n"
    out = chapterize(text, max_chapters=2)
    assert "# Alpha" in out
    assert "# Beta" in out
    assert "## Alpha" not in out
    assert "## Beta" not in out


def test_rare_headings_demoted():
    text = "# Rare\n\n# Common\n\n# Common\n\n# Rare\n\n# Common2\n"
    out = chapterize(text, max_chapters=1)
    # Rare and Common tie at frequency 2; first occurrence (Rare) wins
    # B72: line equality, not substring — "## Common" is a prefix of
    # "## Common2", and "# Rare" is a substring of "## Rare", so the old
    # substring assertions passed even when the tie broke the wrong way
    # (Common kept, Rare demoted). Counts pin each heading's exact fate.
    lines = out.splitlines()
    assert lines.count("# Rare") == 2       # kept as chapters, both occurrences
    assert lines.count("## Common") == 2    # demoted, both occurrences
    assert lines.count("## Common2") == 1   # demoted


def test_no_headings_passthrough():
    text = "just a paragraph\n\nmore\n"
    assert chapterize(text) == text


def test_ties_broken_by_first_occurrence():
    text = "# B\n\n# A\n\n# B\n\n# A\n"
    out = chapterize(text, max_chapters=1)
    assert "# B" in out
    assert "## A" in out


def test_trailing_newline_preserved():
    text = "# A\n"
    out = chapterize(text)
    assert out.endswith("\n")
