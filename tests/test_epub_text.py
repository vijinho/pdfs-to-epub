"""Hermetic tests for the EPUB paragraphisation heuristics (roadmap 52).

No pandoc, no OCR — the heuristics are pure text transforms. The make_epub
wiring test monkeypatches the pandoc build and inspects the scratch copy,
pinning that the source .md is never mutated.
"""

from pdfs_to_epub.epub_text import paragraphize


def test_wrapped_lines_join_one_paragraph():
    """Consecutive prose lines are one paragraph, joined with spaces."""
    out = paragraphize("This line wraps\nonto the next line and ends.")
    assert out == "This line wraps onto the next line and ends."


def test_paragraph_boundary_at_sentence_end():
    """Sentence punctuation + capital start opens a new paragraph."""
    out = paragraphize("End of sentence.\nNew sentence starts here.")
    assert out == "End of sentence.\nNew sentence starts here."


def test_lowercase_continuation_stays_in_paragraph():
    """A lowercase continuation after sentence punctuation stays joined."""
    out = paragraphize("It ends with e.g.\nsome continuation here.")
    assert out == "It ends with e.g. some continuation here."


def test_line_end_hyphen_joins_lowercase():
    """A line-end hyphen before a lowercase start is hyphenation — joined."""
    out = paragraphize("The inter-\nnational situation is complex.")
    assert "international" in out
    assert "inter- national" not in out


def test_line_end_hyphen_keeps_uppercase_compound():
    """A line-end hyphen before a capital keeps the compound intact."""
    out = paragraphize("A Well-\nKnown compound stays.")
    assert "Well-Known" in out


def test_inline_hyphen_untouched():
    """Hyphens inside a line are never touched."""
    out = paragraphize("The well-known result is here.")
    assert "well-known" in out


def test_dropcap_rejoins_lone_letter():
    """A lone-letter line rejoins with a lowercase-following line."""
    out = paragraphize("T\nhe quick brown fox jumps.")
    assert out.startswith("The quick brown fox jumps.")


def test_pronoun_i_is_exempt():
    """The pronoun 'I' stays a word — it is not a drop-cap fragment."""
    out = paragraphize("I\nam the person who did it.")
    assert "I am the person" in out


def test_pagebreak_merge_after_clause():
    """A paragraph split after , ; : across a page break is merged when the
    next content starts lowercase."""
    out = paragraphize("A sentence ends with a comma,\n\nknown facts follow.")
    assert "comma, known facts follow." in out


def test_pagebreak_kept_after_sentence_end():
    """A page break after sentence punctuation is a real paragraph break."""
    out = paragraphize("A complete sentence.\n\nA new paragraph follows.")
    assert "sentence.\n\nA new paragraph" in out


def test_whitespace_collapsed():
    """Repeated spaces within a joined paragraph collapse."""
    out = paragraphize("double  spaces   collapse here.")
    assert out == "double spaces collapse here."


def test_structural_lines_pass_through():
    """Headings, lists, tables, and rules keep their exact form."""
    src = "# Heading\n\n- list item\n\n| a | b |\n\nProse line here."
    out = paragraphize(src)
    assert "# Heading" in out
    assert "- list item" in out
    assert "| a | b |" in out


def test_frontmatter_passes_through_verbatim():
    """The YAML front matter block is untouched; the body is paragraphised."""
    src = "---\ntitle: 'X'\nauthor: 'Y'\n---\n\nBody line one\nwraps here.\n"
    out = paragraphize(src)
    assert out.startswith("---\ntitle: 'X'\nauthor: 'Y'\n---\n")
    assert "Body line one wraps here." in out


def test_code_fence_passes_through_verbatim():
    """Lines inside a code fence keep their exact form (no re-flow)."""
    src = "```\ncode line  \nmore code\n```\nafter."
    out = paragraphize(src)
    assert "code line  " in out
    assert "more code" in out
    assert "after." in out


def test_make_epub_paragraphises_scratch_copy(tmp_path, monkeypatch):
    """make_epub builds from a paragraphised copy; the source .md is untouched."""
    from pdfs_to_epub import epub

    md = tmp_path / "b.md"
    md.write_text("This line wraps\nonto the next line.\n", encoding="utf-8")
    captured: dict = {}

    def fake_build(build_file, epub_file, *a, **k):
        """Capture the scratch copy's text, then stand in for pandoc."""
        captured["text"] = build_file.read_text(encoding="utf-8")
        epub_file.write_bytes(b"x")
        return True, []

    monkeypatch.setattr(epub, "_pandoc_build", fake_build)
    ok, _ = epub.make_epub(md, tmp_path / "b.epub")
    assert ok
    assert captured["text"] == "This line wraps onto the next line.\n"
    assert "This line wraps\nonto" in md.read_text(encoding="utf-8")