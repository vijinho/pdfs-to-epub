"""Hermetic tests for the on-demand repair modes (roadmap 71).

No OCR, no pandoc — the markdown fixtures are written directly. Covers:
resolve_markdown_targets (single file, recursive walk, non-.md, missing,
empty dir), backup_path_for (default/override/dot-strip/blank),
repair_markdown_file (backup-before-repair write, dry-run no-write, clean
no-backup, existing backup wins, --no-backup, idempotency, unreadable),
run_fix_markdown (summary counts + table output + dry-run) and its exit-code
mapping, plus the CLI wiring (--fix-markdown with --dry-run/--backup/
--no-backup/--json, bare-path cwd default, validation exits 2) and the
GUI-bridge ignore.
"""

import json

import pytest
import yaml

import pdfs_to_epub.repair as rp
from pdfs_to_epub.cli import main
from pdfs_to_epub.gui_bridge import bridge

# A dirty markdown fixture: one heading page-anchor span (RSC-005) and one
# bare <br> (JHR fix 5) — two distinct repair categories.
DIRTY = "# T\n\n## <span id=\"page-1-0\"></span>H\n\nx<br>y\n"
# A clean fixture: no tags, no emphasis chars, no front matter.
CLEAN = "# T\n\nClean body text.\n"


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
    """Exit codes: 1 when findings or unreadable files, else 0."""
    assert rp.exit_code_for({"findings_total": 0, "unreadable": 0}) == 0
    assert rp.exit_code_for({"findings_total": 3, "unreadable": 0}) == 1
    assert rp.exit_code_for({"findings_total": 0, "unreadable": 1}) == 1
    assert (rp.EXIT_CLEAN, rp.EXIT_FINDINGS, rp.EXIT_ERROR) == (0, 1, 2)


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
    """--backup/--no-backup require --fix-markdown; the two conflict."""
    assert main(["--backup=orig"]) == 2
    assert "require --fix-markdown" in capsys.readouterr().err
    assert main(["--no-backup"]) == 2
    assert "require --fix-markdown" in capsys.readouterr().err
    assert main(["--fix-markdown", str(tmp_path), "--backup=orig",
                 "--no-backup"]) == 2
    assert "conflicts" in capsys.readouterr().err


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


# ── GUI bridge: CLI-only flag ──────────────────────────────────────────────

def test_gui_bridge_fix_markdown_ignored(tmp_path, capsys):
    """Roadmap 71: --fix-markdown is CLI-only — the bridge reports it
    ignored and writes nothing (the GUI has no repair surface)."""
    cfg = tmp_path / "settings.yml"
    cfg.write_text("dpi: 300\n")
    bridge(["--fix-markdown", str(tmp_path)], settings_file=str(cfg))
    assert yaml.safe_load(cfg.read_text()) == {"dpi": 300}      # settings untouched
    assert "--fix-markdown" in capsys.readouterr().err