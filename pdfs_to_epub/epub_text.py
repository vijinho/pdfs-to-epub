"""Paragraph-form text for the EPUB build (roadmap 52).

The source Markdown keeps its line structure — one visual line per source
line — so the .md stays faithful for LLM consumption and re-processing.
The EPUB, however, should read like the book: wrapped lines joined into
paragraphs, repaired line-end hyphenation, rejoined drop caps. The heuristics
(kindle-kreate / MakeBookFromScans / booktranslator, recorded in the roadmap
52 decision) run on a scratch copy at EPUB build time; the source .md is
never mutated. Structural lines (headings, lists, tables, images, HTML tags,
code fences, front matter) pass through untouched — the author's container
is preserved, only the prose lines are re-flowed.
"""

import re

from .text_utils import split_front_matter

# Sentence-terminal punctuation (optionally followed by closing quotes/brackets).
_SENTENCE_END = re.compile(r"[.!?][\"')\]]*$")
# Clause punctuation — a paragraph split after one of these across a page
# break is mid-sentence and is merged.
_CLAUSE_END = re.compile(r"[,;:][\"')\]]*$")
_LOWER_START = re.compile(r"^[a-z]")
_UPPER_START = re.compile(r"^[A-Z]")
_SINGLE_LETTER = re.compile(r"^[A-Za-z]$")
_CODE_FENCE = re.compile(r"^`{3,}")


def _is_structural(line: str) -> bool:
    """True for lines that must pass through untouched (not prose).

    Headings, list items, table rows, images, HTML tag lines, blockquotes,
    code fences, and horizontal rules/front-matter delimiters keep their
    exact form — re-flowing them would break the Markdown container.
    """
    s = line.strip()
    return bool(
        re.match(r"^#{1,6}\s", s)          # heading
        or re.match(r"^[-*+]\s+", s)       # bullet list
        or re.match(r"^\d+[.)]\s+", s)     # numbered list
        or s.startswith("![")              # image
        or s.startswith("|")               # pipe-table row
        or s.startswith("<")               # HTML tag line
        or _CODE_FENCE.match(s)            # code fence
        or re.match(r"^>", s)              # blockquote
        or re.match(r"^-{3,}\s*$", s)      # horizontal rule / front delimiter
    )


def _next_content(lines: list[str], idx: int) -> str:
    """The next non-blank line after idx, stripped ("" when none remains)."""
    j = idx + 1
    while j < len(lines) and not lines[j].strip():
        j += 1
    return lines[j].strip() if j < len(lines) else ""


def _collapse_spaces(text: str) -> str:
    """Collapse repeated spaces/tabs within a joined paragraph."""
    return re.sub(r"[ \t]{2,}", " ", text)


def paragraphize(text: str) -> str:
    """Convert line-structured Markdown into paragraph form for the EPUB.

    Heuristics (roadmap 52, recorded decision — fidelity only, the author's
    words are never changed, only re-flowed):
    - wrapped lines join into paragraphs;
    - a paragraph boundary opens at sentence punctuation + a capital start;
    - a line-end hyphen joins the next line: lowercase start → the break is
      hyphenation ("inter-" + "national" → "international"); otherwise the
      compound is intact and the hyphen is kept ("Well-" + "Known" →
      "Well-Known") — never auto-join all hyphens (booktranslator caution);
    - a lone-letter line rejoins with a lowercase-following line (drop cap:
      "T" + "he" → "The"); the pronoun "I" is exempt (it stays a word);
    - a paragraph split by a page break after , ; : is merged when the next
      content starts lowercase (the break landed mid-sentence);
    - repeated whitespace collapses.

    Front matter (the YAML block between the first two --- lines) and code
    fences pass through verbatim; structural lines are never re-flowed.
    """
    # Front matter: pass the YAML block through verbatim, process the rest.
    # The block shape is the shared FRONT_MATTER_RE owner (text_utils,
    # cohesion pass step 9) — same span as the previous startswith/find
    # pair on well-formed input.
    front, body = split_front_matter(text)

    lines = body.split("\n")
    out: list[str] = []
    para: list[str] = []
    in_code = False
    i, n = 0, len(lines)

    def flush() -> None:
        """Emit the accumulated prose lines as one joined paragraph."""
        if para:
            out.append(_collapse_spaces(" ".join(para)))
            para.clear()

    while i < n:
        stripped = lines[i].strip()

        # Blank line — paragraph/page break. Merge across it when the open
        # paragraph ends a clause (, ; :) and the next content starts
        # lowercase: the page break landed mid-sentence.
        if not stripped:
            if para:
                nxt = _next_content(lines, i)
                if (_CLAUSE_END.search(para[-1]) and _LOWER_START.match(nxt)
                        and not _is_structural(nxt)):
                    i += 1
                    continue  # keep the paragraph open across the break
                flush()
            if out and out[-1] != "":
                out.append("")
            i += 1
            continue

        # Code fences pass through verbatim, contents included.
        if _CODE_FENCE.match(stripped):
            flush()
            in_code = not in_code
            out.append(lines[i])
            i += 1
            continue
        if in_code:
            out.append(lines[i])
            i += 1
            continue

        # Structural lines pass through untouched.
        if _is_structural(stripped):
            flush()
            out.append(lines[i])
            i += 1
            continue

        # Prose line.
        if not para:
            para.append(stripped)
            i += 1
            continue

        prev = para[-1]

        # Drop-cap rejoin: a lone letter followed by a lowercase line is the
        # chapter's first letter split off ("T" + "he" → "The"). The pronoun
        # "I" is exempt — it is a complete word, not a drop-cap fragment.
        if (_SINGLE_LETTER.match(prev) and prev != "I"
                and _LOWER_START.match(stripped)):
            head, _, tail = stripped.partition(" ")
            para[-1] = prev + head
            if tail:
                para.append(tail)
            i += 1
            continue

        # Line-end hyphen repair: lowercase start → hyphenation break, join
        # without the hyphen; otherwise the compound is intact — keep the
        # hyphen and join without a space ("Well-" + "Known" → "Well-Known").
        if prev.endswith("-"):
            para[-1] = (prev[:-1] if _LOWER_START.match(stripped)
                        else prev) + stripped
            i += 1
            continue

        # Paragraph boundary: sentence punctuation + capital start opens a
        # new paragraph; otherwise the line continues the current one.
        if _SENTENCE_END.search(prev) and _UPPER_START.match(stripped):
            flush()
            para.append(stripped)
            i += 1
            continue

        para.append(stripped)
        i += 1

    flush()
    result = "\n".join(out)
    return front + result if front else result