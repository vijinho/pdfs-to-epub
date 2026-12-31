"""Hermetic tests for the on-demand repair modes (roadmap 71/72).

No OCR, no pandoc, no real epubcheck — the markdown fixtures are written
directly and the EPUB fixtures are written directly as zip archives; the
epubcheck probe is monkeypatched for determinism (the same convention as
test_corpus_verify.py). Covers: resolve_markdown_targets /
resolve_epub_targets (single file, recursive walk, wrong suffix, missing,
empty dir), backup_path_for (default/override/dot-strip/blank),
repair_markdown_file (backup-before-repair write, dry-run no-write, clean
no-backup, existing backup wins, --no-backup, idempotency, unreadable),
run_fix_markdown (summary counts + table output + dry-run) and its
exit-code mapping, plus the CLI wiring (--fix-markdown with --dry-run/
--backup/--no-backup/--json, bare-path cwd default, validation exits 2)
and the GUI-bridge ignore. Item 72 mirrors all of it for --fix-epub:
repair_epub_file (xhtml repairs in place, zip ordering preserved, non-xhtml
entries untouched, epubcheck before/after counts, corrupt zip unreadable),
run_fix_epub (summary + epubcheck residual in the exit code), and the CLI
surface. Roadmap 80 pins the needs-reconversion → reprocessing-queue
wiring: one repair-triage record beside the repair root per verdict, a
single-file PATH queues beside the file's own directory, dry runs never
queue. Roadmap 77 pins the corpus-scale performance surface: the
``epubcheck`` skip runs no probe (counts None, triage undecidable, the
worse-than-before guard silent), ``jobs`` parallelises the per-file work
with target order and every summary count identical to the serial
default, the rebuild dispatch resolves on the calling thread (``no_source``
fixed before dispatch), and the CLI surface for ``--no-epubcheck``
(modifier validation, JSON counts, bridge ignore) plus ``--jobs``
validation in the repair modes.
"""

import json
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import pytest
import yaml

import pdfs_to_epub.repair as rp
from pdfs_to_epub.cli import main
from pdfs_to_epub.gui_bridge import bridge

# A dirty markdown fixture: one heading page-anchor span (RSC-005) and one
# bare <br> (the magazine fix 5) — two distinct repair categories.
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
    """--backup/--no-backup require a repair mode; the two conflict."""
    assert main(["--backup=orig"]) == 2
    assert "require --fix-markdown or --fix-epub" in capsys.readouterr().err
    assert main(["--no-backup"]) == 2
    assert "require --fix-markdown or --fix-epub" in capsys.readouterr().err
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
    ignored and writes nothing (the GUI has no repair surface)."""
    cfg = tmp_path / "settings.yml"
    cfg.write_text("dpi: 300\n")
    bridge(["--fix-markdown", str(tmp_path)], settings_file=str(cfg))
    assert yaml.safe_load(cfg.read_text()) == {"dpi": 300}      # settings untouched
    assert "--fix-markdown" in capsys.readouterr().err


# ── item 72: --fix-epub fixtures and helpers ───────────────────────────────

# A dirty XHTML chapter: bare <br> (the magazine fix 5), crossed em/strong (the magazine fix
# 6), and an unclosed <p> (B46) — four findings across three categories.
DIRTY_CHAPTER = (
    "<html xmlns=\"http://www.w3.org/1999/xhtml\"><head><title>t</title></head>"
    "<body><p>a<br>b</p>\n<em>x<strong>y</em></strong>\n<p>unclosed\n"
    "</body></html>")
# A clean chapter: one closed paragraph, no artifacts.
CLEAN_CHAPTER = (
    "<html xmlns=\"http://www.w3.org/1999/xhtml\"><head><title>t</title></head>"
    "<body><p>Clean body.</p></body></html>")
_CONTAINER = ("<?xml version=\"1.0\"?>\n<container version=\"1.0\" "
              "xmlns=\"urn:oasis:names:tc:opendocument:xmlns:container\">"
              "<rootfiles><rootfile full-path=\"content.opf\" "
              "media-type=\"application/oebps-package+xml\"/></rootfiles>"
              "</container>")


def _build_epub(path: Path, chapter: str = CLEAN_CHAPTER, *, corrupt: bool = False,
                extra: bytes | None = None) -> Path:
    """Write a minimal EPUB fixture (mimetype + container + OPF + one chapter).

    Mimetype is stored uncompressed first (the EPUB rule); the rest deflate
    (the default writer compression) so ordering/compression preservation is
    observable. ``corrupt`` writes garbage bytes; ``extra`` adds a non-xhtml
    entry that must survive repair byte-identical.
    """
    if corrupt:
        path.write_bytes(b"this is not a zip archive, just bytes")
        return path
    opf = ("<?xml version=\"1.0\"?>\n<package xmlns=\"http://www.idpf.org/2007/opf\" "
           "version=\"3.0\"><manifest><item id=\"c1\" href=\"ch1.xhtml\" "
           "media-type=\"application/xhtml+xml\"/></manifest>"
           "<spine><itemref idref=\"c1\"/></spine></package>")
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr("mimetype", "application/epub+zip",
                   compress_type=zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml", _CONTAINER)
        z.writestr("content.opf", opf)
        if extra is not None:
            z.writestr("OEBPS/style.css", extra)
        z.writestr("ch1.xhtml", chapter)
    return path


def _no_epubcheck(monkeypatch):
    """Force the epubcheck probe to report unavailable (deterministic tests).

    Patches repair's own reference — _epubcheck_count resolves run_epubcheck
    from this module's globals at call time (the test_corpus_verify B77
    lesson: patch the module's reference, not the shared stdlib/shutil).
    """
    monkeypatch.setattr(rp, "run_epubcheck", lambda path, **kw: (False, [], []))


def _fake_epubcheck(monkeypatch, counts: list[int]):
    """Fake probe returning one ERROR/FATAL count per consecutive call.

    Each call returns ``counts[i]`` fake ERROR lines (last value repeats
    once exhausted). Makes the before/after count propagation observable
    without the real binary.
    """
    calls = {"n": 0}

    def probe(path, **kw):
        i = min(calls["n"], len(counts) - 1)
        calls["n"] += 1
        return True, [], [f"ERROR({i})"] * counts[i]

    monkeypatch.setattr(rp, "run_epubcheck", probe)


# ── resolve_epub_targets ───────────────────────────────────────────────────

def test_resolve_single_epub_file(tmp_path):
    """A single .epub file resolves to itself."""
    ep = _build_epub(tmp_path / "a.epub")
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
    _build_epub(tmp_path / "b.epub")
    _build_epub(tmp_path / "sub" / "a.epub")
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
    _no_epubcheck(monkeypatch)
    ep = _build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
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
    _no_epubcheck(monkeypatch)
    ep = _build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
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
    _no_epubcheck(monkeypatch)
    ep = _build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
    ep.chmod(0o640)
    rec = rp.repair_epub_file(ep, backup_ext=None)
    assert rec["status"] == "repaired"
    assert (ep.stat().st_mode & 0o777) == 0o640
    assert not list(tmp_path.glob("*.tmp"))


def test_fix_epub_non_xhtml_entries_untouched(tmp_path, monkeypatch):
    """Only *.xhtml documents are repaired; mimetype/container/OPF/CSS are
    byte-identical after the rewrite."""
    _no_epubcheck(monkeypatch)
    css = b"body { color: black; }\n"
    ep = _build_epub(tmp_path / "book.epub", DIRTY_CHAPTER, extra=css)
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
    _no_epubcheck(monkeypatch)
    ep = _build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
    original = ep.read_bytes()
    rec = rp.repair_epub_file(ep, backup_ext="bak", dry_run=True)
    assert rec["status"] == "would-change"
    assert rec["backup"] == "would-write"
    assert any(rec["findings"].values())
    assert ep.read_bytes() == original
    assert not (tmp_path / "book.bak").exists()


def test_fix_epub_clean_no_backup(tmp_path, monkeypatch):
    """A clean EPUB gets no backup and no write; status clean."""
    _no_epubcheck(monkeypatch)
    ep = _build_epub(tmp_path / "clean.epub")
    original = ep.read_bytes()
    rec = rp.repair_epub_file(ep, backup_ext="bak")
    assert rec["status"] == "clean"
    assert rec["backup"] == "—"
    assert not any(rec["findings"].values())
    assert ep.read_bytes() == original
    assert not (tmp_path / "clean.bak").exists()


def test_fix_epub_existing_backup_wins(tmp_path, monkeypatch):
    """An existing backup is never overwritten — the true original survives."""
    _no_epubcheck(monkeypatch)
    ep = _build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
    (tmp_path / "book.bak").write_bytes(b"THE TRUE ORIGINAL")
    rec = rp.repair_epub_file(ep, backup_ext="bak")
    assert rec["status"] == "repaired"
    assert rec["backup"] == "kept"
    assert (tmp_path / "book.bak").read_bytes() == b"THE TRUE ORIGINAL"
    with zipfile.ZipFile(ep) as z:
        assert "<br />" in z.read("ch1.xhtml").decode()   # still repaired


def test_fix_epub_no_backup_flag(tmp_path, monkeypatch):
    """backup_ext None disables the backup; the EPUB is still repaired."""
    _no_epubcheck(monkeypatch)
    ep = _build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
    rec = rp.repair_epub_file(ep, backup_ext=None)
    assert rec["status"] == "repaired"
    assert rec["backup"] == "off"
    assert not (tmp_path / "book.bak").exists()


def test_fix_epub_backup_extension_override(tmp_path, monkeypatch):
    """--backup=orig writes <stem>.orig instead of <stem>.bak."""
    _no_epubcheck(monkeypatch)
    ep = _build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
    original = ep.read_bytes()
    rec = rp.repair_epub_file(ep, backup_ext="orig")
    assert rec["backup"] == "written"
    assert (tmp_path / "book.orig").read_bytes() == original
    assert not (tmp_path / "book.bak").exists()


def test_fix_epub_is_idempotent(tmp_path, monkeypatch):
    """A second repair run finds nothing — every pass is stable."""
    _no_epubcheck(monkeypatch)
    ep = _build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
    first = rp.repair_epub_file(ep, backup_ext="bak")
    second = rp.repair_epub_file(ep, backup_ext="bak")
    assert first["status"] == "repaired"
    assert second["status"] == "clean"
    assert not any(second["findings"].values())


def test_fix_epub_unreadable(tmp_path, monkeypatch):
    """A corrupt archive is recorded, not raised — status unreadable."""
    _no_epubcheck(monkeypatch)
    ep = _build_epub(tmp_path / "bad.epub", corrupt=True)
    rec = rp.repair_epub_file(ep, backup_ext="bak")
    assert rec["status"] == "unreadable"
    assert rec["backup"] == "—"
    assert rec["documents"] == 0


def test_fix_epub_epubcheck_counts(tmp_path, monkeypatch):
    """epubcheck before/after counts propagate from the shared probe; a
    clean file reports after == before (nothing rewritten)."""
    _fake_epubcheck(monkeypatch, [3, 1])
    ep = _build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
    rec = rp.repair_epub_file(ep, backup_ext=None)
    assert rec["epubcheck_before"] == 3
    assert rec["epubcheck_after"] == 1


def test_fix_epub_epubcheck_clean_file(tmp_path, monkeypatch):
    """A clean file records the residual count on both sides."""
    _fake_epubcheck(monkeypatch, [0])
    ep = _build_epub(tmp_path / "clean.epub")
    rec = rp.repair_epub_file(ep, backup_ext="bak")
    assert rec["status"] == "clean"
    assert rec["epubcheck_before"] == 0
    assert rec["epubcheck_after"] == 0


def test_fix_epub_epubcheck_unavailable(tmp_path, monkeypatch):
    """Absent binary → counts None (recorded, never fatal)."""
    _no_epubcheck(monkeypatch)
    ep = _build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
    rec = rp.repair_epub_file(ep, backup_ext=None)
    assert rec["epubcheck_before"] is None
    assert rec["epubcheck_after"] is None


def test_fix_epub_epubcheck_failed_run_recorded(tmp_path, monkeypatch):
    """A failed epubcheck run (the probe raises) is recorded as None —
    never fatal; the repair itself still succeeds."""
    def probe(path, **kw):
        raise RuntimeError("epubcheck exploded")

    monkeypatch.setattr(rp, "run_epubcheck", probe)
    ep = _build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
    rec = rp.repair_epub_file(ep, backup_ext=None)
    assert rec["status"] == "repaired"          # the repair pass is unaffected
    assert rec["epubcheck_before"] is None
    assert rec["epubcheck_after"] is None


# ── run_fix_epub + exit codes ──────────────────────────────────────────────

def test_run_fix_epub_summary(tmp_path, monkeypatch):
    """Folder run: per-file records, summary counts, table, epubcheck
    residual summed across files."""
    _fake_epubcheck(monkeypatch, [2, 0])
    _build_epub(tmp_path / "a.epub", DIRTY_CHAPTER)
    _build_epub(tmp_path / "b.epub", DIRTY_CHAPTER)
    _build_epub(tmp_path / "c.epub")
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
    _fake_epubcheck(monkeypatch, [5])
    _build_epub(tmp_path / "stuck.epub")   # clean markup, stubborn epubcheck
    lines: list[str] = []
    summary = rp.run_fix_epub(tmp_path, backup_ext="bak", emit=lines.append)
    assert summary["clean"] == 1
    assert summary["epubcheck_residual"] == 5
    assert rp.exit_code_for(summary) == 1
    assert any("→" in ln for ln in lines)       # before→after column rendered


def test_run_fix_epub_dry_run(tmp_path, monkeypatch):
    """Dry run: nothing written, statuses would-change, summary agrees."""
    _no_epubcheck(monkeypatch)
    ep = _build_epub(tmp_path / "a.epub", DIRTY_CHAPTER)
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
    _no_epubcheck(monkeypatch)
    _build_epub(tmp_path / "a.epub", DIRTY_CHAPTER)   # dirty — write raises
    _build_epub(tmp_path / "b.epub", CLEAN_CHAPTER)   # clean — no write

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


# ── CLI wiring: --fix-epub ─────────────────────────────────────────────────

def test_cli_fix_epub_folder(tmp_path, monkeypatch, capsys):
    """--fix-epub DIR repairs in place, backs up, exits 1 on findings."""
    _no_epubcheck(monkeypatch)
    _build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
    rc = main(["--fix-epub", str(tmp_path)])
    assert rc == 1
    out = capsys.readouterr().out
    assert "repaired" in out and "book.epub" in out
    assert (tmp_path / "book.bak").exists()
    with zipfile.ZipFile(tmp_path / "book.epub") as z:
        assert "<br />" in z.read("ch1.xhtml").decode()


def test_cli_fix_epub_clean_exits_0(tmp_path, monkeypatch, capsys):
    """A clean tree exits 0 (no findings, no residual)."""
    _no_epubcheck(monkeypatch)
    _build_epub(tmp_path / "book.epub")
    assert main(["--fix-epub", str(tmp_path)]) == 0
    assert "clean" in capsys.readouterr().out


def test_cli_fix_epub_dry_run(tmp_path, monkeypatch, capsys):
    """--dry-run computes and reports without writing."""
    _no_epubcheck(monkeypatch)
    ep = _build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
    original = ep.read_bytes()
    rc = main(["--fix-epub", str(tmp_path), "--dry-run"])
    assert rc == 1
    assert "would-change" in capsys.readouterr().out
    assert ep.read_bytes() == original
    assert not (tmp_path / "book.bak").exists()


def test_cli_fix_epub_backup_override(tmp_path, monkeypatch):
    """--backup=orig writes <stem>.orig; no .bak."""
    _no_epubcheck(monkeypatch)
    _build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
    assert main(["--fix-epub", str(tmp_path), "--backup=orig"]) == 1
    assert (tmp_path / "book.orig").exists()
    assert not (tmp_path / "book.bak").exists()


def test_cli_fix_epub_no_backup(tmp_path, monkeypatch):
    """--no-backup repairs without a backup file."""
    _no_epubcheck(monkeypatch)
    _build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
    assert main(["--fix-epub", str(tmp_path), "--no-backup"]) == 1
    assert not (tmp_path / "book.bak").exists()


def test_cli_fix_epub_existing_backup_kept(tmp_path, monkeypatch, capsys):
    """An existing backup wins — the STATUS column reports 'backup-kept'
    (same recorded decision as --fix-markdown)."""
    _no_epubcheck(monkeypatch)
    _build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
    (tmp_path / "book.bak").write_bytes(b"TRUE ORIGINAL")
    assert main(["--fix-epub", str(tmp_path)]) == 1
    assert "backup-kept" in capsys.readouterr().out
    assert (tmp_path / "book.bak").read_bytes() == b"TRUE ORIGINAL"


def test_cli_fix_epub_single_file(tmp_path, monkeypatch):
    """PATH may be a single .epub file."""
    _no_epubcheck(monkeypatch)
    ep = _build_epub(tmp_path / "note.epub", DIRTY_CHAPTER)
    assert main(["--fix-epub", str(ep)]) == 1
    with zipfile.ZipFile(ep) as z:
        assert "<br />" in z.read("ch1.xhtml").decode()


def test_cli_fix_epub_bare_uses_cwd(tmp_path, monkeypatch):
    """Bare --fix-epub (no PATH) targets the working directory."""
    _no_epubcheck(monkeypatch)
    _build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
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
    _no_epubcheck(monkeypatch)
    _build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
    rc = main(["--fix-epub", str(tmp_path), "--json"])
    assert rc == 1
    out = capsys.readouterr().out
    payload = json.loads(out)
    assert payload["files"] == 1 and payload["repaired"] == 1
    assert payload["findings_total"] == 4
    assert "FILE" not in out  # table suppressed under --json


def test_cli_backup_flag_with_fix_epub(tmp_path, monkeypatch):
    """--backup/--no-backup are valid with --fix-epub (no --fix-markdown)."""
    _no_epubcheck(monkeypatch)
    _build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
    assert main(["--fix-epub", str(tmp_path), "--backup=orig"]) == 1
    assert (tmp_path / "book.orig").exists()
    _build_epub(tmp_path / "second.epub", DIRTY_CHAPTER)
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
    _fake_epubcheck(monkeypatch, [5, 9])
    ep = _build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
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
    _fake_epubcheck(monkeypatch, [5, 9])
    ep = _build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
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
    _fake_epubcheck(monkeypatch, [5, 1])
    ep = _build_epub(tmp_path / "better.epub", DIRTY_CHAPTER)
    rec = rp.repair_epub_file(ep, backup_ext="bak")
    assert rec["status"] == "repaired"
    assert rec["epubcheck_after"] == 1

    _fake_epubcheck(monkeypatch, [5, 5])
    ep2 = _build_epub(tmp_path / "same.epub", DIRTY_CHAPTER)
    rec2 = rp.repair_epub_file(ep2, backup_ext="bak")
    assert rec2["status"] == "repaired"
    assert rec2["epubcheck_after"] == 5


def test_fix_epub_guard_undecidable_keeps_repair(tmp_path, monkeypatch):
    """An absent epubcheck (both counts None) never fires the guard —
    the guard needs evidence, it does not guess."""
    _no_epubcheck(monkeypatch)
    ep = _build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
    rec = rp.repair_epub_file(ep, backup_ext="bak")
    assert rec["status"] == "repaired"
    assert rec["epubcheck_before"] is None
    assert rec["epubcheck_after"] is None


def test_run_fix_epub_restored_counted(tmp_path, monkeypatch):
    """The summary counts guard-restored files separately; the table's
    STATUS column shows "restored"; the exit code stays 1."""
    _fake_epubcheck(monkeypatch, [5, 9])
    _build_epub(tmp_path / "a.epub", DIRTY_CHAPTER)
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


# ── roadmap 73: repairability triage ───────────────────────────────────────

def _vocab_words(n: int) -> list[str]:
    """The first n distinct alphabetic vocabulary words (sorted —
    deterministic; the bundled 10k reference is cached by text_quality)."""
    vocab = rp.load_vocabulary()
    assert vocab is not None
    return sorted(w for w in vocab if w.isalpha())[:n]


def _gibberish(n: int) -> str:
    """n distinct letter-only gibberish forms (lexical noise — the first
    n triples of the alphabet product, none a real word in practice)."""
    import itertools
    forms = ["".join(c)
             for c in itertools.product("abcdefghijklmnopqrstuvwxyz", repeat=3)]
    return " ".join(forms[:n])


def test_epub_triage_unit():
    """The pure verdict mapper covers all five classes (roadmap 73)."""
    assert rp._epub_triage(False, 0, 0) == rp.TRIAGE_CLEAN
    assert rp._epub_triage(True, None, None) == rp.TRIAGE_UNDECIDABLE
    assert rp._epub_triage(True, 3, 0) == rp.TRIAGE_REPAIRED
    assert rp._epub_triage(True, 3, 1) == rp.TRIAGE_PARTIAL
    assert rp._epub_triage(True, 3, 3) == rp.TRIAGE_NEEDS_RECONVERSION
    assert rp._epub_triage(True, 3, 5) == rp.TRIAGE_NEEDS_RECONVERSION


def test_md_triage_verdicts():
    """The pure verdict mapper (roadmap 73): a healthy post-repair text
    triages repaired, an improved-but-below-bar text partial, an
    unimproved text needs-reconversion, a short text undecidable."""
    healthy = " ".join(_vocab_words(120))
    damaged = _gibberish(120)
    assert rp._md_triage(damaged, healthy) == rp.TRIAGE_REPAIRED
    improved = damaged + " " + " ".join(_vocab_words(60))
    assert rp._md_triage(damaged, improved) == rp.TRIAGE_PARTIAL
    assert rp._md_triage(damaged, damaged) == rp.TRIAGE_NEEDS_RECONVERSION
    assert rp._md_triage("hello world", "hello world") == rp.TRIAGE_UNDECIDABLE


def test_md_triage_no_vocabulary(monkeypatch):
    """A missing vocabulary makes every verdict undecidable — never a
    crash, never a false verdict (the BookQualityRule convention)."""
    monkeypatch.setattr(rp, "load_vocabulary", lambda: None)
    assert rp._md_triage("x", "y") == rp.TRIAGE_UNDECIDABLE


def test_fix_markdown_triage_records(tmp_path):
    """Per-file records carry the triage verdict: a healthy book with
    markup findings triages repaired, a short dirty file undecidable, a
    clean file clean (roadmap 73)."""
    words = " ".join(_vocab_words(120))
    healthy = tmp_path / "healthy.md"
    healthy.write_text("# T\n\n" + words + "\n\nx<br>y\n")
    rec = rp.repair_markdown_file(healthy, backup_ext=None)
    assert rec["status"] == "repaired"
    assert rec["triage"] == rp.TRIAGE_REPAIRED

    short = tmp_path / "short.md"
    short.write_text(DIRTY)
    rec = rp.repair_markdown_file(short, backup_ext=None)
    assert rec["status"] == "repaired"
    assert rec["triage"] == rp.TRIAGE_UNDECIDABLE   # too few forms to judge

    clean = tmp_path / "clean.md"
    clean.write_text(CLEAN)
    rec = rp.repair_markdown_file(clean, backup_ext=None)
    assert rec["triage"] == rp.TRIAGE_CLEAN


def test_fix_markdown_triage_unreadable(tmp_path):
    """An unreadable file is undecidable — recorded, never raised."""
    missing = tmp_path / "gone.md"
    missing.write_text("")
    missing.unlink()  # read raises FileNotFoundError (an OSError)
    rec = rp.repair_markdown_file(missing, backup_ext=None)
    assert rec["status"] == "unreadable"
    assert rec["triage"] == rp.TRIAGE_UNDECIDABLE


def test_fix_epub_triage_verdicts(tmp_path, monkeypatch):
    """The epubcheck residual maps to the triage verdict (roadmap 73):
    after 0 → repaired, improved → partial, unchanged → needs-re-
    conversion, undecidable probe → undecidable."""
    _fake_epubcheck(monkeypatch, [2, 0])
    ep = _build_epub(tmp_path / "a.epub", DIRTY_CHAPTER)
    assert rp.repair_epub_file(ep, backup_ext=None)["triage"] == rp.TRIAGE_REPAIRED

    _fake_epubcheck(monkeypatch, [3, 1])
    ep = _build_epub(tmp_path / "b.epub", DIRTY_CHAPTER)
    assert rp.repair_epub_file(ep, backup_ext=None)["triage"] == rp.TRIAGE_PARTIAL

    _fake_epubcheck(monkeypatch, [3, 3])
    ep = _build_epub(tmp_path / "c.epub", DIRTY_CHAPTER)
    rec = rp.repair_epub_file(ep, backup_ext=None)
    assert rec["status"] == "repaired"
    assert rec["triage"] == rp.TRIAGE_NEEDS_RECONVERSION

    _no_epubcheck(monkeypatch)
    ep = _build_epub(tmp_path / "d.epub", DIRTY_CHAPTER)
    assert rp.repair_epub_file(ep, backup_ext=None)["triage"] == rp.TRIAGE_UNDECIDABLE


def test_fix_epub_triage_restored_needs_reconversion(tmp_path, monkeypatch):
    """A guard-restored record (roadmap 75) triages as needs-re-
    conversion — the after count is re-aligned to the before, so the
    comparison says "no improvement" by construction."""
    _fake_epubcheck(monkeypatch, [5, 9])
    ep = _build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
    rec = rp.repair_epub_file(ep, backup_ext=None)
    assert rec["status"] == "restored"
    assert rec["triage"] == rp.TRIAGE_NEEDS_RECONVERSION


def test_fix_epub_triage_clean_and_unreadable(tmp_path, monkeypatch):
    """A clean file triages clean; a corrupt archive undecidable."""
    _no_epubcheck(monkeypatch)
    ep = _build_epub(tmp_path / "clean.epub")
    assert rp.repair_epub_file(ep, backup_ext=None)["triage"] == rp.TRIAGE_CLEAN

    bad = _build_epub(tmp_path / "bad.epub", corrupt=True)
    rec = rp.repair_epub_file(bad, backup_ext=None)
    assert rec["status"] == "unreadable"
    assert rec["triage"] == rp.TRIAGE_UNDECIDABLE


def test_run_fix_markdown_triage_counts(tmp_path):
    """The summary carries the fixed-shape triage counts; the table
    gains a TRIAGE column and the summary line a triage segment."""
    words = " ".join(_vocab_words(120))
    (tmp_path / "healthy.md").write_text("# T\n\n" + words + "\n\nx<br>y\n")
    (tmp_path / "short.md").write_text(DIRTY)
    lines: list[str] = []
    summary = rp.run_fix_markdown(tmp_path, backup_ext=None, emit=lines.append)
    assert summary["triage"][rp.TRIAGE_REPAIRED] == 1
    assert summary["triage"][rp.TRIAGE_UNDECIDABLE] == 1
    assert sum(summary["triage"].values()) == summary["files"]
    assert any("TRIAGE" in ln for ln in lines)                     # header
    assert any("triage:" in ln for ln in lines)                    # summary line
    assert any("undecidable" in ln for ln in lines)                # verdict row


def test_run_fix_epub_triage_counts(tmp_path, monkeypatch):
    """Same surface for --fix-epub: fixed-shape counts, TRIAGE column,
    summary-line segment (roadmap 73)."""
    _fake_epubcheck(monkeypatch, [3, 1])
    _build_epub(tmp_path / "a.epub", DIRTY_CHAPTER)
    lines: list[str] = []
    summary = rp.run_fix_epub(tmp_path, backup_ext=None, emit=lines.append)
    assert summary["triage"][rp.TRIAGE_PARTIAL] == 1
    assert sum(summary["triage"].values()) == summary["files"]
    assert any("TRIAGE" in ln for ln in lines)
    assert any("triage:" in ln and "partial" in ln for ln in lines)


# ── roadmap 74: --fix-epub --rebuild ───────────────────────────────────────

def _fake_make_epub(monkeypatch, *, result: bool = True,
                    write: bytes | None = None,
                    captured: list[dict] | None = None):
    """Replace the repair module's ``make_epub`` seam (roadmap 74 tests).

    Records every call as ``{"md", "epub", "kw"}`` in ``captured`` and
    writes ``write`` bytes to the target EPUB when given. The repair code
    resolves ``make_epub`` from this module's globals at call time, so
    patching ``rp.make_epub`` intercepts the rebuild path (the
    _no_epubcheck convention).
    """
    def fake(md_file, epub_file, **kw):
        if captured is not None:
            captured.append({"md": md_file, "epub": epub_file, "kw": kw})
        if write is not None:
            epub_file.write_bytes(write)
        return result, []
    monkeypatch.setattr(rp, "make_epub", fake)


def test_rebuild_epub_file_happy_path(tmp_path, monkeypatch):
    """A rebuild re-derives the EPUB through make_epub with the pipeline
    conventions (force, resource path), records the epubcheck counts, and
    triages from the baseline (roadmap 74)."""
    _fake_epubcheck(monkeypatch, [3, 0])
    ep = _build_epub(tmp_path / "a.epub", DIRTY_CHAPTER)
    (tmp_path / "a.md").write_text("# T\n\nBody.\n")
    captured: list[dict] = []
    _fake_make_epub(monkeypatch, write=ep.read_bytes(), captured=captured)

    rec = rp.rebuild_epub_file(ep, backup_ext="bak")
    assert rec["status"] == "rebuilt"
    assert rec["epubcheck_before"] == 3 and rec["epubcheck_after"] == 0
    assert rec["triage"] == rp.TRIAGE_REPAIRED
    assert rec["backup"] == "written"
    assert rec["documents"] == 0
    assert set(rec["findings"].values()) == {0}   # no in-place repairs
    call = captured[0]
    assert call["md"] == tmp_path / "a.md"        # source beside the EPUB
    assert call["epub"] == ep                     # real target, not a temp
    assert call["kw"]["force"] is True            # freshness skip bypassed
    assert call["kw"]["use_resource_path"] is True


def test_rebuild_epub_file_embeds_cached_cover(tmp_path, monkeypatch):
    """The cached cover-<stem>.png beside the Markdown is embedded when
    present; otherwise the build is cover-less when the archive carries
    no cover (roadmap 74 — the roadmap 87 OPF-extraction fallback has
    its own tests below)."""
    _no_epubcheck(monkeypatch)
    ep = _build_epub(tmp_path / "a.epub")
    (tmp_path / "a.md").write_text("# T\n\nBody.\n")
    captured: list[dict] = []
    _fake_make_epub(monkeypatch, captured=captured)

    rp.rebuild_epub_file(ep, backup_ext=None)
    assert captured[0]["kw"]["cover"] is None     # no cover cached

    cover = tmp_path / "cover-a.png"             # the pipeline's naming
    cover.write_bytes(b"\x89PNG\r\n\x1a\n")
    rp.rebuild_epub_file(ep, backup_ext=None)
    assert captured[1]["kw"]["cover"] == cover


def _build_cover_epub(path: Path, cover_bytes: bytes, *, href: str = "cover.png",
                      media: str = "image/png", epub2: bool = False,
                      write_cover: bool = True) -> Path:
    """Minimal EPUB carrying a cover image (roadmap 87 fixtures).

    The EPUB3 shape declares the cover with ``properties="cover-image"``;
    ``epub2`` writes the EPUB2 shape instead (``<meta name="cover"
    content="id">`` pointing at the manifest item). ``write_cover=False``
    leaves the href dangling (the entry absent from the zip). The chapter
    and container match ``_build_epub`` so the rebuild path sees a
    complete, decidable archive.
    """
    item_id = "cover1"
    if epub2:
        version = "2.0"
        meta = f'<metadata><meta name="cover" content="{item_id}"/></metadata>'
        item = f'<item id="{item_id}" href="{href}" media-type="{media}"/>'
    else:
        version = "3.0"
        meta = ""
        item = (f'<item id="{item_id}" href="{href}" media-type="{media}" '
                'properties="cover-image"/>')
    opf = ("<?xml version=\"1.0\"?>\n"
           "<package xmlns=\"http://www.idpf.org/2007/opf\" version=\""
           + version + "\">" + meta + "<manifest>"
           "<item id=\"c1\" href=\"ch1.xhtml\" "
           "media-type=\"application/xhtml+xml\"/>" + item + "</manifest>"
           "<spine><itemref idref=\"c1\"/></spine></package>")
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr("mimetype", "application/epub+zip",
                   compress_type=zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml", _CONTAINER)
        z.writestr("content.opf", opf)
        z.writestr("ch1.xhtml", CLEAN_CHAPTER)
        if write_cover:
            z.writestr(href, cover_bytes)
    return path


def test_rebuild_epub_file_extracts_cover_from_opf(tmp_path, monkeypatch):
    """Roadmap 87: with no cached PNG, the cover comes out of the
    original archive's OPF (EPUB3 cover-image property), is written beside
    the Markdown under its magic-byte-sniffed extension, and is embedded."""
    _no_epubcheck(monkeypatch)
    cover_png = b"\x89PNG\r\n\x1a\n" + b"\x11" * 16
    ep = _build_cover_epub(tmp_path / "a.epub", cover_png)
    (tmp_path / "a.md").write_text("# T\n\nBody.\n")
    captured: list[dict] = []
    _fake_make_epub(monkeypatch, captured=captured)

    rp.rebuild_epub_file(ep, backup_ext=None)
    assert captured[0]["kw"]["cover"] == tmp_path / "cover-a.png"
    assert (tmp_path / "cover-a.png").read_bytes() == cover_png


def test_rebuild_cover_suffix_sniffed_from_magic(tmp_path, monkeypatch):
    """The written cover keeps the original's real format — a JPEG cover
    is sniffed to .jpg, not forced to .png (roadmap 87)."""
    _no_epubcheck(monkeypatch)
    cover_jpg = b"\xff\xd8\xff\xe0" + b"\x22" * 16
    ep = _build_cover_epub(tmp_path / "a.epub", cover_jpg,
                           href="cover.jpg", media="image/jpeg")
    (tmp_path / "a.md").write_text("# T\n\nBody.\n")
    captured: list[dict] = []
    _fake_make_epub(monkeypatch, captured=captured)

    rp.rebuild_epub_file(ep, backup_ext=None)
    assert captured[0]["kw"]["cover"] == tmp_path / "cover-a.jpg"
    assert (tmp_path / "cover-a.jpg").read_bytes() == cover_jpg


def test_rebuild_extracts_epub2_cover(tmp_path, monkeypatch):
    """The EPUB2 shape (meta name=cover content=id → manifest item) is
    extracted the same way (roadmap 87)."""
    _no_epubcheck(monkeypatch)
    cover_png = b"\x89PNG\r\n\x1a\n" + b"\x33" * 16
    ep = _build_cover_epub(tmp_path / "a.epub", cover_png, epub2=True)
    (tmp_path / "a.md").write_text("# T\n\nBody.\n")
    captured: list[dict] = []
    _fake_make_epub(monkeypatch, captured=captured)

    rp.rebuild_epub_file(ep, backup_ext=None)
    assert captured[0]["kw"]["cover"] == tmp_path / "cover-a.png"


def test_rebuild_cover_dangling_href_is_coverless(tmp_path, monkeypatch):
    """A cover href that resolves to no entry is a recorded none — the
    rebuild proceeds cover-less and never raises (roadmap 87 best-effort)."""
    _no_epubcheck(monkeypatch)
    ep = _build_cover_epub(tmp_path / "a.epub", b"\x89PNG\r\n\x1a\n",
                           href="missing.png", write_cover=False)
    (tmp_path / "a.md").write_text("# T\n\nBody.\n")
    captured: list[dict] = []
    _fake_make_epub(monkeypatch, captured=captured)

    rp.rebuild_epub_file(ep, backup_ext=None)
    assert captured[0]["kw"]["cover"] is None


def test_rebuild_dry_run_cover_extracts_without_writing(tmp_path, monkeypatch):
    """A dry run extracts the cover to a temp file and removes it —
    nothing is written beside the Markdown, the EPUB is untouched (the
    item-71 dry-run contract; roadmap 87)."""
    _no_epubcheck(monkeypatch)
    cover_png = b"\x89PNG\r\n\x1a\n" + b"\x44" * 16
    ep = _build_cover_epub(tmp_path / "a.epub", cover_png)
    (tmp_path / "a.md").write_text("# T\n\nBody.\n")
    original = ep.read_bytes()
    captured: list[dict] = []
    _fake_make_epub(monkeypatch, captured=captured)

    rec = rp.rebuild_epub_file(ep, backup_ext=None, dry_run=True)
    assert rec["status"] == "would-rebuild"
    cover = captured[0]["kw"]["cover"]
    assert cover is not None                        # the cover was extracted
    assert not cover.exists()                       # the temp file removed
    assert not (tmp_path / "cover-a.png").exists()  # nothing beside the md
    assert ep.read_bytes() == original              # the EPUB untouched


def test_rebuild_cached_cover_wins_over_extraction(tmp_path, monkeypatch):
    """The cached cover beside the Markdown wins over the archive's own
    cover — extraction is the fallback only (roadmap 74 + 87)."""
    _no_epubcheck(monkeypatch)
    ep = _build_cover_epub(tmp_path / "a.epub",
                           b"\x89PNG\r\n\x1a\n" + b"\x55" * 16)
    (tmp_path / "a.md").write_text("# T\n\nBody.\n")
    cached = tmp_path / "cover-a.jpg"
    cached.write_bytes(b"\xff\xd8\xff\xe0" + b"\x66" * 8)
    captured: list[dict] = []
    _fake_make_epub(monkeypatch, captured=captured)

    rp.rebuild_epub_file(ep, backup_ext=None)
    assert captured[0]["kw"]["cover"] == cached
    assert not (tmp_path / "cover-a.png").exists()   # extraction not run


def test_rebuild_build_failure_restores_original(tmp_path, monkeypatch):
    """A failed build restores the in-memory original — the book is never
    left broken, missing, or partial; the record is flagged and the after
    count re-aligned (roadmap 74 + 75 convention)."""
    _fake_epubcheck(monkeypatch, [2, 7])
    ep = _build_epub(tmp_path / "a.epub", DIRTY_CHAPTER)
    (tmp_path / "a.md").write_text("# T\n\nBody.\n")
    original = ep.read_bytes()
    # The "build" writes garbage, then reports failure.
    _fake_make_epub(monkeypatch, result=False, write=b"garbage-not-an-epub")

    rec = rp.rebuild_epub_file(ep, backup_ext=None)
    assert rec["status"] == "rebuild-failed"
    assert ep.read_bytes() == original
    assert rec["epubcheck_after"] == rec["epubcheck_before"] == 2
    assert rec["triage"] == rp.TRIAGE_NEEDS_RECONVERSION  # baseline unchanged


def test_rebuild_regression_guard_restores(tmp_path, monkeypatch):
    """A rebuild whose epubcheck count regresses is undone by the
    worse-than-before guard (roadmap 75 reuse) — status "restored", the
    original restored, triage needs-reconversion by construction."""
    _fake_epubcheck(monkeypatch, [2, 9])
    ep = _build_epub(tmp_path / "a.epub", DIRTY_CHAPTER)
    (tmp_path / "a.md").write_text("# T\n\nBody.\n")
    original = ep.read_bytes()
    _fake_make_epub(monkeypatch, write=b"regressed-epub")

    rec = rp.rebuild_epub_file(ep, backup_ext=None)
    assert rec["status"] == "restored"
    assert ep.read_bytes() == original
    assert rec["epubcheck_after"] == rec["epubcheck_before"] == 2
    assert rec["triage"] == rp.TRIAGE_NEEDS_RECONVERSION


def test_rebuild_dry_run_writes_nothing(tmp_path, monkeypatch):
    """Dry run builds on a temp copy — the EPUB is untouched, the backup
    is only announced, and the status is would-rebuild (roadmap 74)."""
    _no_epubcheck(monkeypatch)
    ep = _build_epub(tmp_path / "a.epub", DIRTY_CHAPTER)
    (tmp_path / "a.md").write_text("# T\n\nBody.\n")
    original = ep.read_bytes()
    captured: list[dict] = []
    _fake_make_epub(monkeypatch, captured=captured)

    rec = rp.rebuild_epub_file(ep, backup_ext="bak", dry_run=True)
    assert rec["status"] == "would-rebuild"
    assert rec["backup"] == "would-write"
    assert ep.read_bytes() == original            # nothing written
    assert not (tmp_path / "a.bak").exists()
    assert captured[0]["epub"] != ep              # built on a temp copy


def test_rebuild_triage_clean_and_undecidable(tmp_path, monkeypatch):
    """A clean baseline (before 0) stays clean; an absent probe is
    undecidable; a corrupt archive is unreadable (roadmap 74 + 73)."""
    _fake_epubcheck(monkeypatch, [0, 0])
    ep = _build_epub(tmp_path / "clean.epub")
    (tmp_path / "clean.md").write_text("# T\n\nBody.\n")
    _fake_make_epub(monkeypatch)
    rec = rp.rebuild_epub_file(ep, backup_ext=None)
    assert rec["status"] == "rebuilt"
    assert rec["triage"] == rp.TRIAGE_CLEAN       # nothing was wrong

    _no_epubcheck(monkeypatch)
    ep2 = _build_epub(tmp_path / "probe.epub")
    (tmp_path / "probe.md").write_text("# T\n\nBody.\n")
    rec2 = rp.rebuild_epub_file(ep2, backup_ext=None)
    assert rec2["status"] == "rebuilt"
    assert rec2["triage"] == rp.TRIAGE_UNDECIDABLE

    bad = _build_epub(tmp_path / "bad.epub", corrupt=True)
    (tmp_path / "bad.md").write_text("# T\n")
    rec3 = rp.rebuild_epub_file(bad, backup_ext=None)
    assert rec3["status"] == "unreadable"
    assert rec3["triage"] == rp.TRIAGE_UNDECIDABLE


def test_run_fix_epub_rebuild_falls_back_without_source(tmp_path, monkeypatch):
    """Without --rebuild every file is patched (fixed-shape zero keys);
    with --rebuild a source-less EPUB falls back to patching and is
    counted in no_source (roadmap 74)."""
    _fake_epubcheck(monkeypatch, [1, 1])
    _build_epub(tmp_path / "lonely.epub", DIRTY_CHAPTER)

    plain = rp.run_fix_epub(tmp_path, backup_ext=None, emit=lambda *a: None)
    assert (plain["rebuilt"], plain["no_source"], plain["rebuild_failed"]) == (0, 0, 0)
    assert plain["records"][0]["status"] == "repaired"   # patching path

    _build_epub(tmp_path / "lonely.epub", DIRTY_CHAPTER)  # re-dirty (the plain run repaired it)
    _build_epub(tmp_path / "with-source.epub", DIRTY_CHAPTER)
    (tmp_path / "with-source.md").write_text("# T\n\nBody.\n")
    _fake_make_epub(monkeypatch)
    mixed = rp.run_fix_epub(tmp_path, backup_ext=None, emit=lambda *a: None,
                            rebuild=True)
    assert mixed["no_source"] == 1                # lonely.epub fell back
    assert mixed["rebuilt"] == 1                  # with-source.epub rebuilt
    assert mixed["records"][0]["status"] == "repaired"    # sorted: lonely first
    assert mixed["records"][1]["status"] == "rebuilt"


def test_run_fix_epub_rebuild_summary_line(tmp_path, monkeypatch):
    """The summary line gains a rebuild segment under --rebuild (roadmap 74)."""
    _no_epubcheck(monkeypatch)
    _build_epub(tmp_path / "a.epub", DIRTY_CHAPTER)
    (tmp_path / "a.md").write_text("# T\n\nBody.\n")
    _fake_make_epub(monkeypatch)
    lines: list[str] = []
    rp.run_fix_epub(tmp_path, backup_ext=None, emit=lines.append, rebuild=True)
    assert any("rebuild:" in ln and "rebuilt" in ln for ln in lines)


def test_run_fix_epub_rebuild_heading_counts_rebuilt(tmp_path, monkeypatch):
    """The heading Summary counts a rebuilt EPUB in the changed bucket —
    symmetric with the dry run's would-rebuild (B85). Pre-fix the rebuilt
    file fell out of every bucket, so the Summary read "0 repaired"."""
    _no_epubcheck(monkeypatch)
    _build_epub(tmp_path / "a.epub", DIRTY_CHAPTER)
    (tmp_path / "a.md").write_text("# T\n\nBody.\n")
    _fake_make_epub(monkeypatch)
    lines: list[str] = []
    rp.run_fix_epub(tmp_path, backup_ext=None, emit=lines.append, rebuild=True)
    summary = next(ln for ln in lines if "Summary:" in ln)
    # The rebuilt file counts as changed ("1 repaired"), not dropped ("0").
    assert "1 file(s) — 1 repaired" in summary


def test_exit_code_rebuild_failed():
    """exit_code_for treats a failed rebuild as findings (the key is
    absent for the markdown summary — .get keeps that path at zero)."""
    assert rp.exit_code_for({"findings_total": 0, "unreadable": 0}) == 0
    assert rp.exit_code_for({"findings_total": 0, "unreadable": 0,
                             "rebuild_failed": 1}) == 1


def test_cli_rebuild_requires_fix_epub(tmp_path, monkeypatch, capsys):
    """--rebuild without --fix-epub is a usage error (exit 2)."""
    rc = main(["--rebuild", str(tmp_path)])
    assert rc == 2
    assert "--rebuild requires --fix-epub" in capsys.readouterr().err


def test_cli_fix_epub_rebuild_end_to_end(tmp_path, monkeypatch, capsys):
    """--fix-epub --rebuild DIR re-derives the EPUB from the source
    Markdown, backs it up first, and exits 0 on a clean rebuild."""
    _fake_epubcheck(monkeypatch, [2, 0])
    ep = _build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
    (tmp_path / "book.md").write_text("# T\n\nBody.\n")
    captured: list[dict] = []
    _fake_make_epub(monkeypatch, write=ep.read_bytes(), captured=captured)

    rc = main(["--fix-epub", str(tmp_path), "--rebuild"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "rebuilt" in out and "book.epub" in out
    assert captured[0]["kw"]["force"] is True
    assert (tmp_path / "book.bak").exists()


def test_fix_epub_rebuild_decode_error_records_and_continues(tmp_path,
                                                              monkeypatch):
    """B89: a non-UTF-8 source Markdown kills the rebuild's strict read —
    the UnicodeDecodeError (a ValueError subclass, the confirmed trigger)
    records status "failed" and the batch continues with the next EPUB's
    rebuild; the documented contract (a failed build records, never
    raises) holds for a raising build too."""
    _no_epubcheck(monkeypatch)
    _build_epub(tmp_path / "a.epub", CLEAN_CHAPTER)
    (tmp_path / "a.md").write_bytes(b"\xff\xfe not valid utf-8\n")
    _build_epub(tmp_path / "b.epub", CLEAN_CHAPTER)
    (tmp_path / "b.md").write_text("# T\n\nBody.\n")

    def fake_make_epub(md_file, epub_file, **kw):
        md_file.read_text(encoding="utf-8")   # the real strict-read trigger
        epub_file.write_bytes(b"rebuilt-not-an-epub")
        return True, []

    monkeypatch.setattr(rp, "make_epub", fake_make_epub)
    summary = rp.run_fix_epub(tmp_path, backup_ext=None, rebuild=True,
                              emit=lambda *a: None)
    by_name = {Path(r["file"]).name: r for r in summary["records"]}
    assert by_name["a.epub"]["status"] == "failed"
    assert by_name["a.epub"]["triage"] == rp.TRIAGE_UNDECIDABLE
    assert by_name["a.epub"]["backup"] == "off"     # B95: backup_ext None
    assert by_name["b.epub"]["status"] == "rebuilt"
    assert summary["failed"] == 1 and summary["rebuilt"] == 1
    assert summary["no_source"] == 0
    assert rp.exit_code_for(summary) == 1


def test_rebuild_raise_restores_original_and_records_failed(tmp_path,
                                                             monkeypatch):
    """B96: a build that raises after a partial write takes the same
    in-memory restore path as the ok=False path — the original EPUB stands
    byte-identical — and re-raises into the runner's B89 guard, so the
    record is status "failed" (the backup state is reported, B95) and the
    batch continues. Before the fix the partial write stood: the file was
    left in whatever state the build left it."""
    _no_epubcheck(monkeypatch)
    _build_epub(tmp_path / "a.epub", DIRTY_CHAPTER)
    before = (tmp_path / "a.epub").read_bytes()
    (tmp_path / "a.md").write_text("# T\n\nBody.\n")

    def partial_then_raise(md_file, epub_file, **kw):
        epub_file.write_bytes(b"partial-not-an-epub")   # a partial write
        raise PermissionError(13, "read-only file system")

    monkeypatch.setattr(rp, "make_epub", partial_then_raise)
    summary = rp.run_fix_epub(tmp_path, backup_ext="bak", rebuild=True,
                              emit=lambda *a: None)
    rec = summary["records"][0]
    assert rec["status"] == "failed"
    assert rec["backup"] == "written"                    # B95: reported
    assert (tmp_path / "a.epub").read_bytes() == before  # the original stands
    assert rp.exit_code_for(summary) == 1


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
    _no_epubcheck(monkeypatch)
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
    _no_epubcheck(monkeypatch)
    ep = _build_struct_epub(tmp_path / "book.epub")
    original = ep.read_bytes()
    rec = rp.repair_epub_file(ep, backup_ext=None, dry_run=True)
    assert rec["status"] == "would-change"
    assert rec["findings"]["spine_dangling"] == 2
    assert ep.read_bytes() == original


def test_rebuild_skips_structural_pass(tmp_path, monkeypatch):
    """The rebuild path does not run the structural pass — pandoc
    re-derives the structure from the source Markdown (roadmap 74+78)."""
    _no_epubcheck(monkeypatch)
    ep = _build_struct_epub(tmp_path / "book.epub")
    (tmp_path / "book.md").write_text("# T\n\nBody.\n")
    _fake_make_epub(monkeypatch, write=ep.read_bytes())
    rec = rp.rebuild_epub_file(ep, backup_ext=None)
    assert rec["status"] == "rebuilt"
    assert not any(rec["findings"].values())      # structural pass not run


def test_cli_fix_epub_structural(tmp_path, monkeypatch, capsys):
    """--fix-epub end to end repairs the package structure and exits 1
    on the structural findings (roadmap 78)."""
    _no_epubcheck(monkeypatch)
    _build_struct_epub(tmp_path / "book.epub")
    rc = main(["--fix-epub", str(tmp_path)])
    assert rc == 1
    out = capsys.readouterr().out
    assert "spine_dangling" in out                # the REPAIRS column
    assert (tmp_path / "book.bak").exists()


# ── roadmap 80: triage → reprocessing queue ─────────────────────────────────

def test_fix_markdown_queues_needs_reconversion(tmp_path):
    """A needs-reconversion verdict appends one repair-triage record to
    the reprocessing queue beside the repair root; other verdicts do not
    (roadmap 80). The damaged fixture carries a markup finding (the
    triage classifies repaired files — item 73) over unimprovable
    lexical damage."""
    (tmp_path / "damaged.md").write_text(
        "# T\n\n" + _gibberish(120) + "\n\nx<br>y\n")
    healthy = tmp_path / "healthy.md"
    healthy.write_text("# T\n\n" + " ".join(_vocab_words(120)) + "\n\nx<br>y\n")
    summary = rp.run_fix_markdown(tmp_path, backup_ext=None)
    assert summary["queued"] == 1
    assert summary["triage"][rp.TRIAGE_NEEDS_RECONVERSION] == 1
    lines = (tmp_path / ".reprocess.jsonl").read_text(
        encoding="utf-8").splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0]) == {
        "source": str(tmp_path / "damaged.md"),
        "stem": "damaged",
        "reason": "repair-triage",
    }


def test_fix_markdown_dry_run_does_not_queue(tmp_path):
    """A dry run reports the verdict but never writes the queue
    (roadmap 80 — dry runs write nothing)."""
    (tmp_path / "damaged.md").write_text(
        "# T\n\n" + _gibberish(120) + "\n\nx<br>y\n")
    summary = rp.run_fix_markdown(tmp_path, backup_ext=None, dry_run=True)
    assert summary["queued"] == 0
    assert summary["triage"][rp.TRIAGE_NEEDS_RECONVERSION] == 1
    assert not (tmp_path / ".reprocess.jsonl").exists()


def test_fix_epub_queues_needs_reconversion(tmp_path, monkeypatch):
    """The epubcheck-residual needs-reconversion verdict queues the
    EPUB beside the repair root (roadmap 80)."""
    _fake_epubcheck(monkeypatch, [3, 3])
    ep = _build_epub(tmp_path / "damaged.epub", DIRTY_CHAPTER)
    summary = rp.run_fix_epub(tmp_path, backup_ext=None)
    assert summary["queued"] == 1
    lines = (tmp_path / ".reprocess.jsonl").read_text(
        encoding="utf-8").splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0]) == {
        "source": str(ep),
        "stem": "damaged",
        "reason": "repair-triage",
    }


def test_fix_epub_single_file_queues_beside_it(tmp_path, monkeypatch):
    """A single-file PATH queues beside the file's own directory, not
    a directory named after the file (roadmap 80)."""
    _fake_epubcheck(monkeypatch, [3, 3])
    (tmp_path / "sub").mkdir()
    ep = _build_epub(tmp_path / "sub" / "damaged.epub", DIRTY_CHAPTER)
    summary = rp.run_fix_epub(ep, backup_ext=None)
    assert summary["queued"] == 1
    assert (tmp_path / "sub" / ".reprocess.jsonl").exists()
    lines = (tmp_path / "sub" / ".reprocess.jsonl").read_text(
        encoding="utf-8").splitlines()
    assert json.loads(lines[0])["source"] == str(ep)

# ── roadmap 77: corpus-scale repair performance ─────────────────────────────

def _counting_probe(monkeypatch, *, counts: list[int] | None = None):
    """Patch the repair probe with a call counter; returns the counter dict.

    ``counts`` follows the _fake_epubcheck convention (one count per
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
    ep = _build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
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
    ep = _build_epub(tmp_path / "clean.epub")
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
    ep = _build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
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
    ep = _build_epub(tmp_path / "a.epub", DIRTY_CHAPTER)
    (tmp_path / "a.md").write_text("# T\n\nBody.\n")
    captured: list[dict] = []
    _fake_make_epub(monkeypatch, write=ep.read_bytes(), captured=captured)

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
    ep = _build_epub(tmp_path / "a.epub", DIRTY_CHAPTER)
    (tmp_path / "a.md").write_text("# T\n\nBody.\n")
    captured: list[dict] = []
    _fake_make_epub(monkeypatch, write=ep.read_bytes(), captured=captured)

    rp.rebuild_epub_file(ep, backup_ext="bak")
    assert captured[0]["kw"]["epubcheck"] is True
    assert calls["n"] == 2                          # before + after


def test_run_fix_epub_skip_summary(tmp_path, monkeypatch):
    """The skip leaves the summary shape intact: residual 0, triage
    undecidable counted, the table renders "—" in the EPUBCHECK column."""
    calls = _counting_probe(monkeypatch, counts=[2])
    _build_epub(tmp_path / "a.epub", DIRTY_CHAPTER)
    _build_epub(tmp_path / "b.epub")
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
    _no_epubcheck(monkeypatch)
    for tree in ("a", "b"):
        root = tmp_path / tree
        root.mkdir()
        _build_epub(root / "a.epub", DIRTY_CHAPTER)
        _build_epub(root / "b.epub", DIRTY_CHAPTER)
        _build_epub(root / "c.epub")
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
        _build_epub(tmp_path / f"{name}.epub", DIRTY_CHAPTER)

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
        _build_epub(tmp_path / f"{name}.epub", DIRTY_CHAPTER)

    summary = rp.run_fix_epub(tmp_path, backup_ext=None)
    assert summary["repaired"] == 3
    assert hits["n"] == 0


def test_fix_epub_rebuild_dispatch_parallel(tmp_path, monkeypatch):
    """The rebuild dispatch resolves on the calling thread: under ``jobs>1``
    the EPUB with a source Markdown rebuilds, the one without falls back to
    repair and counts in ``no_source`` — records keep target order (the
    workers never race on the ``.md`` check, roadmap 77)."""
    _no_epubcheck(monkeypatch)
    _fake_make_epub(monkeypatch, captured=[])
    _build_epub(tmp_path / "no-md.epub", DIRTY_CHAPTER)
    _build_epub(tmp_path / "with-md.epub", DIRTY_CHAPTER)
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

def test_cli_no_epubcheck_requires_fix_epub(tmp_path, capsys):
    """``--no-epubcheck`` is a modifier on ``--fix-epub`` only — bare, or
    with ``--fix-markdown``, it exits 2 (roadmap 77)."""
    assert main(["--no-epubcheck"]) == 2
    assert "requires --fix-epub" in capsys.readouterr().err
    _build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
    assert main(["--fix-markdown", str(tmp_path), "--no-epubcheck"]) == 2
    assert "requires --fix-epub" in capsys.readouterr().err


def test_cli_fix_epub_no_epubcheck(tmp_path, monkeypatch, capsys):
    """``--fix-epub --no-epubcheck`` repairs without any probe; the JSON
    summary carries None counts and a zero residual (roadmap 77)."""
    calls = _counting_probe(monkeypatch, counts=[2])
    _build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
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
    _no_epubcheck(monkeypatch)
    _build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
    rc = main(["--fix-epub", str(tmp_path), "--jobs", "2", "--json"])
    assert rc == 1
    summary = json.loads(capsys.readouterr().out)
    assert summary["repaired"] == 1


def test_gui_bridge_no_epubcheck_ignored(tmp_path, capsys):
    """``--no-epubcheck`` is CLI-only — the bridge reports it ignored and
    writes nothing (the GUI has no repair surface, roadmap 77)."""
    cfg = tmp_path / "settings.yml"
    cfg.write_text("dpi: 300\n")
    bridge(["--fix-epub", str(tmp_path), "--no-epubcheck"], settings_file=str(cfg))
    assert yaml.safe_load(cfg.read_text()) == {"dpi": 300}      # settings untouched
    err = capsys.readouterr().err
    assert "--no-epubcheck" in err
    assert "--fix-epub" in err
