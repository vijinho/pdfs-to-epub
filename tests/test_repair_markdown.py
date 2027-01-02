"""Hermetic tests for the markdown repair mode (roadmap 71/72 — the markdown
side).

No OCR, no pandoc, no real epubcheck — the markdown fixtures are written
directly. Covers: resolve_markdown_targets / backup_path_for /
repair_markdown_file (backup-before-repair write, dry-run no-write, clean
no-backup, existing backup wins, --no-backup, idempotency, unreadable),
run_fix_markdown (summary counts + table output + dry-run) and its
exit-code mapping, the CLI wiring (--fix-markdown with --dry-run/--backup/
--no-backup/--json, bare-path cwd default, validation exits 2), the
GUI-bridge ignore, and the roadmap-75 atomic-write behaviour (content and
mode preserved; a crash mid-write leaves the original). The epub side
lives in test_repair_epub.py, the rebuild mode in test_repair_rebuild.py,
triage + queue in test_repair_triage.py.

Split out of test_repair.py (roadmap 116) so each file maps to
one part of the module; shared fixtures live in helpers.py.
"""

import json
import threading
from pathlib import Path

import pytest
import yaml
from helpers import CLEAN, DIRTY

import pdfs_to_epub.repair as rp
from pdfs_to_epub.cli import main
from pdfs_to_epub.gui_bridge import bridge

# ── resolve_markdown_targets ──────────────────────────────────────────────

def test_resolve_single_md_file(tmp_path):
    """A single .md file resolves to itself."""
    md = tmp_path / "a.md"
    md.write_text(CLEAN)
    assert rp.resolve_markdown_targets(md) == [md]


def test_resolve_rejects_non_md_file(tmp_path):
    """A non-.md file is a usage error (ValueError → CLI exit 2)."""
    txt = tmp_path / "notes.txt"
    txt.write_text("x")
    with pytest.raises(ValueError, match="not a Markdown file"):
        rp.resolve_markdown_targets(txt)


def test_resolve_walks_directory_sorted(tmp_path):
    """A directory is walked recursively; results are sorted and directories
    named *.md are not files."""
    (tmp_path / "sub").mkdir()
    (tmp_path / "b.md").write_text(CLEAN)
    (tmp_path / "sub" / "a.md").write_text(CLEAN)
    (tmp_path / "notes.txt").write_text("x")
    (tmp_path / "dir.md").mkdir()  # a directory, not a file — excluded
    targets = rp.resolve_markdown_targets(tmp_path)
    # sorted() on Paths orders by path parts (house convention:
    # corpus_verify sorts its rglob the same way).
    assert targets == [tmp_path / "b.md", tmp_path / "sub" / "a.md"]


def test_resolve_empty_dir_and_missing_raise(tmp_path):
    """An empty directory and a missing path are usage errors."""
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(ValueError, match="no Markdown files"):
        rp.resolve_markdown_targets(empty)
    with pytest.raises(ValueError, match="does not exist"):
        rp.resolve_markdown_targets(tmp_path / "missing")


# ── backup_path_for ───────────────────────────────────────────────────────

def test_backup_path_extension_rules(tmp_path):
    """Backup path = stem + .<ext> beside the file; default/override/dot-strip."""
    md = tmp_path / "book.md"
    assert rp.backup_path_for(md, "bak") == tmp_path / "book.bak"
    assert rp.backup_path_for(md, "orig") == tmp_path / "book.orig"
    assert rp.backup_path_for(md, ".orig") == tmp_path / "book.orig"  # dot stripped
    assert rp.backup_path_for(md, "") == tmp_path / "book.bak"        # blank → default
    assert rp.backup_path_for(md, "  ") == tmp_path / "book.bak"      # blank after strip


# ── repair_markdown_file ──────────────────────────────────────────────────

def test_repair_writes_backup_then_file(tmp_path):
    """Dirty file: the backup holds the original bytes, the file is repaired."""
    md = tmp_path / "book.md"
    md.write_text(DIRTY)
    rec = rp.repair_markdown_file(md, backup_ext="bak")
    assert rec["status"] == "repaired"
    assert rec["backup"] == "written"
    assert rec["findings"]["page_spans"] == 1 and rec["findings"]["br_void"] == 1
    assert (tmp_path / "book.bak").read_text() == DIRTY     # original preserved
    text = md.read_text()
    assert "## <span" not in text          # heading cleaned (span moved out)
    assert "<br>" not in text              # bare <br> normalised


def test_repair_dry_run_writes_nothing(tmp_path):
    """Dry run computes the repairs but writes neither backup nor file."""
    md = tmp_path / "book.md"
    md.write_text(DIRTY)
    rec = rp.repair_markdown_file(md, backup_ext="bak", dry_run=True)
    assert rec["status"] == "would-change"
    assert rec["backup"] == "would-write"
    assert any(rec["findings"].values())
    assert md.read_text() == DIRTY
    assert not (tmp_path / "book.bak").exists()


def test_repair_clean_file_no_backup(tmp_path):
    """A clean file gets no backup and no write; status clean."""
    md = tmp_path / "clean.md"
    md.write_text(CLEAN)
    rec = rp.repair_markdown_file(md, backup_ext="bak")
    assert rec["status"] == "clean"
    assert rec["backup"] == "—"
    assert not any(rec["findings"].values())
    assert md.read_text() == CLEAN
    assert not (tmp_path / "clean.bak").exists()


def test_repair_existing_backup_wins(tmp_path):
    """An existing backup is never overwritten — the true original survives."""
    md = tmp_path / "book.md"
    md.write_text(DIRTY)
    backup = tmp_path / "book.bak"
    backup.write_text("THE TRUE ORIGINAL")
    rec = rp.repair_markdown_file(md, backup_ext="bak")
    assert rec["status"] == "repaired"
    assert rec["backup"] == "kept"
    assert backup.read_text() == "THE TRUE ORIGINAL"
    assert "## <span" not in md.read_text()  # the file itself is still repaired


def test_repair_no_backup_flag(tmp_path):
    """backup_ext None disables the backup; the file is still repaired."""
    md = tmp_path / "book.md"
    md.write_text(DIRTY)
    rec = rp.repair_markdown_file(md, backup_ext=None)
    assert rec["status"] == "repaired"
    assert rec["backup"] == "off"
    assert not (tmp_path / "book.bak").exists()
    assert "## <span" not in md.read_text()


def test_repair_backup_extension_override(tmp_path):
    """--backup=orig writes <stem>.orig instead of <stem>.bak."""
    md = tmp_path / "book.md"
    md.write_text(DIRTY)
    rec = rp.repair_markdown_file(md, backup_ext="orig")
    assert rec["backup"] == "written"
    assert (tmp_path / "book.orig").read_text() == DIRTY
    assert not (tmp_path / "book.bak").exists()


def test_repair_is_idempotent(tmp_path):
    """A second repair run finds nothing — the escape guard is stable."""
    md = tmp_path / "book.md"
    md.write_text(DIRTY)
    first = rp.repair_markdown_file(md, backup_ext="bak")
    second = rp.repair_markdown_file(md, backup_ext="bak")
    assert first["status"] == "repaired"
    assert second["status"] == "clean"
    assert not any(second["findings"].values())


def test_repair_unreadable(tmp_path):
    """An unreadable target is recorded, not raised — status unreadable."""
    d = tmp_path / "dir.md"   # read_text on a directory raises (OSError)
    d.mkdir()
    rec = rp.repair_markdown_file(d, backup_ext="bak")
    assert rec["status"] == "unreadable"
    assert rec["backup"] == "—"


# ── run_fix_markdown + exit codes ─────────────────────────────────────────

def test_run_fix_markdown_summary(tmp_path):
    """Folder run: per-file records, summary counts, findings total, table."""
    (tmp_path / "a.md").write_text(DIRTY)
    (tmp_path / "b.md").write_text(DIRTY)
    (tmp_path / "c.md").write_text(CLEAN)
    lines: list[str] = []
    summary = rp.run_fix_markdown(tmp_path, backup_ext="bak", emit=lines.append)
    assert summary["files"] == 3
    assert summary["repaired"] == 2
    assert summary["clean"] == 1
    assert summary["unreadable"] == 0
    # page_spans + br_void per dirty file — two findings each.
    assert summary["findings_total"] == 4
    assert summary["backups_written"] == 2
    assert summary["backups_kept"] == 0
    assert len(summary["records"]) == 3
    assert any("FILE" in ln and "STATUS" in ln for ln in lines)      # header
    assert any("a.md" in ln and "repaired" in ln for ln in lines)    # dirty row
    assert any("c.md" in ln and "clean" in ln for ln in lines)       # clean row
    assert any("Summary:" in ln for ln in lines)                     # summary line


def test_run_fix_markdown_dry_run(tmp_path):
    """Dry run: nothing written, statuses would-change, summary agrees."""
    (tmp_path / "a.md").write_text(DIRTY)
    summary = rp.run_fix_markdown(tmp_path, backup_ext="bak", dry_run=True,
                                  emit=lambda *a: None)
    assert summary["dry_run"] is True
    assert summary["records"][0]["status"] == "would-change"
    assert (tmp_path / "a.md").read_text() == DIRTY
    assert not (tmp_path / "a.bak").exists()


def test_exit_code_mapping():
    """Exit codes: 1 when findings, unreadable files, or failed files
    (B89), else 0."""
    assert rp.exit_code_for({"findings_total": 0, "unreadable": 0}) == 0
    assert rp.exit_code_for({"findings_total": 3, "unreadable": 0}) == 1
    assert rp.exit_code_for({"findings_total": 0, "unreadable": 1}) == 1
    assert rp.exit_code_for({"findings_total": 0, "unreadable": 0,
                             "failed": 1}) == 1
    assert (rp.EXIT_CLEAN, rp.EXIT_FINDINGS, rp.EXIT_ERROR) == (0, 1, 2)


def test_fix_markdown_write_failure_records_and_continues(tmp_path,
                                                           monkeypatch):
    """B89: a per-file write failure (OSError from the atomic write)
    records status "failed" (triage undecidable) and the batch continues —
    the clean file never reaches the write and stays clean; the failed
    record counts as findings in the exit code. B95: the record reports
    the backup state computed before the failing write — the .bak this
    run wrote is not hidden ("written", counted in backups_written)."""
    (tmp_path / "a.md").write_text(CLEAN)     # clean — returns before write
    (tmp_path / "b.md").write_text(DIRTY)     # dirty — the write raises

    def raise_oserror(target, text):
        raise PermissionError(13, "read-only file system")

    monkeypatch.setattr(rp, "_write_text_atomically", raise_oserror)
    summary = rp.run_fix_markdown(tmp_path, backup_ext="bak",
                                  emit=lambda *a: None)
    by_name = {Path(r["file"]).name: r for r in summary["records"]}
    assert by_name["a.md"]["status"] == "clean"
    assert by_name["b.md"]["status"] == "failed"
    assert by_name["b.md"]["triage"] == rp.TRIAGE_UNDECIDABLE
    assert by_name["b.md"]["backup"] == "written"       # B95
    assert (tmp_path / "b.bak").exists()                # the backup is real
    assert summary["failed"] == 1 and summary["clean"] == 1
    assert summary["backups_written"] == 1              # B95
    assert rp.exit_code_for(summary) == 1


def test_write_text_atomically_fsyncs_the_deliverable(tmp_path, monkeypatch):
    """Roadmap 121: the repaired-Markdown deliverable write opts into crash
    durability — the file fsync and the directory fsync each fire."""
    import pdfs_to_epub.json_utils as json_utils
    calls = []
    monkeypatch.setattr(json_utils.os, "fsync", lambda fd: calls.append(fd))
    rp._write_text_atomically(tmp_path / "a.md", "# hi")
    assert (tmp_path / "a.md").read_text() == "# hi"
    assert len(calls) == 2  # file fsync + directory fsync


# ── Cancel seam (roadmap 104) ──────────────────────────────────────────────

def test_fix_markdown_cancel_event_stops_between_files(tmp_path):
    """Roadmap 104: a pre-set cancel event stops the pass before the first
    file — the summary reports cancelled with zero records and the tree is
    untouched (the GUI cancel seam at the runner level)."""
    (tmp_path / "book.md").write_text(DIRTY)
    cancel = threading.Event()
    cancel.set()
    summary = rp.run_fix_markdown(tmp_path, backup_ext=None, cancel=cancel)
    assert summary["cancelled"] is True
    assert summary["records"] == []
    assert (tmp_path / "book.md").read_text() == DIRTY   # nothing ran


def test_fix_markdown_keyboard_interrupt_records_partial(tmp_path, monkeypatch):
    """Roadmap 104: a KeyboardInterrupt (Ctrl-C) mid-batch stops between
    files — the partial summary reports the processed file and cancelled
    (the CLI's interruptibility mirrors the GUI's event)."""
    (tmp_path / "a.md").write_text(DIRTY)
    (tmp_path / "b.md").write_text(DIRTY)
    calls = {"n": 0}
    real = rp.repair_markdown_file

    def interrupt_on_second(t, **kw):
        """Test helper: interrupt_on_second — the second file raises."""
        calls["n"] += 1
        if calls["n"] == 2:
            raise KeyboardInterrupt
        return real(t, **kw)

    monkeypatch.setattr(rp, "repair_markdown_file", interrupt_on_second)
    summary = rp.run_fix_markdown(tmp_path, backup_ext=None)
    assert summary["cancelled"] is True
    assert summary["files"] == 1          # the interrupted file records nothing


# ── Progress seam (roadmap 108) ────────────────────────────────────────────

def test_fix_markdown_progress_fires_per_file_in_order(tmp_path):
    """Roadmap 108: the progress callback fires at each file's start with
    (index, total, path) in target order — the GUI's feedback seam."""
    (tmp_path / "a.md").write_text(DIRTY)
    (tmp_path / "b.md").write_text(DIRTY)
    seen: list[tuple[int, int, str]] = []
    rp.run_fix_markdown(tmp_path, backup_ext=None,
                        progress=lambda i, t, p: seen.append((i, t, p)))
    assert [i for i, _, _ in seen] == [1, 2]      # 1-based, in order
    assert all(t == 2 for _, t, _ in seen)        # the total is the target count
    assert [Path(p).name for _, _, p in seen] == ["a.md", "b.md"]


# ── CLI wiring ────────────────────────────────────────────────────────────

def test_cli_fix_markdown_folder(tmp_path, capsys):
    """--fix-markdown DIR repairs in place, backs up, exits 1 on findings."""
    (tmp_path / "book.md").write_text(DIRTY)
    rc = main(["--fix-markdown", str(tmp_path)])
    assert rc == 1
    out = capsys.readouterr().out
    assert "repaired" in out and "book.md" in out
    assert (tmp_path / "book.bak").read_text() == DIRTY
    assert "## <span" not in (tmp_path / "book.md").read_text()


def test_cli_fix_markdown_clean_exits_0(tmp_path, capsys):
    """A clean tree exits 0 (no findings)."""
    (tmp_path / "book.md").write_text(CLEAN)
    assert main(["--fix-markdown", str(tmp_path)]) == 0
    assert "clean" in capsys.readouterr().out


def test_cli_fix_markdown_dry_run(tmp_path, capsys):
    """--dry-run computes and reports without writing."""
    (tmp_path / "book.md").write_text(DIRTY)
    rc = main(["--fix-markdown", str(tmp_path), "--dry-run"])
    assert rc == 1
    out = capsys.readouterr().out
    assert "would-change" in out
    assert (tmp_path / "book.md").read_text() == DIRTY
    assert not (tmp_path / "book.bak").exists()


def test_cli_fix_markdown_backup_override(tmp_path):
    """--backup=orig writes <stem>.orig; no .bak."""
    (tmp_path / "book.md").write_text(DIRTY)
    assert main(["--fix-markdown", str(tmp_path), "--backup=orig"]) == 1
    assert (tmp_path / "book.orig").read_text() == DIRTY
    assert not (tmp_path / "book.bak").exists()


def test_cli_fix_markdown_no_backup(tmp_path):
    """--no-backup repairs without a backup file."""
    (tmp_path / "book.md").write_text(DIRTY)
    assert main(["--fix-markdown", str(tmp_path), "--no-backup"]) == 1
    assert not (tmp_path / "book.bak").exists()
    assert "## <span" not in (tmp_path / "book.md").read_text()


def test_cli_repair_modes_mutually_exclusive(tmp_path, capsys):
    """B92: the two repair modes are mutually exclusive — passing both
    exits 2 with a conflict error instead of silently running the markdown
    mode and ignoring --fix-epub (the pre-order B92 reported). The check
    also closes the --rebuild silent-ignore case: the conflict fires
    before any mode dispatch, so nothing runs."""
    (tmp_path / "book.md").write_text(DIRTY)
    rc = main(["--fix-markdown", str(tmp_path), "--fix-epub", str(tmp_path)])
    assert rc == 2
    assert "mutually exclusive" in capsys.readouterr().err
    # nothing ran — the markdown file is untouched and carries no backup
    assert (tmp_path / "book.md").read_text() == DIRTY
    assert not (tmp_path / "book.bak").exists()
    # the same conflict fires with the --rebuild modifier attached
    capsys.readouterr()
    rc = main(["--fix-markdown", str(tmp_path), "--fix-epub", str(tmp_path),
               "--rebuild"])
    assert rc == 2
    assert "mutually exclusive" in capsys.readouterr().err
    assert (tmp_path / "book.md").read_text() == DIRTY


def test_cli_fix_markdown_existing_backup_kept(tmp_path, capsys):
    """An existing backup wins — the STATUS column reports 'backup-kept'
    (recorded decision 2026-12-30) and the backup survives untouched."""
    (tmp_path / "book.md").write_text(DIRTY)
    (tmp_path / "book.bak").write_text("TRUE ORIGINAL")
    assert main(["--fix-markdown", str(tmp_path)]) == 1
    out = capsys.readouterr().out
    assert "backup-kept" in out
    assert (tmp_path / "book.bak").read_text() == "TRUE ORIGINAL"


def test_cli_fix_markdown_single_file(tmp_path):
    """PATH may be a single .md file."""
    md = tmp_path / "note.md"
    md.write_text(DIRTY)
    assert main(["--fix-markdown", str(md)]) == 1
    assert "## <span" not in md.read_text()


def test_cli_fix_markdown_bare_uses_cwd(tmp_path, monkeypatch):
    """Bare --fix-markdown (no PATH) targets the working directory."""
    (tmp_path / "book.md").write_text(DIRTY)
    monkeypatch.chdir(tmp_path)
    assert main(["--fix-markdown"]) == 1
    assert (tmp_path / "book.bak").exists()


def test_cli_fix_markdown_bad_path(tmp_path, capsys):
    """Missing path / non-.md file / empty dir are usage errors (exit 2)."""
    assert main(["--fix-markdown", str(tmp_path / "missing")]) == 2
    assert "does not exist" in capsys.readouterr().err
    txt = tmp_path / "notes.txt"
    txt.write_text("x")
    assert main(["--fix-markdown", str(txt)]) == 2
    assert "not a Markdown file" in capsys.readouterr().err
    empty = tmp_path / "empty"
    empty.mkdir()
    assert main(["--fix-markdown", str(empty)]) == 2
    assert "no Markdown files" in capsys.readouterr().err


def test_cli_backup_flag_validation(tmp_path, capsys):
    """--backup/--no-backup require a repair/undo mode; the two conflict."""
    assert main(["--backup=orig"]) == 2
    assert "require --fix-markdown, --fix-epub, or --undo" in capsys.readouterr().err
    assert main(["--no-backup"]) == 2
    assert "require --fix-markdown, --fix-epub, or --undo" in capsys.readouterr().err
    assert main(["--fix-markdown", str(tmp_path), "--backup=orig",
                 "--no-backup"]) == 2
    assert "conflicts" in capsys.readouterr().err


def test_cli_plain_markdown_requires_fix_markdown(tmp_path, capsys):
    """Roadmap 135: --plain-markdown is a modifier on --fix-markdown only —
    passing it with any other mode (or bare) fails fast with exit 2, like
    every other modifier validation."""
    assert main(["--plain-markdown"]) == 2
    assert "--plain-markdown requires --fix-markdown" in capsys.readouterr().err
    assert main(["--plain-markdown", "--fix-epub", str(tmp_path)]) == 2
    assert "--plain-markdown requires --fix-markdown" in capsys.readouterr().err


def test_cli_plain_markdown_keeps_handwritten_emphasis(tmp_path):
    """Roadmap 135: --plain-markdown skips the emphasis-escape pass — a
    hand-written book below the legacy-emphasis gate keeps its **bold** and
    asterisk runs raw (the file stays clean — no repair write, exit 0).
    Without the flag the same body escapes (the OCR default path is
    unchanged)."""
    body = "Some **bold** phrase and a lone * stray.\n"
    (tmp_path / "hand.md").write_text(body)
    assert main(["--fix-markdown", str(tmp_path / "hand.md"),
                 "--plain-markdown"]) == 0  # clean — nothing escaped
    assert (tmp_path / "hand.md").read_text() == body
    # The default path on the same body escapes every run.
    (tmp_path / "ocr.md").write_text(body)
    assert main(["--fix-markdown", str(tmp_path / "ocr.md")]) == 1
    text = (tmp_path / "ocr.md").read_text()
    assert "\\*\\*bold\\*\\*" in text


def test_cli_fix_markdown_json(tmp_path, capsys):
    """--json emits the summary as JSON and suppresses the table."""
    (tmp_path / "book.md").write_text(DIRTY)
    rc = main(["--fix-markdown", str(tmp_path), "--json"])
    assert rc == 1
    out = capsys.readouterr().out
    payload = json.loads(out)
    assert payload["files"] == 1 and payload["repaired"] == 1
    assert payload["findings_total"] == 2
    assert "FILE" not in out  # table suppressed under --json


def test_cli_repair_mode_oserror_exit_2(tmp_path, monkeypatch, capsys):
    """B89: an OSError on the target path maps to the usage exit code with
    an Error: message — never a raw traceback (the no-traceback convention;
    per-file failures never reach this catch — they record "failed")."""

    def raise_oserror(path):
        raise OSError(13, "permission denied")

    monkeypatch.setattr(rp, "resolve_epub_targets", raise_oserror)
    rc = main(["--fix-epub", str(tmp_path)])
    assert rc == 2
    assert "Error: [Errno 13] permission denied" in capsys.readouterr().err


# ── GUI bridge: CLI-only flag ──────────────────────────────────────────────

def test_gui_bridge_fix_markdown_ignored(tmp_path, capsys):
    """Roadmap 71: --fix-markdown is CLI-only — the bridge reports it
    ignored and writes nothing (the GUI has no repair surface). Roadmap 135:
    --plain-markdown (a CLI-only repair modifier — the GUI repair dialog
    rides the default) is reported ignored the same way."""
    cfg = tmp_path / "settings.yml"
    cfg.write_text("dpi: 300\n")
    bridge(["--fix-markdown", str(tmp_path), "--plain-markdown"],
           settings_file=str(cfg))
    assert yaml.safe_load(cfg.read_text()) == {"dpi": 300}      # settings untouched
    err = capsys.readouterr().err
    assert "--fix-markdown" in err
    assert "--plain-markdown" in err


def test_fix_markdown_atomic_write_preserves_content_and_mode(tmp_path):
    """The repaired Markdown write is atomic: correct content, the
    original permission bits survive (mkstemp creates 0600), and no
    .tmp residue is left behind."""
    md = tmp_path / "a.md"
    md.write_text(DIRTY)
    md.chmod(0o640)
    rec = rp.repair_markdown_file(md, backup_ext=None)
    assert rec["status"] == "repaired"
    assert "<br />" in md.read_text(encoding="utf-8")
    assert (md.stat().st_mode & 0o777) == 0o640
    assert not list(tmp_path.glob("*.tmp"))


def test_fix_markdown_crash_mid_write_leaves_original(tmp_path, monkeypatch):
    """A failure between the tmp write and the replace leaves the
    original file untouched with no .tmp residue — the crash-safety
    point of the atomic write (roadmap 75)."""
    md = tmp_path / "a.md"
    md.write_text(DIRTY)
    original = md.read_bytes()

    def boom(*a, **kw):
        raise OSError("replace failed")

    monkeypatch.setattr(rp.os, "replace", boom)
    with pytest.raises(OSError):
        rp.repair_markdown_file(md, backup_ext=None)
    assert md.read_bytes() == original
    assert not list(tmp_path.glob("*.tmp"))
