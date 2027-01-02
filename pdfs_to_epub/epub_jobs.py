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
import threading
import time
from collections.abc import Callable
from pathlib import Path

from .paths import epub_exists_nonempty
from .subprocess_utils import run_text

# Roadmap 136/150: the bound on concurrent EPUB builds during a run — the
# size of the worker-side handoff semaphore (the GUI's roadmap-136 shape,
# ported to the CLI's --epub-inline mode). The EPUB build (CPU-bound
# pandoc) overlaps the remaining books' OCR (GPU-bound); this bound keeps
# completed books from piling up concurrent builds. Small and fixed: a
# settings key would add surface without a measured need. Canonical home —
# gui/worker.py and pdfs_to_epub/run_state.py import it from here.
EPUB_BUILD_CONCURRENCY = 2


def _kill_proc(proc: subprocess.Popen[bytes] | None) -> None:
    """Best-effort kill of a background job (tolerate already-exited processes)."""
    if proc is None:
        return
    try:
        proc.kill()  # terminate the process; no-op if it already exited
    except Exception:
        pass  # already dead/exited — nothing to do; callers must not crash on kill


def launch_epub_job(md_file: Path, epub_file: Path, strict_epub: bool = False,
                    cover: Path | None = None, force: bool = False
                    ) -> tuple[subprocess.Popen[bytes] | None, str]:
    """Launch a background EPUB build; skip when the EPUB already exists non-empty.

    ``force`` bypasses the exists-skip (roadmap 85 --reconvert: queued sources
    overwrite in place — the build's own mtime freshness check still guards
    against rebuilding a fresh EPUB when the Markdown was not rewritten).

    Returns (Popen, "launched") or (None, "skipped"). Callers that need to
    distinguish "already built" from "spawned" use the status directly.
    """
    if not force and epub_exists_nonempty(epub_file):
        return None, "skipped"
    proc = make_epub_job(md_file, epub_file, strict_epub, cover=cover)
    return proc, "launched"


def make_epub_job(md_file: Path, epub_file: Path, strict_epub: bool = False,
                  cover: Path | None = None) -> subprocess.Popen[bytes]:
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
        # Keys are caller labels: the CLI/run_state pass str (rel_path), the GUI
        # passes its Path (epub_file) — both accepted, both reported verbatim.
        self._jobs: list[tuple[subprocess.Popen[bytes], str | Path]] = []

    def __len__(self) -> int:
        """Number of live (unwaited) jobs."""
        return len(self._jobs)

    def add(self, proc: subprocess.Popen[bytes], key: str | Path) -> None:
        """Register a Popen so wait_all/kill_all can track it."""
        # Store the key alongside the proc so outcomes can be attributed to the
        # caller's label (CLI rel_path / GUI epub_file name), not the process.
        self._jobs.append((proc, key))

    def kill_all(self) -> list[tuple[str | Path, int]]:
        """Abort every tracked job (non-blocking) and report outcomes.

        A job that already exited keeps its return code; a live job is
        killed and reported as rc=-1.
        """
        outcomes: list[tuple[str | Path, int]] = []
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

    def wait_all(self, timeout: float = 3 * 3600,
                 is_stopped: Callable[[], bool] | None = None) -> list[tuple[str | Path, int]]:
        """Wait for every tracked job (concurrent); return [(key, returncode)] in insertion order.

        Polls every tracked job so a finished job returns immediately instead of
        blocking on a still-running earlier job; jobs exceeding the shared timeout
        are reported as -1 (and killed and reaped, never left running).
        B106: is_stopped given (the CLI's stop probe) — a stop request aborts
        the wait; the remainder is killed+reaped and reported -1 (the kill_all
        semantics), so nothing is orphaned when the run stops.
        """
        if not self._jobs:
            return []  # nothing tracked — fast path, no deadline/sleep needed
        deadline = time.monotonic() + timeout  # monotonic clock: immune to wall-clock jumps
        pending = list(self._jobs)
        self._jobs = []  # consume: jobs must not be double-counted/waited again
        # Key pending jobs by proc id so outcomes can be recorded without
        # depending on object identity/mutability.
        remaining = {id(proc): (proc, key) for proc, key in pending}
        outcomes: dict[int, tuple[str | Path, int]] = {}  # pid -> (key, rc)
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
            if is_stopped is not None and is_stopped():
                # B106: stop requested — abort the wait; kill+reap every
                # still-running job (the kill_all semantics: rc=-1).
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


def wait_with_progress(tracker: EpubJobTracker,
                       on_done: Callable[[str | Path, int], None] | None = None,
                       kill_on_cancel: bool = False,
                       is_stopped: Callable[[], bool] | None = None) -> list[tuple[str | Path, int]]:
    """Wait for all tracked jobs; report per-job outcomes to on_done(key, rc).

    kill_on_cancel=True: kill+reap immediately (GUI Cancel path) instead of
    waiting out the shared deadline. is_stopped given (CLI, B106): the wait
    aborts on a stop request — the remainder is killed+reaped (the kill_all
    semantics) so nothing is orphaned. on_done is optional and called for every
    outcome in completion order. Return value is the full [(key, rc), ...] list.
    """
    outcomes = tracker.kill_all() if kill_on_cancel else tracker.wait_all(is_stopped=is_stopped)
    for key, rc in outcomes:
        if on_done is not None:
            on_done(key, rc)
    return outcomes


# Bounded retry policy for failed EPUB builds (B7 behaviour, item 25;
# roadmap 92 cooldown): 1 retry with a 10s backoff — a persistently failing
# build is deferred after 2 consecutive in-run failures (the initial build
# failure + the retry failure) and re-attempted at the next resume, composing
# with item 88's cross-resume cap via the existing failure counter (untouched
# — one terminal failure event either way). Shared by CLI and GUI (both call
# sites use the default).
EPUB_RETRY_ATTEMPTS = 1
EPUB_RETRY_BACKOFF_BASE = 10


def _backoff_wait(cancel_event: threading.Event | None, seconds: float) -> bool:
    """Sleep `seconds`; return True when cancelled early.

    cancel_event given (GUI): waits on the event so Cancel interrupts the
    backoff immediately — a Cancel must never hang on a retry (B7). Without
    one (CLI): a plain sleep, returning False (no cancellation concept).
    """
    if cancel_event is not None:
        return bool(cancel_event.wait(seconds))
    time.sleep(seconds)
    return False


def _wait_one_job(proc: subprocess.Popen[bytes], cancel_event: threading.Event | None,
                  timeout: float = 3 * 3600) -> int:
    """Wait for one retry job; return its exit code (-1 on cancel/timeout).

    Poll cadence mirrors EpubJobTracker.wait_all (a finished job returns
    immediately); unlike wait_all it also honours cancel_event between polls
    and bounds the wait with a shared deadline (killing the job on expiry).
    """
    deadline = time.monotonic() + timeout
    while True:
        rc = proc.poll()
        if rc is not None:
            return rc  # job finished — report its exit code
        if cancel_event is not None and cancel_event.is_set():
            _kill_proc(proc)  # cancelled — kill and report failure
            return -1
        if time.monotonic() >= deadline:
            # Timeout: kill and best-effort reap, never leave a job running.
            _kill_proc(proc)
            try:
                proc.wait(timeout=5)
            except Exception:
                pass
            return -1
        time.sleep(0.1)  # poll cadence — avoids busy-spin while the job runs


def retry_failed_epubs(failed: list[tuple[str, Path, Path]],
                       relaunch: Callable[[str, Path, Path], subprocess.Popen[bytes] | None],
                       on_log: Callable[[str, str], None] | None = None,
                       cancel_event: threading.Event | None = None,
                       attempts: int = EPUB_RETRY_ATTEMPTS) -> list[tuple[str, bool]]:
    """Retry failed EPUB builds with bounded exponential backoff — item 25.

    One owner for the retry semantics both front ends share (previously the
    CLI's B7 loop inlined in cli.main): for each failed build, back off
    (EPUB_RETRY_BACKOFF_BASE * 2**(attempt-1) — 10s for the default single
    attempt), relaunch the build, and stop as soon as one attempt succeeds.
    Bounded by `attempts` (roadmap 92: the default is 1 — a persistently
    failing build is deferred after 2 consecutive in-run failures, the
    initial build failure + the retry failure, and re-attempted at the next
    resume; item 88's cross-resume cap is unaffected — one terminal failure
    event either way). When cancel_event is set, remaining attempts are
    abandoned and the item reports failure (the GUI's Cancel must never
    hang on retries — B7).

    Args:
        failed: [(label, md_file, epub_file)] — items whose build failed.
            label is the caller's key (CLI rel_path / GUI progress key).
        relaunch(label, md_file, epub_file) -> Popen | None: spawn the build
            fresh; None means the EPUB already exists — treated as success
            (no log, matching the CLI's historical behaviour).
        on_log(label, message): optional per-attempt logging callback; the
            owner emits the [EPUB-RETRY] / [EPUB-RETRY ✓] / [EPUB-RETRY ✗]
            messages verbatim.
        cancel_event: optional threading.Event checked before each attempt.

    Returns:
        [(label, ok)] in the order of `failed` — ok True when a retry
        succeeded (or the EPUB already exists), False when still failing.
    """
    outcomes: list[tuple[str, bool]] = []
    for label, md_file, epub_file in failed:
        ok = False
        for attempt in range(1, attempts + 1):
            if cancel_event is not None and cancel_event.is_set():
                break  # cancelled — abandon remaining attempts, report failure
            backoff = EPUB_RETRY_BACKOFF_BASE * (2 ** (attempt - 1))
            if on_log is not None:
                on_log(label, f"[EPUB-RETRY] {label} (attempt {attempt}/{attempts}) — backing off {backoff}s")
            if _backoff_wait(cancel_event, backoff):
                break  # cancelled during the backoff — abandon attempts
            proc = relaunch(label, md_file, epub_file)
            if proc is None:
                # EPUB already exists — treat as a win (no log, matches the CLI).
                ok = True
                break
            if _wait_one_job(proc, cancel_event) == 0:
                ok = True
                if on_log is not None:
                    on_log(label, f"[EPUB-RETRY ✓] {label}")
                break
        if ok:
            outcomes.append((label, True))
        else:
            if on_log is not None:
                on_log(label, f"[EPUB-RETRY ✗] {label} (still failing after {attempts} attempts)")
            outcomes.append((label, False))
    return outcomes


# Item 41: the on-complete hook's time budget. Generous by default — a TTS
# narration of a whole book can take minutes — and a hung script is warned
# about and abandoned, never allowed to block the run.
HOOK_TIMEOUT_SECONDS = 300


def run_completion_hook(script: str | Path | None, epub_file: Path | None = None,
                        md_file: Path | None = None,
                        source_pdf: Path | None = None,
                        timeout: float = HOOK_TIMEOUT_SECONDS) -> str | None:
    """Run the user's on-complete script with the output file paths (item 41).

    argv-list, no shell: ``[script, epub, md, source]`` — the script decides
    what to do with the paths (TTS narration, notification, upload). Missing
    paths are omitted (None inputs are never passed). Warn-only: returns
    warning text (one line) on any failure — script missing, not executable,
    timeout, or non-zero exit — and None on success or when no script is set;
    never raises, never blocks the run (mirrors the EPUB-retry / accelerator
    warning stance).

    Args:
        script: the user's script path (str or Path); empty/None disables.
        epub_file: the built EPUB path (optional).
        md_file: the intermediary Markdown path (optional).
        source_pdf: the source PDF path (optional).
        timeout: seconds before the script is abandoned (warn-only).

    Returns:
        Warning text on failure, None on success or disabled.
    """
    if not script:
        return None  # hook disabled — nothing to run.
    args = [str(script)]
    for p in (epub_file, md_file, source_pdf):
        if p is not None:
            args.append(str(p))
    try:
        # B43 hardening: the hook's output can carry book content; the decode
        # contract lives in subprocess_utils.run_text (cohesion pass step 7).
        proc = run_text(args, timeout)
    except FileNotFoundError:
        return f"WARNING: on-complete script not found: {script}"
    except PermissionError:
        return f"WARNING: on-complete script is not executable: {script}"
    except subprocess.TimeoutExpired:
        return f"WARNING: on-complete script timed out after {timeout:.0f}s: {script}"
    except OSError as e:
        return f"WARNING: on-complete script could not run ({e}): {script}"
    if proc.returncode != 0:
        # Surface the script's own error text (tail) so the user sees why.
        tail = (proc.stderr or proc.stdout or "").strip()
        detail = f" — {tail[-200:]}" if tail else ""
        return f"WARNING: on-complete script exited {proc.returncode}: {script}{detail}"
    return None
