"""Shared subprocess helper — the B43 decode contract lives here.

Purpose:
    Several modules repeated the same hardened subprocess.run call — captured
    output, text mode, invalid-byte replacement (B43: tool output quotes the
    book's content, so a strict decode can raise), and an explicit timeout.
    This module owns that one call shape; each caller keeps its own timeout
    constant and its own error policy (the helper lets whatever subprocess.run
    raises propagate).

Pipeline position: a leaf utility — no pipeline stage. The epubcheck owner
(epub.run_epubcheck) keeps its own injectable call shape and is deliberately
not routed through here.

Usage:
    >>> from pdfs_to_epub.subprocess_utils import run_text
    >>> proc = run_text(["calibredb", "--version"], timeout=30)
"""

from __future__ import annotations

import subprocess


def run_text(cmd: list[str], timeout: float) -> subprocess.CompletedProcess[str]:
    """Run ``cmd`` with the B43 contract: captured output, text mode,
    invalid-byte replacement, explicit timeout.

    Raises whatever subprocess.run raises (TimeoutExpired, FileNotFoundError,
    OSError) — callers keep their own error policy. The ``subprocess.run``
    attribute lookup happens at call time, so tests that patch any module's
    ``subprocess`` reference (``monkeypatch.setattr(mod.subprocess, "run", …)``
    patches the shared module) intercept this call unchanged.
    """
    return subprocess.run(cmd, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout)