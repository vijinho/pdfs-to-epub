"""Shared JSON + atomic-file-write helpers for pdfs-to-epub.

Centralizes JSON load/save/emit so progress tracking, pipeline orchestration,
and the CLI's --json output stay consistent, and owns the atomic tmp+rename
write mechanics shared by the JSON and YAML writers (atomic_replace).

Usage:
    >>> from pdfs_to_epub.json_utils import load_json, save_json, emit_json
    >>> load_json(Path(".progress.json"), default={})
    {}
"""

import json
import logging
import os
import sys
from pathlib import Path
from typing import Any, TextIO

logger = logging.getLogger(__name__)


def load_json(path: Path, default: Any = None) -> Any:
    """Load JSON from a path; return default on any error."""
    try:
        path = Path(path)
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        logger.debug('ignored exception', exc_info=True)
        pass
    return default


def atomic_replace(tmp: Path, path: Path, text: str, *, mkdir: bool = False,
                   unlink_tmp_on_error: bool = False, fsync: bool = False) -> None:
    """Write ``text`` to ``path`` atomically via a temp file + rename.

    The shared mechanics of the atomic-write family (cohesion pass step 5):
    optional parent mkdir, tmp write, atomic rename (same filesystem), and
    optional tmp cleanup on failure. The error policy stays with the caller —
    this helper raises on failure after optional cleanup; sites that swallow
    wrap the call, sites that propagate let it through. ``tmp`` naming belongs
    to the caller: the family legitimately uses several conventions
    (name+".tmp", with_suffix(".tmp"), with_suffix(suffix+".tmp")). The
    rename is ``os.replace``, not ``Path.replace``: the crash-safety tests
    patch ``os.replace`` on the module singleton, and Python ≤ 3.12 resolves
    ``Path.replace`` through an import-time-bound accessor that ignores the
    patch — the direct call keeps the seam live on every supported version.

    ``fsync`` (roadmap 121 — opt-in, off by default): crash durability for
    the commit points where losing the write costs real work (done marks,
    checkpoint manifests, deliverables). True flushes the tmp, fsyncs the
    file before the rename, then fsyncs the parent directory so the rename
    itself persists — a crash cannot roll the commit back. Off by default:
    the remaining progress-write family (page counts, failures, retries,
    bulk saves) rewrites cheaply and needs no per-write durability.
    """
    if mkdir:
        path.parent.mkdir(parents=True, exist_ok=True)
    try:
        if fsync:
            # fsync path: write + flush + fsync the fd before the rename
            # (the canonical durability sequence — the data must be on disk
            # before the directory entry points at it).
            with open(tmp, "w", encoding="utf-8") as fh:
                fh.write(text)
                fh.flush()
                os.fsync(fh.fileno())
        else:
            tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
        if fsync:
            # Persist the rename itself — without the directory fsync a
            # crash after the rename can roll the commit back.
            fsync_dir(path)
    except Exception:
        if unlink_tmp_on_error:
            try:
                tmp.unlink(missing_ok=True)
            except Exception:
                pass  # best-effort cleanup; the original error still propagates
        raise


def fsync_file(path: Path) -> None:
    """fsync a closed file's data (roadmap 121); raises OSError — the caller
    keeps the error policy.

    For binary commit points that wrote through another helper (the zip
    writers close their own fd): opening read-only and fsyncing pushes the
    file's data to disk before the rename that publishes it.
    """
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def fsync_dir(path: Path) -> None:
    """fsync the directory containing ``path`` so its entry (a rename target)
    persists across a crash (roadmap 121); raises OSError — caller's policy.
    """
    fd = os.open(Path(path).parent, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def save_json(path: Path, data: Any, *, fsync: bool = False) -> None:
    """Save data as JSON to a path (creates the folder). Errors are ignored.

    Writes atomically (tmp file + rename on the same filesystem) so readers
    never see a partial file; the mechanics live in atomic_replace, and this
    site keeps its swallow policy and its name+".tmp" convention. ``fsync``
    (roadmap 121) forwards the crash-durability opt-in to atomic_replace —
    True only at the crash-critical commit points (the done-mark writers
    call through progress._atomic_save); the rest of the family stays off.
    """
    try:
        path = Path(path)
        atomic_replace(path.with_name(path.name + ".tmp"), path,
                       json.dumps(data, indent=2), mkdir=True, fsync=fsync)
    except Exception:
        logger.debug('ignored exception', exc_info=True)
        pass


def append_jsonl(path: Path, record: dict[str, Any], *, mkdir: bool = False) -> None:
    """Append one JSON record as a line; raises on failure — the caller keeps
    the error policy (some sites log and continue, benchlog propagates).

    The shared append mechanics of the JSONL family (cohesion pass step 6):
    benchlog rows, the reprocessing queue, the correction report, the
    pattern-review report, the pattern-decision report. ``mkdir`` creates the
    parent folder first (benchlog's convention; the report sites write beside
    files that already exist).
    """
    path = Path(path)
    if mkdir:
        path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(record) + "\n")


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    """Parse a JSONL file into dict records: blank and malformed lines are
    skipped; raises OSError when the file is unreadable.

    Best-effort callers catch the OSError and apply their own missing-file
    policy (benchlog.load_rows reports empty; the correction/audit readers
    fall back to empty or emit their own message). Shared read mechanics of
    the JSONL family (cohesion pass step 6).
    """
    rows: list[dict[str, Any]] = []
    text = Path(path).read_text(encoding="utf-8")
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            logger.debug("skipping malformed JSONL line: %.80s", line)
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def emit_json(data: Any, file: TextIO | None = None) -> None:
    """Print data as JSON to stdout (or the given file)."""
    print(json.dumps(data), file=file or sys.stdout)