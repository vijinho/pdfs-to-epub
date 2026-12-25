"""Background EPUB build jobs shared by the CLI and the GUI (D3).

Both call sites spawn `python -m pdfs_to_epub.epub <md> --output <epub>` in
the background and wait for the outcomes. The tracker reports each job's
return code (-1 on timeout/error); each call site keeps its own policy
(the CLI aggregates failures and warns on stderr; the GUI logs per-file).
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def make_epub_job(md_file: Path, epub_file: Path, strict_epub: bool = False) -> subprocess.Popen:
    """Launch a background EPUB build (non-blocking)."""
    cmd = [sys.executable, "-m", "pdfs_to_epub.epub", str(md_file), "--output", str(epub_file)]
    if strict_epub:
        cmd.append("--strict-epub")
    return subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class EpubJobTracker:
    """Tracks background EPUB build jobs and waits for them.

    wait_all() returns [(key, returncode)] in insertion order; returncode is
    the process's, or -1 when it timed out / errored. Keys are caller-chosen
    labels (rel_path for the CLI, epub_file name for the GUI).
    """

    def __init__(self, kill_on_timeout: bool = False) -> None:
        """Initialize the tracker (one entry per background job)."""
        self._kill_on_timeout = kill_on_timeout
        self._jobs: list[tuple[subprocess.Popen, object]] = []

    def __len__(self) -> int:
        """Number of live (unwaited) jobs."""
        return len(self._jobs)

    def add(self, proc: subprocess.Popen, key: object) -> None:
        """Register a Popen so wait_all/kill_all can track it."""
        self._jobs.append((proc, key))

    def kill_all(self) -> list[tuple[object, int]]:
        """Abort every tracked job (non-blocking) and report outcomes.

        A job that already exited keeps its return code; a live job is
        killed and reported as rc=-1.
        """
        outcomes: list[tuple[object, int]] = []
        for proc, key in list(self._jobs):
            self._jobs.remove((proc, key))
            try:
                rc = proc.poll()
                if rc is None:
                    proc.kill()
                    try:
                        proc.wait(timeout=5)
                    except Exception:
                        pass
                    rc = -1
            except Exception:
                rc = -1
            outcomes.append((key, rc))
        return outcomes

    def wait_all(self, timeout: float = 3 * 3600) -> list[tuple[object, int]]:
        """Wait for every tracked job; return [(key, returncode)] in insertion order."""
        outcomes: list[tuple[object, int]] = []
        for proc, key in list(self._jobs):
            self._jobs.remove((proc, key))
            try:
                proc.wait(timeout=timeout)
                rc = proc.returncode if proc.returncode is not None else 0
            except Exception:
                if self._kill_on_timeout:
                    try:
                        proc.kill()
                    except Exception:
                        pass
                rc = -1
            outcomes.append((key, rc))
        return outcomes
