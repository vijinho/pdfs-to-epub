"""Shared JSON helpers for pdfs-to-epub.

Centralizes JSON load/save/emit so progress tracking, pipeline orchestration,
and the CLI's --json output stay consistent.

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


def save_json(path: Path, data) -> None:
    """Save data as JSON to a path (creates the folder). Errors are ignored.

    Writes atomically (tmp file + rename on the same filesystem) so readers
    never see a partial file.
    """
    import os
    try:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    except Exception:
        logger.debug('ignored exception', exc_info=True)
        pass


def emit_json(data, file=None) -> None:
    """Print data as JSON to stdout (or the given file)."""
    print(json.dumps(data), file=file or sys.stdout)