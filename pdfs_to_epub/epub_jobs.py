"""Background EPUB build jobs shared by the CLI and the GUI (D3).

PURPOSE: launch and track the background `pdfs_to_epub.epub` subprocesses that
turn a converted markdown file into a finished EPUB. Both call sites (CLI and
GUI) spawn `python -m pdfs_to_epub.epub <md> --output <epub>` and wait for
outcomes; this module centralizes the spawn, the argv, and the wait semantics
so the two call sites stay consistent.

INPUTS: a markdown file path and an output EPUB path (plus optional strict mode
and an optional cover image). OUTPUTS: a live subprocess (make_epub_job) and,
from EpubJobTracker, a list of (key, returncode) pairs — the process's exit
code, or -1 on timeout/error.

PIPELINE POSITION: this is the post-conversion stage. Upstream, the CLI/GUI have
already produced the intermediate markdown (via pipeline.process_pdf: OCR +
metadata injection). This module only kicks off the EPUB build and waits for it;
the caller decides per-file policy (the CLI aggregates failures and warns on
stderr; the GUI logs per-file).
"""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path


def _kill_proc(proc: subprocess.Popen | None) -> None:
    """Best-effort kill of a background job (tolerate already-exited processes)."""
    if proc is None:
        return
    try:
        proc.kill()  # terminate the process; no-op if it already exited
    except Exception:
        pass  # already dead/exited — nothing to do; callers must not crash on kill


def launch_epub_job(md_file: Path, epub_file: Path, strict_epub: bool = False,
                    cover: Path | None = None):
    """Launch a background EPUB build; skip when the EPUB already exists non-empty.

    Returns (Popen, "launched") or (None, "skipped"). Callers that need to
    distinguish "already built" from "spawned" use the status directly.
    """
    if Path(epub_file).exists() and Path(epub_file).stat().st_size > 0:
        return None, "skipped"
    proc = make_epub_job(md_file, epub_file, strict_epub, cover=cover)
    return proc, "launched"


def make_epub_job(md_file: Path, epub_file: Path, strict_epub: bool = False,
                  cover: Path | None = None) -> subprocess.Popen:
    """Launch a background EPUB build (non-blocking)."""
    # Build argv: the current interpreter running the epub module on the input md.
    cmd = [sys.executable, "-m", "pdfs_to_epub.epub", str(md_file), "--output", str(epub_file)]
    if strict_epub:
        # Strict mode propagates to the epub builder; only add the flag when requested.
        cmd.append("--strict-epub")
    if cover is not None and Path(cover).exists():
        # Only pass --cover when the file actually exists; otherwise silently
        # omit it (callers may pass a best-effort cover path that may not exist).
        cmd += ["--cover", str(cover)]
    # Detach stdout/stderr so the build can finish in the background without
    # blocking on pipe buffers; the caller observes completion via wait_all/kill_all.
    return subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class EpubJobTracker:
    """Tracks background EPUB build jobs and waits for them.

    wait_all() returns [(key, returncode)] in insertion order; returncode is
    the process's, or -1 when it timed out / errored. Keys are caller-chosen
    labels (rel_path for the CLI, epub_file name for the GUI).
    """

    def __init__(self) -> None:
        """Initialize the tracker (one entry per background job).

        Jobs that outlive the shared deadline are ALWAYS killed and reaped —
        no hung tracker may leak a still-writing process.
        """
        # Insertion-ordered list of (proc, key); order of outcomes is preserved
        # by recording the original order in wait_all and re-sorting at the end.
        self._jobs: list[tuple[subprocess.Popen, str]] = []

    def __len__(self) -> int:
        """Number of live (unwaited) jobs."""
        return len(self._jobs)

    def add(self, proc: subprocess.Popen, key) -> None:
        """Register a Popen so wait_all/kill_all can track it."""
        # Store the key alongside the proc so outcomes can be attributed to the
        # caller's label (CLI rel_path / GUI epub_file name), not the process.
        self._jobs.append((proc, key))

    def kill_all(self) -> list[tuple]:
        """Abort every tracked job (non-blocking) and report outcomes.

        A job that already exited keeps its return code; a live job is
        killed and reported as rc=-1.
        """
        outcomes: list[tuple[object, int]] = []
        # Snapshot the list (copy) since we mutate self._jobs while iterating.
        for proc, key in list(self._jobs):
            self._jobs.remove((proc, key))  # consume the entry so it can't double-report
            try:
                rc = proc.poll()  # None if still running
                if rc is None:
                    _kill_proc(proc)  # terminate the live job
                    try:
                        proc.wait(timeout=5)  # reap it; tolerate exceptions/timeout
                    except Exception:
                        pass
                    rc = -1  # killed (or never reaped) => report -1
            except Exception:
                rc = -1  # poll/kill/wait failed — treat as failed job
            outcomes.append((key, rc))
        return outcomes

    def wait_all(self, timeout: float = 3 * 3600) -> list[tuple]:
        """Wait for every tracked job (concurrent); return [(key, returncode)] in insertion order.

        Polls every tracked job so a finished job returns immediately instead of
        blocking on a still-running earlier job; jobs exceeding the shared timeout
        are reported as -1 (and killed and reaped, never left running).
        """
        if not self._jobs:
            return []  # nothing tracked — fast path, no deadline/sleep needed
        deadline = time.monotonic() + timeout  # monotonic clock: immune to wall-clock jumps
        pending = list(self._jobs)
        self._jobs = []  # consume: jobs must not be double-counted/waited again
        # Key pending jobs by proc id so outcomes can be recorded without
        # depending on object identity/mutability.
        remaining = {id(proc): (proc, key) for proc, key in pending}
        outcomes: dict[int, tuple[object, int]] = {}  # pid -> (key, rc)
        insertion_order = []
        for proc, key in pending:
            insertion_order.append((id(proc), key))  # remember original insertion order
        while remaining:
            for pid, (proc, key) in list(remaining.items()):
                try:
                    rc = proc.poll()  # cheap nonblocking check first
                except Exception:
                    rc = -1  # polling failed — count as failed, drop from remaining
                if rc is not None:
                    del remaining[pid]
                    outcomes[pid] = (key, rc)
            if not remaining:
                break  # all jobs done — exit promptly
            if time.monotonic() >= deadline:
                # Shared timeout exceeded: kill and reap every still-running job.
                for proc, key in list(remaining.values()):
                    _kill_proc(proc)
                    try:
                        proc.wait(timeout=5)  # best-effort reap
                    except Exception:
                        pass
                    outcomes[id(proc)] = (key, -1)
                break
            time.sleep(0.1)  # poll cadence — avoids busy-spin while jobs run
        # Re-emit outcomes in the caller's original insertion order (dict order
        # would reflect completion order, which callers don't want).
        return [outcomes[pid] for pid, _ in insertion_order if pid in outcomes]


def wait_with_progress(tracker: EpubJobTracker, on_done=None, kill_on_cancel: bool = False) -> list:
    """Wait for all tracked jobs; report per-job outcomes to on_done(key, rc).

    kill_on_cancel=True: kill+reap immediately (GUI Cancel path) instead of
    waiting out the shared deadline. on_done is optional and called for every
    outcome in completion order. Return value is the full [(key, rc), ...] list.
    """
    outcomes = tracker.kill_all() if kill_on_cancel else tracker.wait_all()
    for key, rc in outcomes:
        if on_done is not None:
            on_done(key, rc)
    return outcomes
