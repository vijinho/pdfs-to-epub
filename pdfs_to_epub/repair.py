"""On-demand repair modes — repair artifacts outside a conversion run.

Purpose: the pipeline repairs Markdown before pandoc builds the EPUB and
validates EPUBs at build time; neither repairs an already-written artifact
after the fact. These modes close that gap on demand (roadmap 71/72):

- ``run_fix_markdown`` (item 71, ``--fix-markdown [PATH]``) repairs OCR
  Markdown files in place with the ``epub.compute_markdown_repairs``
  vocabulary — the same engine the EPUB build uses, so a repaired file
  feeds pandoc exactly what the pipeline would have fed. PATH resolves to
  a single ``.md`` file or a folder walked for ``*.md``.
- ``run_fix_epub`` (item 72, ``--fix-epub [PATH]``) repairs built EPUBs in
  place: unzip → ``epub.compute_xhtml_repairs`` on every ``*.xhtml``
  content document → re-zip preserving EPUB ordering (mimetype first,
  stored uncompressed; every other entry keeps its position and
  compression). epubcheck runs before/after via the shared
  ``epub.run_epubcheck`` owner (absent binary → counts recorded as None;
  a failed run is recorded, never fatal). PATH resolves to a single
  ``.epub`` file or a folder walked for ``*.epub``.

Backup semantics (both modes, decided 2026-12-30): the pre-repair backup
is default-on — ``<stem>.bak`` beside the file; ``--backup[=EXT]``
overrides the extension; ``--no-backup`` disables it. An existing backup
wins: the true original is never overwritten by a later run (the record
notes "kept"). Only files with findings are backed up — a clean file gets
no backup.

Repair safety (roadmap 75): Markdown writes are atomic (tmp in the target
directory + ``os.replace`` — a crash mid-write never leaves a half-written
file). ``--fix-epub`` carries a worse-than-before guard: when the
after-repair epubcheck ERROR/FATAL count exceeds the pre-repair count
(both decidable), the pre-repair state is restored — the original zip
entries held in memory, exact for every backup state including
``--no-backup`` — and the record is flagged ``status: "restored"``. A
repair must never make a book worse; an undecidable probe (either count
None) leaves the repair in place.

Repairability triage (roadmap 73): every record carries a ``triage``
verdict — clean / repaired / partial / needs-reconversion / undecidable —
classifying whether the repair fixed the file, improved it, could not fix
it (re-convert rather than re-repair), or the evidence is too small to
judge. Markdown is rescored through the existing quality scoring
(``book_quality.book_metrics`` word-form ratio against the bundled
vocabulary); EPUB compares its epubcheck residual against the
pre-repair baseline. Advisory only — recorded per file, counted in the
summary's fixed-shape ``triage`` map, and shown in the table's TRIAGE
column; it never gates the repair or the exit codes.

Reprocessing queue (roadmap 80): every ``needs-reconversion`` verdict
appends one ``{source, stem, reason: "repair-triage"}` record to
``<root>/.reprocess.jsonl`` beside the repair root — the queue shape the
items 46/47 producers write and item 48's consumer reads (``source`` is
the repaired file the pass saw; the consumer accommodates that keying).
The tool both says it and queues it; best-effort, dry runs never queue.

Rebuild mode (roadmap 74 — ``--fix-epub --rebuild``): each EPUB whose
source ``<stem>.md`` exists beside it is re-derived through ``make_epub``
(force — the freshness skip is bypassed; the cached ``cover-<stem>.png``
is embedded when present) instead of patched in place — the EPUB built
from stale Markdown becomes a structurally clean book. A failed or
regressed build restores the in-memory original (statuses "rebuild-failed"
/ "restored"); EPUBs with no source Markdown fall back to the in-place
patching path (counted in the summary's ``no_source``).

Structural pass (roadmap 78 — part of the in-place repair path):
``--fix-epub`` reconciles the EPUB package structure over every repaired
archive — container.xml (repointed/written from the sole .opf entry), the
OPF manifest↔spine (dangling itemrefs and unreachable xhtml manifest
items dropped), and the EPUB3 nav (entries whose anchor href does not
resolve dropped). Every finding is an actual repair — a healthy archive
comes back byte-identical and the pass is idempotent. The rebuild path
does not run it: pandoc re-derives the whole structure from the source
Markdown.

Caveat: the Markdown repairs are designed for OCR-derived Markdown
feeding pandoc — not a general-purpose formatter. Hand-written Markdown
below the legacy-emphasis gate gets its asterisks/underscores escaped
(deliberate — a feature, not a bug at this time; ``--plain-markdown``
(roadmap 135) opts out for hand-written trees).

Corpus-scale performance (roadmap 77): the EPUB repair path is the
expensive one — epubcheck spawns a JVM per probe (~1–3 s each), and
epubcheck 5.4.0 validates exactly one file per invocation (no CLI-level
batch surface exists), so a 5,000-book pass pays the probe cost per file.
Two mechanisms bound it: ``run_fix_epub(jobs=N)`` runs the per-file work
on a thread pool (default 1 — serial, today's behaviour; the probes are
subprocess waits that release the GIL, so the pool parallelises them;
records keep target order regardless of N), and ``epubcheck=False``
(``--no-epubcheck``) skips every probe — the before/after counts stay
None (the record shape is identical to an absent binary), triage is
undecidable, the worse-than-before guard never fires (no evidence), and
the rebuild path additionally passes the skip through ``make_epub`` so
the build-time probe is suppressed too. ``--fix-markdown`` has no probes
and stays serial under any ``jobs`` value.

Usage::

    >>> from pathlib import Path
    >>> summary = run_fix_markdown(Path("books"), backup_ext=None,
    ...                            dry_run=True)   # writes nothing
    >>> summary["findings_total"]                  # repairs detected

Exit codes for triage (the CLI maps these): 0 clean, 1 findings present
(or unreadable files, or — for ``--fix-epub`` — residual epubcheck
ERROR/FATAL lines after the repair pass), 2 usage error (bad path, wrong
file type, no matching files — raised as ``ValueError`` from the
``resolve_*_targets`` functions). ``--dry-run`` computes the repairs and
writes nothing — both modes share the code path with the real run via
``epub.compute_markdown_repairs`` / ``epub.compute_xhtml_repairs``.
"""

from __future__ import annotations

import logging
import os
import shutil
import tempfile
import threading
import zipfile
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import Any

from .book_quality import BOOK_FORM_RATIO_MIN, book_metrics
from .constants import (  # EXIT_ERROR re-exported: cli imports repair.EXIT_ERROR (alias = explicit under no_implicit_reexport)
    EXIT_CLEAN,
    EXIT_FINDINGS,
)
from .constants import EXIT_ERROR as EXIT_ERROR
from .epub import (
    STRUCTURAL_REPAIR_CATEGORIES,
    XHTML_REPAIR_CATEGORIES,
    compute_markdown_repairs,
    compute_structural_repairs,
    compute_xhtml_repairs,
    extract_cover,
    make_epub,
    read_zip_entries,
    run_epubcheck,
    write_zip_entries,
)
from .json_utils import (  # atomic-write family (roadmap 121 adds the fsync opt-in)
    append_jsonl,
    atomic_replace,
    fsync_dir,
    fsync_file,
)

# Redundant-alias re-export (import X as X) — explicit under no_implicit_reexport
# (roadmap 117 strictness); tests import it through repair.
from .text_quality import load_vocabulary as load_vocabulary

logger = logging.getLogger(__name__)

#: Default backup extension — ``<stem>.bak`` beside the repaired file.
BACKUP_EXT_DEFAULT = "bak"

#: Post-repair triage verdicts (roadmap 73) — the classification the
#: quality-flag workflow consumes: "clean" (nothing to fix), "repaired"
#: (the repair fixed it), "partial" (improved but still short of the bar),
#: "needs-reconversion" (the repair cannot fix it — re-convert, do not
#: re-repair), and "undecidable" (too little evidence to judge: a short
#: book's word-form ratio, an absent/failed epubcheck, a missing
#: vocabulary, or an unreadable file). Advisory — recorded per file and
#: counted in the summary; the exit codes are unchanged.
TRIAGE_CLEAN = "clean"
TRIAGE_REPAIRED = "repaired"
TRIAGE_PARTIAL = "partial"
TRIAGE_NEEDS_RECONVERSION = "needs-reconversion"
TRIAGE_UNDECIDABLE = "undecidable"


def _triage_counts(records: list[dict[str, Any]]) -> dict[str, int]:
    """Count the per-file repairability verdicts across all five classes
    (fixed-shape keys, zeros included) — the machine-readable surface the
    quality-flag workflow consumes (roadmap 73). Shared by both repair
    runners so the key set stays in sync (release-readiness A26).
    """
    counts = dict.fromkeys(
        (TRIAGE_CLEAN, TRIAGE_REPAIRED, TRIAGE_PARTIAL,
         TRIAGE_NEEDS_RECONVERSION, TRIAGE_UNDECIDABLE), 0)
    for r in records:
        counts[r["triage"]] += 1
    return counts


def _failed_record(path: Path, *, epub: bool, backup: str = "—") -> dict[str, Any]:
    """The record for a file whose repair raised (B89) — the batch
    continues past a per-file failure; one bad file never kills the run.

    Fixed shape per mode: status ``failed``, findings empty, triage
    undecidable (no evidence to judge). ``backup`` reports the state
    ``_prepare_backup`` computed before the failing write when the caller
    observed it — the runners pass ``state["backup"]`` (B95: a write-path
    failure after a successful backup must not hide the backup that
    exists) — and stays ``—`` only when the failure happened before the
    backup phase or nothing was observed. The EPUB shape carries the
    epubcheck/documents keys the table and summary read. Shared by both
    repair runners so the failure shape stays in sync (the ``_triage_counts``
    convention).
    """
    record: dict[str, Any] = {"file": str(path), "findings": {},
                              "status": "failed", "backup": backup,
                              "triage": TRIAGE_UNDECIDABLE}
    if epub:
        record["epubcheck_before"] = None
        record["epubcheck_after"] = None
        record["documents"] = 0
    return record


def _observe_backup(state: dict[str, str] | None, record: dict[str, Any]) -> None:
    """B95: land the backup state in the caller's observation slot.

    The runners pass ``state`` so a per-file failure recorded through
    ``_failed_record`` reports the backup state ``_prepare_backup``
    computed before the failing write — a backup that exists is never
    hidden; the "—" fallback stays for failures before the backup phase.
    One owner for the three repair/rebuild entry points so the observation
    stays in sync (the ``_failed_record`` shared-shape convention).
    """
    if state is not None:
        state["backup"] = record["backup"]


def _resolve_targets(path: Path, suffix: str, *, file_label: str,
                     files_label: str) -> list[Path]:
    """Resolve a repair PATH to the files to process (shared by both modes).

    A single file with ``suffix`` resolves to itself; a directory is walked
    recursively for ``*suffix`` (sorted — deterministic output; directories
    named ``*suffix`` are not files). Raises ``ValueError`` when the path
    does not exist, when a file given has the wrong suffix, or when a
    directory holds no matches — the CLI maps that to exit 2 (the
    ``audit_corpus`` convention).
    """
    path = Path(path)
    if path.is_file():
        if path.suffix.lower() != suffix:
            raise ValueError(f"'{path}' is not {file_label} ({suffix})")
        return [path]
    if path.is_dir():
        targets = sorted(p for p in path.rglob(f"*{suffix}") if p.is_file())
        if not targets:
            raise ValueError(f"no {files_label} found under '{path}'")
        return targets
    raise ValueError(f"'{path}' does not exist")


def resolve_markdown_targets(path: Path) -> list[Path]:
    """Resolve a --fix-markdown PATH to the Markdown files to process.

    A single ``.md`` file resolves to itself; a directory is walked
    recursively for ``*.md`` (sorted — deterministic output; directories
    named ``*.md`` are not files). Raises ``ValueError`` when the path
    does not exist, when a file given is not ``.md``, or when a directory
    holds no ``*.md`` files — the CLI maps that to exit 2 (the
    ``audit_corpus`` convention).
    """
    return _resolve_targets(path, ".md", file_label="a Markdown file",
                            files_label="Markdown files")


def resolve_epub_targets(path: Path) -> list[Path]:
    """Resolve a --fix-epub PATH to the EPUB files to process.

    A single ``.epub`` file resolves to itself; a directory is walked
    recursively for ``*.epub`` (sorted — deterministic output; directories
    named ``*.epub`` are not files). Raises ``ValueError`` when the path
    does not exist, when a file given is not ``.epub``, or when a directory
    holds no ``*.epub`` files — the CLI maps that to exit 2 (the
    ``audit_corpus`` convention).
    """
    return _resolve_targets(path, ".epub", file_label="an EPUB file",
                            files_label="EPUB files")


def backup_path_for(md_file: Path, ext: str) -> Path:
    """The backup path for ``md_file``: its stem with ``.<ext>`` beside it.

    ``book.md`` + ``bak`` -> ``book.bak``; the extension override replaces
    the ``.md`` extension (``--backup=orig`` -> ``book.orig``). A blank or
    dot-only extension falls back to ``BACKUP_EXT_DEFAULT``.
    """
    ext = ext.strip().lstrip(".") or BACKUP_EXT_DEFAULT
    return md_file.with_suffix(f".{ext}")


def _format_repairs(findings: dict[str, int]) -> str:
    """Render non-zero findings as "category:count" pairs ("—" when clean)."""
    parts = [f"{k}:{v}" for k, v in findings.items() if v]
    return ", ".join(parts) if parts else "—"


def _format_triage(counts: dict[str, int]) -> str:
    """Render non-zero triage counts as "N class" pairs ("—" when empty).

    The zero-suppressed summary-line form of the fixed-shape ``triage``
    counts (roadmap 73) — "2 repaired, 1 needs-reconversion".
    """
    parts = [f"{n} {k}" for k, n in counts.items() if n]
    return ", ".join(parts) if parts else "—"


def _prepare_backup(target: Path, backup_ext: str | None,
                    dry_run: bool) -> str:
    """Create the pre-repair backup for ``target``; return its state.

    Shared by both repair modes (roadmap 71/72). An existing backup wins —
    it is never overwritten, so the true original survives a later run.
    States: "off" (``backup_ext`` None — ``--no-backup``), "kept" (an
    existing backup is preserved), "would-write" (dry run, none exists),
    "written" (copied now — ``shutil.copy2``, exact original bytes),
    "failed" (the copy raised — recorded, never blocks the repair).
    """
    if backup_ext is None:
        return "off"
    backup = backup_path_for(target, backup_ext)
    if backup.exists():
        return "kept"      # existing wins — never overwrite
    if dry_run:
        return "would-write"
    try:
        shutil.copy2(target, backup)
    except OSError:
        logger.warning("backup copy failed for %s", target, exc_info=True)
        return "failed"
    return "written"


def _md_triage(original: str, repaired: str) -> str:
    """Classify a repaired Markdown file (roadmap 73 repairability triage).

    Rescores the pre- and post-repair text with the existing quality
    scoring — ``book_quality.book_metrics`` over the bundled vocabulary
    (single-sourced with the pipeline's own gate, no new computation) —
    and maps the word-form ratios to a verdict:

    - no vocabulary → ``undecidable`` (nothing to score against);
    - post ratio below ``MIN_BOOK_FORMS`` decidability (None) →
      ``undecidable`` (a short book's form set is too small to judge —
      the BookQualityRule convention);
    - post at/above ``BOOK_FORM_RATIO_MIN`` → ``repaired`` (healthy);
    - pre undecidable → ``undecidable`` (no baseline to compare);
    - post above pre → ``partial`` (improved, still short of the bar);
    - post at/below pre → ``needs-reconversion`` — the lexical damage
      markup repair cannot fix; the quality-flag workflow re-converts
      instead of re-repairing (the item's whole point).

    Pure — no file I/O, never raises (``book_metrics`` is total).
    """
    vocab = load_vocabulary()
    if vocab is None:
        return TRIAGE_UNDECIDABLE
    pre = book_metrics(original, vocab)["word_form_ratio"]
    post = book_metrics(repaired, vocab)["word_form_ratio"]
    if post is None:
        return TRIAGE_UNDECIDABLE
    if post >= BOOK_FORM_RATIO_MIN:
        return TRIAGE_REPAIRED
    if pre is None:
        return TRIAGE_UNDECIDABLE
    return (TRIAGE_PARTIAL if post > pre else TRIAGE_NEEDS_RECONVERSION)


def _epub_triage(had_findings: bool, before: int | None,
                 after: int | None) -> str:
    """Classify a repaired EPUB (roadmap 73 repairability triage).

    Compares the epubcheck ERROR/FATAL residual against the pre-repair
    baseline (both counts come from the shared probe):

    - no findings → ``clean``;
    - either count undecidable (absent/failed binary) → ``undecidable``;
    - after at 0 → ``repaired`` (the repair cleared it);
    - after below before → ``partial`` (improved, residual remains);
    - after at/above before → ``needs-reconversion`` — re-repairing
      cannot help. A guard-restored record (roadmap 75 — the after count
      re-aligned to the before) lands here by construction.

    Pure — the caller supplies the measured counts.
    """
    if not had_findings:
        return TRIAGE_CLEAN
    if before is None or after is None:
        return TRIAGE_UNDECIDABLE
    if after == 0:
        return TRIAGE_REPAIRED
    if after < before:
        return TRIAGE_PARTIAL
    return TRIAGE_NEEDS_RECONVERSION


def _queue_reprocess(path: Path, records: list[dict[str, Any]]) -> int:
    """Append one reprocessing-queue record per needs-reconversion
    verdict (roadmap 80); return the number queued.

    The record shape matches ``book_quality.append_reprocess_queue``
    (``{source, stem, reason}``) with ``reason`` ``"repair-triage"`` —
    ``source`` is the repaired file the pass saw (the Markdown or EPUB
    path, not the source PDF); the queue consumer (``lm_correction.
    run_lm_correction``) accommodates that keying (roadmap 80). The
    queue lives beside the repair root (``<root>/.reprocess.jsonl``) —
    a directory PATH's own directory, a single-file PATH's parent
    directory. The standard consumer reads it from the conversion's
    output directory, which is where ``--fix-markdown`` runs (and
    ``--fix-epub`` over an explicit-output layout). Best-effort — an
    unwritable queue is logged, never fatal (the item-47 convention);
    the consumer dedupes by source, so repeated passes are safe.
    """
    path = Path(path)
    root = path if path.is_dir() else path.parent
    queued = 0
    for r in records:
        if r["triage"] != TRIAGE_NEEDS_RECONVERSION:
            continue
        src = Path(r["file"])
        try:
            append_jsonl(root / ".reprocess.jsonl",
                         {"source": str(src), "stem": src.stem,
                          "reason": "repair-triage"})
            queued += 1
        except OSError:
            logger.warning("Reprocessing queue append failed for %s",
                           src.name)
    return queued


def repair_markdown_file(md_file: Path, *, backup_ext: str | None,
                         dry_run: bool = False,
                         plain_markdown: bool = False,
                         state: dict[str, str] | None = None) -> dict[str, Any]:
    """Repair one Markdown file in place; return its per-file record.

    Record shape::

        {"file": str, "findings": {category: count}, "status": str,
         "backup": str, "triage": str}

    ``status`` (the repair result — what the summary counts): "would-change"
    (dry run) / "repaired" (real run) when repairs were found or applied,
    "clean" when the file needs none, "unreadable" when it cannot be read.
    ``backup``: "would-write"/"written" when the (default or overridden)
    backup is created, "kept" when an existing backup wins — the true
    original is never overwritten by a later run — "off" with
    ``backup_ext=None``, "failed" when the backup copy fails, "—" when the
    file is clean or unreadable, or when a per-file failure happened
    before the backup phase (B95 — a failure after the backup phase
    reports the real state: the runners observe it through ``state``).
    ``state`` — an optional mutable observation slot (B95): when given,
    the backup state lands in ``state["backup"]`` the moment
    ``_prepare_backup`` returns, so a caller whose failure backstop
    records ``_failed_record`` reports the real backup state when this
    call raises. The printed table shows "backup-kept" in
    the STATUS column when ``backup`` is "kept" (recorded decision
    2026-12-30 — regardless of the repair outcome; the REPAIRS column
    carries the counts); ``run_fix_markdown`` applies that display rule.
    ``triage`` (roadmap 73 — the repairability verdict, ``_md_triage``):
    "clean" / "repaired" / "partial" / "needs-reconversion" /
    "undecidable" — whether the repair fixed the book, improved it, cannot
    fix it (re-convert), or the evidence is too small to judge. Advisory:
    recorded and counted in the summary, never gates the repair.

    ``dry_run`` computes the repairs through ``compute_markdown_repairs``
    and writes nothing — the shared code path with the real run (roadmap
    71). ``plain_markdown`` (roadmap 135, ``--plain-markdown``) rides
    through to the same computation and skips the emphasis-escape pass —
    hand-written trees keep their asterisk/underscore runs raw. The backup
    is written before the repair write, preserving the original bytes
    exactly (``shutil.copy2``); a failed backup copy is recorded but does
    not block the repair. The repair write itself is atomic
    (``_write_text_atomically`` — roadmap 75): a crash mid-write never
    leaves a half-written file.
    """
    record: dict[str, Any] = {"file": str(md_file), "findings": {},
                              "status": "clean", "backup": "—",
                              "triage": TRIAGE_CLEAN}
    try:
        original = md_file.read_text(encoding="utf-8", errors="replace")
    except OSError:
        record["status"] = "unreadable"
        record["triage"] = TRIAGE_UNDECIDABLE
        return record

    text, findings = compute_markdown_repairs(original,
                                              plain_markdown=plain_markdown)
    record["findings"] = findings
    if not any(findings.values()):
        return record  # clean — no backup, no write

    # Repairability triage (roadmap 73): rescore the pre/post text with
    # the existing quality scoring so the record says whether the repair
    # can fix this book or it needs re-conversion. Pure computation —
    # never blocks the repair itself.
    record["triage"] = _md_triage(original, text)
    record["backup"] = _prepare_backup(md_file, backup_ext, dry_run)
    _observe_backup(state, record)
    record["status"] = "would-change" if dry_run else "repaired"
    if not dry_run:
        # Atomic write (roadmap 75): a crash mid-write must never leave a
        # half-written Markdown file — tmp + os.replace in the target's
        # directory, the same convention _write_repaired_zip uses.
        _write_text_atomically(md_file, text)
    return record


def _write_text_atomically(target: Path, text: str) -> None:
    """Write ``text`` to ``target`` atomically — tmp + ``os.replace``
    (roadmap 75).

    The tmp file is created in the target's directory (same filesystem, so
    the replace is atomic) and the target's permission bits are preserved
    (``mkstemp`` creates 0600). A failure anywhere before the replace
    leaves the original file untouched and the tmp cleaned up. The tmp
    write + atomic rename mechanics belong to ``json_utils.atomic_replace``
    (the A1-family owner); this site keeps its mkstemp naming, mode
    preservation, and cleanup.
    """
    mode = target.stat().st_mode if target.exists() else None
    fd, tmp_name = tempfile.mkstemp(dir=target.parent, suffix=".tmp")
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        if mode is not None:
            os.chmod(tmp, mode)
        # Roadmap 121: the repaired Markdown is a deliverable commit point —
        # crash durability via the shared atomic mechanism's opt-in fsync.
        atomic_replace(tmp, target, text, fsync=True)
    finally:
        tmp.unlink(missing_ok=True)


def run_fix_markdown(path: Path, *, backup_ext: str | None,
                     dry_run: bool = False,
                     plain_markdown: bool = False,
                     emit: Callable[..., None] | None = None,
                     cancel: threading.Event | None = None,
                     progress: Callable[[int, int, str], None] | None = None) -> dict[str, Any]:
    """Run the --fix-markdown mode over PATH; return the summary.

    Resolves the targets (``resolve_markdown_targets`` — a ``ValueError``
    there is the CLI's usage error, exit 2), repairs each Markdown file
    (or computes the repairs under ``dry_run``) — ``plain_markdown``
    (roadmap 135, ``--plain-markdown``) skips the emphasis-escape pass so
    a hand-written tree keeps its asterisk/underscore runs raw — and
    prints the per-file table
    through ``emit`` (the ``run_pattern_review`` seam convention — None is
    silent, used with ``--json``), and returns::

        {"dry_run", "files", "repaired", "clean", "unreadable", "failed",
         "findings_total", "backups_written", "backups_kept", "cancelled",
         "triage", "queued", "records"}

    A per-file failure (a write-path ``OSError``; the ``ValueError`` arm
    covers repair/triage edge cases — the md read replaces undecodable
    bytes, so a decode error cannot arise here) records status ``failed``
    (triage undecidable) and the batch continues — one bad file never kills
    the run (B89). ``failed`` counts as findings in ``exit_code_for``.

    Cancel seam (roadmap 104): ``cancel`` is a ``threading.Event`` checked
    between files — when set, the pass stops before the next file and the
    summary reports what ran (``cancelled: True``). A ``KeyboardInterrupt``
    (Ctrl-C) is caught at the same boundary — the CLI's interruptibility
    mirrors the GUI's event (the B83 break-to-report convention, repair
    side); the partial summary still reports the processed files.

    Progress seam (roadmap 108): ``progress(index, total, path)`` fires at
    each file's START (1-based index, the target count, the file path) —
    the GUI surfaces it as per-file/overall feedback (RepairWorker signals);
    None is silent (the CLI path). At file ``i``'s start, ``i - 1`` files
    are complete — the same observable sequence the CLI's own per-file
    table produces.

    ``findings_total`` sums every repair count across every file; the CLI
    maps the summary to its exit code via ``exit_code_for``. ``triage``
    (roadmap 73) counts the per-file repairability verdicts across all
    five classes (fixed-shape keys, zeros included — the machine-readable
    surface for the quality-flag workflow: ``needs-reconversion`` means
    re-convert, do not re-repair). ``queued`` (roadmap 80) counts the
    needs-reconversion records appended to ``<root>/.reprocess.jsonl``
    beside the repair root (reason ``repair-triage`` — the queue the
    item-48 consumer reads; zero on dry runs).
    """
    say = emit if emit is not None else (lambda *a, **k: None)
    targets = resolve_markdown_targets(path)
    # B89: a per-file failure (write-path OSError; the ValueError arm covers
    # repair/triage edge cases — the md read replaces undecodable bytes)
    # records a failure record and the batch continues — one bad file never
    # kills the run (the same shape the rebuild path documents: a failed
    # build records, never raises).
    records: list[dict[str, Any]] = []
    cancelled = False
    try:
        for t in targets:
            # Cancel seam (roadmap 104): stop between files — the GUI sets
            # the event from the cancel button; Ctrl-C arrives as the
            # KeyboardInterrupt caught below (the partial summary still
            # reports what ran).
            if cancel is not None and cancel.is_set():
                cancelled = True
                break
            # Progress seam (roadmap 108): report the file's start — the
            # GUI surfaces it as per-file/overall feedback.
            if progress is not None:
                progress(len(records) + 1, len(targets), str(t))
            state: dict[str, str] = {}
            try:
                records.append(repair_markdown_file(t, backup_ext=backup_ext,
                                                    dry_run=dry_run,
                                                    plain_markdown=plain_markdown,
                                                    state=state))
            except (OSError, ValueError):
                logger.warning("markdown repair failed for %s", t, exc_info=True)
                # B95: the record reports the backup state _prepare_backup
                # computed before the failing write (observed through the
                # state slot) — a backup that exists is never hidden.
                records.append(_failed_record(t, epub=False,
                                              backup=state.get("backup", "—")))
    except KeyboardInterrupt:
        cancelled = True

    triage_counts = _triage_counts(records)

    # Roadmap 80: needs-reconversion verdicts join the reprocessing queue
    # beside the repair root (never on a dry run — it writes nothing).
    queued = _queue_reprocess(path, records) if not dry_run else 0

    summary: dict[str, Any] = {
        "dry_run": dry_run,
        "files": len(records),
        "repaired": sum(1 for r in records if r["status"] == "repaired"),
        "clean": sum(1 for r in records if r["status"] == "clean"),
        "unreadable": sum(1 for r in records if r["status"] == "unreadable"),
        "failed": sum(1 for r in records if r["status"] == "failed"),
        "findings_total": sum(sum(r["findings"].values()) for r in records),
        "backups_written": sum(1 for r in records if r["backup"] == "written"),
        "backups_kept": sum(1 for r in records if r["backup"] == "kept"),
        "triage": triage_counts,
        "queued": queued,
        "cancelled": cancelled,
        "records": records,
    }

    # Per-file table: file | repairs by category | status | triage |
    # backup state. Status semantics (recorded decision 2026-12-30): an
    # existing backup preserved shows "backup-kept" in the STATUS column
    # regardless of the repair outcome — the REPAIRS column carries the
    # counts — otherwise dry-run shows would-change/clean and the real run
    # repaired/clean. The summary counts stay keyed on the repair result
    # (r["status"]); the TRIAGE column carries the roadmap-73 verdict.
    changed = sum(1 for r in records
                  if r["status"] in ("would-change", "repaired"))
    say("═" * 64)
    say(f"  Markdown repair ({'dry run' if dry_run else 'repair'}) — roadmap 71")
    say(f"  {'FILE':<40}  {'REPAIRS':<30}  {'STATUS':<13}  "
        f"{'TRIAGE':<18}  BACKUP")
    for r in records:
        status = "backup-kept" if r["backup"] == "kept" else r["status"]
        say(f"  {r['file']:<40}  {_format_repairs(r['findings']):<30}  "
            f"{status:<13}  {r['triage']:<18}  {r['backup']}")
    verb = "would-change" if dry_run else "repaired"
    line = (f"  Summary: {summary['files']} file(s) — {changed} {verb}, "
            f"{summary['clean']} clean, {summary['unreadable']} unreadable, "
            f"{summary['failed']} failed — {summary['findings_total']} "
            f"finding(s)")
    if not dry_run:
        line += (f"; backups: {summary['backups_written']} written, "
                 f"{summary['backups_kept']} kept")
    line += f"; triage: {_format_triage(triage_counts)}"
    if queued:
        line += (f"; {queued} queued for reprocessing "
                 f"(.reprocess.jsonl)")
    say(line)
    if cancelled:
        # Cancelled runs report what ran (roadmap 104) — the unprocessed
        # count is the honest remainder.
        say(f"  Cancelled — {len(targets) - len(records)} file(s) not processed")
    return summary


def _format_epubcheck(before: int | None, after: int | None) -> str:
    """Render the epubcheck before→after counts ("—" when unavailable)."""
    if before is None:
        return "—"
    if after is None:
        # Defensive: both counts come from the same probe, so an absent
        # binary nulls both sides together — this branch keeps the column
        # sane if that ever stops holding.
        return f"{before}"
    return f"{before} → {after}"


def repair_epub_file(epub_file: Path, *, backup_ext: str | None,
                     dry_run: bool = False,
                     state: dict[str, str] | None = None,
                     epubcheck: bool = True) -> dict[str, Any]:
    """Repair one EPUB in place; return its per-file record.

    Record shape::

        {"file": str, "findings": {category: count}, "status": str,
         "backup": str, "epubcheck_before": int | None,
         "epubcheck_after": int | None, "documents": int, "triage": str}

    ``findings`` sums the ``compute_xhtml_repairs`` counts across every
    ``*.xhtml`` content document AND runs the structural pass (roadmap 78)
    over the package structure — container.xml, OPF manifest↔spine
    reconciliation, EPUB3 nav (every key of XHTML_REPAIR_CATEGORIES and
    STRUCTURAL_REPAIR_CATEGORIES present; structural findings are actual
    repairs, so a nonzero structural sum means the archive was rewritten —
    a healthy archive comes back byte-identical). ``status``/``backup``
    follow the same semantics as
    ``repair_markdown_file`` — and the same display rule ("backup-kept"
    in the STATUS column when an existing backup wins) — plus one extra
    value (roadmap 75): "restored" when the worse-than-before guard
    fired (the repair was undone; the guard outranks the backup-kept
    display rule). ``epubcheck_before`` is the ERROR/FATAL count of the
    on-disk file; ``epubcheck_after`` of the repaired result (the
    dry-run temp copy) — None when the file is clean (nothing rewritten),
    the binary is unavailable, or the run failed; on a restored record
    ``epubcheck_after`` is re-aligned to ``epubcheck_before`` (the
    restored file is the before state). ``documents`` is the count of
    XHTML content documents scanned. ``triage`` (roadmap 73 — the
    repairability verdict, ``_epub_triage``): "clean" / "repaired" /
    "partial" / "needs-reconversion" / "undecidable" — whether the repair
    cleared the epubcheck residual, improved it, could not (re-convert),
    or the probe is undecidable. Advisory: recorded and counted in the
    summary, never gates the repair.

    ``epubcheck=False`` (roadmap 77 — the ``--no-epubcheck`` skip) runs
    no probe at all: both counts stay None (the record shape is identical
    to an absent binary), a changed file's triage is undecidable (no
    evidence to compare), and the worse-than-before guard never fires —
    it requires both counts decidable, so a skipped probe leaves the
    repair in place rather than guessing (the module's guard contract).

    The zip read is best-effort: a corrupt archive is "unreadable", never
    a raise (the verify_epub convention). The repaired zip is written
    atomically (tmp + os.replace) preserving EPUB ordering; the backup is
    prepared before the repair write (existing backup wins). The
    worse-than-before guard (roadmap 75) applies to the real run only —
    under ``dry_run`` the before/after counts are reported for judgment
    and nothing is written either way.
    """
    record: dict[str, Any] = {"file": str(epub_file), "findings": {},
                              "status": "clean", "backup": "—",
                              "epubcheck_before": None,
                              "epubcheck_after": None, "documents": 0,
                              "triage": TRIAGE_CLEAN}
    try:
        entries = read_zip_entries(epub_file)
    except (zipfile.BadZipFile, OSError):
        record["status"] = "unreadable"
        record["triage"] = TRIAGE_UNDECIDABLE
        return record

    findings: dict[str, int] = dict.fromkeys(XHTML_REPAIR_CATEGORIES, 0)
    changed = False
    out: list[tuple[zipfile.ZipInfo, bytes]] = []
    for zi, data in entries:
        if not zi.filename.lower().endswith(".xhtml"):
            out.append((zi, data))  # mimetype/container/OPF/NCX/CSS/media
            continue
        record["documents"] += 1
        original = data.decode("utf-8", errors="replace")
        text, f = compute_xhtml_repairs(original)
        for key in findings:
            findings[key] += f[key]
        if text != original:
            changed = True
            data = text.encode("utf-8")
        out.append((zi, data))

    # Structural pass (roadmap 78): reconcile the package structure —
    # container.xml, OPF manifest↔spine, EPUB3 nav — over the whole
    # archive after the per-document repairs above. Every finding is an
    # actual repair, so a nonzero structural sum means the archive was
    # rewritten; the record's findings carry both vocabularies.
    out, struct_findings = compute_structural_repairs(out)
    if any(struct_findings.values()):
        changed = True
    record["findings"] = {**findings, **struct_findings}
    if not changed:
        # Clean — no backup, no write. The before count still reports the
        # residual state; after equals it (nothing was rewritten).
        record["epubcheck_before"] = _epubcheck_count(epub_file, enabled=epubcheck)
        record["epubcheck_after"] = record["epubcheck_before"]
        return record

    record["backup"] = _prepare_backup(epub_file, backup_ext, dry_run)
    _observe_backup(state, record)
    record["status"] = "would-change" if dry_run else "repaired"
    record["epubcheck_before"] = _epubcheck_count(epub_file, enabled=epubcheck)
    if dry_run:
        # epubcheck needs a real file — validate the repaired copy off to
        # the side and delete it; the EPUB itself is never written.
        fd, tmp_name = tempfile.mkstemp(suffix=".epub")
        os.close(fd)
        tmp = Path(tmp_name)
        try:
            _write_repaired_zip(tmp, out)
            record["epubcheck_after"] = _epubcheck_count(tmp, enabled=epubcheck)
        finally:
            tmp.unlink(missing_ok=True)
    else:
        _write_repaired_zip(epub_file, out)
        record["epubcheck_after"] = _epubcheck_count(epub_file, enabled=epubcheck)
        # Worse-than-before guard (roadmap 75): a repair must never make
        # the book worse — an after-repair ERROR/FATAL count above the
        # pre-repair count (both decidable) restores the pre-repair state.
        _maybe_restore_worse_repair(epub_file, entries, record)
    # Repairability triage (roadmap 73): the epubcheck residual compared
    # against the pre-repair baseline — computed from the final record
    # state, so a guard-restored record (after re-aligned to before)
    # classifies as needs-reconversion by construction. Pure computation,
    # never blocks the repair.
    record["triage"] = _epub_triage(True, record["epubcheck_before"],
                                    record["epubcheck_after"])
    return record


def _maybe_restore_worse_repair(epub_file: Path,
                                entries: list[tuple[zipfile.ZipInfo, bytes]],
                                record: dict[str, Any]) -> None:
    """Undo a repair whose epubcheck counts regressed (roadmap 75 guard).

    Fires only on evidence: both the before and after ERROR/FATAL counts
    must be decidable (not None) and the after count must EXCEED the
    before count. An improved or equal repair stays in place; an
    undecidable probe (absent/failed epubcheck) leaves the repair in
    place — the guard never guesses.

    The restore re-zips the ORIGINAL entries held in memory (exact
    pre-run content, EPUB ordering preserved) rather than copying the
    backup file: the guard's contract is "never worse than before THIS
    repair", and the in-memory original is that state for every backup
    state — including ``--no-backup`` and a failed backup copy, where no
    backup file exists, and a stale "kept" backup from an earlier run,
    which could otherwise undo more than this repair did. The record is
    flagged ``status: "restored"`` and the after count is re-aligned to
    the before count (the restored file IS the before state), so the
    residual total stays honest. Any backup file written by this run
    remains beside the file for the user.
    """
    before = record["epubcheck_before"]
    after = record["epubcheck_after"]
    if before is None or after is None or after <= before:
        return
    logger.warning("repair made %s worse (epubcheck %d → %d) — restoring",
                   epub_file, before, after)
    _write_repaired_zip(epub_file, entries)
    record["status"] = "restored"
    record["epubcheck_after"] = before


def _cached_cover(md_file: Path) -> Path | None:
    """The pipeline's cached cover beside the Markdown (roadmap 74/87).

    The pipeline renders ``cover-<stem>.png`` next to the Markdown
    (``cover.cover_image`` convention — out_dir is the Markdown's parent).
    A rebuild re-uses it when present. Roadmap 87: the extension lookup
    also covers ``.jpg``/``.jpeg`` — an extracted original cover is
    written beside the Markdown under its real extension (``_rebuild_cover``)
    and re-used through this lookup on later rebuilds.
    """
    for suffix in (".png", ".jpg", ".jpeg"):
        cover = md_file.parent / f"cover-{md_file.stem}{suffix}"
        if cover.is_file():
            return cover
    return None


def _rebuild_cover(entries: list[tuple[zipfile.ZipInfo, bytes]],
                   md_file: Path, dry_run: bool) -> tuple[Path | None, Path | None]:
    """The cover for a rebuild — cached first, the original's extracted
    cover second (roadmap 87).

    ``_cached_cover`` wins when present (the roadmap 74 convention). When
    absent, ``epub.extract_cover`` pulls the cover image out of the
    original archive's OPF (EPUB3 ``cover-image`` property or EPUB2 cover
    meta — never raises; ``None`` when the archive carries no cover, and
    the rebuild proceeds cover-less — the roadmap 74 contract). A real
    run writes the extracted bitmap beside the Markdown under its sniffed
    extension (``cover-<stem>.jpg`` etc.) so later rebuilds re-use it
    through ``_cached_cover``; a dry run writes nothing beside the
    Markdown — the cover rides a temp file, returned as the second element
    for the caller's ``finally`` to remove (the item-71 dry-run contract).

    Returns ``(cover, temp_path)``; ``(None, None)`` means cover-less.
    """
    cover = _cached_cover(md_file)
    if cover is not None:
        return cover, None
    extracted = extract_cover(entries)
    if extracted is None:
        return None, None
    data, suffix = extracted
    if dry_run:
        fd, tmp_name = tempfile.mkstemp(suffix=suffix)
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        tmp = Path(tmp_name)
        return tmp, tmp
    out = md_file.parent / f"cover-{md_file.stem}{suffix}"
    try:
        out.write_bytes(data)
    except OSError:
        # Best-effort (the cover.py convention): an unwritable cover never
        # fails the rebuild — proceed cover-less rather than lose the book.
        logger.debug("cover write failed: %s", out, exc_info=True)
        return None, None
    return out, None


def rebuild_epub_file(epub_file: Path, *, backup_ext: str | None,
                      dry_run: bool = False,
                      state: dict[str, str] | None = None,
                      epubcheck: bool = True) -> dict[str, Any]:
    """Re-derive one EPUB from the source Markdown beside it (roadmap 74).

    Record shape (same keys as ``repair_epub_file`` — findings all zero:
    the rebuild applies no in-place XHTML repairs; ``documents`` stays 0)::

        {"file": str, "findings": {category: 0, ...}, "status": str,
         "backup": str, "epubcheck_before": int | None,
         "epubcheck_after": int | None, "documents": 0, "triage": str}

    ``status``: "would-rebuild" (dry run) / "rebuilt" (real run) when the
    EPUB was re-derived through ``make_epub``; "rebuild-failed" when the
    build failed (the original zip entries held in memory are restored —
    a failed rebuild never leaves the book broken, missing, or partial,
    and ``epubcheck_after`` is re-aligned to ``epubcheck_before``); a
    build that raises restores the same way and re-raises into the
    runner's per-file failure record — the B89 guard (B96: the contract
    holds on both paths); "restored" when the worse-than-before guard
    (roadmap 75) undid a regressed rebuild; "unreadable" for a corrupt
    archive. ``backup`` follows the same semantics as ``repair_epub_file``.

    The source Markdown is ``<stem>.md`` beside the EPUB — the fleet
    workflow fixes it with ``--fix-markdown`` first. ``make_epub`` runs
    with ``force=True`` (an explicit rebuild never skips on the freshness
    heuristic); the embedded cover is the cached ``cover-<stem>.png``
    beside the Markdown when present (``_cached_cover``), otherwise the
    original archive's own cover extracted from its OPF (roadmap 87 —
    ``_rebuild_cover``: EPUB3 ``cover-image`` property or EPUB2 cover meta,
    magic-byte-sniffed extension, written beside the Markdown for later
    re-use; a dry run never writes it) — and the book is built cover-less
    only when the archive carries no cover (the roadmap 74 contract). The
    structural pass
    (roadmap 78) does not run here — pandoc re-derives the package
    structure from the source Markdown. The restore-on-failure and
    the regression guard both re-zip the in-memory original entries —
    exact for every backup state, including ``--no-backup`` and a failed
    or stale "kept" backup (the roadmap 75 contract).

    ``epubcheck=False`` (roadmap 77 — the ``--no-epubcheck`` skip) skips
    every probe the rebuild triggers: the before/after counts stay None
    (the record shape is identical to an absent binary), triage is
    undecidable, the regression guard never fires (no evidence), and the
    skip is passed through ``make_epub`` so the build-time probe is
    suppressed too — a rebuild under the skip pays only the pandoc build.

    ``triage`` (roadmap 73, advisory): a clean baseline (before 0) stays
    "clean"; an undecidable probe is "undecidable"; otherwise the standard
    epubcheck mapping — cleared → "repaired", improved → "partial", not
    improved (including a guard-restored or rebuild-failed record, whose
    after count is re-aligned to the before) → "needs-reconversion".

    The caller (``run_fix_epub`` under ``rebuild=True``) dispatches on
    source presence: EPUBs with no source Markdown fall back to
    ``repair_epub_file`` (today's in-place patching).
    """
    record: dict[str, Any] = {"file": str(epub_file),
                              "findings": {**dict.fromkeys(XHTML_REPAIR_CATEGORIES, 0),
                                           **dict.fromkeys(STRUCTURAL_REPAIR_CATEGORIES, 0)},
                              "status": "clean",
                              "backup": "—", "epubcheck_before": None,
                              "epubcheck_after": None, "documents": 0,
                              "triage": TRIAGE_CLEAN}
    md_file = epub_file.with_suffix(".md")
    try:
        entries = read_zip_entries(epub_file)
    except (zipfile.BadZipFile, OSError):
        record["status"] = "unreadable"
        record["triage"] = TRIAGE_UNDECIDABLE
        return record

    record["backup"] = _prepare_backup(epub_file, backup_ext, dry_run)
    _observe_backup(state, record)
    record["status"] = "would-rebuild" if dry_run else "rebuilt"
    record["epubcheck_before"] = _epubcheck_count(epub_file, enabled=epubcheck)

    cover, cover_tmp = _rebuild_cover(entries, md_file, dry_run)
    if dry_run:
        # Build on a temp copy — the EPUB itself is never written.
        fd, tmp_name = tempfile.mkstemp(suffix=".epub")
        os.close(fd)
        tmp = Path(tmp_name)
        try:
            ok, _messages = make_epub(md_file, tmp, use_resource_path=True,
                                      force=True, cover=cover,
                                      epubcheck=epubcheck)
            if ok:
                record["epubcheck_after"] = _epubcheck_count(tmp, enabled=epubcheck)
            else:
                record["status"] = "rebuild-failed"
        finally:
            tmp.unlink(missing_ok=True)
            if cover_tmp is not None:
                cover_tmp.unlink(missing_ok=True)
    else:
        try:
            ok, _messages = make_epub(md_file, epub_file, use_resource_path=True,
                                      force=True, cover=cover,
                                      epubcheck=epubcheck)
        except Exception:
            # B96: a build that raises takes the same restore path as the
            # ok=False path below — the in-memory original is re-zipped
            # back so a failed rebuild never leaves the book broken,
            # missing, or partial, on either path — then re-raises so the
            # runner's B89 guard records a per-file failure and the batch
            # continues (the recorded contract).
            _write_repaired_zip(epub_file, entries)
            raise
        if not ok:
            # Build failed — restore the in-memory original so a failed
            # rebuild never leaves the book broken or missing.
            _write_repaired_zip(epub_file, entries)
            record["status"] = "rebuild-failed"
            record["epubcheck_after"] = record["epubcheck_before"]
        else:
            record["epubcheck_after"] = _epubcheck_count(epub_file, enabled=epubcheck)
            # Worse-than-before guard (roadmap 75): a regressed rebuild is
            # undone — the in-memory original is restored, status "restored".
            _maybe_restore_worse_repair(epub_file, entries, record)

    # Triage from the final record state (the guard/restore re-aligns the
    # after count to the before, so those records classify by the baseline).
    before = record["epubcheck_before"]
    if before is None:
        record["triage"] = TRIAGE_UNDECIDABLE      # probe absent — no evidence
    elif before == 0:
        record["triage"] = TRIAGE_CLEAN            # nothing was wrong
    else:
        record["triage"] = _epub_triage(
            True, before, record["epubcheck_after"])
    return record


def run_fix_epub(path: Path, *, backup_ext: str | None,
                 dry_run: bool = False,
                 emit: Callable[..., None] | None = None,
                 rebuild: bool = False,
                 jobs: int = 1,
                 epubcheck: bool = True,
                 cancel: threading.Event | None = None,
                 progress: Callable[[int, int, str], None] | None = None) -> dict[str, Any]:
    """Run the --fix-epub mode over PATH; return the summary.

    Resolves the targets (``resolve_epub_targets`` — a ``ValueError``
    there is the CLI's usage error, exit 2), repairs each EPUB (or
    computes the repairs under ``dry_run``), prints the per-file table
    through ``emit`` (the ``run_pattern_review`` seam convention — None is
    silent, used with ``--json``), and returns::

        {"dry_run", "files", "repaired", "restored", "clean", "unreadable",
         "failed", "findings_total", "backups_written", "backups_kept",
         "epubcheck_residual", "triage", "queued", "rebuilt", "no_source",
         "rebuild_failed", "cancelled", "records"}

    A per-file failure (write-path ``OSError``, a non-UTF-8 source killing
    the rebuild's strict read) records status ``failed`` (triage
    undecidable) and the batch continues — one bad file never kills the
    run (B89). ``failed`` counts as findings in ``exit_code_for``.

    Cancel seam (roadmap 104): ``cancel`` is a ``threading.Event`` checked
    between files — when set, the pass stops dispatching further files and
    the summary reports what ran (``cancelled: True``). Under ``jobs > 1``
    the staged submit keeps the dispatch order (the determinism ``map()``
    gave), and the pool's exit waits for the in-flight work — the current
    files finish first. A ``KeyboardInterrupt`` (Ctrl-C) is caught at the
    same boundary — the CLI's interruptibility mirrors the GUI's event.

    Progress seam (roadmap 108): ``progress(index, total, path)`` fires at
    each file's DISPATCH (1-based index, the target count, the file path) —
    in both the serial path and the pool path (dispatch order = target
    order, deterministic); the GUI surfaces it as per-file/overall feedback.
    Under ``jobs > 1`` the overall count at a file's dispatch is the
    completed lower bound — the in-flight files have not finished yet
    (best-effort feedback; the final value at pass end is exact).

    ``rebuild=True`` (the ``--rebuild`` modifier, roadmap 74) changes the
    per-file path: each EPUB whose source ``<stem>.md`` exists beside it
    is re-derived through ``make_epub`` (``rebuild_epub_file`` — the
    status becomes "rebuilt"/"would-rebuild", or "rebuild-failed" when the
    build fails and the in-memory original is restored, or "restored" when
    the worse-than-before guard undoes a regressed rebuild); EPUBs with no
    source Markdown fall back to ``repair_epub_file`` (today's in-place
    patching) and are counted in ``no_source``. The ``rebuilt``,
    ``no_source``, and ``rebuild_failed`` summary counts are fixed-shape
    keys (zeros when ``rebuild`` is False). ``exit_code_for`` treats a
    ``rebuild_failed`` record as findings.

    ``jobs`` (roadmap 77) runs the per-file work on a thread pool bounded
    to ``jobs`` workers (default 1 — serial, today's behaviour; the CLI
    maps ``--jobs``). The rebuild dispatch (does the source Markdown
    exist?) is resolved once on the calling thread, so the workers never
    race on the ``.md`` check and ``no_source`` is fixed before dispatch;
    ``pool.map`` preserves target order, so the records and the table are
    deterministic regardless of ``jobs``. Each worker carries the same
    per-file failure guard (B89) — a failure records and the batch
    continues exactly as on the serial path.

    ``epubcheck=False`` (roadmap 77 — the ``--no-epubcheck`` skip) skips
    every probe the mode triggers: the before/after counts stay None (the
    record shape is identical to an absent binary), a changed file's
    triage is undecidable, the worse-than-before guard never fires (no
    evidence), ``epubcheck_residual`` is 0, and under ``rebuild`` the skip
    passes through ``make_epub`` so the build-time probe is suppressed too
    — the rebuild pays only the pandoc build. ``--fix-markdown`` has no
    probes and is unaffected by either parameter.

    ``findings_total`` sums every repair count across every file;
    ``epubcheck_residual`` sums the after-repair ERROR/FATAL counts — the
    CLI's exit code treats a nonzero residual as findings (the triage
    signal "this EPUB still isn't clean"). ``restored`` counts the files
    whose repair was undone by the worse-than-before guard (roadmap 75 —
    the record's status is "restored" and the guard outranks the
    backup-kept display rule in the STATUS column). ``triage``
    (roadmap 73) counts the per-file repairability verdicts across all
    five classes (fixed-shape keys, zeros included) — ``needs-
    reconversion`` means the epubcheck residual did not improve: re-
    convert, do not re-repair. ``queued`` (roadmap 80) counts the
    needs-reconversion records appended to ``<root>/.reprocess.jsonl``
    beside the repair root (reason ``repair-triage`` — the queue the
    item-48 consumer reads; zero on dry runs).
    """
    say = emit if emit is not None else (lambda *a, **k: None)
    targets = resolve_epub_targets(path)

    # Roadmap 74 dispatch, resolved once on the calling thread (roadmap 77):
    # whether each EPUB has source Markdown beside it is a stable per-target
    # decision — computing it here keeps the parallel path free of the race
    # on the .md check and fixes the no_source count before any worker
    # runs. --rebuild re-derives each EPUB from the source Markdown beside
    # it; EPUBs with no source fall back to the in-place patching path and
    # are counted (reported).
    use_rebuild = [rebuild and t.with_suffix(".md").is_file() for t in targets]
    no_source = sum(1 for ur in use_rebuild if rebuild and not ur)

    def _repair_one(t: Path, rebuild_dispatch: bool) -> dict[str, Any]:
        """Repair one EPUB; a per-file failure records, never raises.

        B89: a per-file failure (write-path OSError, a non-UTF-8 source
        killing the rebuild's strict read) records a failure record and
        the batch continues — one bad file never kills the run (the
        rebuild contract's shape: a failed build records, never raises).
        B95: the record reports the backup state _prepare_backup computed
        before the failing write (observed through the state slot) — a
        backup that exists is never hidden.
        """
        state: dict[str, str] = {}
        try:
            if rebuild_dispatch:
                return rebuild_epub_file(t, backup_ext=backup_ext,
                                         dry_run=dry_run, state=state,
                                         epubcheck=epubcheck)
            return repair_epub_file(t, backup_ext=backup_ext,
                                    dry_run=dry_run, state=state,
                                    epubcheck=epubcheck)
        except (OSError, ValueError):
            logger.warning("epub repair failed for %s", t, exc_info=True)
            return _failed_record(t, epub=True, backup=state.get("backup", "—"))

    # Roadmap 77: jobs > 1 runs the per-file work on a thread pool — the
    # epubcheck/pandoc probes are subprocess waits that release the GIL,
    # so the pool parallelises them; the staged submit + ordered result
    # collection (roadmap 104) preserve target order, so the records (and
    # the table) are deterministic regardless of jobs. The default (jobs 1)
    # keeps the serial path — no thread overhead.
    cancelled = False
    records: list[dict[str, Any]] = []
    if jobs <= 1:
        # strict=True: use_rebuild is built from targets one-to-one.
        # Cancel seam (roadmap 104): the event is checked between files;
        # a KeyboardInterrupt (Ctrl-C) is caught at the same boundary —
        # the partial summary still reports what ran.
        try:
            for t, ur in zip(targets, use_rebuild, strict=True):
                if cancel is not None and cancel.is_set():
                    cancelled = True
                    break
                # Progress seam (roadmap 108): report the file's dispatch.
                if progress is not None:
                    progress(len(records) + 1, len(targets), str(t))
                records.append(_repair_one(t, ur))
        except KeyboardInterrupt:
            cancelled = True
    else:
        # Roadmap 77: jobs > 1 runs the per-file work on a thread pool —
        # the epubcheck/pandoc probes are subprocess waits that release the
        # GIL, so the pool parallelises them. Roadmap 104 cancel seam:
        # staged submit keeps the dispatch order (and the ordered result
        # collection keeps the records deterministic, the guarantee map()
        # gave), a set event stops further dispatch, and the with-block
        # exit waits for the in-flight work — the current files finish
        # first. A Ctrl-C mid-collection keeps the records collected so
        # far.
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            futures: list[Future[Any]] = []
            try:
                for t, ur in zip(targets, use_rebuild, strict=True):
                    if cancel is not None and cancel.is_set():
                        cancelled = True
                        break
                    # Progress seam (roadmap 108): report the file's
                    # dispatch (dispatch order = target order, so the
                    # sequence is deterministic regardless of jobs).
                    if progress is not None:
                        progress(len(futures) + 1, len(targets), str(t))
                    futures.append(pool.submit(_repair_one, t, ur))
                for fut in futures:
                    records.append(fut.result())
            except KeyboardInterrupt:
                cancelled = True

    triage_counts = _triage_counts(records)

    residual = sum(r["epubcheck_after"] or 0 for r in records)
    # Roadmap 80: needs-reconversion verdicts join the reprocessing
    # queue beside the repair root (never on a dry run).
    queued = _queue_reprocess(path, records) if not dry_run else 0
    summary: dict[str, Any] = {
        "dry_run": dry_run,
        "files": len(records),
        "repaired": sum(1 for r in records if r["status"] == "repaired"),
        "restored": sum(1 for r in records if r["status"] == "restored"),
        "clean": sum(1 for r in records if r["status"] == "clean"),
        "unreadable": sum(1 for r in records if r["status"] == "unreadable"),
        "failed": sum(1 for r in records if r["status"] == "failed"),
        "findings_total": sum(sum(r["findings"].values()) for r in records),
        "backups_written": sum(1 for r in records if r["backup"] == "written"),
        "backups_kept": sum(1 for r in records if r["backup"] == "kept"),
        "epubcheck_residual": residual,
        "triage": triage_counts,
        "queued": queued,
        "rebuilt": sum(1 for r in records if r["status"] == "rebuilt"),
        "no_source": no_source,
        "rebuild_failed": sum(1 for r in records
                              if r["status"] == "rebuild-failed"),
        "cancelled": cancelled,
        "records": records,
    }

    # Per-file table: file | repairs by category | status | backup |
    # epubcheck before→after | triage. The STATUS column shows
    # "backup-kept" when an existing backup is preserved (the recorded
    # decision — same rule as --fix-markdown), EXCEPT a guard-restored
    # record (roadmap 75) shows "restored" — the undo is the file's
    # headline state; the summary counts stay keyed on the repair result
    # (r["status"]); the TRIAGE column carries the roadmap-73 verdict.
    # The changed bucket counts every status that represents a real change
    # to the file — both EPUB paths, both run kinds: in-place repair
    # would-change/repaired plus rebuild would-rebuild/rebuilt.
    # B85: the real-run rebuild status ("rebuilt") was missing, so a
    # successfully rebuilt EPUB fell out of every heading bucket while the
    # dry run counted "would-rebuild". Guard-restored ("restored") and
    # failed-build ("rebuild-failed") records end at the original content,
    # so they are not changes (reported separately).
    changed = sum(1 for r in records
                  if r["status"] in ("would-change", "repaired",
                                     "would-rebuild", "rebuilt"))
    say("═" * 72)
    say(f"  EPUB repair ({'dry run' if dry_run else 'repair'}) — roadmap 72")
    say(f"  {'FILE':<36}  {'REPAIRS':<26}  {'STATUS':<13}  "
        f"{'BACKUP':<12}  {'EPUBCHECK':<10}  {'TRIAGE':<18}")
    for r in records:
        if r["status"] == "restored":
            status = "restored"     # the guard flag outranks backup-kept
        elif r["backup"] == "kept":
            status = "backup-kept"
        else:
            status = r["status"]
        say(f"  {r['file']:<36}  {_format_repairs(r['findings']):<26}  "
            f"{status:<13}  {r['backup']:<12}  "
            f"{_format_epubcheck(r['epubcheck_before'], r['epubcheck_after']):<10}  "
            f"{r['triage']}")
    verb = "would-change" if dry_run else "repaired"
    line = (f"  Summary: {summary['files']} file(s) — {changed} {verb}, "
            f"{summary['clean']} clean, {summary['unreadable']} unreadable, "
            f"{summary['failed']} failed — {summary['findings_total']} "
            f"finding(s)")
    if not dry_run:
        line += (f"; backups: {summary['backups_written']} written, "
                 f"{summary['backups_kept']} kept")
        if summary["restored"]:
            line += (f"; {summary['restored']} restored "
                     f"(worse-than-before guard)")
    line += f"; epubcheck residual: {residual} ERROR/FATAL line(s)"
    line += f"; triage: {_format_triage(triage_counts)}"
    if queued:
        line += (f"; {queued} queued for reprocessing "
                 f"(.reprocess.jsonl)")
    if rebuild:
        # Roadmap 74: report the rebuild outcomes (dry-run uses the
        # would-* status the records carry).
        w = sum(1 for r in records
                if r["status"] in ("would-rebuild", "rebuilt"))
        line += (f"; rebuild: {w} "
                 f"{'would-rebuild' if dry_run else 'rebuilt'}, "
                 f"{summary['no_source']} without source, "
                 f"{summary['rebuild_failed']} failed")
    say(line)
    if cancelled:
        # Cancelled runs report what ran (roadmap 104) — the unprocessed
        # count is the honest remainder.
        say(f"  Cancelled — {len(targets) - len(records)} file(s) not processed")
    return summary


def _backup_original(backup: Path) -> Path:
    """The original path a repair backup restores to (roadmap 103).

    Sniffs the backup's first four bytes: the ``PK\\x03\\x04`` zip magic
    means the backup was written from an ``.epub`` (the repair zip writer
    stores the mimetype first); anything else means Markdown. The stem is
    kept, the extension replaced. An unreadable backup raises OSError —
    the caller records the per-file failure (the B89 batch-continues
    convention).
    """
    with backup.open("rb") as fh:
        magic = fh.read(4)
    suffix = ".epub" if magic == b"PK\x03\x04" else ".md"
    return backup.with_suffix("").with_suffix(suffix)


def run_undo(path: Path, *, backup_ext: str | None = None,
             dry_run: bool = False,
             emit: Callable[..., None] | None = None,
             cancel: threading.Event | None = None,
             progress: Callable[[int, int, str], None] | None = None) -> dict[str, Any]:
    """Run the --undo mode over PATH; return the summary (roadmap 103).

    Walk-restore undo (approach (a) — stateless): every ``*.<ext>`` backup
    under ``path`` (default bak; ``backup_ext`` selects which extension to
    restore) is copied onto its original — located by sniffing the
    backup's first bytes (``_backup_original``) — with ``shutil.copy2``
    (the exact original bytes), then the backup is removed so the tree
    returns to its pre-pass state. True-original-wins (the backup is never
    overwritten, and backups exist only for repaired files) makes this an
    exact undo of every completed pass. Recorded limitation: backups carry
    no pass identity, so a per-pass partial undo is impossible.
    ``dry_run`` reports without touching. A ``ValueError`` (missing
    directory, no backups found) is the CLI's usage error (exit 2);
    per-file ``OSError`` failures record status "failed" and never stop
    the batch (B89 convention). Cancel seam (roadmap 104): ``cancel`` is a
    ``threading.Event`` checked between backups; a ``KeyboardInterrupt``
    (Ctrl-C) is caught at the same boundary — the summary reports what ran
    (``cancelled: True``). Progress seam (roadmap 108): ``progress(index,
    total, path)`` fires at each backup's restore start (1-based index, the
    backup count, the backup path) — the GUI surfaces it as per-file/
    overall feedback; None is silent.
    """
    ext = (backup_ext or "").strip().lstrip(".") or BACKUP_EXT_DEFAULT
    root = Path(path)
    if not root.is_dir():
        raise ValueError(f"'{root}' is not a directory")
    backups = sorted(p for p in root.rglob(f"*.{ext}") if p.is_file())
    if not backups:
        raise ValueError(f"no .{ext} backups found under '{root}'")

    say = emit if emit is not None else (lambda *a, **k: None)
    records: list[dict[str, Any]] = []
    cancelled = False
    try:
        for backup in backups:
            # Cancel seam (roadmap 104): stop between backups — the GUI sets
            # the event from the cancel button; Ctrl-C arrives as the
            # KeyboardInterrupt caught below.
            if cancel is not None and cancel.is_set():
                cancelled = True
                break
            # Progress seam (roadmap 108): report the backup's restore start.
            if progress is not None:
                progress(len(records) + 1, len(backups), str(backup))
            record: dict[str, Any] = {"file": "", "backup": str(backup),
                                      "status": "failed"}
            try:
                original = _backup_original(backup)
                record["file"] = str(original)
                if dry_run:
                    record["status"] = "would-restore"
                else:
                    shutil.copy2(backup, original)
                    backup.unlink()   # the pass is undone — the backup is spent
                    record["status"] = "restored"
            except OSError as e:
                record["error"] = str(e)
            records.append(record)
    except KeyboardInterrupt:
        cancelled = True

    restored = sum(1 for r in records if r["status"] == "restored")
    would = sum(1 for r in records if r["status"] == "would-restore")
    failed = sum(1 for r in records if r["status"] == "failed")
    say("═" * 64)
    say(f"  Undo repairs ({'dry run' if dry_run else 'restore'}) — roadmap 103")
    say(f"  {'BACKUP':<40}  {'RESTORED TO':<40}  STATUS")
    for r in records:
        say(f"  {r['backup']:<40}  {r['file']:<40}  {r['status']}")
    verb = "would-restore" if dry_run else "restored"
    n = would if dry_run else restored
    line = f"  Summary: {len(records)} backup(s) — {n} {verb}, {failed} failed"
    if not dry_run:
        line += "; backups removed"
    say(line)
    if cancelled:
        # Cancelled runs report what ran (roadmap 104) — the unprocessed
        # count is the honest remainder.
        say(f"  Cancelled — {len(backups) - len(records)} backup(s) not processed")
    return {"dry_run": dry_run, "files": len(records), "restored": restored,
            "would_restore": would, "failed": failed, "cancelled": cancelled,
            "records": records}


def _write_repaired_zip(target: Path,
                        entries: list[tuple[zipfile.ZipInfo, bytes]]) -> None:
    """Write the repaired zip to ``target`` atomically, preserving order.

    Entries keep their original order, ``compress_type``, and
    ``external_attr`` — the EPUB ordering rule (the ``write_zip_entries``
    owner); shared with the dry-run epubcheck probe. The target's
    permission bits are preserved (``mkstemp`` creates 0600) — B86: the
    same convention ``_write_text_atomically`` documents, so a repaired or
    guard-restored EPUB keeps the mode it had before the run. The caller
    keeps its mkstemp naming, mode preservation, and cleanup; the write
    mechanics belong to ``epub.write_zip_entries``. Roadmap 121: the
    repaired EPUB is a deliverable commit point — the zip's data is fsynced
    before the rename and the directory entry after it, so a crash cannot
    roll the repair back (the caller's error policy is unchanged: a fsync
    failure propagates like any other write-path error).
    """
    mode = target.stat().st_mode if target.exists() else None
    fd, tmp_name = tempfile.mkstemp(dir=target.parent, suffix=".tmp")
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        write_zip_entries(tmp, entries)
        if mode is not None:
            os.chmod(tmp, mode)
        fsync_file(tmp)  # roadmap 121: data on disk before the rename
        os.replace(tmp, target)
        fsync_dir(target)  # roadmap 121: persist the rename itself
    finally:
        tmp.unlink(missing_ok=True)


def _epubcheck_count(epub_file: Path, *, enabled: bool = True) -> int | None:
    """Run the shared epubcheck pass on ``epub_file``; return the
    ERROR/FATAL line count, or None when disabled, the binary is
    unavailable, or the run fails. ``enabled=False`` (roadmap 77 — the
    ``--no-epubcheck`` skip) returns None without running the probe: the
    record shape is identical to an absent binary, so every downstream
    consumer (the display column, the triage verdict, the exit code)
    already handles it. ``run_epubcheck`` raises on a failed run (each
    caller keeps its own policy) — here a failed probe is recorded as
    None, never fatal (the repair mode's triage signal, not a build gate).
    """
    if not enabled:
        return None
    try:
        available, _lines, bad = run_epubcheck(epub_file)
    except Exception:
        logger.warning("epubcheck probe failed for %s", epub_file, exc_info=True)
        return None
    if not available:
        return None
    return len(bad)


def exit_code_for(summary: dict[str, Any]) -> int:
    """Triage exit code for a repair summary: 1 when any findings or
    unreadable/failed files (or a guard-restored EPUB — roadmap 75, or a
    failed rebuild — roadmap 74), else 0.

    The CLI maps usage errors (bad path, no Markdown files) to EXIT_ERROR
    itself before calling this — the ``corpus_verify.exit_code_for``
    convention. A restored record always carried findings (the repair
    pass changed something), so the findings term already covers it —
    the explicit ``restored`` term keeps the triage signal honest if that
    ever stops holding. ``failed`` (B89 — a per-file write-path failure)
    counts as findings: the batch ran but a file could not be repaired.
    """
    return (EXIT_FINDINGS if (summary["findings_total"]
                              or summary["unreadable"]
                              or summary.get("failed")
                              or summary.get("epubcheck_residual")
                              or summary.get("restored")
                              or summary.get("rebuild_failed"))
            else EXIT_CLEAN)