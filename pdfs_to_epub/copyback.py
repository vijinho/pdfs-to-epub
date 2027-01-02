"""Copy-back: fold a remote worker's finished EPUBs into the production tree.

Purpose: fleet workers convert on their local disks (faster, safer); their
finished books must return to the production box's library tree so the
production CLI skips them on resume instead of re-converting. The ad-hoc ~/
scripts this generalises (the split, share-band, and publisher-wave copy-backs)
all duplicated one flow — stage → resolve each done book to its library entry →
copy the output into the production tree → verify the copy byte-for-byte →
merge the done mark into ``.progress.json``, idempotent re-run as race
insurance. This module is the shared core; the CLI's ``--copy-back`` is the
thin call site.

Two resolver kinds (the variation the mined scripts showed):

- **path** (default): a path overlay. Source-relative progress keys (the
  roadmap-64 canonical form the current CLI writes) resolve library-relative
  — no mapping needed; legacy absolute keys resolve through ``--copy-back-map``
  prefix mappings (``REMOTE_PREFIX=LOCAL_PREFIX``). An absolute key no mapping
  covers stays unresolved (counted, reported).
- **match**: an external matcher executable (``--copy-back-matcher``) run with
  ``--json``; rows ``{stem, status, candidates[{path, score}]}`` with status
  matched/probable and a best candidate resolve a book to its library folder.
  The library folder must hold exactly one PDF — the converted ``.epub``/``.md``
  rename to that PDF's stem so the file names match what the production CLI
  would produce; an EPUB-only library entry (no source PDF — the CLI never
  converts it, so there is no PDF stem to key by) skips as ``epub-only``;
  anything else is unresolved.

Merge semantics (kept from the mined scripts):
- Done keys come from the staged tree's ``.progress.json`` (read-only, never
  locked).
- The production tree's own done marks skip a book (``map_get`` — relative key
  first, legacy absolute fallback); a library folder that already holds an
  EPUB skips too (match resolver).
- Merged marks are written under the progress lock (the same flock the running
  CLI holds), atomically (tmp + replace, fsync) — the merge never interleaves
  with a per-event CLI rewrite, and a re-run is idempotent (the race insurance
  stays for any writer that does not take the lock).
- The merge key is library-relative (roadmap 64 canonical form); a mapped path
  outside the library keeps the legacy absolute form (tolerated on read, never
  required).

Verification (roadmap 153 + 157): every copied book is verified byte-for-byte
immediately after its overlay — ``verify_copies`` compares size and a streamed
sha256 of each artifact (mirroring ``copy_book``'s placement, renames and
subdirs included). A mismatch triggers one bounded in-run re-copy and
re-verify (transient mount failures usually clear on a second pass); a second
failure keeps the book unmerged (no done mark — the resume must not honour a
copy the flaky mount corrupted), is reported per file, and the re-run is the
fix path (the overlay overwrites in place).

Staging (``stage_remote``) rsyncs a remote output tree into a local staging
directory (argv list, explicit timeout); the CLI may stage then merge in one
invocation (``--copy-back-stage``) or merge an already-staged tree
(``--copy-back-source``).

Usage:
    >>> from pdfs_to_epub.copyback import run_copy_back
    >>> run_copy_back(source=Path("staging"), output=Path("epubs"),
    ...               library=Path("library"))["merged"]
    0
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .progress import PROGRESS_FILE, _atomic_save, _locked_progress, _read_all, map_get

# Explicit subprocess timeouts (docs/dev/security.md: argv-list subprocesses
# carry explicit timeouts). rsync of a large tree over ssh can run long — one
# hour bounds a wedged connection without cutting a legitimate large transfer.
# The matcher indexes a library; ten minutes is generous for every fleet
# library to date.
RSYNC_TIMEOUT_S = 3600
MATCHER_TIMEOUT_S = 600

# Matcher rows with this status (and a best candidate) resolve a book; any
# other status (unmatched, ambiguous, …) leaves the book unresolved.
_MATCH_STATUSES = ("matched", "probable")

# The placement reason for an EPUB-only library entry — the caller counts it
# as ``epub_only`` (a skip), not as unresolved.
_EPUB_ONLY = "epub-only"


def norm_stem(stem: str) -> str:
    """Collapse whitespace so stems match across writers regardless of spacing.

    The matcher and the remote progress do not always agree on spacing
    (double spaces, trailing blanks); normalising both sides keeps the lookup
    exact without fuzzy matching.
    """
    return re.sub(r"\s+", " ", stem).strip()


def parse_mappings(specs: list[str] | None) -> list[tuple[str, str]]:
    """Parse ``--copy-back-map`` values into ``(remote_prefix, local_prefix)`` pairs.

    Each value is ``PREFIX=LOCAL_PREFIX`` — the split is on the first ``=``,
    so a local prefix may itself contain ``=``. A malformed value is a usage
    error (ValueError → the CLI's exit-2 path), never a silent skip.
    """
    out: list[tuple[str, str]] = []
    for spec in specs or []:
        remote, sep, local = spec.partition("=")
        if not sep or not remote.strip() or not local.strip():
            raise ValueError(f"--copy-back-map must be PREFIX=LOCAL_PREFIX, got '{spec}'")
        out.append((remote, local))
    return out


def resolve_path_key(key: str, mappings: list[tuple[str, str]], library: Path) -> Path | None:
    """Path-overlay resolver: map one remote progress key to its library path.

    Source-relative keys (the roadmap-64 canonical form the current CLI
    writes) are already library-relative — the key resolves under ``library``
    with no mapping. Absolute keys (the legacy form on older remote hosts)
    resolve through the prefix mappings: a key under ``remote`` maps to the
    same relative path under ``local``. ``None`` means no mapping covers the
    key (unresolved). The prefix test is path-component based, so
    ``/mnt/net/Calibre-Library`` never matches ``/mnt/net/Calibre-LibraryX``.
    """
    p = Path(key)
    if p.is_absolute():
        for remote, local in mappings:
            rp = Path(remote)
            if p.is_relative_to(rp):
                return Path(local) / p.relative_to(rp)
        return None
    return Path(library) / p


def stage_remote(spec: str, staging: Path, *, timeout: int = RSYNC_TIMEOUT_S) -> None:
    """rsync a remote output tree into the local staging directory.

    ``spec`` is ``HOST:REMOTE_DIR`` (the ssh alias form the fleet uses — the
    host is user-varying, so it is an argument, never hardcoded) or a bare
    local directory path (roadmap 151 — no colon: rsync copies locally with
    the same exclusions; enables single-machine use and pins the real-rsync
    surface in the integration test). The path is normalised to a trailing
    slash so rsync copies the tree's contents into ``staging`` (created when
    missing); ``*.lock`` and ``.checkpoint`` entries are excluded — lock
    files are per-host and the checkpoint state is not part of the
    deliverable. argv list, explicit timeout (security.md): a non-zero rsync
    exit raises (CalledProcessError), a wedged connection raises
    TimeoutExpired — both reach the CLI's exit-2 path. The local form is
    validated at the boundary (the directory must exist — a clear ValueError
    beats an opaque rsync failure).
    """
    host, sep, remote = spec.partition(":")
    if not sep:
        # Bare local directory (roadmap 151) — rsync copies locally.
        if not spec.strip():
            raise ValueError("--copy-back-stage must be HOST:REMOTE_DIR or a "
                             f"local directory, got '{spec}'")
        src_path = Path(spec)
        if not src_path.is_dir():
            raise ValueError(f"--copy-back-stage local directory does not exist: '{spec}'")
        src = str(src_path).rstrip("/") + "/"
    else:
        if not host.strip() or not remote.strip():
            raise ValueError(f"--copy-back-stage must be HOST:REMOTE_DIR, got '{spec}'")
        # B117: strip only the TRAILING slashes — strip('/') also removes the
        # leading one, turning the documented HOST:/abs/path form into a
        # home-relative rsync source (alias:/home/user/share →
        # alias:home/user/share, resolved under the remote user's home).
        src = f"{host}:{remote.rstrip('/')}/"
    staging = Path(staging)
    staging.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["rsync", "-a", "--exclude", "*.lock", "--exclude", ".checkpoint",
         src, str(staging) + "/"],
        check=True, timeout=timeout,
    )


def load_matches(matcher: Path, *, timeout: int = MATCHER_TIMEOUT_S) -> dict[str, dict[str, Any]]:
    """Run the matcher executable with ``--json``; return the resolvable rows.

    Contract (the mined matcher's shape): a JSON list of
    ``{stem, status, candidates[{path, score}]}`` rows. Rows with status
    matched/probable and a best candidate resolve a book; the result is keyed
    by ``norm_stem(stem)`` so lookups survive spacing variance. Malformed rows
    are skipped; a non-list payload is a ValueError (the matcher's output is
    external data — validate at the boundary). The matcher runs as an argv list
    with an explicit timeout (security.md).
    """
    out = subprocess.run([str(matcher), "--json"], capture_output=True, text=True,
                         check=True, timeout=timeout)
    rows = json.loads(out.stdout)
    if not isinstance(rows, list):
        raise ValueError(f"matcher output is not a JSON list: {type(rows).__name__}")
    best: dict[str, dict[str, Any]] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        status = row.get("status")
        candidates = row.get("candidates")
        stem = row.get("stem")
        if status not in _MATCH_STATUSES or not isinstance(candidates, list) or not candidates:
            continue
        top = candidates[0]
        if not isinstance(top, dict) or not isinstance(top.get("path"), str):
            continue
        if not isinstance(stem, str):
            continue
        try:
            score = float(top.get("score", 0.0))
        except (TypeError, ValueError):
            score = 0.0
        best[norm_stem(stem)] = {"path": top["path"], "score": score, "status": str(status)}
    return best


@dataclass(frozen=True)
class Placement:
    """Where one done book lands: the merge key and the copy endpoints.

    Invariant: ``reason`` is set ⇔ ``local``/``src``/``dst`` are all None
    (unresolved or epub-only). On a resolved placement: ``key`` is the
    production progress key (library-relative when the resolution lands under
    the library, else the legacy absolute form), ``local`` is the resolved
    library path (the skip-check subject), ``src``/``dst`` are the staged
    output dir and the destination dir, and ``rename_stem`` (match resolver
    only) renames the ``.epub``/``.md`` to the library PDF's stem.
    ``match_status``/``match_score`` carry the matcher verdict for the merged
    report line.
    """

    key: str
    local: Path | None
    src: Path | None
    dst: Path | None
    rename_stem: str | None = None
    reason: str | None = None
    match_status: str | None = None
    match_score: float | None = None


def _plan_path(key: str, mappings: list[tuple[str, str]], source: Path,
               output: Path, library: Path, layout: str) -> Placement:
    """Resolve one done key through the path-overlay resolver.

    ``layout`` selects where the book's staged output dir sits and where it
    lands: ``foldered`` mirrors the library's relative layout (``<rel_parent>/
    <stem>`` — what ``preserve_folders=true`` produces on both sides, a direct
    directory overlay), ``flat`` keys off the stem alone (``<stem>``).
    Foldered resolution requires the mapped path under the library (the
    overlay mirrors it); outside, unresolved. The merge key is library-relative
    when under the library, else the legacy absolute form.
    """
    local = resolve_path_key(key, mappings, library)
    if local is None:
        return Placement("", None, None, None, reason="no --copy-back-map covers the key")
    try:
        rel = local.relative_to(library)
    except ValueError:
        rel = None
    key_rel = str(rel) if rel is not None else str(local)
    if layout == "flat":
        # Flat: the staged tree and the destination both key off the stem only.
        return Placement(key_rel, local, source / local.stem, output / local.stem)
    if rel is None:
        return Placement(key_rel, None, None, None,
                         reason="mapped path outside the library (foldered layout)")
    # Foldered: both sides mirror the library's relative layout.
    return Placement(key_rel, local, source / rel.parent / local.stem,
                     output / rel.parent / local.stem)


def _plan_match(key: str, matches: dict[str, dict[str, Any]], source: Path,
                output: Path, library: Path) -> Placement:
    """Resolve one done key through the matcher contract.

    The remote key is source-relative (``<group>/<stem>.pdf`` — the form the
    matcher band's run produces); an absolute key is unresolved. The matcher's
    best candidate must be a library folder holding exactly one PDF — the
    merged files rename to that PDF's stem (the production CLI's naming), and
    the merge key is the library-relative PDF path. An EPUB-only folder
    (library already holds an EPUB, no source PDF — the CLI never converts it,
    so there is no PDF stem to key by) returns the ``epub-only`` reason; the
    caller counts it as ``epub_only``, not unresolved.
    """
    p = Path(key)
    if p.is_absolute():
        return Placement("", None, None, None, reason="expected a source-relative key")
    stem = p.stem
    m = matches.get(norm_stem(stem))
    if m is None:
        return Placement("", None, None, None, reason="no matcher match")
    lib_folder = Path(m["path"])
    if not lib_folder.is_dir():
        return Placement("", None, None, None, reason="library folder missing")
    pdfs = sorted(lib_folder.glob("*.pdf"))
    if not pdfs:
        if sorted(lib_folder.glob("*.epub")):
            return Placement("", None, None, None, reason=_EPUB_ONLY)
        return Placement("", None, None, None, reason="empty library folder")
    if len(pdfs) > 1:
        return Placement("", None, None, None, reason=f"{len(pdfs)} pdfs in library folder")
    lib_stem = pdfs[0].stem
    try:
        rel_parent = lib_folder.relative_to(library)
    except ValueError:
        return Placement("", None, None, None, reason="matcher path outside the library")
    key_rel = str(rel_parent / f"{lib_stem}.pdf")
    return Placement(key_rel, library / key_rel,
                     source / p.parent / stem, output / rel_parent / lib_stem,
                     rename_stem=lib_stem,
                     match_status=str(m.get("status")), match_score=float(m.get("score", 0.0)))


def copy_book(src_dir: Path, dst: Path, *, rename_stem: str | None = None) -> None:
    """Overlay one book's staged output dir onto ``dst``.

    Every artifact is copied as-is (subdirectories via copytree — re-runs
    overwrite in place, so the merge is idempotent); when ``rename_stem`` is
    set (the matcher resolver), the ``.epub`` and ``.md`` are renamed to the
    library PDF's stem so the file names match what the production CLI would
    produce — cover png, meta.json, quality.json, results.json and images/
    keep their names. A missing ``src_dir`` is the caller's problem (resolved
    before the call — the plan carries that check).
    """
    dst.mkdir(parents=True, exist_ok=True)
    for f in sorted(src_dir.iterdir()):
        if f.is_dir():
            shutil.copytree(f, dst / f.name, dirs_exist_ok=True)
        elif rename_stem and f.suffix in (".epub", ".md"):
            shutil.copy2(f, dst / f"{rename_stem}{f.suffix}")
        else:
            shutil.copy2(f, dst / f.name)


# Verification read chunk (roadmap 153) — sha256 streams in MiB blocks so a
# large EPUB never loads whole into memory (the accuracy-first cost is paid
# once per copied byte, at copy time, not on a later audit).
_VERIFY_CHUNK = 1 << 20


def _identical(src: Path, dst: Path) -> bool:
    """True when ``src`` and ``dst`` have the same size and sha256 (roadmap 153).

    Size first (a stat mismatch ends the comparison — the flaky-mount
    stat-padding shape this verification exists for), then a streamed
    sha256 of both files (MiB chunks — a large EPUB never loads whole). A
    missing or unreadable destination is a mismatch (the copy did not land);
    the read is defensive — any OSError reads as "not identical", never a
    crash mid-run.
    """
    try:
        if src.stat().st_size != dst.stat().st_size:
            return False
        h_src, h_dst = hashlib.sha256(), hashlib.sha256()
        with src.open("rb") as a, dst.open("rb") as b:
            while True:
                chunk_a = a.read(_VERIFY_CHUNK)
                if not chunk_a:
                    break
                chunk_b = b.read(_VERIFY_CHUNK)
                h_src.update(chunk_a)
                h_dst.update(chunk_b)
    except OSError:
        return False
    return h_src.hexdigest() == h_dst.hexdigest()


def verify_copies(src_dir: Path, dst: Path, *, rename_stem: str | None = None) -> list[str]:
    """Verify one book's copied artifacts byte-for-byte (roadmap 153).

    Returns the relative paths of the mismatched files — the destination
    missing, its size differing, or its sha256 differing (streamed, MiB
    chunks). The placement mirrors ``copy_book`` exactly: subdirectories
    checked recursively, ``.epub``/``.md`` checked at their renamed
    destinations under ``rename_stem`` (the matcher resolver), every other
    artifact at its own name. An empty list means every artifact matches.
    A re-run is the fix path: the overlay overwrites in place, so a mismatch
    is reported, not healed here — the caller keeps the book unmerged so the
    next run re-copies it.
    """
    mismatches: list[str] = []
    for f in sorted(src_dir.iterdir()):
        if f.is_dir():
            for sub in sorted(f.rglob("*")):
                if sub.is_file():
                    rel = str(sub.relative_to(src_dir))
                    if not _identical(sub, dst / rel):
                        mismatches.append(rel)
        elif rename_stem and f.suffix in (".epub", ".md"):
            renamed = f"{rename_stem}{f.suffix}"
            if not _identical(f, dst / renamed):
                mismatches.append(renamed)
        else:
            if not _identical(f, dst / f.name):
                mismatches.append(f.name)
    return mismatches


def run_copy_back(*, source: Path, output: Path, library: Path,
                  resolver: str = "path",
                  mappings: list[tuple[str, str]] | None = None,
                  matcher: Path | None = None,
                  layout: str = "foldered",
                  marker: str = "copy-back",
                  dry_run: bool = False,
                  emit: Callable[[str], None] | None = None) -> dict[str, Any]:
    """Fold every remote-done book into the production tree + progress.

    Two phases mirroring the mined scripts: resolve + copy (no lock — the
    copies are idempotent overlays), then a locked, atomic merge of the done
    marks (the same flock the running CLI holds, so the merge never
    interleaves with a per-event CLI rewrite). ``emit`` receives the
    human-readable lines (None under ``--json`` keeps stdout pure); the
    summary dict is always returned.

    Returns ``{merged, skipped, unresolved, epub_only, verify_failed,
    verify_detail, dry_run, source, output, library, resolver, layout}``.
    ``verify_failed`` counts books whose copied artifacts failed the
    byte-for-byte check (roadmap 153 — size + streamed sha256) after one
    bounded in-run re-copy (roadmap 157 — transient mount failures usually
    clear on a second pass); they stay unmerged (no done mark) so a re-run
    re-copies them, and ``verify_detail``
    lists ``{key, files}`` for each. A missing remote progress file is
    not an error — the remote run has not written its resume state yet; every
    count is zero. ``ValueError`` (bad paths/resolver/mappings) and
    ``OSError`` (IO) reach the CLI's exit-2 path.
    """
    source, output, library = Path(source), Path(output), Path(library)
    for label, path in (("source", source), ("output", output), ("library", library)):
        if not path.is_dir():
            raise ValueError(f"--copy-back-{label} '{path}' is not a directory")
    resolver = resolver or "path"
    layout = layout or "foldered"
    if resolver not in ("path", "match"):
        raise ValueError(f"unknown resolver '{resolver}' (path or match)")
    if resolver == "match" and matcher is None:
        raise ValueError("the match resolver requires --copy-back-matcher PATH")
    matcher_path = Path(matcher) if matcher is not None else None
    if matcher_path is not None and not matcher_path.is_file():
        raise ValueError(f"--copy-back-matcher '{matcher_path}' is not a file")

    # Phase 0: the remote (staged) progress — read-only, never locked. A
    # missing file means the remote run has not written its resume state yet
    # (still in the source-scan phase): nothing to merge, not an error.
    if not (source / PROGRESS_FILE).is_file():
        if emit:
            emit("no remote progress yet — nothing to merge")
        return {"merged": 0, "skipped": 0, "unresolved": 0, "epub_only": 0,
                "verify_failed": 0, "verify_detail": [],
                "dry_run": dry_run, "source": str(source), "output": str(output),
                "library": str(library), "resolver": resolver, "layout": layout}
    kprog = _read_all(source)
    done = sorted(k for k, v in kprog["pdfs"].items() if v == "done")

    matches = load_matches(matcher_path) if matcher_path is not None else {}

    # The production tree's current done marks — best-effort read for the
    # skip checks; the authoritative merge below re-reads under the lock.
    prog = _read_all(output)

    if dry_run and emit:
        emit("dry run — resolving; nothing will be written")
    merged_keys: list[str] = []
    merged = skipped = unresolved = epub_only = verify_failed = 0
    verify_detail: list[dict[str, Any]] = []
    for key in done:
        if resolver == "path":
            plan = _plan_path(key, mappings or [], source, output, library, layout)
        else:
            plan = _plan_match(key, matches, source, output, library)
        if plan.reason is not None:
            if plan.reason == _EPUB_ONLY:
                epub_only += 1
                if emit:
                    emit(f"epub-only (library already holds an EPUB): {key}")
            else:
                unresolved += 1
                if emit:
                    emit(f"unresolved ({plan.reason}): {key}")
            continue
        assert plan.local is not None  # resolved placements carry their endpoints
        if map_get(prog["pdfs"], plan.local, library) == "done":
            skipped += 1
            if emit:
                emit(f"skipped (already done): {plan.key}")
            continue
        if plan.src is None or not plan.src.is_dir():
            # The staged output dir is missing — the remote run has not
            # finished draining this book (or staging is stale). Unresolved:
            # re-run after staging completes.
            unresolved += 1
            if emit:
                emit(f"unresolved (no staged output dir): {key}")
            continue
        assert plan.dst is not None  # resolved placements carry both endpoints
        if not dry_run:
            copy_book(plan.src, plan.dst, rename_stem=plan.rename_stem)
            # Roadmap 153: verify the copy byte-for-byte (size + streamed
            # sha256) before the done mark lands. A mismatch keeps the book
            # UNMERGED — the flaky-mount shape this exists for (EPERM write
            # failures, stat-padding) must not earn a done mark the resume
            # would honour; the re-run is the fix path (the overlay
            # overwrites in place, so a re-run re-copies and re-verifies).
            mismatches = verify_copies(plan.src, plan.dst, rename_stem=plan.rename_stem)
            if mismatches:
                # Roadmap 157: bounded in-run retry — transient mount
                # failures (an EPERM write blip, a stat-padding artifact)
                # usually clear on a second pass, so re-copy once and
                # re-verify before reporting. The retry is best-effort
                # healing (the overlay overwrites in place); a second
                # failure reports as before and the book stays unmerged —
                # the re-run remains the fallback path. One retry, never a
                # loop: a persistently broken mount fails both passes and
                # the report is unchanged.
                copy_book(plan.src, plan.dst, rename_stem=plan.rename_stem)
                mismatches = verify_copies(plan.src, plan.dst,
                                           rename_stem=plan.rename_stem)
            if mismatches:
                verify_failed += 1
                verify_detail.append({"key": plan.key, "files": mismatches})
                if emit:
                    emit(f"verify failed after retry ({len(mismatches)} file(s) "
                         f"differ — re-run to re-copy): {plan.key}")
                continue
        merged_keys.append(plan.key)
        merged += 1
        if emit:
            verb = "would merge" if dry_run else "merged"
            if resolver == "match":
                emit(f"{verb} [{plan.match_status} {plan.match_score}]: {plan.key}")
            else:
                emit(f"{verb}: {plan.key}")

    # Phase 2: the locked, atomic merge. Re-read under the lock so the write
    # sees the running CLI's latest state; set the done mark and a
    # created_at marker. Shape contract (B118): _read_all keeps only dict
    # timestamp entries — an existing dict entry's created_at wins over the
    # marker, but a legacy plain-string entry is dropped on read, so its
    # history is lost and the marker applies via a fresh dict. Informational
    # only — the done-status gate decides skip/merge, not timestamps. fsync:
    # a done mark is a durability write (the roadmap-121 discipline, shared
    # with set_status).
    if merged and not dry_run:
        with _locked_progress(output):
            fresh = _read_all(output)
            for k in merged_keys:
                fresh.setdefault("pdfs", {})[k] = "done"
                ts = fresh.setdefault("timestamps", {}).setdefault(k, {})
                ts.setdefault("created_at", ts.get("created_at") or marker)
            _atomic_save(output / PROGRESS_FILE, fresh, fsync=True)

    if emit:
        line = (f"merged {merged}, skipped {skipped} already-done, "
                f"epub-only {epub_only}, unresolved {unresolved}")
        if verify_failed:
            line += f", verify failed {verify_failed}"
        emit(line)
    return {"merged": merged, "skipped": skipped, "unresolved": unresolved,
            "epub_only": epub_only, "verify_failed": verify_failed,
            "verify_detail": verify_detail, "dry_run": dry_run,
            "source": str(source), "output": str(output), "library": str(library),
            "resolver": resolver, "layout": layout}