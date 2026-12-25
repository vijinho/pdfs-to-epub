"""Per-run progress tracking for crash-resume.

A `.progress.json` file in the output folder records each PDF's status
(pending/done/failed). On a resume, PDFs marked "done" are skipped; PDFs
marked "pending" or "failed" are retried. PDFs with no status fall back to
the Markdown-existence check (current behavior).

Usage:
    >>> from pdfs_to_epub.progress import load_progress, set_status
    >>> load_progress(Path("output"))
    {'/abs/path/book.pdf': 'done'}
"""

import json
import os
from contextlib import contextmanager
from pathlib import Path

from .json_utils import load_json

PROGRESS_FILE = ".progress.json"
LOCK_FILE = ".progress.lock"
VALID_STATUSES = {"pending", "done", "failed"}


@contextmanager
def _locked_progress(output_dir: Path):
    """Hold an exclusive flock on the lock file for the duration of the block."""
    import fcntl
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    lock_path = output_dir / LOCK_FILE
    with open(lock_path, "a", encoding="utf-8") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def _atomic_save(path: Path, data: dict) -> None:
    """Write JSON atomically — tmp file + rename, so a reader never sees a partial file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    except Exception:
        import logging
        logging.getLogger(__name__).debug("atomic save failed", exc_info=True)


def _read_all(output_dir: Path) -> dict:
    """Read the raw progress JSON; empty dicts on any failure."""
    data = load_json(Path(output_dir) / PROGRESS_FILE, default=None)
    if isinstance(data, dict):
        pdfs = data.get("pdfs") if isinstance(data.get("pdfs"), dict) else {}
        failures = data.get("failures") if isinstance(data.get("failures"), dict) else {}
        return {
            "pdfs": {k: v for k, v in pdfs.items() if v in VALID_STATUSES},
            "failures": {k: str(v) for k, v in failures.items() if isinstance(v, str)},
        }
    return {"pdfs": {}, "failures": {}}


def load_progress(output_dir: Path) -> dict:
    """Load the .progress.json file (or an empty dict)."""
    data = load_json(Path(output_dir) / PROGRESS_FILE, default=None)
    if isinstance(data, dict) and isinstance(data.get("pdfs"), dict):
        return {k: v for k, v in data["pdfs"].items() if v in VALID_STATUSES}
    return {}


def save_progress(output_dir: Path, pdfs: dict) -> None:
    """Save the .progress.json file, preserving failure reasons."""
    with _locked_progress(output_dir):
        data = _read_all(output_dir)
        data["pdfs"] = dict(pdfs)
        _atomic_save(Path(output_dir) / PROGRESS_FILE, data)


def set_status(output_dir: Path, key: str, status: str, reason: str | None = None) -> None:
    """Update one PDF's status and save.

    A failed status records a short reason in the same file (under "failures");
    any other status clears a recorded reason.
    """
    if status not in VALID_STATUSES:
        return
    with _locked_progress(output_dir):
        data = _read_all(output_dir)
        data["pdfs"][key] = status
        if status == "failed" and reason:
            data["failures"][key] = reason
        else:
            data["failures"].pop(key, None)
        _atomic_save(Path(output_dir) / PROGRESS_FILE, data)


def load_failures(output_dir: Path) -> dict:
    """Load failure reasons from .progress.json ({key: reason})."""
    data = load_json(Path(output_dir) / PROGRESS_FILE, default=None)
    if isinstance(data, dict) and isinstance(data.get("failures"), dict):
        return {k: str(v) for k, v in data["failures"].items() if isinstance(v, str)}
    return {}


def save_failures(output_dir: Path, failures: dict) -> None:
    """Persist failure reasons (keeps the pdfs status dict intact)."""
    with _locked_progress(output_dir):
        data = _read_all(output_dir)
        data["failures"] = {k: str(v) for k, v in failures.items() if isinstance(v, str)}
        _atomic_save(Path(output_dir) / PROGRESS_FILE, data)


class ProgressStore:
    """One read-modify-write per status flip.

    Holds the in-memory status dict + failures map, persists once on save().
    Free functions (load_progress/set_status/...) remain as backwards-compatible
    one-shot wrappers.
    """

    def __init__(self, output_dir: Path):
        """Bind a ProgressTracker to an output dir (loads current status + failures)."""
        self.output_dir = Path(output_dir)
        self.pdfs = load_progress(self.output_dir)
        self.failures = load_failures(self.output_dir)

    def status(self, key: str) -> str | None:
        """Current status of a key, or None when untracked."""
        return self.pdfs.get(key)

    def set(self, key: str, status: str, reason: str | None = None) -> None:
        """Set a key's status (and failure reason); persists nothing — call save()."""
        if status not in VALID_STATUSES:
            return
        self.pdfs[key] = status
        if status == "failed" and reason:
            self.failures[key] = reason
        else:
            self.failures.pop(key, None)

    def save(self) -> None:
        """Flush pending status + failures to disk."""
        with _locked_progress(self.output_dir):
            _atomic_save(self.output_dir / PROGRESS_FILE, {"pdfs": self.pdfs, "failures": self.failures})

    def __len__(self) -> int:
        """Number of tracked PDFs."""
        return len(self.pdfs)
