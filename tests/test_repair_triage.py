"""Hermetic tests for the repairability triage + reprocessing queue
(roadmap 73/80).

No OCR, no pandoc, no real epubcheck. Covers: the triage verdict units
(md/epub), the vocabulary gate, triage records written beside repaired
files (clean/undecidable/unreadable/needs-reconversion), the run_fix_*
triage counts, and the roadmap-80 wiring — one needs-reconversion record
beside the repair root per verdict, a single-file PATH queues beside the
file's own directory, dry runs never queue. The markdown repair side
lives in test_repair_markdown.py, the epub side in test_repair_epub.py,
the rebuild mode in test_repair_rebuild.py.

Split out of test_repair.py (roadmap 116) so each file maps to
one part of the module; shared fixtures live in helpers.py.
"""

import json

from helpers import CLEAN, DIRTY, DIRTY_CHAPTER, build_epub, fake_epubcheck, no_epubcheck

import pdfs_to_epub.repair as rp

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
    fake_epubcheck(monkeypatch, [2, 0])
    ep = build_epub(tmp_path / "a.epub", DIRTY_CHAPTER)
    assert rp.repair_epub_file(ep, backup_ext=None)["triage"] == rp.TRIAGE_REPAIRED

    fake_epubcheck(monkeypatch, [3, 1])
    ep = build_epub(tmp_path / "b.epub", DIRTY_CHAPTER)
    assert rp.repair_epub_file(ep, backup_ext=None)["triage"] == rp.TRIAGE_PARTIAL

    fake_epubcheck(monkeypatch, [3, 3])
    ep = build_epub(tmp_path / "c.epub", DIRTY_CHAPTER)
    rec = rp.repair_epub_file(ep, backup_ext=None)
    assert rec["status"] == "repaired"
    assert rec["triage"] == rp.TRIAGE_NEEDS_RECONVERSION

    no_epubcheck(monkeypatch)
    ep = build_epub(tmp_path / "d.epub", DIRTY_CHAPTER)
    assert rp.repair_epub_file(ep, backup_ext=None)["triage"] == rp.TRIAGE_UNDECIDABLE


def test_fix_epub_triage_restored_needs_reconversion(tmp_path, monkeypatch):
    """A guard-restored record (roadmap 75) triages as needs-re-
    conversion — the after count is re-aligned to the before, so the
    comparison says "no improvement" by construction."""
    fake_epubcheck(monkeypatch, [5, 9])
    ep = build_epub(tmp_path / "book.epub", DIRTY_CHAPTER)
    rec = rp.repair_epub_file(ep, backup_ext=None)
    assert rec["status"] == "restored"
    assert rec["triage"] == rp.TRIAGE_NEEDS_RECONVERSION


def test_fix_epub_triage_clean_and_unreadable(tmp_path, monkeypatch):
    """A clean file triages clean; a corrupt archive undecidable."""
    no_epubcheck(monkeypatch)
    ep = build_epub(tmp_path / "clean.epub")
    assert rp.repair_epub_file(ep, backup_ext=None)["triage"] == rp.TRIAGE_CLEAN

    bad = build_epub(tmp_path / "bad.epub", corrupt=True)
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
    fake_epubcheck(monkeypatch, [3, 1])
    build_epub(tmp_path / "a.epub", DIRTY_CHAPTER)
    lines: list[str] = []
    summary = rp.run_fix_epub(tmp_path, backup_ext=None, emit=lines.append)
    assert summary["triage"][rp.TRIAGE_PARTIAL] == 1
    assert sum(summary["triage"].values()) == summary["files"]
    assert any("TRIAGE" in ln for ln in lines)
    assert any("triage:" in ln and "partial" in ln for ln in lines)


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
    fake_epubcheck(monkeypatch, [3, 3])
    ep = build_epub(tmp_path / "damaged.epub", DIRTY_CHAPTER)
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
    fake_epubcheck(monkeypatch, [3, 3])
    (tmp_path / "sub").mkdir()
    ep = build_epub(tmp_path / "sub" / "damaged.epub", DIRTY_CHAPTER)
    summary = rp.run_fix_epub(ep, backup_ext=None)
    assert summary["queued"] == 1
    assert (tmp_path / "sub" / ".reprocess.jsonl").exists()
    lines = (tmp_path / "sub" / ".reprocess.jsonl").read_text(
        encoding="utf-8").splitlines()
    assert json.loads(lines[0])["source"] == str(ep)
