"""Canonical project version — the one derivation every surface uses.

Purpose: a single source of truth for the project version so the CLI banner, the
benchlog rows (cli / bench.py / GUI worker), and the --check/--setup reports all
agree on every machine.

Pipeline position: a leaf utility — no pipeline stage; imported by cli.py (whose
``_version`` delegates here, passing cli's own repo-root and subprocess seams)
and directly by the GUI worker and bench.py. It moved out of cli.py so those two
surfaces no longer depend on the whole CLI module (argparse/signal/socket) for a
version string (cohesion refactor pass).

Usage:
    >>> from pdfs_to_epub.version import version
    >>> version()  # e.g. 'v3.8.0' on a tagged checkout
"""

from __future__ import annotations

import logging
import subprocess
from collections.abc import Callable
from pathlib import Path

logger = logging.getLogger(__name__)


def version(repo_root: Path | None = None,
            check_output: Callable[..., object] | None = None) -> str:
    """Return the canonical project version — the one derivation every surface uses.

    Canonical derivation (roadmap 33): a dev checkout (a `.git` beside the
    package directory) reports `git describe --tags --always`, because an
    editable install's dist metadata can be stale (observed: a 3.3.1 dist-info
    on a v3.5.0+11 checkout) while git describe reflects the true checkout.
    An installed dist (no checkout — site-packages) reports importlib.metadata.
    Each branch falls through to the other on failure, then to "unknown".
    The CLI banner, benchlog rows (cli/bench.py/GUI worker), and the
    --check/--setup reports all read this one function, so they agree on every
    machine.

    Two injection seams exist so cli's ``_version`` wrapper can keep the version
    tests' existing patches working unchanged (the refactor moved the body, the
    tests pin the old surfaces): ``repo_root`` overrides the checkout probe's
    base directory (cli passes its own ``__file__``-derived root), and
    ``check_output`` overrides the git probe call (cli passes its own
    ``subprocess.check_output``). Both default to deriving this module's
    location and the real subprocess module.
    """
    if repo_root is None:
        repo_root = Path(__file__).resolve().parent.parent
    if check_output is None:
        check_output = subprocess.check_output
    if (repo_root / ".git").exists():
        # Dev checkout (also covers worktrees — `.git` is a file there).
        try:
            out = check_output(
                ["git", "-C", str(repo_root), "describe", "--tags", "--always"],
                stderr=subprocess.DEVNULL, text=True,
            )
            # text=True yields str; a non-str result degrades to the dist
            # metadata path rather than guessing at a decode.
            text = out.strip() if isinstance(out, str) else ""
            if text:
                return text
        except Exception:
            # git unavailable in the checkout — fall through to the dist metadata.
            logger.debug("git describe failed", exc_info=True)
    try:
        # Aliased so the import does not shadow this function's own name.
        from importlib.metadata import version as _pkg_version
        return _pkg_version("pdfs-to-epub")
    except Exception:
        # Not installed as a dist either — the fallback string keeps reporting alive.
        logger.debug("importlib.metadata version failed", exc_info=True)
    return "unknown"