"""Inbox watcher mode (roadmap 38) — drain-first, one-shot.

Purpose: `--inbox DIR` watches a folder for arriving PDFs and converts
everything present in a single run (drain-first per the recorded decision:
no resident process, cron-friendly; a bounded `--inbox-wait` window adds
watchdog-based arrival detection without a daemon). Failures are quarantined
out of the inbox with a fingerprint record; a re-dropped quarantined name
converts again only when its content changed.

Trust boundary (docs/dev/security.md): the watched folder is untrusted input —
filenames never reach a shell (discovery reuses find_pdfs/os.walk),
quarantine destinations stay contained under the inbox, and the
partial-file guard is tool-agnostic (size stability across two polls;
rclone's write-temp-then-rename delivery already satisfies it).

Pipeline position: beside the CLI batch path — the inbox scan filters the
PDF list the normal batch loop consumes; quarantine runs after the loop.

Usage:
    >>> from pdfs_to_epub.inbox import stable_pdfs
    >>> stable_pdfs([], 0)[0]
    []
"""

import hashlib
import json
import logging
import os
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .json_utils import atomic_replace

logger = logging.getLogger(__name__)

# Quarantine layout inside the watched folder (roadmap 38).
QUARANTINE_DIRNAME = "quarantine"
QUARANTINE_RECORD = ".quarantine.json"

# Two polls this far apart decide size stability (decision (b): tool-agnostic).
# The poll COUNT is explicit in stable_pdfs (B68); the spacing is the only
# wall-clock input — tests zero it by patching this constant, never by
# mutating fixtures inside a fake sleep.
_STABILITY_POLL_S = 0.5


def _size(p: Path) -> int | None:
    """File size in bytes, or None when the file is gone/unreadable (raced delivery)."""
    try:
        return p.stat().st_size
    except OSError:
        return None


def _now() -> str:
    """UTC timestamp for the quarantine record (second precision)."""
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def quarantine_dir(source: Path) -> Path:
    """The inbox's quarantine folder: <source>/quarantine."""
    return Path(source) / QUARANTINE_DIRNAME


def is_quarantined(pdf: Path, source: Path) -> bool:
    """True when the path sits inside the quarantine folder (excluded from scans)."""
    try:
        return Path(pdf).resolve().is_relative_to(quarantine_dir(source).resolve())
    except OSError:
        return False


def stable_pdfs(pdfs: list[Path],
                poll_s: float | None = None,
                polls: int = 2) -> tuple[list[Path], list[Path]]:
    """Split PDFs into size-stable and still-changing (the partial-file guard).

    Stability = size unchanged across `polls` polls spaced `poll_s` apart —
    the verdict is driven by the poll count, never by wall-clock timing or a
    sleep side effect (B68). `poll_s` None resolves _STABILITY_POLL_S at call
    time (the patchable seam tests use to zero the spacing). Tool-agnostic
    (decision (b)): rclone's temp-then-rename delivery already satisfies it.
    A file that raced away (missing at any poll) counts as unstable and is
    picked up by the next run. Returns (stable, unstable).
    """
    if not pdfs:
        return [], []
    if poll_s is None:
        poll_s = _STABILITY_POLL_S
    sizes = [{p: _size(p) for p in pdfs}]
    for _ in range(max(polls - 1, 0)):
        if poll_s > 0:
            time.sleep(poll_s)
        sizes.append({p: _size(p) for p in pdfs})
    stable: list[Path] = []
    unstable: list[Path] = []
    for p in pdfs:
        first = sizes[0][p]
        if first is not None and all(s[p] == first for s in sizes):
            stable.append(p)
        else:
            unstable.append(p)
    return stable, unstable


def content_fingerprint(pdf: Path) -> dict[str, Any]:
    """{size, mtime, sha256} of a file — the re-drop comparison basis (decision (b))."""
    h = hashlib.sha256()
    with open(pdf, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    st = pdf.stat()
    return {"size": st.st_size, "mtime": st.st_mtime, "sha256": h.hexdigest()}


def load_record(qdir: Path) -> dict[str, Any]:
    """Load the quarantine record ({rel: fingerprint + reason}); {} when absent or corrupt.

    A corrupt record never breaks the run — the inbox falls back to
    "no known quarantined names" (re-drops convert again, the safe direction).
    """
    path = Path(qdir) / QUARANTINE_RECORD
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        logger.debug("quarantine record unreadable: %s", path, exc_info=True)
        return {}
    return data if isinstance(data, dict) else {}


def save_record(qdir: Path, record: dict[str, Any]) -> None:
    """Save the quarantine record atomically (temp + rename, same folder).

    Delegates the tmp+rename mechanics to json_utils.atomic_replace; this site
    keeps its with_suffix(".tmp") convention, its sorted indent=1 payload, and
    its raise-on-failure policy (no swallow — the caller handles errors).
    """
    qdir = Path(qdir)
    path = qdir / QUARANTINE_RECORD
    atomic_replace(path.with_suffix(".tmp"), path,
                   json.dumps(record, indent=1, sort_keys=True) + "\n", mkdir=True)


def content_changed(pdf: Path, rec: dict[str, Any]) -> bool:
    """True when the file differs from its quarantine record entry.

    Content identity is size + sha256; mtime is recorded as an aid but not
    required — a re-drop copy resets mtime while preserving content, and the
    re-drop policy ("converts again only if its content changed") is about
    content, not timestamps. An empty/absent record counts as changed.
    """
    if not rec:
        return True
    now = content_fingerprint(pdf)
    # bool() pins the contract: the record values are untyped JSON (Any), so
    # the comparisons type as Any to mypy while being bool at runtime.
    return bool(now["size"] != rec.get("size")
                or now["sha256"] != rec.get("sha256"))


def quarantine_pdf(pdf: Path, source: Path, reason: str) -> dict[str, Any]:
    """Move a failed PDF into the quarantine folder and record its fingerprint.

    Returns the report entry {"rel", "reason", "action", size, mtime,
    sha256}. Destination stays contained under <source>/quarantine (the inbox
    is untrusted — a pathological relative path cannot escape); an existing
    quarantined name is superseded by the newer failure.
    """
    pdf = Path(pdf)
    source = Path(source)
    rel = str(pdf.relative_to(source))
    qdir = quarantine_dir(source)
    qdir.mkdir(parents=True, exist_ok=True)
    dest = qdir / rel
    # Containment guard (trust boundary): refuse a destination outside qdir.
    if not dest.resolve().is_relative_to(qdir.resolve()):
        raise ValueError(f"quarantine path escapes {qdir}: {dest}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    os.replace(pdf, dest)  # atomic; supersedes an existing quarantined name
    fp = content_fingerprint(dest)
    record = load_record(qdir)
    record[rel] = {**fp, "reason": reason, "ts": _now()}
    save_record(qdir, record)
    return {"rel": rel, "reason": reason, "action": "quarantined", **fp}


def apply_inbox_policy(pdfs: list[Path], source: Path) -> tuple[list[Path], list[dict[str, Any]]]:
    """Filter the scanned inbox list through the inbox policies (roadmap 38).

    Returns (convert_list, notes):
    - the quarantine folder is excluded (quarantined files are not re-scanned);
    - the size-stability guard skips still-changing files (the next run picks
      them up — one-shot semantics);
    - the re-drop policy: a PDF matching a quarantined name converts again
      only when its content changed (size+sha256); an unchanged re-drop is
      removed from the inbox (the quarantined copy stands) with a note.

    Notes carry {"rel", "note", "reason"} for the CLI report.
    """
    source = Path(source)
    record = load_record(quarantine_dir(source))
    in_box = [p for p in pdfs if not is_quarantined(p, source)]
    stable, unstable = stable_pdfs(in_box)
    convert: list[Path] = []
    notes: list[dict[str, Any]] = []
    for p in unstable:
        notes.append({"rel": str(p.relative_to(source)),
                      "note": "still changing — skipped (next run picks it up)",
                      "reason": "partial file"})
    for p in stable:
        rel = str(p.relative_to(source))
        rec = record.get(rel)
        if rec is not None and not content_changed(p, rec):
            # Unchanged re-drop — the quarantined copy stands; remove the
            # duplicate from the inbox so it stops bouncing between runs.
            try:
                p.unlink()
            except OSError:
                logger.debug("unchanged re-drop removal failed: %s", p, exc_info=True)
                notes.append({"rel": rel, "note": "unchanged re-drop — removal failed",
                              "reason": rec.get("reason", "")})
                continue
            notes.append({"rel": rel,
                          "note": f"unchanged re-drop — stays quarantined ({rec.get('reason', 'quarantined')})",
                          "reason": rec.get("reason", "")})
            continue
        convert.append(p)
    return convert, notes


def observe_arrivals(inbox: Path, wait_s: int,
                     on_arrival: Callable[[str], None] | None = None) -> int:
    """Bounded observation window (roadmap 38): collect arrivals, then exit.

    `--inbox-wait N` semantics: observe for up to N seconds; PDF arrivals are
    reported through `on_arrival(rel)` (best-effort, may be None); the drain
    that follows converts everything present, arrivals during the window
    included. Detection is the watchdog Observer (decision (b): inotify/
    FSEvents/kqueue — no hand-rolled backends); a missing watchdog falls back
    to polling the folder. Returns the number of PDF arrivals seen.
    """
    inbox = Path(inbox)
    try:
        from watchdog.events import FileSystemEvent, PatternMatchingEventHandler
        from watchdog.observers import Observer
    except ImportError:
        logger.debug("watchdog absent — falling back to polling")
        return _observe_polling(inbox, wait_s, on_arrival)

    class _PdfArrivalHandler(PatternMatchingEventHandler):
        """Counts PDF arrivals; patterns restrict events to *.pdf files.

        watchdog 7.x requires an EventHandler object (a bare function loses
        its dispatch), so the counter lives on the instance.
        """

        def __init__(self, counter: list[int],
                     on_arrival: Callable[[str], None] | None) -> None:
            """Wire the shared counter list and the optional reporting callback."""
            super().__init__(patterns=["*.pdf"], ignore_directories=True)
            self._counter = counter
            self._on_arrival = on_arrival

        def dispatch(self, event: FileSystemEvent) -> None:
            """Count one PDF event and report it (best-effort callback)."""
            self._counter[0] += 1
            path = getattr(event, "dest_path", None) or getattr(event, "src_path", "")
            if self._on_arrival is not None:
                try:
                    self._on_arrival(Path(path).name)
                except Exception:
                    logger.debug("on_arrival callback failed", exc_info=True)

    counter = [0]
    stop = threading.Event()
    observer = Observer()
    observer.schedule(_PdfArrivalHandler(counter, on_arrival), str(inbox), recursive=True)
    observer.start()
    try:
        stop.wait(wait_s)
    finally:
        observer.stop()
        observer.join(timeout=10)
    return counter[0]


def _observe_polling(inbox: Path, wait_s: int,
                     on_arrival: Callable[[str], None] | None) -> int:
    """Polling fallback for the observation window (watchdog absent).

    Counts new stable PDFs appearing under `inbox` every _STABILITY_POLL_S
    until `wait_s` elapses; the same return contract as observe_arrivals.
    """
    inbox = Path(inbox)
    seen = 0
    known = {p.name for p in inbox.rglob("*.pdf")} if inbox.exists() else set()
    deadline = time.monotonic() + wait_s
    while time.monotonic() < deadline:
        time.sleep(_STABILITY_POLL_S)
        current = {p.name for p in inbox.rglob("*.pdf")} if inbox.exists() else set()
        for name in sorted(current - known):
            seen += 1
            if on_arrival is not None:
                try:
                    on_arrival(name)
                except Exception:
                    logger.debug("on_arrival callback failed", exc_info=True)
        known = current
    return seen


def format_quarantine_report(entries: list[dict[str, Any]]) -> str:
    """Human report over quarantine/re-drop notes — the test-pinned shape.

    Shape: "Quarantined N file(s):" header followed by one
    "  <rel> — <note>" line per entry (entries: {"rel", "note"} or
    {"rel", "reason"}). Empty input → "" (the caller skips the section).
    """
    if not entries:
        return ""
    lines = [f"Quarantined {len(entries)} file(s):"]
    for e in entries:
        detail = e.get("note") or e.get("reason") or "quarantined"
        lines.append(f"  {e['rel']} — {detail}")
    return "\n".join(lines)