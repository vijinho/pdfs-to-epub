"""Intermediary-Markdown cleanup shared by the CLI and the GUI (B1).

Both call sites generate Markdown under <output>/<rel.parent>/<stem>/<stem>.md
and, when keep_markdown is false, delete the generated Markdown files after
the EPUB job completes. This module owns the deletion rule so the two never drift:
  - files are deleted individually (never recursively — EPUBs/covers live in
    the same <stem> folder), deleting two PDFs sharing a stem dedupes the folder,
  - an emptied outer <stem> folder is rmdir'd only if it is empty,
  - anything still containing EPUBs/covers is left alone.
"""

import logging
from pathlib import Path

logger = logging.getLogger(__name__)


def _rmdir_if_empty(path: Path) -> None:
    """Remove `path` only if it is a directory left empty by the md deletion."""
    try:
        if path.is_dir() and not any(path.iterdir()):
            path.rmdir()
    except OSError:
        pass


def delete_intermediate_markdown(markdown_paths) -> int:
    """Delete the generated Markdown files for the given paths.

    Returns the number of files deleted.
    """
    folders = {Path(md).parent for md in markdown_paths}
    deleted = 0
    for md in markdown_paths:
        md = Path(md)
        try:
            md.unlink()
            deleted += 1
        except OSError:
            pass
    # Remove emptied <stem> folders (never anything containing EPUBs/covers).
    # Parents are NEVER rmdir'd — they may pre-exist (user-created) or contain
    # unrelated files.
    for folder in folders:
        _rmdir_if_empty(folder)
    logger.info("Deleted %d intermediary markdown file(s)", deleted)
    return deleted
