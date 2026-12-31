"""Hermetic tests for the quality-gated LM post-correction (roadmap 48).

No GPU, no real LM — the correction pass injects a ``generate`` callable
(the same seam the MLX adapter fills in production). Pins:

- chunk_markdown: paragraph packing under the cap, oversized paragraphs
  atomic, empty input,
- change_ratio / cer: identical zero, repair low, rewrite high, empty edges,
- verify_correction: rewrite-cap rejection, structural non-regression
  rejection (dropped inline tags, dropped pipe rows, lost front matter),
  word-form non-regression rejection, empty-output rejection,
  undecidable-ratio pass-through,
- correct_markdown / correct_book: prompt shape, failed-chunk fallback,
  transient-failure retry + backoff (roadmap 60), front matter + HTML table
  protection (verbatim, layout preserved),
  progress callback book-level chunk counts (roadmap 59),
  verified and rejected end-to-end outcomes,
- run_lm_correction: queue consumption + dedupe, queue-record keying
  accommodation (roadmap 80 — repair-triage records keyed by the repaired
  Markdown/EPUB: the md resolves directly, the EPUB rebuild goes in place
  or follows the layout convention, an undecidable target skips the
  rebuild), archaic-era skip (items 57 + 86 — book-quality and
  repair-triage records, era through the original source), agreement-fail
  corrected regardless of era, missing-markdown
  skip, already-corrected skip, crash-recovery retry (backup identical to the
  Markdown), original backup + in-place corrected write,
  EPUB rebuild call + failure recording, report JSONL shape, malformed lines,
  empty queue no-op, per-chunk progress lines + ETA gating (roadmap 59),
  Calibre push of rebuilt EPUBs — success, False, and raising recorded never
  fatal (roadmap 61),
- the MLX adapter: availability probe, make_mlx_generate None without the
  backend, cached load + chat-template rendering with a fake mlx_lm.
- the remote backend (roadmap 67): make_lm_generate selects remote_generate
  under PDFS_EPUB_LM_BASE_URL and falls back to MLX/None without it;
  remote_generate posts the chat-completion payload (model from
  PDFS_EPUB_LM_MODEL, system message, max_tokens, Bearer auth from
  PDFS_EPUB_LM_API_KEY) and returns the content; the empty-base-URL guard
  raises; the remote backend works through the chunk path unchanged.
"""

import json
import zipfile
from pathlib import Path

import pytest
from helpers import touch_pdf, write_md, write_opf

import pdfs_to_epub.lm_correction as lm_correction
import pdfs_to_epub.text_quality as text_quality
from pdfs_to_epub.lm_correction import (
    LM_CHANGE_MAX_RATIO,
    cer,
    change_ratio,
    chunk_markdown,
    correct_book,
    correct_markdown,
    make_lm_generate,
    make_mlx_generate,
    mlx_backend_available,
    mlx_generate,
    remote_generate,
    run_lm_correction,
    verify_correction,
)

# Real bundled-vocabulary words — ratio decidable when the text uses them.
_VOCAB = text_quality.load_vocabulary()
_REAL_WORDS = sorted(w for w in (_VOCAB or set()) if len(w) >= 4)
assert len(_REAL_WORDS) >= 150


def _book_text(n_words: int = 120) -> str:
    """A decidable book fixture: n distinct real words, one per paragraph."""
    return "\n\n".join(_REAL_WORDS[i] + " " + _REAL_WORDS[(i + 1) % len(_REAL_WORDS)]
                       for i in range(n_words))


# ── chunk_markdown ───────────────────────────────────────────────────────────

def test_chunk_markdown_paragraphs_are_atomic():
    """Each oversized paragraph becomes its own chunk — never split mid-paragraph."""
    chunks = chunk_markdown("one\n\ntwo", 3)
    assert chunks == ["one", "two"]


def test_chunk_markdown_packs_under_cap():
    """Consecutive small paragraphs pack into one chunk under the cap."""
    text = "\n\n".join(["aaaa", "bbbb", "cccc"])
    chunks = chunk_markdown(text, 10)
    assert len(chunks) == 2                 # "aaaa\n\nbbbb" (9) then "cccc"
    assert chunks[0] == "aaaa\n\nbbbb"
    assert all(len(c) <= 10 for c in chunks)


def test_chunk_markdown_preserves_text():
    """Rejoining chunks with blank lines reproduces the text (up to blank-line normalisation)."""
    text = "para one text.\n\npara two text.\n\n\npara three text."
    chunks = chunk_markdown(text, 15)
    assert "\n\n".join(chunks) == "para one text.\n\npara two text.\n\npara three text."


def test_chunk_markdown_empty():
    """Empty/whitespace text yields no chunks."""
    assert chunk_markdown("") == []
    assert chunk_markdown("   \n  ") == []


# ── change_ratio / cer ───────────────────────────────────────────────────────

def test_change_ratio_identical_and_edges():
    """Identical text measures zero; empty-side cases bound to 0.0/1.0."""
    assert change_ratio("a b c", "a b c") == 0.0
    assert change_ratio("", "") == 0.0
    assert change_ratio("a b", "") == 1.0
    assert change_ratio("", "a b") == 1.0


def test_change_ratio_repair_low_rewrite_high():
    """A one-token repair stays far below the cap; a rewrite exceeds it."""
    before = "the quick brown fox jumps over the lazy dog again and again"
    repair = before.replace("fox", "fax")
    rewrite = "zz alpha beta gamma delta epsilon zeta eta theta iota kappa"
    # A single token in a 12-token line moves the difflib ratio ~0.08 —
    # fine at book scale (a 1000-token chunk moves ~0.001 per token).
    assert change_ratio(before, repair) < 0.10
    assert change_ratio(before, rewrite) > LM_CHANGE_MAX_RATIO


def test_cer_basics():
    """CER is zero for identical text and positive for substitutions."""
    assert cer("hello world", "hello world") == 0.0
    assert cer("hello world", "hello werld") > 0.0
    assert cer("", "") == 0.0
    assert cer("", "x") == 1.0


# ── verify_correction ────────────────────────────────────────────────────────

def test_verify_pass_within_cap_and_ratio():
    """A small repair with a non-decreasing word-form ratio verifies."""
    ok, reason = verify_correction(
        "alpha beta gamma delta", "alpha beta gamma deltax",
        {"word_form_ratio": 0.4}, {"word_form_ratio": 0.5})
    assert ok
    assert "change ratio" in reason


def test_verify_rejects_rewrite():
    """Change above the cap rejects — the LM rewrote, not repaired."""
    ok, reason = verify_correction(
        "alpha beta gamma delta epsilon", "zeta eta theta iota kappa lambda mu",
        {"word_form_ratio": 0.4}, {"word_form_ratio": 0.4})
    assert not ok
    assert "exceeds cap" in reason


def test_verify_rejects_ratio_drop():
    """A word-form ratio drop rejects even under the change cap."""
    ok, reason = verify_correction(
        "alpha beta gamma delta", "alpha beta gamma zzzz",
        {"word_form_ratio": 0.5}, {"word_form_ratio": 0.2})
    assert not ok
    assert "dropped" in reason


def test_verify_rejects_empty_output():
    """An empty corrected text rejects outright."""
    ok, reason = verify_correction("alpha beta", "  ", {}, {})
    assert not ok
    assert "empty" in reason


def test_verify_undecidable_ratio_skips_check():
    """None ratios (short text / no vocabulary) skip the non-regression check."""
    ok, _ = verify_correction("alpha beta gamma delta", "alpha beta gamma deltaz",
                              {"word_form_ratio": None}, {"word_form_ratio": None})
    assert ok


def test_verify_rejects_dropped_inline_tags():
    """A dropped inline tag rejects even under the cap and a stable ratio —
    the change ratio cannot see a two-tag loss (the 2026-12-29 validation
    measured 98 -> 96 <i> with the prose fidelity intact)."""
    before = "alpha <i>beta</i> gamma <i>delta</i>"
    after = "alpha <i>beta</i> gamma"
    ok, reason = verify_correction(before, after,
                                   {"word_form_ratio": 0.4}, {"word_form_ratio": 0.4})
    assert not ok
    assert "<i> tags dropped" in reason


def test_verify_rejects_dropped_pipe_rows():
    """A merged or dropped pipe-table row rejects."""
    before = "| a | b |\n| --- | --- |\n| c | d |"
    after = "| a | b |\n| --- | --- |"
    ok, reason = verify_correction(before, after,
                                   {"word_form_ratio": 0.4}, {"word_form_ratio": 0.4})
    assert not ok
    assert "pipe-table rows dropped" in reason


def test_verify_rejects_lost_front_matter():
    """The front matter block must survive the correction."""
    body = "alpha beta gamma delta epsilon zeta eta theta"
    before = "---\ntitle: Book\n---\n\n" + body
    after = "\n\n" + body
    ok, reason = verify_correction(before, after,
                                   {"word_form_ratio": 0.4}, {"word_form_ratio": 0.4})
    assert not ok
    assert "front matter" in reason


# ── correct_markdown / correct_book ──────────────────────────────────────────

def test_correct_markdown_prompt_shape_and_join(monkeypatch):
    """The system prompt precedes each chunk; chunk results rejoin with blank lines."""
    monkeypatch.setattr(lm_correction, "LM_CHUNK_MAX_CHARS", 10)
    prompts: list[str] = []

    def fake_generate(prompt: str) -> str:
        prompts.append(prompt)
        return prompt.split("---\n", 1)[1].upper()

    out = correct_markdown("para one\n\npara two", fake_generate)
    assert len(prompts) == 2
    assert all(lm_correction.CORRECTION_SYSTEM_PROMPT in p for p in prompts)
    assert out == "PARA ONE\n\nPARA TWO"


def test_correct_markdown_failed_chunk_keeps_original(monkeypatch):
    """A raising or empty generation keeps that chunk's original text."""
    monkeypatch.setattr(lm_correction, "LM_CHUNK_MAX_CHARS", 10)
    # No real backoff in tests (roadmap 60 retry sleeps between attempts).
    monkeypatch.setattr(lm_correction.time, "sleep", lambda s: None)

    def flaky(prompt: str) -> str:
        if "para one" in prompt:
            raise RuntimeError("backend down")
        return "REPLACED"

    out = correct_markdown("para one\n\npara two", flaky)
    assert out == "para one\n\nREPLACED"

    def empty_gen(prompt: str) -> str:
        return "   "

    assert correct_markdown("only para", empty_gen) == "only para"


def test_correct_markdown_preserves_front_matter():
    """The front matter block is split off before chunking, the body corrected,
    and the block reattached byte-identical (the validation found the LM
    dropping it — the EPUB build then lost dc:title)."""
    fm = "---\ntitle: Book\nauthor: Someone\n---\n"
    out = correct_markdown(
        fm + "\nalphawayof beta",
        lambda p: p.split("---\n", 1)[1].replace("alphawayof", "alpha way of"))
    assert out.startswith(fm)
    assert "alpha way of beta" in out


def test_correct_markdown_preserves_html_tables():
    """<table> blocks are corrected around, never inside — the block survives
    byte-identical and the surrounding layout whitespace too (the validation
    found the LM reflowing a single-line table; pandoc then emitted an empty
    <table> plus orphaned rows)."""
    table = "<table><tr><td>ROSA COELI.</td><td>1</td></tr></table>"
    text = "introwayof text\n\n" + table + "\n\noutwayof text"

    def gen(prompt: str) -> str:
        return prompt.split("---\n", 1)[1].replace("wayof", " way of ")

    out = correct_markdown(text, gen)
    assert table in out                     # the block survives verbatim
    assert "intro way of  text\n\n" + table in out   # layout preserved
    assert "out way of  text" in out        # the prose around it corrected
    assert "outwayof" not in out


def test_correct_markdown_progress_reports_book_counts(monkeypatch):
    """progress(done, total) fires per chunk with book-level counters —
    front matter and <table> blocks carry no chunks, so the total is the
    true prose count (roadmap 59)."""
    monkeypatch.setattr(lm_correction, "LM_CHUNK_MAX_CHARS", 10)
    fm = "---\ntitle: Book\n---\n"
    table = "<table><tr><td>x</td></tr></table>"
    # Three 10-char paragraphs (each its own chunk at cap 10), one between
    # the front matter and the table, two after it.
    text = fm + "aaaaaaaaaa\n\n" + table + "\n\nbbbbbbbbbb\n\ncccccccccc"
    seen: list[tuple[int, int]] = []
    out = correct_markdown(text, lambda p: p.split("---\n", 1)[1],
                           progress=lambda d, t: seen.append((d, t)))
    assert seen == [(1, 3), (2, 3), (3, 3)]
    assert out.startswith(fm)
    assert table in out                     # protected regions untouched


def test_correct_one_chunk_retries_transient_failure(monkeypatch):
    """A transient backend failure gets one retry after the backoff (roadmap 60
    — Metal OOM under OCR contention); the retried generation's result wins."""
    sleeps: list[float] = []
    monkeypatch.setattr(lm_correction.time, "sleep", lambda s: sleeps.append(s))
    calls = 0

    def flaky(prompt: str) -> str:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("Metal OOM")
        return "repaired chunk"

    out = lm_correction._correct_one_chunk("broken chunk", flaky)
    assert out == "repaired chunk"
    assert calls == 2
    assert sleeps == [lm_correction.LM_CHUNK_RETRY_BACKOFF_SECONDS]


def test_correct_one_chunk_persistent_failure_keeps_original(monkeypatch):
    """Persistent failure falls back to the original text after exactly one
    retry (roadmap 60) — best-effort by design, one bad chunk never loses the
    book."""
    sleeps: list[float] = []
    monkeypatch.setattr(lm_correction.time, "sleep", lambda s: sleeps.append(s))
    calls = 0

    def dead(prompt: str) -> str:
        nonlocal calls
        calls += 1
        raise RuntimeError("backend down")

    out = lm_correction._correct_one_chunk("original chunk", dead)
    assert out == "original chunk"
    assert calls == 2                          # one retry only
    assert sleeps == [lm_correction.LM_CHUNK_RETRY_BACKOFF_SECONDS]


def test_correct_book_verified_and_rejected():
    """End-to-end: unchanged text verifies; a full rewrite rejects."""
    text = _book_text()
    result = correct_book(text, lambda p: p.split("---\n", 1)[1], _VOCAB)
    assert result["verified"]
    assert result["corrected"] == text
    assert result["change_ratio"] == 0.0

    def rewrite(prompt: str) -> str:
        return "zorz blort grint walf fleem" * 20

    bad = correct_book(text, rewrite, _VOCAB)
    assert not bad["verified"]
    assert "exceeds cap" in bad["reason"]


# ── run_lm_correction (the queue consumer) ───────────────────────────────────

def _setup_book(tmp_path, stem, text, *, source_dir=None, preserve=False):
    """Write a flagged book fixture; return (source_pdf, md_path)."""
    src_dir = Path(source_dir) if source_dir else tmp_path / "src"
    src_dir.mkdir(parents=True, exist_ok=True)
    pdf = src_dir / f"{stem}.pdf"
    touch_pdf(pdf)
    md = write_md(tmp_path / "out", stem, text)
    return pdf, md, src_dir


def test_run_lm_correction_corrects_and_rebuilds(tmp_path):
    """A verified queued book: original backed up, corrected md in place, EPUB rebuilt, report written."""
    pdf, md, src_dir = _setup_book(tmp_path, "goodbook", _book_text())
    out = tmp_path / "out"
    (out / ".reprocess.jsonl").write_text(
        json.dumps({"source": str(pdf), "stem": "goodbook",
                    "reason": "book-quality", "word_form_ratio": 0.32}) + "\n",
        encoding="utf-8")
    rebuilds: list[tuple] = []

    def fake_build(md_path, epub_path, strict, pdf_path, out_dir):
        rebuilds.append((md_path, epub_path, strict, pdf_path))
        return True

    summary = run_lm_correction(
        out, lambda p: p.split("---\n", 1)[1], source_dir=src_dir,
        preserve_folders=False, explicit_output=True, strict_epub=True,
        build_epub=fake_build, vocab=_VOCAB, emit=lambda *a: None)
    assert summary["corrected"] == 1
    assert summary["epub_rebuilt"] == 1
    assert (md.parent / "goodbook.lm-original.md").exists()   # original preserved
    assert md.read_text(encoding="utf-8") == _book_text()     # corrected in place
    assert len(rebuilds) == 1
    assert rebuilds[0][1] == out / "goodbook" / "goodbook.epub"
    report = (out / ".lm-correction.jsonl").read_text(encoding="utf-8")
    rec = json.loads(report)
    assert rec["verdict"] == "corrected"
    assert rec["stem"] == "goodbook"


def test_run_lm_correction_pushes_calibre(tmp_path):
    """Roadmap 61: a verified book's rebuilt EPUB is pushed through the
    injected seam and the report records the push."""
    pdf, _, src_dir = _setup_book(tmp_path, "goodbook", _book_text())
    out = tmp_path / "out"
    (out / ".reprocess.jsonl").write_text(
        json.dumps({"source": str(pdf), "stem": "goodbook",
                    "reason": "book-quality"}) + "\n", encoding="utf-8")
    pushed: list[Path] = []

    def fake_push(epub_path):
        pushed.append(Path(epub_path))
        return True

    summary = run_lm_correction(
        out, lambda p: p.split("---\n", 1)[1], source_dir=src_dir,
        preserve_folders=False, explicit_output=True, strict_epub=True,
        build_epub=lambda *a: True, vocab=_VOCAB, emit=lambda *a: None,
        push_calibre=fake_push)
    assert summary["calibre_pushed"] == 1
    assert len(pushed) == 1
    rec = json.loads((out / ".lm-correction.jsonl").read_text(encoding="utf-8"))
    assert rec["calibre_pushed"] is True


def test_run_lm_correction_calibre_push_failure_recorded(tmp_path):
    """A failed push (False) is recorded; the book stays corrected."""
    pdf, _, src_dir = _setup_book(tmp_path, "goodbook", _book_text())
    out = tmp_path / "out"
    (out / ".reprocess.jsonl").write_text(
        json.dumps({"source": str(pdf), "stem": "goodbook",
                    "reason": "book-quality"}) + "\n", encoding="utf-8")
    summary = run_lm_correction(
        out, lambda p: p.split("---\n", 1)[1], source_dir=src_dir,
        preserve_folders=False, explicit_output=True, strict_epub=True,
        build_epub=lambda *a: True, vocab=_VOCAB, emit=lambda *a: None,
        push_calibre=lambda p: False)
    assert summary["calibre_pushed"] == 0 and summary["corrected"] == 1
    rec = json.loads((out / ".lm-correction.jsonl").read_text(encoding="utf-8"))
    assert rec["calibre_pushed"] is False and rec["verdict"] == "corrected"


def test_run_lm_correction_calibre_push_raises_not_fatal(tmp_path):
    """A raising push is recorded and never fails the book (roadmap 61's
    best-effort contract)."""
    pdf, _, src_dir = _setup_book(tmp_path, "goodbook", _book_text())
    out = tmp_path / "out"
    (out / ".reprocess.jsonl").write_text(
        json.dumps({"source": str(pdf), "stem": "goodbook",
                    "reason": "book-quality"}) + "\n", encoding="utf-8")

    def dead_push(epub_path):
        raise RuntimeError("calibredb missing")

    summary = run_lm_correction(
        out, lambda p: p.split("---\n", 1)[1], source_dir=src_dir,
        preserve_folders=False, explicit_output=True, strict_epub=True,
        build_epub=lambda *a: True, vocab=_VOCAB, emit=lambda *a: None,
        push_calibre=dead_push)
    assert summary["calibre_pushed"] == 0 and summary["corrected"] == 1
    rec = json.loads((out / ".lm-correction.jsonl").read_text(encoding="utf-8"))
    assert rec["calibre_pushed"] is False and rec["verdict"] == "corrected"


def test_run_lm_correction_emits_progress_lines(tmp_path):
    """The queue consumer reports per-chunk progress through emit (roadmap 59):
    chunk n/m per book, and the pass-level ETA appears once a book has
    finished — the first book's lines carry no ETA (no honest rate yet)."""
    pdf1, _, src_dir = _setup_book(tmp_path, "bookone", _book_text())
    pdf2, _, _ = _setup_book(tmp_path, "booktwo", _book_text())
    out = tmp_path / "out"
    (out / ".reprocess.jsonl").write_text(
        json.dumps({"source": str(pdf1), "stem": "bookone",
                    "reason": "book-quality"}) + "\n"
        + json.dumps({"source": str(pdf2), "stem": "booktwo",
                      "reason": "book-quality"}) + "\n",
        encoding="utf-8")
    lines: list[str] = []
    summary = run_lm_correction(
        out, lambda p: p.split("---\n", 1)[1], source_dir=src_dir,
        preserve_folders=False, explicit_output=True, strict_epub=True,
        build_epub=lambda *a: True, vocab=_VOCAB,
        emit=lambda *a: lines.extend(str(x) for x in a))
    assert summary["corrected"] == 2
    progress = [ln for ln in lines if "[progress]" in ln]
    assert progress                                     # chunk lines emitted
    assert any("chunk 1/1" in ln for ln in progress)    # book-level counters
    one = [ln for ln in progress if "bookone" in ln]
    two = [ln for ln in progress if "booktwo" in ln]
    assert one and two
    assert all("ETA" not in ln for ln in one)           # first book: no ETA
    assert all("ETA" in ln for ln in two)               # ETA once a book is done


def test_run_lm_correction_rejected_keeps_original(tmp_path):
    """A rejected book keeps its untouched Markdown and records the reject reason."""
    pdf, md, src_dir = _setup_book(tmp_path, "badbook", _book_text())
    out = tmp_path / "out"
    (out / ".reprocess.jsonl").write_text(
        json.dumps({"source": str(pdf), "stem": "badbook", "reason": "book-quality"}) + "\n",
        encoding="utf-8")
    summary = run_lm_correction(
        out, lambda p: "zorz blort grint walf fleem" * 30, source_dir=src_dir,
        preserve_folders=False, explicit_output=True, build_epub=lambda *a: True,
        vocab=_VOCAB, emit=lambda *a: None)
    assert summary["rejected"] == 1
    assert md.read_text(encoding="utf-8") == _book_text()     # untouched
    assert not (md.parent / "badbook.lm-original.md").exists()
    rec = json.loads((out / ".lm-correction.jsonl").read_text(encoding="utf-8"))
    assert rec["verdict"] == "rejected"
    assert "exceeds cap" in rec["reject_reason"]


def test_run_lm_correction_dedupes_by_source(tmp_path):
    """Duplicate queue records correct the book once."""
    pdf, md, src_dir = _setup_book(tmp_path, "dupbook", _book_text())
    out = tmp_path / "out"
    line = json.dumps({"source": str(pdf), "stem": "dupbook", "reason": "book-quality"})
    (out / ".reprocess.jsonl").write_text(line + "\n" + line + "\n", encoding="utf-8")
    summary = run_lm_correction(
        out, lambda p: p.split("---\n", 1)[1], source_dir=src_dir,
        preserve_folders=False, explicit_output=True,
        build_epub=lambda *a: True, vocab=_VOCAB, emit=lambda *a: None)
    assert summary["queued"] == 2
    assert summary["unique"] == 1
    assert summary["corrected"] == 1


def test_run_lm_correction_skips_archaic_book_quality(tmp_path, monkeypatch):
    """An archaic-era book-quality flag is advisory (item 57) — skipped, not corrected."""
    pdf, md, src_dir = _setup_book(tmp_path, "oldbook", _book_text())
    out = tmp_path / "out"
    (out / ".reprocess.jsonl").write_text(
        json.dumps({"source": str(pdf), "stem": "oldbook", "reason": "book-quality"}) + "\n",
        encoding="utf-8")
    monkeypatch.setattr("pdfs_to_epub.metadata.is_archaic_era", lambda p: True)
    summary = run_lm_correction(
        out, lambda p: p, source_dir=src_dir, preserve_folders=False,
        explicit_output=True, build_epub=lambda *a: True, vocab=_VOCAB,
        emit=lambda *a: None)
    assert summary["skipped_archaic"] == 1
    assert summary["corrected"] == 0
    rec = json.loads((out / ".lm-correction.jsonl").read_text(encoding="utf-8"))
    assert rec["verdict"] == "skipped-archaic"


def test_run_lm_correction_agreement_fail_corrected_when_archaic(tmp_path, monkeypatch):
    """Agreement-fail flags are era-independent — an archaic book still corrects."""
    pdf, md, src_dir = _setup_book(tmp_path, "oldscan", _book_text())
    out = tmp_path / "out"
    (out / ".reprocess.jsonl").write_text(
        json.dumps({"source": str(pdf), "stem": "oldscan",
                    "reason": "agreement-fail", "agreement": 0.5}) + "\n",
        encoding="utf-8")
    monkeypatch.setattr("pdfs_to_epub.metadata.is_archaic_era", lambda p: True)
    summary = run_lm_correction(
        out, lambda p: p.split("---\n", 1)[1], source_dir=src_dir,
        preserve_folders=False, explicit_output=True,
        build_epub=lambda *a: True, vocab=_VOCAB, emit=lambda *a: None)
    assert summary["corrected"] == 1


def _write_dated_epub(path: Path, date: str | None) -> Path:
    """Minimal EPUB zip whose OPF carries a dc:date (roadmap 86 fixtures).

    The date rides in the package metadata — the shape a pipeline build
    carries (the curated date injected at front matter) or a third-party
    build carries (its own). ``date=None`` writes no dc:date element; the
    archive holds no container (the sole-.opf OPF fallback locates it).
    """
    meta = f"<dc:date>{date}</dc:date>" if date else ""
    opf = ("<?xml version='1.0' encoding='utf-8'?>\n"
           "<package xmlns='http://www.idpf.org/2007/opf' version='3.0'>"
           f"<metadata xmlns:dc='http://purl.org/dc/elements/1.1/'>{meta}</metadata>"
           "<manifest><item id='c1' href='ch1.xhtml' "
           "media-type='application/xhtml+xml'/></manifest>"
           "<spine><itemref idref='c1'/></spine></package>")
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("mimetype", "application/epub+zip",
                    compress_type=zipfile.ZIP_STORED)
        zf.writestr("content.opf", opf)
        zf.writestr("ch1.xhtml", "<html><body><p>text</p></body></html>")
    return path


def test_run_lm_correction_skips_archaic_repair_triage_epub_date(tmp_path):
    """Roadmap 86: a repair-triage record keyed by an EPUB whose OPF
    carries a pre-1826 date is skipped as archaic — the same verdict and
    counter as the book-quality guard, and the Markdown is untouched."""
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    ep = _write_dated_epub(src_dir / "book.epub", "1776-01-01")
    out = tmp_path / "out"
    md = write_md(out, "book", _book_text())
    (out / ".reprocess.jsonl").write_text(
        json.dumps({"source": str(ep), "stem": "book",
                    "reason": "repair-triage"}) + "\n", encoding="utf-8")
    summary = run_lm_correction(
        out, lambda p: p, source_dir=src_dir, preserve_folders=True,
        explicit_output=False, build_epub=lambda *a: True, vocab=_VOCAB,
        emit=lambda *a: None)
    assert summary["skipped_archaic"] == 1
    assert summary["corrected"] == 0
    rec = json.loads((out / ".lm-correction.jsonl").read_text(encoding="utf-8"))
    assert rec["verdict"] == "skipped-archaic"
    assert rec["flag_reason"] == "repair-triage"
    assert md.read_text(encoding="utf-8") == _book_text()   # untouched


def test_run_lm_correction_repair_triage_epub_modern_date_corrected(tmp_path):
    """A post-1826 EPUB date keeps the standard path — the extended
    guard does not over-skip (roadmap 86 + 57)."""
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    ep = _write_dated_epub(src_dir / "book.epub", "1901-01-01")
    out = tmp_path / "out"
    md = write_md(out, "book", _book_text())
    (out / ".reprocess.jsonl").write_text(
        json.dumps({"source": str(ep), "stem": "book",
                    "reason": "repair-triage"}) + "\n", encoding="utf-8")
    summary = run_lm_correction(
        out, lambda p: p.split("---\n", 1)[1], source_dir=src_dir,
        preserve_folders=True, explicit_output=False,
        build_epub=lambda *a: True, vocab=_VOCAB, emit=lambda *a: None)
    assert summary["corrected"] == 1
    assert summary["skipped_archaic"] == 0
    rec = json.loads((out / ".lm-correction.jsonl").read_text(encoding="utf-8"))
    assert rec["verdict"] == "corrected"
    assert md.read_text(encoding="utf-8") == _book_text()


def test_run_lm_correction_skips_archaic_repair_triage_pdf_sibling_wins(tmp_path):
    """The curated source PDF beside the EPUB wins over the EPUB's own
    OPF date — the original source outranks the build (roadmap 86 + 57:
    the curated OPF is the publication date; a build's front matter
    date is only a proxy)."""
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    touch_pdf(src_dir / "book.pdf")
    write_opf(src_dir, date="1776-01-01")
    _write_dated_epub(src_dir / "book.epub", "1901-01-01")   # modern in the EPUB
    out = tmp_path / "out"
    write_md(out, "book", _book_text())
    (out / ".reprocess.jsonl").write_text(
        json.dumps({"source": str(src_dir / "book.epub"), "stem": "book",
                    "reason": "repair-triage"}) + "\n", encoding="utf-8")
    summary = run_lm_correction(
        out, lambda p: p, source_dir=src_dir, preserve_folders=True,
        explicit_output=False, build_epub=lambda *a: True, vocab=_VOCAB,
        emit=lambda *a: None)
    assert summary["skipped_archaic"] == 1
    assert summary["corrected"] == 0


def test_run_lm_correction_skips_archaic_repair_triage_md_keyed(tmp_path):
    """Roadmap 86: a repair-triage record keyed by the Markdown — the
    era resolves through the layout-inverted source PDF (the curated
    OPF wins, roadmap 57); a pre-1826 book is skipped."""
    pdf, md, src_dir = _setup_book(tmp_path, "oldbook", _book_text())
    write_opf(src_dir, date="1776-01-01")
    out = tmp_path / "out"          # _setup_book writes the Markdown here
    (out / ".reprocess.jsonl").write_text(
        json.dumps({"source": str(md), "stem": "oldbook",
                    "reason": "repair-triage"}) + "\n", encoding="utf-8")
    summary = run_lm_correction(
        out, lambda p: p, source_dir=src_dir, preserve_folders=True,
        explicit_output=True, build_epub=lambda *a: True, vocab=_VOCAB,
        emit=lambda *a: None)
    assert summary["skipped_archaic"] == 1
    assert summary["corrected"] == 0
    rec = json.loads((out / ".lm-correction.jsonl").read_text(encoding="utf-8"))
    assert rec["verdict"] == "skipped-archaic"
    assert md.read_text(encoding="utf-8") == _book_text()   # untouched


def test_run_lm_correction_repair_triage_undecidable_standard_path(tmp_path):
    """No era evidence anywhere — no curated OPF, no parseable PDF
    date, no EPUB — the standard path applies (undecidable is not
    evidence of damage; roadmap 86)."""
    pdf, md, src_dir = _setup_book(tmp_path, "youngbook", _book_text())
    out = tmp_path / "out"
    (out / ".reprocess.jsonl").write_text(
        json.dumps({"source": str(md), "stem": "youngbook",
                    "reason": "repair-triage"}) + "\n", encoding="utf-8")
    summary = run_lm_correction(
        out, lambda p: p.split("---\n", 1)[1], source_dir=src_dir,
        preserve_folders=True, explicit_output=True,
        build_epub=lambda *a: True, vocab=_VOCAB, emit=lambda *a: None)
    assert summary["corrected"] == 1
    assert summary["skipped_archaic"] == 0


def test_run_lm_correction_missing_markdown_skipped(tmp_path):
    """A queued book without Markdown (cleanup/failed run) is skipped, never fatal."""
    pdf, md, src_dir = _setup_book(tmp_path, "gonebook", _book_text())
    md.unlink()
    out = tmp_path / "out"
    (out / ".reprocess.jsonl").write_text(
        json.dumps({"source": str(pdf), "stem": "gonebook", "reason": "book-quality"}) + "\n",
        encoding="utf-8")
    summary = run_lm_correction(
        out, lambda p: p, source_dir=src_dir, preserve_folders=False,
        explicit_output=True, build_epub=lambda *a: True, vocab=_VOCAB,
        emit=lambda *a: None)
    assert summary["skipped_missing"] == 1
    rec = json.loads((out / ".lm-correction.jsonl").read_text(encoding="utf-8"))
    assert rec["verdict"] == "missing-markdown"


def test_run_lm_correction_already_corrected_skipped(tmp_path):
    """A book with an existing original backup is not re-corrected (idempotent re-runs)."""
    pdf, md, src_dir = _setup_book(tmp_path, "donebook", _book_text())
    (md.parent / "donebook.lm-original.md").write_text("original", encoding="utf-8")
    out = tmp_path / "out"
    (out / ".reprocess.jsonl").write_text(
        json.dumps({"source": str(pdf), "stem": "donebook", "reason": "book-quality"}) + "\n",
        encoding="utf-8")
    calls: list[str] = []
    summary = run_lm_correction(
        out, lambda p: calls.append(p) or p, source_dir=src_dir,
        preserve_folders=False, explicit_output=True,
        build_epub=lambda *a: True, vocab=_VOCAB, emit=lambda *a: None)
    assert summary["already_corrected"] == 1
    assert calls == []                      # the LM never ran for it


def test_run_lm_correction_crash_recovery_retries(tmp_path):
    """A backup identical to the Markdown means the previous pass died between
    the backup write and the in-place write — re-correct, never skip forever."""
    pdf, md, src_dir = _setup_book(tmp_path, "crashbook", _book_text())
    out = tmp_path / "out"
    # Simulate the crash state: the backup landed, the in-place write never did.
    (md.parent / "crashbook.lm-original.md").write_text(_book_text(), encoding="utf-8")
    (out / ".reprocess.jsonl").write_text(
        json.dumps({"source": str(pdf), "stem": "crashbook", "reason": "book-quality"}) + "\n",
        encoding="utf-8")
    summary = run_lm_correction(
        out, lambda p: p.split("---\n", 1)[1], source_dir=src_dir,
        preserve_folders=False, explicit_output=True,
        build_epub=lambda *a: True, vocab=_VOCAB, emit=lambda *a: None)
    assert summary["corrected"] == 1
    assert summary["already_corrected"] == 0
    rec = json.loads((out / ".lm-correction.jsonl").read_text(encoding="utf-8"))
    assert rec["verdict"] == "corrected"


def test_run_lm_correction_md_keyed_explicit_layout(tmp_path):
    """Roadmap 80: a repair-triage record keyed by the repaired Markdown
    — the md IS the correction target; the EPUB rebuild follows the
    explicit-output convention (the EPUB beside the Markdown)."""
    out = tmp_path / "out"
    md = write_md(out, "book", _book_text())
    (out / ".reprocess.jsonl").write_text(
        json.dumps({"source": str(md), "stem": "book",
                    "reason": "repair-triage"}) + "\n", encoding="utf-8")
    rebuilds: list[tuple] = []

    def fake_build(md_path, epub_path, strict, pdf_path, out_dir):
        rebuilds.append((md_path, epub_path))
        return True

    summary = run_lm_correction(
        out, lambda p: p.split("---\n", 1)[1], source_dir=tmp_path / "src",
        preserve_folders=True, explicit_output=True, strict_epub=True,
        build_epub=fake_build, vocab=_VOCAB, emit=lambda *a: None)
    assert summary["corrected"] == 1
    assert rebuilds[0][0] == md
    assert rebuilds[0][1] == md.parent / "book.epub"
    assert md.read_text(encoding="utf-8") == _book_text()


def test_run_lm_correction_md_keyed_default_layout(tmp_path):
    """Roadmap 80: a repair-triage record keyed by the repaired Markdown
    in the default layout — the EPUB rebuild target sits beside the
    source PDF (derived by inverting the Markdown layout)."""
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    out = tmp_path / "out"
    md = write_md(out, "book", _book_text())
    (out / ".reprocess.jsonl").write_text(
        json.dumps({"source": str(md), "stem": "book",
                    "reason": "repair-triage"}) + "\n", encoding="utf-8")
    rebuilds: list[tuple] = []

    def fake_build(md_path, epub_path, strict, pdf_path, out_dir):
        rebuilds.append((md_path, epub_path))
        return True

    summary = run_lm_correction(
        out, lambda p: p.split("---\n", 1)[1], source_dir=src_dir,
        preserve_folders=True, explicit_output=False, strict_epub=True,
        build_epub=fake_build, vocab=_VOCAB, emit=lambda *a: None)
    assert summary["corrected"] == 1
    assert rebuilds[0][1] == src_dir / "book.epub"


def test_run_lm_correction_epub_keyed_default_layout(tmp_path):
    """Roadmap 80: a repair-triage record keyed by the repaired EPUB —
    the Markdown resolves through the layout derivation (the EPUB sits
    beside the source PDF) and the rebuild goes in place."""
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    ep = src_dir / "book.epub"
    ep.write_bytes(b"stub")
    out = tmp_path / "out"
    md = write_md(out, "book", _book_text())
    (out / ".reprocess.jsonl").write_text(
        json.dumps({"source": str(ep), "stem": "book",
                    "reason": "repair-triage"}) + "\n", encoding="utf-8")
    rebuilds: list[tuple] = []

    def fake_build(md_path, epub_path, strict, pdf_path, out_dir):
        rebuilds.append((md_path, epub_path))
        return True

    summary = run_lm_correction(
        out, lambda p: p.split("---\n", 1)[1], source_dir=src_dir,
        preserve_folders=True, explicit_output=False, strict_epub=True,
        build_epub=fake_build, vocab=_VOCAB, emit=lambda *a: None)
    assert summary["corrected"] == 1
    assert summary["epub_rebuilt"] == 1
    assert rebuilds[0][0] == md                   # the derived Markdown
    assert rebuilds[0][1] == ep                   # rebuilt in place


def test_run_lm_correction_epub_keyed_explicit_layout(tmp_path):
    """Roadmap 80: a repair-triage record keyed by an EPUB in the
    explicit-output layout (no source PDF under the source dir) — the
    Markdown resolves through the sibling convention and the rebuild
    goes in place."""
    out = tmp_path / "out"
    md = write_md(out, "book", _book_text())
    ep = md.parent / "book.epub"
    ep.write_bytes(b"stub")
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    (out / ".reprocess.jsonl").write_text(
        json.dumps({"source": str(ep), "stem": "book",
                    "reason": "repair-triage"}) + "\n", encoding="utf-8")
    rebuilds: list[tuple] = []

    def fake_build(md_path, epub_path, strict, pdf_path, out_dir):
        rebuilds.append((md_path, epub_path))
        return True

    summary = run_lm_correction(
        out, lambda p: p.split("---\n", 1)[1], source_dir=src_dir,
        preserve_folders=True, explicit_output=True, strict_epub=True,
        build_epub=fake_build, vocab=_VOCAB, emit=lambda *a: None)
    assert summary["corrected"] == 1
    assert rebuilds[0][0] == md                   # the sibling Markdown
    assert rebuilds[0][1] == ep                   # rebuilt in place


def test_run_lm_correction_md_keyed_no_rebuild_target(tmp_path):
    """Roadmap 80: a repair-triage record whose Markdown sits outside
    the output layout — the correction stands, the rebuild is skipped
    (recorded, never fatal)."""
    out = tmp_path / "out"
    out.mkdir()
    md = tmp_path / "loose" / "book.md"
    md.parent.mkdir()
    md.write_text(_book_text())
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    (out / ".reprocess.jsonl").write_text(
        json.dumps({"source": str(md), "stem": "book",
                    "reason": "repair-triage"}) + "\n", encoding="utf-8")
    rebuilds: list[tuple] = []

    def fake_build(md_path, epub_path, strict, pdf_path, out_dir):
        rebuilds.append((md_path, epub_path))
        return True

    summary = run_lm_correction(
        out, lambda p: p.split("---\n", 1)[1], source_dir=src_dir,
        preserve_folders=True, explicit_output=False, strict_epub=True,
        build_epub=fake_build, vocab=_VOCAB, emit=lambda *a: None)
    assert summary["corrected"] == 1
    assert summary["epub_rebuilt"] == 0
    assert rebuilds == []                          # the rebuild was skipped
    assert md.read_text(encoding="utf-8") == _book_text()


def test_run_lm_correction_epub_failure_recorded(tmp_path):
    """A corrected book whose EPUB rebuild fails still records the correction."""
    pdf, md, src_dir = _setup_book(tmp_path, "epubfail", _book_text())
    out = tmp_path / "out"
    (out / ".reprocess.jsonl").write_text(
        json.dumps({"source": str(pdf), "stem": "epubfail", "reason": "book-quality"}) + "\n",
        encoding="utf-8")
    summary = run_lm_correction(
        out, lambda p: p.split("---\n", 1)[1], source_dir=src_dir,
        preserve_folders=False, explicit_output=True,
        build_epub=lambda *a: False, vocab=_VOCAB, emit=lambda *a: None)
    assert summary["corrected"] == 1
    assert summary["epub_rebuilt"] == 0
    rec = json.loads((out / ".lm-correction.jsonl").read_text(encoding="utf-8"))
    assert rec["epub_rebuilt"] is False


def test_run_lm_correction_empty_queue_noop(tmp_path):
    """No queue file (or empty) is a silent no-op with a zeroed summary."""
    out = tmp_path / "out"
    out.mkdir()
    summary = run_lm_correction(
        out, lambda p: p, source_dir=tmp_path / "src", preserve_folders=False,
        explicit_output=True, build_epub=lambda *a: True, vocab=_VOCAB,
        emit=lambda *a: None)
    assert summary["queued"] == 0 and summary["unique"] == 0
    assert not (out / ".lm-correction.jsonl").exists()


def test_run_lm_correction_malformed_lines_skipped(tmp_path):
    """Malformed queue lines are skipped best-effort; good lines still process."""
    pdf, md, src_dir = _setup_book(tmp_path, "mixed", _book_text())
    out = tmp_path / "out"
    good = json.dumps({"source": str(pdf), "stem": "mixed", "reason": "book-quality"})
    (out / ".reprocess.jsonl").write_text("{not json}\n\n" + good + "\n",
                                          encoding="utf-8")
    summary = run_lm_correction(
        out, lambda p: p.split("---\n", 1)[1], source_dir=src_dir,
        preserve_folders=False, explicit_output=True,
        build_epub=lambda *a: True, vocab=_VOCAB, emit=lambda *a: None)
    assert summary["unique"] == 1
    assert summary["corrected"] == 1


# ── MLX adapter (hermetic — fake mlx_lm module) ──────────────────────────────

@pytest.fixture
def fresh_mlx_state():
    """Reset _MLX_STATE before the test and restore it afterwards (B74).

    The adapter short-circuits on the cached model (lm_correction.py:645), so
    a state leaked by one test makes later tests reuse the previous fake
    "model" instead of exercising the load path. Save/restore keeps the
    module-level cache hermetic per test.
    """
    saved = dict(lm_correction._MLX_STATE)
    lm_correction._MLX_STATE["model"] = None
    lm_correction._MLX_STATE["tokenizer"] = None
    yield
    lm_correction._MLX_STATE.clear()
    lm_correction._MLX_STATE.update(saved)


def test_mlx_backend_unavailable_without_package(monkeypatch):
    """Without mlx_lm installed the probe is False and the pass skips (None)."""
    monkeypatch.setitem(__import__("sys").modules, "mlx_lm", None)
    assert mlx_backend_available() is False
    assert make_mlx_generate() is None


def test_mlx_generate_loads_once_and_renders_chat(monkeypatch, fresh_mlx_state):
    """The model loads once per process; the chat template wraps the prompt."""
    import sys
    import types

    calls: list[str] = []

    fake_mlx_lm = types.ModuleType("mlx_lm")

    def fake_load(model_id):
        calls.append("load:" + model_id)
        return ("model", FakeTokenizer())

    def fake_generate(model, tokenizer, prompt, max_tokens=None):
        calls.append(f"generate:{max_tokens}")
        return "corrected text"

    fake_mlx_lm.load = fake_load
    fake_mlx_lm.generate = fake_generate
    monkeypatch.setitem(sys.modules, "mlx_lm", fake_mlx_lm)
    # State reset + restore via the fixture (B74) — no manual mutation left behind.

    assert mlx_backend_available() is True
    assert make_mlx_generate() is mlx_generate
    out = mlx_generate("fix this")
    assert out == "corrected text"
    # Second call: no reload (process-level cache).
    mlx_generate("fix again")
    assert calls.count("load:mlx-community/Qwen3-4B-Instruct-2507-8bit") == 1
    assert sum(1 for c in calls if c.startswith("generate")) == 2
    assert lm_correction._MLX_STATE["model"] == "model"


class FakeTokenizer:
    """Minimal tokenizer stand-in: chat template + no template fallback path."""

    def apply_chat_template(self, messages, tokenize=False, add_generation_prompt=False):
        assert messages[0]["role"] == "system"
        return f"<chat>{messages[0]['content']}</chat>"


def test_mlx_generate_env_override(monkeypatch, fresh_mlx_state):
    """PDFS_EPUB_LM_MODEL overrides the default model id."""
    import sys
    import types

    seen: list[str] = []
    fake_mlx_lm = types.ModuleType("mlx_lm")

    def fake_load(model_id):
        seen.append(model_id)
        return ("m", FakeTokenizer())

    fake_mlx_lm.load = fake_load
    fake_mlx_lm.generate = lambda m, t, p, max_tokens=None: "ok"
    monkeypatch.setitem(sys.modules, "mlx_lm", fake_mlx_lm)
    monkeypatch.setenv("PDFS_EPUB_LM_MODEL", "test/model-4bit")
    # State reset + restore via the fixture (B74).
    mlx_generate("x")
    assert seen == ["test/model-4bit"]


# ── Remote backend (roadmap 67) ──────────────────────────────────────────────

class _FakeHttpResponse:
    """urlopen stand-in: a context-managed response returning fixed bytes."""

    def __init__(self, data: bytes):
        self._data = data

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self) -> bytes:
        return self._data


def _fake_urlopen(captured: dict, content: str = "corrected"):
    """A urlopen replacement that records the request and returns content.

    The remote backend resolves ``urlopen`` from this module's globals at call
    time, so patching ``lm_correction.urlopen`` intercepts the request; the
    captured dict pins the URL, the parsed payload, the headers (lower-cased —
    urllib capitalises header names), and the timeout.
    """

    def fake(request, timeout=None):
        captured["url"] = request.full_url
        captured["body"] = json.loads(request.data.decode())
        captured["headers"] = {k.lower(): v for k, v in request.headers.items()}
        captured["timeout"] = timeout
        return _FakeHttpResponse(json.dumps(
            {"choices": [{"message": {"content": content}}]}).encode())

    return fake


def test_make_lm_generate_selects_remote_under_env(monkeypatch):
    """PDFS_EPUB_LM_BASE_URL selects the remote backend; without it the
    dispatcher falls back to the MLX adapter (roadmap 67)."""
    monkeypatch.setenv("PDFS_EPUB_LM_BASE_URL", "http://host:8001/v1")
    assert make_lm_generate() is remote_generate

    monkeypatch.delenv("PDFS_EPUB_LM_BASE_URL")
    monkeypatch.setattr(lm_correction, "mlx_backend_available", lambda: True)
    assert make_lm_generate() is mlx_generate   # fallback to the MLX adapter


def test_remote_generate_posts_chat_completion(monkeypatch):
    """remote_generate posts the OpenAI chat-completion payload (model from
    PDFS_EPUB_LM_MODEL, system message, max_tokens) and returns the content;
    the per-request timeout is the module constant."""
    captured: dict = {}
    monkeypatch.setenv("PDFS_EPUB_LM_BASE_URL", "http://host:8001/v1")
    monkeypatch.setenv("PDFS_EPUB_LM_MODEL", "remote-model")
    monkeypatch.setattr(lm_correction, "urlopen",
                        _fake_urlopen(captured, "fixed"))

    out = remote_generate("fix this")
    assert out == "fixed"
    assert captured["url"] == "http://host:8001/v1/chat/completions"
    body = captured["body"]
    assert body["model"] == "remote-model"
    assert body["max_tokens"] == lm_correction.LM_MAX_NEW_TOKENS
    assert body["messages"] == [{"role": "system", "content": "fix this"}]
    assert captured["timeout"] == lm_correction.LM_REMOTE_TIMEOUT_SECONDS


def test_remote_generate_auth_header(monkeypatch):
    """PDFS_EPUB_LM_API_KEY adds the Bearer auth header; absent = no header."""
    captured: dict = {}
    monkeypatch.setenv("PDFS_EPUB_LM_BASE_URL", "http://host:8001/v1")
    monkeypatch.setattr(lm_correction, "urlopen", _fake_urlopen(captured))

    monkeypatch.setenv("PDFS_EPUB_LM_API_KEY", "secret")
    remote_generate("x")
    assert captured["headers"]["authorization"] == "Bearer secret"

    monkeypatch.delenv("PDFS_EPUB_LM_API_KEY")
    remote_generate("x")
    assert "authorization" not in captured["headers"]


def test_remote_generate_empty_base_url_raises(monkeypatch):
    """Without PDFS_EPUB_LM_BASE_URL the remote backend raises a clear
    misconfiguration error — the caller's retry keeps the original text."""
    monkeypatch.delenv("PDFS_EPUB_LM_BASE_URL", raising=False)
    with pytest.raises(ValueError):
        remote_generate("fix this")


def test_remote_backend_failure_keeps_original(monkeypatch):
    """The remote backend integrates with the retry budget unchanged: a
    raising backend makes correct_markdown keep every chunk's original text
    (roadmap 60 contract — the backend choice never loses a book)."""
    monkeypatch.setenv("PDFS_EPUB_LM_BASE_URL", "http://host:8001/v1")

    def raising_urlopen(request, timeout=None):
        raise OSError("connection refused")

    monkeypatch.setattr(lm_correction, "urlopen", raising_urlopen)
    monkeypatch.setattr(lm_correction, "LM_CHUNK_MAX_CHARS", 10)
    monkeypatch.setattr(lm_correction.time, "sleep", lambda s: None)

    text = "para one\n\npara two"
    assert correct_markdown(text, remote_generate) == text


# ── Threshold registration ───────────────────────────────────────────────────

def test_thresholds_single_sourced():
    """The four LM constants register in THRESHOLDS referencing the module."""
    from pdfs_to_epub import quality_rules
    reg = quality_rules.THRESHOLDS
    assert reg["lm_change_max_ratio"]["value"] == lm_correction.LM_CHANGE_MAX_RATIO
    assert reg["lm_chunk_max_chars"]["value"] == lm_correction.LM_CHUNK_MAX_CHARS
    assert reg["lm_change_max_ratio"]["owner"] == "lm_correction"
    assert reg["lm_max_new_tokens"]["value"] == lm_correction.LM_MAX_NEW_TOKENS
    assert reg["lm_model_default"]["value"] == lm_correction.LM_MODEL_DEFAULT