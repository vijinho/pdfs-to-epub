"""Hermetic tests for the corpus verifier (roadmap 58).

No pandoc, no OCR, no real epubcheck — EPUB fixtures are written directly as
zip archives, and the epubcheck probe is monkeypatched for determinism (the
audit must behave identically on machines with and without the binary).
Covers: verify_epub's per-check findings (U+FFFD, literal emphasis, page-span
leaks, malformed tags, missing images, date match, corrupt zip), the
audit_corpus aggregate + JSONL, the exit-code helper, and the CLI wiring
(--corpus-verify exit codes, --json) plus the GUI-bridge ignore.
"""

import json
import subprocess
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

import pdfs_to_epub.corpus_verify as cv
from pdfs_to_epub.cli import main
from pdfs_to_epub.gui_bridge import bridge

#: Well-formed, artifact-free chapter content (the clean fixture body).
_CLEAN_CHAPTER = (
    '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>Chapter</title></head>'
    "<body><h1>Book</h1><p>Plain text, dated 1984-03-01.</p></body></html>"
)

_CONTAINER = (
    "<?xml version=\"1.0\" encoding=\"utf-8\"?>\n"
    "<container xmlns=\"urn:oasis:names:tc:opendocument:xmlns:container\" version=\"1.0\">\n"
    "  <rootfiles><rootfile full-path=\"content.opf\" "
    "media-type=\"application/oebps-package+xml\"/></rootfiles>\n"
    "</container>\n"
)


def _opf(date: str | None) -> str:
    """Minimal EPUB 3 OPF with an optional curated dc:date."""
    date_line = f"<dc:date>{date}</dc:date>\n    " if date else ""
    return (
        "<?xml version=\"1.0\" encoding=\"utf-8\"?>\n"
        "<package xmlns=\"http://www.idpf.org/2007/opf\" version=\"3.0\" "
        "unique-identifier=\"uid\">\n"
        "  <metadata xmlns:dc=\"http://purl.org/dc/elements/1.1/\">\n"
        "    <dc:identifier id=\"uid\">urn:uuid:test</dc:identifier>\n"
        f"    <dc:title>Test</dc:title>\n    <dc:language>en</dc:language>\n"
        f"    {date_line}</metadata>\n"
        "  <manifest>\n"
        "    <item id=\"c1\" href=\"ch1.xhtml\" media-type=\"application/xhtml+xml\"/>\n"
        "  </manifest>\n"
        "  <spine><itemref idref=\"c1\"/></spine>\n"
        "</package>\n"
    )


def _build_epub(path: Path, chapter: str = _CLEAN_CHAPTER, date: str | None = None,
                image: bytes | None = None, corrupt: bool = False) -> Path:
    """Write a minimal EPUB fixture (container + OPF + one chapter); returns its path.

    ``image`` adds a referenced + embedded PNG; ``corrupt`` writes garbage
    bytes instead of a zip. The chapter is the raw xhtml body — tests inject
    artifacts through it.
    """
    if corrupt:
        path.write_bytes(b"this is not a zip archive, just bytes")
        return path
    manifest = ("    <item id=\"c1\" href=\"ch1.xhtml\" media-type=\"application/xhtml+xml\"/>\n"
                "    <item id=\"img1\" href=\"img.png\" media-type=\"image/png\"/>\n") if image else \
               ("    <item id=\"c1\" href=\"ch1.xhtml\" media-type=\"application/xhtml+xml\"/>\n")
    opf = _opf(date).replace(
        "    <item id=\"c1\" href=\"ch1.xhtml\" media-type=\"application/xhtml+xml\"/>\n",
        manifest)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml", _CONTAINER)
        z.writestr("content.opf", opf)
        z.writestr("ch1.xhtml", chapter)
        if image is not None:
            z.writestr("img.png", image)
    return path


def _no_epubcheck(monkeypatch):
    """Force the epubcheck probe to report unavailable (deterministic audits).

    B77: patch the epub module's own `shutil` reference — run_epubcheck's
    PATH probe resolves it there — with a stub exposing `which`. The old
    stdlib patch replaced the shared module attribute, leaking the stub to
    every library calling shutil.which during the test.
    """
    import pdfs_to_epub.epub as epub_mod
    monkeypatch.setattr(epub_mod, "shutil", SimpleNamespace(which=lambda name: None))


# ── verify_epub: the clean baseline ───────────────────────────────────────

def test_clean_epub_no_findings(tmp_path, monkeypatch):
    """A well-formed EPUB with a matching date audits clean."""
    _no_epubcheck(monkeypatch)
    epub = _build_epub(tmp_path / "clean.epub", date="1984-03-01")
    record = cv.verify_epub(epub)
    assert record["findings"] == []
    assert record["book"] == "clean"
    assert record["checks"]["epubcheck"] == "unavailable"
    assert record["checks"]["zip"] == "ok"


def test_epubcheck_unavailable_recorded(tmp_path, monkeypatch):
    """An absent epubcheck binary is recorded, never a failure (best-effort)."""
    _no_epubcheck(monkeypatch)
    record = cv.verify_epub(_build_epub(tmp_path / "b.epub"))
    assert record["checks"]["epubcheck"] == "unavailable"


def test_epubcheck_error_lines_are_findings(tmp_path, monkeypatch):
    """epubcheck ERROR/FATAL lines become findings; warnings do not."""
    import pdfs_to_epub.epub as epub_mod
    # B77: the epub module's shutil reference, not the stdlib module (leak).
    monkeypatch.setattr(epub_mod, "shutil",
                        SimpleNamespace(which=lambda name: "/fake/epubcheck"))
    monkeypatch.setattr(cv.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(
        a[0], 1, stdout="WARNING (OEBPS): noise\nERROR(RSC-005): bad resource\n", stderr=""))
    record = cv.verify_epub(_build_epub(tmp_path / "b.epub"))
    assert record["checks"]["epubcheck"] == "errors"
    checks = [f["check"] for f in record["findings"]]
    assert checks.count("epubcheck") == 1          # the WARNING line is ignored
    assert "bad resource" in record["findings"][0]["detail"]


# ── verify_epub: artifact scan ────────────────────────────────────────────

def test_fffd_finding(tmp_path, monkeypatch):
    """U+FFFD replacement characters are reported with their count."""
    _no_epubcheck(monkeypatch)
    epub = _build_epub(tmp_path / "b.epub", chapter="<html><body><p>go\ufffdod</p></body></html>")
    record = cv.verify_epub(epub)
    fffd = [f for f in record["findings"] if f["check"] == "fffd"]
    assert len(fffd) == 1 and fffd[0]["count"] == 1


def test_literal_emphasis_finding(tmp_path, monkeypatch):
    """Literal *word* pairs left as text are residue (pandoc would have rendered them)."""
    _no_epubcheck(monkeypatch)
    epub = _build_epub(tmp_path / "b.epub",
                       chapter="<html><body><p>Plain *emphasis* here.</p></body></html>")
    record = cv.verify_epub(epub)
    lit = [f for f in record["findings"] if f["check"] == "literal-emphasis"]
    assert len(lit) == 1 and lit[0]["count"] == 1
    # Contrast: <em> markup is not residue — only literal asterisks are.
    clean = _build_epub(tmp_path / "c.epub",
                        chapter="<html><body><p>Plain <em>emphasis</em> here.</p></body></html>")
    assert not [f for f in cv.verify_epub(clean)["findings"] if f["check"] == "literal-emphasis"]


def test_page_span_leak_finding(tmp_path, monkeypatch):
    """A page-span anchor inside a heading is a leak; in the body it is fine."""
    _no_epubcheck(monkeypatch)
    leak = _build_epub(tmp_path / "leak.epub",
                       chapter="<html><body><h2><span id=\"page-1-0\"></span>Title</h2></body></html>")
    record = cv.verify_epub(leak)
    leaks = [f for f in record["findings"] if f["check"] == "page-span-leak"]
    assert len(leaks) == 1 and leaks[0]["count"] == 1
    body = _build_epub(tmp_path / "body.epub",
                       chapter="<html><body><p>Body <span id=\"page-8-0\"></span>text.</p></body></html>")
    assert not [f for f in cv.verify_epub(body)["findings"] if f["check"] == "page-span-leak"]


def test_malformed_tag_finding(tmp_path, monkeypatch):
    """Unclosed tags fail the strict XML parse and become a finding."""
    _no_epubcheck(monkeypatch)
    epub = _build_epub(tmp_path / "b.epub", chapter="<html><body><p>unclosed paragraph</body></html>")
    record = cv.verify_epub(epub)
    assert any(f["check"] == "malformed" for f in record["findings"])


def test_image_reference_checks(tmp_path, monkeypatch):
    """An <img src> must resolve inside the archive; missing is a finding."""
    _no_epubcheck(monkeypatch)
    with_image = _build_epub(
        tmp_path / "with.epub",
        chapter="<html><body><p>See <img src=\"img.png\"/></p></body></html>",
        image=b"\x89PNG fake bytes")
    assert not [f for f in cv.verify_epub(with_image)["findings"] if f["check"] == "missing-image"]
    without = _build_epub(
        tmp_path / "without.epub",
        chapter="<html><body><p>See <img src=\"img.png\"/></p></body></html>",
        image=None)
    missing = [f for f in cv.verify_epub(without)["findings"] if f["check"] == "missing-image"]
    assert len(missing) == 1 and "img.png" in missing[0]["detail"]


def test_corrupt_zip_finding(tmp_path, monkeypatch):
    """A non-zip .epub is a finding, never an exception (the audit continues)."""
    _no_epubcheck(monkeypatch)
    record = cv.verify_epub(_build_epub(tmp_path / "b.epub", corrupt=True))
    assert any(f["check"] == "zip" for f in record["findings"])
    assert record["checks"]["zip"] == "unreadable"


def test_directory_named_epub_finding(tmp_path, monkeypatch):
    """A directory passed as an EPUB is an unreadable finding, not a crash."""
    _no_epubcheck(monkeypatch)
    d = tmp_path / "dir.epub"
    d.mkdir()
    record = cv.verify_epub(d)
    assert any(f["check"] == "zip" for f in record["findings"])


# ── verify_epub: date match (the magazine pattern) ────────────────────────

def test_date_match_finding(tmp_path, monkeypatch):
    """A title-page date that differs from the curated date is flagged."""
    _no_epubcheck(monkeypatch)
    epub = _build_epub(
        tmp_path / "b.epub", date="1984-03-01",
        chapter="<html><body><h1>Issue</h1><p>Added 2019-06-07.</p></body></html>")
    record = cv.verify_epub(epub)
    dates = [f for f in record["findings"] if f["check"] == "date-match"]
    assert len(dates) == 1
    assert "2019-06-07" in dates[0]["detail"] and "1984-03-01" in dates[0]["detail"]


def test_date_match_matching_is_clean(tmp_path, monkeypatch):
    """A title-page date equal to the curated date passes silently."""
    _no_epubcheck(monkeypatch)
    epub = _build_epub(
        tmp_path / "b.epub", date="1984-03-01",
        chapter="<html><body><h1>Issue</h1><p>Published 1984-03-01.</p></body></html>")
    assert not [f for f in cv.verify_epub(epub)["findings"] if f["check"] == "date-match"]


def test_date_match_undecidable_no_finding(tmp_path, monkeypatch):
    """No curated date (or no title-page date) — undecidable, no finding."""
    _no_epubcheck(monkeypatch)
    no_opf_date = _build_epub(tmp_path / "a.epub", date=None,
                              chapter="<html><body><p>Added 2019-06-07.</p></body></html>")
    assert not [f for f in cv.verify_epub(no_opf_date)["findings"] if f["check"] == "date-match"]
    no_title_date = _build_epub(tmp_path / "b.epub", date="1984-03-01",
                                chapter="<html><body><p>No dates here.</p></body></html>")
    assert not [f for f in cv.verify_epub(no_title_date)["findings"] if f["check"] == "date-match"]


# ── audit_corpus + exit codes ─────────────────────────────────────────────

def test_audit_corpus_summary_and_jsonl(tmp_path, monkeypatch):
    """The audit walks every EPUB, writes one JSONL record per book, and summarises."""
    _no_epubcheck(monkeypatch)
    _build_epub(tmp_path / "clean.epub", date="1984-03-01")
    _build_epub(tmp_path / "bad.epub", date="1984-03-01",
                chapter="<html><body><p>go\ufffdod *residue*</p></body></html>")
    summary = cv.audit_corpus(tmp_path)
    assert summary["audited"] == 2
    assert summary["clean"] == 1
    assert summary["with_findings"] == 1
    assert summary["findings_total"] == 2           # U+FFFD + literal emphasis — exact (B79)
    lines = Path(summary["jsonl"]).read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    books = {json.loads(ln)["book"] for ln in lines}
    assert books == {"clean", "bad"}
    assert cv.exit_code_for(summary) == cv.EXIT_FINDINGS
    assert cv.exit_code_for({"findings_total": 0}) == cv.EXIT_CLEAN


def test_audit_corpus_missing_dir_raises(tmp_path):
    """A non-directory root raises ValueError (the CLI maps it to exit 2)."""
    with pytest.raises(ValueError):
        cv.audit_corpus(tmp_path / "nope")


# ── CLI wiring ────────────────────────────────────────────────────────────

def test_cli_corpus_verify_exit_codes(tmp_path, monkeypatch, capsys):
    """--corpus-verify exits 0 clean / 1 findings / 2 error-or-empty (triage contract)."""
    _no_epubcheck(monkeypatch)
    clean_dir = tmp_path / "clean"
    clean_dir.mkdir()
    _build_epub(clean_dir / "ok.epub", date="1984-03-01")
    assert main(["--corpus-verify", str(clean_dir)]) == 0
    assert "1 clean" in capsys.readouterr().out

    bad_dir = tmp_path / "bad"
    bad_dir.mkdir()
    _build_epub(bad_dir / "bad.epub", chapter="<html><body><p>go\ufffdod</p></body></html>")
    assert main(["--corpus-verify", str(bad_dir)]) == 1
    capsys.readouterr()

    assert main(["--corpus-verify", str(tmp_path / "missing")]) == 2   # bad directory
    capsys.readouterr()

    empty = tmp_path / "empty"
    empty.mkdir()
    assert main(["--corpus-verify", str(empty)]) == 2                  # no EPUBs found
    assert "No EPUBs found" in capsys.readouterr().out


def test_cli_corpus_verify_json_emits_summary(tmp_path, monkeypatch, capsys):
    """--json emits the audit summary as machine-readable JSON."""
    _no_epubcheck(monkeypatch)
    d = tmp_path / "corpus"
    d.mkdir()
    _build_epub(d / "ok.epub", date="1984-03-01")
    assert main(["--corpus-verify", str(d), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["audited"] == 1 and payload["findings_total"] == 0


# ── GUI bridge: CLI-only flag ─────────────────────────────────────────────

def test_gui_bridge_corpus_verify_ignored(tmp_path, capsys):
    """Roadmap 58: --corpus-verify is CLI-only — the bridge reports it ignored
    and writes nothing (the GUI has no post-run audit surface)."""
    cfg = tmp_path / "settings.yml"
    cfg.write_text("dpi: 300\n")
    bridge(["--corpus-verify", str(tmp_path)], settings_file=str(cfg))
    assert yaml.safe_load(cfg.read_text()) == {"dpi": 300}      # settings untouched
    assert "--corpus-verify" in capsys.readouterr().err