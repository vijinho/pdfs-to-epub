"""Shared text-cleanup helpers (shared by metadata injection, markdown sanitizing)."""

import re

# Matches a CommonMark heading (1-6 hashes) with the heading text kept verbatim.
HEADING_RE = re.compile(r"^\s*#{1,6}\s+(.*)")


def clean_text(value) -> str:
    """Strip OCR raw markup from a metadata string.

    PDFs with OCR'd metadata carry HTML spans and markdown links — both are
    invalid inside YAML front matter and inside the pandoc title. Keep plain text.
    """
    s = re.sub(r"<[^>]+>", "", str(value))          # HTML tags → drop
    s = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", s)  # [text](url) → text
    return s.strip()
