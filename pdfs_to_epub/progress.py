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
    """Save the .progress.json file."""
    save_json(Path(output_dir) / PROGRESS_FILE, {"pdfs": pdfs})


def set_status(output_dir: Path, key: str, status: str) -> None:
    """Update one PDF's status and save."""
    if status not in VALID_STATUSES:
        return
    pdfs = load_progress(output_dir)
    pdfs[key] = status
    save_progress(output_dir, pdfs)
