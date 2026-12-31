"""Hermetic tests for the cross-engine consensus gate (roadmap 37).

The gate is opt-in: pages below the confidence floor or degenerate by
repetition/length tests get a Tesseract re-transcription; disagreement flags
the page's blocks in quality.json for review. These tests inject the
transcriber (no tesseract binary, no OCR model) and pin the selection,
comparison, flagging, and the run_surya_single/CLI wiring. The default
single-engine path is pinned untouched (no consensus key without --consensus).
"""

import json
import shutil
from pathlib import Path

from helpers import fake_backend, fake_hw, make_pdf, no_conda, no_epubs, tsv

import pdfs_to_epub.consensus as consensus
import pdfs_to_epub.pipeline as pipeline
import pdfs_to_epub.surya_worker as surya_worker


def _page(pno, blocks, **kw):
    """Build one results page dict for the consensus tests."""
    d = {"page": pno, "blocks": blocks}
    d.update(kw)
    return d


def _block(order, label, conf, html="some text", **kw):
    """Build one results block dict for the consensus tests."""
    d = {"reading_order": order, "label": label, "confidence": conf, "html": html}
    d.update(kw)
    return d


def _results(stem, pages):
    """Build a results.json-shaped payload keyed by stem."""
    return {stem: pages}


# ── Pure helpers ─────────────────────────────────────────────────────────

def test_page_mean_confidence():
    """Mean over blocks with confidence; skipped/error/no-signal blocks excluded."""
    page = _page(1, [
        _block(0, "text", 0.9),
        _block(1, "text", 0.7),
        _block(2, "text", 0.5, skipped=True),   # excluded
        _block(3, "text", 0.1, error="boom"),   # excluded
        _block(4, "text", None),                # no confidence signal — excluded
    ])
    assert consensus._page_mean_confidence(page) == 0.8  # (0.9 + 0.7) / 2
    assert consensus._page_mean_confidence(_page(1, [])) is None


def test_degeneracy_repetition_line():
    """A page whose lines are mostly duplicates is degenerate (fabrication signal)."""
    text = "the same line\nthe same line\nthe same line\nother line\n"
    assert consensus._degeneracy_reason(text) == "repetition"


def test_degeneracy_repetition_words():
    """One word dominating the page (>=20 words, >60% share) is degenerate."""
    text = " ".join(["lorem"] * 15 + ["ipsum", "dolor", "sit", "amet", "consectetur"])
    assert consensus._degeneracy_reason(text) == "repetition"


def test_degeneracy_short():
    """A nearly empty page is degenerate (short)."""
    assert consensus._degeneracy_reason("ab") == "short"


def test_degeneracy_healthy():
    """Normal prose is not degenerate."""
    text = ("Chapter one. The quick brown fox jumps over the lazy dog. "
            "Another sentence here with different words entirely. More text follows.")
    assert consensus._degeneracy_reason(text) is None


def test_similarity_normalisation():
    """Comparison is case/whitespace-insensitive; identical -> 1.0, disjoint -> below the ratio."""
    assert consensus._similarity("Hello  World", "hello world") == 1.0
    assert consensus._similarity("alpha beta gamma", "delta epsilon zeta") < consensus._CONSENSUS_DISAGREE_RATIO


# ── Selection + comparison (injected transcriber) ────────────────────────

def test_selection_low_confidence_page():
    """A page whose mean confidence is below the floor is selected (low_confidence)."""
    pages = [_page(1, [_block(0, "text", 0.95), _block(1, "text", 0.95)]),   # healthy
             _page(2, [_block(0, "text", 0.55), _block(1, "text", 0.65)])]    # mean 0.60
    seen: list = []

    def transcribe(pdf, pno, dpi):
        """Test helper: transcribe — record the page and return matching text."""
        seen.append(pno)
        return "some text"

    report = consensus.consensus_check(_results("book", pages), "book",
                                       __import__("pathlib").Path("/nonexistent.pdf"), 96,
                                       page_texts={1: "healthy page text here", 2: "some text"},
                                       transcribe=transcribe)
    assert seen == [2]  # only the low-confidence page was re-transcribed
    selected = report["pages_selected"]
    assert selected == [{"page": 2, "reason": "low_confidence", "mean_confidence": 0.6}]
    assert report["disagreements"] == []  # identical text agrees


def test_selection_degenerate_page():
    """High-confidence but degenerate text is still selected (the fabrication case)."""
    degenerate = "the same line\n" * 6
    pages = [_page(1, [_block(0, "text", 0.98, html=degenerate)])]
    seen: list = []

    def transcribe(pdf, pno, dpi):
        """Test helper: transcribe — record and return unrelated text."""
        seen.append(pno)
        return "completely different words here"

    report = consensus.consensus_check(_results("book", pages), "book",
                                       __import__("pathlib").Path("/nonexistent.pdf"), 96,
                                       page_texts={1: degenerate}, transcribe=transcribe)
    assert seen == [1]
    assert report["pages_selected"] == [{"page": 1, "reason": "repetition",
                                         "mean_confidence": 0.98}]
    # Degenerate page vs a real transcription: disagreement flags the block.
    dis = report["disagreements"]
    assert len(dis) == 1 and dis[0]["page"] == 1
    assert dis[0]["blocks"] == [{"reading_order": 0, "label": "text", "confidence": 0.98}]
    assert dis[0]["similarity"] < consensus._CONSENSUS_DISAGREE_RATIO


def test_transcription_failure_recorded():
    """A page whose Tesseract pass fails lands in untranscribed, never crashes."""
    pages = [_page(1, [_block(0, "text", 0.5)])]
    report = consensus.consensus_check(_results("book", pages), "book",
                                       __import__("pathlib").Path("/nonexistent.pdf"), 96,
                                       page_texts={1: "low text"},
                                       transcribe=lambda pdf, pno, dpi: None)
    assert report["untranscribed"] == [1]
    assert report["disagreements"] == []


def test_no_tesseract_available_returns_none(tmp_path, monkeypatch):
    """Without the tesseract binary the gate reports nothing (default path intact)."""
    monkeypatch.setattr(consensus, "tesseract_available", lambda: False)
    pages = [_page(1, [_block(0, "text", 0.5)])]
    report = consensus.consensus_check(_results("book", pages), "book",
                                       tmp_path / "book.pdf", 96,
                                       page_texts={1: "low text"})
    assert report is None


def test_tesseract_available_finds_binary(monkeypatch):
    """tesseract_available reports shutil.which's answer."""
    monkeypatch.setattr(consensus.shutil, "which", lambda name: "/usr/bin/tesseract" if name == "tesseract" else None)
    assert consensus.tesseract_available() is True
    monkeypatch.setattr(consensus.shutil, "which", lambda name: None)
    assert consensus.tesseract_available() is False


def test_tesseract_transcribe_runs_argv_and_timeout(tmp_path, monkeypatch):
    """tesseract_transcribe renders the page and runs tesseract as an argv
    list with TSV output (roadmap 53 — per-word confidence drives the
    adaptive retry); explicit timeout, captured output."""
    pdf = tmp_path / "book.pdf"
    pdf.write_bytes(make_pdf([{"text": "hello world"}]))
    seen: dict = {}

    def fake_run(cmd, **kw):
        """Test helper: fake_run — record argv/timeout and return canned TSV.

        High-confidence words keep the page mean above the retry floor, so
        exactly one tesseract call happens.
        """
        seen["cmd"] = cmd
        seen["kw"] = kw

        class Proc:
            """Minimal CompletedProcess stand-in."""

            returncode = 0
            stdout = tsv([(96.0, "tesseract", 1), (95.0, "says", 1),
                          (94.0, "hello", 1)])

        return Proc()

    monkeypatch.setattr(consensus.shutil, "which", lambda name: "/usr/bin/tesseract")
    monkeypatch.setattr(consensus.subprocess, "run", fake_run)
    text = consensus.tesseract_transcribe(pdf, 1, 96)
    assert text == "tesseract says hello"
    assert seen["cmd"][0] == "/usr/bin/tesseract"  # argv list, never shell
    assert seen["cmd"][1].endswith(".png") and seen["cmd"][2] == "stdout"
    assert "tsv" in seen["cmd"][3:]  # per-word confidence output (roadmap 53)
    assert seen["kw"]["timeout"] == consensus._CONSENSUS_TIMEOUT
    assert seen["kw"]["capture_output"] is True


def test_tesseract_transcribe_resolves_symlinked_tempdir(tmp_path, monkeypatch):
    """B82: the argv path handed to tesseract is symlink-free — Leptonica
    rewrites /tmp-prefixed paths on macOS (tesseract#4333), so a temp dir
    reached through a symlink must arrive resolved or every tesseract call
    fails with "image file not found"."""
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real, target_is_directory=True)
    td = link / "consensus-xyz"
    seen: dict = {}

    class FakeTemporaryDirectory:
        """Test helper: TemporaryDirectory stand-in returning a symlinked path.

        Creates the directory through the symlink (writes land in ``real``)
        and removes it on exit, mirroring tempfile's contract.
        """

        def __init__(self, *args, **kwargs):
            """Ignore the prefix kwarg; the path is fixed by the test."""

        def __enter__(self):
            """Create the temp dir through the symlink and return its path."""
            td.mkdir(parents=True, exist_ok=True)
            return str(td)

        def __exit__(self, *exc):
            """Remove the temp dir (mirrors tempfile cleanup)."""
            shutil.rmtree(td, ignore_errors=True)

    def fake_run(cmd, **kw):
        """Test helper: fake_run — record argv, return canned high-confidence TSV."""
        seen["cmd"] = cmd

        class Proc:
            """Minimal CompletedProcess stand-in."""

            returncode = 0
            stdout = tsv([(96.0, "tesseract", 1), (95.0, "says", 1),
                          (94.0, "hello", 1)])

        return Proc()

    pdf = tmp_path / "book.pdf"
    pdf.write_bytes(make_pdf([{"text": "hello world"}]))
    monkeypatch.setattr(consensus.tempfile, "TemporaryDirectory",
                        FakeTemporaryDirectory)
    monkeypatch.setattr(consensus.shutil, "which", lambda name: "/usr/bin/tesseract")
    monkeypatch.setattr(consensus.subprocess, "run", fake_run)
    consensus.tesseract_transcribe(pdf, 1, 96)
    # B82: the png lands under the real temp dir, not the symlink — the argv
    # path is resolved (parent.parent == real, not link).
    assert Path(seen["cmd"][1]).parent.parent == real
    assert seen["cmd"][1].endswith(".png")


# ── run_surya_single wiring ──────────────────────────────────────────────

_GOOD = "The quick brown fox jumps over the lazy dog. " * 8


def test_run_surya_single_consensus_flags_disagreement(tmp_path, monkeypatch):
    """consensus=True + a disagreeing Tesseract pass: quality.json gains a
    consensus section flagging the page's blocks; the markdown is untouched."""
    out = tmp_path / "out"
    pdf = tmp_path / "book.pdf"
    pdf.write_bytes(make_pdf([{"text": None, "image": True}]))  # one image page -> OCR
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: "/fake/surya_ocr")
    monkeypatch.setattr(surya_worker, "_run_ocr_subprocess",
                        lambda cmd, env, pdf_name, timeout=3600, health_probe=None: _fake_ocr(out, "book", tmp_path))
    monkeypatch.setattr(consensus, "tesseract_available", lambda: True)
    monkeypatch.setattr(consensus, "tesseract_transcribe",
                        lambda p, pno, dpi: "utterly different transcription here")

    md = surya_worker.run_surya_single(pdf, out, 1, 96, 4, consensus=True)
    assert md is not None
    assert "fabricated page text" in md.read_text(encoding="utf-8")  # primary text kept
    quality = json.loads((md.parent / "quality.json").read_text(encoding="utf-8"))
    cons = quality["consensus"]
    assert cons["engine"] == "tesseract"
    assert cons["pages_selected"] == [{"page": 1, "reason": "low_confidence",
                                       "mean_confidence": 0.4}]
    assert len(cons["disagreements"]) == 1
    assert cons["disagreements"][0]["blocks"] == [{"reading_order": 0, "label": "text",
                                                   "confidence": 0.4}]


def _fake_ocr(out, stem, tmp_path):
    """Write a results.json with one low-confidence block; return (stdout, rc)."""
    mdc = out / stem
    mdc.mkdir(parents=True, exist_ok=True)
    (mdc / "results.json").write_text(json.dumps(
        {stem: [{"page": 1, "blocks": [
            {"label": "text", "reading_order": 0, "confidence": 0.4,
             "html": "fabricated page text"}]}]}), encoding="utf-8")
    return ("ok\n", 0)


def test_run_surya_single_default_path_has_no_consensus(tmp_path, monkeypatch):
    """Without consensus=True the quality.json shape is unchanged (no key)."""
    out = tmp_path / "out"
    pdf = tmp_path / "book.pdf"
    pdf.write_bytes(make_pdf([{"text": None, "image": True}]))
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: "/fake/surya_ocr")
    monkeypatch.setattr(surya_worker, "_run_ocr_subprocess",
                        lambda cmd, env, pdf_name, timeout=3600, health_probe=None: _fake_ocr(out, "book", tmp_path))
    # Even with tesseract available, the default path never runs the gate.
    monkeypatch.setattr(consensus, "tesseract_available", lambda: True)

    md = surya_worker.run_surya_single(pdf, out, 1, 96, 4)
    assert md is not None
    quality = json.loads((md.parent / "quality.json").read_text(encoding="utf-8"))
    assert "consensus" not in quality


# ── Pipeline + CLI wiring ────────────────────────────────────────────────

def test_process_pdf_threads_consensus_to_backend(tmp_path):
    """consensus reaches the backend through the stage chain (and defaults off)."""
    pdf = tmp_path / "src" / "a.pdf"
    pdf.parent.mkdir(parents=True, exist_ok=True)
    pdf.write_bytes(make_pdf([{"text": _GOOD}]))
    fb = fake_backend()
    pipeline.process_pdf(pdf, tmp_path / "src", tmp_path / "out", 1, 96, 4,
                         explicit_output=False, backend=fb, consensus=True)
    assert fb.calls[0]["consensus"] is True
    fb2 = fake_backend()
    pipeline.process_pdf(pdf, tmp_path / "src", tmp_path / "out2", 1, 96, 4,
                         explicit_output=False, backend=fb2)
    assert fb2.calls[0]["consensus"] is False  # default: gate off (fresh output dir — the first call wrote md)


def test_cli_consensus_flag_reaches_process_pdf(monkeypatch, tmp_path):
    """cli.main --consensus passes consensus=True to process_pdf; off by default."""
    from pdfs_to_epub.cli import main

    no_conda(monkeypatch)
    monkeypatch.setattr(pipeline, "hardware_json", lambda: fake_hw())
    no_epubs(monkeypatch)
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.pdf").write_bytes(make_pdf([{"text": _GOOD}]))
    settings = tmp_path / "settings.yml"
    settings.write_text("parallel: 1\ndpi: 96\nkeep_markdown: true\n")

    recorded: list[bool] = []

    def spy(pdf, source, output, *a, **k):
        """Test helper: spy — record the consensus kwarg and return a converted shape."""
        recorded.append(k.get("consensus", False))
        md = tmp_path / "out" / Path(pdf).stem / f"{Path(pdf).stem}.md"
        md.parent.mkdir(parents=True, exist_ok=True)
        md.write_text("# done\n")
        return {"status": "converted", "rel_path": f"{Path(pdf).stem}.pdf",
                "stem": Path(pdf).stem, "md_file": str(md),
                "epub_file": str(tmp_path / "a.epub"), "already_converted": False}

    monkeypatch.setattr(pipeline, "process_pdf", spy)
    rc = main(["--consensus", "--settings", str(settings), str(src), str(tmp_path / "out")])
    assert rc == 0
    assert recorded == [True]

def test_tesseract_transcribe_replaces_invalid_bytes(tmp_path, monkeypatch):
    """B43: tesseract stdout carrying an invalid UTF-8 byte decodes with
    replacement — the strict decode raised UnicodeDecodeError and the whole
    page lost its consensus check (observed: 0x89 on real books)."""
    pdf = tmp_path / "book.pdf"
    pdf.write_bytes(make_pdf([{"text": "hello"}]))  # real PDF so rasterize parses it
    seen = {}

    def fake_run(cmd, **kw):
        seen.update(kw)

        class _Proc:
            """Test helper/fake: a successful tesseract run (TSV, roadmap 53)."""
            returncode = 0
            stdout = tsv([(96.0, "transcribed", 1), (95.0, "text", 1)])

        return _Proc()

    # Bypass the real-binary requirement; record the decode kwargs.
    monkeypatch.setattr(consensus.shutil, "which", lambda _name: "/usr/bin/tesseract")
    monkeypatch.setattr(consensus.subprocess, "run", fake_run)
    out = consensus.tesseract_transcribe(pdf, 1, 96)
    assert seen.get("encoding") == "utf-8"  # deterministic decode, not locale-dependent
    assert seen.get("errors") == "replace"  # invalid bytes become replacement chars
    assert out == "transcribed text"
