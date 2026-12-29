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
     "timestamps": {"<key>": {"created_at": "<iso>", "finished_at": "<iso>"}, ...},
     "epub_done": {"<key>": true, ...}}   # key present => EPUB build succeeded

`epub_done` is the source of truth for EPUB build outcomes: a key is present
when the EPUB build succeeded, absent otherwise. It is distinct from the
`pdfs` map (which tracks OCR/metadata status); readers treat a missing key
as "legacy fallback" (existing md+epub existence check only).

Usage:
    >>> from pdfs_to_epub.progress import load_progress, set_status
    >>> load_progress(Path("output"))
    {'/abs/path/book.pdf': 'done'}
"""

import json
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from .json_utils import load_json, save_json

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
    save_json(Path(path), data)


def _read_all(output_dir: Path) -> dict:
    """Read the raw progress JSON; empty dicts on any failure.

    Returns {"pdfs": {...}, "failures": {...}} with entries validated:
    pdfs keep only keys whose value is a valid status; failures keep only
    string reasons. Tolerates a corrupt/missing file by returning empty dicts.
    """
    data = load_json(Path(output_dir) / PROGRESS_FILE, default=None)
    if isinstance(data, dict):
        _pdfs = data.get("pdfs")
        pdfs = _pdfs if isinstance(_pdfs, dict) else {}
        _failures = data.get("failures")
        failures = _failures if isinstance(_failures, dict) else {}
        _timestamps = data.get("timestamps")
        timestamps = _timestamps if isinstance(_timestamps, dict) else {}
        _epub_done = data.get("epub_done")
        epub_done = _epub_done if isinstance(_epub_done, dict) else {}
        return {
            "pdfs": {k: v for k, v in pdfs.items() if v in VALID_STATUSES},  # drop unknown statuses
            "failures": {k: str(v) for k, v in failures.items() if isinstance(v, str)},  # drop non-string reasons
            "timestamps": {k: v for k, v in timestamps.items() if isinstance(v, dict)},
            "epub_done": {k: bool(v) for k, v in epub_done.items() if isinstance(v, bool)},
        }
    return {"pdfs": {}, "failures": {}, "timestamps": {}, "epub_done": {}}


def load_progress(output_dir: Path) -> dict:
    """Load the .progress.json file (or an empty dict).

    Returns only the pdfs status mapping (key -> valid status), which is what
    the pipeline uses to decide what to skip on resume.
    """
    return _read_all(output_dir)["pdfs"]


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


def _apply_timestamps(ts: dict, status: str, now: str) -> None:
    """Apply the pending/done/failed timestamp semantics to one key's ts dict."""
    if status == "pending" and "created_at" not in ts:
        ts["created_at"] = now  # first attempt stamp
    if status in ("done", "failed"):
        ts["finished_at"] = now  # terminal stamp
    if status == "pending":
        ts.pop("finished_at", None)  # new attempt: clear stale terminal stamp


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
        _apply_timestamps(ts, status, now)
        data["pdfs"][key] = status
        if status == "failed" and reason:
            data["failures"][key] = reason  # record reason for failed PDF
        else:
            data["failures"].pop(key, None)  # clear stale reason on success/pending
        _atomic_save(Path(output_dir) / PROGRESS_FILE, data)


def load_timestamps(output_dir: Path) -> dict:
    """Load per-file {created_at, finished_at} timestamps ({key: {...}})."""
    return _read_all(output_dir)["timestamps"]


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
    return _read_all(output_dir)["failures"]


def save_failures(output_dir: Path, failures: dict) -> None:
    """Persist failure reasons (keeps the pdfs status dict intact)."""
    with _locked_progress(output_dir):
        data = _read_all(output_dir)
        data["failures"] = {k: str(v) for k, v in failures.items() if isinstance(v, str)}
        _atomic_save(Path(output_dir) / PROGRESS_FILE, data)


def load_epub_done(output_dir: Path) -> dict:
    """Load the epub_done map ({key: bool}) — keyed like the pdfs status map."""
    return dict(_read_all(output_dir)["epub_done"])


def set_epub_done(output_dir: Path, key: str, ok: bool) -> None:
    """Record whether the EPUB build succeeded for `key` (True) — or clear the
    marker when it failed/is unknown (False)."""
    with _locked_progress(output_dir):
        data = _read_all(output_dir)
        epub_done = data.get("epub_done", {})
        if ok:
            epub_done[key] = True
        else:
            epub_done.pop(key, None)
        data["epub_done"] = epub_done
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
        now = datetime.now(timezone.utc).isoformat()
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
                ts = data.setdefault("timestamps", {}).setdefault(key, {})
                _apply_timestamps(ts, self.pdfs[key], now)
            _atomic_save(self.output_dir / PROGRESS_FILE, data)
            self._dirty.clear()  # everything persisted — future saves are no-ops

    def __len__(self) -> int:
        """Number of tracked PDFs."""
        return len(self.pdfs)


def load_resume_progress(output_dir: Path) -> tuple[dict, list[str]]:
    """Load the resume map: done/pending/failed + drop stale done-keys.

    A corrupt .progress.json is treated as untracked (empty map). Done-keys
    missing finished_at are dropped from the map (and returned so the caller
    can log them) — they are treated as untracked, matching the pipeline's
    resume semantics.

    Returns (progress, stale_keys).
    """
    if progress_corrupt(output_dir):
        return {}, []
    progress = load_progress(output_dir)
    stale = stale_done_keys(output_dir, progress)
    for k in stale:
        progress.pop(k, None)
    return progress, sorted(stale)


def fresh_deliverables(md_exists: bool, epub_ok: bool, epub_done: bool | None) -> bool:
    """True when both deliverables are present and the recorded EPUB outcome is not a failure.

    epub_done=False means the last EPUB build failed — the pair is not fresh
    even when both files exist. epub_done=None (missing marker, e.g. from a
    pre-v3 writer) falls back to the existence check only. Shared by
    resolve_resume (which composes it with the done-status gate) and the GUI
    worker's resume branches — the condition used to be inlined at every site
    (cohesion pass step 2).
    """
    return md_exists and epub_ok and epub_done is not False


def epub_rebuild_due(md_exists: bool, epub_ok: bool,
                     epub_done: bool | None, status: str | None) -> bool:
    """True when Markdown exists but the EPUB is missing/stale and the file is done/untracked.

    status None = untracked but md exists. Shared by resolve_resume and the
    GUI worker's resume branches — the condition used to be inlined at every
    site (cohesion pass step 2).
    """
    return md_exists and (not epub_ok or epub_done is False) and status in ("done", None)


def resolve_resume(output_dir: Path, source_dir: Path, pdf: Path,
                   explicit_output: bool = False, status: str | None = None,
                   epub_done: bool | None = None,
                   preserve_folders: bool = True) -> dict:
    """Single owner for resume-time deliverable checks (shared by CLI + GUI).

    Returns a plain dict with md_file / epub_file / md_exists / epub_ok, plus the
    derived booleans:
      done_skip — PDFs marked done AND both deliverables present (skip).
      rebuild   — Markdown exists but EPUB missing, status in ("done", None)
                  (rebuild the EPUB only, no OCR).
    """
    from .paths import epub_exists_nonempty, epub_path_for, md_exists_nonempty, md_path_for

    pdf = Path(pdf)
    md_file = md_path_for(output_dir, source_dir, pdf, preserve_folders)
    epub_file = epub_path_for(pdf, source_dir, output_dir, explicit_output, preserve_folders)
    md_exists = md_exists_nonempty(md_file)
    epub_ok = epub_exists_nonempty(epub_file)
    # The epub_done semantics live in the predicates: False = the recorded EPUB
    # outcome was a failure (do not skip); None (missing marker, e.g. from a
    # pre-v3 writer) falls back to the md+epub existence check only.
    done_skip = status == "done" and fresh_deliverables(md_exists, epub_ok, epub_done)
    rebuild = epub_rebuild_due(md_exists, epub_ok, epub_done, status)
    return {
        "md_file": md_file,
        "epub_file": epub_file,
        "md_exists": md_exists,
        "epub_ok": epub_ok,
        "status": status,
        "epub_done": epub_done,
        "done_skip": done_skip,
        "rebuild": rebuild,
    }


def deliverables_ok(pdf: Path, source: Path, output: Path,
                     preserve_folders: bool, explicit_output: bool) -> bool:
    """True when both the Markdown and EPUB deliverables for `pdf` exist and are nonempty."""
    from .paths import epub_exists_nonempty, epub_path_for, md_exists_nonempty, md_path_for
    md = md_path_for(output, source, pdf, preserve_folders)
    epub = epub_path_for(pdf, source, output, explicit_output, preserve_folders)
    md_ok = md_exists_nonempty(md)
    epub_ok = epub_exists_nonempty(epub)
    return md_ok and epub_ok


def reconcile_progress(progress: dict, source: Path, output: Path,
                       preserve_folders: bool = True,
                       explicit_output: bool = False) -> tuple[dict, list[str]]:
    """Single pass: drop "done" marks whose deliverables are gone.

    Returns (progress, stale_keys) — `progress` has stale done-keys removed,
    and `stale_keys` lists exactly the keys that were dropped so the caller
    can log them. Uses the same md/epub existence rules as resolve_resume so
    CLI and GUI never drift (replaces the old two-step stale re-scan).
    """
    if not progress:
        return {}, []
    source = Path(source)
    keep: dict = {}
    stale: list[str] = []
    for key, st in progress.items():
        if st != "done":
            keep[key] = st
            continue
        try:
            ok = deliverables_ok(Path(key), source, output, preserve_folders, explicit_output)
        except Exception:
            ok = False
        if ok:
            keep[key] = st
        else:
            stale.append(key)
    return keep, sorted(stale)


def prune_stale(output_dir: Path, source: Path | None = None,
                preserve_folders: bool = True,
                explicit_output: bool = False) -> list[str]:
    """Drop stale "failed" entries from .progress.json at run start.

    A failed entry is stale when both deliverables for the PDF now exist
    (the previous run actually succeeded, or an external tool placed the
    files). Stale failures are removed (status + reason) so the run starts
    clean and resumes without redoing them. Returns the pruned keys.
    """
    failures = load_failures(output_dir)
    if not failures:
        return []
    pruned: list[str] = []
    with _locked_progress(output_dir):
        data = _read_all(output_dir)
        for key in list(failures):
            try:
                pdf = Path(key)
                src = Path(source) if source else Path(pdf).parent
                ok = deliverables_ok(pdf, src, output_dir, preserve_folders, explicit_output)
            except Exception:
                ok = False
            if ok:
                data["pdfs"].pop(key, None)
                data["failures"].pop(key, None)
                data.get("timestamps", {}).pop(key, None)
                data["epub_done"].pop(key, None)
                pruned.append(key)
        if pruned:
            _atomic_save(Path(output_dir) / PROGRESS_FILE, data)
    return pruned


def init_resume(output_dir: Path, source_dir: Path,
                preserve_folders: bool = True,
                explicit_output: bool = False) -> dict:
    """Run-start resume init shared by the CLI and the GUI (one sequence).

    The same three steps both front ends run before converting: prune stale
    failed entries, reconcile done-marks against the deliverables that exist
    now, and load the epub_done map. The caller keeps its own warning
    formatting; this only computes the state.

    Returns a dict: {"progress": {key: status}, "stale": [keys dropped by
    reconcile], "epub_done": {key: bool}, "corrupt": bool}.
    """
    prune_stale(output_dir, source_dir, preserve_folders, explicit_output)
    progress, stale = reconcile_progress(
        load_resume_progress(output_dir)[0], source_dir, output_dir,
        preserve_folders, explicit_output)
    epub_done = load_epub_done(output_dir)
    return {
        "progress": progress,
        "stale": stale,
        "epub_done": epub_done,
        "corrupt": progress_corrupt(output_dir),
    }
