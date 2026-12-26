"""Per-run progress tracking for crash-resume.

A `.progress.json` file in the output folder records each PDF's status
(pending/done/failed) plus a short failure reason per failed PDF. On a
resume, PDFs marked "done" are skipped; PDFs marked "pending" or "failed"
are retried. PDFs with no status fall back to the Markdown-existence check
(current behavior).

This module is the persistence layer of the pdfs-to-epub pipeline: it is
consulted by the orchestrator before each PDF is processed (to decide whether
to skip it) and after each PDF finishes (to record its status). It sits
between the pipeline's PDF-iteration logic and the output folder, providing
atomic, lock-guarded reads/writes so concurrent or resumed runs do not lose
or corrupt status.

On-disk layout (`<output_dir>/.progress.json`)::

    {"pdfs": {"<abs path or stable key>": "pending"|"done"|"failed", ...},
     "failures": {"<key>": "<short reason>", ...},
     "timestamps": {"<key>": {"created_at": "<iso>", "finished_at": "<iso>"}, ...}}

Usage:
    >>> from pdfs_to_epub.progress import load_progress, set_status
    >>> load_progress(Path("output"))
    {'/abs/path/book.pdf': 'done'}
"""

import json
import os
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from .json_utils import load_json

PROGRESS_FILE = ".progress.json"  # status/failure record kept in the output folder
LOCK_FILE = ".progress.lock"      # flock target used to serialize read-modify-write cycles


def progress_corrupt(output_dir: Path) -> bool:
    """True when .progress.json exists but is unreadable/invalid.

    Corruption is defined as: file present but not parseable JSON, or JSON
    whose top level is not a dict with a dict "pdfs" section. A missing file
    is NOT corruption (a fresh run has no file yet).
    """
    path = Path(output_dir) / PROGRESS_FILE
    if not path.exists():
        return False  # fresh output dir — nothing to corrupt
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return True  # unreadable/invalid JSON
    return not (isinstance(data, dict) and isinstance(data.get("pdfs"), dict))
VALID_STATUSES = {"pending", "done", "failed"}  # the only statuses accepted


@contextmanager
def _locked_progress(output_dir: Path):
    """Hold an exclusive flock on the lock file for the duration of the block.

    Serializes read-modify-write cycles across concurrent writers (and across
    processes sharing the output folder). The lock file lives in the output
    dir so it is created/removed alongside the progress file.
    """
    import fcntl
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)  # ensure the dir exists before opening lock
    lock_path = output_dir / LOCK_FILE
    with open(lock_path, "a", encoding="utf-8") as lock:  # "a" creates if missing
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)  # exclusive lock for the block
        try:
            yield
        finally:
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)  # always release, even on error


def _atomic_save(path: Path, data: dict) -> None:
    """Write JSON atomically — tmp file + rename, so a reader never sees a partial file.

    Uses os.replace (atomic on POSIX) so concurrent readers see either the old
    or the new file, never a torn one. Failures are logged, not raised, so a
    progress write never crashes the pipeline.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)  # ensure parent exists
    tmp = path.with_name(path.name + ".tmp")  # sibling tmp keeps rename on the same filesystem
    try:
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        os.replace(tmp, path)  # atomic swap into place
    except Exception:
        import logging
        logging.getLogger(__name__).warning("progress save failed for %s", path, exc_info=True)


def _read_all(output_dir: Path) -> dict:
    """Read the raw progress JSON; empty dicts on any failure.

    Returns {"pdfs": {...}, "failures": {...}} with entries validated:
    pdfs keep only keys whose value is a valid status; failures keep only
    string reasons. Tolerates a corrupt/missing file by returning empty dicts.
    """
    data = load_json(Path(output_dir) / PROGRESS_FILE, default=None)
    if isinstance(data, dict):
        pdfs = data.get("pdfs") if isinstance(data.get("pdfs"), dict) else {}
        failures = data.get("failures") if isinstance(data.get("failures"), dict) else {}
        timestamps = data.get("timestamps") if isinstance(data.get("timestamps"), dict) else {}
        return {
            "pdfs": {k: v for k, v in pdfs.items() if v in VALID_STATUSES},  # drop unknown statuses
            "failures": {k: str(v) for k, v in failures.items() if isinstance(v, str)},  # drop non-string reasons
            "timestamps": {k: v for k, v in timestamps.items() if isinstance(v, dict)},
        }
    return {"pdfs": {}, "failures": {}, "timestamps": {}}


def load_progress(output_dir: Path) -> dict:
    """Load the .progress.json file (or an empty dict).

    Returns only the pdfs status mapping (key -> valid status), which is what
    the pipeline uses to decide what to skip on resume.
    """
    data = load_json(Path(output_dir) / PROGRESS_FILE, default=None)
    if isinstance(data, dict) and isinstance(data.get("pdfs"), dict):
        return {k: v for k, v in data["pdfs"].items() if v in VALID_STATUSES}
    return {}


def save_progress(output_dir: Path, pdfs: dict) -> None:
    """Save the .progress.json file, preserving failure reasons.

    Under a lock, reads the current failure map and replaces only the pdfs
    dict, then atomically saves. This keeps failure reasons alive when the
    pdfs dict is rewritten wholesale.
    """
    with _locked_progress(output_dir):
        data = _read_all(output_dir)
        data["pdfs"] = dict(pdfs)  # full replacement of the pdfs section
        _atomic_save(Path(output_dir) / PROGRESS_FILE, data)


def set_status(output_dir: Path, key: str, status: str, reason: str | None = None) -> None:
    """Update one PDF's status and save.

    A failed status records a short reason in the same file (under "failures");
    any other status clears a recorded reason. Invalid statuses are a no-op.
    """
    if status not in VALID_STATUSES:
        return  # reject unknown status rather than persist it
    now = datetime.now(timezone.utc).isoformat()
    with _locked_progress(output_dir):
        data = _read_all(output_dir)
        data["timestamps"] = data.get("timestamps", {})
        ts = data["timestamps"].setdefault(key, {})
        if status == "pending" and "created_at" not in ts:
            ts["created_at"] = now  # first attempt stamp
        if status in ("done", "failed"):
            ts["finished_at"] = now  # terminal stamp
        if status == "pending":
            ts.pop("finished_at", None)  # new attempt: clear stale terminal stamp
        data["pdfs"][key] = status
        if status == "failed" and reason:
            data["failures"][key] = reason  # record reason for failed PDF
        else:
            data["failures"].pop(key, None)  # clear stale reason on success/pending
        _atomic_save(Path(output_dir) / PROGRESS_FILE, data)


def load_timestamps(output_dir: Path) -> dict:
    """Load per-file {created_at, finished_at} timestamps ({key: {...}})."""
    data = load_json(Path(output_dir) / PROGRESS_FILE, default=None)
    if isinstance(data, dict) and isinstance(data.get("timestamps"), dict):
        return {k: v for k, v in data["timestamps"].items() if isinstance(v, dict)}
    return {}


def stale_done_keys(output_dir: Path, progress: dict) -> set:
    """Return keys marked "done" with no finished_at timestamp — stale-but-done.

    A done status without a terminal timestamp is inconsistent (e.g. hand-edited
    or written by a pre-v2 writer), so the file is treated as untracked instead
    of being skipped. No stat calls needed — the timestamps are already in the
    progress file.
    """
    if not progress:
        return set()
    timestamps = load_timestamps(output_dir)
    return {k for k, st in progress.items() if st == "done" and not timestamps.get(k, {}).get("finished_at")}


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
        self.pdfs = load_progress(self.output_dir)        # in-memory status snapshot
        self.failures = load_failures(self.output_dir)    # in-memory failure-reason snapshot
        self._dirty: set[str] = set()  # keys mutated since last save(); only these are persisted

    def status(self, key: str) -> str | None:
        """Current status of a key, or None when untracked."""
        return self.pdfs.get(key)

    def set(self, key: str, status: str, reason: str | None = None) -> None:
        """Set a key's status (and failure reason); persists nothing — call save().

        Invalid statuses are ignored (no silent corruption). A failed status
        records `reason`; any other status clears any recorded reason.
        """
        if status not in VALID_STATUSES:
            return
        self.pdfs[key] = status
        self._dirty.add(key)  # remember for save()
        if status == "failed" and reason:
            self.failures[key] = reason
        else:
            self.failures.pop(key, None)

    def save(self) -> None:
        """Flush pending status + failures to disk.

        Merges into the on-disk file (read under lock) so writes made by
        other writers since this store was initialized are not clobbered.
        """
        with _locked_progress(self.output_dir):
            data = _read_all(self.output_dir)  # re-read under lock: pick up concurrent changes
            for key in self._dirty:
                # Only keys this store actually mutated are overwritten; other
                # writers' flips since init survive.
                data["pdfs"][key] = self.pdfs[key]
                if self.failures.get(key):
                    data["failures"][key] = self.failures[key]
                else:
                    data["failures"].pop(key, None)  # clear stale reason for non-failed status
                # Mirror set_status timestamp semantics on the store path.
                import datetime as _dt
                ts = data.setdefault("timestamps", {}).setdefault(key, {})
                now = _dt.datetime.now(_dt.timezone.utc).isoformat()
                st = self.pdfs[key]
                if st == "pending" and "created_at" not in ts:
                    ts["created_at"] = now
                if st in ("done", "failed"):
                    ts["finished_at"] = now
                if st == "pending":
                    ts.pop("finished_at", None)
            _atomic_save(self.output_dir / PROGRESS_FILE, data)
            self._dirty.clear()  # everything persisted — future saves are no-ops

    def __len__(self) -> int:
        """Number of tracked PDFs."""
        return len(self.pdfs)
