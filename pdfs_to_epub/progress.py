"""Per-run progress tracking for crash-resume.

A `.progress.json` file in the output folder records each PDF's status
(pending/converted/done/failed/retries-exhausted/abandoned/deferred) plus a
short failure reason per failed PDF. On a resume, PDFs marked "done" are
skipped; PDFs marked "pending" or "failed" are retried; PDFs marked
"converted" (the roadmap-124 live mid-run signal — the OCR finished, the
drain has not built the EPUB yet) take the rebuild branch (EPUB only, no
re-OCR) instead of a full re-convert; PDFs marked
"retries-exhausted"
(the roadmap 88 cross-resume retry cap) are skipped for good; PDFs marked
"abandoned" (the roadmap 89 wall-time cap) are deferred unless the current
cap is strictly higher than the one recorded in `abandon_caps`. PDFs with no
status fall back to the Markdown-existence check (current behavior).

This module is the persistence layer of the pdfs-to-epub pipeline: it is
consulted by the orchestrator before each PDF is processed (to decide whether
to skip it) and after each PDF finishes (to record its status). It sits
between the pipeline's PDF-iteration logic and the output folder, providing
atomic, lock-guarded reads/writes so concurrent or resumed runs do not lose
or corrupt status.

On-disk layout (`<output_dir>/.progress.json`)::

    {"pdfs": {"<source-relative key>": "pending"|"converted"|"done"|"failed"|"retries-exhausted"|"abandoned"|"deferred", ...},
     "failures": {"<key>": "<short reason>", ...},
     "timestamps": {"<key>": {"created_at": "<iso>", "converted_at": "<iso>", "finished_at": "<iso>"}, ...},
     "epub_done": {"<key>": true, ...},   # key present => EPUB build succeeded
     "page_counts": {"<key>": {"pages": <int>, "size": <int>, "mtime": <int>} | <int>, ...},
                                          # page-count cache for --order pages — roadmap 127:
                                          # entries carry the measured file's size + mtime
                                          # (st_mtime_ns) for invalidation; legacy int entries
                                          # (pre-127) read unverified — they re-probe once
     "retry_attempts": {"<key>": <int>, ...},  # terminal-failure counter (roadmap 88)
     "abandon_caps": {"<key>": <float>, ...}}  # wall-time cap that abandoned each
                                           # book (roadmap 89) — measured once, reused

Keys are source-relative paths (roadmap 64 — portable across hosts: the same
library resumed under a different source root still matches its done marks).
Legacy files keyed by absolute paths still read: lookups try the relative
key first and fall back to the absolute path (`map_get`), and `init_resume`
rewrites absolute keys under the source root to the relative form on the
first run (a save happens only when something changed). Keys outside the
source root (hand-written or degenerate) keep their absolute form untouched.

`epub_done` is the source of truth for EPUB build outcomes: a key is present
when the EPUB build succeeded, absent otherwise. It is distinct from the
`pdfs` map (which tracks OCR/metadata status); readers treat a missing key
as "legacy fallback" (existing md+epub existence check only).

Usage:
    >>> from pdfs_to_epub.progress import load_progress, set_status
    >>> load_progress(Path("output"))
    {'Author/Book (123).pdf': 'done'}
"""

import json
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, cast

from .json_utils import load_json, save_json

logger = logging.getLogger(__name__)

PROGRESS_FILE = ".progress.json"  # status/failure record kept in the output folder
LOCK_FILE = ".progress.lock"      # flock target used to serialize read-modify-write cycles


def rel_key(pdf: Path, source: Path) -> str:
    """Source-relative key for `pdf` — the portable resume key (roadmap 64).

    Relative to `source` when `pdf` is under it; the absolute path otherwise
    (a degenerate source root degrades the key to the legacy form instead of
    raising). Deterministic: the same (pdf, source) pair always yields the
    same key, which is what makes writes and lookups agree.
    """
    try:
        return str(Path(pdf).relative_to(Path(source)))
    except ValueError:
        return str(Path(pdf))


def map_get(mapping: dict[str, Any], pdf: Path, source: Path) -> Any:
    """Read `mapping` for `pdf`: relative key first, absolute-path fallback.

    New writers store source-relative keys (portable across hosts — roadmap
    64); legacy files store absolute paths, which still match on the host
    that wrote them. Relative-first keeps the migrated form authoritative
    when both forms are present.
    """
    hit = mapping.get(rel_key(pdf, source))
    if hit is None:
        return mapping.get(str(pdf))
    return hit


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
VALID_STATUSES = {"pending", "converted", "done", "failed", "retries-exhausted",
                  "abandoned", "deferred"}  # the only statuses accepted
# "converted" (roadmap 124) is the LIVE mid-run signal: the book's OCR
# finished (the worker writes it at dispatch completion) but the drain has
# not built the EPUB yet — monitoring-only, never a resume-skip status (the
# skip stays keyed off "done" + deliverables). The drain's handle() flips it
# to "done" when the EPUB lands.


@contextmanager
def _locked_progress(output_dir: Path) -> Iterator[None]:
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


def _atomic_save(path: Path, data: dict[str, Any], *, fsync: bool = False) -> None:
    """Write JSON atomically — tmp file + rename, so a reader never sees a partial file.

    Uses os.replace (atomic on POSIX) so concurrent readers see either the old
    or the new file, never a torn one. Failures are logged, not raised, so a
    progress write never crashes the pipeline. ``fsync`` (roadmap 121) opts
    into crash durability — the done-mark writers (set_status / set_epub_done)
    set it; the cheap-to-rewrite family (page counts, failures, retries)
    does not.
    """
    save_json(Path(path), data, fsync=fsync)


def _read_all(output_dir: Path) -> dict[str, Any]:
    """Read the raw progress JSON; empty dicts on any failure.

    Returns {"pdfs": {...}, "failures": {...}} with entries validated:
    pdfs keep only keys whose value is a valid status; failures keep only
    string reasons; page_counts keep only a legacy int or a roadmap-127
    dict ({"pages", "size", "mtime"} ints — a stale entry re-probes once;
    bools dropped — JSON true/false is neither a count nor a timestamp);
    retry_attempts keep only int values (bools dropped — JSON true/false is
    neither an attempt count); abandon_caps keeps only numeric caps
    (roadmap 89). Tolerates a corrupt/missing file by returning empty
    dicts. Every writer round-trips
    through this, so a section listed here survives every save (roadmap 70:
    page_counts must not be dropped by the status/epub_done writers; roadmap
    88: retry_attempts likewise; roadmap 89: abandon_caps likewise).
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
        _page_counts = data.get("page_counts")
        page_counts = _page_counts if isinstance(_page_counts, dict) else {}
        _retry_attempts = data.get("retry_attempts")
        retry_attempts = _retry_attempts if isinstance(_retry_attempts, dict) else {}
        _abandon_caps = data.get("abandon_caps")
        abandon_caps = _abandon_caps if isinstance(_abandon_caps, dict) else {}
        return {
            "pdfs": {k: v for k, v in pdfs.items() if v in VALID_STATUSES},  # drop unknown statuses
            "failures": {k: str(v) for k, v in failures.items() if isinstance(v, str)},  # drop non-string reasons
            "timestamps": {k: v for k, v in timestamps.items() if isinstance(v, dict)},
            "epub_done": {k: bool(v) for k, v in epub_done.items() if isinstance(v, bool)},
            "page_counts": {k: v for k, v in page_counts.items()
                            if _valid_page_count_entry(v)},  # drop malformed entries (roadmap 127)
            "retry_attempts": {k: v for k, v in retry_attempts.items()
                               if isinstance(v, int) and not isinstance(v, bool)},  # drop non-int counts
            "abandon_caps": {k: v for k, v in abandon_caps.items()
                             if isinstance(v, (int, float)) and not isinstance(v, bool)},  # drop non-numeric caps
        }
    return {"pdfs": {}, "failures": {}, "timestamps": {}, "epub_done": {},
            "page_counts": {}, "retry_attempts": {}, "abandon_caps": {}}


def load_progress(output_dir: Path) -> dict[str, str]:
    """Load the .progress.json file (or an empty dict).

    Returns only the pdfs status mapping (key -> valid status), which is what
    the pipeline uses to decide what to skip on resume.
    """
    # _read_all validated every status value; the cast records that invariant.
    return cast(dict[str, str], _read_all(output_dir)["pdfs"])


def save_progress(output_dir: Path, pdfs: dict[str, str]) -> None:
    """Save the .progress.json file, preserving failure reasons.

    Under a lock, reads the current failure map and replaces only the pdfs
    dict, then atomically saves. This keeps failure reasons alive when the
    pdfs dict is rewritten wholesale.
    """
    with _locked_progress(output_dir):
        data = _read_all(output_dir)
        data["pdfs"] = dict(pdfs)  # full replacement of the pdfs section
        _atomic_save(Path(output_dir) / PROGRESS_FILE, data)


def _apply_timestamps(ts: dict[str, str], status: str, now: str) -> None:
    """Apply the pending/converted/done/failed/terminal timestamp semantics to one key's ts dict."""
    if status == "pending" and "created_at" not in ts:
        ts["created_at"] = now  # first attempt stamp
    if status == "converted":
        ts["converted_at"] = now  # live OCR-completion stamp (roadmap 124)
    if status in ("done", "failed", "retries-exhausted", "abandoned"):
        ts["finished_at"] = now  # terminal stamp (abandoned ends this attempt — roadmap 89)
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
        # Roadmap 121: the status write carries the done mark (and the
        # failed/pending transitions) — the resume predicate reads it back,
        # so a crash must not roll the commit back. Once per book per state
        # transition, so the fsync cost is negligible against OCR time.
        _atomic_save(Path(output_dir) / PROGRESS_FILE, data, fsync=True)


def load_timestamps(output_dir: Path) -> dict[str, dict[str, str]]:
    """Load per-file {created_at, converted_at, finished_at} timestamps ({key: {...}})."""
    # _read_all kept only dict values; the cast records that invariant.
    return cast(dict[str, dict[str, str]], _read_all(output_dir)["timestamps"])


def stale_done_keys(output_dir: Path, progress: dict[str, str]) -> set[str]:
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


def load_failures(output_dir: Path) -> dict[str, str]:
    """Load failure reasons from .progress.json ({key: reason})."""
    # _read_all kept only string reasons; the cast records that invariant.
    return cast(dict[str, str], _read_all(output_dir)["failures"])


def save_failures(output_dir: Path, failures: dict[str, str]) -> None:
    """Persist failure reasons (keeps the pdfs status dict intact)."""
    with _locked_progress(output_dir):
        data = _read_all(output_dir)
        data["failures"] = {k: str(v) for k, v in failures.items() if isinstance(v, str)}
        _atomic_save(Path(output_dir) / PROGRESS_FILE, data)


def load_epub_done(output_dir: Path) -> dict[str, bool]:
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
        # Roadmap 121: the EPUB outcome marker is a resume predicate (the
        # rebuild/skip decision reads it back) — crash durability.
        _atomic_save(Path(output_dir) / PROGRESS_FILE, data, fsync=True)


def _valid_page_count_entry(v: Any) -> bool:
    """True for a valid cached page-count entry (roadmap 127).

    A legacy int (pre-127 — no invalidation metadata; readers treat it as
    unverified and re-probe once) or a complete dict carrying int
    pages/size/mtime. Bools are dropped (JSON true/false is neither a count
    nor a timestamp); incomplete dicts are dropped — an entry without
    metadata re-probes anyway.
    """
    def _is_int(x: Any) -> bool:
        return isinstance(x, int) and not isinstance(x, bool)

    if isinstance(v, int):
        return not isinstance(v, bool)
    if isinstance(v, dict):
        return all(_is_int(v.get(k)) for k in ("pages", "size", "mtime"))
    return False


def load_page_counts(output_dir: Path) -> dict[str, Any]:
    """Load the page-count cache ({key: int | {pages, size, mtime}}) — the
    --order pages source (roadmap 70; roadmap 127 invalidation metadata).

    Keys are source-relative (roadmap 64 convention — portable across hosts;
    legacy absolute keys still read via ``map_get``); values are validated by
    ``_read_all`` (a legacy int reads unverified — ``page_counts_for``
    re-probes it once and upgrades). A missing/corrupt file yields an empty
    cache.
    """
    return dict(_read_all(output_dir)["page_counts"])


def page_count_value(entry: Any) -> int | None:
    """The int page count from a cache entry (roadmap 127 shape owner).

    Entries are a legacy int (pre-127) or a dict carrying
    {"pages", "size", "mtime"} — this extracts the usable count for display
    consumers (the GUI's " · N pp" annotation). None when the entry carries
    no usable count (malformed dict, bool, string); readers never crash on
    an unexpected shape.
    """
    if isinstance(entry, dict):
        v = entry.get("pages")
        if isinstance(v, int) and not isinstance(v, bool):
            return v
        return None
    if isinstance(entry, int) and not isinstance(entry, bool):
        return entry
    return None


def save_page_counts(output_dir: Path, counts: dict[str, Any]) -> None:
    """Merge page-count entries into the cache (every other section kept).

    Under a lock, reads the current file and updates only the page_counts
    section with the given entries (a later measurement wins); the status,
    timestamp and epub_done sections survive the rewrite. Values are legacy
    ints or roadmap-127 dicts ({"pages", "size", "mtime"}); malformed entries
    are dropped by the same validation ``_read_all`` applies.
    """
    with _locked_progress(output_dir):
        data = _read_all(output_dir)
        data["page_counts"].update(
            {str(k): v for k, v in counts.items() if _valid_page_count_entry(v)})
        _atomic_save(Path(output_dir) / PROGRESS_FILE, data)


def load_retry_attempts(output_dir: Path) -> dict[str, int]:
    """Load the terminal-failure counter ({key: int}) — the roadmap 88 retry cap.

    Keys follow the same portable convention as every other section
    (source-relative, roadmap 64; legacy absolute keys still read via
    ``map_get``); values are validated ints by ``_read_all``. A missing or
    corrupt file yields an empty map — every key reads as zero attempts.
    """
    return dict(_read_all(output_dir)["retry_attempts"])


def record_retry_failure(output_dir: Path, key: str, reason: str, cap: int) -> str:
    """Record one terminal failure event for `key` and set its status (roadmap 88).

    Increments the per-key attempt counter, stores the failure reason, and
    sets the status to "failed" — or "retries-exhausted" when the counter
    exceeds `cap` (the size-tiered default or the fixed --retries N override;
    ``retry_policy`` owns the cap resolution). Counter, reason, status and
    timestamps persist under one lock acquisition — the failure event is
    atomic. Returns the resulting status so the caller can report it.

    This is the only writer that touches the counter: dispatch and resume
    never record events (the manager-kill semantics — an interrupted book
    resumes for free), so an attempt is consumed exactly when a stage fails
    terminally, regardless of which stage it was (the roadmap 88 design).
    """
    with _locked_progress(output_dir):
        data = _read_all(output_dir)
        attempts = data["retry_attempts"]
        attempts[key] = int(attempts.get(key, 0)) + 1
        data["timestamps"] = data.get("timestamps", {})
        ts = data["timestamps"].setdefault(key, {})
        status = "failed" if attempts[key] <= cap else "retries-exhausted"
        _apply_timestamps(ts, status, datetime.now(timezone.utc).isoformat())
        data["pdfs"][key] = status
        data["failures"][key] = reason  # record reason for the failed attempt
        _atomic_save(Path(output_dir) / PROGRESS_FILE, data)
    return status


def record_abandonment(output_dir: Path, key: str, cap_hours: float) -> None:
    """Record a wall-time abandonment for `key` and set its status (roadmap 89).

    Sets the status to "abandoned", records the cap that abandoned it in the
    ``abandon_caps`` section, stores a short reason, and stamps the terminal
    timestamp — all under one lock acquisition (atomic). Deliberately does NOT
    touch the item-88 retry counter: an abandonment is not a terminal failure
    event (the manager-kill semantics), so the book resumes for free. On resume
    the book is deferred unless the current cap is strictly higher than
    `cap_hours` (``walltime_policy.abandon_retry_due`` owns that comparison).
    """
    with _locked_progress(output_dir):
        data = _read_all(output_dir)
        data["timestamps"] = data.get("timestamps", {})
        ts = data["timestamps"].setdefault(key, {})
        _apply_timestamps(ts, "abandoned", datetime.now(timezone.utc).isoformat())
        data["pdfs"][key] = "abandoned"
        data["abandon_caps"][key] = float(cap_hours)
        data["failures"][key] = f"wall-time cap ({cap_hours:g}h) exceeded"
        _atomic_save(Path(output_dir) / PROGRESS_FILE, data)


def load_abandon_caps(output_dir: Path) -> dict[str, float]:
    """Load the per-key abandonment cap hours ({key: float}) — roadmap 89.

    Keys follow the same portable convention as every other section
    (source-relative, roadmap 64; legacy absolute keys still read via
    ``map_get``); values are validated numerics by ``_read_all``. A missing or
    corrupt file yields an empty map — every key reads as no recorded cap.
    """
    return dict(_read_all(output_dir)["abandon_caps"])


def _cached_pages(cache: dict[str, Any], pdf: Path, source: Path) -> int | None:
    """The cached page count when verifiably current (roadmap 127).

    A hit requires a dict entry whose size + mtime (``st_mtime_ns``) still
    match the file — over a slow mount (rclone) this stat check replaces the
    whole-file re-probe that made resume scans take minutes. Legacy int
    entries (pre-127 — no metadata to verify) and mismatched entries return
    None (the caller re-probes once and upgrades). A stat that fails trusts
    the entry — verification is best-effort, so a flaky mount never forces a
    full re-probe.
    """
    entry = map_get(cache, pdf, source)
    if not isinstance(entry, dict):
        return None  # legacy int / malformed — unverified
    pages, size, mtime = entry.get("pages"), entry.get("size"), entry.get("mtime")
    if not all(isinstance(v, int) and not isinstance(v, bool)
               for v in (pages, size, mtime)):
        return None  # incomplete dict — re-probe (belt-and-braces; _read_all drops these)
    try:
        st = pdf.stat()
    except OSError:
        return pages  # stat failed — trust the measured entry
    if st.st_size == size and st.st_mtime_ns == mtime:
        return pages
    return None  # stale — the file changed since measurement


def page_counts_for(output_dir: Path, source: Path, pdfs: list[Path]) -> dict[Path, int | None]:
    """Resolve per-PDF page counts for --order pages (roadmap 70).

    Cache-first with roadmap-127 invalidation: reads the ``page_counts``
    cache (rel-keyed — portable across hosts, roadmap 64 convention;
    ``map_get`` falls back to legacy absolute keys); an entry is a hit only
    when it carries the measured file's size + mtime (``st_mtime_ns``) and
    both still match — a changed file or a legacy int entry (no metadata,
    the pre-127 shape) re-probes once and upgrades (accuracy outranks
    speed). Probes miss/stale entries through the shared
    ``pdfinfo.pdf_page_count`` owner (never raises — pypdfium2 is optional)
    and persists ``{pages, size, mtime}`` back to the cache, so a resume
    never re-probes an unchanged file already measured. Returns
    ``{pdf: count_or_None}`` — ``None`` when the document could not be
    opened (the ordering sorts those last). A failed probe is NOT cached:
    the file may become readable later (or pypdfium2 may appear). A probe
    whose stat fails persists no metadata — the entry re-verifies next run.
    """
    from .pdfinfo import pdf_page_count  # lazy: the probe owner stays swappable in tests
    cache = load_page_counts(output_dir)
    counts: dict[Path, int | None] = {}
    fresh: dict[str, dict[str, int]] = {}
    for pdf in pdfs:
        hit = _cached_pages(cache, pdf, source)
        if hit is not None:
            counts[pdf] = hit  # verifiably current — no probe
            continue
        n = pdf_page_count(pdf)
        counts[pdf] = n
        if n is not None:
            try:
                st = pdf.stat()
            except OSError:
                continue  # no metadata to bind — the entry re-verifies next run
            fresh[rel_key(pdf, source)] = {"pages": n, "size": st.st_size,
                                           "mtime": st.st_mtime_ns}
    if fresh:
        save_page_counts(output_dir, fresh)
    return counts


def page_count_for_path(output_dir: Path, path: Path) -> int | None:
    """The cached page count for `path` under `output_dir` — the single lookup owner (roadmap 144).

    The GUI's queue annotation re-implemented the cache lookup (exact key +
    posix-suffix endswith) and read the raw .progress.json instead of this
    module's owner, so roadmap 127's shape change ({pages, size, mtime})
    needed a separate GUI-side fix — one shape change touched two surfaces.
    This is the one owner of the lookup: ``load_page_counts`` (the cache
    reader), the ``map_get`` rel/abs key convention with the PDF's parent as
    the source root (a PDF directly under it keys as its filename; legacy
    absolute keys still match), the posix-suffix fallback for deeper
    source-relative keys (the run's source root is the queue's common
    ancestor — unknown per item — so a key that is a path suffix still
    matches; the annotation's historical reach), and ``page_count_value``
    for the entry shape (the roadmap-127 owner). Display-only: no 127
    size/mtime verification — a changed file still annotates with its
    cached count until the next run upgrades the entry. Never raises: a
    missing or malformed cache reads empty and the count is None — callers
    leave the entry unannotated (best-effort display contract).
    """
    cache = load_page_counts(output_dir)
    hit = map_get(cache, path, path.parent)
    if hit is None:
        posix = path.as_posix()
        for key, value in cache.items():
            if posix.endswith(key):
                hit = value
                break
    return page_count_value(hit)


def load_resume_progress(output_dir: Path) -> tuple[dict[str, str], list[str]]:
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


def _normalize_legacy_keys(data: dict[str, Any], source: Path) -> bool:
    """Rewrite absolute-path keys under `source` to source-relative keys.

    Legacy writers (and hand-written files) key entries by absolute path;
    the portable form (roadmap 64) is source-relative, so a resume on a
    different host or under a moved source root still matches its done
    marks. Keys already relative, and absolute keys outside `source` (no
    safe rewrite), are untouched. When both forms name the same file the
    relative form wins (it is the authoritative new form). Returns True
    when any key changed, so the caller saves only when needed.
    """
    source = Path(source)
    changed = False
    for section in ("pdfs", "failures", "timestamps", "epub_done", "page_counts",
                    "retry_attempts", "abandon_caps"):
        sec = data.get(section)
        if not isinstance(sec, dict):
            continue
        normalized: dict[str, Any] = {}
        for key, value in sec.items():
            if not Path(key).is_absolute():
                normalized[key] = value  # already portable — keep
                continue
            try:
                rk = str(Path(key).relative_to(source))
            except ValueError:
                normalized[key] = value  # outside the source root — keep legacy
                continue
            changed = True
            if rk not in normalized:  # a relative key already names this file
                normalized[rk] = value  # relative form wins over the duplicate
        data[section] = normalized
    return changed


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
    """True when Markdown exists but the EPUB is missing/stale and the file is done/untracked/live-converted.

    status None = untracked but md exists. "converted" (roadmap 124) is a
    done-candidate here: a book whose OCR finished but whose drain has not
    built the EPUB yet (a crash between the live write and the drain) rebuilds
    the EPUB only — it must not full re-convert. Shared by resolve_resume and
    the GUI worker's resume branches — the condition used to be inlined at
    every site (cohesion pass step 2).
    """
    return (md_exists and (not epub_ok or epub_done is False)
            and status in ("converted", "done", None))


def resume_existence(md_file: Path, epub_file: Path,
                     status: str | None) -> tuple[bool, bool]:
    """(md_exists, epub_ok) with the roadmap-123 integrity demotion.

    Non-empty-but-truncated deliverables must not silently skip: for the
    done-candidate statuses ("converted", "done" and None — the only ones
    that can done-skip, rebuild, or carry a live-converted md), a truncated
    Markdown demotes md_exists to False (the book re-converts) and a
    truncated EPUB demotes epub_ok to False (the EPUB rebuilds from the
    Markdown). Other statuses keep the pure existence flags — their paths
    never consult the deliverables for a skip. Single owner shared by
    resolve_resume (CLI + run_state) and the GUI worker's inline resume check
    — one implementation, no drift.
    """
    from .paths import epub_exists_nonempty, epub_intact, md_exists_nonempty, md_intact
    md_exists = md_exists_nonempty(md_file)
    epub_ok = epub_exists_nonempty(epub_file)
    if status in ("converted", "done", None):
        if md_exists and not md_intact(md_file):
            logger.debug("truncated markdown demoted (roadmap 123): %s", md_file)
            md_exists = False
        if epub_ok and not epub_intact(epub_file):
            logger.debug("truncated epub demoted (roadmap 123): %s", epub_file)
            epub_ok = False
    return md_exists, epub_ok


def resolve_resume(output_dir: Path, source_dir: Path, pdf: Path,
                   explicit_output: bool = False, status: str | None = None,
                   epub_done: bool | None = None,
                   preserve_folders: bool = True) -> dict[str, Any]:
    """Single owner for resume-time deliverable checks (shared by CLI + GUI).

    Returns a plain dict with md_file / epub_file / md_exists / epub_ok, plus the
    derived booleans:
      done_skip — PDFs marked done AND both deliverables present (skip).
      rebuild   — Markdown exists but EPUB missing, status in ("converted",
                  "done", None) (rebuild the EPUB only, no OCR — "converted"
                  is the roadmap-124 live mid-run signal: the OCR finished,
                  the drain has not built the EPUB yet).

    md_exists / epub_ok carry the roadmap-123 integrity demotion: for the
    done-candidate statuses a truncated deliverable reads as missing
    (resume_existence — the shared owner), so truncation re-converts or
    rebuilds instead of silently skipping.
    """
    from .paths import epub_path_for, md_path_for

    pdf = Path(pdf)
    md_file = md_path_for(output_dir, source_dir, pdf, preserve_folders)
    epub_file = epub_path_for(pdf, source_dir, output_dir, explicit_output, preserve_folders)
    # Roadmap 123: existence + integrity demotion — a non-empty-but-truncated
    # deliverable re-converts/rebuilds instead of silently skipping.
    md_exists, epub_ok = resume_existence(md_file, epub_file, status)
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


def reconcile_progress(progress: dict[str, str], source: Path, output: Path,
                       preserve_folders: bool = True,
                       explicit_output: bool = False) -> tuple[dict[str, str], list[str]]:
    """Single pass: drop "done" marks whose deliverables are gone.

    Returns (progress, stale_keys) — `progress` has stale done-keys removed,
    and `stale_keys` lists exactly the keys that were dropped so the caller
    can log them. Uses the same md/epub existence rules as resolve_resume so
    CLI and GUI never drift (replaces the old two-step stale re-scan).
    """
    if not progress:
        return {}, []
    source = Path(source)
    keep: dict[str, str] = {}
    stale: list[str] = []
    for key, st in progress.items():
        if st != "done":
            keep[key] = st
            continue
        try:
            # Keys are source-relative (roadmap 64) or legacy absolute —
            # resolve the relative form against the source root.
            pdf = Path(key) if Path(key).is_absolute() else Path(source) / key
            ok = deliverables_ok(pdf, source, output, preserve_folders, explicit_output)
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
                # Relative keys (roadmap 64) resolve against the source root;
                # legacy absolute keys are used directly.
                if Path(key).is_absolute():
                    pdf = Path(key)
                else:
                    pdf = Path(source) / key if source else Path(key)
                src = Path(source) if source else pdf.parent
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
                explicit_output: bool = False) -> dict[str, Any]:
    """Run-start resume init shared by the CLI and the GUI (one sequence).

    Four steps both front ends run before converting: migrate legacy
    absolute-path keys to the portable source-relative form (roadmap 64 —
    under the lock, saving only when a key changed), prune stale failed
    entries, reconcile done-marks against the deliverables that exist now,
    and load the epub_done map. The caller keeps its own warning formatting;
    this only computes the state.

    Returns a dict: {"progress": {key: status}, "stale": [keys dropped by
    reconcile], "epub_done": {key: bool}, "corrupt": bool}.
    """
    # Legacy-key migration (roadmap 64): rewrite absolute keys under the
    # source root to the portable relative form once. A corrupt file is
    # skipped — load_resume_progress treats it as untracked, and rewriting
    # it would destroy the evidence; a missing file normalizes to nothing.
    if not progress_corrupt(output_dir):
        with _locked_progress(output_dir):
            data = _read_all(output_dir)
            if _normalize_legacy_keys(data, source_dir):
                _atomic_save(Path(output_dir) / PROGRESS_FILE, data)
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
