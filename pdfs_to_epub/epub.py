"""EPUB generation using Pandoc.

Pipeline position: the LAST stage of the pdfs-to-epub pipeline. Upstream
modules (OCR/cleanup/metadata injection) produce a per-document Markdown
file; this module converts that Markdown into an EPUB3 file via Pandoc and
optionally validates the result with epubcheck.

Inputs: a Markdown file (already sanitized for OCR artifacts) and,
optionally, a cover image. Outputs: an EPUB3 file (written next to the
Markdown by default) plus a list of human-readable log messages.

Key guarantees:
  - The source .md is never mutated: a scratch copy is built from, and the
    copy is paragraphised for the EPUB (roadmap 52 — the .md keeps its line
    structure for LLM consumption; `pdfs_to_epub/epub_text.paragraphize`).
  - The build is skipped when a non-empty EPUB already exists and is newer
    than the Markdown (incremental rebuilds).
  - Transient Pandoc failures are retried with backoff; deterministic ones
    are not.
"""

import logging  # structured log lines for the build (CLI prints messages to stdout)
import os  # atomic replace of the mathml-post-processed EPUB (B82)
import posixpath  # archive-relative path reconciliation (roadmap 78)
import re  # regex-based markdown/YAML front-matter cleaning
import shutil  # used to check whether epubcheck is on PATH
import subprocess  # run pandoc / epubcheck
import time  # backoff sleep between pandoc retries
import urllib.parse  # percent-decoding of hrefs (roadmap 78)
import xml.etree.ElementTree as ET  # OPF/nav/container surgery (roadmap 78)
import zipfile  # zip surgery for the mathml property pass (B82)
from collections.abc import Callable, Iterator  # injectable subprocess seam (run_epubcheck)
from html.entities import html5  # HTML5 entity table — entity-safe structural parse (B91)
from pathlib import Path  # path types for inputs/outputs
from typing import Any  # untyped result type for the injectable seam

from .archive_paths import resolve_in_archive  # shared archive-relative resolution (roadmap 113)
from .constants import EPUBCHECK_TIMEOUT, PANDOC_TIMEOUT_S
from .epub_text import paragraphize  # line-structured md -> paragraph form (roadmap 52)
from .json_utils import fsync_dir, fsync_file  # crash-durable EPUB rewrite (roadmap 121)
from .paths import sibling_epub  # shared "EPUB beside the source" rule (cohesion pass step 18)
from .subprocess_utils import run_text  # B43 decode contract (cohesion pass step 7)
from .text_utils import FRONT_MATTER_RE, clean_text  # front-matter owner + OCR markup strip
from .toc import chapterize  # demotes non-chapter headings so --split-level works

logger = logging.getLogger(__name__)

# MathML element names — used to classify <math> content (B46): a tag whose
# content carries only these elements is real MathML and keeps its wrapper
# (gaining the namespace); anything else is OCR noise mixed with LaTeX text
# and gets unwrapped instead.
_MATHML_TAGS = frozenset({
    "mi", "mo", "mn", "mtext", "ms", "mrow", "msup", "msub", "msubsup",
    "mfrac", "msqrt", "mroot", "mfenced", "menclose", "mspace", "mphantom",
    "munderline", "mover", "munder", "munderover", "mmultiscripts", "mstyle",
    "merror", "maction", "semantics", "annotation", "annotation-xml",
    "maligngroup", "malignmark", "mlongdiv", "mstack", "mtable", "mtr", "mtd",
    "mglyph", "mpadded", "mscarries", "mscarry", "msgroup", "mlines",
})

_MATHML_NS = 'xmlns="http://www.w3.org/1998/Math/MathML"'

# Legacy markdown emphasis detection (the magazine lesson, 2026-12-29). B46 escapes
# every asterisk/underscore run because surya OCR output carries literal
# asterisks (stray footnote markers, index `**` inside <b>, `___` fill-ins)
# and no surya emphasis exists — but calibre- and marker-era markdown
# carries REAL emphasis (**FREDERIC J. HASKIN**, *Illustrated from
# photographs taken by*) that escaping destroys: the magazine refresh lost the
# emphasis its old EPUBs carried, and the 1913 Panama Canal calibre output
# carries 23 emphasis + 81 bold pairs. Detection: a body holding
# >= LEGACY_EMPHASIS_MIN_PAIRS balanced `*word ... word*` / `**word ...
# word**` pairs AND no `<b>**...**</b>` / `<i>**...**</i>` index entries
# (ch213 guard — literal ** inside b/i must stay literal; a protected pair
# there parses as <strong> and still crosses) keeps its asterisks/
# underscores raw, so pandoc's gfm reader parses emphasis natively
# (CommonMark flanking rules resolve the footnote/emphasis collisions a
# regex pre-pass mispairs — validated 96/96 on the magazine corpus). Anything
# else keeps the B46 escape-everything behaviour unchanged.
LEGACY_EMPHASIS_MIN_PAIRS = 3

# Balanced emphasis pairs: a `*`/`**` run opening on a letter and closing
# on a letter, single-line, no asterisk inside, not adjacent to another
# asterisk (so `**word**` never matches the single-asterisk pattern — the
# lookbehinds keep the two counts disjoint).
_EMPHASIS_PAIR_RE = re.compile(
    r"(?<![a-zA-Z*])\*[A-Za-z][^*\n]{2,80}[a-zA-Z]\*(?![a-zA-Z*])")
_BOLD_PAIR_RE = re.compile(
    r"(?<![a-zA-Z*])\*\*[A-Za-z][^*\n]{2,80}[a-zA-Z]\*\*(?![a-zA-Z*])")
# Index `**` inside a <b>/<i> wrapper — the ch213 literal-marker shape that
# must stay literal; the backreference keeps opener and closer matched.
_BOLD_IN_B_RE = re.compile(r"<(b|i)>([^<]*)\*\*[^<]*</\1>")

# Bare <br> (no slash): XHTML void elements require the slash (epubcheck
# RSC-005/016). 973 occurrences corpus-wide in the magazine refresh, mostly
# inside table cells; pandoc passes raw <br> through unchanged, so
# normalise before the build. Matches <br>/<br\s*> only — <br/> and
# <br /> already carry the slash and are left untouched.
VOID_BR_RE = re.compile(r"<br\s*>", re.IGNORECASE)

# Per-category repair keys — the findings contract (roadmap 71). Every key
# is always present in the dict returned by compute_markdown_repairs /
# sanitize_markdown (zero when the pass found nothing), so the --dry-run
# table and the --json summary carry a stable schema. Ordered by the
# pipeline pass order in compute_markdown_repairs.
REPAIR_CATEGORIES = (
    "fffe_ffff",         # U+FFFE/U+FFFF characters stripped (B32)
    "front_matter",      # front-matter blocks cleaned (RSC-005)
    "math",              # raw <math> tags repaired (B46)
    "emphasis_escapes",  # lone */underscore runs escaped (B46)
    "br_void",           # bare <br> normalised to <br /> (the magazine fix 5)
    "empty_images",      # ![alt]() collapsed into alt italics (RSC-007)
    "img_tags",          # raw <img> tags normalised (B46)
    "page_spans",        # heading page-anchor spans moved out (RSC-005)
    "block_balance",     # unclosed block tags balanced (B46/ch078)
    "crossed_tags",      # crossed/unclosed inline tags repaired (the magazine fix 6)
)


def _count_changed(pattern: str, repl: Callable[[re.Match[str]], str] | str,
                   text: str, flags: int = 0) -> tuple[str, int]:
    """re.sub whose count includes only replacements that change the match.

    A repair pass that rewrites a match to itself (e.g. an already-named
    ``<math>`` wrapper, a well-formed ``<img src>``) is a no-op, not a
    finding — the count must not inflate with it. ``repl`` is a callable
    (match -> replacement) or a string template, matching re.sub's
    contract. Used by compute_markdown_repairs to fill the findings dict
    (roadmap 71).
    """
    n = 0

    def _wrapped(m: re.Match[str]) -> str:
        """Apply one replacement, counting only real changes."""
        nonlocal n
        out = repl(m) if callable(repl) else m.expand(repl)
        if out != m.group(0):
            n += 1
        return out

    return re.sub(pattern, _wrapped, text, flags=flags), n


def _strip_fffe_ffff(text: str) -> tuple[str, int]:
    """Strip U+FFFE/U+FFFF characters; return (text, stripped count).

    XML 1.0 forbids both; OCR output can carry them and pandoc embeds them,
    so epubcheck fatals the EPUB (RSC-016, B32). Shared by the markdown and
    the XHTML repair engines (roadmap 71/72) — one owner, both paths.
    """
    n = text.count("\ufffe") + text.count("\uffff")
    return text.replace("\ufffe", "").replace("\uffff", ""), n


def _is_legacy_emphasis(body: str) -> bool:
    """True when the body carries real markdown emphasis worth preserving.

    Magazine lesson (2026-12-29): see LEGACY_EMPHASIS_MIN_PAIRS above. The ch213
    guard wins over the pair count — a single `<b>**...**</b>` index entry
    keeps the whole file on the B46 escape path (conservative: losing
    emphasis beats crossing tags).
    """
    if _BOLD_IN_B_RE.search(body):
        return False
    pairs = (len(_EMPHASIS_PAIR_RE.findall(body))
             + len(_BOLD_PAIR_RE.findall(body)))
    return pairs >= LEGACY_EMPHASIS_MIN_PAIRS


def _fence_spans(text: str) -> list[tuple[int, int]]:
    """Character spans of fenced code blocks (``` / ~~~ lines).

    Same fence rule as the per-line balancer in sanitize_markdown; the
    span covers the opening line through the closing line (inclusive), or
    runs to end-of-text for an unclosed fence.
    """
    spans: list[tuple[int, int]] = []
    pos = 0
    in_fence = False
    fence_start = 0
    for line in text.split("\n"):
        s = line.strip()
        if s.startswith("```") or s.startswith("~~~"):
            if in_fence:
                spans.append((fence_start, pos + len(line)))
                in_fence = False
            else:
                fence_start = pos
                in_fence = True
        pos += len(line) + 1  # the newline that follows this line
    if in_fence:
        spans.append((fence_start, len(text)))
    return spans


def _repair_crossed_inline_tags(text: str) -> tuple[str, int]:
    """Repair crossed/unclosed <em>/<strong>/<b>/<i> tags (the magazine fix 6).

    The per-line balancer in sanitize_markdown tolerates a crossing by
    popping the buried opener, which leaves the inner tag unclosed
    (`<strong>a<em>b</strong></em>` -> `<strong>a<em>b</strong>`). This
    whole-text stack walk reorders the closings instead: a closing tag
    whose opener is buried closes the inner tags first; an orphan closing
    tag (no matching opener anywhere) is dropped; unclosed openers close
    in reverse order at the end. Content is never touched. Code fences
    pass through untouched (their tags are literal content) while the tag
    stack persists across fence boundaries.

    Returns (repaired text, adjustments applied) — each dropped orphan
    closer, each reordered buried-opener closer, and each close appended
    for an unclosed opener counts as one adjustment; that count is the
    "crossed_tags" findings category (roadmap 71).
    """
    spans = _fence_spans(text)

    def _in_fence(pos: int) -> bool:
        """True when a character offset falls inside a fenced code block."""
        return any(a <= pos < b for a, b in spans)

    out: list[str] = []
    stack: list[str] = []
    adjustments = 0
    last = 0
    for m in re.finditer(r"</?(?:em|strong|b|i)>", text):
        if _in_fence(m.start()):
            continue  # literal code content — the span keeps it verbatim
        out.append(text[last:m.start()])
        last = m.end()
        tag = m.group(0)
        if tag[1] == "/":
            name = tag[2:-1]
            if stack and stack[-1] == name:
                stack.pop()
                out.append(tag)
            elif name in stack:
                # buried opener: close the inner tags first, then this one
                while stack and stack[-1] != name:
                    out.append(f"</{stack.pop()}>")
                    adjustments += 1
                stack.pop()
                out.append(tag)
            else:
                adjustments += 1  # orphan closing tag — drop
        else:
            stack.append(tag[1:-1])
            out.append(tag)
    out.append(text[last:])
    for name in reversed(stack):
        out.append(f"</{name}>")
        adjustments += 1
    return "".join(out), adjustments


def _iter_fence_lines(text: str) -> Iterator[tuple[str, bool]]:
    """Yield ``(line, in_fence)`` for every line of ``text``.

    ``in_fence`` is True for code-fence marker lines and their contents —
    the fence rule the balancer's balance gate and its per-line pass share
    (B46/B87; one owner for the classification). The marker that CLOSES a
    fence yields False: the fence ended at that line, and a marker line
    carries no tracked tags, so both consumers treat it as an ordinary
    line with identical results.
    """
    in_fence = False
    for line in text.split("\n"):
        stripped = line.strip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_fence = not in_fence
        yield line, in_fence


def _balance_block_tags(text: str) -> tuple[str, int]:
    """Balance block/formatting tags per line; return (text, changed lines).

    Raw block/formatting tags opened without their close on the same line
    (OCR table garbage: raw opens, escaped closes) leave the next line's
    content nested inside them — <p> inside <p>, RSC-005 (B46/ch078).
    Balance them: append the missing closes at end of line, and strip
    closes whose open is not on this line (a split table's continuation
    line, whose closes were just satisfied by the append). Void and
    self-closing tags are skipped; escaped tags (&lt;p&gt;) are not raw
    and do not touch the stack; code fences pass through untouched.
    A document-wide balance gate (B87) skips the pass entirely when every
    tracked non-void tag's raw open count equals its raw close count
    outside code fences: well-formed multi-line markup (pandoc tables,
    navs) would otherwise be churned — an open on its own line gets its
    close appended and the real closes on later lines are stripped as
    orphans of the empty per-line stack. The tag scan is quote-aware
    (B98): a ``>`` inside a quoted attribute value does not end the match,
    so a well-formed self-closing tag is never misread as an unclosed
    open; unbalanced-quote garbage falls back to the first-``>`` misparse.
    Shared by the markdown and the XHTML repair engines (roadmap 71/72) —
    one owner, both paths; the count is the changed-line count.
    """
    _VOID = {"img", "br", "hr", "meta", "link", "input", "area", "base",
             "col", "embed", "source", "track", "wbr"}
    _TRACKED = _VOID | {
        "table", "thead", "tbody", "tfoot", "tr", "td", "th", "p", "div",
        "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "li", "blockquote",
        "pre", "i", "b", "em", "strong", "sup", "sub", "u", "span", "a",
    }
    # B98: quote-aware attribute scan — a `>` inside a quoted attribute
    # value (<span title="a>b"/>) no longer ends the match early, so a
    # well-formed self-closing tag is not misread as an unclosed open (the
    # B87 gate would fire and append a spurious close). Unbalanced-quote
    # garbage falls back to the first-`>` misparse (conservative); the
    # count gate below and the per-line pass share this one regex, so both
    # stay consistent.
    tag_re = re.compile(r"<(/?)([a-zA-Z][a-zA-Z0-9]*)\b(?:\"[^\"]*\"|'[^']*'|[^>])*?(/?)>")
    # B87: count raw opens vs closes per tag outside code fences. A
    # balanced document comes back untouched — the per-line pass below
    # only serves genuinely unbalanced documents (OCR garbage). Void
    # tags never enter the stack, so only non-void opens are counted;
    # a void close (</br>) counts against its open and keeps the gate
    # conservative.
    opens: dict[str, int] = {}
    closes: dict[str, int] = {}
    for line, in_fence in _iter_fence_lines(text):
        if in_fence:
            continue
        for tm in tag_re.finditer(line):
            closing, name, selfclose = tm.group(1), tm.group(2).lower(), tm.group(3)
            if name not in _TRACKED:
                continue
            if closing:
                closes[name] = closes.get(name, 0) + 1
            elif not selfclose and name not in _VOID:
                opens[name] = opens.get(name, 0) + 1
    if opens == closes:
        return text, 0
    out2: list[str] = []
    n = 0
    for line, in_fence in _iter_fence_lines(text):
        if in_fence:
            out2.append(line)
            continue
        stack: list[str] = []
        orphans: list[tuple[int, int]] = []
        for tm in tag_re.finditer(line):
            closing, name, selfclose = tm.group(1), tm.group(2).lower(), tm.group(3)
            if name not in _TRACKED:
                continue
            if closing:
                if name in stack:  # pop to the match, tolerating crossings
                    while stack and stack.pop() != name:
                        pass
                else:
                    orphans.append(tm.span())  # close with no open on this line
            elif not selfclose and name not in _VOID:
                stack.append(name)
        balanced = line
        if orphans:
            # A split table closes its tags on the line that opened them
            # (above); the continuation line's matching closes are now
            # orphaned and fail XML — strip them (B46/ch078).
            for a, b in reversed(orphans):
                balanced = balanced[:a] + balanced[b:]
        if stack:
            balanced = balanced + "".join(f"</{t}>" for t in reversed(stack))
        if balanced != line:
            n += 1
        out2.append(balanced)
    return "\n".join(out2), n


def _math_fix(m: re.Match[str]) -> str:
    """Rewrite an OCR <math> wrapper so the output validates (B46).

    Three classes of content, in priority order:
      - No markup inside (LaTeX text): unwrap to ``$...$`` inline math —
        pandoc's gfm reader renders it as proper MathML.
      - Only MathML elements inside: keep the wrapper, add the MathML
        namespace when missing (an unnamed ``<math>`` is invalid in XHTML,
        RSC-005; the namespace also satisfies the OPF ``mathml`` property,
        OPF-015).
      - Mixed (LaTeX text + stray HTML tags): unwrap the wrapper; LaTeX-like
        text runs become ``$...$``; bare MathML tags kept outside the wrapper
        gain the namespace. Verified against pandoc 3.15 / epubcheck 5.4.0.
    """
    open_tag, inner, close_tag = m.group(1), m.group(2).strip(), m.group(3)
    if "<" not in inner:
        return f"${inner}$" if inner else m.group(0)
    tags = re.findall(r"<([a-zA-Z][a-zA-Z0-9]*)", inner)
    if tags and all(t in _MATHML_TAGS for t in tags):
        if "xmlns" in open_tag:
            return m.group(0)  # already named
        return open_tag[:-1] + " " + _MATHML_NS + ">" + inner + close_tag
    # Mixed: namespace any bare MathML tags, then unwrap and wrap LaTeX runs.
    inner = re.sub(
        r"<([a-zA-Z][a-zA-Z0-9]*)\b([^>]*)>",
        lambda t: t.group(0)
        if t.group(1) not in _MATHML_TAGS or "xmlns" in t.group(2)
        else f"<{t.group(1)}{t.group(2)} {_MATHML_NS}>",
        inner,
    )
    # An empty <td></td> left inside the cell is invalid (a bare td is not
    # td-content) and carries no information — drop it (B46/ch038).
    inner = re.sub(r"<td>\s*</td>", "", inner)

    def _wrap_text_run(t: re.Match[str]) -> str:
        """Wrap a LaTeX-like text run (outside tags) in $...$, keeping spacing."""
        run = t.group(0)
        core = run.strip()
        if not core or not any(c in core for c in "\\^_"):
            return run
        lead = run[: len(run) - len(run.lstrip())]
        trail = run[len(run.rstrip()):]
        return f"{lead}${core}${trail}"

    inner = re.sub(r"[^<>$]+", _wrap_text_run, inner)
    return inner


def compute_markdown_repairs(original: str, *,
                             plain_markdown: bool = False) -> tuple[str, dict[str, int]]:
    """Apply the OCR-markdown repair passes; return (repaired text, findings).

    Pure function — no file I/O. ``sanitize_markdown`` is the in-place
    wrapper over it, and the on-demand repair mode (roadmap 71,
    ``--fix-markdown``) calls it directly so --dry-run and the real run
    share one code path. ``findings`` maps every key of
    ``REPAIR_CATEGORIES`` to its repair count (zero when the pass found
    nothing); callers write the repaired text or report the findings from
    a single result. ``plain_markdown`` (roadmap 135, ``--plain-markdown``)
    skips the emphasis-escape pass for hand-written trees — asterisk and
    underscore runs stay raw; every other pass is unaffected and the OCR
    default path (``plain_markdown=False``) is unchanged.

    Known-bad constructs (verified against a live OCR'd manual):
      - Empty page-anchor spans (`<span id="page-N-M"></span>` / self-closing):
        Pandoc embeds them in TOC anchors, producing spans with no text (RSC-005).
      - Images with an empty src (`![alt]()`): Pandoc emits `<img src="../">`,
        which epubcheck rejects as an unresolvable resource (RSC-007). The alt
        text is kept as italic text so nothing is lost.
      - Raw `<math>` tags (B46): LaTeX-only content converts to `$...$`
        inline math so Pandoc renders proper MathML; pure-MathML content
        gains the MathML namespace; mixed content is unwrapped (unnamed
        `<math>` is invalid in XHTML — RSC-005 + OPF-015).
      - Lone literal `*` and `___` runs in OCR text (B46): Pandoc opens
        emphasis on them and the span crosses raw `<i>`/`<sup>`/`<b>` tags
        → crossed tags (RSC-016 FATAL) → every nav fragment into the
        unparsable chapter fails (RSC-012). All asterisks and underscore
        runs escape (words kept); no generator emits markdown emphasis, so
        there is nothing to protect. Front matter is excluded — YAML
        values are taken raw, so escapes would show literally.
        Gated by legacy-emphasis detection (the magazine lesson, 2026-12-29):
        calibre/marker-era markdown carries REAL emphasis, so a body with
        >= LEGACY_EMPHASIS_MIN_PAIRS balanced emphasis pairs and no
        <b|i>**…** index entries (ch213 guard) keeps its asterisks raw —
        pandoc's gfm reader parses them natively (see _is_legacy_emphasis).
        The escape never re-escapes an already-escaped asterisk (`\\*`
        stays `\\*`), so repeated repairs are idempotent — the pipeline
        sanitises a fresh scratch copy per build and never sees the guard
        fire; it keeps --fix-markdown re-runs stable.
      - Bare `<br>` normalised to `<br />` (the magazine lesson, fix 5): XHTML void
        elements require the slash (epubcheck RSC-005/016); 973 occurrences
        corpus-wide in the magazine refresh, mostly table cells. Pandoc passes
        raw `<br>` through unchanged, so normalise before the build.
      - Crossed/unclosed `<em>`/`<strong>`/`<b>`/`<i>` repaired by a
        whole-text stack walk (the magazine lesson, fix 6): the per-line balancer
        leaves a crossing's inner tag unclosed; this reorders the closings,
        drops orphan closers, closes unclosed openers in reverse order.
        Content and code fences untouched (_repair_crossed_inline_tags).
      - Raw `<img>` tags (B46): well-formed src-less tags become their alt
        text in italics; tags with a src are kept. Malformed OCR tags
        (garbage attribute names, unbalanced quotes, nested tags) are
        repaired — a clean src tag or the alt text is kept and the tag
        dropped, so the output stays valid XML.
    """
    findings: dict[str, int] = dict.fromkeys(REPAIR_CATEGORIES, 0)
    text = original

    # U+FFFE/U+FFFF: OCR output can carry them; XML 1.0 forbids both, so
    # pandoc embeds them and epubcheck fatals the EPUB (RSC-016, B32).
    text, findings["fffe_ffff"] = _strip_fffe_ffff(text)

    # Front matter written before the inject_metadata fix may carry junk.
    # Drop empty scalar keys and strip OCR markup from the title — a raw
    # HTML span or markdown link inside the title is rendered by pandoc as
    # an empty span in nav.xhtml and as a duplicate page-anchor id (RSC-005).
    # The block shape is the shared FRONT_MATTER_RE (text_utils, cohesion
    # pass step 9); _clean_fm keeps its header/body/footer group indices.
    text, findings["front_matter"] = _count_changed(FRONT_MATTER_RE.pattern,
                                                   _clean_fm, text)

    # Raw <math> tags (OCR output wraps LaTeX in them): pandoc passes them
    # through unnamed and epubcheck rejects the element (RSC-005 + OPF-015).
    # LaTeX-only content becomes $...$ inline math — pandoc's gfm reader
    # renders proper MathML (verified against pandoc 3.15, 2026-12-29).
    # Markup-bearing content is classified: pure MathML gets the namespace;
    # mixed content is unwrapped so its LaTeX text runs become $...$ and its
    # stray HTML tags survive outside the math element (B46).
    text, findings["math"] = _count_changed(r"(<math\b[^>]*>)(.*?)(</math>)",
                                            _math_fix, text, flags=re.DOTALL)

    # Front matter is YAML — pandoc takes metadata values raw, so the
    # backslash escapes below would show literally in the title. Exclude it.
    fm = FRONT_MATTER_RE.match(text)
    fm_text = fm.group(0) if fm else ""
    body = text[fm.end():] if fm else text

    # Lone literal asterisks (OCR text, e.g. "The asterisk * indicates ..."):
    # pandoc opens emphasis on them and the span crosses raw <i>/<sup>/<b>
    # tags, emitting crossed tags — RSC-016 FATAL malformed XML; the
    # unparsable chapter then fails every nav fragment into it (RSC-012
    # cascade, B46). No **bold** protection: no generator emits markdown
    # emphasis (bold flows as <b> tags), index entries carry literal **
    # markers inside <b> that must stay literal — a protected pair inside
    # <b> parses as <strong> and still crosses (ch213). Underscore runs
    # (OCR "___" fill-in placeholders) pair as emphasis across raw tags the
    # same way and get the same treatment (B46/ch046). Front matter is
    # excluded — YAML values are taken raw, so escapes would show
    # literally. The alt-italic the image transforms below generate lands
    # after this pass, so it survives.
    # Legacy markdown emphasis detection (the magazine lesson, 2026-12-29): the
    # escapes below are the B46 fix for surya-era literal asterisks, but
    # calibre/marker-era markdown carries real emphasis that escaping
    # destroys. A body with >= LEGACY_EMPHASIS_MIN_PAIRS balanced emphasis
    # pairs and no <b|i>**…** index entries (ch213 guard) keeps its
    # asterisks/underscores raw — pandoc's gfm reader parses them natively.
    # See _is_legacy_emphasis. Roadmap 135 (--plain-markdown): a hand-written
    # tree opts out of the pass entirely — both the gate and the escapes are
    # skipped and every run stays raw; the OCR default path is unchanged.
    if not plain_markdown and not _is_legacy_emphasis(body):
        # The (?<!\\) guard leaves an already-escaped asterisk raw — the
        # escape is idempotent across repeated repairs (see above).
        # Findings count repair sites, not characters: one per asterisk,
        # one per underscore run (a run escapes as a unit).
        body, n_stars = re.subn(r"(?<!\\)\*", lambda m: "\\*", body)
        body, n_unders = re.subn(r"_{2,}",
                                 lambda m: "\\_" * len(m.group(0)), body)
        findings["emphasis_escapes"] = n_stars + n_unders

    # Bare <br> (no slash) -> <br /> (the magazine lesson, fix 5): XHTML void
    # elements require the slash (epubcheck RSC-005/016); pandoc passes
    # raw <br> through unchanged. <br/>/<br /> already carry the slash.
    body, findings["br_void"] = VOID_BR_RE.subn("<br />", body)
    text = fm_text + body

    # Images with empty src: pandoc emits src="../" (RSC-007). Keep the alt text.
    text, findings["empty_images"] = _count_changed(r'!\[([^\]]*)\]\(\s*\)',
                                                   _empty_img, text)

    # Raw HTML <img> tags (OCR output): well-formed src-less tags become
    # their alt text in italics; tags with a src are kept. Malformed tags
    # (garbage attribute names, unbalanced quotes, nested <img> in alt) are
    # repaired — the first quoted src/alt value is kept and the tag itself
    # is dropped, so the output stays valid XML (B46). Per-tag matching ends
    # at the tag's '>' or the line end — the old lazy match crossed newlines
    # and swallowed real content (ch078), and grabbing to EOL left later
    # tags on the same line unprocessed (ch021 tables).
    text, findings["img_tags"] = _normalize_img_tags(text)

    # Page-anchor spans inside headings: pandoc embeds them in TOC anchors,
    # producing spans with no text (RSC-005). Move them to a standalone
    # HTML-block line before the heading; they still define the fragment id.
    out: list[str] = []
    for line in text.splitlines():
        m = re.match(r'^(\s*#{1,6}\s*)(.*)$', line)
        if m:
            hashes, rest = m.groups()
            ids = re.findall(r'<span id="(page-[^"]+)"', rest)
            if ids:
                # Remove the span tags (both self-closing and paired forms).
                rest = re.sub(r'<span id="page-[^"]+"(?:\s*/>|>\s*</span>)', '', rest).strip()
                span_line = "".join(f'<span id="{i}"></span>' for i in ids)
                # Separate the span line from surrounding content so pandoc treats it as a block.
                if out and out[-1].strip():
                    out.append("")
                out.append(span_line)
                out.append("")
                out.append(f"{hashes}{rest}")
                findings["page_spans"] += len(ids)
                continue
        out.append(line)
    text = "\n".join(out)

    # Raw block/formatting tags opened without their close on the same line
    # (OCR table garbage: raw opens, escaped closes) leave the next line's
    # content nested inside them — <p> inside <p>, RSC-005 (B46/ch078).
    # Balance them: append the missing closes at end of line, and strip
    # closes whose open is not on this line (a split table's continuation
    # line, whose closes were just satisfied by the append). Void and
    # self-closing tags are skipped; escaped tags (&lt;p&gt;) are not raw
    # and do not touch the stack; code fences pass through untouched.
    text, findings["block_balance"] = _balance_block_tags(text)

    # Crossed/unclosed <em>/<strong>/<b>/<i> repair (the magazine lesson, fix 6):
    # the per-line pass above leaves a crossing's inner tag unclosed; the
    # whole-text balancer reorders the closings. Content untouched, code
    # fences passed through.
    text, findings["crossed_tags"] = _repair_crossed_inline_tags(text)

    # Preserve the trailing newline if the original had one.
    if original.endswith("\n") and not text.endswith("\n"):
        text += "\n"

    return text, findings


def sanitize_markdown(md_file: Path) -> dict[str, int]:
    """Strip OCR-output constructs that Pandoc turns into epubcheck errors.

    In-place wrapper over compute_markdown_repairs: read (errors="replace"
    so malformed bytes don't abort the build), compute the repairs, and
    write only when something changed. The pipeline ignores the return
    value; the on-demand repair mode (roadmap 71, ``--fix-markdown``)
    consumes the per-category findings for its --dry-run table and exit
    code — see compute_markdown_repairs for the repair vocabulary.

    Returns the per-category repair counts: every key of
    ``REPAIR_CATEGORIES`` present, all zero when the file is unreadable or
    needs no repair.
    """
    try:
        # Read with errors="replace" so malformed bytes don't abort the build.
        original = md_file.read_text(encoding="utf-8", errors="replace")
    except Exception:
        # Unreadable/empty file: nothing to sanitize; treat as no-op.
        logger.debug('ignored exception', exc_info=True)
        return dict.fromkeys(REPAIR_CATEGORIES, 0)

    text, findings = compute_markdown_repairs(original)
    if text != original:
        md_file.write_text(text, encoding="utf-8")  # mutate the scratch file in place
        logger.info("Sanitized markdown (%s)", md_file.name)
    return findings


# Per-category repair keys for the XHTML engine (roadmap 72) — the subset
# of the markdown vocabulary that repairs XML structure rather than the
# Markdown syntax pandoc parses. The pandoc-specific passes stay out:
# emphasis escaping and front-matter cleaning exist because of how pandoc
# parses Markdown (a built EPUB carries no Markdown syntax to repair), and
# the <math> repair targets raw OCR <math> wrappers, while a built EPUB's
# MathML is already namespaced by pandoc/_ensure_mathml_props. U+FFFE/FFFF
# IS included — XML 1.0 validity, not pandoc syntax (an EPUB built before
# B32 can carry them and epubcheck fatals). Every key is always present in
# the findings dict (zero when the pass found nothing) — the stable schema
# of REPAIR_CATEGORIES.
XHTML_REPAIR_CATEGORIES = (
    "fffe_ffff",         # U+FFFE/U+FFFF characters stripped (B32)
    "br_void",           # bare <br> normalised to <br /> (the magazine fix 5)
    "img_tags",          # raw <img> tags normalised (B46)
    "block_balance",     # unclosed block tags balanced (B46/ch078)
    "crossed_tags",      # crossed/unclosed inline tags repaired (the magazine fix 6)
)


def compute_xhtml_repairs(original: str) -> tuple[str, dict[str, int]]:
    """Apply the XHTML-level repair passes; return (repaired text, findings).

    Pure function — no file I/O. The post-hoc EPUB repair mode (roadmap 72,
    ``--fix-epub``) runs this on every content document of a built EPUB:
    the same repair vocabulary the markdown engine uses, minus the
    pandoc-specific Markdown-syntax passes (see XHTML_REPAIR_CATEGORIES).
    Idempotent: every pass is a no-op on already-repaired markup, so
    re-running the mode finds nothing.
    """
    findings: dict[str, int] = dict.fromkeys(XHTML_REPAIR_CATEGORIES, 0)
    text = original

    # U+FFFE/U+FFFF: XML 1.0 forbids both; an EPUB built before B32 can
    # carry them and epubcheck fatals the build (RSC-016).
    text, findings["fffe_ffff"] = _strip_fffe_ffff(text)

    # Bare <br> (no slash) -> <br /> (the magazine lesson, fix 5): XHTML void
    # elements require the slash (epubcheck RSC-005/016). <br/>/<br />
    # already carry the slash and are left untouched.
    text, findings["br_void"] = VOID_BR_RE.subn("<br />", text)

    # Raw/malformed <img> tags normalise per-tag (B46) — well-formed
    # src-carrying tags (what pandoc emits) are kept verbatim, so healthy
    # documents are untouched and the pass is idempotent.
    text, findings["img_tags"] = _normalize_img_tags(text)

    # Unclosed block/formatting tags balanced per line (B46/ch078).
    text, findings["block_balance"] = _balance_block_tags(text)

    # Crossed/unclosed <em>/<strong>/<b>/<i> repaired by the whole-text
    # stack walk (the magazine lesson, fix 6) — content untouched.
    text, findings["crossed_tags"] = _repair_crossed_inline_tags(text)

    return text, findings


# Structural repair vocabulary (roadmap 78) — the EPUB package structure
# the content-document passes never touched: container.xml, the OPF
# manifest↔spine reconciliation, and the EPUB3 nav. Every finding is an
# actual repair (the pass rewrites only damaged files), so the sums are
# nonzero exactly when the archive changed — and a healthy archive comes
# back byte-identical (idempotent; re-runs are stable).
STRUCTURAL_REPAIR_CATEGORIES = (
    "spine_dangling",      # spine itemrefs dropped — idref resolves to no manifest item
    "manifest_dangling",   # xhtml manifest items dropped — href unresolved (and their itemrefs)
    "container_repointed", # container.xml rootfile full-path repointed to the sole .opf entry
    "container_written",   # missing container.xml written from the sole .opf entry
    "nav_dangling",        # EPUB3 nav entries dropped — anchor href unresolved
)

# Fully-qualified tag prefixes for the structural pass (the ET convention).
# The archive-relative resolver lives in archive_paths.resolve_in_archive
# (shared with corpus_verify — roadmap 113 folded the duplicated bodies).
_OPF_TAG = "{http://www.idpf.org/2007/opf}"
_XHTML_TAG = "{http://www.w3.org/1999/xhtml}"


def _xml_head(text: str) -> str:
    """The verbatim prolog before the root element — the XML declaration
    and any DOCTYPE ("" when absent). Preserved across an ET round-trip so
    a repaired file keeps its original declaration (roadmap 78)."""
    m = re.match(r"\s*(?:<\?xml[^?]*\?>)?\s*(?:<!DOCTYPE[^>]*>)?", text)
    if m is None or not m.end():
        return ""
    return text[:m.end()]


# B91: ET.fromstring parses XML — an HTML named entity (&nbsp; etc., common
# in calibre-era EPUBs) raises ParseError and the structural pass skipped
# the whole document, dropping genuinely dangling entries with it. The
# HTML5 entity table (stdlib html.entities.html5 — name → character)
# supplies the numeric replacements; the XML predefined five pass through
# untouched (ET parses them).
_XML_PREDEFINED_ENTITIES = frozenset(("amp", "lt", "gt", "quot", "apos"))
_NAMED_ENTITY_RE = re.compile(r"&([A-Za-z][A-Za-z0-9]*);")


def _entity_safe_xml(text: str) -> str:
    """Replace known HTML named entities with numeric character references.

    Each ``&name;`` whose name is in the HTML5 entity table becomes
    ``&#<codepoint>;`` so ``ET.fromstring`` can parse a document carrying
    HTML entities (B91). The XML predefined five (amp/lt/gt/quot/apos)
    pass through — ET parses them — and an unknown name is left as-is, so
    the parse still fails and the caller keeps its undecidable path. Pure.
    """
    def _numeric(m: re.Match[str]) -> str:
        """One entity match: the numeric reference, or the match verbatim
        when the name is XML-predefined or unknown to the HTML5 table."""
        name = m.group(1)
        if name in _XML_PREDEFINED_ENTITIES:
            return m.group(0)
        ch = html5.get(name + ";")
        return m.group(0) if ch is None else f"&#{ord(ch)};"

    return _NAMED_ENTITY_RE.sub(_numeric, text)


def _locate_opf(out: list[tuple[zipfile.ZipInfo, bytes]],
                findings: dict[str, int]) -> str | None:
    """Locate the OPF through META-INF/container.xml, repairing the
    container when its rootfile dangles or the container is missing.

    Repairs only when exactly one ``*.opf`` entry exists (the decidable
    case); otherwise the container is left untouched and the caller has
    nothing to reconcile. ``container_written`` inserts the standard
    container after the mimetype (the EPUB ordering convention). Returns
    the OPF entry name, or None when nothing is decidable/repairable.
    Mutates ``out`` in place; pure otherwise (no file I/O).
    """
    names = [zi.filename for zi, _ in out]
    opfs = sorted(n for n in names if n.lower().endswith(".opf"))
    idx = next((i for i, (zi, _) in enumerate(out)
                if zi.filename == "META-INF/container.xml"), None)
    if idx is None:
        # Missing container — write the standard one only when the
        # archive holds exactly one OPF.
        if len(opfs) != 1:
            return None
        opf = opfs[0]
        body = ('<?xml version="1.0" encoding="utf-8"?>\n'
                '<container version="1.0" '
                'xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
                '<rootfiles><rootfile full-path="' + opf + '" '
                'media-type="application/oebps-package+xml"/></rootfiles>'
                '</container>')
        zi = zipfile.ZipInfo("META-INF/container.xml")
        zi.compress_type = zipfile.ZIP_DEFLATED
        at = 1 if out and out[0][0].filename == "mimetype" else 0
        out.insert(at, (zi, body.encode("utf-8")))
        findings["container_written"] += 1
        return opf
    text = out[idx][1].decode("utf-8", errors="replace")
    m = re.search(r'<rootfile[^>]*\bfull-path="([^"]*)"', text)
    if m is None:
        return None                      # malformed container — leave it
    recorded = urllib.parse.unquote(m.group(1))
    if recorded in names:
        return recorded
    # Dangling rootfile — repoint only when exactly one .opf exists.
    if len(opfs) != 1:
        return None
    opf = opfs[0]
    fixed = text[:m.start(1)] + opf + text[m.end(1):]
    out[idx] = (out[idx][0], fixed.encode("utf-8"))
    findings["container_repointed"] += 1
    return opf


def _reconcile_opf(out: list[tuple[zipfile.ZipInfo, bytes]], opf_name: str,
                   names: list[str], findings: dict[str, int]) -> str:
    """Reconcile the OPF manifest↔spine; return the nav item's href (""
    when the package declares no EPUB3 nav).

    Two deterministic repairs (roadmap 78):
    - manifest items with an xhtml-family media-type whose ``href`` does
      not resolve inside the archive are dropped together with their
      spine itemrefs (``manifest_dangling`` — unreachable content);
    - every spine itemref whose ``idref`` resolves to no manifest item
      (after the reconciliation above) is dropped (``spine_dangling``).

    Non-xhtml manifest items (images, CSS, fonts, the nav) are never
    dropped on their own — only the xhtml family is content. An
    unparseable OPF is left untouched (undecidable); the container and
    content repairs still stand. Mutates ``out`` in place; pure otherwise.
    """
    idx = next(i for i, (zi, _) in enumerate(out) if zi.filename == opf_name)
    text = out[idx][1].decode("utf-8", errors="replace")
    head = _xml_head(text)
    try:
        # B91: entity-safe parse — a known HTML named entity (&nbsp;)
        # becomes its numeric character reference first, so a calibre-era
        # OPF still reconciles; an unknown entity or real damage still
        # raises and takes the undecidable path below.
        root = ET.fromstring(_entity_safe_xml(text))
    except ET.ParseError:
        logger.warning("structural pass: unparseable OPF %s", opf_name)
        return ""
    manifest_el = root.find(_OPF_TAG + "manifest")
    spine = root.find(_OPF_TAG + "spine")
    if manifest_el is None or spine is None:
        return ""

    inventory: dict[str, tuple[str, str, str]] = {}   # id -> (href, media, properties)
    nav_href = ""
    for item in manifest_el.findall(_OPF_TAG + "item"):
        item_id = item.get("id", "")
        href = item.get("href", "")
        media = item.get("media-type", "")
        props = item.get("properties", "")
        inventory[item_id] = (href, media, props)
        if "nav" in props.split():
            nav_href = href

    opf_dir = posixpath.dirname(opf_name)
    dangling: set[str] = set()
    for item_id, (href, media, _props) in inventory.items():
        if media.endswith("xhtml+xml") or media == "text/html":
            base = posixpath.join(opf_dir, href) if opf_dir else href
            if resolve_in_archive(base, names) is None:
                dangling.add(item_id)
    for item_id in dangling:
        del inventory[item_id]
    if dangling:
        for item in list(manifest_el):
            if item.get("id", "") in dangling:
                manifest_el.remove(item)
                findings["manifest_dangling"] += 1

    dropped = 0
    for itemref in list(spine):
        if itemref.get("idref", "") not in inventory:
            spine.remove(itemref)
            dropped += 1
    findings["spine_dangling"] += dropped

    if not (dangling or dropped):
        return nav_href               # untouched — no rewrite (churn-free)

    ET.register_namespace("", "http://www.idpf.org/2007/opf")
    ET.register_namespace("dc", "http://purl.org/dc/elements/1.1/")
    body = ET.tostring(root, encoding="unicode")
    out[idx] = (out[idx][0], (head + body).encode("utf-8"))
    return nav_href


def _repair_nav(out: list[tuple[zipfile.ZipInfo, bytes]], nav_name: str,
                names: list[str], findings: dict[str, int]) -> None:
    """Drop EPUB3 nav entries whose anchor href does not resolve.

    Every ``<nav>`` element (toc, landmarks, …) is scanned: an anchor
    whose href resolves to no archive entry loses its enclosing ``<li>``
    (``nav_dangling``). hrefs resolve against the nav document's own
    directory; a fragment-only href (``#…``) is a same-document reference
    — the nav document itself is the target and exists in the archive —
    so it always resolves (B88; every pandoc ``--toc`` EPUB carries
    ``#toc`` in its landmarks); an empty href is likewise a reference to
    the current document (HTML5) and never dangling (B97). HTML named
    entities are parsed entity-safe (B91 — see ``_entity_safe_xml``). The
    document is rewritten only when something was dropped; the
    declaration/DOCTYPE prolog is preserved verbatim. Mutates ``out`` in
    place; pure otherwise.
    """
    idx = next((i for i, (zi, _) in enumerate(out) if zi.filename == nav_name),
               None)
    if idx is None:
        return
    text = out[idx][1].decode("utf-8", errors="replace")
    head = _xml_head(text)
    try:
        # B91: entity-safe parse — see _reconcile_opf/_entity_safe_xml.
        root = ET.fromstring(_entity_safe_xml(text))
    except ET.ParseError:
        return
    nav_dir = posixpath.dirname(nav_name)
    parents: dict[ET.Element, ET.Element] = {}
    for parent in root.iter():
        for child in parent:
            parents[child] = parent
    dropped: set[ET.Element] = set()
    for nav in root.iter(_XHTML_TAG + "nav"):
        for anchor in nav.iter(_XHTML_TAG + "a"):
            href = anchor.get("href", "")
            if not href or href.startswith("#"):
                # B88/B97: empty or fragment-only href — a same-document
                # reference (HTML5: an empty href targets the current
                # document); the nav document itself is the target and
                # exists in the archive, so it is never dangling.
                continue
            base = posixpath.join(nav_dir, href) if nav_dir else href
            if resolve_in_archive(base, names) is not None:
                continue
            el: ET.Element | None = anchor
            while el is not None and not el.tag.endswith("}li"):
                el = parents.get(el)
            if el is not None:
                dropped.add(el)
    if not dropped:
        return
    for el in dropped:
        holder = parents.get(el)
        if holder is not None:
            try:
                holder.remove(el)
            except ValueError:
                pass                  # ancestor already removed — best-effort
    findings["nav_dangling"] += len(dropped)
    ET.register_namespace("epub", "http://www.idpf.org/2007/ops")
    ET.register_namespace("", "http://www.w3.org/1999/xhtml")
    body = ET.tostring(root, encoding="unicode")
    out[idx] = (out[idx][0], (head + body).encode("utf-8"))


def compute_structural_repairs(
        entries: list[tuple[zipfile.ZipInfo, bytes]]
) -> tuple[list[tuple[zipfile.ZipInfo, bytes]], dict[str, int]]:
    """Reconcile an EPUB archive's package structure; return
    (rewritten entries, findings).

    Pure function — no file I/O. The post-hoc EPUB repair mode (roadmap
    78, ``--fix-epub``) runs this over every repaired archive AFTER the
    per-document XHTML pass: the package structure (``container.xml`` →
    OPF manifest↔spine → EPUB3 nav, via ``_locate_opf`` /
    ``_reconcile_opf`` / ``_repair_nav``) is what the content-document
    repairs never touched — a broken OPF or nav stayed broken under
    in-place patching. Every finding is an actual repair, so the pass
    rewrites only damaged files and is idempotent. The rebuild path
    (roadmap 74) does NOT run this: pandoc re-derives the whole
    structure from the source Markdown.
    """
    findings: dict[str, int] = dict.fromkeys(STRUCTURAL_REPAIR_CATEGORIES, 0)
    out = list(entries)
    opf_name = _locate_opf(out, findings)
    if opf_name is None:
        return out, findings
    names = [zi.filename for zi, _ in out]
    nav_href = _reconcile_opf(out, opf_name, names, findings)
    if nav_href:
        opf_dir = posixpath.dirname(opf_name)
        base = posixpath.join(opf_dir, nav_href) if opf_dir else nav_href
        nav_name = resolve_in_archive(base, names)
        if nav_name is not None:
            _repair_nav(out, nav_name, names, findings)
    return out, findings


def extract_cover(entries: list[tuple[zipfile.ZipInfo, bytes]]) -> tuple[bytes, str] | None:
    """The original EPUB's cover image from its OPF (roadmap 87).

    EPUB3: the manifest item carrying ``cover-image`` in its ``properties``;
    EPUB2: the ``<meta name="cover" content="ID">`` pointing at the manifest
    item with that id. The OPF is located read-only — the
    META-INF/container.xml rootfile full-path, falling back to the sole
    ``*.opf`` entry when the container is missing or unreadable (no
    container repair here: the caller may hold these entries for an exact
    restore, and ``_locate_opf``'s repairs would mutate them). The href
    resolves through the shared ``resolve_in_archive`` convention (archive_paths) with the
    nav resolution's opf-directory join. The bytes come back with an
    extension sniffed from magic bytes (png/jpeg/gif; undecidable →
    ``.png``, the pipeline's cover convention). Best-effort — a missing
    OPF, no cover item, an unreadable OPF, or a dangling href all return
    ``None``; never raises.

    >>> extract_cover([])   # no entries — no OPF, no cover
    None
    """
    try:
        by_name = {zi.filename: data for zi, data in entries}
        opf_name = _find_opf_name(by_name)
        if opf_name is None:
            return None
        opf = ET.fromstring(by_name[opf_name])
        href = _cover_href(opf)
        if href is None:
            return None
        opf_dir = posixpath.dirname(opf_name)
        base = posixpath.join(opf_dir, href) if opf_dir else href
        resolved = resolve_in_archive(base, list(by_name))
        if resolved is None:
            return None
        return by_name[resolved], _image_suffix(by_name[resolved])
    except Exception:  # best-effort — never fails the caller's pass
        return None


def _find_opf_name(by_name: dict[str, bytes]) -> str | None:
    """The OPF entry name — the container rootfile, else the sole *.opf.

    Read-only location (roadmap 87): the container.xml rootfile full-path
    when it parses and resolves to an entry; otherwise the sole ``*.opf``
    entry when exactly one exists (the decidable fallback). Never raises.
    """
    container = by_name.get("META-INF/container.xml")
    if container is not None:
        try:
            root = ET.fromstring(container)
        except ET.ParseError:
            root = None
        if root is not None:
            for node in root.iter():
                if node.tag.endswith("}rootfile"):
                    full = node.get("full-path")
                    if full and full in by_name:
                        return full
    opfs = sorted(n for n in by_name if n.lower().endswith(".opf"))
    return opfs[0] if len(opfs) == 1 else None


def _cover_href(opf: ET.Element) -> str | None:
    """The cover manifest item's href — EPUB3 cover-image first, EPUB2 second.

    EPUB3: the manifest item whose ``properties`` list carries
    ``cover-image``. EPUB2: the ``<meta name="cover" content="ID">``
    resolves to the manifest item with that id. Namespace-qualified tag
    matching (the :881 ``}li`` convention). None when neither shape
    occurs or the href is absent.
    """
    for node in opf.iter():
        if node.tag.endswith("}item") and \
                "cover-image" in (node.get("properties") or "").split():
            href = node.get("href")
            if href:
                return href
    cover_id = None
    for node in opf.iter():
        if node.tag.endswith("}meta") and node.get("name") == "cover":
            cover_id = node.get("content")
            break
    if cover_id:
        for node in opf.iter():
            if node.tag.endswith("}item") and node.get("id") == cover_id:
                href = node.get("href")
                if href:
                    return href
    return None


def _image_suffix(data: bytes) -> str:
    """Sniff an image's extension from its magic bytes; undecidable → .png.

    png/jpeg/gif are the EPUB cover formats that occur; anything else
    (or an empty payload) falls back to ``.png`` — the pipeline's cover
    convention (roadmap 87).
    """
    if data.startswith(b"\x89PNG"):
        return ".png"
    if data.startswith(b"\xff\xd8"):
        return ".jpg"
    if data.startswith(b"GIF"):
        return ".gif"
    return ".png"


def read_zip_entries(epub_file: Path) -> list[tuple[zipfile.ZipInfo, bytes]]:
    """Read every entry of ``epub_file`` as ``(ZipInfo, bytes)`` in archive
    order — the shared zip-read mechanics of the repair and structural
    passes (release-readiness A20). Raises ``zipfile.BadZipFile`` /
    ``OSError`` on a bad archive; each caller keeps its own error policy
    (the repair modes record "unreadable", the mathml pass returns 0).
    """
    with zipfile.ZipFile(epub_file) as zf:
        return [(zi, zf.read(zi.filename)) for zi in zf.infolist()]


def epub_year(epub_file: Path) -> int | None:
    """Best-effort publication year from an EPUB's OPF ``dc:date`` (roadmap 86).

    Locates the OPF read-only — the container rootfile, the sole-``.opf``
    fallback (the ``_find_opf_name`` convention; no container repair: the
    archive is read untouched) — and returns the year of its ``dc:date``
    (``metadata._year_from_date``, the shared year extractor), or None when
    the date is absent, unparseable, or the archive is unreadable. Never
    raises.

    >>> epub_year(Path("book.epub"))  # OPF dated 1776-01-01
    1776
    """
    try:
        from .metadata import _year_from_date  # lazy — the import-cycle guard
        by_name = {zi.filename: data for zi, data in read_zip_entries(epub_file)}
        opf_name = _find_opf_name(by_name)
        if opf_name is None:
            return None
        opf = ET.fromstring(by_name[opf_name])
        for node in opf.iter():
            if node.tag.endswith("}date"):
                year = _year_from_date(node.text)
                if year is not None:
                    return year
        return None
    except Exception:
        logger.debug("EPUB date read failed: %s", epub_file, exc_info=True)
        return None


def write_zip_entries(tmp: Path,
                      entries: list[tuple[zipfile.ZipInfo, bytes]]) -> None:
    """Write ``entries`` to ``tmp`` preserving order, ``compress_type``,
    and ``external_attr`` — the EPUB ordering rule (mimetype first, stored
    uncompressed; every other entry untouched). ``_ensure_mathml_props``
    established the convention; the repair write and the mathml pass share
    it (release-readiness A21). The caller owns the tmp naming, the atomic
    replace, and the cleanup.
    """
    with zipfile.ZipFile(tmp, "w") as zf:
        for zi, data in entries:
            new = zipfile.ZipInfo(zi.filename, date_time=zi.date_time)
            new.compress_type = zi.compress_type
            new.external_attr = zi.external_attr
            zf.writestr(new, data)


def _ensure_mathml_props(epub_file: Path) -> int:
    """Add ``properties="mathml"`` to every manifest item whose document
    contains ``<math`` (B82).

    EPUB 3.0 requires it (epubcheck OPF-014); pandoc marks the chapter items
    but misses nav.xhtml when a heading contains math — the same gap a calibre
    export left on an archived EPUB collection (measured). The zip rewrite is
    skipped entirely when no document carries math (the common case), so the
    batch path pays nothing. Tag-only surgery; author text untouched.
    Best-effort on both phases — a bad zip or an IO failure (read or write
    path) is logged and returns 0; the pass never fails a build (B90/B94).
    Returns the number of items fixed.
    """
    import posixpath

    try:
        entries = read_zip_entries(epub_file)
    except (zipfile.BadZipFile, OSError):
        # Best-effort structural pass: an unreadable result (bad zip or an
        # IO failure — the repair callers' convention) is for epubcheck to
        # report — this pass only declares properties, never fails a build
        # (B90).
        logger.debug("mathml pass skipped — not a readable zip: %s", epub_file)
        return 0

    # Fast path: no MathML anywhere — nothing to declare, leave the file alone.
    if not any(b"<math" in nd for zi, nd in entries
               if zi.filename.lower().endswith((".xhtml", ".html"))):
        return 0

    opf_i = next((i for i, (zi, _) in enumerate(entries)
                  if zi.filename.endswith(".opf")), None)
    if opf_i is None:
        return 0
    opf_zi, opf_nd = entries[opf_i]
    opf_dir = posixpath.dirname(opf_zi.filename)
    content = {zi.filename: nd for zi, nd in entries}
    n = 0

    def item_repl(m: re.Match[bytes]) -> bytes:
        """Declare the mathml property on one manifest item whose doc has <math>."""
        nonlocal n
        tag = m.group(0)
        href_m = re.search(rb'href="([^"#]+)', tag)
        if not href_m:
            return tag
        target = posixpath.normpath(
            (opf_dir + "/" + href_m.group(1).decode("utf-8", "replace")).lstrip("/"))
        if b"<math" not in content.get(target, b""):
            return tag
        pm = re.search(rb'properties="([^"]*)"', tag)
        if pm:
            if b"mathml" in pm.group(1).split():
                return tag  # already declared
            n += 1
            return re.sub(
                rb'properties="([^"]*)"',
                lambda q: b'properties="' + q.group(1)
                         + (b" mathml" if q.group(1) else b"mathml") + b'"',
                tag, count=1)
        n += 1
        if tag.endswith(b" />"):
            return tag[:-3] + b' properties="mathml" />'
        if tag.endswith(b"/>"):
            return tag[:-2] + b' properties="mathml"/>'
        return tag[:-1] + b' properties="mathml">'

    new_opf = re.sub(rb"<item\b[^>]*/?>", item_repl, opf_nd)
    if n == 0:
        return 0  # everything already declared — leave the file alone

    tmp = epub_file.with_suffix(".tmp.epub")
    swapped = [(zi, new_opf if i == opf_i else nd)
               for i, (zi, nd) in enumerate(entries)]
    try:
        write_zip_entries(tmp, swapped)
        # Roadmap 121: crash durability around the atomic swap — fsync the
        # rewritten zip's data before the rename, then the directory entry,
        # so a crash cannot roll the EPUB rewrite back. B94's best-effort
        # wrap below keeps any fsync failure non-fatal (the pass never
        # fails a build).
        fsync_file(tmp)
        os.replace(tmp, epub_file)  # atomic — a failed rewrite never halves the EPUB
        fsync_dir(epub_file)
    except OSError:
        # B94: best-effort like the read phase — a write-path IO failure
        # (read-only directory, ENOSPC) degrades silently instead of
        # propagating through the unwrapped call site (the pipeline once
        # recorded a complete EPUB as failed on it). The pass never fails
        # a build; the partial tmp is removed so no half-written copy is
        # left beside the original.
        logger.debug("mathml pass skipped — rewrite failed: %s", epub_file)
        tmp.unlink(missing_ok=True)
        return 0
    logger.info("mathml property added to %d manifest item(s): %s", n, epub_file.name)
    return n


def make_epub(
    md_file: Path,
    epub_file: Path,
    use_resource_path: bool = True,
    toc_depth: int = 2,
    split_level: int = 1,
    strict_epub: bool = False,
    cover: Path | None = None,
    force: bool = False,
    epubcheck: bool = True,
) -> tuple[bool, list[str]]:
    """Convert a Markdown file to EPUB3 using Pandoc.

    Args:
        md_file: Path to the Markdown file.
        epub_file: Path where the EPUB file will be written.
        use_resource_path: Whether to include the image folder as a resource path.
        toc_depth: Maximum depth of the TOC (1 or 2).
        split_level: Maximum heading level to split chapters at.
        strict_epub: If True, epubcheck ERROR/FATAL lines make the build fail.
            Default False — epubcheck findings are logged as warnings.
        cover: Optional cover image (B3). Rendered next to the Markdown and
            embedded via Pandoc `cover-image` metadata (epub3; B15).
        force: Rebuild even when the EPUB looks fresh (roadmap 74 — the
            ``--fix-epub --rebuild`` path bypasses the freshness skip).
        epubcheck: Run the best-effort build-time epubcheck probe after a
            successful build (roadmap 77 — default True, every existing
            caller unchanged). ``False`` skips the probe entirely: the
            repair mode's ``--no-epubcheck`` passes it through ``rebuild_epub_file``
            so a rebuild pays no epubcheck wait at all. With ``epubcheck=False``
            the ``strict_epub`` gate has no evidence to enforce (no probe,
            no ERROR/FATAL lines — the build passes).

    Returns:
        Tuple of (success: bool, messages: list of log messages).
    """
    messages = []  # human-readable log lines, returned to callers for display

    # Guard: missing or empty source markdown — nothing to build.
    if not md_file.exists() or md_file.stat().st_size == 0:
        logger.error(f"[EPUB ✗] markdown missing/empty: {md_file}")
        messages.append(f"[EPUB ✗] markdown missing/empty: {md_file}")
        return False, messages

    # Skip if the EPUB already exists, is non-empty (a zero-byte file left
    # behind by a killed build must not be treated as done), and is not older
    # than the Markdown it was built from (a stale EPUB must be rebuilt).
    # ``force`` bypasses the heuristic (roadmap 74): an explicit rebuild
    # re-derives the EPUB even when it looks fresh.
    if (not force and epub_file.exists() and epub_file.stat().st_size > 0
            and epub_file.stat().st_mtime > md_file.stat().st_mtime):
        # Fresh, non-empty EPUB newer than source: skip the expensive rebuild.
        logger.info(f"[EPUB SKIP] {epub_file.name}")
        messages.append(f"[EPUB SKIP] {epub_file.name}")
        return True, messages

    # Build on a temp copy so a failed/killed build never mutates the source
    # .md. The copy is paragraphised (roadmap 52): the source .md keeps its
    # line structure for LLM consumption, the EPUB gets real paragraphs.
    import tempfile
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", suffix=".md", dir=md_file.parent, delete=False
    ) as tmp:
        tmp.write(paragraphize(md_file.read_text(encoding="utf-8")))
        build_file = Path(tmp.name)
    try:
        build_file = _sanitize_and_chapterize(build_file)
        return _pandoc_build(build_file, epub_file, use_resource_path, toc_depth,
                             split_level, strict_epub, cover, messages,
                             epubcheck=epubcheck)
    finally:
        # Always remove the scratch file, even if the build fails or raises.
        try:
            build_file.unlink()
        except OSError:
            pass  # best-effort cleanup; a stray temp file is not fatal




def _classify_output(text: str) -> str:
    """Classify pandoc output as deterministic (never worth retrying) or transient."""
    t = text.lower()
    if "not found" in t or "not installed" in t or "invalid" in t or "usage" in t or ("cannot" in t and "resource" not in t):
        return "deterministic"
    return "transient"


def _append_output(messages: list[str], seen: set[str], text: str) -> None:
    """Append non-blank, non-duplicate lines of `text` to the messages list."""
    for line in text.strip().split("\n"):
        line = line.strip()
        if not line or line in seen:
            continue
        seen.add(line)
        messages.append(line)


def _empty_img(m: re.Match[str]) -> str:
    """Keep the alt text of an empty-src image (pandoc emits src='../' — RSC-007)."""
    alt = m.group(1).strip()
    return f"*{alt}*" if alt else ""  # keep alt as italics; drop it entirely if blank


def _clean_title_line(line: str) -> str:
    """Strip OCR markup from the front-matter title value (HTML tags + markdown links)."""
    hm = re.match(r'^(title:)\s*(.*)$', line)
    if not hm:
        return line  # non-title lines pass through untouched
    v = clean_text(hm.group(2))
    if not v:
        return ""  # drop the title key entirely if it cleans to nothing
    return f"{hm.group(1)} {v}"


def _clean_fm(m: re.Match[str]) -> str:
    """Drop empty scalar keys and strip OCR markup from the front-matter title."""
    header, body, footer = m.group(1), m.group(2), m.group(3)
    lines = [_clean_title_line(line) for line in body.splitlines() if line.strip()]
    lines = [line for line in lines if line]
    # Drop empty scalar keys (RSC-005) — but keep unknown keys intact.
    lines = [line for line in lines if not re.match(r'^(?:subject|author|creator|producer):\s*(?:""|\'\'|)\s*$', line)]
    return header + "\n".join(lines) + "\n" + footer


# Attribute shape for a well-formed <img> tag: XML-legal name="value"
# pairs. Malformed OCR tags (garbage names, unbalanced quotes, a nested
# <img> in alt) fail this match and take the repair path (B46).
_IMG_ATTR = r"[a-zA-Z_:][a-zA-Z0-9_.:-]*\s*=\s*(?:\"[^\"]*\"|'[^']*'|[^\s>]*)"
_IMG_WELL_FORMED = re.compile(rf"<img\b(?:\s+{_IMG_ATTR})*\s*/?>", re.IGNORECASE)


def _clean_ocr_alt(value: str) -> str:
    """Strip OCR noise from an extracted alt value (B46).

    Cuts at the first '&lt;' — a nested '<img' leaked into the attribute
    value — and trims trailing table-pipe debris.
    """
    return value.split("&lt;", 1)[0].rstrip("|").strip()


def _normalize_img(m: re.Match[str]) -> str:
    """Normalize a raw <img> tag from OCR output (B46).

    The match ends at the tag's '>' or the line end — never crossing a
    newline (the old lazy match swallowed real content up to a distant '>'
    on a later line; ch078). Classification against _IMG_WELL_FORMED:

      - Well-formed with src: kept as-is (the image is the content).
      - Well-formed without src: replaced by the alt text in italics
        (an unnamed resource, or no src at all, fails epubcheck RSC-005/007).
      - Malformed: the raw tag is dropped — emitting it verbatim fataled
        the chapter (invalid attribute names, nested tags, RSC-016). The
        first quoted src is rebuilt as a clean tag; else the first alt
        value is kept (cleaned by _clean_ocr_alt).

    Text after the match is untouched — re.sub replaces only the tag, so
    every tag on a line is processed (tables carry many per line).
    """
    tag = m.group(0)
    if _IMG_WELL_FORMED.match(tag):
        if re.search(r"\bsrc\s*=", tag, re.IGNORECASE):
            return tag  # has a src — keep the image
        alt = re.search(r'\balt\s*=\s*"([^"]*)"', tag) or re.search(r"\balt\s*=\s*'([^']*)'", tag)
        a = alt.group(1).strip() if alt else ""
        return f"*{a}*" if a else ""
    # Malformed: rebuild from the first quoted src, else keep the alt text.
    src = re.search(r'\bsrc\s*=\s*"([^"]*)"', tag)
    if src:
        return f'<img src="{src.group(1)}"/>'
    alt = (re.search(r'\balt\s*=\s*"([^"]*)"', tag)
           or re.search(r"\balt\s*=\s*'([^']*)'", tag)
           or re.search(r'\balt\s*=\s*"(.*)', tag))
    a = _clean_ocr_alt(alt.group(1)) if alt else ""
    return f"*{a}*" if a else ""


def _normalize_img_tags(text: str) -> tuple[str, int]:
    """Normalise raw <img> tags in ``text``; return (text, repaired count).

    Per-tag matching ends at the tag's '>' or the line end — the old lazy
    match crossed newlines and swallowed real content (ch078), and grabbing
    to EOL left later tags on the same line unprocessed (ch021 tables).
    Classification is ``_normalize_img`` (B46). Shared by the markdown and
    the XHTML repair engines (roadmap 71/72) — one owner, both paths.
    """
    return _count_changed(r"<img\b[^\n>]*(?:>|(?=\n|$))", _normalize_img,
                          text, flags=re.IGNORECASE)


def _sanitize_and_chapterize(build_file: Path) -> Path:
    """Sanitize + chapterize a scratch markdown file in place; returns its path."""
    sanitize_markdown(build_file)  # strip OCR constructs pandoc would choke on
    md_text = build_file.read_text(encoding="utf-8")
    build_file.write_text(chapterize(md_text), encoding="utf-8")  # demote non-chapter headings
    return build_file


def run_epubcheck(epub_file: Path, timeout: int = EPUBCHECK_TIMEOUT,
                  run: Callable[..., Any] | None = None) -> tuple[bool, list[str], list[str]]:
    """Run epubcheck against one EPUB — the shared build-time and audit-time owner.

    Returns ``(available, lines, bad)``: epubcheck absent from PATH yields
    ``(False, [], [])``; ``lines`` are the non-empty stdout+stderr lines in
    order; ``bad`` are the stripped ERROR/FATAL lines. Raises on a failed run —
    each caller keeps its own policy: the build warns and continues unless
    strict_epub, the corpus audit records "error" and moves on.

    B43 hardening lives here: epubcheck output quotes the book's content, so
    the run replaces invalid bytes instead of raising on the strict decode.
    ``run`` injects the subprocess entry point so the calling module's own
    ``subprocess`` reference stays the test-patchable seam; it defaults to
    this module's (resolved at call time, so module-attribute patches apply).
    """
    if shutil.which("epubcheck") is None:
        return False, [], []
    runner: Callable[..., Any] = run if run is not None else subprocess.run
    proc = runner(["epubcheck", str(epub_file)], capture_output=True, text=True,
                  encoding="utf-8", errors="replace", timeout=timeout)
    lines = [ln for ln in (proc.stdout + proc.stderr).splitlines() if ln.strip()]
    bad = [ln.strip() for ln in lines if re.search(r"\b(ERROR|FATAL)\b", ln)]
    return True, lines, bad


def _pandoc_build(md_file: Path, epub_file: Path, use_resource_path: bool, toc_depth: int, split_level: int, strict_epub: bool, cover: Path | None, messages: list[str], epubcheck: bool = True) -> tuple[bool, list[str]]:
    """Run pandoc on the scratch markdown file.

    Returns (success, messages). Side effects: appends log lines to `messages`.
    ``epubcheck`` (roadmap 77, passed through from ``make_epub``) gates the
    best-effort build-time epubcheck probe after a successful build —
    ``False`` skips it entirely (the repair mode's ``--no-epubcheck``);
    the ``strict_epub`` gate then has no evidence to enforce.
    """

    # Build pandoc command
    cmd = [
        "pandoc",
        str(md_file),
        "--from=gfm",
        "--to=epub3",
        "--output", str(epub_file),
        "--toc",
        f"--toc-depth={toc_depth}",
        f"--split-level={split_level}",
    ]
    if cover is not None and Path(cover).exists():
        # B15: pandoc's EPUB writer keys off `cover-image` (not `cover`) —
        # the old key was silently ignored, so EPUBs shipped cover-less.
        cmd += ["--metadata", f"cover-image:{cover}"]
    if use_resource_path:
        # Let pandoc find images next to the Markdown
        cmd += ["--resource-path", str(md_file.parent)]

    logger.info(f"Pandoc: {' '.join(cmd)}")

    # Retry transient failures (e.g. disk full, temporary resource exhaustion)
    # with backoff. Deterministic failures (timeout, pandoc missing, invalid
    # input) are not retried.
    max_attempts = 3
    backoff_seconds = 5
    result = None
    seen: set[str] = set()  # dedupe identical stdout/stderr lines across attempts

    for attempt in range(1, max_attempts + 1):
        try:
            # B43 hardening: pandoc output can quote book content; the decode
            # contract lives in subprocess_utils.run_text (cohesion pass step 7).
            result = run_text(cmd, PANDOC_TIMEOUT_S)  # 30 min timeout per EPUB
            _append_output(messages, seen, result.stdout + result.stderr)

            if result.returncode == 0:
                break  # success — don't enter the retry path

            outcome = _classify_output(result.stdout + result.stderr)
            logger.error(f"pandoc exited with code {result.returncode} for {md_file.name} (attempt {attempt}/{max_attempts}): {outcome}")
            if outcome == "deterministic" or attempt >= max_attempts:
                return False, messages  # no useful retry left
            logger.info(f"Retrying pandoc in {backoff_seconds}s…")
            time.sleep(backoff_seconds)  # linear backoff, doubled each retry
            backoff_seconds *= 2
            continue
        except subprocess.TimeoutExpired:
            logger.error(f"pandoc timed out (1800s) for {md_file.name}")
            return False, messages
        except FileNotFoundError:
            logger.error("pandoc not found in PATH")
            messages.append("  [EPUB ✗] pandoc not found in PATH")
            return False, messages
        except Exception as e:
            logger.error(f"pandoc error for {md_file.name}: {e}")
            messages.append(f"  [EPUB ✗] pandoc error: {e}")
            return False, messages

    # Defensive: exhausted attempts without a successful run
    if result is None or result.returncode != 0:
        logger.error(f"pandoc failed after {max_attempts} attempts for {md_file.name}")
        return False, messages

    if not epub_file.exists():
        logger.error(f"EPUB file not generated: {epub_file}")
        return False, messages

    # B82: heading math lands <math> in nav.xhtml without the OPF mathml
    # property (pandoc marks chapter items only) — OPF-014 under strict
    # epubcheck. Declare the property on every item whose document has math;
    # the pass is a no-op (no zip rewrite) when nothing carries math.
    _ensure_mathml_props(epub_file)

    # Optionally validate with epubcheck. Epubcheck complaints are non-fatal
    # by default — surface them as warnings and ignore the outcome. With
    # strict_epub, ERROR/FATAL lines make the build fail loudly. The run and
    # the ERROR/FATAL classification live in run_epubcheck (shared owner with
    # the corpus audit — cohesion pass step 3). ``epubcheck=False`` (roadmap
    # 77 — the repair --no-epubcheck path) skips the probe entirely; the
    # strict_epub gate then has no evidence to enforce and the build passes.
    epubcheck_errors: list[str] = []
    if result.returncode == 0 and epubcheck:
        try:
            available, lines, bad = run_epubcheck(epub_file, EPUBCHECK_TIMEOUT)
            if available:
                for line in lines:
                    logger.warning(f"epubcheck: {line}")
                if strict_epub:
                    epubcheck_errors = bad
        except Exception as e:
            logger.warning(f"epubcheck failed: {e}")  # validation is best-effort

    if strict_epub and epubcheck_errors:
        for msg in epubcheck_errors:
            messages.append(f"  [EPUB ✗] epubcheck: {msg}")
        logger.error(f"[EPUB ✗] epubcheck failed for {epub_file.name}")
        return False, messages

    logger.info(f"[EPUB ✓] {epub_file.name}")
    return True, messages


if __name__ == "__main__":
    import argparse
    import sys

    # CLI entry point: convert a Markdown file to EPUB
    parser = argparse.ArgumentParser(description="Convert Markdown to EPUB")
    parser.add_argument("md_file", type=Path, help="Input Markdown file")
    parser.add_argument("--output", type=Path, default=None, help="Output EPUB file")
    parser.add_argument("--toc-depth", type=int, default=2, help="TOC depth")
    parser.add_argument("--split-level", type=int, default=1, help="Split chapter level")
    parser.add_argument("--strict-epub", action="store_true", help="Fail if epubcheck reports ERROR/FATAL")
    parser.add_argument("--cover", type=Path, default=None, help="Cover image (epub3)")

    args = parser.parse_args()

    from .validation import check_int_range, resolve_existing_file
    try:
        # Validate numeric ranges and that input/cover files exist before building.
        args.toc_depth = check_int_range(args.toc_depth, 0, 9, "toc-depth")
        args.split_level = check_int_range(args.split_level, 0, 9, "split-level")
        md_file = resolve_existing_file(args.md_file, "md_file")
        if args.output is not None:
            args.output = args.output.expanduser()
        if args.cover is not None:
            args.cover = resolve_existing_file(args.cover, "cover")
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)  # CLI usage error exit code

    # Default output: same folder as the input, .epub extension — the shared
    # paths.sibling_epub owner (cohesion pass step 18 / A12).
    epub_file = (
        args.output.resolve()
        if args.output
        else sibling_epub(md_file)
    )

    success, messages = make_epub(md_file, epub_file, use_resource_path=True, strict_epub=args.strict_epub, cover=args.cover)

    print("\n".join(messages))
    sys.exit(0 if success else 1)  # 0 on success, 1 on build failure
