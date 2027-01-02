"""Hermetic tests for the copy-back tool (roadmap 128).

No rsync, no real matcher, no OCR — the staged trees are written directly
into tmp_path, the matcher is a generated executable printing fixed JSON,
and the rsync call is monkeypatched (the same convention as the other
mode tests; the real rsync surface is pinned end-to-end in
test_copyback_integration.py, roadmap 151). Covers: norm_stem / parse_mappings / resolve_path_key (the
path-overlay resolver — relative keys, legacy absolute keys, prefix-boundary
safety), stage_remote (argv shape for both the ssh and bare local directory
forms, exclusions, mkdir, bad specs),
load_matches (the matcher --json contract — status/candidate filtering,
whitespace-normalised keys, non-list payload), copy_book (overlay + stem
rename), run_copy_back under both resolvers (foldered/flat layouts, skip
semantics incl. the legacy absolute fallback, epub-only, unresolved
branches, dry-run, idempotent re-run, marker preservation), verify_copies
(the roadmap-153 byte-for-byte check — clean copy, content/size/missing
mismatches, renamed + subdir placement) + the roadmap-157 bounded retry
(transient failure healed in-run; persistent failure still unmerged), and
the CLI
surface (end-to-end merge, --json contract, every validation conflict, the
stage path via monkeypatch, the GUI-bridge ignore).
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from helpers import settings_file

import pdfs_to_epub.copyback as cb
from pdfs_to_epub.cli import main
from pdfs_to_epub.copyback import (
    copy_book,
    load_matches,
    norm_stem,
    parse_mappings,
    resolve_path_key,
    run_copy_back,
    stage_remote,
    verify_copies,
)
from pdfs_to_epub.gui_bridge import map_cli_args
from pdfs_to_epub.progress import load_progress

# ── tree builders (copy-back specific — no shared fixture needed) ──────────

def _write(root: Path, rel: str, content: str = "") -> Path:
    """Create a file (with parents) under root; returns the path."""
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    return p


def _book_out(root: Path, rel: str, stem: str) -> Path:
    """Create a staged output dir <root>/<rel>/<stem>/ with the CLI's artifact
    set (epub, md, cover png, meta.json, images/); returns the dir."""
    d = root / rel / stem
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{stem}.epub").write_text(f"epub:{stem}", encoding="utf-8")
    (d / f"{stem}.md").write_text(f"# {stem}\n", encoding="utf-8")
    (d / f"cover-{stem}.png").write_text("png", encoding="utf-8")
    (d / "meta.json").write_text("{}", encoding="utf-8")
    (d / "images").mkdir(exist_ok=True)
    (d / "images" / "page-0.png").write_text("img", encoding="utf-8")
    return d


def _remote_progress(staging: Path, pdfs: dict[str, str]) -> None:
    """Write the staged tree's .progress.json with the given pdfs map."""
    _write(staging, ".progress.json", json.dumps({"pdfs": pdfs}))


def _fake_matcher(tmp_path: Path, rows: object) -> Path:
    """Generate a matcher executable printing the given rows as JSON."""
    m = tmp_path / "matcher"
    m.write_text("#!/usr/bin/env python3\nimport json\n"
                 f"print(json.dumps({rows!r}))\n", encoding="utf-8")
    m.chmod(0o755)
    return m

# ── norm_stem / parse_mappings / resolve_path_key ──────────────────────────

def test_norm_stem_collapses_whitespace():
    """Spacing variance (double spaces, trailing blanks) collapses to single."""
    assert norm_stem("  full   title  ") == "full title"
    assert norm_stem("plain") == "plain"


def test_parse_mappings_valid_and_malformed():
    """PREFIX=LOCAL pairs parse
    a missing '=' or empty side is a usage error."""
    assert parse_mappings(["/mnt/a=/home/b", "/mnt/c=/home=d"]) == [
        ("/mnt/a", "/home/b"), ("/mnt/c", "/home=d")]
    assert parse_mappings(None) == []
    with pytest.raises(ValueError, match="PREFIX=LOCAL_PREFIX"):
        parse_mappings(["no-separator"])
    with pytest.raises(ValueError, match="PREFIX=LOCAL_PREFIX"):
        parse_mappings(["=/home/b"])


def test_resolve_path_key_relative_absolute_unmapped(tmp_path):
    """Relative keys resolve library-relative; absolute keys via the mappings;
    unmapped absolutes are None; the prefix test is component-based."""
    library = tmp_path / "library"
    mappings = [("/mnt/net/Calibre-Library", str(tmp_path / "local"))]
    # Source-relative (roadmap-64 canonical) → under the library, no mapping.
    assert resolve_path_key("Author/Book.pdf", mappings, library) == library / "Author/Book.pdf"
    # Legacy absolute under the mapped prefix → local overlay.
    assert resolve_path_key("/mnt/net/Calibre-Library/Author/Book.pdf", mappings, library) == \
        tmp_path / "local/Author/Book.pdf"
    # A sibling prefix must NOT match (component boundary).
    assert resolve_path_key("/mnt/net/Calibre-LibraryX/Book.pdf", mappings, library) is None
    # Unmapped absolute → None (unresolved).
    assert resolve_path_key("/other/Book.pdf", mappings, library) is None


# ── stage_remote ───────────────────────────────────────────────────────────

def test_stage_remote_argv_shape(tmp_path, monkeypatch):
    """rsync runs as an argv list with the lock/checkpoint exclusions, the
    trailing-slash contents form, and an explicit timeout; staging is created."""
    calls: list[dict] = []

    def fake_run(argv, **kwargs):
        calls.append({"argv": argv, **kwargs})
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(cb.subprocess, "run", fake_run)
    staging = tmp_path / "staging"  # does not exist yet — stage_remote creates it
    stage_remote("worker:split-out/", staging)
    assert staging.is_dir()
    call = calls[0]
    assert call["argv"] == ["rsync", "-a", "--exclude", "*.lock", "--exclude",
                            ".checkpoint", "worker:split-out/", str(staging) + "/"]
    assert call["timeout"] == cb.RSYNC_TIMEOUT_S
    assert call["check"] is True


def test_stage_remote_local_dir_spec(tmp_path, monkeypatch):
    """A bare local directory spec (no colon) rsyncs locally with the same
    exclusions, trailing-slash form, and timeout (roadmap 151) — the argv
    shape pinned at the subprocess seam."""
    src = tmp_path / "worker-out"
    src.mkdir()
    calls: list[dict] = []

    def fake_run(argv, **kwargs):
        calls.append({"argv": argv, **kwargs})
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(cb.subprocess, "run", fake_run)
    staging = tmp_path / "staging"  # does not exist yet — stage_remote creates it
    stage_remote(str(src), staging)
    assert staging.is_dir()
    call = calls[0]
    assert call["argv"] == ["rsync", "-a", "--exclude", "*.lock", "--exclude",
                            ".checkpoint", str(src) + "/", str(staging) + "/"]
    assert call["timeout"] == cb.RSYNC_TIMEOUT_S
    assert call["check"] is True


def test_stage_remote_bad_specs(tmp_path):
    """A malformed colon form, an empty spec, or a missing local directory is
    a usage error (ValueError) — the local form is validated at the boundary
    (a clear message beats an opaque rsync failure)."""
    with pytest.raises(ValueError, match="HOST:REMOTE_DIR"):
        stage_remote("", tmp_path / "s")
    with pytest.raises(ValueError, match="HOST:REMOTE_DIR"):
        stage_remote(":remote", tmp_path / "s")
    with pytest.raises(ValueError, match="HOST:REMOTE_DIR"):
        stage_remote("host:", tmp_path / "s")
    with pytest.raises(ValueError, match="does not exist"):
        stage_remote(str(tmp_path / "nope"), tmp_path / "s")


def test_stage_remote_absolute_remote_path_keeps_leading_slash(tmp_path, monkeypatch):
    """B117: the HOST:/abs/path form keeps its leading slash — the rsync
    source must stay absolute (``alias:/home/user/share/``), not mangle to a
    home-relative source (``alias:home/user/share/``); the home-relative form
    and the trailing-slash normalisation are unchanged."""
    calls: list[dict] = []

    def fake_run(argv, **kwargs):
        calls.append({"argv": argv, **kwargs})
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(cb.subprocess, "run", fake_run)
    # Absolute remote path — the leading slash survives (the B117 shape).
    stage_remote("alias:/home/user/share", tmp_path / "staging-abs")
    assert calls[0]["argv"][6] == "alias:/home/user/share/"
    # Absolute path with a trailing slash — normalised, leading slash kept.
    stage_remote("alias:/home/user/share/", tmp_path / "staging-abs2")
    assert calls[1]["argv"][6] == "alias:/home/user/share/"
    # Home-relative form — unchanged (strip was a no-op here before the fix).
    stage_remote("alias:share", tmp_path / "staging-rel")
    assert calls[2]["argv"][6] == "alias:share/"


# ── load_matches ───────────────────────────────────────────────────────────

def test_load_matches_filters_and_normalises(tmp_path):
    """Only matched/probable rows with a best candidate resolve; keys are
    whitespace-normalised; malformed rows are skipped."""
    rows = [
        {"stem": "good title", "status": "matched",
         "candidates": [{"path": "/lib/A/T (1)/t.pdf", "score": 0.9}]},
        {"stem": "  probable   title ", "status": "probable",
         "candidates": [{"path": "/lib/B/T (2)/t.pdf"}]},          # score defaults 0.0
        {"stem": "unmatched", "status": "unmatched",
         "candidates": [{"path": "/lib/C/T (3)/t.pdf"}]},
        {"stem": "no candidates", "status": "matched", "candidates": []},
        {"stem": "bad path", "status": "matched",
         "candidates": [{"path": 5}]},
        "not a dict",
    ]
    best = load_matches(_fake_matcher(tmp_path, rows))
    assert set(best) == {"good title", "probable title"}
    assert best["good title"] == {"path": "/lib/A/T (1)/t.pdf", "score": 0.9, "status": "matched"}
    assert best["probable title"]["score"] == 0.0


def test_load_matches_non_list_payload(tmp_path):
    """A non-list matcher payload is a ValueError (external data validated)."""
    with pytest.raises(ValueError, match="not a JSON list"):
        load_matches(_fake_matcher(tmp_path, {"rows": []}))


# ── copy_book ──────────────────────────────────────────────────────────────

def test_copy_book_overlay_and_rename(tmp_path):
    """Plain overlay copies everything as-is; rename_stem renames .epub/.md
    only; nested dirs copy; re-runs overwrite in place."""
    src = tmp_path / "src"
    dst = tmp_path / "dst"
    _book_out(src, "", "remote-stem")
    copy_book(src / "remote-stem", dst)
    assert (dst / "remote-stem.epub").read_text(encoding="utf-8") == "epub:remote-stem"
    assert (dst / "images" / "page-0.png").exists()
    copy_book(src / "remote-stem", dst, rename_stem="lib-stem")
    assert (dst / "lib-stem.epub").exists()
    assert (dst / "lib-stem.md").exists()
    assert (dst / "cover-remote-stem.png").exists()      # non-renamed artifact
    assert (dst / "remote-stem.epub").exists()           # the original also remains


# ── verify_copies (roadmap 153) ─────────────────────────────────────────────

def test_verify_copies_clean_copy(tmp_path):
    """A freshly copied book verifies clean — every artifact matches
    (the happy path of the post-copy verification pass)."""
    src = tmp_path / "src"
    dst = tmp_path / "dst"
    _book_out(src, "", "book")
    copy_book(src / "book", dst)
    assert verify_copies(src / "book", dst) == []


def test_verify_copies_reports_mismatches(tmp_path):
    """Content (same size), size, and missing-destination differences each
    report the relative path; renamed .epub/.md check at their renamed
    destination; subdir files check recursively (roadmap 153)."""
    src = tmp_path / "src"
    dst = tmp_path / "dst"
    _book_out(src, "", "book")
    copy_book(src / "book", dst, rename_stem="lib")
    # Clean under the same rename mapping — the renamed destinations match.
    assert verify_copies(src / "book", dst, rename_stem="lib") == []
    # Content mismatch at the same size ("epub:book" is 9 chars — nine Xs
    # differ by hash only; the sha256 path, not the size path).
    (dst / "lib.epub").write_text("XXXXXXXXX", encoding="utf-8")
    assert verify_copies(src / "book", dst, rename_stem="lib") == ["lib.epub"]
    # Restore, then a size mismatch on a non-renamed artifact (5 vs 3 bytes).
    (dst / "lib.epub").write_text("epub:book", encoding="utf-8")
    (dst / "cover-book.png").write_text("png!!", encoding="utf-8")
    assert verify_copies(src / "book", dst, rename_stem="lib") == ["cover-book.png"]
    # A missing destination file is a mismatch (the copy did not land).
    (dst / "cover-book.png").write_text("png", encoding="utf-8")
    (dst / "images" / "page-0.png").unlink()
    assert verify_copies(src / "book", dst, rename_stem="lib") == ["images/page-0.png"]


# ── run_copy_back — path resolver ──────────────────────────────────────────

def _path_setup(tmp_path):
    """Build library + staging trees for the path-resolver tests; returns the
    roots. One done book: 'Author/Book (1)/book.pdf' (foldered, relative key)."""
    library = tmp_path / "library"
    _write(library, "Author/Book (1)/book.pdf", "pdf")
    staging = tmp_path / "staging"
    _remote_progress(staging, {"Author/Book (1)/book.pdf": "done"})
    _book_out(staging, "Author/Book (1)", "book")
    output = tmp_path / "output"
    output.mkdir()
    return library, staging, output


def test_run_copy_back_foldered_merge(tmp_path):
    """A foldered relative-key book lands at the mirrored relative path; the
    progress merge is library-relative with the default marker."""
    library, staging, output = _path_setup(tmp_path)
    summary = run_copy_back(source=staging, output=output, library=library)
    assert (summary["merged"], summary["skipped"], summary["unresolved"]) == (1, 0, 0)
    assert (output / "Author/Book (1)/book/book.epub").exists()
    assert (output / "Author/Book (1)/book/images/page-0.png").exists()
    assert load_progress(output) == {"Author/Book (1)/book.pdf": "done"}
    prog = json.loads((output / ".progress.json").read_text(encoding="utf-8"))
    assert prog["timestamps"]["Author/Book (1)/book.pdf"]["created_at"] == "copy-back"


def test_run_copy_back_verify_failure_stays_unmerged(tmp_path, monkeypatch):
    """Roadmap 153 + 157: a copy that fails verification — and whose
    bounded in-run retry fails too (corruption persists across every
    copy2 call) — keeps no done mark: verify_failed counts it,
    verify_detail carries the files, and the emit line names the book
    (the flaky-mount shape: EPERM/stat-padding must not earn a done mark
    the resume would honour). The re-run is the fix path: the overlay
    overwrites in place, so once the corruption is lifted the next run
    re-copies, verifies clean, and merges (idempotent)."""
    library, staging, output = _path_setup(tmp_path)
    real_copy2 = shutil.copy2

    def corrupt(src, dst, **kw):
        """Test helper: corrupt — copy, then garble the EPUB at the
        destination (the verification exists for exactly this shape)."""
        real_copy2(src, dst, **kw)
        if Path(dst).suffix == ".epub":
            Path(dst).write_bytes(b"corrupted!!")
    monkeypatch.setattr(cb.shutil, "copy2", corrupt)
    lines: list[str] = []
    summary = run_copy_back(source=staging, output=output, library=library,
                            emit=lines.append)
    assert summary["merged"] == 0 and summary["verify_failed"] == 1
    assert summary["verify_detail"] == [{"key": "Author/Book (1)/book.pdf",
                                         "files": ["book.epub"]}]
    assert load_progress(output) == {}          # no done mark — resume re-runs it
    assert any("verify failed" in ln and "book.pdf" in ln for ln in lines)
    # The re-run is the fix path: the overlay overwrites the corrupt copy.
    # Lift the corruption first — the patch stays live until undone.
    monkeypatch.undo()
    summary2 = run_copy_back(source=staging, output=output, library=library)
    assert summary2["merged"] == 1 and summary2["verify_failed"] == 0
    assert load_progress(output) == {"Author/Book (1)/book.pdf": "done"}


def test_run_copy_back_verify_failure_retry_heals(tmp_path, monkeypatch):
    """Roadmap 157: a transient copy failure is healed by the bounded
    in-run retry — the first copy corrupts the EPUB, the retry re-copies
    cleanly, verification passes, and the book merges (the done mark lands
    without a re-run). The retry is one pass, never a loop: a persistently
    corrupting copy (the previous test) still reports verify_failed."""
    library, staging, output = _path_setup(tmp_path)
    real_copy2 = shutil.copy2
    calls = {"n": 0}

    def flaky_copy2(src, dst, **kw):
        """Test helper: flaky_copy2 — the first copy pass corrupts the EPUB
        (the EPERM/stat-padding shape); later passes copy cleanly."""
        calls["n"] += 1
        real_copy2(src, dst, **kw)
        if calls["n"] == 1 and Path(dst).suffix == ".epub":
            Path(dst).write_bytes(b"corrupted!!")
    monkeypatch.setattr(cb.shutil, "copy2", flaky_copy2)
    summary = run_copy_back(source=staging, output=output, library=library)
    assert summary["merged"] == 1 and summary["verify_failed"] == 0
    assert load_progress(output) == {"Author/Book (1)/book.pdf": "done"}


def test_run_copy_back_flat_layout(tmp_path):
    """The flat layout keys off the stem alone on both sides."""
    library = tmp_path / "library"
    _write(library, "book.pdf", "pdf")
    staging = tmp_path / "staging"
    _remote_progress(staging, {"book.pdf": "done"})
    _book_out(staging, "", "book")
    output = tmp_path / "output"
    output.mkdir()
    summary = run_copy_back(source=staging, output=output, library=library, layout="flat")
    assert summary["merged"] == 1
    assert (output / "book/book.epub").exists()
    assert load_progress(output) == {"book.pdf": "done"}


def test_run_copy_back_legacy_absolute_key_via_mapping(tmp_path):
    """An absolute mount-path key maps through --copy-back-map and the merge
    key is library-relative (the roadmap-64 canonical form)."""
    library = tmp_path / "library"
    _write(library, "Author/Book (1)/book.pdf", "pdf")
    staging = tmp_path / "staging"
    _remote_progress(staging, {"/mnt/net/Calibre-Library/Author/Book (1)/book.pdf": "done"})
    _book_out(staging, "Author/Book (1)", "book")
    output = tmp_path / "output"
    output.mkdir()
    summary = run_copy_back(source=staging, output=output, library=library,
                            mappings=[("/mnt/net/Calibre-Library", str(library))])
    assert summary["merged"] == 1
    assert load_progress(output) == {"Author/Book (1)/book.pdf": "done"}


def test_run_copy_back_absolute_unmapped_unresolved(tmp_path):
    """An absolute key no mapping covers is unresolved, not a crash."""
    library, staging, output = _path_setup(tmp_path)
    _remote_progress(staging, {"/mnt/net/Calibre-Library/Author/Book (1)/book.pdf": "done"})
    summary = run_copy_back(source=staging, output=output, library=library)
    assert (summary["merged"], summary["unresolved"]) == (0, 1)


def test_run_copy_back_foldered_outside_library_unresolved(tmp_path):
    """A mapped path outside the library under the foldered layout is
    unresolved (the overlay mirrors the library); flat keeps the legacy key."""
    library = tmp_path / "library"
    _write(library, "Author/Book (1)/book.pdf", "pdf")
    staging = tmp_path / "staging"
    _remote_progress(staging, {"/mnt/net/Calibre-Library/Author/Book (1)/book.pdf": "done"})
    _book_out(staging, "Author/Book (1)", "book")   # foldered staged dir
    _book_out(staging, "", "book")                  # flat staged dir (same stem)
    output = tmp_path / "output"
    output.mkdir()
    outside = tmp_path / "elsewhere"
    summary = run_copy_back(source=staging, output=output, library=library,
                            mappings=[("/mnt/net/Calibre-Library", str(outside))])
    assert (summary["merged"], summary["unresolved"]) == (0, 1)
    # Flat: the same mapping merges with the legacy absolute key.
    output2 = tmp_path / "output2"
    output2.mkdir()
    summary2 = run_copy_back(source=staging, output=output2, library=library,
                             mappings=[("/mnt/net/Calibre-Library", str(outside))],
                             layout="flat")
    assert summary2["merged"] == 1
    assert load_progress(output2) == {str(outside / "Author/Book (1)/book.pdf"): "done"}


def test_run_copy_back_skip_already_done(tmp_path):
    """A book the production tree already did is skipped, nothing copied."""
    library, staging, output = _path_setup(tmp_path)
    _write(output, ".progress.json",
           json.dumps({"pdfs": {"Author/Book (1)/book.pdf": "done"}}))
    summary = run_copy_back(source=staging, output=output, library=library)
    assert (summary["merged"], summary["skipped"]) == (0, 1)
    assert not (output / "Author/Book (1)/book").exists()


def test_run_copy_back_skip_via_legacy_absolute_key(tmp_path):
    """The skip check tolerates a legacy absolute done key (map_get fallback)."""
    library, staging, output = _path_setup(tmp_path)
    _write(output, ".progress.json",
           json.dumps({"pdfs": {str(library / "Author/Book (1)/book.pdf"): "done"}}))
    summary = run_copy_back(source=staging, output=output, library=library)
    assert (summary["merged"], summary["skipped"]) == (0, 1)


def test_run_copy_back_missing_output_dir_unresolved(tmp_path):
    """A done key whose staged output dir is missing is unresolved (re-run
    after staging completes), not a crash."""
    library, staging, output = _path_setup(tmp_path)
    shutil.rmtree(staging / "Author" / "Book (1)")   # the first book is NOT staged
    _remote_progress(staging, {"Author/Book (1)/book.pdf": "done",
                               "Author/Other (2)/other.pdf": "done"})
    _book_out(staging, "Author/Other (2)", "other")   # only the second book is staged
    summary = run_copy_back(source=staging, output=output, library=library)
    assert (summary["merged"], summary["unresolved"]) == (1, 1)
    assert load_progress(output) == {"Author/Other (2)/other.pdf": "done"}


def test_run_copy_back_converted_status_not_merged(tmp_path):
    """Only 'done' keys merge — a remote 'converted' (OCR done, EPUB not
    built) has no deliverable to fold."""
    library, staging, output = _path_setup(tmp_path)
    _remote_progress(staging, {"Author/Book (1)/book.pdf": "converted"})
    summary = run_copy_back(source=staging, output=output, library=library)
    assert (summary["merged"], summary["skipped"], summary["unresolved"]) == (0, 0, 0)


def test_run_copy_back_no_remote_progress(tmp_path):
    """A missing remote progress file is not an error — every count is zero."""
    library = tmp_path / "library"
    library.mkdir()
    staging = tmp_path / "staging"
    staging.mkdir()
    output = tmp_path / "output"
    output.mkdir()
    summary = run_copy_back(source=staging, output=output, library=library)
    assert summary["merged"] == 0 and summary["unresolved"] == 0
    assert not (output / ".progress.json").exists()   # nothing written


def test_run_copy_back_dry_run_writes_nothing(tmp_path):
    """--dry-run counts the plan but copies nothing and writes no progress."""
    library, staging, output = _path_setup(tmp_path)
    summary = run_copy_back(source=staging, output=output, library=library, dry_run=True)
    assert summary["merged"] == 1 and summary["dry_run"] is True
    assert not (output / "Author/Book (1)/book").exists()
    assert not (output / ".progress.json").exists()


def test_run_copy_back_idempotent_rerun(tmp_path):
    """A second run skips everything already merged (the race insurance)."""
    library, staging, output = _path_setup(tmp_path)
    first = run_copy_back(source=staging, output=output, library=library)
    assert first["merged"] == 1
    second = run_copy_back(source=staging, output=output, library=library)
    assert (second["merged"], second["skipped"]) == (0, 1)
    assert load_progress(output) == {"Author/Book (1)/book.pdf": "done"}


def test_run_copy_back_keeps_existing_marker(tmp_path):
    """A merged book with an existing created_at keeps it — the book's real
    history wins over the copy-back marker."""
    library, staging, output = _path_setup(tmp_path)
    _write(output, ".progress.json", json.dumps({
        "pdfs": {"Author/Book (1)/book.pdf": "failed"},
        "timestamps": {"Author/Book (1)/book.pdf": {"created_at": "original-marker"}}}))
    summary = run_copy_back(source=staging, output=output, library=library)
    assert summary["merged"] == 1
    prog = json.loads((output / ".progress.json").read_text(encoding="utf-8"))
    assert prog["pdfs"]["Author/Book (1)/book.pdf"] == "done"
    assert prog["timestamps"]["Author/Book (1)/book.pdf"]["created_at"] == "original-marker"


def test_run_copy_back_legacy_string_timestamp_replaced_by_marker(tmp_path):
    """A legacy plain-string timestamp entry is dropped on read — the progress
    reader's dict-only shape contract (B118) — so the copy-back marker applies
    via a fresh dict and the string history is lost. Informational only: the
    done-status gate decides skip/merge, not timestamps."""
    library, staging, output = _path_setup(tmp_path)
    _write(output, ".progress.json", json.dumps({
        "pdfs": {"Author/Book (1)/book.pdf": "failed"},
        "timestamps": {"Author/Book (1)/book.pdf": "2026-01-01T00:00:00Z"}}))
    summary = run_copy_back(source=staging, output=output, library=library)
    assert summary["merged"] == 1
    prog = json.loads((output / ".progress.json").read_text(encoding="utf-8"))
    assert prog["pdfs"]["Author/Book (1)/book.pdf"] == "done"
    # The documented contract (B118): the string entry is replaced by the
    # marker dict — not silently kept, and not a silent skip either.
    assert prog["timestamps"]["Author/Book (1)/book.pdf"] == {"created_at": "copy-back"}


def test_run_copy_back_custom_marker(tmp_path):
    """--copy-back-marker writes the given created_at marker."""
    library, staging, output = _path_setup(tmp_path)
    run_copy_back(source=staging, output=output, library=library, marker="publisher-wave")
    prog = json.loads((output / ".progress.json").read_text(encoding="utf-8"))
    assert prog["timestamps"]["Author/Book (1)/book.pdf"]["created_at"] == "publisher-wave"


def test_run_copy_back_bad_inputs(tmp_path):
    """Bad roots / resolver / matcher are ValueError (the CLI's exit-2 path)."""
    library, staging, output = _path_setup(tmp_path)
    with pytest.raises(ValueError, match="not a directory"):
        run_copy_back(source=tmp_path / "missing", output=output, library=library)
    with pytest.raises(ValueError, match="not a directory"):
        run_copy_back(source=staging, output=tmp_path / "missing", library=library)
    with pytest.raises(ValueError, match="unknown resolver"):
        run_copy_back(source=staging, output=output, library=library, resolver="bogus")
    with pytest.raises(ValueError, match="requires --copy-back-matcher"):
        run_copy_back(source=staging, output=output, library=library, resolver="match")
    with pytest.raises(ValueError, match="is not a file"):
        run_copy_back(source=staging, output=output, library=library, resolver="match",
                      matcher=tmp_path / "missing-matcher")


def test_run_copy_back_emit_lines(tmp_path):
    """The human lines name every outcome; emit=None keeps them off (JSON mode)."""
    library, staging, output = _path_setup(tmp_path)
    lines: list[str] = []
    summary = run_copy_back(source=staging, output=output, library=library,
                            emit=lines.append)
    assert any("merged: Author/Book (1)/book.pdf" in line for line in lines)
    assert any("merged 1, skipped 0" in line for line in lines)
    assert summary["merged"] == 1


# ── run_copy_back — match resolver ─────────────────────────────────────────

def _match_setup(tmp_path):
    """Build the matcher-band trees: library holds 'Author/Title (5)/trunc.pdf',
    the remote key is 'group/full title.pdf' (source-relative), the staged
    output dir is 'group/full title/'. Returns (library, staging, output, matcher)."""
    library = tmp_path / "library"
    _write(library, "Author/Title (5)/trunc.pdf", "pdf")
    staging = tmp_path / "staging"
    _remote_progress(staging, {"group/full title.pdf": "done"})
    _book_out(staging, "group", "full title")
    output = tmp_path / "output"
    output.mkdir()
    matcher = _fake_matcher(tmp_path, [
        {"stem": "full title", "status": "matched",
         "candidates": [{"path": str(library / "Author/Title (5)"), "score": 0.8}]},
    ])
    return library, staging, output, matcher


def test_run_copy_back_match_merge_and_rename(tmp_path):
    """The matched book lands at the library folder with .epub/.md renamed to
    the library PDF stem; other artifacts keep their names; the merge key is
    library-relative."""
    library, staging, output, matcher = _match_setup(tmp_path)
    summary = run_copy_back(source=staging, output=output, library=library,
                            resolver="match", matcher=matcher)
    assert summary["merged"] == 1
    dst = output / "Author/Title (5)/trunc"
    assert (dst / "trunc.epub").read_text(encoding="utf-8") == "epub:full title"
    assert (dst / "trunc.md").exists()
    assert (dst / "cover-full title.png").exists()      # not renamed
    assert (dst / "images/page-0.png").exists()
    assert load_progress(output) == {"Author/Title (5)/trunc.pdf": "done"}


def test_run_copy_back_match_whitespace_normalised(tmp_path):
    """Spacing variance between the remote stem and the matcher stem still
    resolves (norm_stem on both sides). The staged dir keeps the remote stem's
    spacing — the remote CLI named it from its own source stem."""
    library, staging, output, matcher = _match_setup(tmp_path)
    _remote_progress(staging, {"group/full   title.pdf": "done"})
    _book_out(staging, "group", "full   title")   # staged dir matches the remote stem
    summary = run_copy_back(source=staging, output=output, library=library,
                            resolver="match", matcher=matcher)
    assert summary["merged"] == 1


def test_run_copy_back_match_epub_only_skipped(tmp_path):
    """A library folder holding an EPUB but no source PDF skips as epub-only
    (the CLI never converts it — no PDF stem to key by)."""
    library = tmp_path / "library"
    _write(library, "Author/E-only (9)/note.epub", "epub")     # no PDF
    staging = tmp_path / "staging"
    _remote_progress(staging, {"group/note.pdf": "done"})
    _book_out(staging, "group", "note")
    output = tmp_path / "output"
    output.mkdir()
    matcher = _fake_matcher(tmp_path, [
        {"stem": "note", "status": "probable",
         "candidates": [{"path": str(library / "Author/E-only (9)"), "score": 0.6}]},
    ])
    summary = run_copy_back(source=staging, output=output, library=library,
                            resolver="match", matcher=matcher)
    assert (summary["merged"], summary["epub_only"], summary["unresolved"]) == (0, 1, 0)
    assert not (output / "Author/E-only (9)/note").exists()


def test_run_copy_back_match_unresolved_branches(tmp_path):
    """No matcher match / missing folder / multi-PDF folder / absolute key /
    empty folder each resolve to unresolved with a distinct reason."""
    library = tmp_path / "library"
    _write(library, "Author/Multi (1)/a.pdf", "pdf")
    _write(library, "Author/Multi (1)/b.pdf", "pdf")
    _write(library, "Author/Empty (2)/keep.txt", "x")          # empty folder
    staging = tmp_path / "staging"
    _remote_progress(staging, {
        "group/unknown.pdf": "done",          # no matcher match
        "group/gone.pdf": "done",             # matcher points at a missing folder
        "group/multi.pdf": "done",            # two PDFs
        "group/empty.pdf": "done",            # empty folder
        "/abs/group/abs.pdf": "done",         # absolute key
    })
    for stem in ("unknown", "gone", "multi", "empty", "abs"):
        _book_out(staging, "group", stem)
    output = tmp_path / "output"
    output.mkdir()
    matcher = _fake_matcher(tmp_path, [
        {"stem": "gone", "status": "matched",
         "candidates": [{"path": str(library / "Author/Gone (3)"), "score": 0.9}]},
        {"stem": "multi", "status": "matched",
         "candidates": [{"path": str(library / "Author/Multi (1)"), "score": 0.9}]},
        {"stem": "empty", "status": "matched",
         "candidates": [{"path": str(library / "Author/Empty (2)"), "score": 0.9}]},
        {"stem": "abs", "status": "matched",
         "candidates": [{"path": str(library / "Author/Title (5)"), "score": 0.9}]},
    ])
    summary = run_copy_back(source=staging, output=output, library=library,
                            resolver="match", matcher=matcher)
    assert (summary["merged"], summary["unresolved"]) == (0, 5)
    assert load_progress(output) == {}


def test_run_copy_back_match_skip_done(tmp_path):
    """A book whose library key is already done is skipped (idempotent)."""
    library, staging, output, matcher = _match_setup(tmp_path)
    _write(output, ".progress.json",
           json.dumps({"pdfs": {"Author/Title (5)/trunc.pdf": "done"}}))
    summary = run_copy_back(source=staging, output=output, library=library,
                            resolver="match", matcher=matcher)
    assert (summary["merged"], summary["skipped"]) == (0, 1)
    assert not (output / "Author/Title (5)/trunc").exists()


def test_run_copy_back_match_missing_output_dir(tmp_path):
    """A matched book whose staged output dir is missing is unresolved."""
    library, staging, output, matcher = _match_setup(tmp_path)
    shutil.rmtree(staging / "group")                 # the staged output dir is gone
    _remote_progress(staging, {"group/full title.pdf": "done"})
    summary = run_copy_back(source=staging, output=output, library=library,
                            resolver="match", matcher=matcher)
    assert (summary["merged"], summary["unresolved"]) == (0, 1)


# ── CLI surface ────────────────────────────────────────────────────────────

def test_cli_copy_back_path_end_to_end(tmp_path, capsys):
    """--copy-back merges a staged tree end-to-end and exits 0."""
    library, staging, output = _path_setup(tmp_path)
    rc = main(["--copy-back", "--copy-back-source", str(staging),
               "--copy-back-output", str(output), "--copy-back-library", str(library)])
    assert rc == 0
    assert (output / "Author/Book (1)/book/book.epub").exists()
    assert load_progress(output) == {"Author/Book (1)/book.pdf": "done"}
    assert "merged 1, skipped 0" in capsys.readouterr().out


def test_cli_copy_back_json_contract(tmp_path, capsys):
    """--json keeps stdout pure JSON — the human lines are suppressed."""
    library, staging, output = _path_setup(tmp_path)
    rc = main(["--copy-back", "--copy-back-source", str(staging),
               "--copy-back-output", str(output), "--copy-back-library", str(library),
               "--json"])
    assert rc == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["merged"] == 1 and summary["resolver"] == "path"


def test_cli_copy_back_match_resolver(tmp_path, capsys):
    """--copy-back-resolver match runs the matcher and renames to the stem."""
    library, staging, output, matcher = _match_setup(tmp_path)
    rc = main(["--copy-back", "--copy-back-source", str(staging),
               "--copy-back-output", str(output), "--copy-back-library", str(library),
               "--copy-back-resolver", "match", "--copy-back-matcher", str(matcher)])
    assert rc == 0
    assert (output / "Author/Title (5)/trunc/trunc.epub").exists()
    assert load_progress(output) == {"Author/Title (5)/trunc.pdf": "done"}


def test_cli_copy_back_stage_path(tmp_path, monkeypatch, capsys):
    """--copy-back-stage rsyncs first (monkeypatched), then merges the staging."""
    library, staging, output = _path_setup(tmp_path)
    calls: list[tuple[str, Path]] = []

    def fake_stage(spec, staging_dir, **kwargs):
        calls.append((spec, Path(staging_dir)))

    monkeypatch.setattr(cb, "stage_remote", fake_stage)
    rc = main(["--copy-back", "--copy-back-stage", "worker:split-out",
               "--copy-back-staging", str(staging),
               "--copy-back-output", str(output), "--copy-back-library", str(library)])
    assert rc == 0
    assert calls == [("worker:split-out", staging)]
    assert load_progress(output) == {"Author/Book (1)/book.pdf": "done"}


def test_cli_copy_back_dry_run(tmp_path, capsys):
    """--dry-run reports the plan and writes nothing."""
    library, staging, output = _path_setup(tmp_path)
    rc = main(["--copy-back", "--copy-back-source", str(staging),
               "--copy-back-output", str(output), "--copy-back-library", str(library),
               "--dry-run"])
    assert rc == 0
    assert not (output / ".progress.json").exists()
    assert not (output / "Author/Book (1)/book").exists()
    assert "dry run" in capsys.readouterr().out


def test_cli_copy_back_settings_defaults(tmp_path, capsys):
    """Roadmap 159: the copy_back settings keys supply the merge roots —
    the invocation carries only the per-run source flag; the roots, the
    resolver and the layout all come from settings (flags unset)."""
    library = tmp_path / "library"
    _write(library, "book.pdf", "pdf")
    staging = tmp_path / "staging"
    _remote_progress(staging, {"book.pdf": "done"})
    _book_out(staging, "", "book")
    output = tmp_path / "output"
    output.mkdir()
    sf = settings_file(tmp_path, content=(
        f"copy_back_output: {output}\n"
        f"copy_back_library: {library}\n"
        f"copy_back_resolver: path\n"
        f"copy_back_layout: flat\n"))
    rc = main(["--copy-back", "--copy-back-source", str(staging),
               "--settings", str(sf)])
    assert rc == 0
    assert (output / "book/book.epub").exists()
    assert load_progress(output) == {"book.pdf": "done"}


def test_cli_copy_back_match_resolver_via_settings(tmp_path, capsys):
    """Roadmap 159: the resolver key is honoured from settings — the match
    resolver runs the matcher (still a flag) and renames to the stem, with
    --copy-back-resolver unset."""
    library, staging, output, matcher = _match_setup(tmp_path)
    sf = settings_file(tmp_path, content=(
        f"copy_back_output: {output}\n"
        f"copy_back_library: {library}\n"
        f"copy_back_resolver: match\n"))
    rc = main(["--copy-back", "--copy-back-source", str(staging),
               "--copy-back-matcher", str(matcher), "--settings", str(sf)])
    assert rc == 0
    assert (output / "Author/Title (5)/trunc/trunc.epub").exists()
    assert load_progress(output) == {"Author/Title (5)/trunc.pdf": "done"}


def test_cli_copy_back_flags_beat_settings(tmp_path, capsys):
    """Roadmap 159: CLI flags win over the settings keys (precedence
    unchanged) — the settings point at decoy roots, the flags at the real
    ones; the merge lands under the flag roots and the decoys stay
    untouched."""
    library, staging, output = _path_setup(tmp_path)
    sf = settings_file(tmp_path, content=(
        f"copy_back_output: {tmp_path / 'decoy-out'}\n"
        f"copy_back_library: {tmp_path / 'decoy-lib'}\n"))
    rc = main(["--copy-back", "--copy-back-source", str(staging),
               "--copy-back-output", str(output), "--copy-back-library", str(library),
               "--settings", str(sf)])
    assert rc == 0
    assert load_progress(output) == {"Author/Book (1)/book.pdf": "done"}
    assert not (tmp_path / "decoy-out").exists()
    assert not (tmp_path / "decoy-lib").exists()


def test_cli_copy_back_validation_conflicts(tmp_path, capsys):
    """Every structural conflict exits 2 with a clear message."""
    library, staging, output = _path_setup(tmp_path)
    base = ["--copy-back-output", str(output), "--copy-back-library", str(library)]
    # Config flags without the mode.
    rc = main(["--copy-back-source", str(staging), *base])
    assert rc == 2 and "require --copy-back" in capsys.readouterr().err
    # Source and stage together.
    rc = main(["--copy-back", "--copy-back-source", str(staging),
               "--copy-back-stage", "worker:x", *base])
    assert rc == 2 and "mutually exclusive" in capsys.readouterr().err
    # Neither source nor stage.
    rc = main(["--copy-back", *base])
    assert rc == 2 and "requires --copy-back-source" in capsys.readouterr().err
    # Missing output/library — the error names the settings keys as the
    # alternative source. --settings points at a minimal file so the case
    # stays hermetic regardless of the machine's own settings file.
    rc = main(["--copy-back", "--copy-back-source", str(staging),
               "--settings", str(settings_file(tmp_path, content="parallel: 1\n"))])
    err = capsys.readouterr().err
    assert rc == 2 and "requires --copy-back-output" in err
    assert "copy_back_output" in err
    # Stage without a staging dir.
    rc = main(["--copy-back", "--copy-back-stage", "worker:x", *base])
    assert rc == 2 and "requires --copy-back-staging" in capsys.readouterr().err
    # Match resolver without a matcher.
    rc = main(["--copy-back", "--copy-back-source", str(staging),
               "--copy-back-output", str(output), "--copy-back-library", str(library),
               "--copy-back-resolver", "match"])
    assert rc == 2 and "requires --copy-back-matcher" in capsys.readouterr().err
    # Malformed map.
    rc = main(["--copy-back", "--copy-back-source", str(staging),
               "--copy-back-output", str(output), "--copy-back-library", str(library),
               "--copy-back-map", "no-separator"])
    assert rc == 2 and "PREFIX=LOCAL_PREFIX" in capsys.readouterr().err
    # Missing source dir.
    rc = main(["--copy-back", "--copy-back-source", str(tmp_path / "missing"),
               "--copy-back-output", str(output), "--copy-back-library", str(library)])
    assert rc == 2 and "is not a directory" in capsys.readouterr().err


def test_cli_copy_back_mode_exclusivity(tmp_path, capsys):
    """--copy-back is mutually exclusive with the repair/undo modes (B92)."""
    library, staging, output = _path_setup(tmp_path)
    rc = main(["--copy-back", "--copy-back-source", str(staging),
               "--copy-back-output", str(output), "--copy-back-library", str(library),
               "--fix-markdown", str(tmp_path)])
    assert rc == 2
    assert "mutually exclusive" in capsys.readouterr().err


def test_gui_bridge_ignores_copy_back(tmp_path):
    """The bridge reports every --copy-back* flag as ignored (CLI-only)."""
    _, _, ignored = map_cli_args(["--copy-back", "--copy-back-source", "s",
                                 "--copy-back-output", "o", "--copy-back-library", "l"])
    assert "--copy-back" in ignored
    assert "--copy-back-source" in ignored
    assert "--copy-back-output" in ignored
    assert "--copy-back-library" in ignored