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
import sys
from pathlib import Path

logger = logging.getLogger(__name__)


def load_json(path: Path, default=None):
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
                   unlink_tmp_on_error: bool = False) -> None:
    """Write ``text`` to ``path`` atomically via a temp file + rename.

    The shared mechanics of the atomic-write family (cohesion pass step 5):
    optional parent mkdir, tmp write, atomic rename (same filesystem), and
    optional tmp cleanup on failure. The error policy stays with the caller —
    this helper raises on failure after optional cleanup; sites that swallow
    wrap the call, sites that propagate let it through. ``tmp`` naming belongs
    to the caller: the family legitimately uses several conventions
    (name+".tmp", with_suffix(".tmp"), with_suffix(suffix+".tmp")).
    """
    if mkdir:
        path.parent.mkdir(parents=True, exist_ok=True)
    try:
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(path)
    except Exception:
        if unlink_tmp_on_error:
            try:
                tmp.unlink(missing_ok=True)
            except Exception:
                pass  # best-effort cleanup; the original error still propagates
        raise


def save_json(path: Path, data) -> None:
    """Save data as JSON to a path (creates the folder). Errors are ignored.

    Writes atomically (tmp file + rename on the same filesystem) so readers
    never see a partial file; the mechanics live in atomic_replace, and this
    site keeps its swallow policy and its name+".tmp" convention.
    """
    try:
        path = Path(path)
        atomic_replace(path.with_name(path.name + ".tmp"), path,
                       json.dumps(data, indent=2), mkdir=True)
    except Exception:
        logger.debug('ignored exception', exc_info=True)
        pass


def emit_json(data, file=None) -> None:
    """Print data as JSON to stdout (or the given file)."""
    print(json.dumps(data), file=file or sys.stdout)