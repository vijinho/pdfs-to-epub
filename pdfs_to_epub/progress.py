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

from pathlib import Path

from .json_utils import load_json, save_json

PROGRESS_FILE = ".progress.json"
VALID_STATUSES = {"pending", "done", "failed"}


def load_progress(output_dir: Path) -> dict:
    """Load the .progress.json file (or an empty dict)."""
    data = load_json(Path(output_dir) / PROGRESS_FILE, default=None)
    if isinstance(data, dict) and isinstance(data.get("pdfs"), dict):
        return {k: v for k, v in data["pdfs"].items() if v in VALID_STATUSES}
    return {}


def save_progress(output_dir: Path, pdfs: dict) -> None:
    """Save the .progress.json file, preserving failure reasons."""
    data = load_json(Path(output_dir) / PROGRESS_FILE, default=None)
    failures = data.get("failures", {}) if isinstance(data, dict) else {}
    save_json(Path(output_dir) / PROGRESS_FILE, {"pdfs": pdfs, "failures": failures})


def set_status(output_dir: Path, key: str, status: str, reason: str | None = None) -> None:
    """Update one PDF's status and save.

    A failed status records a short reason in the same file (under "failures");
    any other status clears a recorded reason.
    """
    if status not in VALID_STATUSES:
        return
    pdfs = load_progress(output_dir)
    pdfs[key] = status
    save_progress(output_dir, pdfs)
    failures = load_failures(output_dir)
    if status == "failed" and reason:
        failures[key] = reason
    else:
        failures.pop(key, None)
    save_failures(output_dir, failures)


def load_failures(output_dir: Path) -> dict:
    """Load failure reasons from .progress.json ({key: reason})."""
    data = load_json(Path(output_dir) / PROGRESS_FILE, default=None)
    if isinstance(data, dict) and isinstance(data.get("failures"), dict):
        return {k: str(v) for k, v in data["failures"].items() if isinstance(v, str)}
    return {}


def save_failures(output_dir: Path, failures: dict) -> None:
    """Persist failure reasons (keeps the pdfs status dict intact)."""
    data = load_json(Path(output_dir) / PROGRESS_FILE, default=None)
    if not isinstance(data, dict) or not isinstance(data.get("pdfs"), dict):
        data = {"pdfs": load_progress(output_dir), "failures": {}}
    data["failures"] = failures
    save_json(Path(output_dir) / PROGRESS_FILE, data)


class ProgressStore:
    """One read-modify-write per status flip.

    Holds the in-memory status dict + failures map, persists once on save().
    Free functions (load_progress/set_status/...) remain as backwards-compatible
    one-shot wrappers.
    """

    def __init__(self, output_dir: Path):
        self.output_dir = Path(output_dir)
        data = load_json(self.output_dir / PROGRESS_FILE, default=None)
        self.pdfs: dict = {}
        self.failures: dict = {}
        if isinstance(data, dict):
            if isinstance(data.get("pdfs"), dict):
                self.pdfs = {k: v for k, v in data["pdfs"].items() if v in VALID_STATUSES}
            if isinstance(data.get("failures"), dict):
                self.failures = {k: str(v) for k, v in data["failures"].items() if isinstance(v, str)}

    def status(self, key: str) -> str | None:
        return self.pdfs.get(key)

    def set(self, key: str, status: str, reason: str | None = None) -> None:
        if status not in VALID_STATUSES:
            return
        self.pdfs[key] = status
        if status == "failed" and reason:
            self.failures[key] = reason
        else:
            self.failures.pop(key, None)

    def save(self) -> None:
        save_json(self.output_dir / PROGRESS_FILE, {"pdfs": self.pdfs, "failures": self.failures})

    def __len__(self) -> int:
        return len(self.pdfs)
