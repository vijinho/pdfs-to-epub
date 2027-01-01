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
"""

import fcntl
from pathlib import Path
from typing import Any, Literal

RUN_LOCK_FILE = ".run.lock"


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
        return True

    @property
    def held(self) -> bool:
        return self._fd is not None

    def release(self) -> None:
        """Release the lock (idempotent). Safe to call when not held."""
        if self._fd is not None:
            try:
                fcntl.flock(self._fd.fileno(), fcntl.LOCK_UN)
            finally:
                self._fd.close()
                self._fd = None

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
