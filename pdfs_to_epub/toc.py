"""Chapter detection heuristics for OCR'd markdown (B1).

OCR emits every sectionheader as a top-level `#` heading, which would make
Pandoc's `--split-level=1` split the spine at every heading. Instead we keep
the N most frequent unique heading texts as chapter-level `#` headings and
demote the rest to `##` sub-headings, so the TOC reflects real chapters.
"""

import re

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def chapterize(text: str, max_chapters: int = 12) -> str:
    """Demote non-chapter headings to `##`.

    The `max_chapters` most frequent unique heading texts stay `#` chapters;
    every other heading is demoted to `##`. Ties break by first occurrence.
    Returns the modified markdown (unchanged text when there are no headings).
    """
    lines = text.splitlines()
    headings = []  # (line_index, normalized_text)
    for i, line in enumerate(lines):
        m = _HEADING_RE.match(line)
        if m:
            t = _normalize(m.group(2))
            if t:
                headings.append((i, t))
    if not headings:
        return text

    freq = {}
    order = []
    for _, t in headings:
        if t not in freq:
            freq[t] = 0
            order.append(t)
        freq[t] += 1

    chapters = set(sorted(order, key=lambda t: (-freq[t], order.index(t)))[:max_chapters])

    for i, t in headings:
        lines[i] = "# " + t if t in chapters else "## " + t
    return "\n".join(lines) + ("\n" if text.endswith("\n") else "")
