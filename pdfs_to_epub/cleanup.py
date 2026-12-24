"""Intermediary-Markdown cleanup shared by the CLI and the GUI (B1).

Both call sites generate Markdown under <output>/<rel.parent>/<stem>/<stem>.md
and, when keep_markdown is false, delete those folders after the EPUB job
completes. This module owns the deletion rule so the two never drift:
  - folders are deduped (two PDFs sharing a stem share the folder),
  - an emptied outer <stem> folder is removed too,
  - only directories actually contain generated markdown.
"""

import logging
import shutil
from pathlib import Path

logger = logging.getLogger(__name__)


def delete_intermediate_markdown(markdown_paths) -> int:
    """Delete the intermediary folders for the given Markdown paths.

    Returns the number of folders deleted (not counting the rmdir'd parents).
    """
    folders = {Path(md).parent for md in markdown_paths}
    deleted = 0
    for folder in folders:
        if folder.is_dir():
            shutil.rmtree(folder, ignore_errors=True)
            deleted += 1
        # Remove the outer <stem> folder if it is now empty
        outer = folder.parent
        if outer.is_dir():
            try:
                if not any(outer.iterdir()):
                    outer.rmdir()
            except OSError:
                pass
    logger.info("Deleted %d intermediary markdown folder(s)", deleted)
    return deleted
