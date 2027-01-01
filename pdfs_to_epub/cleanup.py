"""Intermediary-Markdown cleanup shared by the CLI and the GUI (B1).

Both call sites generate Markdown under <output>/<rel.parent>/<stem>/<stem>.md
and, when keep_markdown is false, delete the generated Markdown files after
the EPUB job completes. This module owns the deletion rule so the two never drift:
  - files are deleted individually (never recursively — EPUBs/covers live in
    the same <stem> folder), deleting two PDFs sharing a stem dedupes the folder,
  - an emptied outer <stem> folder is rmdir'd only if it is empty,
  - anything still containing EPUBs/covers is left alone.

Inputs: a list/iterable of generated Markdown file paths (str or Path).
Outputs: the number of Markdown files deleted (sidecar diagnostics are removed
too); the <stem> folder is removed only when empty afterwards.

Pipeline position: runs last, after the EPUB build, to strip intermediary
artifacts from the output tree when keep_markdown is false.
"""

import logging
import time
from collections.abc import Iterable
from pathlib import Path

logger = logging.getLogger(__name__)


def _rmdir_if_empty(path: Path) -> None:
    """Remove `path` only if it is a directory left empty by the md deletion."""
    try:
        # Only rmdir when the directory still exists and holds nothing — this
        # preserves EPUBs/covers and unrelated files in the same folder.
        if path.is_dir() and not any(path.iterdir()):
            path.rmdir()
    except OSError:
        # Race or permission issue — the folder is left in place; harmless.
        pass


def delete_intermediate_markdown(markdown_paths: Iterable[str | Path]) -> int:
    """Delete the generated Markdown files (and their sidecars) for the given paths.

    Returns the number of files deleted.
    """
    # Collect unique parent folders up front so each <stem> folder is checked
    # once, even if two Markdown files shared the same folder.
    folders = {Path(md).parent for md in markdown_paths}
    deleted = 0
    for md in markdown_paths:
        md = Path(md)
        try:
            md.unlink()
            deleted += 1
        except OSError:
            # Missing/locked file — skip rather than abort the whole cleanup.
            pass
        # Sidecar diagnostics are intermediary too — delete them with the md.
        for sidecar in ("results.json", "quality.json"):
            try:
                (md.parent / sidecar).unlink()
            except OSError:
                # Sidecar may not exist — that is fine.
                pass
    # Remove emptied <stem> folders (never anything containing EPUBs/covers).
    # Parents are NEVER rmdir'd — they may pre-exist (user-created) or contain
    # unrelated files.
    for folder in folders:
        _rmdir_if_empty(folder)
    logger.info("Deleted %d intermediary markdown file(s)", deleted)
    return deleted


def should_cleanup(keep_markdown: bool, dry_run: bool, generated_markdowns: Iterable[Path]) -> bool:
    """True when intermediary Markdown should be deleted after the run."""
    return not keep_markdown and not dry_run and bool(generated_markdowns)


# Orphan categories swept: .tmp files, lock files, and stray .progress.json
# copies. .run.lock is an active run lock — never touched (see sweep_orphans).
_ORPHAN_SUFFIXES = (".tmp", ".lock")
_ORPHAN_EXACT_NAMES = (".progress.json",)


def sweep_orphans(root: str | Path, max_age_hours: float = 24.0, dry_run: bool = False) -> list[str]:
    """Sweep stale orphan files under `root` (item 13).

    Removes .tmp files, lock files (except an active .run.lock), and stray
    .progress.json copies older than max_age_hours. Returns the list of
    removed/would-remove paths (as strings). Never raises over a missing root.
    """
    root = Path(root)
    cutoff = time.time() - max_age_hours * 3600
    swept: list[str] = []
    if not root.exists():
        return swept
    for path in root.rglob("*"):
        try:
            if not path.is_file():
                continue
            name = path.name
            if name == ".run.lock":
                continue  # active run lock — never sweep
            if not (name.endswith(_ORPHAN_SUFFIXES) or name in _ORPHAN_EXACT_NAMES):
                continue
            if path.stat().st_mtime >= cutoff:
                continue
            swept.append(str(path))
            if not dry_run:
                path.unlink(missing_ok=True)
        except OSError:
            continue
    logger.info("Swept %d orphan file(s) under %s", len(swept), root)
    return swept
