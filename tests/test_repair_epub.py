"""Hermetic tests for the EPUB repair mode (roadmap 72 + the epub sides of
75/77/78).

No OCR, no pandoc, no real epubcheck — the EPUB fixtures are written
directly as zip archives and the epubcheck probe is monkeypatched (the
same convention as test_corpus_verify.py). Covers: resolve_epub_targets /
repair_epub_file (xhtml repairs in place, zip ordering preserved,
non-xhtml entries untouched, epubcheck before/after counts, corrupt zip
unreadable), run_fix_epub (summary + epubcheck residual in the exit
code), the CLI surface, the GUI-bridge ignore, the roadmap-75
worse-than-before guard, the roadmap-78 structural doctor, and the
roadmap-77 corpus-scale performance surface (epubcheck skip, jobs
parallelism). The markdown side lives in test_repair_markdown.py, the
rebuild mode in test_repair_rebuild.py, triage + queue in
test_repair_triage.py.

Split out of test_repair.py (roadmap 116) so each file maps to
one part of the module; shared fixtures live in helpers.py.
"""

import json
import threading
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import pytest
import yaml
from helpers import (
    CLEAN_CHAPTER,
    DIRTY_CHAPTER,
    build_epub,
    fake_epubcheck,
    fake_make_epub,
    no_epubcheck,
)

import pdfs_to_epub.repair as rp
from pdfs_to_epub.cli import main
from pdfs_to_epub.gui_bridge import bridge

# ── resolve_epub_targets ───────────────────────────────────────────────────

def test_resolve_single_epub_file(tmp_path):
    """A single .epub file resolves to itself."""
    ep = build_epub(tmp_path / "a.epub")
    assert rp.resolve_epub_targets(ep) == [ep]


def test_resolve_rejects_non_epub_file(tmp_path):
    """A non-.epub file is a usage error (ValueError → CLI exit 2)."""
    md = tmp_path / "notes.md"
    md.write_text("x")
    with pytest.raises(ValueError, match="not an EPUB file"):
        rp.resolve_epub_targets(md)


def test_resolve_walks_directory_sorted_epub(tmp_path):
    """A directory is walked recursively; results sorted; dirs not files."""
    (tmp_path / "sub").mkdir()
    build_epub(tmp_path / "b.epub")
    build_epub(tmp_path / "sub" / "a.epub")
    (tmp_path / "notes.txt").write_text("x")
    (tmp_path / "dir.epub").mkdir()  # a directory, not a file — excluded
    targets = rp.resolve_epub_targets(tmp_path)
    assert targets == [tmp_path / "b.epub", tmp_path / "sub" / "a.epub"]


def test_resolve_epub_empty_dir_and_missing_raise(tmp_path):
    """An empty directory and a missing path are usage errors."""
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(ValueError, match="no EPUB files"):
        rp.resolve_epub_targets(empty)
    with pytest.raises(ValueError, match="does not exist"):
        rp.resolve_epub_targets(tmp_path / "missing")


# ── repair_epub_file ───────────────────────────────────────────────────────

def test_fix_epub_writes_backup_then_file(tmp_path, monkeypatch):
    """Dirty EPUB: the backup holds the original bytes, the EPUB is repaired."""
    no_epubcheck(monkeypatch)
    ep = build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
    original = ep.read_bytes()
    rec = rp.repair_epub_file(ep, backup_ext="bak")
    assert rec["status"] == "repaired"
    assert rec["backup"] == "written"
    assert rec["documents"] == 1
    assert rec["findings"]["br_void"] == 1
    assert rec["findings"]["crossed_tags"] == 1
    assert rec["findings"]["block_balance"] == 2
    assert (tmp_path / "book.bak").read_bytes() == original   # original preserved
    with zipfile.ZipFile(ep) as z:
        text = z.read("ch1.xhtml").decode()
    assert "<br>" not in text and "<br />" in text
    assert "<em>x<strong>y</strong></em>" in text
    assert "<p>unclosed</p>" in text


def test_fix_epub_preserves_zip_ordering(tmp_path, monkeypatch):
    """Re-zip keeps entry order and per-entry compression (mimetype first,
    stored uncompressed; the rest keep their deflate)."""
    no_epubcheck(monkeypatch)
    ep = build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
    rp.repair_epub_file(ep, backup_ext=None)
    with zipfile.ZipFile(ep) as z:
        infos = z.infolist()
        assert [i.filename for i in infos] == [
            "mimetype", "META-INF/container.xml", "content.opf", "ch1.xhtml"]
        assert infos[0].compress_type == zipfile.ZIP_STORED      # mimetype
        assert all(i.compress_type == zipfile.ZIP_DEFLATED for i in infos[1:])


def test_fix_epub_repair_preserves_mode(tmp_path, monkeypatch):
    """The repaired EPUB keeps its permission bits (B86) — mkstemp creates
    0600 and the write preserves the target's mode, the same convention
    the markdown repair path documents."""
    no_epubcheck(monkeypatch)
    ep = build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
    ep.chmod(0o640)
    rec = rp.repair_epub_file(ep, backup_ext=None)
    assert rec["status"] == "repaired"
    assert (ep.stat().st_mode & 0o777) == 0o640
    assert not list(tmp_path.glob("*.tmp"))


def test_fix_epub_non_xhtml_entries_untouched(tmp_path, monkeypatch):
    """Only *.xhtml documents are repaired; mimetype/container/OPF/CSS are
    byte-identical after the rewrite."""
    no_epubcheck(monkeypatch)
    css = b"body { color: black; }\n"
    ep = build_epub(tmp_path / "book.epub", DIRTY_CHAPTER, extra=css)
    before = {}
    with zipfile.ZipFile(ep) as z:
        for zi in z.infolist():
            if not zi.filename.lower().endswith(".xhtml"):
                before[zi.filename] = z.read(zi.filename)
    rp.repair_epub_file(ep, backup_ext=None)
    with zipfile.ZipFile(ep) as z:
        for name, data in before.items():
            assert z.read(name) == data


def test_fix_epub_dry_run_writes_nothing(tmp_path, monkeypatch):
    """Dry run computes the repairs but writes neither backup nor EPUB."""
    no_epubcheck(monkeypatch)
    ep = build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
    original = ep.read_bytes()
    rec = rp.repair_epub_file(ep, backup_ext="bak", dry_run=True)
    assert rec["status"] == "would-change"
    assert rec["backup"] == "would-write"
    assert any(rec["findings"].values())
    assert ep.read_bytes() == original
    assert not (tmp_path / "book.bak").exists()


def test_fix_epub_clean_no_backup(tmp_path, monkeypatch):
    """A clean EPUB gets no backup and no write; status clean."""
    no_epubcheck(monkeypatch)
    ep = build_epub(tmp_path / "clean.epub")
    original = ep.read_bytes()
    rec = rp.repair_epub_file(ep, backup_ext="bak")
    assert rec["status"] == "clean"
    assert rec["backup"] == "—"
    assert not any(rec["findings"].values())
    assert ep.read_bytes() == original
    assert not (tmp_path / "clean.bak").exists()


def test_fix_epub_existing_backup_wins(tmp_path, monkeypatch):
    """An existing backup is never overwritten — the true original survives."""
    no_epubcheck(monkeypatch)
    ep = build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
    (tmp_path / "book.bak").write_bytes(b"THE TRUE ORIGINAL")
    rec = rp.repair_epub_file(ep, backup_ext="bak")
    assert rec["status"] == "repaired"
    assert rec["backup"] == "kept"
    assert (tmp_path / "book.bak").read_bytes() == b"THE TRUE ORIGINAL"
    with zipfile.ZipFile(ep) as z:
        assert "<br />" in z.read("ch1.xhtml").decode()   # still repaired


def test_fix_epub_no_backup_flag(tmp_path, monkeypatch):
    """backup_ext None disables the backup; the EPUB is still repaired."""
    no_epubcheck(monkeypatch)
    ep = build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
    rec = rp.repair_epub_file(ep, backup_ext=None)
    assert rec["status"] == "repaired"
    assert rec["backup"] == "off"
    assert not (tmp_path / "book.bak").exists()


def test_fix_epub_backup_extension_override(tmp_path, monkeypatch):
    """--backup=orig writes <stem>.orig instead of <stem>.bak."""
    no_epubcheck(monkeypatch)
    ep = build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
    original = ep.read_bytes()
    rec = rp.repair_epub_file(ep, backup_ext="orig")
    assert rec["backup"] == "written"
    assert (tmp_path / "book.orig").read_bytes() == original
    assert not (tmp_path / "book.bak").exists()


def test_fix_epub_is_idempotent(tmp_path, monkeypatch):
    """A second repair run finds nothing — every pass is stable."""
    no_epubcheck(monkeypatch)
    ep = build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
    first = rp.repair_epub_file(ep, backup_ext="bak")
    second = rp.repair_epub_file(ep, backup_ext="bak")
    assert first["status"] == "repaired"
    assert second["status"] == "clean"
    assert not any(second["findings"].values())


def test_fix_epub_unreadable(tmp_path, monkeypatch):
    """A corrupt archive is recorded, not raised — status unreadable."""
    no_epubcheck(monkeypatch)
    ep = build_epub(tmp_path / "bad.epub", corrupt=True)
    rec = rp.repair_epub_file(ep, backup_ext="bak")
    assert rec["status"] == "unreadable"
    assert rec["backup"] == "—"
    assert rec["documents"] == 0


def test_fix_epub_epubcheck_counts(tmp_path, monkeypatch):
    """epubcheck before/after counts propagate from the shared probe; a
    clean file reports after == before (nothing rewritten)."""
    fake_epubcheck(monkeypatch, [3, 1])
    ep = build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
    rec = rp.repair_epub_file(ep, backup_ext=None)
    assert rec["epubcheck_before"] == 3
    assert rec["epubcheck_after"] == 1


def test_fix_epub_epubcheck_clean_file(tmp_path, monkeypatch):
    """A clean file records the residual count on both sides."""
    fake_epubcheck(monkeypatch, [0])
    ep = build_epub(tmp_path / "clean.epub")
    rec = rp.repair_epub_file(ep, backup_ext="bak")
    assert rec["status"] == "clean"
    assert rec["epubcheck_before"] == 0
    assert rec["epubcheck_after"] == 0


def test_fix_epub_epubcheck_unavailable(tmp_path, monkeypatch):
    """Absent binary → counts None (recorded, never fatal)."""
    no_epubcheck(monkeypatch)
    ep = build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
    rec = rp.repair_epub_file(ep, backup_ext=None)
    assert rec["epubcheck_before"] is None
    assert rec["epubcheck_after"] is None


def test_fix_epub_epubcheck_failed_run_recorded(tmp_path, monkeypatch):
    """A failed epubcheck run (the probe raises) is recorded as None —
    never fatal; the repair itself still succeeds."""
    def probe(path, **kw):
        raise RuntimeError("epubcheck exploded")

    monkeypatch.setattr(rp, "run_epubcheck", probe)
    ep = build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
    rec = rp.repair_epub_file(ep, backup_ext=None)
    assert rec["status"] == "repaired"          # the repair pass is unaffected
    assert rec["epubcheck_before"] is None
    assert rec["epubcheck_after"] is None


# ── run_fix_epub + exit codes ──────────────────────────────────────────────

def test_run_fix_epub_summary(tmp_path, monkeypatch):
    """Folder run: per-file records, summary counts, table, epubcheck
    residual summed across files."""
    fake_epubcheck(monkeypatch, [2, 0])
    build_epub(tmp_path / "a.epub", DIRTY_CHAPTER)
    build_epub(tmp_path / "b.epub", DIRTY_CHAPTER)
    build_epub(tmp_path / "c.epub")
    lines: list[str] = []
    summary = rp.run_fix_epub(tmp_path, backup_ext="bak", emit=lines.append)
    assert summary["files"] == 3
    assert summary["repaired"] == 2
    assert summary["clean"] == 1
    assert summary["unreadable"] == 0
    # br_void 1 + block_balance 2 + crossed_tags 1 = 4 per dirty file.
    assert summary["findings_total"] == 8
    assert summary["backups_written"] == 2
    assert summary["backups_kept"] == 0
    # a.epub: before 2, after 0; b.epub: before 0, after 0; c.epub: 0/0.
    assert summary["epubcheck_residual"] == 0
    assert any("FILE" in ln and "EPUBCHECK" in ln for ln in lines)     # header
    assert any("a.epub" in ln and "repaired" in ln for ln in lines)    # dirty row
    assert any("c.epub" in ln and "clean" in ln for ln in lines)       # clean row
    assert any("Summary:" in ln and "epubcheck residual" in ln for ln in lines)


def test_run_fix_epub_residual_drives_exit_code(tmp_path, monkeypatch):
    """A nonzero after-repair epubcheck residual exits 1 even when the
    repair pass itself found nothing."""
    fake_epubcheck(monkeypatch, [5])
    build_epub(tmp_path / "stuck.epub")   # clean markup, stubborn epubcheck
    lines: list[str] = []
    summary = rp.run_fix_epub(tmp_path, backup_ext="bak", emit=lines.append)
    assert summary["clean"] == 1
    assert summary["epubcheck_residual"] == 5
    assert rp.exit_code_for(summary) == 1
    assert any("→" in ln for ln in lines)       # before→after column rendered


def test_run_fix_epub_dry_run(tmp_path, monkeypatch):
    """Dry run: nothing written, statuses would-change, summary agrees."""
    no_epubcheck(monkeypatch)
    ep = build_epub(tmp_path / "a.epub", DIRTY_CHAPTER)
    original = ep.read_bytes()
    summary = rp.run_fix_epub(tmp_path, backup_ext="bak", dry_run=True,
                              emit=lambda *a: None)
    assert summary["dry_run"] is True
    assert summary["records"][0]["status"] == "would-change"
    assert ep.read_bytes() == original
    assert not (tmp_path / "a.bak").exists()


def test_exit_code_epub_residual():
    """exit_code_for treats epubcheck_residual as findings (key absent for
    the markdown summary — .get keeps that path at zero)."""
    assert rp.exit_code_for({"findings_total": 0, "unreadable": 0}) == 0
    assert rp.exit_code_for({"findings_total": 0, "unreadable": 0,
                             "epubcheck_residual": 2}) == 1


def test_fix_epub_write_failure_records_and_continues(tmp_path, monkeypatch):
    """B89: a per-file write failure (OSError from the atomic zip write)
    records status "failed" (triage undecidable) and the batch continues —
    the clean EPUB never reaches the write and stays clean; the failed
    record counts as findings in the exit code. B95: the record reports
    the backup state computed before the failing write — the .bak this
    run wrote is not hidden ("written", counted in backups_written)."""
    no_epubcheck(monkeypatch)
    build_epub(tmp_path / "a.epub", DIRTY_CHAPTER)   # dirty — write raises
    build_epub(tmp_path / "b.epub", CLEAN_CHAPTER)   # clean — no write

    def raise_oserror(target, entries):
        raise PermissionError(13, "read-only file system")

    monkeypatch.setattr(rp, "_write_repaired_zip", raise_oserror)
    summary = rp.run_fix_epub(tmp_path, backup_ext="bak",
                              emit=lambda *a: None)
    by_name = {Path(r["file"]).name: r for r in summary["records"]}
    assert by_name["a.epub"]["status"] == "failed"
    assert by_name["b.epub"]["status"] == "clean"
    assert by_name["a.epub"]["triage"] == rp.TRIAGE_UNDECIDABLE
    assert by_name["a.epub"]["backup"] == "written"       # B95
    assert (tmp_path / "a.bak").exists()                  # the backup is real
    assert summary["failed"] == 1 and summary["clean"] == 1
    assert summary["backups_written"] == 1                # B95
    assert rp.exit_code_for(summary) == 1


def test_write_repaired_zip_fsyncs_the_deliverable(tmp_path, monkeypatch):
    """Roadmap 121: the repaired-EPUB deliverable write opts into crash
    durability — the zip's data is fsynced before the rename and the
    directory entry after it."""
    import zipfile

    import pdfs_to_epub.json_utils as json_utils
    calls = []
    monkeypatch.setattr(json_utils.os, "fsync", lambda fd: calls.append(fd))
    target = tmp_path / "a.epub"
    zi = zipfile.ZipInfo("mimetype")
    zi.compress_type = zipfile.ZIP_STORED
    rp._write_repaired_zip(target, [(zi, b"application/epub+zip")])
    assert target.exists()
    assert len(calls) == 2  # fsync_file(tmp) + fsync_dir(target)


# ── Cancel seam (roadmap 104) ──────────────────────────────────────────────

def test_fix_epub_cancel_event_stops_between_files(tmp_path):
    """Roadmap 104: a pre-set cancel event stops the serial pass before the
    first file — the summary reports cancelled with zero records."""
    build_epub(tmp_path / "book.epub")
    cancel = threading.Event()
    cancel.set()
    summary = rp.run_fix_epub(tmp_path, backup_ext=None, cancel=cancel)
    assert summary["cancelled"] is True
    assert summary["records"] == []


def test_fix_epub_pool_cancel_stops_dispatch(tmp_path):
    """Roadmap 104: under jobs > 1 a pre-set event stops dispatch before the
    first file — the same cancelled summary (the staged submit honours the
    event at the dispatch head)."""
    build_epub(tmp_path / "book.epub")
    cancel = threading.Event()
    cancel.set()
    summary = rp.run_fix_epub(tmp_path, backup_ext=None, jobs=2,
                              cancel=cancel)
    assert summary["cancelled"] is True
    assert summary["records"] == []


# ── Progress seam (roadmap 108) ────────────────────────────────────────────

def test_fix_epub_progress_fires_at_dispatch(tmp_path):
    """Roadmap 108: the progress callback fires at each file's dispatch
    (serial path) with (index, total, path) in target order."""
    build_epub(tmp_path / "a.epub")
    build_epub(tmp_path / "b.epub")
    seen: list[tuple[int, int, str]] = []
    rp.run_fix_epub(tmp_path, backup_ext=None,
                    progress=lambda i, t, p: seen.append((i, t, p)))
    assert [i for i, _, _ in seen] == [1, 2]
    assert all(t == 2 for _, t, _ in seen)
    assert [Path(p).name for _, _, p in seen] == ["a.epub", "b.epub"]


def test_fix_epub_pool_progress_matches_serial(tmp_path):
    """Roadmap 108: under jobs > 1 the dispatch-order sequence is the same
    (the staged submit keeps target order — deterministic regardless of
    the pool bound)."""
    build_epub(tmp_path / "a.epub")
    build_epub(tmp_path / "b.epub")
    seen: list[tuple[int, int, str]] = []
    rp.run_fix_epub(tmp_path, backup_ext=None, jobs=2,
                    progress=lambda i, t, p: seen.append((i, t, p)))
    assert [i for i, _, _ in seen] == [1, 2]
    assert all(t == 2 for _, t, _ in seen)


# ── CLI wiring: --fix-epub ─────────────────────────────────────────────────

def test_cli_fix_epub_folder(tmp_path, monkeypatch, capsys):
    """--fix-epub DIR repairs in place, backs up, exits 1 on findings."""
    no_epubcheck(monkeypatch)
    build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
    rc = main(["--fix-epub", str(tmp_path)])
    assert rc == 1
    out = capsys.readouterr().out
    assert "repaired" in out and "book.epub" in out
    assert (tmp_path / "book.bak").exists()
    with zipfile.ZipFile(tmp_path / "book.epub") as z:
        assert "<br />" in z.read("ch1.xhtml").decode()


def test_cli_fix_epub_clean_exits_0(tmp_path, monkeypatch, capsys):
    """A clean tree exits 0 (no findings, no residual)."""
    no_epubcheck(monkeypatch)
    build_epub(tmp_path / "book.epub")
    assert main(["--fix-epub", str(tmp_path)]) == 0
    assert "clean" in capsys.readouterr().out


def test_cli_fix_epub_dry_run(tmp_path, monkeypatch, capsys):
    """--dry-run computes and reports without writing."""
    no_epubcheck(monkeypatch)
    ep = build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
    original = ep.read_bytes()
    rc = main(["--fix-epub", str(tmp_path), "--dry-run"])
    assert rc == 1
    assert "would-change" in capsys.readouterr().out
    assert ep.read_bytes() == original
    assert not (tmp_path / "book.bak").exists()


def test_cli_fix_epub_backup_override(tmp_path, monkeypatch):
    """--backup=orig writes <stem>.orig; no .bak."""
    no_epubcheck(monkeypatch)
    build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
    assert main(["--fix-epub", str(tmp_path), "--backup=orig"]) == 1
    assert (tmp_path / "book.orig").exists()
    assert not (tmp_path / "book.bak").exists()


def test_cli_fix_epub_no_backup(tmp_path, monkeypatch):
    """--no-backup repairs without a backup file."""
    no_epubcheck(monkeypatch)
    build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
    assert main(["--fix-epub", str(tmp_path), "--no-backup"]) == 1
    assert not (tmp_path / "book.bak").exists()


def test_cli_fix_epub_existing_backup_kept(tmp_path, monkeypatch, capsys):
    """An existing backup wins — the STATUS column reports 'backup-kept'
    (same recorded decision as --fix-markdown)."""
    no_epubcheck(monkeypatch)
    build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
    (tmp_path / "book.bak").write_bytes(b"TRUE ORIGINAL")
    assert main(["--fix-epub", str(tmp_path)]) == 1
    assert "backup-kept" in capsys.readouterr().out
    assert (tmp_path / "book.bak").read_bytes() == b"TRUE ORIGINAL"


def test_cli_fix_epub_single_file(tmp_path, monkeypatch):
    """PATH may be a single .epub file."""
    no_epubcheck(monkeypatch)
    ep = build_epub(tmp_path / "note.epub", DIRTY_CHAPTER)
    assert main(["--fix-epub", str(ep)]) == 1
    with zipfile.ZipFile(ep) as z:
        assert "<br />" in z.read("ch1.xhtml").decode()


def test_cli_fix_epub_bare_uses_cwd(tmp_path, monkeypatch):
    """Bare --fix-epub (no PATH) targets the working directory."""
    no_epubcheck(monkeypatch)
    build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
    monkeypatch.chdir(tmp_path)
    assert main(["--fix-epub"]) == 1
    assert (tmp_path / "book.bak").exists()


def test_cli_fix_epub_bad_path(tmp_path, capsys):
    """Missing path / non-.epub file / empty dir are usage errors (exit 2)."""
    assert main(["--fix-epub", str(tmp_path / "missing")]) == 2
    assert "does not exist" in capsys.readouterr().err
    md = tmp_path / "notes.md"
    md.write_text("x")
    assert main(["--fix-epub", str(md)]) == 2
    assert "not an EPUB file" in capsys.readouterr().err
    empty = tmp_path / "empty"
    empty.mkdir()
    assert main(["--fix-epub", str(empty)]) == 2
    assert "no EPUB files" in capsys.readouterr().err


def test_cli_fix_epub_json(tmp_path, monkeypatch, capsys):
    """--json emits the summary as JSON and suppresses the table."""
    no_epubcheck(monkeypatch)
    build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
    rc = main(["--fix-epub", str(tmp_path), "--json"])
    assert rc == 1
    out = capsys.readouterr().out
    payload = json.loads(out)
    assert payload["files"] == 1 and payload["repaired"] == 1
    assert payload["findings_total"] == 4
    assert "FILE" not in out  # table suppressed under --json


def test_cli_backup_flag_with_fix_epub(tmp_path, monkeypatch):
    """--backup/--no-backup are valid with --fix-epub (no --fix-markdown)."""
    no_epubcheck(monkeypatch)
    build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
    assert main(["--fix-epub", str(tmp_path), "--backup=orig"]) == 1
    assert (tmp_path / "book.orig").exists()
    build_epub(tmp_path / "second.epub", DIRTY_CHAPTER)
    assert main(["--fix-epub", str(tmp_path / "second.epub"),
                 "--no-backup"]) == 1
    assert not (tmp_path / "second.bak").exists()


def test_gui_bridge_fix_epub_ignored(tmp_path, capsys):
    """Roadmap 72: --fix-epub is CLI-only — the bridge reports it ignored
    and writes nothing (the GUI has no repair surface)."""
    cfg = tmp_path / "settings.yml"
    cfg.write_text("dpi: 300\n")
    bridge(["--fix-epub", str(tmp_path)], settings_file=str(cfg))
    assert yaml.safe_load(cfg.read_text()) == {"dpi": 300}      # settings untouched
    assert "--fix-epub" in capsys.readouterr().err


# ── roadmap 75: worse-than-before guard + atomic Markdown writes ───────────

def test_fix_epub_guard_restores_when_worse(tmp_path, monkeypatch):
    """after > before → the repair is undone: status "restored", the
    pre-repair content is back, and the after count is re-aligned to the
    before count (the restored file IS the before state)."""
    fake_epubcheck(monkeypatch, [5, 9])
    ep = build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
    with zipfile.ZipFile(ep) as z:
        original_chapter = z.read("ch1.xhtml")
    rec = rp.repair_epub_file(ep, backup_ext="bak")
    assert rec["status"] == "restored"
    assert rec["epubcheck_before"] == 5
    assert rec["epubcheck_after"] == 5          # re-aligned, not the worse 9
    with zipfile.ZipFile(ep) as z:
        assert z.read("ch1.xhtml") == original_chapter   # pre-repair content back
    assert (tmp_path / "book.bak").exists()     # this run's backup remains


def test_fix_epub_guard_fires_without_backup(tmp_path, monkeypatch):
    """--no-backup: the guard still restores — the in-memory original is
    the undo source, so no backup file is required."""
    fake_epubcheck(monkeypatch, [5, 9])
    ep = build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
    with zipfile.ZipFile(ep) as z:
        original_chapter = z.read("ch1.xhtml")
    rec = rp.repair_epub_file(ep, backup_ext=None)
    assert rec["status"] == "restored"
    assert rec["backup"] == "off"
    with zipfile.ZipFile(ep) as z:
        assert z.read("ch1.xhtml") == original_chapter


def test_fix_epub_guard_keeps_equal_or_improved(tmp_path, monkeypatch):
    """The guard fires only on regression evidence: an improved repair
    (after < before) and an equal one (after == before) both stay."""
    fake_epubcheck(monkeypatch, [5, 1])
    ep = build_epub(tmp_path / "better.epub", DIRTY_CHAPTER)
    rec = rp.repair_epub_file(ep, backup_ext="bak")
    assert rec["status"] == "repaired"
    assert rec["epubcheck_after"] == 1

    fake_epubcheck(monkeypatch, [5, 5])
    ep2 = build_epub(tmp_path / "same.epub", DIRTY_CHAPTER)
    rec2 = rp.repair_epub_file(ep2, backup_ext="bak")
    assert rec2["status"] == "repaired"
    assert rec2["epubcheck_after"] == 5


def test_fix_epub_guard_undecidable_keeps_repair(tmp_path, monkeypatch):
    """An absent epubcheck (both counts None) never fires the guard —
    the guard needs evidence, it does not guess."""
    no_epubcheck(monkeypatch)
    ep = build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
    rec = rp.repair_epub_file(ep, backup_ext="bak")
    assert rec["status"] == "repaired"
    assert rec["epubcheck_before"] is None
    assert rec["epubcheck_after"] is None


def test_run_fix_epub_restored_counted(tmp_path, monkeypatch):
    """The summary counts guard-restored files separately; the table's
    STATUS column shows "restored"; the exit code stays 1."""
    fake_epubcheck(monkeypatch, [5, 9])
    build_epub(tmp_path / "a.epub", DIRTY_CHAPTER)
    lines: list[str] = []
    summary = rp.run_fix_epub(tmp_path, backup_ext="bak", emit=lines.append)
    assert summary["restored"] == 1
    assert summary["repaired"] == 0
    assert summary["records"][0]["status"] == "restored"
    assert rp.exit_code_for(summary) == 1
    assert any("restored" in ln for ln in lines)                # table row
    assert any("worse-than-before guard" in ln for ln in lines)  # summary line


def test_exit_code_restored():
    """exit_code_for treats a restored record as findings even if its
    counts were somehow zeroed (the explicit triage signal)."""
    assert rp.exit_code_for({"findings_total": 0, "unreadable": 0,
                             "restored": 1}) == 1
    assert rp.exit_code_for({"findings_total": 0, "unreadable": 0,
                             "restored": 0}) == 0


# ── roadmap 78: structural EPUB doctor ─────────────────────────────────────

_STRUCT_CONTAINER = (
    '<?xml version="1.0"?>\n<container version="1.0" '
    'xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
    '<rootfile full-path="content.opf" '
    'media-type="application/oebps-package+xml"/></rootfiles></container>')
# A dirty OPF: an unreachable xhtml manifest item ("gone"), a dangling
# itemref ("missing"), and a nav item pointing at a real document.
_STRUCT_OPF_DIRTY = (
    '<?xml version="1.0"?>\n'
    '<package xmlns="http://www.idpf.org/2007/opf" version="3.0">'
    '<manifest>'
    '<item id="c1" href="ch1.xhtml" media-type="application/xhtml+xml"/>'
    '<item id="gone" href="gone.xhtml" media-type="application/xhtml+xml"/>'
    '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" '
    'properties="nav"/>'
    '</manifest>'
    '<spine><itemref idref="c1"/><itemref idref="gone"/>'
    '<itemref idref="missing"/></spine></package>')
# The same package with the structural damage reconciled away.
_STRUCT_OPF_CLEAN = (
    '<?xml version="1.0"?>\n'
    '<package xmlns="http://www.idpf.org/2007/opf" version="3.0">'
    '<manifest>'
    '<item id="c1" href="ch1.xhtml" media-type="application/xhtml+xml"/>'
    '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" '
    'properties="nav"/>'
    '</manifest>'
    '<spine><itemref idref="c1"/></spine></package>')
# A dirty nav: one resolving entry, one dangling ("gone.xhtml").
_STRUCT_NAV_DIRTY = (
    '<html xmlns="http://www.w3.org/1999/xhtml" '
    'xmlns:epub="http://www.idpf.org/2007/ops"><body>'
    '<nav epub:type="toc"><ol>'
    '<li><a href="ch1.xhtml">One</a></li>'
    '<li><a href="gone.xhtml">Gone</a></li>'
    '</ol></nav></body></html>')
_STRUCT_NAV_CLEAN = (
    '<html xmlns="http://www.w3.org/1999/xhtml" '
    'xmlns:epub="http://www.idpf.org/2007/ops"><body>'
    '<nav epub:type="toc"><ol>'
    '<li><a href="ch1.xhtml">One</a></li>'
    '</ol></nav></body></html>')
# The same clean package with a fragment-only landmark href (B88): every
# pandoc --toc EPUB carries <a href="#toc"> in its landmarks — a
# same-document reference, never dangling.
_STRUCT_NAV_FRAGMENT = (
    '<html xmlns="http://www.w3.org/1999/xhtml" '
    'xmlns:epub="http://www.idpf.org/2007/ops"><body>'
    '<nav epub:type="toc"><ol>'
    '<li><a href="ch1.xhtml">One</a></li>'
    '</ol></nav>'
    '<nav epub:type="landmarks"><ol>'
    '<li><a href="#toc" epub:type="toc">Table of Contents</a></li>'
    '</ol></nav></body></html>')
# B97: the clean package with an empty-href anchor — HTML5 treats an empty
# href as a reference to the current document, so it is never dangling.
_STRUCT_NAV_EMPTY_HREF = (
    '<html xmlns="http://www.w3.org/1999/xhtml" '
    'xmlns:epub="http://www.idpf.org/2007/ops"><body>'
    '<nav epub:type="toc"><ol>'
    '<li><a href="ch1.xhtml">One</a></li>'
    '<li><a href="">Empty</a></li>'
    '</ol></nav></body></html>')


def _build_struct_epub(path: Path, *, opf: str = _STRUCT_OPF_DIRTY,
                       nav: str | None = _STRUCT_NAV_DIRTY,
                       container: str | None = _STRUCT_CONTAINER) -> Path:
    """A minimal EPUB fixture with switchable structural damage."""
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr("mimetype", "application/epub+zip",
                   compress_type=zipfile.ZIP_STORED)
        if container is not None:
            z.writestr("META-INF/container.xml", container)
        z.writestr("content.opf", opf)
        z.writestr("ch1.xhtml", "<html><body><p>One</p></body></html>")
        if nav is not None:
            z.writestr("nav.xhtml", nav)
    return path


def _struct_entries(path: Path) -> list[tuple[zipfile.ZipInfo, bytes]]:
    with zipfile.ZipFile(path) as z:
        return [(zi, z.read(zi.filename)) for zi in z.infolist()]


def test_structural_engine_healthy_untouched(tmp_path):
    """A healthy package comes back byte-identical with zero findings —
    the churn-free guarantee (roadmap 78)."""
    ep = _build_struct_epub(tmp_path / "healthy.epub",
                            opf=_STRUCT_OPF_CLEAN, nav=_STRUCT_NAV_CLEAN)
    entries = _struct_entries(ep)
    out, findings = rp.compute_structural_repairs(entries)
    assert not any(findings.values())
    assert len(out) == len(entries)
    assert all(a[1] == b[1] for a, b in zip(entries, out, strict=True))


def test_structural_engine_fragment_href_kept(tmp_path):
    """B88: a fragment-only href (#toc) is a same-document reference —
    the nav document itself is the target and exists in the archive, so
    the entry is not dangling. Every pandoc --toc EPUB carries one in its
    landmarks; dropping it churned a healthy book (nav_dangling: 1,
    landmarks emptied, against the byte-identical guarantee)."""
    ep = _build_struct_epub(tmp_path / "frag.epub",
                            opf=_STRUCT_OPF_CLEAN, nav=_STRUCT_NAV_FRAGMENT)
    entries = _struct_entries(ep)
    out, findings = rp.compute_structural_repairs(entries)
    assert not any(findings.values())
    assert len(out) == len(entries)
    assert all(a[1] == b[1] for a, b in zip(entries, out, strict=True))


def test_structural_engine_empty_href_kept(tmp_path):
    """B97: an empty href is a reference to the current document (HTML5) —
    the same rationale as B88's fragment-only skip: the nav document
    itself is the target and exists in the archive, so the entry is never
    dangling and a healthy book stays byte-identical."""
    ep = _build_struct_epub(tmp_path / "empty.epub",
                            opf=_STRUCT_OPF_CLEAN, nav=_STRUCT_NAV_EMPTY_HREF)
    entries = _struct_entries(ep)
    out, findings = rp.compute_structural_repairs(entries)
    assert not any(findings.values())
    assert len(out) == len(entries)
    assert all(a[1] == b[1] for a, b in zip(entries, out, strict=True))


def test_structural_engine_repairs(tmp_path):
    """Dangling itemrefs, an unreachable xhtml manifest item, and a
    dangling nav entry are each repaired and counted (roadmap 78)."""
    ep = _build_struct_epub(tmp_path / "dirty.epub")
    out, findings = rp.compute_structural_repairs(_struct_entries(ep))
    assert findings["spine_dangling"] == 2        # gone + missing
    assert findings["manifest_dangling"] == 1     # gone.xhtml
    assert findings["nav_dangling"] == 1
    assert findings["container_repointed"] == 0
    assert findings["container_written"] == 0
    by_name = {zi.filename: data for zi, data in out}
    opf = by_name["content.opf"].decode()
    assert 'idref="gone"' not in opf and 'idref="missing"' not in opf
    assert 'href="gone.xhtml"' not in opf
    nav = by_name["nav.xhtml"].decode()
    assert "gone.xhtml" not in nav and "ch1.xhtml" in nav


def test_structural_engine_container_repointed(tmp_path):
    """A dangling container rootfile is repointed to the sole .opf entry;
    the OPF reconciliation then runs (roadmap 78)."""
    container = _STRUCT_CONTAINER.replace("content.opf", "wrong.opf")
    ep = _build_struct_epub(tmp_path / "a.epub", container=container)
    out, findings = rp.compute_structural_repairs(_struct_entries(ep))
    assert findings["container_repointed"] == 1
    assert findings["spine_dangling"] == 2        # the reconciliation ran
    cont = next(d for n, d in [(zi.filename, d) for zi, d in out]
                if n == "META-INF/container.xml").decode()
    assert 'full-path="content.opf"' in cont


def test_structural_engine_container_written(tmp_path):
    """A missing container is written from the sole .opf entry, inserted
    after the mimetype (the EPUB ordering convention; roadmap 78)."""
    ep = _build_struct_epub(tmp_path / "a.epub", container=None)
    out, findings = rp.compute_structural_repairs(_struct_entries(ep))
    assert findings["container_written"] == 1
    names = [zi.filename for zi, _ in out]
    assert names[:2] == ["mimetype", "META-INF/container.xml"]


def test_structural_engine_idempotent(tmp_path):
    """The repaired state finds nothing on a second pass (roadmap 78)."""
    ep = _build_struct_epub(tmp_path / "a.epub")
    out, first = rp.compute_structural_repairs(_struct_entries(ep))
    assert any(first.values())
    _again, second = rp.compute_structural_repairs(out)
    assert not any(second.values())


# B91: the same structural damage, but the documents carry HTML named
# entities (&nbsp; — common in calibre-era EPUBs, never in pandoc output).
# ET.fromstring rejects them, so pre-fix the whole document was skipped and
# its genuinely dangling entries went unrepaired.
_STRUCT_OPF_ENTITY = (
    '<?xml version="1.0"?>\n'
    '<package xmlns="http://www.idpf.org/2007/opf" version="3.0">'
    '<manifest>'
    '<item id="c1" href="ch1.xhtml" media-type="application/xhtml+xml"'
    ' title="Chapter&nbsp;One"/>'
    '<item id="gone" href="gone.xhtml" media-type="application/xhtml+xml"/>'
    '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" '
    'properties="nav"/>'
    '</manifest>'
    '<spine><itemref idref="c1"/><itemref idref="gone"/>'
    '<itemref idref="missing"/></spine></package>')
# The dirty nav carrying an entity in its text plus the dangling entry.
_STRUCT_NAV_ENTITY = (
    '<html xmlns="http://www.w3.org/1999/xhtml" '
    'xmlns:epub="http://www.idpf.org/2007/ops"><body>'
    '<nav epub:type="toc"><ol>'
    '<li><a href="ch1.xhtml">One&nbsp;Two</a></li>'
    '<li><a href="gone.xhtml">Gone</a></li>'
    '</ol></nav></body></html>')
# The clean package carrying an entity but no damage — the churn-free
# guarantee must hold: entities ride along only on an actual repair.
_STRUCT_OPF_ENTITY_CLEAN = (
    '<?xml version="1.0"?>\n'
    '<package xmlns="http://www.idpf.org/2007/opf" version="3.0">'
    '<manifest>'
    '<item id="c1" href="ch1.xhtml" media-type="application/xhtml+xml"'
    ' title="Chapter&nbsp;One"/>'
    '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" '
    'properties="nav"/>'
    '</manifest>'
    '<spine><itemref idref="c1"/></spine></package>')
# An unknown entity (&foobar;) is not in the HTML5 table — the OPF stays
# unparseable and the undecidable path is unchanged.
_STRUCT_OPF_UNKNOWN_ENTITY = (
    '<?xml version="1.0"?>\n'
    '<package xmlns="http://www.idpf.org/2007/opf" version="3.0">'
    '<manifest>'
    '<item id="c1" href="ch1.xhtml" media-type="application/xhtml+xml"'
    ' title="Chapter&foobar;One"/>'
    '<item id="gone" href="gone.xhtml" media-type="application/xhtml+xml"/>'
    '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" '
    'properties="nav"/>'
    '</manifest>'
    '<spine><itemref idref="c1"/><itemref idref="gone"/></spine></package>')


def test_structural_engine_entity_safe(tmp_path):
    """B91: an OPF and a nav carrying &nbsp; still reconcile — the named
    entity becomes a numeric character reference before the parse, so the
    dangling entries are repaired instead of the whole document being
    skipped."""
    ep = _build_struct_epub(tmp_path / "entity.epub",
                            opf=_STRUCT_OPF_ENTITY, nav=_STRUCT_NAV_ENTITY)
    entries = _struct_entries(ep)
    out, findings = rp.compute_structural_repairs(entries)
    assert findings["manifest_dangling"] == 1     # gone.xhtml
    assert findings["spine_dangling"] == 2        # gone + missing
    assert findings["nav_dangling"] == 1
    by_name = {zi.filename: data for zi, data in out}
    opf = by_name["content.opf"].decode()
    assert 'idref="gone"' not in opf and 'idref="missing"' not in opf
    assert "Chapter" in opf                       # the entity survives the repair
    nav = by_name["nav.xhtml"].decode()
    assert "gone.xhtml" not in nav and "ch1.xhtml" in nav
    # the repaired documents parse as XML
    ET.fromstring(opf)
    ET.fromstring(nav)


def test_structural_engine_entity_safe_nav(tmp_path):
    """B91: a nav carrying an HTML entity is repaired like any other —
    the dangling entry is dropped and the resolving entry kept."""
    ep = _build_struct_epub(tmp_path / "nav-entity.epub",
                            opf=_STRUCT_OPF_CLEAN, nav=_STRUCT_NAV_ENTITY)
    entries = _struct_entries(ep)
    out, findings = rp.compute_structural_repairs(entries)
    assert findings["nav_dangling"] == 1
    assert not findings["manifest_dangling"] and not findings["spine_dangling"]
    nav = next(d for zi, d in out if zi.filename == "nav.xhtml").decode()
    assert "gone.xhtml" not in nav and "ch1.xhtml" in nav


def test_structural_engine_entity_churn_free(tmp_path):
    """B91: entities alone are not damage — a healthy package carrying
    &nbsp; comes back byte-identical (the rewrite still happens only on
    an actual repair; the churn-free guarantee holds)."""
    ep = _build_struct_epub(tmp_path / "healthy-entity.epub",
                            opf=_STRUCT_OPF_ENTITY_CLEAN, nav=_STRUCT_NAV_CLEAN)
    entries = _struct_entries(ep)
    out, findings = rp.compute_structural_repairs(entries)
    assert not any(findings.values())
    assert all(a[1] == b[1] for a, b in zip(entries, out, strict=True))


def test_structural_engine_unknown_entity_undecidable(tmp_path):
    """B91: an unknown entity (&foobar;) is not in the HTML5 table — the
    OPF stays unparseable and untouched (the undecidable path is
    unchanged); with no nav href resolved, the nav pass does not run."""
    ep = _build_struct_epub(tmp_path / "unknown.epub",
                            opf=_STRUCT_OPF_UNKNOWN_ENTITY,
                            nav=_STRUCT_NAV_CLEAN)
    entries = _struct_entries(ep)
    out, findings = rp.compute_structural_repairs(entries)
    assert not any(findings.values())
    by_in = {zi.filename: data for zi, data in entries}
    by_out = {zi.filename: data for zi, data in out}
    assert by_out["content.opf"] == by_in["content.opf"]
    assert by_out["nav.xhtml"] == by_in["nav.xhtml"]


def test_entity_safe_xml():
    """B91 unit: known HTML named entities become numeric character
    references; the XML predefined five and unknown names pass through
    untouched; numeric character references and semicolon-less names are
    left alone."""
    from pdfs_to_epub.epub import _entity_safe_xml
    assert _entity_safe_xml("a&nbsp;b") == "a&#160;b"
    assert _entity_safe_xml('<a title="x&nbsp;y">') == '<a title="x&#160;y">'
    assert _entity_safe_xml("&COPY;") == "&#169;"     # case variant, HTML5 table
    assert _entity_safe_xml("&amp;&lt;&gt;&quot;&apos;") == "&amp;&lt;&gt;&quot;&apos;"
    assert _entity_safe_xml("&foobar;") == "&foobar;"
    assert _entity_safe_xml("&#160;&#xA0;&nbsp") == "&#160;&#xA0;&nbsp"


def test_repair_epub_file_structural_pass(tmp_path, monkeypatch):
    """--fix-epub repairs the package structure alongside the content
    documents; a second run finds nothing (roadmap 78 + the 72
    idempotency contract)."""
    no_epubcheck(monkeypatch)
    ep = _build_struct_epub(tmp_path / "book.epub")
    rec = rp.repair_epub_file(ep, backup_ext=None)
    assert rec["status"] == "repaired"
    assert rec["findings"]["spine_dangling"] == 2
    assert rec["findings"]["manifest_dangling"] == 1
    assert rec["findings"]["nav_dangling"] == 1
    with zipfile.ZipFile(ep) as z:
        assert 'idref="missing"' not in z.read("content.opf").decode()
    rec2 = rp.repair_epub_file(ep, backup_ext=None)
    assert rec2["status"] == "clean"              # idempotent at the mode


def test_repair_epub_file_structural_dry_run(tmp_path, monkeypatch):
    """Dry run reports the structural repairs without writing (roadmap 78)."""
    no_epubcheck(monkeypatch)
    ep = _build_struct_epub(tmp_path / "book.epub")
    original = ep.read_bytes()
    rec = rp.repair_epub_file(ep, backup_ext=None, dry_run=True)
    assert rec["status"] == "would-change"
    assert rec["findings"]["spine_dangling"] == 2
    assert ep.read_bytes() == original


def test_rebuild_skips_structural_pass(tmp_path, monkeypatch):
    """The rebuild path does not run the structural pass — pandoc
    re-derives the structure from the source Markdown (roadmap 74+78)."""
    no_epubcheck(monkeypatch)
    ep = _build_struct_epub(tmp_path / "book.epub")
    (tmp_path / "book.md").write_text("# T\n\nBody.\n")
    fake_make_epub(monkeypatch, write=ep.read_bytes())
    rec = rp.rebuild_epub_file(ep, backup_ext=None)
    assert rec["status"] == "rebuilt"
    assert not any(rec["findings"].values())      # structural pass not run


def test_cli_fix_epub_structural(tmp_path, monkeypatch, capsys):
    """--fix-epub end to end repairs the package structure and exits 1
    on the structural findings (roadmap 78)."""
    no_epubcheck(monkeypatch)
    _build_struct_epub(tmp_path / "book.epub")
    rc = main(["--fix-epub", str(tmp_path)])
    assert rc == 1
    out = capsys.readouterr().out
    assert "spine_dangling" in out                # the REPAIRS column
    assert (tmp_path / "book.bak").exists()


# ── roadmap 77: corpus-scale repair performance ─────────────────────────────

def _counting_probe(monkeypatch, *, counts: list[int] | None = None):
    """Patch the repair probe with a call counter; returns the counter dict.

    ``counts`` follows the fake_epubcheck convention (one count per
    consecutive call); omitted probes answer zero ERROR lines. The counter
    pins that the ``--no-epubcheck`` skip runs no probe at all.
    """
    calls = {"n": 0}

    def probe(path, **kw):
        i = calls["n"]
        calls["n"] += 1
        n = counts[i] if counts else 0
        return True, [], [f"ERROR({i})"] * n

    monkeypatch.setattr(rp, "run_epubcheck", probe)
    return calls


def test_repair_epub_file_epubcheck_skip(tmp_path, monkeypatch):
    """``epubcheck=False`` runs no probe: counts None (the record shape is
    identical to an absent binary), triage undecidable on a changed file,
    the repair itself is unaffected (roadmap 77)."""
    calls = _counting_probe(monkeypatch, counts=[3])
    ep = build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
    rec = rp.repair_epub_file(ep, backup_ext="bak", epubcheck=False)
    assert calls["n"] == 0                          # the probe never ran
    assert rec["status"] == "repaired"              # the repair pass is unaffected
    assert rec["epubcheck_before"] is None
    assert rec["epubcheck_after"] is None
    assert rec["triage"] == rp.TRIAGE_UNDECIDABLE   # no evidence to compare
    assert (tmp_path / "book.bak").exists()         # backup semantics unchanged


def test_repair_epub_file_epubcheck_skip_clean(tmp_path, monkeypatch):
    """A clean file under the skip: counts None, triage clean — the verdict
    does not depend on the probe (no repairs were needed either way)."""
    calls = _counting_probe(monkeypatch)
    ep = build_epub(tmp_path / "clean.epub")
    rec = rp.repair_epub_file(ep, backup_ext="bak", epubcheck=False)
    assert calls["n"] == 0
    assert rec["status"] == "clean"
    assert rec["epubcheck_before"] is None
    assert rec["epubcheck_after"] is None
    assert rec["triage"] == rp.TRIAGE_CLEAN


def test_fix_epub_guard_never_fires_under_skip(tmp_path, monkeypatch):
    """A regressing repair under the skip stays in place — the guard needs
    both counts decidable and the skip provides none (no evidence, no
    undo; the probe would have said 5 → 9)."""
    _counting_probe(monkeypatch, counts=[5, 9])
    ep = build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
    with zipfile.ZipFile(ep) as z:
        original_chapter = z.read("ch1.xhtml")
    rec = rp.repair_epub_file(ep, backup_ext="bak", epubcheck=False)
    assert rec["status"] == "repaired"              # not "restored" — the guard stayed silent
    assert rec["epubcheck_before"] is None
    assert rec["epubcheck_after"] is None
    with zipfile.ZipFile(ep) as z:
        assert z.read("ch1.xhtml") != original_chapter   # the repair is in place


def test_rebuild_epub_file_epubcheck_skip(tmp_path, monkeypatch):
    """Under the skip the rebuild passes it to ``make_epub`` (the build-time
    probe is suppressed) and runs no repair probe: counts None, triage
    undecidable, status rebuilt (roadmap 77)."""
    calls = _counting_probe(monkeypatch)
    ep = build_epub(tmp_path / "a.epub", DIRTY_CHAPTER)
    (tmp_path / "a.md").write_text("# T\n\nBody.\n")
    captured: list[dict] = []
    fake_make_epub(monkeypatch, write=ep.read_bytes(), captured=captured)

    rec = rp.rebuild_epub_file(ep, backup_ext="bak", epubcheck=False)
    assert calls["n"] == 0                          # no repair probe ran
    assert captured[0]["kw"]["epubcheck"] is False  # the skip passed through
    assert rec["status"] == "rebuilt"
    assert rec["epubcheck_before"] is None
    assert rec["epubcheck_after"] is None
    assert rec["triage"] == rp.TRIAGE_UNDECIDABLE


def test_rebuild_epub_file_epubcheck_default_threads_probe(tmp_path, monkeypatch):
    """Default (``epubcheck=True``): ``make_epub`` receives the flag and the
    repair probes run — the skip is opt-in, the default surface unchanged."""
    calls = _counting_probe(monkeypatch)
    ep = build_epub(tmp_path / "a.epub", DIRTY_CHAPTER)
    (tmp_path / "a.md").write_text("# T\n\nBody.\n")
    captured: list[dict] = []
    fake_make_epub(monkeypatch, write=ep.read_bytes(), captured=captured)

    rp.rebuild_epub_file(ep, backup_ext="bak")
    assert captured[0]["kw"]["epubcheck"] is True
    assert calls["n"] == 2                          # before + after


def test_run_fix_epub_skip_summary(tmp_path, monkeypatch):
    """The skip leaves the summary shape intact: residual 0, triage
    undecidable counted, the table renders "—" in the EPUBCHECK column."""
    calls = _counting_probe(monkeypatch, counts=[2])
    build_epub(tmp_path / "a.epub", DIRTY_CHAPTER)
    build_epub(tmp_path / "b.epub")
    lines: list[str] = []
    summary = rp.run_fix_epub(tmp_path, backup_ext="bak", emit=lines.append,
                              epubcheck=False)
    assert calls["n"] == 0
    assert summary["repaired"] == 1
    assert summary["clean"] == 1
    assert summary["epubcheck_residual"] == 0
    assert summary["triage"][rp.TRIAGE_UNDECIDABLE] == 1
    assert summary["triage"][rp.TRIAGE_CLEAN] == 1
    assert rp.exit_code_for(summary) == 1           # findings still drive the exit code
    assert any("—" in ln for ln in lines)           # the EPUBCHECK column renders "—"


def test_fix_epub_jobs_parallel_matches_serial(tmp_path, monkeypatch):
    """``jobs=N`` runs the same per-file work as the serial default: the
    records keep target order and every summary count agrees (roadmap 77).
    The probe reports unavailable on both paths, so nothing depends on
    probe call order."""
    no_epubcheck(monkeypatch)
    for tree in ("a", "b"):
        root = tmp_path / tree
        root.mkdir()
        build_epub(root / "a.epub", DIRTY_CHAPTER)
        build_epub(root / "b.epub", DIRTY_CHAPTER)
        build_epub(root / "c.epub")
    serial = rp.run_fix_epub(tmp_path / "a", backup_ext="bak")
    parallel = rp.run_fix_epub(tmp_path / "b", backup_ext="bak", jobs=4)
    assert [Path(r["file"]).name for r in serial["records"]] == \
           [Path(r["file"]).name for r in parallel["records"]]   # target order held
    for key in ("files", "repaired", "restored", "clean", "unreadable", "failed",
                "findings_total", "backups_written", "backups_kept",
                "epubcheck_residual", "rebuilt", "no_source", "rebuild_failed"):
        assert serial[key] == parallel[key], key
    assert serial["triage"] == parallel["triage"]
    assert [r["status"] for r in parallel["records"]] == \
           ["repaired", "repaired", "clean"]


def test_fix_epub_jobs_concurrent_probes(tmp_path, monkeypatch):
    """``jobs=N`` dispatches the per-file work concurrently: a reusable
    barrier requiring N simultaneous probes trips only under the pool —
    every probe of every dirty file passes it (roadmap 77)."""
    import threading

    barrier = threading.Barrier(3, timeout=2)
    hits = {"n": 0}

    def probe(path, **kw):
        try:
            barrier.wait()
            hits["n"] += 1
        except threading.BrokenBarrierError:
            pass        # serial path: the barrier never reaches 3 parties
        return True, [], []

    monkeypatch.setattr(rp, "run_epubcheck", probe)
    for name in ("a", "b", "c"):
        build_epub(tmp_path / f"{name}.epub", DIRTY_CHAPTER)

    summary = rp.run_fix_epub(tmp_path, backup_ext=None, jobs=3)
    assert summary["repaired"] == 3
    # 3 dirty files × 2 probes each; the barrier resets after each trip, so
    # all six probes pass — the pool genuinely ran them N-way concurrent.
    assert hits["n"] == 6


def test_fix_epub_jobs_serial_barrier_stays_broken(tmp_path, monkeypatch):
    """Serial control: the same barrier never trips at ``jobs=1`` — the
    concurrency pin above is not trivially satisfied (roadmap 77)."""
    import threading

    barrier = threading.Barrier(3, timeout=2)
    hits = {"n": 0}

    def probe(path, **kw):
        try:
            barrier.wait()
            hits["n"] += 1
        except threading.BrokenBarrierError:
            pass
        return True, [], []

    monkeypatch.setattr(rp, "run_epubcheck", probe)
    for name in ("a", "b", "c"):
        build_epub(tmp_path / f"{name}.epub", DIRTY_CHAPTER)

    summary = rp.run_fix_epub(tmp_path, backup_ext=None)
    assert summary["repaired"] == 3
    assert hits["n"] == 0


def test_fix_epub_rebuild_dispatch_parallel(tmp_path, monkeypatch):
    """The rebuild dispatch resolves on the calling thread: under ``jobs>1``
    the EPUB with a source Markdown rebuilds, the one without falls back to
    repair and counts in ``no_source`` — records keep target order (the
    workers never race on the ``.md`` check, roadmap 77)."""
    no_epubcheck(monkeypatch)
    fake_make_epub(monkeypatch, captured=[])
    build_epub(tmp_path / "no-md.epub", DIRTY_CHAPTER)
    build_epub(tmp_path / "with-md.epub", DIRTY_CHAPTER)
    (tmp_path / "with-md.md").write_text("# T\n\nBody.\n")

    summary = rp.run_fix_epub(tmp_path, backup_ext=None, rebuild=True, jobs=4)
    assert summary["rebuilt"] == 1
    assert summary["no_source"] == 1
    # Sorted target order: no-md.epub before with-md.epub — the records hold it.
    assert [Path(r["file"]).name for r in summary["records"]] == \
           ["no-md.epub", "with-md.epub"]
    statuses = {Path(r["file"]).name: r["status"] for r in summary["records"]}
    assert statuses == {"no-md.epub": "repaired", "with-md.epub": "rebuilt"}


# ── roadmap 77: CLI surface (--no-epubcheck, --jobs in repair modes) ────────

def test_clino_epubcheck_requires_fix_epub(tmp_path, capsys):
    """``--no-epubcheck`` is a modifier on ``--fix-epub`` only — bare, or
    with ``--fix-markdown``, it exits 2 (roadmap 77)."""
    assert main(["--no-epubcheck"]) == 2
    assert "requires --fix-epub" in capsys.readouterr().err
    build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
    assert main(["--fix-markdown", str(tmp_path), "--no-epubcheck"]) == 2
    assert "requires --fix-epub" in capsys.readouterr().err


def test_cli_fix_epubno_epubcheck(tmp_path, monkeypatch, capsys):
    """``--fix-epub --no-epubcheck`` repairs without any probe; the JSON
    summary carries None counts and a zero residual (roadmap 77)."""
    calls = _counting_probe(monkeypatch, counts=[2])
    build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
    rc = main(["--fix-epub", str(tmp_path), "--no-epubcheck", "--json"])
    assert calls["n"] == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["repaired"] == 1
    assert summary["records"][0]["epubcheck_before"] is None
    assert summary["records"][0]["epubcheck_after"] is None
    assert summary["epubcheck_residual"] == 0
    assert rc == 1                                  # findings still drive the exit code
    with zipfile.ZipFile(tmp_path / "book.epub") as z:
        assert "<br />" in z.read("ch1.xhtml").decode()   # the repair happened


def test_cli_repair_jobs_validation(tmp_path, capsys):
    """``--jobs`` is validated in the repair mode too — the same [1, 64]
    bound as the conversion path (exit 2, roadmap 77)."""
    assert main(["--fix-epub", str(tmp_path), "--jobs", "0"]) == 2
    assert "jobs" in capsys.readouterr().err
    assert main(["--fix-epub", str(tmp_path), "--jobs", "65"]) == 2
    assert "jobs" in capsys.readouterr().err


def test_cli_fix_epub_jobs_passes_through(tmp_path, monkeypatch, capsys):
    """``--fix-epub --jobs N`` reaches the runner (the records come back
    intact under ``--json``, roadmap 77)."""
    no_epubcheck(monkeypatch)
    build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
    rc = main(["--fix-epub", str(tmp_path), "--jobs", "2", "--json"])
    assert rc == 1
    summary = json.loads(capsys.readouterr().out)
    assert summary["repaired"] == 1


def test_gui_bridgeno_epubcheck_ignored(tmp_path, capsys):
    """``--no-epubcheck`` is CLI-only — the bridge reports it ignored and
    writes nothing (the GUI has no repair surface, roadmap 77)."""
    cfg = tmp_path / "settings.yml"
    cfg.write_text("dpi: 300\n")
    bridge(["--fix-epub", str(tmp_path), "--no-epubcheck"], settings_file=str(cfg))
    assert yaml.safe_load(cfg.read_text()) == {"dpi": 300}      # settings untouched
    err = capsys.readouterr().err
    assert "--no-epubcheck" in err
    assert "--fix-epub" in err
