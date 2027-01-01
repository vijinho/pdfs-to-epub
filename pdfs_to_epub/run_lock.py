"""Per-output-dir run lock.

Guards against two instances (CLI and/or GUI) converting into the same
output folder concurrently: both would race over the same .progress.json,
write the same .epub/.md outputs, and double calibre adds.

The lock is a long-lived exclusive flock on `<output_dir>/.run.lock`. It is
held for the whole run (not just progress-file updates — that is what
progress.py does). It is non-blocking: the second instance fails fast with a
clear message instead of silently racing the first.

Holding the lock requires the process to exit (CLI) or to release it
explicitly (GUI). The fd is keep-alive: do not close it until the run ends.

Roadmap 131 — stable run identity: acquiring the lock writes a one-line JSON
identity record into the file ({"pid": …, "started_at": …}), so a watchdog
identifies the primary CLI instead of pgrep-guessing among transient
subprocess pids; the pid doubles as a graceful-stop handle (kill -INT <pid>).
Clean exit REMOVES the file (release() unlinks after unlocking) — a present
file means a run is in flight, or one was killed leaving a stale pid (check
liveness with kill -0 before acting). A re-launch racing the departing
process within the unlink window can briefly hold two flocks (the old inode
plus a fresh file) — microseconds wide, accepted for the single-file scheme
the decision recorded (a new .run.pid was rejected: simpler, conflict-free).
"""

import fcntl
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

logger = logging.getLogger(__name__)

RUN_LOCK_FILE = ".run.lock"


def _write_identity(fd: Any) -> None:
    """Write the run identity (pid + UTC start time) into the held lock file.

    The fd is opened in append mode; seek(0) + truncate() empties it first,
    and the O_APPEND write then lands at offset 0. Only the lock holder
    writes, so no concurrent-writer race exists.
    """
    record = {"pid": os.getpid(),
              "started_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    fd.seek(0)
    fd.truncate()
    fd.write(json.dumps(record) + "\n")
    fd.flush()  # the fd is buffered — a concurrent reader (watchdog) must see
    # the record without waiting for the lock holder's next I/O


def read_run_identity(output_dir: Path) -> dict[str, Any] | None:
    """Read the lock file's identity record; None when absent, empty, or malformed.

    The record carries the holder's pid + started_at (roadmap 131) — a
    watchdog reads it to identify the primary CLI. The pid may be stale after
    a killed run (the file survives the kill; check liveness before acting).
    """
    path = Path(output_dir) / RUN_LOCK_FILE
    try:
        text = path.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    if not text:
        return None
    try:
        record = json.loads(text)
    except json.JSONDecodeError:
        return None
    if not isinstance(record, dict) or "pid" not in record:
        return None
    return record


class RunLock:
    """Non-blocking exclusive flock on an output folder's .run.lock."""

    def __init__(self, output_dir: Path):
        self.lock_path = Path(output_dir) / RUN_LOCK_FILE
        self._fd: Any = None

    def acquire(self) -> bool:
        """Try to take the lock. Returns True on success, False if held."""
        try:
            self.lock_path.parent.mkdir(parents=True, exist_ok=True)
            fd = open(self.lock_path, "a", encoding="utf-8")
            try:
                fcntl.flock(fd.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                fd.close()
                return False
        except OSError:
            return False
        self._fd = fd
        # Roadmap 131: record the run identity while the lock is held —
        # best-effort (a raising write never fails the acquire; the lock is
        # the guarantee, the identity is observability).
        try:
            _write_identity(fd)
        except Exception:
            logger.debug("run-identity write failed", exc_info=True)
        return True

    @property
    def held(self) -> bool:
        return self._fd is not None

    def release(self) -> None:
        """Release the lock and remove the lock file (idempotent).

        Roadmap 131: clean exit removes the file — unlock first, then unlink.
        The held-guard makes repeat calls no-ops, so a second release never
        removes a file a fresh run has since re-created. A re-launch racing
        this release within the unlink window can briefly hold two flocks (the
        old inode plus a fresh file) — microseconds wide, accepted for the
        single-file scheme the decision recorded.
        """
        if self._fd is not None:
            fd = self._fd
            self._fd = None
            try:
                fcntl.flock(fd.fileno(), fcntl.LOCK_UN)
            finally:
                fd.close()
                try:
                    self.lock_path.unlink()
                except OSError:
                    pass  # already gone (or never created) — removal is best-effort

    def __enter__(self) -> "RunLock":
        if not self.acquire():
            raise RuntimeError(f"output folder is locked by another instance: {self.lock_path}")
        return self

    def __exit__(self, *exc: object) -> Literal[False]:
        self.release()
        return False


def acquire_run_lock(output_dir: Path) -> RunLock | None:
    """Take the per-output-dir run lock; return the held lock or None if held elsewhere.

    The returned RunLock must be kept alive for the run's duration (the fd
    is what pins the flock); call .release() (or let the process exit) at the end.
    """
    lock = RunLock(output_dir)
    return lock if lock.acquire() else None
