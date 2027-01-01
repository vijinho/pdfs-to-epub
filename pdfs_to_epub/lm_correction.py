"""Quality-gated LM post-correction of flagged books (roadmap 48).

The reprocessing queue (``.reprocess.jsonl``, written by items 46/47 and by
the repair-mode triage — roadmap 80: needs-reconversion verdicts) is the
designed seam: a flagged book's Markdown is corrected by a small local LM,
self-verified, and rebuilt to EPUB when the verification passes. The pass
never polishes — it repairs OCR errors only (author's words sacred), and
runs over flagged books only (gating keeps the cost bounded; the evidence
base: "Cleaning Dirty Books" EMNLP 2021 corrects 6x more errors than it
introduces; the GPT post-OCR study gates on quality estimation because LLMs
over-correct already-good output).

Verification is objective and reuses the existing gates: the corrected text
must not drop the book's word-form ratio (book_quality metrics), the
token-level change rate must stay under the rewrite cap, and the structure
must not drop (front matter, tag counts, pipe rows — the change ratio
cannot see a two-tag loss). Books failing verification keep their original
Markdown untouched and stay flagged for human review (the tiered workflow in
docs/agents/editor.md §Light-editing; its batching tooling is roadmap 56). The
front matter block and every <table> block are additionally protected
deterministically — corrected around, never inside.

The LM backend is optional and machine-conditional, with two interchangeable
implementations behind the same ``generate`` seam (roadmap 67): the local MLX
adapter (``mlx_lm`` on Apple Silicon, opt-in like the surya MLX backend — a
small 8-bit instruct model loaded once per process) and a remote
OpenAI-compatible backend selected by ``PDFS_EPUB_LM_BASE_URL`` (any compute
host can use any LLM host — llama.cpp, vLLM, an Ollama OpenAI shim). With no
backend configured the pass skips with a warning and the queue stays
untouched. Nothing here ever raises into the caller — a correction failure is
a recorded verdict, not a conversion failure.
"""

from __future__ import annotations

import difflib
import json
import logging
import os
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast
from urllib.request import Request, urlopen  # stdlib HTTP — no new dependency

from .json_utils import append_jsonl
from .text_utils import FRONT_MATTER_RE

logger = logging.getLogger(__name__)

# ── Model + prompt constants (single-sourced into quality_rules.THRESHOLDS) ──

# Default correction model: a small 8-bit instruct LM sized for the 16 GB
# production machine sharing memory with the surya OCR server. Apache-2.0;
# overridable per host via PDFS_EPUB_LM_MODEL.
LM_MODEL_DEFAULT = "mlx-community/Qwen3-4B-Instruct-2507-8bit"

# Rewrite cap: token-level edit distance between original and corrected text
# above this rejects the correction — the LM rewrote/hallucinated rather
# than repaired. Flagged books are heavily damaged (word-form ratios
# 0.22–0.38 measured on the live queue, 2026-12-29), so legitimate repairs
# move many tokens; the cap sits above that band and catches full rewrites.
LM_CHANGE_MAX_RATIO = 0.30

# Correction chunk size in characters. Paragraphs are atomic units; chunks
# pack paragraphs up to this size. ~4000 chars ≈ 1000–1300 tokens input —
# comfortable for a 4B model and focused enough to keep repairs local.
LM_CHUNK_MAX_CHARS = 4000

# Generation cap per chunk (tokens). Output ≈ input size for a repair pass;
# 2048 leaves ~2x headroom over the chunk's token count and bounds a runaway
# generation. A truncated chunk is detected and the original text kept.
LM_MAX_NEW_TOKENS = 2048

# Per-request timeout (seconds) for the remote backend (roadmap 67). A chunk
# is ~1000–1300 input tokens; the cap is generous for a slow remote host and
# bounds a hung server — a timeout raises, and the per-chunk retry (roadmap 60)
# turns it into a recorded fallback, never a lost book.
LM_REMOTE_TIMEOUT_SECONDS = 300

# Retry budget for a failed chunk (roadmap 60). Transient backend failures
# are a real failure mode on the 16 GB production machine (Metal OOM under
# OCR contention), and a transient blip silently leaves one chunk uncorrected
# while the book still verifies whole. One retry after a short backoff turns
# blips into repairs; persistent failure still falls back to the original
# text unchanged (best-effort by design).
LM_CHUNK_RETRIES = 1
LM_CHUNK_RETRY_BACKOFF_SECONDS = 2.0

# Correction policy prompt — the fidelity-restoration voice (docs/agents/editor.md).
# Repair, never rewrite; structure and archaic spelling preserved as printed.
CORRECTION_SYSTEM_PROMPT = (
    "You repair OCR errors in extracted book text. The text came from "
    "optical character recognition of scanned pages, so expect fused words "
    "('thewayof'), broken letter-spacing ('s ometimes'), substituted "
    "characters (\"ca 't\"), dropped spaces, and garbled fragments.\n"
    "\n"
    "Rules:\n"
    "- Fix OCR errors: restore missing spaces, repair garbled words, fix "
    "broken punctuation and letter case.\n"
    "- Never change the author's words, word order, or style. Do not "
    "polish, summarise, or add content.\n"
    "- Preserve the Markdown structure: headings (#), lists, tables, "
    "bold/italic markers.\n"
    "- Preserve inline HTML tags exactly (<i>, <b>, <em>, <strong>, "
    "<span>): never remove, unwrap, or re-flow them.\n"
    "- Keep pipe-table rows exactly as printed: one row per line; do not "
    "merge, split, or re-wrap rows.\n"
    "- Preserve proper nouns, archaic spelling, and technical terminology "
    "as printed.\n"
    "- If a passage is already correct, return it unchanged. If unsure, "
    "leave it unchanged.\n"
    "- Return only the corrected text — no commentary, no explanations."
)

# Paragraph separator: one or more blank lines.
_PARA_SPLIT_RE = re.compile(r"\n\s*\n")

# Front matter block: the YAML header at the top of the file (the metadata
# pandoc reads for dc:title/author/date). The 2026-12-29 production validation
# found the LM dropping it under the repair prompt — the EPUB build then lost
# dc:title. Protected deterministically: split off before chunking, reattach.
# The block shape is the shared FRONT_MATTER_RE (text_utils, cohesion pass
# step 9) — same line-based pattern as before, single owner now.

# Raw HTML table blocks. The same validation found the LM reflowing a
# single-line <table> into many lines, after which pandoc emitted an empty
# <table> plus orphaned <tr>/<td> rows (RSC-005). Protected deterministically:
# corrected around, never inside. The capture group keeps the matched blocks
# in re.split's result (odd indices) — without it the separators are dropped
# and the tables would be lost.
_HTML_TABLE_RE = re.compile(r"(<table\b.*?</table>)", re.IGNORECASE | re.DOTALL)

# Structural + inline tags whose opening count must not drop during repair —
# the change ratio cannot see a two-tag loss (98 -> 96 <i> measured on the
# validation book), so the verification counts them explicitly.
_STRUCTURAL_TAGS = ("table", "tr", "td", "b", "i", "em", "strong")

# A pipe-table row: a line starting and ending with a pipe. The row count
# must not drop (the LM may add trailing whitespace harmlessly; dropping or
# merging rows is the regression to catch).
_PIPE_ROW_RE = re.compile(r"^\s*\|.*\|\s*$", re.MULTILINE)


# ── Chunking ─────────────────────────────────────────────────────────────────

def chunk_markdown(text: str, max_chars: int = LM_CHUNK_MAX_CHARS) -> list[str]:
    """Split Markdown into correction-sized chunks on paragraph boundaries.

    Paragraphs are atomic — a paragraph larger than ``max_chars`` becomes
    its own chunk (never split mid-paragraph, so a repair sees whole
    thoughts). Chunks pack consecutive paragraphs up to ``max_chars``;
    rejoining them with blank lines reproduces the text (blank-line runs
    normalise to exactly one blank line).

    >>> chunk_markdown("one\\n\\ntwo", 3)   # each paragraph its own chunk
    ['one', 'two']
    """
    paragraphs = [p for p in _PARA_SPLIT_RE.split(text) if p.strip()]
    chunks: list[str] = []
    current: list[str] = []
    current_len = 0
    for para in paragraphs:
        if current and current_len + 2 + len(para) > max_chars:
            chunks.append("\n\n".join(current))
            current, current_len = [], 0
        current.append(para)
        current_len += (2 if current_len else 0) + len(para)
    if current:
        chunks.append("\n\n".join(current))
    return chunks


# ── Change measurement + verification ────────────────────────────────────────

def change_ratio(before: str, after: str) -> float:
    """Token-level edit distance between two texts, in [0, 1].

    Whitespace-tokenised; 0.0 when identical. A difflib approximation of
    the edit ratio (triage metric, not editorial-grade Levenshtein) — fine
    for the rewrite cap, where the signal is coarse (repairs < cap,
    rewrites far above it).
    """
    a = before.split()
    b = after.split()
    if not a and not b:
        return 0.0
    if not a or not b:
        return 1.0
    sim = difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()
    return round(1.0 - sim, 4)


def cer(reference: str, hypothesis: str) -> float:
    """Character error rate between reference and hypothesis texts.

    The calibration metric for hand-read samples (the item's verification
    gate: CER on a hand-read sample before trusting the pass). A
    difflib-based approximation of (S+D+I)/N — same coarse-scale rationale
    as change_ratio.
    """
    if not reference:
        return 0.0 if not hypothesis else 1.0
    sim = difflib.SequenceMatcher(None, reference, hypothesis,
                                 autojunk=False).ratio()
    return round(1.0 - sim, 4)


def verify_correction(before: str, after: str,
                      pre_metrics: dict[str, Any],
                      post_metrics: dict[str, Any]) -> tuple[bool, str]:
    """Self-verification: did the LM correct, or rewrite? (roadmap 48 gate)

    Objective checks, all reusing existing measurements or pure-text counts:
    1. Rewrite cap — token-level change_ratio must stay at or below
       LM_CHANGE_MAX_RATIO (above it the LM rewrote rather than repaired).
    2. Structural non-regression — the front matter block, the opening-tag
       counts of the structural/inline tags, and the pipe-table row count must
       not drop. The change ratio cannot see a two-tag loss (the 2026-12-29
       validation measured 98 -> 96 <i> with the prose fidelity intact), so
       the structure is counted explicitly. Front matter and <table> blocks
       are protected by construction; the check is belt-and-braces.
    3. Score non-regression — the book's word-form ratio (book_quality
       metrics) must not drop (post < pre means the correction broke text
       the gate already accepted). Undecidable ratios (None, short texts)
       skip the check.

    Returns (verified, reason). Never raises.
    """
    if not after.strip():
        return False, "empty corrected text"
    change = change_ratio(before, after)
    if change > LM_CHANGE_MAX_RATIO:
        return False, f"change ratio {change:.3f} exceeds cap {LM_CHANGE_MAX_RATIO}"
    fm = FRONT_MATTER_RE.match(before)
    if fm and not after.startswith(fm.group(0)):
        return False, "front matter block not preserved"
    for tag in _STRUCTURAL_TAGS:
        pre_n = len(re.findall(rf"<{tag}\b", before))
        post_n = len(re.findall(rf"<{tag}\b", after))
        if post_n < pre_n:
            return False, f"<{tag}> tags dropped {pre_n} -> {post_n}"
    pre_rows = len(_PIPE_ROW_RE.findall(before))
    post_rows = len(_PIPE_ROW_RE.findall(after))
    if post_rows < pre_rows:
        return False, f"pipe-table rows dropped {pre_rows} -> {post_rows}"
    pre = pre_metrics.get("word_form_ratio")
    post = post_metrics.get("word_form_ratio")
    if pre is not None and post is not None and post < pre:
        return False, f"word-form ratio dropped {pre:.4f} -> {post:.4f}"
    return True, f"change ratio {change:.3f}"


def correct_markdown(text: str, generate: Callable[[str], str],
                     progress: Callable[[int, int], None] | None = None) -> str:
    """Correct a book's Markdown chunk-by-chunk through an LM callable.

    ``generate(prompt)`` is the injected backend seam (the MLX adapter in
    production; fakes in tests). The system prompt is prepended to each
    chunk; a failing or empty chunk keeps the original text (best-effort —
    one bad chunk never loses the book). Chunks rejoin with blank lines.

    ``progress(done, total)`` (optional, roadmap 59) fires after every chunk
    with the book-level chunk counters (1-based ``done`` over ``total``) —
    the observability seam for the production pass's log. Protected regions
    carry no chunks, so ``total`` counts the prose chunks only.

    Two structural regions are protected deterministically — the 2026-12-29
    production validation found the LM dropping the YAML front matter and
    reflowing HTML tables (both lost at EPUB build time, neither visible to
    the change ratio): the leading front matter block and every ``<table>``
    block are split off before chunking and reattached byte-identical; only
    the prose between them is corrected.
    """
    fm = FRONT_MATTER_RE.match(text)
    if fm:
        return fm.group(0) + _correct_segments(text[fm.end():], generate, progress)
    return _correct_segments(text, generate, progress)


def _correct_segments(body: str, generate: Callable[[str], str],
                      progress: Callable[[int, int], None] | None = None) -> str:
    """Correct the prose segments of ``body``, keeping <table> blocks verbatim.

    ``_HTML_TABLE_RE.split`` yields prose/table/prose/... (odd indices are the
    table blocks). The prose chunks are computed up front so ``progress``
    sees the book's true chunk count (roadmap 59 — protected regions carry
    no chunks), then each chunk is corrected in order and each table block
    is reattached unchanged. The segment's own surrounding whitespace is
    preserved (the correction works on the stripped content), so the layout
    around a protected table survives byte-exactly.
    """
    parts = _HTML_TABLE_RE.split(body)
    # Per part: (verbatim?, lead, trail, chunks) — verbatim parts (table
    # blocks and empty gaps) carry the block itself in ``lead`` and no chunks.
    work: list[tuple[bool, str, str, list[str]]] = []
    total = 0
    for i, part in enumerate(parts):
        if i % 2 == 1 or not part:
            work.append((True, part, "", []))
        else:
            lead = part[:len(part) - len(part.lstrip())]
            trail = part[len(part.rstrip()):]
            chunks = chunk_markdown(part.strip(), LM_CHUNK_MAX_CHARS)
            work.append((False, lead, trail, chunks))
            total += len(chunks)
    done = 0
    out: list[str] = []
    for verbatim, lead, trail, chunks in work:
        if verbatim:
            out.append(lead)
            continue
        corrected: list[str] = []
        for chunk in chunks:
            corrected.append(_correct_one_chunk(chunk, generate))
            done += 1
            if progress is not None:
                progress(done, total)
        out.append(lead + "\n\n".join(corrected) + trail)
    return "".join(out)


def _correct_one_chunk(chunk: str, generate: Callable[[str], str]) -> str:
    """Correct one chunk through ``generate`` (best-effort).

    A transient backend failure gets one retry after a short backoff
    (roadmap 60 — Metal OOM under OCR contention is a real failure mode on
    the production box). A raising or empty generation on the last attempt
    keeps the original chunk — one bad chunk never loses the book.
    """
    prompt = f"{CORRECTION_SYSTEM_PROMPT}\n\n---\n{chunk}"
    for attempt in range(LM_CHUNK_RETRIES + 1):
        try:
            result = generate(prompt)
        except Exception:
            if attempt < LM_CHUNK_RETRIES:
                logger.warning("LM chunk failed — retrying after backoff",
                               exc_info=True)
                time.sleep(LM_CHUNK_RETRY_BACKOFF_SECONDS)
                continue
            logger.warning("LM chunk failed — keeping original text",
                           exc_info=True)
            result = ""
        if not result or not result.strip():
            return chunk              # empty generation: keep original
        return result.strip()
    return chunk                      # defensive — unreachable with RETRIES >= 0


def correct_book(text: str, generate: Callable[[str], str],
                 vocab: frozenset[str],
                 progress: Callable[[int, int], None] | None = None) -> dict[str, Any]:
    """Correct one book's text and verify it (the per-book pass).

    ``progress`` (optional, roadmap 59) is forwarded to ``correct_markdown``
    so the caller can report per-chunk progress through its own seam.

    Returns {"corrected", "verified", "reason", "change_ratio",
    "pre_ratio", "post_ratio"} — metrics come from book_quality so the
    verification reuses the existing gate measurements. Never raises.
    """
    from .book_quality import book_metrics
    from .text_quality import load_vocabulary

    v = vocab if vocab is not None else load_vocabulary()
    if v is None:
        v = frozenset()          # no reference vocabulary — the ratio
        # check degrades to undecidable (0.0 vs 0.0, never rejects)
    pre = book_metrics(text, v) if text.strip() else {}
    corrected = correct_markdown(text, generate, progress) if text.strip() else text
    post = book_metrics(corrected, v) if corrected.strip() else {}
    verified, reason = verify_correction(text, corrected, pre, post)
    return {
        "corrected": corrected,
        "verified": verified,
        "reason": reason,
        "change_ratio": change_ratio(text, corrected),
        "pre_ratio": pre.get("word_form_ratio"),
        "post_ratio": post.get("word_form_ratio"),
    }


# ── The queue consumer ───────────────────────────────────────────────────────

def _resolve_queued_markdown(src: Path, output_dir: Path, source_dir: Path,
                             preserve_folders: bool) -> Path | None:
    """Resolve a reprocessing-queue record to its Markdown (roadmap 80).

    Standard records (items 46/47) are keyed by the source PDF — the
    ``md_path_for`` layout derivation as before. Repair-triage records
    (roadmap 80) are keyed by the repaired file the repair pass saw: an
    ``.md`` source IS the Markdown; an ``.epub`` source resolves through
    the same layout derivation (the default layout keeps the EPUB beside
    the source PDF) with the explicit-output convention (the EPUB sits
    beside its Markdown) as the fallback. ``None`` when no Markdown can
    be derived — the caller records missing-markdown, never raises. The
    PDF path keeps its exact prior behaviour (a ``ValueError`` from the
    layout derivation still reaches the caller's error verdict).
    """
    from .paths import md_path_for
    if src.suffix == ".md":
        return src
    if src.suffix == ".epub":
        try:
            return md_path_for(output_dir, source_dir, src, preserve_folders)
        except ValueError:
            sibling = src.parent / f"{src.stem}.md"
            return sibling if sibling.exists() else None
    return md_path_for(output_dir, source_dir, src, preserve_folders)


def _resolve_rebuild_target(src: Path, md: Path, source_dir: Path,
                            output_dir: Path, explicit_output: bool,
                            preserve_folders: bool) -> Path | None:
    """Resolve the EPUB rebuild target for a queue record (roadmap 80).

    Standard records are keyed by the source PDF — ``epub_path_for`` as
    before. Repair-triage records: an ``.epub`` source rebuilds in place
    (the record's source IS the EPUB the repair pass saw — exact, layout-
    independent); an ``.md`` source follows the run's layout convention
    (explicit output — the EPUB beside the Markdown; default — beside
    the source PDF, derived by inverting the Markdown layout through the
    source-relative relative path). ``None`` when it cannot be derived —
    the corrected Markdown stands without a rebuild, never raises.
    """
    from .paths import epub_path_for
    if src.suffix == ".epub":
        return src
    if src.suffix == ".md":
        if explicit_output:
            return md.parent / f"{md.stem}.epub"
        try:
            rel = md.parent.parent.relative_to(output_dir)
        except ValueError:
            return None          # Markdown outside the output layout
        return source_dir / rel / f"{md.stem}.epub"
    return epub_path_for(src, source_dir, output_dir, explicit_output,
                         preserve_folders)


def _repair_triage_archaic(src: Path, output_dir: Path, source_dir: Path,
                           preserve_folders: bool,
                           explicit_output: bool) -> bool:
    """Whether a repair-triage record's book predates the archaic cliff (roadmap 86).

    Repair-triage records are keyed by the repaired file the repair pass saw
    (``.md``/``.epub``), so ``is_archaic_era`` on the record source never
    resolves — it expects a PDF (the curated ``metadata.opf`` beside it, the
    PDF's embedded date a fallback proxy). The era comes from the original
    source instead, best-effort, in order:

    1. the source PDF — beside the EPUB (same folder, same stem: the default
       layout keeps the EPUB beside the source PDF) when the record is
       EPUB-keyed, or derived from the Markdown by inverting the layout (the
       Markdown sits at ``<output>/<rel_parent>/<stem>/<stem>.md``; the PDF
       at ``<source>/<rel_parent>/<stem>.pdf`` — the same inversion the
       roadmap 80 rebuild target uses). ``is_archaic_era`` — the curated OPF
       wins (roadmap 57);
    2. the EPUB's own OPF ``dc:date`` (``epub.epub_year``) — the record's
       EPUB itself when EPUB-keyed, the layout-derived rebuild target
       otherwise (the roadmap 80 helper). A pipeline build carries the
       curated date in its front matter; an EPUB built elsewhere carries its
       own.

    Undecidable — no candidate, no date, any failure — returns False: the
    standard path applies (undecidable is not evidence of damage). Never
    raises.
    """
    from .epub import epub_year
    from .metadata import ARCHAIC_CUTOFF_YEAR, is_archaic_era
    try:
        if src.suffix == ".epub":
            # The source PDF beside the EPUB — same folder, same stem.
            pdf = src.parent / f"{src.stem}.pdf"
            if pdf.is_file() and is_archaic_era(pdf):
                return True
            # The EPUB's own OPF date.
            year = epub_year(src)
            return year is not None and year < ARCHAIC_CUTOFF_YEAR
        # Markdown-keyed (and a defensive PDF-keyed record — the layout
        # derivation resolves a PDF source through md_path_for as before):
        # resolve the Markdown, invert the layout to the source PDF, then
        # try the rebuild target's EPUB date.
        md = _resolve_queued_markdown(src, output_dir, source_dir,
                                      preserve_folders)
        if md is None or md.suffix != ".md":
            return False
        try:
            rel = md.parent.parent.relative_to(Path(output_dir))
            pdf = Path(source_dir) / rel / f"{md.stem}.pdf"
            if pdf.is_file() and is_archaic_era(pdf):
                return True
        except ValueError:
            pass                          # Markdown outside the output layout
        target = _resolve_rebuild_target(src, md, Path(source_dir),
                                         Path(output_dir), explicit_output,
                                         preserve_folders)
        if target is not None and target.is_file():
            year = epub_year(target)
            if year is not None and year < ARCHAIC_CUTOFF_YEAR:
                return True
        return False
    except Exception:
        logger.debug("era resolution failed for %s", src, exc_info=True)
        return False


def run_lm_correction(output_dir: Path, generate: Callable[[str], str], *,
                      source_dir: Path, preserve_folders: bool = True,
                      explicit_output: bool = True, strict_epub: bool = False,
                      emit: Callable[..., None] | None = None,
                      build_epub: Callable[..., Any] | None = None,
                      vocab: frozenset[str] | None = None,
                      push_calibre: Callable[[Path], bool] | None = None) -> dict[str, Any]:
    """Consume the reprocessing queue with LM correction (roadmap 48).

    Reads ``<output_dir>/.reprocess.jsonl`` (deduplicated by source), and
    for each flagged book: resolves its Markdown (roadmap 80 — standard
    records are keyed by the source PDF; repair-triage records are keyed
    by the repaired Markdown/EPUB the repair pass saw, resolved through
    the layout convention, best-effort — an undecidable target is a
    recorded verdict, never a raise), skips archaic-era book-quality and
    repair-triage flags (items 57 + 86 — the word-form ratio is advisory
    for pre-1826 books, so there is nothing damaged to repair; the
    repair-triage era resolves through the original source, undecidable
    keeps the standard path), corrects the
    text through ``generate``, verifies it, and on verification writes the
    corrected Markdown in place (the original preserved as
    ``<stem>.lm-original.md`` for review/diff — item 56's pattern review
    consumes the pair) and rebuilds the EPUB (the rebuild target follows
    the same accommodation — an ``.epub``-keyed record rebuilds in place,
    an ``.md``-keyed record follows the layout convention; an
    undecidable target skips the rebuild, the corrected Markdown stands).
    Rejected books keep their
    original Markdown and stay flagged for human review. One record per
    book appends to ``<output_dir>/.lm-correction.jsonl`` (the queue's
    sibling convention). Returns a summary dict; never raises into the
    caller — a per-book failure is a recorded verdict. Per-chunk progress
    lines (roadmap 59 — chunk n/m, elapsed, rolling rate, ETA) report
    through the same ``emit`` seam while a book is being corrected.
    ``push_calibre(epub_path)`` (optional, roadmap 61 — the CLI gates it on
    its calibre setting) pushes each rebuilt EPUB back into the Calibre
    library; best-effort, a failed push is recorded never fatal.
    """
    from .metadata import is_archaic_era
    from .text_quality import load_vocabulary

    say = emit if emit is not None else (lambda *a, **k: None)
    queue_path = Path(output_dir) / ".reprocess.jsonl"
    summary: dict[str, Any] = {"queued": 0, "unique": 0, "corrected": 0,
                               "rejected": 0, "skipped_archaic": 0,
                               "skipped_missing": 0, "already_corrected": 0,
                               "epub_rebuilt": 0, "calibre_pushed": 0,
                               "errors": 0}
    # Inline read on purpose (not load_jsonl): summary["queued"] below counts
    # the RAW lines, blank and malformed included — a site semantic.
    try:
        lines = queue_path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return summary                      # no queue — nothing to do
    records: list[dict[str, Any]] = []
    seen: set[str] = set()
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue                        # malformed line — skip, best-effort
        src_key = str(rec.get("source") or "")
        if not src_key or src_key in seen:
            continue                        # dedupe: one correction per book
        seen.add(src_key)
        records.append(rec)
    summary["queued"] = len(lines)
    summary["unique"] = len(records)
    if not records:
        return summary

    say("═" * 64)
    say("  LM post-correction pass (roadmap 48)")
    say(f"  {len(records)} unique flagged book(s) from the reprocessing queue")

    v = vocab if vocab is not None else load_vocabulary()
    report_path = Path(output_dir) / ".lm-correction.jsonl"

    # Roadmap 59: progress observability — the production pass runs for days
    # (~20 MB of flagged Markdown on the 16 GB production machine), so the log must carry
    # chunk n/m, elapsed time, a rolling rate, and an ETA. Pure observability:
    # verification, writes, and the summary lines are unchanged.
    t0 = time.monotonic()
    total_books = len(records)
    books_done = 0
    chunks_done = 0

    def make_progress(stem: str) -> Callable[[int, int], None]:
        """Per-chunk progress reporter for ``stem`` (roadmap 59).

        Reports chunk n/m of the current book with elapsed time and the
        rolling chunks/min rate; the pass-level ETA appears once at least one
        book has finished (no honest rate before that).
        """
        def report(done: int, total: int) -> None:
            nonlocal chunks_done
            chunks_done += 1
            elapsed = time.monotonic() - t0
            rate = chunks_done / elapsed * 60.0 if elapsed > 0 else 0.0
            eta = ""
            if books_done > 0:
                eta = (f", ETA "
                       f"{elapsed / books_done * (total_books - books_done) / 60:.0f} min")
            say(f"  [progress] {stem}: chunk {done}/{total} — "
                f"{elapsed:.0f}s elapsed, {rate:.1f} chunks/min{eta}")
        return report

    for rec in records:
        src = Path(str(rec.get("source")))
        stem = str(rec.get("stem") or src.stem)
        reason_flag = str(rec.get("reason") or "book-quality")
        result: dict[str, Any] = {"source": str(src), "stem": stem,
                                  "flag_reason": reason_flag}
        try:
            # Archaic-era guard (items 57 + 86): a pre-1826 book's word-form
            # flag is advisory — the low ratio is archaic vocabulary, not
            # damage, so there is nothing for a repair pass to fix. Roadmap 86
            # extends the guard to repair-triage records: the repair-mode triage
            # rescore uses the same word-form metric, so a pre-1826 book can
            # queue a spurious needs-reconversion verdict; the era resolves
            # through the original source (best-effort — undecidable keeps the
            # standard path). Agreement-fail flags are era-independent and
            # still corrected.
            if reason_flag == "book-quality":
                archaic = src.exists() and is_archaic_era(src)
            elif reason_flag == "repair-triage":
                archaic = _repair_triage_archaic(src, Path(output_dir),
                                                Path(source_dir),
                                                preserve_folders,
                                                explicit_output)
            else:
                archaic = False
            if archaic:
                result["verdict"] = "skipped-archaic"
                summary["skipped_archaic"] += 1
                _append_result(report_path, result)
                say(f"  [SKIP] {stem} — archaic era, word-form flag advisory")
                continue
            md = _resolve_queued_markdown(src, Path(output_dir),
                                          Path(source_dir),
                                          preserve_folders)
            if (md is None or not md.exists()
                    or not md.read_text(encoding="utf-8").strip()):
                result["verdict"] = "missing-markdown"
                summary["skipped_missing"] += 1
                _append_result(report_path, result)
                say(f"  [SKIP] {stem} — no Markdown (cleanup or failed run)")
                continue
            original = md.parent / f"{md.stem}.lm-original.md"
            text = md.read_text(encoding="utf-8")
            if original.exists():
                # Idempotent skip — but only when the correction was actually
                # applied: a backup identical to the Markdown means the previous
                # pass died between the backup write and the in-place write, so
                # re-correct instead of skipping forever. (A verified no-op
                # correction is byte-identical too; that rare retry is the cost
                # of never silently losing a queued book.)
                if original.read_text(encoding="utf-8") != text:
                    result["verdict"] = "already-corrected"
                    summary["already_corrected"] += 1
                    _append_result(report_path, result)
                    say(f"  [SKIP] {stem} — already corrected (original preserved)")
                    continue
                say(f"  [RETRY] {stem} — backup present but correction never applied")
            book_result = correct_book(text, generate,
                                       v if v is not None else frozenset(),
                                       progress=make_progress(stem))
            result.update({"change_ratio": book_result["change_ratio"],
                           "pre_ratio": book_result["pre_ratio"],
                           "post_ratio": book_result["post_ratio"],
                           "verified": book_result["verified"]})
            if not book_result["verified"]:
                result["verdict"] = "rejected"
                result["reject_reason"] = book_result["reason"]
                summary["rejected"] += 1
                _append_result(report_path, result)
                say(f"  [REJECT] {stem} — {book_result['reason']}")
                continue
            # Verified — preserve the original for review, write in place.
            original.write_text(text, encoding="utf-8")
            md.write_text(book_result["corrected"], encoding="utf-8")
            result["verdict"] = "corrected"
            summary["corrected"] += 1
            # Rebuild the EPUB from the corrected Markdown (same path
            # conventions as the main run; cover resolved best-effort).
            # Roadmap 80: repair-triage records are keyed by the repaired
            # file — the rebuild target follows the layout convention
            # (``None`` skips the rebuild; the corrected Markdown stands).
            try:
                epub_file = _resolve_rebuild_target(src, md, Path(source_dir),
                                                   Path(output_dir),
                                                   explicit_output,
                                                   preserve_folders)
                if epub_file is None:
                    raise ValueError("no rebuild target for the queue record")
                builder = build_epub if build_epub is not None else _default_builder
                ok = builder(md, epub_file, strict_epub, src, md.parent)
                result["epub_rebuilt"] = bool(ok)
                if ok:
                    summary["epub_rebuilt"] += 1
                    # Roadmap 61: the run's Calibre push (C3) happens before
                    # this stage, so a detached pass's rebuilt EPUB would
                    # otherwise leave a stale library copy. Push the rebuilt
                    # EPUB back through the injected seam (the CLI gates it
                    # on its calibre setting) — best-effort: a failed or
                    # raising push is recorded, never fatal.
                    if push_calibre is not None:
                        try:
                            result["calibre_pushed"] = bool(push_calibre(epub_file))
                        except Exception:
                            logger.warning("Calibre push failed for %s",
                                           stem, exc_info=True)
                            result["calibre_pushed"] = False
                        if result["calibre_pushed"]:
                            summary["calibre_pushed"] += 1
                    say(f"  [CORRECTED] {stem} — EPUB rebuilt"
                        + (" + pushed to Calibre"
                           if result.get("calibre_pushed") else ""))
                else:
                    say(f"  [CORRECTED] {stem} — EPUB build failed")
            except Exception:
                logger.warning("EPUB rebuild failed for %s", stem, exc_info=True)
                result["epub_rebuilt"] = False
                say(f"  [CORRECTED] {stem} — EPUB rebuild failed")
            _append_result(report_path, result)
        except Exception:
            result["verdict"] = "error"
            summary["errors"] += 1
            logger.warning("LM correction failed for %s", stem, exc_info=True)
            _append_result(report_path, result)
        finally:
            # Every terminal verdict (corrected / rejected / skipped / error)
            # counts toward the ETA rate — the pass's own pace, not just the
            # books that reached the LM (roadmap 59).
            books_done += 1
    say(f"  Summary: {summary['corrected']} corrected, "
        f"{summary['rejected']} rejected, {summary['skipped_archaic']} archaic, "
        f"{summary['skipped_missing']} missing, "
        f"{summary['already_corrected']} already done, {summary['errors']} errors")
    return summary


def _append_result(report_path: Path, result: dict[str, Any]) -> None:
    """Append one per-book result record to the correction report (best-effort).

    The append mechanics live in json_utils.append_jsonl (shared JSONL family
    — cohesion pass step 6); this site keeps its log-and-continue policy.
    """
    try:
        append_jsonl(report_path, result)
    except OSError:
        logger.warning("LM correction report append failed for %s",
                       result.get("stem"))


def _default_builder(md: Path, epub_file: Path, strict_epub: bool,
                     pdf: Path, out_dir: Path) -> bool:
    """Production EPUB rebuild: make_epub with the cached cover (best-effort)."""
    from .epub import make_epub
    from .pipeline import cover_for
    try:
        cover = cover_for(pdf, out_dir)
    except Exception:
        cover = None
    ok, _findings = make_epub(md, epub_file, use_resource_path=True,
                              strict_epub=strict_epub, cover=cover)
    return bool(ok)


# ── MLX backend adapter (optional — Apple Silicon only) ──────────────────────

# Process-level model cache: the small LM loads once, every book corrects
# through the same handle (mirrors the surya server keep-alive philosophy).
_MLX_STATE: dict[str, Any] = {"model": None, "tokenizer": None}


def mlx_backend_available() -> bool:
    """Whether the optional MLX text-LM backend (mlx_lm) is importable."""
    try:
        import mlx_lm  # noqa: F401
        return True
    except ImportError:
        return False


def mlx_generate(prompt: str) -> str:
    """Generate a correction through the cached MLX LM (greedy, bounded).

    Loads ``PDFS_EPUB_LM_MODEL`` (default ``LM_MODEL_DEFAULT``) once per
    process via ``mlx_lm.load`` (HF cache honoured — ``HF_HUB_CACHE`` when
    set), applies the tokenizer's chat template when available, and
    generates with ``LM_MAX_NEW_TOKENS``. Raises on backend failure —
    ``correct_markdown`` catches per chunk and keeps the original text.

    >>> mlx_generate("fix this text")   # needs mlx_lm + the model cached
    '...'
    """
    import mlx_lm

    if _MLX_STATE["model"] is None:
        model_id = os.environ.get("PDFS_EPUB_LM_MODEL", LM_MODEL_DEFAULT)
        model, tokenizer = mlx_lm.load(model_id)
        _MLX_STATE["model"] = model
        _MLX_STATE["tokenizer"] = tokenizer
    model = _MLX_STATE["model"]
    tokenizer = _MLX_STATE["tokenizer"]
    # Chat-template formatting when the tokenizer carries one (instruction
    # fidelity); a bare prompt otherwise (a base model still repairs text).
    try:
        rendered = tokenizer.apply_chat_template(
            [{"role": "system", "content": prompt}], tokenize=False,
            add_generation_prompt=True)
    except Exception:
        rendered = prompt
    # mlx_lm ships no type stubs — cast the generated text so the declared
    # str return is honest without changing runtime behaviour.
    return cast(str, mlx_lm.generate(model, tokenizer, rendered,
                                     max_tokens=LM_MAX_NEW_TOKENS))


def remote_generate(prompt: str) -> str:
    """Generate a correction through an OpenAI-compatible remote endpoint.

    Roadmap 67 — the remote backend: when ``PDFS_EPUB_LM_BASE_URL`` points at
    an OpenAI-compatible server (llama.cpp, vLLM, an Ollama OpenAI shim), the
    correction runs there instead of the local MLX model, so any compute host
    can use any LLM host. Posts one chat-completion request per chunk — the
    prompt as a system message (mirroring the local adapter's chat template),
    the model name from ``PDFS_EPUB_LM_MODEL``, bounded by
    ``LM_MAX_NEW_TOKENS``, under a per-request ``LM_REMOTE_TIMEOUT_SECONDS``
    cap; ``PDFS_EPUB_LM_API_KEY`` adds the Bearer auth header when set.
    Raises on backend failure — ``correct_markdown`` catches per chunk and
    keeps the original text; the retry budget and the fidelity gates are
    unchanged, the backends are interchangeable behind the same callable.

    >>> remote_generate("fix this text")   # needs PDFS_EPUB_LM_BASE_URL set
    '...'
    """
    base_url = os.environ.get("PDFS_EPUB_LM_BASE_URL", "").strip().rstrip("/")
    if not base_url:
        raise ValueError("PDFS_EPUB_LM_BASE_URL is not set — no remote backend")
    payload = {
        "model": os.environ.get("PDFS_EPUB_LM_MODEL", LM_MODEL_DEFAULT),
        "messages": [{"role": "system", "content": prompt}],
        "max_tokens": LM_MAX_NEW_TOKENS,
    }
    headers = {"Content-Type": "application/json"}
    api_key = os.environ.get("PDFS_EPUB_LM_API_KEY")
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    request = Request(f"{base_url}/chat/completions",
                      data=json.dumps(payload).encode("utf-8"),
                      headers=headers)
    with urlopen(request, timeout=LM_REMOTE_TIMEOUT_SECONDS) as response:
        data = json.loads(response.read().decode("utf-8"))
    # json.loads returns Any — cast the chat-completion content to its real
    # str type so the declared return is honest without changing behaviour.
    return cast(str, data["choices"][0]["message"]["content"])


def make_mlx_generate() -> Callable[[str], str] | None:
    """Return the MLX generation callable for run_lm_correction (or None).

    None when mlx_lm is not installed — the caller warns and skips the pass;
    the queue stays untouched (the backend is opt-in, machine-conditional).
    """
    if not mlx_backend_available():
        return None
    return mlx_generate


def make_lm_generate() -> Callable[[str], str] | None:
    """Return the correction backend callable for run_lm_correction (or None).

    Roadmap 67 — selects the backend: the remote OpenAI-compatible backend
    (``remote_generate``) when ``PDFS_EPUB_LM_BASE_URL`` is set — any compute
    host can use any LLM host; otherwise the local MLX adapter
    (``make_mlx_generate``) when ``mlx_lm`` is installed; otherwise None. The
    caller warns and skips the pass on None (the queue stays untouched — the
    backend is opt-in, machine-conditional). The generate seam, the per-chunk
    retry budget, and the fidelity gates are unchanged: the backends are
    interchangeable behind the same ``Callable[[str], str]``.

    >>> make_lm_generate()   # remote or MLX callable, or None
    """
    if os.environ.get("PDFS_EPUB_LM_BASE_URL", "").strip():
        return remote_generate
    return make_mlx_generate()