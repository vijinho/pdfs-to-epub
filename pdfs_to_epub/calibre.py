"""Calibre library integration (C3) — push finished EPUB into a Calibre library.

Uses the Calibre CLI (`calibredb add`). No Calibre API — the CLI is the
supported, dependency-free path. Returns False when Calibre is unavailable
or the add fails; never raises.

Purpose: after the conversion pipeline (OCR -> EPUB) finishes, this module
hands the resulting EPUB off to a Calibre library, if enabled via the
``calibre`` setting / ``--calibre`` CLI flag.

Inputs:  an EPUB file path and an optional target library folder.
Outputs: True when the EPUB was added to the library, False otherwise
         (missing EPUB, missing calibredb CLI, missing/invalid library
         folder, or a non-zero exit from `calibredb add`).

Pipeline position: runs as the final stage of the conversion pipeline,
after EPUB generation and any validation, from the CLI layer
(`cli.py`, the ``--calibre`` flag / ``calibre`` setting). It is deliberately
fire-and-forget: it logs warnings and returns False rather than raising, so a
Calibre failure never aborts or fails an otherwise-successful conversion.
"""

import logging
import shutil
from pathlib import Path

from .subprocess_utils import run_text

logger = logging.getLogger(__name__)


def calibre_available(library: Path | None = None) -> bool:
    """True when the calibredb CLI is resolvable.

    `calibre` (the GUI launcher) does not support `add` with a library path,
    so it is deliberately not accepted as the add path. When `library` is
    given, it must also exist.
    """
    # Probe PATH once: calibredb must be resolvable for anything below to work.
    if shutil.which("calibredb") is None:
        return False
    # If a specific library was requested, validate it up front so callers can
    # avoid invoking the CLI against a non-existent folder.
    if library is not None:
        lib = Path(library)
        if not lib.is_dir():
            return False
    return True


def push_to_library(epub_path: Path, library: Path | None = None) -> bool:
    """Add an EPUB to a Calibre library.

    Args:
        epub_path: The EPUB to add.
        library: Target library folder. Defaults to calibre's configured
            library (~/.local/share/calibre/library on Linux).

    Returns True on success, False otherwise.
    """
    try:
        # Normalize to a Path early so existence checks and logging are uniform.
        epub_path = Path(epub_path)
        # Guard: the EPUB must already exist. Without this the CLI would fail
        # with a less useful error; log and bail instead.
        if not epub_path.exists():
            logger.warning("Calibre: EPUB not found: %s", epub_path)
            return False
        # Resolve the CLI path explicitly; `calibre` (GUI launcher) is not
        # accepted because it cannot add with a library path.
        cli = shutil.which("calibredb")
        if cli is None:
            logger.warning("Calibre: calibredb not found in PATH (the calibre GUI launcher is not supported)")
            return False

        # When no library was supplied, best-effort discovery: probe the
        # common per-OS default library locations and take the first hit.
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
        # Normalize again in case the caller passed a str.
        library = Path(library)
        # Final sanity check before invoking the CLI; don't pass a bogus
        # library path to calibredb.
        if not library.exists():
            logger.warning("Calibre: library not found: %s", library)
            return False

        # The actual add: `calibredb add <library> <epub>`. capture_output keeps
        # the call non-blocking and lets us surface stderr on failure.
        cmd = [cli, "add", str(library), str(epub_path)]
        logger.info("Calibre: %s", " ".join(cmd))
        # 300s timeout guards against a hung calibredb process. The B43 decode
        # contract (captured output, invalid-byte replacement) lives in
        # subprocess_utils.run_text — cohesion pass step 7.
        result = run_text(cmd, 300)
        # Success is defined by a zero exit code — and calibredb add exits 0
        # on a duplicate too, with an "already exist" notice (non-zero only
        # for genuine add errors). Distinguish the two on the rc==0 path so
        # the log is honest about what happened; the end state is the same
        # (the book is in the library) and the return value stays True.
        if result.returncode == 0:
            output = ((result.stdout or "") + (result.stderr or "")).lower()
            if "already exist" in output:
                logger.info("Calibre: already in library — %s", epub_path.name)
            else:
                logger.info("Calibre: added %s", epub_path.name)
            return True
        # Truncate stderr/stdout to 200 chars so the log line stays compact.
        logger.warning("Calibre: add failed (exit %d): %s", result.returncode,
                       (result.stderr or result.stdout or "").strip()[:200])
        return False
    except Exception as e:
        # Belt-and-braces: never propagate — Calibre push is best-effort and
        # must not break the conversion pipeline.
        logger.warning("Calibre: failed to add %s: %s", epub_path, e)
        return False
