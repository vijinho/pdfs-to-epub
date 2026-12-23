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
from pathlib import Path

PROGRESS_FILE = ".progress.json"
VALID_STATUSES = {"pending", "done", "failed"}


def load_progress(output_dir: Path) -> dict:
    """Load the .progress.json file (or an empty dict)."""
    path = Path(output_dir) / PROGRESS_FILE
    try:
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("pdfs"), dict):
                return {k: v for k, v in data["pdfs"].items() if v in VALID_STATUSES}
    except Exception:
        pass
    return {}


def save_progress(output_dir: Path, pdfs: dict) -> None:
    """Save the .progress.json file."""
    path = Path(output_dir) / PROGRESS_FILE
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"pdfs": pdfs}, indent=2), encoding="utf-8")
    except Exception:
        pass


def set_status(output_dir: Path, key: str, status: str) -> None:
    """Update one PDF's status and save."""
    if status not in VALID_STATUSES:
        return
    pdfs = load_progress(output_dir)
    pdfs[key] = status
    save_progress(output_dir, pdfs)
