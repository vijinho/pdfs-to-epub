"""Batched pattern review queue for the light-editing workflow (roadmap 56).

The fidelity-restoration loop (docs/editor.md §Light-editing) spends human
attention surgically: the LM (roadmap 48) does the bulk repair and the human
reviews uncertain decisions and audits the automation — hundreds, not
thousands. Identical fidelity fixes recur across books ("ca 't" -> "can't",
merged-word joins), so instances are grouped into edit patterns and the human
decides each pattern once: accept / reject / fix / escalate-to-full-review.
This module is the tooling half of that workflow:

- ``extract_edits`` diffs a book's original against its corrected Markdown
  into edit instances, each carrying the locating context around it;
- ``classify_edit`` names the operation (space-repair, case-repair, ...);
- ``group_patterns`` collapses instances into patterns — identical
  before/after pairs — with a frequency-based confidence and a one-line
  reasoning (the pre-trust proxy until the LM emits true per-edit confidence);
- ``make_batches`` splits patterns into review batches (~10-15 per prompt,
  hard cases flagged so they render visually distinct);
- ``record_decision`` appends the human's answer to ``.pattern-decisions.jsonl``
  (the review queue's sibling convention);
- ``apply_accepted`` applies accepted patterns in place to the books the LM
  did not repair (rejected verdicts — their Markdown is untouched), with a
  spot-check re-read;
- ``run_pattern_review`` is the queue consumer: it walks the correction report
  (``.lm-correction.jsonl``, item 48), builds the diff pairs, groups the edits,
  and writes ``.pattern-review.jsonl`` beside the report.

Partial scope (2026-12-29): the evidence packet is diff + context only — the
source-image crop needs a page mapping the Markdown does not carry (page
anchors are generated at EPUB build time, so a text-layer page search is the
follow-up), and the LM's true per-edit confidence is not yet emitted (greedy
generation) — frequency stands in until then. Nothing here raises into the
caller: a per-book failure is a skipped record, never a crash.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

#: Review batch size — editor.md: ~10-15 pattern decisions per prompt.
REVIEW_BATCH_SIZE = 12

#: Context characters kept around each edit so a reviewer can locate it.
CONTEXT_CHARS = 40

# Confidence tiers from pattern frequency — the pre-trust proxy: a fix the LM
# applied identically across several books is consistent (high); a single
# instance is the uncertain tail (low) that needs the human's eyes first.
_CONFIDENCE_HIGH_MIN = 3


def extract_edits(before: str, after: str,
                  context_chars: int = CONTEXT_CHARS) -> list[dict[str, str]]:
    """Diff ``before`` (original) against ``after`` (corrected) into instances.

    Each non-equal opcode becomes one instance: {"before", "after", "prefix",
    "suffix"} — the edited spans plus the ``context_chars`` of original text
    around them (the evidence packet's locating context). A no-op diff yields
    an empty list. Pure function.
    """
    if not before or not after:
        return []
    matcher = SequenceMatcher(None, before, after, autojunk=False)
    instances: list[dict[str, str]] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        instances.append({
            "before": before[i1:i2],
            "after": after[j1:j2],
            "prefix": before[max(0, i1 - context_chars):i1],
            "suffix": before[i2:i2 + context_chars],
        })
    return instances


def classify_edit(before: str, after: str) -> str:
    """Name the edit operation (the reasoning line's first word).

    Same non-whitespace skeleton is "space-repair" (the fused-word join and
    whitespace normalisation alike); same letters+punctuation skeleton is
    "punctuation-repair"; same letters ignoring case is "case-repair";
    anything else is "word-repair". Pure function.
    """
    if before == after:
        return "identical"
    if _squash(before) == _squash(after):
        return "space-repair"
    if _squash_punct(before) == _squash_punct(after):
        return "punctuation-repair"
    if before.lower() == after.lower():
        return "case-repair"
    return "word-repair"


def _squash(text: str) -> str:
    """All non-whitespace characters concatenated (skeleton comparison)."""
    return "".join(text.split())


def _squash_punct(text: str) -> str:
    """Letters and digits only — punctuation-insensitive skeleton."""
    return "".join(ch for ch in text if ch.isalnum())


def confidence_for(count: int) -> str:
    """Frequency-based confidence tier for a pattern (the pre-trust proxy)."""
    if count >= _CONFIDENCE_HIGH_MIN:
        return "high"
    if count == 2:
        return "medium"
    return "low"


def group_patterns(instances: list[dict[str, str]]) -> list[dict[str, Any]]:
    """Group edit instances into patterns — identical before/after pairs.

    Each pattern record: {"before", "after", "op", "count", "confidence",
    "reasoning", "instances"} — instances keep their book tags (stem/source)
    and locating context. Sorted by count descending (the recurring fixes a
    reviewer should see first). Pure function.
    """
    groups: dict[tuple[str, str], list[dict[str, str]]] = {}
    for inst in instances:
        key = (str(inst.get("before", "")), str(inst.get("after", "")))
        groups.setdefault(key, []).append(inst)
    patterns: list[dict[str, Any]] = []
    for (before, after), insts in groups.items():
        stems = {str(i.get("stem", "")) for i in insts}
        op = classify_edit(before, after)
        confidence = confidence_for(len(insts))
        scope = ("recurring across books" if len(stems) > 1
                 else "single book")
        reasoning = (f"{op}: {len(insts)} identical instance(s), {scope} — "
                     f"'{_preview(before)}' -> '{_preview(after)}'")
        patterns.append({"before": before, "after": after, "op": op,
                         "count": len(insts), "confidence": confidence,
                         "reasoning": reasoning, "instances": insts})
    patterns.sort(key=lambda p: (-p["count"], p["before"]))
    return patterns


def _preview(text: str, limit: int = 30) -> str:
    """Truncated single-line preview for a reasoning line."""
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[:limit - 1] + "…"


def make_batches(patterns: list[dict[str, Any]],
                 batch_size: int = REVIEW_BATCH_SIZE) -> list[dict[str, Any]]:
    """Split patterns into review batches for the decision prompts.

    Each batch: {"batch", "size", "hard", "patterns"} — ``hard`` lists the
    indices of the low-confidence patterns inside the batch so a reviewer
    renders them visually distinct (the anti-rubber-stamping guard). Pure
    function.
    """
    batches: list[dict[str, Any]] = []
    for start in range(0, len(patterns), batch_size):
        chunk = patterns[start:start + batch_size]
        batches.append({
            "batch": len(batches),
            "size": len(chunk),
            "hard": [i for i, p in enumerate(chunk) if p["confidence"] == "low"],
            "patterns": chunk,
        })
    return batches


def find_markdown(output_dir: Path, stem: str) -> Path | None:
    """Locate a book's Markdown under ``output_dir`` by stem (best-effort).

    Flat layout first (``<output>/<stem>/<stem>.md`` — the production setting),
    then any nested ``<...>/<stem>/<stem>.md``. The stem is compared as a
    literal (book titles carry glob-hostile characters), so no escaping is
    needed. Returns None when the Markdown is absent.
    """
    flat = Path(output_dir) / stem / f"{stem}.md"
    if flat.exists():
        return flat
    target = f"{stem}.md"
    for path in sorted(Path(output_dir).rglob("*.md")):
        if path.name == target and path.parent.name == stem:
            return path
    return None


def record_decision(decisions_path: Path, decision: dict[str, Any]) -> None:
    """Append one human pattern decision to the review queue's sibling report.

    Best-effort — an unwritable report is logged, never raised (the JSONL
    convention shared with the correction report).
    """
    try:
        with open(decisions_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(decision) + "\n")
    except OSError:
        logger.warning("Pattern decision append failed for %s",
                       decisions_path, exc_info=True)


def run_pattern_review(output_dir: Path, *,
                       emit: Callable[..., None] | None = None) -> dict[str, Any]:
    """Build the batched pattern review queue from the correction report.

    Reads ``<output_dir>/.lm-correction.jsonl`` (item 48's report), and for
    every ``corrected`` book diffs its ``<stem>.lm-original.md`` against its
    corrected Markdown, collects the edit instances, groups them into patterns,
    and appends one pattern record per line to ``<output_dir>/.pattern-review.jsonl``.
    Books whose Markdown or original backup is missing are skipped (recorded);
    the summary counts instances, patterns, batches, and confidence tiers.
    Never raises into the caller.
    """
    say = emit if emit is not None else (lambda *a, **k: None)
    root = Path(output_dir)
    summary: dict[str, Any] = {"reviewed": 0, "skipped_missing": 0,
                               "instances": 0, "patterns": 0, "batches": 0,
                               "high": 0, "medium": 0, "low": 0, "errors": 0}
    report_path = root / ".lm-correction.jsonl"
    try:
        lines = report_path.read_text(encoding="utf-8").splitlines()
    except OSError:
        say("  [pattern-review] no correction report — nothing to review")
        return summary

    instances: list[dict[str, str]] = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue                            # malformed line — skip
        if str(rec.get("verdict")) != "corrected":
            continue                            # only repaired books carry pairs
        stem = str(rec.get("stem") or "")
        try:
            md = find_markdown(root, stem)
            if md is None:
                summary["skipped_missing"] += 1
                continue
            original = md.parent / f"{md.stem}.lm-original.md"
            if not original.exists():
                summary["skipped_missing"] += 1
                continue
            edits = extract_edits(original.read_text(encoding="utf-8"),
                                  md.read_text(encoding="utf-8"))
        except OSError:
            summary["skipped_missing"] += 1
            continue
        for edit in edits:
            edit["stem"] = stem
            edit["source"] = str(rec.get("source") or "")
            instances.append(edit)
        summary["reviewed"] += 1

    patterns = group_patterns(instances)
    batches = make_batches(patterns)
    for pattern in patterns:
        _append_line(root / ".pattern-review.jsonl", pattern)

    summary["instances"] = len(instances)
    summary["patterns"] = len(patterns)
    summary["batches"] = len(batches)
    for pattern in patterns:
        summary[str(pattern["confidence"])] += 1

    say("═" * 64)
    say("  Pattern review queue (roadmap 56)")
    say(f"  {summary['reviewed']} book(s) reviewed, {summary['instances']} edit "
        f"instance(s) -> {summary['patterns']} pattern(s) in {summary['batches']} "
        f"batch(es): {summary['high']} high, {summary['medium']} medium, "
        f"{summary['low']} low confidence")
    say(f"  Queue: {root / '.pattern-review.jsonl'} — review via the "
        f"editor.md §Light-editing prompts; record decisions with "
        f"record_decision(), apply with apply_accepted()")
    return summary


def _append_line(path: Path, record: dict[str, Any]) -> None:
    """Append one JSON record to a JSONL report (best-effort)."""
    try:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")
    except OSError:
        logger.warning("Pattern review report append failed for %s", path,
                       exc_info=True)


def apply_accepted(output_dir: Path, *,
                   emit: Callable[..., None] | None = None) -> dict[str, Any]:
    """Apply accepted patterns to the books the LM did not repair.

    Reads ``<output_dir>/.pattern-decisions.jsonl`` (verdict ``accepted``
    entries carry ``before``/``after``) and the correction report; for every
    ``rejected`` book (its Markdown untouched by design) the accepted patterns
    are applied mechanically in place — the pre-application Markdown is
    preserved as ``<stem>.lm-original.md`` when absent (note: a later
    ``--lm-correct`` pass then skips the book as already-corrected; the
    pattern repair is the correction for that book). A spot-check re-reads the
    first book applied and confirms the result. Never raises into the caller.
    """
    say = emit if emit is not None else (lambda *a, **k: None)
    root = Path(output_dir)
    summary: dict[str, Any] = {"accepted_patterns": 0, "books": 0,
                               "applications": 0, "spot_check": None}
    decisions_path = root / ".pattern-decisions.jsonl"
    pairs: list[tuple[str, str]] = []
    try:
        for line in decisions_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            if str(rec.get("verdict")) != "accepted":
                continue
            before, after = rec.get("before"), rec.get("after")
            if isinstance(before, str) and isinstance(after, str) and before:
                pairs.append((before, after))
    except OSError:
        say("  [pattern-apply] no decision report — nothing to apply")
        return summary
    summary["accepted_patterns"] = len(pairs)
    if not pairs:
        return summary

    report_path = root / ".lm-correction.jsonl"
    try:
        records = [json.loads(ln) for ln in
                   report_path.read_text(encoding="utf-8").splitlines()
                   if ln.strip()]
    except (OSError, json.JSONDecodeError):
        records = []

    spot_checked = False
    for rec in records:
        if str(rec.get("verdict")) != "rejected":
            continue
        stem = str(rec.get("stem") or "")
        md = find_markdown(root, stem)
        if md is None:
            continue
        try:
            text = md.read_text(encoding="utf-8")
        except OSError:
            continue
        applied = 0
        for before, after in pairs:
            text, count = _replace(text, before, after)
            applied += count
        if applied == 0:
            continue
        original = md.parent / f"{md.stem}.lm-original.md"
        if not original.exists():
            original.write_text(md.read_text(encoding="utf-8"),
                                encoding="utf-8")
        md.write_text(text, encoding="utf-8")
        summary["books"] += 1
        summary["applications"] += applied
        if not spot_checked:
            # Spot-check: re-read and confirm the written result.
            summary["spot_check"] = md.read_text(encoding="utf-8") == text
            spot_checked = True
        say(f"  [APPLIED] {stem} — {applied} pattern replacement(s)")

    say(f"  Summary: {summary['accepted_patterns']} accepted pattern(s) -> "
        f"{summary['books']} book(s), {summary['applications']} application(s), "
        f"spot-check {summary['spot_check']}")
    return summary


def _replace(text: str, before: str, after: str) -> tuple[str, int]:
    """Replace every occurrence of ``before`` with ``after`` (count returned)."""
    count = text.count(before)
    return text.replace(before, after), count