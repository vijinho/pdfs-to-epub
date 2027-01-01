"""Shared text-cleanup helpers (shared by metadata injection, markdown sanitizing)."""

import re

# Matches a CommonMark heading (1-6 hashes) with the heading text kept verbatim.
HEADING_RE = re.compile(r"^\s*#{1,6}\s+(.*)")

# Canonical front-matter block (cohesion pass step 9): the YAML header at the
# top of a file, --- delimiters on their own lines, each body line complete.
# The three groups serve the EPUB sanitiser's rebuild (_clean_fm keeps its
# header/body/footer indices); every other site uses group(0) or
# split_front_matter. Single owner — the epub sanitiser, the LM-correction
# protector, and the text reflow all route through it, so a front-matter
# change moves all three.
FRONT_MATTER_RE = re.compile(r"\A(---\n)((?:[^\n]*\n)*?)(---\n)")


def has_front_matter(text: str) -> bool:
    """Loose existence check: does text start with a --- line?

    metadata's injection site keeps this deliberately looser form — a
    truncated hand-edited header (---\\n with no closing delimiter) still
    counts as present, so the hand edit is never clobbered by a refresh.
    """
    return text.lstrip().startswith("---")


def split_front_matter(text: str) -> tuple[str, str]:
    """(front_matter, body); front_matter includes both delimiters.

    No complete block -> ("", text). Used by the text reflow pass; the
    other sites match with FRONT_MATTER_RE directly.
    """
    m = FRONT_MATTER_RE.match(text)
    if m is None:
        return "", text
    return m.group(0), text[m.end():]


def clean_text(value: object) -> str:
    """Strip OCR raw markup from a metadata string.

    PDFs with OCR'd metadata carry HTML spans and markdown links — both are
    invalid inside YAML front matter and inside the pandoc title. Keep plain text.
    """
    s = re.sub(r"<[^>]+>", "", str(value))          # HTML tags → drop
    s = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", s)  # [text](url) → text
    return s.strip()
