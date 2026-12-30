"""On-demand repair modes — repair artifacts outside a conversion run.

Purpose: the pipeline repairs Markdown before pandoc builds the EPUB and
validates EPUBs at build time; neither repairs an already-written artifact
after the fact. These modes close that gap on demand (roadmap 71/72):

- ``run_fix_markdown`` (item 71, ``--fix-markdown [PATH]``) repairs OCR
  Markdown files in place with the ``epub.compute_markdown_repairs``
  vocabulary — the same engine the EPUB build uses, so a repaired file
  feeds pandoc exactly what the pipeline would have fed. PATH resolves to
  a single ``.md`` file or a folder walked for ``*.md``.

Backup semantics (both modes, decided 2026-12-30): the pre-repair backup
is default-on — ``<stem>.bak`` beside the file; ``--backup[=EXT]``
overrides the extension; ``--no-backup`` disables it. An existing backup
wins: the true original is never overwritten by a later run (the record
notes "kept"). Only files with findings are backed up — a clean file gets
no backup.

Caveat: the Markdown repairs are designed for OCR-derived Markdown
feeding pandoc — safe on hand-written Markdown (the legacy-emphasis gate
keeps real emphasis raw) but not a general-purpose formatter.

Usage::

    >>> from pathlib import Path
    >>> summary = run_fix_markdown(Path("books"), backup_ext=None,
    ...                            dry_run=True)   # writes nothing
    >>> summary["findings_total"]                  # repairs detected

Exit codes for triage (the CLI maps these): 0 clean, 1 findings present
(or unreadable files), 2 usage error (bad path, no Markdown files —
raised as ``ValueError`` from ``resolve_markdown_targets``). ``--dry-run``
computes the repairs and writes nothing — it shares the code path with
the real run via ``epub.compute_markdown_repairs``.
"""

from __future__ import annotations

import logging
import shutil
from collections.abc import Callable
from pathlib import Path

from .epub import compute_markdown_repairs

logger = logging.getLogger(__name__)

#: Triage exit codes — 0 clean, 1 findings present, 2 usage/audit error.
EXIT_CLEAN = 0
EXIT_FINDINGS = 1
EXIT_ERROR = 2

#: Default backup extension — ``<stem>.bak`` beside the repaired file.
BACKUP_EXT_DEFAULT = "bak"


def resolve_markdown_targets(path: Path) -> list[Path]:
    """Resolve a repair PATH to the Markdown files to process.

    A single ``.md`` file resolves to itself; a directory is walked
    recursively for ``*.md`` (sorted — deterministic output; directories
    named ``*.md`` are not files). Raises ``ValueError`` when the path
    does not exist, when a file given is not ``.md``, or when a directory
    holds no ``*.md`` files — the CLI maps that to exit 2 (the
    ``audit_corpus`` convention).
    """
    path = Path(path)
    if path.is_file():
        if path.suffix.lower() != ".md":
            raise ValueError(f"'{path}' is not a Markdown file (.md)")
        return [path]
    if path.is_dir():
        targets = sorted(p for p in path.rglob("*.md") if p.is_file())
        if not targets:
            raise ValueError(f"no Markdown files found under '{path}'")
        return targets
    raise ValueError(f"'{path}' does not exist")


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


def repair_markdown_file(md_file: Path, *, backup_ext: str | None,
                         dry_run: bool = False) -> dict:
    """Repair one Markdown file in place; return its per-file record.

    Record shape::

        {"file": str, "findings": {category: count}, "status": str,
         "backup": str}

    ``status`` (the repair result — what the summary counts): "would-change"
    (dry run) / "repaired" (real run) when repairs were found or applied,
    "clean" when the file needs none, "unreadable" when it cannot be read.
    ``backup``: "would-write"/"written" when the (default or overridden)
    backup is created, "kept" when an existing backup wins — the true
    original is never overwritten by a later run — "off" with
    ``backup_ext=None``, "failed" when the backup copy fails, "—" when the
    file is clean or unreadable. The printed table shows "backup-kept" in
    the STATUS column when ``backup`` is "kept" (recorded decision
    2026-12-30 — regardless of the repair outcome; the REPAIRS column
    carries the counts); ``run_fix_markdown`` applies that display rule.

    ``dry_run`` computes the repairs through ``compute_markdown_repairs``
    and writes nothing — the shared code path with the real run (roadmap
    71). The backup is written before the repair write, preserving the
    original bytes exactly (``shutil.copy2``); a failed backup copy is
    recorded but does not block the repair.
    """
    record: dict = {"file": str(md_file), "findings": {}, "status": "clean",
                    "backup": "—"}
    try:
        original = md_file.read_text(encoding="utf-8", errors="replace")
    except OSError:
        record["status"] = "unreadable"
        return record

    text, findings = compute_markdown_repairs(original)
    record["findings"] = findings
    if not any(findings.values()):
        return record  # clean — no backup, no write

    if backup_ext is None:
        record["backup"] = "off"
    else:
        backup = backup_path_for(md_file, backup_ext)
        if backup.exists():
            record["backup"] = "kept"      # existing wins — never overwrite
        elif dry_run:
            record["backup"] = "would-write"
        else:
            try:
                shutil.copy2(md_file, backup)  # exact original bytes, pre-repair
            except OSError:
                record["backup"] = "failed"
                logger.warning("backup copy failed for %s", md_file,
                               exc_info=True)
            else:
                record["backup"] = "written"

    record["status"] = "would-change" if dry_run else "repaired"
    if not dry_run:
        md_file.write_text(text, encoding="utf-8")
    return record


def run_fix_markdown(path: Path, *, backup_ext: str | None,
                     dry_run: bool = False,
                     emit: Callable[..., None] | None = None) -> dict:
    """Run the --fix-markdown mode over PATH; return the summary.

    Resolves the targets (``resolve_markdown_targets`` — a ``ValueError``
    there is the CLI's usage error, exit 2), repairs each Markdown file
    (or computes the repairs under ``dry_run``), prints the per-file table
    through ``emit`` (the ``run_pattern_review`` seam convention — None is
    silent, used with ``--json``), and returns::

        {"dry_run", "files", "repaired", "clean", "unreadable",
         "findings_total", "backups_written", "backups_kept", "records"}

    ``findings_total`` sums every repair count across every file; the CLI
    maps the summary to its exit code via ``exit_code_for``.
    """
    say = emit if emit is not None else (lambda *a, **k: None)
    targets = resolve_markdown_targets(path)
    records = [repair_markdown_file(t, backup_ext=backup_ext, dry_run=dry_run)
               for t in targets]

    summary: dict = {
        "dry_run": dry_run,
        "files": len(records),
        "repaired": sum(1 for r in records if r["status"] == "repaired"),
        "clean": sum(1 for r in records if r["status"] == "clean"),
        "unreadable": sum(1 for r in records if r["status"] == "unreadable"),
        "findings_total": sum(sum(r["findings"].values()) for r in records),
        "backups_written": sum(1 for r in records if r["backup"] == "written"),
        "backups_kept": sum(1 for r in records if r["backup"] == "kept"),
        "records": records,
    }

    # Per-file table: file | repairs by category | status | backup state.
    # Status semantics (recorded decision 2026-12-30): an existing backup
    # preserved shows "backup-kept" in the STATUS column regardless of the
    # repair outcome — the REPAIRS column carries the counts — otherwise
    # dry-run shows would-change/clean and the real run repaired/clean.
    # The summary counts stay keyed on the repair result (r["status"]).
    changed = sum(1 for r in records
                  if r["status"] in ("would-change", "repaired"))
    say("═" * 64)
    say(f"  Markdown repair ({'dry run' if dry_run else 'repair'}) — roadmap 71")
    say(f"  {'FILE':<40}  {'REPAIRS':<30}  {'STATUS':<13}  BACKUP")
    for r in records:
        status = "backup-kept" if r["backup"] == "kept" else r["status"]
        say(f"  {r['file']:<40}  {_format_repairs(r['findings']):<30}  "
            f"{status:<13}  {r['backup']}")
    verb = "would-change" if dry_run else "repaired"
    line = (f"  Summary: {summary['files']} file(s) — {changed} {verb}, "
            f"{summary['clean']} clean, {summary['unreadable']} unreadable — "
            f"{summary['findings_total']} finding(s)")
    if not dry_run:
        line += (f"; backups: {summary['backups_written']} written, "
                 f"{summary['backups_kept']} kept")
    say(line)
    return summary


def exit_code_for(summary: dict) -> int:
    """Triage exit code for a repair summary: 1 when any findings or
    unreadable files, else 0.

    The CLI maps usage errors (bad path, no Markdown files) to EXIT_ERROR
    itself before calling this — the ``corpus_verify.exit_code_for``
    convention.
    """
    return (EXIT_FINDINGS if (summary["findings_total"]
                              or summary["unreadable"]) else EXIT_CLEAN)