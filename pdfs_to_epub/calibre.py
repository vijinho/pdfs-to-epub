"""Calibre library integration (C3) — push finished EPUB into a Calibre library.

Uses the Calibre CLI (`calibredb add`). No Calibre API — the CLI is the
supported, dependency-free path. Returns False when Calibre is unavailable
or the add fails; never raises.
"""

import logging
import shutil
import subprocess
from pathlib import Path

logger = logging.getLogger(__name__)


def calibre_available(library: Path | None = None) -> bool:
    """True when the calibredb CLI is resolvable.

    `calibre` (the GUI launcher) does not support `add` with a library path,
    so it is deliberately not accepted as the add path.
    """
    return shutil.which("calibredb") is not None


def push_to_library(epub_path: Path, library: Path | None = None) -> bool:
    """Add an EPUB to a Calibre library.

    Args:
        epub_path: The EPUB to add.
        library: Target library folder. Defaults to calibre's configured
            library (~/.local/share/calibre/library on Linux).

    Returns True on success, False otherwise.
    """
    try:
        epub_path = Path(epub_path)
        if not epub_path.exists():
            logger.warning("Calibre: EPUB not found: %s", epub_path)
            return False
        cli = shutil.which("calibredb")
        if cli is None:
            logger.warning("Calibre: calibredb not found in PATH (the calibre GUI launcher is not supported)")
            return False

        if library is None:
            # Calibre's default library dir (Linux/macOS). Best-effort.
            home = Path.home()
            for default in (".local/share/calibre/library",
                            "Library/Application Support/calibre/library",
                            ".config/calibre/library"):
                candidate = home / default
                if candidate.exists():
                    library = candidate
                    break
            if library is None:
                logger.warning("Calibre: no library folder found")
                return False
        library = Path(library)
        if not library.exists():
            logger.warning("Calibre: library not found: %s", library)
            return False

        cmd = [cli, "add", str(library), str(epub_path)]
        logger.info("Calibre: %s", " ".join(cmd))
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        if result.returncode == 0:
            logger.info("Calibre: added %s", epub_path.name)
            return True
        logger.warning("Calibre: add failed (exit %d): %s", result.returncode,
                       (result.stderr or result.stdout or "").strip()[:200])
        return False
    except Exception as e:
        logger.warning("Calibre: failed to add %s: %s", epub_path, e)
        return False
