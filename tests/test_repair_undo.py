"""Real tests for the repair undo mode (roadmap 103 — repair.run_undo).

Walk-restore undo (approach (a), stateless): every ``*.<ext>`` backup under
the target is restored onto its original — located by sniffing the backup's
first bytes (zip magic → .epub sibling, text → .md sibling) — then the
backup is removed, so a completed repair pass returns the tree to its
pre-pass state. Covers the sniff helper, the runner (both branches, dry-run,
custom extension, nested trees, per-file failure continuation, usage
errors), the CLI wiring (--undo with --dry-run/--backup/--json, bare-path
cwd default, validation exits), and the GUI-bridge ignore.
"""

import json
from pathlib import Path

import pytest
import yaml
from helpers import build_epub

import pdfs_to_epub.repair as rp
from pdfs_to_epub.cli import main
from pdfs_to_epub.gui_bridge import bridge

# ── _backup_original ──────────────────────────────────────────────────────


def test_backup_original_sniffs_zip_and_text(tmp_path):
    """The zip magic means an .epub original; anything else means .md —
    including an empty backup (no magic bytes to read)."""
    zip_backup = build_epub(tmp_path / "z.bak")     # real zip → .epub
    assert rp._backup_original(zip_backup) == tmp_path / "z.epub"

    text_backup = tmp_path / "t.bak"
    text_backup.write_text("# hi\n")
    assert rp._backup_original(text_backup) == tmp_path / "t.md"

    empty = tmp_path / "e.bak"
    empty.write_bytes(b"")
    assert rp._backup_original(empty) == tmp_path / "e.md"


# ── run_undo ──────────────────────────────────────────────────────────────


def test_undo_restores_md_and_epub_backups(tmp_path):
    """Both sniff branches: a text backup restores its .md sibling and a
    zip backup its .epub sibling; each backup is removed after the restore
    (the pass is undone — the backup is spent)."""
    (tmp_path / "book.bak").write_text("# original\n")
    build_epub(tmp_path / "guide.bak")
    lines = []
    summary = rp.run_undo(tmp_path, emit=lines.append)
    assert summary["restored"] == 2 and summary["failed"] == 0
    assert (tmp_path / "book.md").read_text() == "# original\n"
    assert (tmp_path / "guide.epub").exists()
    assert not (tmp_path / "book.bak").exists()
    assert not (tmp_path / "guide.bak").exists()
    assert any("restored" in line for line in lines)


def test_undo_dry_run_touches_nothing(tmp_path):
    """Dry run reports would-restore and leaves every file in place."""
    (tmp_path / "book.bak").write_text("# original\n")
    summary = rp.run_undo(tmp_path, dry_run=True, emit=lambda *a: None)
    assert summary["would_restore"] == 1 and summary["restored"] == 0
    assert (tmp_path / "book.bak").exists()
    assert not (tmp_path / "book.md").exists()


def test_undo_custom_extension(tmp_path):
    """backup_ext selects which extension to restore; the default .bak is
    left untouched."""
    (tmp_path / "book.orig").write_text("# original\n")
    (tmp_path / "book.bak").write_text("# newer\n")
    summary = rp.run_undo(tmp_path, backup_ext="orig", emit=lambda *a: None)
    assert summary["restored"] == 1
    assert (tmp_path / "book.md").read_text() == "# original\n"
    assert (tmp_path / "book.bak").exists()          # the other extension stands


def test_undo_nested_tree_sorted(tmp_path):
    """Backups in subfolders are found (recursive walk) in sorted order."""
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "b.bak").write_text("# b\n")
    (tmp_path / "a.bak").write_text("# a\n")
    summary = rp.run_undo(tmp_path, emit=lambda *a: None)
    assert summary["restored"] == 2
    order = [Path(r["backup"]).name for r in summary["records"]]
    assert order == sorted(order)


def test_undo_per_file_failure_continues(tmp_path, monkeypatch):
    """B89 convention: a per-file failure records status "failed" and the
    batch continues — a failing copy (patched: the bad backup's read raises)
    fails its record; the healthy file still restores."""
    (tmp_path / "good.bak").write_text("# good\n")
    (tmp_path / "bad.bak").write_text("# bad\n")

    real_copy2 = rp.shutil.copy2

    def fail_bad(src, dst, **kw):
        """Test helper: fail_bad — the bad backup's copy raises."""
        if Path(src).name == "bad.bak":
            raise PermissionError(13, "read-only file system")
        return real_copy2(src, dst, **kw)

    monkeypatch.setattr(rp.shutil, "copy2", fail_bad)
    summary = rp.run_undo(tmp_path, emit=lambda *a: None)
    assert summary["restored"] == 1 and summary["failed"] == 1
    assert (tmp_path / "good.md").read_text() == "# good\n"
    failed = [r for r in summary["records"] if r["status"] == "failed"]
    assert failed and "error" in failed[0]
    assert (tmp_path / "bad.bak").exists()          # a failed restore keeps the backup


def test_undo_usage_errors(tmp_path):
    """A file target and a tree without backups are usage errors (the CLI
    maps them to exit 2)."""
    f = tmp_path / "book.bak"
    f.write_text("# x\n")
    with pytest.raises(ValueError, match="not a directory"):
        rp.run_undo(f, emit=lambda *a: None)

    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(ValueError, match=r"no \.bak backups"):
        rp.run_undo(empty, emit=lambda *a: None)


def test_undo_progress_fires_per_backup(tmp_path):
    """Roadmap 108: the progress callback fires at each backup's restore
    start with (index, total, path) — the GUI's feedback seam."""
    (tmp_path / "a.bak").write_text("# first\n")
    (tmp_path / "b.bak").write_text("# second\n")
    seen: list[tuple[int, int, str]] = []
    rp.run_undo(tmp_path, backup_ext="bak",
                progress=lambda i, t, p: seen.append((i, t, p)))
    assert [i for i, _, _ in seen] == [1, 2]      # 1-based, sorted order
    assert all(t == 2 for _, t, _ in seen)        # the total is the backup count
    assert [Path(p).name for _, _, p in seen] == ["a.bak", "b.bak"]


# ── CLI wiring ────────────────────────────────────────────────────────────


def test_cli_undo_folder(tmp_path, capsys):
    """--undo DIR restores the backups, exits 0, and reports the summary."""
    (tmp_path / "book.bak").write_text("# original\n")
    rc = main(["--undo", str(tmp_path)])
    assert rc == 0
    out = capsys.readouterr().out
    assert "restored" in out and "book.md" in out
    assert (tmp_path / "book.md").read_text() == "# original\n"
    assert not (tmp_path / "book.bak").exists()


def test_cli_undo_dry_run(tmp_path, capsys):
    """--undo --dry-run reports would-restore without touching the tree."""
    (tmp_path / "book.bak").write_text("# original\n")
    rc = main(["--undo", str(tmp_path), "--dry-run"])
    assert rc == 0
    assert "would-restore" in capsys.readouterr().out
    assert (tmp_path / "book.bak").exists()
    assert not (tmp_path / "book.md").exists()


def test_cli_undo_json(tmp_path, capsys):
    """--undo --json emits the summary as JSON."""
    (tmp_path / "book.bak").write_text("# original\n")
    rc = main(["--undo", str(tmp_path), "--json"])
    assert rc == 0
    data = json.loads(capsys.readouterr().out)
    assert data["restored"] == 1 and data["failed"] == 0


def test_cli_undo_backup_override(tmp_path):
    """--backup=orig --undo restores the .orig backups."""
    (tmp_path / "book.orig").write_text("# original\n")
    assert main(["--undo", str(tmp_path), "--backup=orig"]) == 0
    assert (tmp_path / "book.md").read_text() == "# original\n"


def test_cli_undo_bare_uses_cwd(tmp_path, monkeypatch):
    """Bare --undo walks the working directory (no output/source fallback —
    the repair-mode target semantics)."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "book.bak").write_text("# original\n")
    assert main(["--undo"]) == 0
    assert (tmp_path / "book.md").exists()


def test_cli_undo_failed_restore_exits_1(tmp_path, capsys, monkeypatch):
    """A per-file failure exits 1 (the batch ran; one restore failed)."""
    (tmp_path / "good.bak").write_text("# good\n")
    (tmp_path / "bad.bak").write_text("# bad\n")

    real_copy2 = rp.shutil.copy2

    def fail_bad(src, dst, **kw):
        """Test helper: fail_bad — the bad backup's copy raises."""
        if Path(src).name == "bad.bak":
            raise PermissionError(13, "read-only file system")
        return real_copy2(src, dst, **kw)

    monkeypatch.setattr(rp.shutil, "copy2", fail_bad)
    rc = main(["--undo", str(tmp_path)])
    assert rc == 1
    assert "failed" in capsys.readouterr().out


def test_cli_undo_and_fix_markdown_exclusive(tmp_path, capsys):
    """B92 extended (roadmap 103): --undo and a repair mode are mutually
    exclusive — passing two modes exits 2 with a conflict error instead of
    silently running the repair and ignoring the undo; nothing runs."""
    (tmp_path / "book.bak").write_text("# original\n")
    rc = main(["--fix-markdown", str(tmp_path), "--undo", str(tmp_path)])
    assert rc == 2
    err = capsys.readouterr().err
    assert "mutually exclusive" in err
    assert "--undo" in err
    # nothing ran — the backup stands, no original was written
    assert (tmp_path / "book.bak").exists()
    assert not (tmp_path / "book.md").exists()


def test_cli_undo_no_backups_exits_2(tmp_path, capsys):
    """A tree without backups is a usage error — exit 2."""
    rc = main(["--undo", str(tmp_path)])
    assert rc == 2
    assert "no .bak backups" in capsys.readouterr().err


def test_cli_backup_requires_a_mode(tmp_path, capsys):
    """--backup without any repair/undo mode is a conflict — exit 2; the
    error names all three modes."""
    rc = main(["--backup=orig", str(tmp_path)])
    assert rc == 2
    assert "--fix-markdown, --fix-epub, or --undo" in capsys.readouterr().err


# ── GUI bridge: CLI-only flag ─────────────────────────────────────────────


def test_gui_bridge_undo_ignored(tmp_path, capsys):
    """Roadmap 103: --undo is CLI-only in the bridge — reported ignored,
    settings untouched (the bridge carries no undo surface)."""
    cfg = tmp_path / "settings.yml"
    cfg.write_text("dpi: 300\n")
    bridge(["--undo", str(tmp_path)], settings_file=str(cfg))
    assert yaml.safe_load(cfg.read_text()) == {"dpi": 300}
    assert "--undo" in capsys.readouterr().err