"""Chapter detection heuristics for OCR'd markdown (B1).

OCR emits every sectionheader as a top-level `#` heading, which would make
Pandoc's `--split-level=1` split the spine at every heading. Instead we keep
the N most frequent unique heading texts as chapter-level `#` headings and
demote the rest to `##` sub-headings, so the TOC reflects real chapters.

Pipeline position: runs just before Pandoc in the EPUB build
(`epub.py::_sanitize_and_chapterize`), on the scratch markdown produced after
OCR/cleanup, immediately before the build file is passed to Pandoc with
`--split-level=1`.

Input:  markdown text (str) containing OCR'd headings, possibly inside fenced
        code blocks.
Output: the same markdown with non-chapter headings demoted to `##`. Text is
        returned unchanged when it contains no headings. Leading whitespace in
        heading lines is not preserved — headings are rewritten as flat
        `# `/`## ` lines at column 0.
"""

import re

# Matches a CommonMark heading: 1-6 leading '#'s, then whitespace, then the
# heading text (kept verbatim; normalization happens later).
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")


def _normalize(text: str) -> str:
    """Collapse all internal/leading/trailing whitespace runs to single spaces.

    Headings extracted from OCR text vary in spacing ("Chapter  1", "  Ch. 1");
    normalization lets identical chapters with different spacing compare equal.
    """
    return re.sub(r"\s+", " ", text).strip()


def chapterize(text: str, max_chapters: int = 12) -> str:
    """Demote non-chapter headings to `##`.

    The `max_chapters` most frequent unique heading texts stay `#` chapters;
    every other heading is demoted to `##`. Ties break by first occurrence.
    Returns the modified markdown (unchanged text when there are no headings).
    """
    lines = text.splitlines()  # split into physical lines; "\n".join reassembles
    headings = []  # (line_index, normalized_text) — only real, in-flow headings
    in_fence = False  # tracks whether we are inside a ``` fenced code block
    for i, line in enumerate(lines):
        # Fence toggle: a line whose first non-space chars are ``` starts or
        # ends a code block. Toggle first so fence lines themselves are skipped.
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            continue
        # Skip headings inside fenced code blocks — they are literal text, not structure.
        if in_fence:
            continue
        m = _HEADING_RE.match(line)
        if m:
            t = _normalize(m.group(2))
            # Skip headings whose normalized text is empty (e.g. a bare "#");
            # they carry no chapter identity and must not be rewritten.
            if t:
                headings.append((i, t))
    # Early exit: nothing to demote — preserve the original text byte-for-byte.
    if not headings:
        return text

    # Count occurrences of each unique normalized heading text and record the
    # order of first appearance (used to break frequency ties deterministically).
    freq = {}
    order = []
    for _, t in headings:
        if t not in freq:
            freq[t] = 0
            order.append(t)
        freq[t] += 1

    # Position index of each unique text in `order`.
    positions = {t: i for i, t in enumerate(order)}
    # Sort by frequency descending, ties by first occurrence ascending; keep top N.
    chapters = set(sorted(order, key=lambda t: (-freq[t], positions[t]))[:max_chapters])

    # Rewrite heading lines in place: top-N texts become "# ", everything else
    # becomes "## ". Note normalization means the rewritten heading text is the
    # normalized form, not the raw OCR line.
    for i, t in headings:
        lines[i] = "# " + t if t in chapters else "## " + t
    # Reassemble; restore trailing newline iff the original had one.
    return "\n".join(lines) + ("\n" if text.endswith("\n") else "")
