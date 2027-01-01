"""Hermetic tests for the --fix-epub --rebuild mode (roadmap 74).

No OCR, no pandoc, no real epubcheck — the EPUB fixtures are written
directly and the make_epub seam is monkeypatched. Covers: rebuild_epub_file
(happy path, cached cover, cover extraction from the OPF, suffix sniffing
from magic bytes, EPUB2 cover, dangling href, dry run, build failure
restore, regression guard), the run_fix_epub rebuild path (fallback
without source, summary lines, heading counts), and the CLI surface
(--rebuild requires --fix-epub, end-to-end, decode-error and raise
handling). The epub side lives in test_repair_epub.py, the markdown side
in test_repair_markdown.py, triage + queue in test_repair_triage.py.

Split out of test_repair.py (roadmap 116) so each file maps to
one part of the module; shared fixtures live in helpers.py.
"""

import zipfile
from pathlib import Path

from helpers import (
    _CONTAINER,
    CLEAN_CHAPTER,
    DIRTY_CHAPTER,
    build_epub,
    fake_epubcheck,
    fake_make_epub,
    no_epubcheck,
)

import pdfs_to_epub.repair as rp
from pdfs_to_epub.cli import main

# ── roadmap 74: --fix-epub --rebuild ───────────────────────────────────────

def test_rebuild_epub_file_happy_path(tmp_path, monkeypatch):
    """A rebuild re-derives the EPUB through make_epub with the pipeline
    conventions (force, resource path), records the epubcheck counts, and
    triages from the baseline (roadmap 74)."""
    fake_epubcheck(monkeypatch, [3, 0])
    ep = build_epub(tmp_path / "a.epub", DIRTY_CHAPTER)
    (tmp_path / "a.md").write_text("# T\n\nBody.\n")
    captured: list[dict] = []
    fake_make_epub(monkeypatch, write=ep.read_bytes(), captured=captured)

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
    no_epubcheck(monkeypatch)
    ep = build_epub(tmp_path / "a.epub")
    (tmp_path / "a.md").write_text("# T\n\nBody.\n")
    captured: list[dict] = []
    fake_make_epub(monkeypatch, captured=captured)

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
    and container match ``build_epub`` so the rebuild path sees a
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
    no_epubcheck(monkeypatch)
    cover_png = b"\x89PNG\r\n\x1a\n" + b"\x11" * 16
    ep = _build_cover_epub(tmp_path / "a.epub", cover_png)
    (tmp_path / "a.md").write_text("# T\n\nBody.\n")
    captured: list[dict] = []
    fake_make_epub(monkeypatch, captured=captured)

    rp.rebuild_epub_file(ep, backup_ext=None)
    assert captured[0]["kw"]["cover"] == tmp_path / "cover-a.png"
    assert (tmp_path / "cover-a.png").read_bytes() == cover_png


def test_rebuild_cover_suffix_sniffed_from_magic(tmp_path, monkeypatch):
    """The written cover keeps the original's real format — a JPEG cover
    is sniffed to .jpg, not forced to .png (roadmap 87)."""
    no_epubcheck(monkeypatch)
    cover_jpg = b"\xff\xd8\xff\xe0" + b"\x22" * 16
    ep = _build_cover_epub(tmp_path / "a.epub", cover_jpg,
                           href="cover.jpg", media="image/jpeg")
    (tmp_path / "a.md").write_text("# T\n\nBody.\n")
    captured: list[dict] = []
    fake_make_epub(monkeypatch, captured=captured)

    rp.rebuild_epub_file(ep, backup_ext=None)
    assert captured[0]["kw"]["cover"] == tmp_path / "cover-a.jpg"
    assert (tmp_path / "cover-a.jpg").read_bytes() == cover_jpg


def test_rebuild_extracts_epub2_cover(tmp_path, monkeypatch):
    """The EPUB2 shape (meta name=cover content=id → manifest item) is
    extracted the same way (roadmap 87)."""
    no_epubcheck(monkeypatch)
    cover_png = b"\x89PNG\r\n\x1a\n" + b"\x33" * 16
    ep = _build_cover_epub(tmp_path / "a.epub", cover_png, epub2=True)
    (tmp_path / "a.md").write_text("# T\n\nBody.\n")
    captured: list[dict] = []
    fake_make_epub(monkeypatch, captured=captured)

    rp.rebuild_epub_file(ep, backup_ext=None)
    assert captured[0]["kw"]["cover"] == tmp_path / "cover-a.png"


def test_rebuild_cover_dangling_href_is_coverless(tmp_path, monkeypatch):
    """A cover href that resolves to no entry is a recorded none — the
    rebuild proceeds cover-less and never raises (roadmap 87 best-effort)."""
    no_epubcheck(monkeypatch)
    ep = _build_cover_epub(tmp_path / "a.epub", b"\x89PNG\r\n\x1a\n",
                           href="missing.png", write_cover=False)
    (tmp_path / "a.md").write_text("# T\n\nBody.\n")
    captured: list[dict] = []
    fake_make_epub(monkeypatch, captured=captured)

    rp.rebuild_epub_file(ep, backup_ext=None)
    assert captured[0]["kw"]["cover"] is None


def test_rebuild_dry_run_cover_extracts_without_writing(tmp_path, monkeypatch):
    """A dry run extracts the cover to a temp file and removes it —
    nothing is written beside the Markdown, the EPUB is untouched (the
    item-71 dry-run contract; roadmap 87)."""
    no_epubcheck(monkeypatch)
    cover_png = b"\x89PNG\r\n\x1a\n" + b"\x44" * 16
    ep = _build_cover_epub(tmp_path / "a.epub", cover_png)
    (tmp_path / "a.md").write_text("# T\n\nBody.\n")
    original = ep.read_bytes()
    captured: list[dict] = []
    fake_make_epub(monkeypatch, captured=captured)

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
    no_epubcheck(monkeypatch)
    ep = _build_cover_epub(tmp_path / "a.epub",
                           b"\x89PNG\r\n\x1a\n" + b"\x55" * 16)
    (tmp_path / "a.md").write_text("# T\n\nBody.\n")
    cached = tmp_path / "cover-a.jpg"
    cached.write_bytes(b"\xff\xd8\xff\xe0" + b"\x66" * 8)
    captured: list[dict] = []
    fake_make_epub(monkeypatch, captured=captured)

    rp.rebuild_epub_file(ep, backup_ext=None)
    assert captured[0]["kw"]["cover"] == cached
    assert not (tmp_path / "cover-a.png").exists()   # extraction not run


def test_rebuild_build_failure_restores_original(tmp_path, monkeypatch):
    """A failed build restores the in-memory original — the book is never
    left broken, missing, or partial; the record is flagged and the after
    count re-aligned (roadmap 74 + 75 convention)."""
    fake_epubcheck(monkeypatch, [2, 7])
    ep = build_epub(tmp_path / "a.epub", DIRTY_CHAPTER)
    (tmp_path / "a.md").write_text("# T\n\nBody.\n")
    original = ep.read_bytes()
    # The "build" writes garbage, then reports failure.
    fake_make_epub(monkeypatch, result=False, write=b"garbage-not-an-epub")

    rec = rp.rebuild_epub_file(ep, backup_ext=None)
    assert rec["status"] == "rebuild-failed"
    assert ep.read_bytes() == original
    assert rec["epubcheck_after"] == rec["epubcheck_before"] == 2
    assert rec["triage"] == rp.TRIAGE_NEEDS_RECONVERSION  # baseline unchanged


def test_rebuild_regression_guard_restores(tmp_path, monkeypatch):
    """A rebuild whose epubcheck count regresses is undone by the
    worse-than-before guard (roadmap 75 reuse) — status "restored", the
    original restored, triage needs-reconversion by construction."""
    fake_epubcheck(monkeypatch, [2, 9])
    ep = build_epub(tmp_path / "a.epub", DIRTY_CHAPTER)
    (tmp_path / "a.md").write_text("# T\n\nBody.\n")
    original = ep.read_bytes()
    fake_make_epub(monkeypatch, write=b"regressed-epub")

    rec = rp.rebuild_epub_file(ep, backup_ext=None)
    assert rec["status"] == "restored"
    assert ep.read_bytes() == original
    assert rec["epubcheck_after"] == rec["epubcheck_before"] == 2
    assert rec["triage"] == rp.TRIAGE_NEEDS_RECONVERSION


def test_rebuild_dry_run_writes_nothing(tmp_path, monkeypatch):
    """Dry run builds on a temp copy — the EPUB is untouched, the backup
    is only announced, and the status is would-rebuild (roadmap 74)."""
    no_epubcheck(monkeypatch)
    ep = build_epub(tmp_path / "a.epub", DIRTY_CHAPTER)
    (tmp_path / "a.md").write_text("# T\n\nBody.\n")
    original = ep.read_bytes()
    captured: list[dict] = []
    fake_make_epub(monkeypatch, captured=captured)

    rec = rp.rebuild_epub_file(ep, backup_ext="bak", dry_run=True)
    assert rec["status"] == "would-rebuild"
    assert rec["backup"] == "would-write"
    assert ep.read_bytes() == original            # nothing written
    assert not (tmp_path / "a.bak").exists()
    assert captured[0]["epub"] != ep              # built on a temp copy


def test_rebuild_triage_clean_and_undecidable(tmp_path, monkeypatch):
    """A clean baseline (before 0) stays clean; an absent probe is
    undecidable; a corrupt archive is unreadable (roadmap 74 + 73)."""
    fake_epubcheck(monkeypatch, [0, 0])
    ep = build_epub(tmp_path / "clean.epub")
    (tmp_path / "clean.md").write_text("# T\n\nBody.\n")
    fake_make_epub(monkeypatch)
    rec = rp.rebuild_epub_file(ep, backup_ext=None)
    assert rec["status"] == "rebuilt"
    assert rec["triage"] == rp.TRIAGE_CLEAN       # nothing was wrong

    no_epubcheck(monkeypatch)
    ep2 = build_epub(tmp_path / "probe.epub")
    (tmp_path / "probe.md").write_text("# T\n\nBody.\n")
    rec2 = rp.rebuild_epub_file(ep2, backup_ext=None)
    assert rec2["status"] == "rebuilt"
    assert rec2["triage"] == rp.TRIAGE_UNDECIDABLE

    bad = build_epub(tmp_path / "bad.epub", corrupt=True)
    (tmp_path / "bad.md").write_text("# T\n")
    rec3 = rp.rebuild_epub_file(bad, backup_ext=None)
    assert rec3["status"] == "unreadable"
    assert rec3["triage"] == rp.TRIAGE_UNDECIDABLE


def test_run_fix_epub_rebuild_falls_back_without_source(tmp_path, monkeypatch):
    """Without --rebuild every file is patched (fixed-shape zero keys);
    with --rebuild a source-less EPUB falls back to patching and is
    counted in no_source (roadmap 74)."""
    fake_epubcheck(monkeypatch, [1, 1])
    build_epub(tmp_path / "lonely.epub", DIRTY_CHAPTER)

    plain = rp.run_fix_epub(tmp_path, backup_ext=None, emit=lambda *a: None)
    assert (plain["rebuilt"], plain["no_source"], plain["rebuild_failed"]) == (0, 0, 0)
    assert plain["records"][0]["status"] == "repaired"   # patching path

    build_epub(tmp_path / "lonely.epub", DIRTY_CHAPTER)  # re-dirty (the plain run repaired it)
    build_epub(tmp_path / "with-source.epub", DIRTY_CHAPTER)
    (tmp_path / "with-source.md").write_text("# T\n\nBody.\n")
    fake_make_epub(monkeypatch)
    mixed = rp.run_fix_epub(tmp_path, backup_ext=None, emit=lambda *a: None,
                            rebuild=True)
    assert mixed["no_source"] == 1                # lonely.epub fell back
    assert mixed["rebuilt"] == 1                  # with-source.epub rebuilt
    assert mixed["records"][0]["status"] == "repaired"    # sorted: lonely first
    assert mixed["records"][1]["status"] == "rebuilt"


def test_run_fix_epub_rebuild_summary_line(tmp_path, monkeypatch):
    """The summary line gains a rebuild segment under --rebuild (roadmap 74)."""
    no_epubcheck(monkeypatch)
    build_epub(tmp_path / "a.epub", DIRTY_CHAPTER)
    (tmp_path / "a.md").write_text("# T\n\nBody.\n")
    fake_make_epub(monkeypatch)
    lines: list[str] = []
    rp.run_fix_epub(tmp_path, backup_ext=None, emit=lines.append, rebuild=True)
    assert any("rebuild:" in ln and "rebuilt" in ln for ln in lines)


def test_run_fix_epub_rebuild_heading_counts_rebuilt(tmp_path, monkeypatch):
    """The heading Summary counts a rebuilt EPUB in the changed bucket —
    symmetric with the dry run's would-rebuild (B85). Pre-fix the rebuilt
    file fell out of every bucket, so the Summary read "0 repaired"."""
    no_epubcheck(monkeypatch)
    build_epub(tmp_path / "a.epub", DIRTY_CHAPTER)
    (tmp_path / "a.md").write_text("# T\n\nBody.\n")
    fake_make_epub(monkeypatch)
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
    fake_epubcheck(monkeypatch, [2, 0])
    ep = build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
    (tmp_path / "book.md").write_text("# T\n\nBody.\n")
    captured: list[dict] = []
    fake_make_epub(monkeypatch, write=ep.read_bytes(), captured=captured)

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
    no_epubcheck(monkeypatch)
    build_epub(tmp_path / "a.epub", CLEAN_CHAPTER)
    (tmp_path / "a.md").write_bytes(b"\xff\xfe not valid utf-8\n")
    build_epub(tmp_path / "b.epub", CLEAN_CHAPTER)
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
    no_epubcheck(monkeypatch)
    build_epub(tmp_path / "a.epub", DIRTY_CHAPTER)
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
