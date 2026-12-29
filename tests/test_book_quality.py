"""Hermetic tests for the book-level quality gate (roadmap 47).

No GPU, no real OCR — the metrics are pure functions, and the worker
integration builds a hand-written PDF (make_pdf) with the OCR subprocess
monkeypatched. Pins:

- book_metrics: case/punctuation/digit normalisation, distinct-form counting,
  the undecidable guard (MIN_BOOK_FORMS), artifact fields single-sourced from
  text_quality.page_metrics,
- BookQualityRule: protocol conformance, pass at/above BOOK_FORM_RATIO_MIN,
  flag below it, undecidable inputs (empty text, no vocabulary, few forms)
  yield None, finding shape (score = ratio, detail contents),
- append_reprocess_queue: JSON-lines record + failure not fatal,
- run_surya_single: a low-quality OCR'd book flags and joins the queue; a
  clean book passes with no queue file.
"""

import itertools
import json
import logging
import re
from pathlib import Path

import pytest
from helpers import fake_ocr_writing_results, make_pdf, write_opf

import pdfs_to_epub.book_quality as book_quality
import pdfs_to_epub.surya_worker as surya_worker
import pdfs_to_epub.text_quality as text_quality
from pdfs_to_epub.book_quality import (
    BOOK_FORM_RATIO_MIN,
    BookQualityRule,
    append_reprocess_queue,
    book_metrics,
)
from pdfs_to_epub.quality_rules import (
    VERDICT_FLAG,
    VERDICT_PASS,
    QualityRule,
)

# 100 distinct pure-letter word forms (64 three-letter + 36 four-letter over
# abcd) — deterministic fixtures independent of the bundled vocabulary.
_FORMS = ["".join(p) for p in itertools.product("abcd", repeat=3)] + \
         ["".join(p) for p in itertools.product("abcd", repeat=4)][:36]
assert len(set(_FORMS)) == 100

# 70 distinct fragments for the low-quality OCR fixture.
_FRAGMENTS = ["".join(p) for p in itertools.product("vwxyz", repeat=3)][:70]

# 50 and 150 real bundled-vocabulary words (4+ chars) for the fixtures.
_VOCAB_FILE = Path(text_quality.__file__).parent / "data" / "english_10k.txt"
_REAL_WORDS = [w for w in _VOCAB_FILE.read_text(encoding="utf-8").split()
               if re.fullmatch(r"[a-z]{4,}", w)]
_REAL_50 = _REAL_WORDS[:50]
_REAL_150 = _REAL_WORDS[:150]


@pytest.fixture
def pypdfium2_available():
    """Skip when pypdfium2 is absent (the fast path needs it to probe)."""
    pytest.importorskip("pypdfium2")


# ── book_metrics ──────────────────────────────────────────────────────────

def test_book_metrics_normalises_forms():
    """Case/punctuation/digits normalise away; distinct forms are counted."""
    text = "Alpha alpha — ALPHA! 123 bravo; Charlie."
    m = book_metrics(text, frozenset({"alpha", "bravo", "delta"}))
    # Forms: alpha (case variants collapse), bravo, charlie — "123" dropped.
    assert m["distinct_forms"] == 3
    assert m["word_form_ratio"] is None        # < MIN_BOOK_FORMS: undecidable


def test_book_metrics_ratio_decidable():
    """With enough distinct forms the ratio is the vocab-hit fraction."""
    m = book_metrics(" ".join(_FORMS), frozenset(_FORMS[:50]))
    assert m["distinct_forms"] == 100
    assert m["word_form_ratio"] == 0.5


def test_book_metrics_undecidable_below_min_forms():
    """Fewer than MIN_BOOK_FORMS distinct forms → ratio None."""
    m = book_metrics(" ".join(_FORMS[:50]), frozenset(_FORMS[:50]))
    assert m["word_form_ratio"] is None


def test_book_metrics_artifacts_single_sourced():
    """Artifact fields equal item 45's page metrics over the same text."""
    text = " ".join(_FORMS)
    vocab = frozenset(_FORMS[:50])
    bm = book_metrics(text, vocab)
    pm = text_quality.page_metrics(text, vocab)
    assert bm["short_token_share"] == pm["short_token_share"]
    assert bm["long_token_share"] == pm["long_token_share"]
    assert bm["alpha_ratio"] == pm["alpha_ratio"]


# ── BookQualityRule ───────────────────────────────────────────────────────

def test_rule_conforms_to_protocol():
    """The rule satisfies the harness protocol (runtime_checkable)."""
    assert isinstance(BookQualityRule(vocab=frozenset(_FORMS)), QualityRule)


def test_rule_passes_at_or_above_threshold():
    """A ratio at the threshold passes; metrics are recorded on the payload."""
    payload = {"text": " ".join(_FORMS)}
    f = BookQualityRule(vocab=frozenset(_FORMS[:50])).check(payload)
    assert f is not None
    assert f.name == "book-quality"
    assert f.verdict == VERDICT_PASS
    assert f.score == 0.5
    assert payload["metrics"]["word_form_ratio"] == 0.5


def test_rule_flags_below_threshold():
    """A ratio below the threshold flags the book for reprocessing."""
    f = BookQualityRule(vocab=frozenset(_FORMS[:49])).check({"text": " ".join(_FORMS)})
    assert f is not None
    assert f.verdict == VERDICT_FLAG
    assert f.score == 0.49


def test_rule_archaic_does_not_flag():
    """Roadmap 57: an archaic book's low word-form ratio records but does not
    flag — the ratio stays advisory (the non-archaic contrast flags)."""
    text = " ".join(_FORMS)
    archaic = BookQualityRule(vocab=frozenset(_FORMS[:49])).check(
        {"text": text, "archaic": True})
    assert archaic.verdict == VERDICT_PASS        # archaic -> advisory, no flag
    assert archaic.score == 0.49                   # the ratio still records
    assert "archaic era" in archaic.detail
    plain = BookQualityRule(vocab=frozenset(_FORMS[:49])).check({"text": text})
    assert plain.verdict == VERDICT_FLAG           # contrast


def test_rule_detail_reports_counts_and_threshold():
    """The finding detail carries the form count, ratio, and threshold."""
    f = BookQualityRule(vocab=frozenset(_FORMS[:50])).check({"text": " ".join(_FORMS)})
    assert "100 distinct word forms" in f.detail
    assert "0.5 in the reference vocabulary" in f.detail
    assert f"min {BOOK_FORM_RATIO_MIN}" in f.detail


def test_rule_undecidable_empty_text():
    """Empty/blank text yields no finding."""
    assert BookQualityRule(vocab=frozenset(_FORMS)).check({"text": "   "}) is None


def test_rule_undecidable_few_forms():
    """Fewer than MIN_BOOK_FORMS distinct forms yields no finding."""
    f = BookQualityRule(vocab=frozenset(_FORMS[:50])).check({"text": " ".join(_FORMS[:50])})
    assert f is None


def test_rule_undecidable_no_vocabulary(monkeypatch):
    """No reference vocabulary (bundled file unreadable) yields no finding."""
    monkeypatch.setattr(book_quality, "load_vocabulary", lambda: None)
    assert BookQualityRule().check({"text": " ".join(_FORMS)}) is None


# ── append_reprocess_queue ────────────────────────────────────────────────

def test_append_reprocess_queue_writes_jsonl(tmp_path):
    """One flagged book appends one JSON line with source/stem/score."""
    append_reprocess_queue(tmp_path, tmp_path / "book.pdf",
                           {"word_form_ratio": 0.42, "distinct_forms": 120})
    line = json.loads((tmp_path / ".reprocess.jsonl").read_text(encoding="utf-8"))
    assert line["stem"] == "book"
    assert line["source"].endswith("book.pdf")
    assert line["word_form_ratio"] == 0.42
    assert line["distinct_forms"] == 120


def test_append_reprocess_queue_failure_not_fatal(tmp_path, caplog):
    """An unwritable queue directory is logged, never raised."""
    # The docstring's contract has two halves — pin both: the call does not
    # raise (any exception fails the test) AND the failure is logged, not
    # swallowed silently.
    caplog.set_level(logging.WARNING, logger="pdfs_to_epub.book_quality")
    append_reprocess_queue(tmp_path / "missing", tmp_path / "b.pdf",
                           {"word_form_ratio": 0.4, "distinct_forms": 100})
    assert any("queue append failed" in r.getMessage() for r in caplog.records)


# ── run_surya_single integration ──────────────────────────────────────────

def test_book_gate_flags_low_quality_ocr_output(tmp_path, monkeypatch, pypdfium2_available):
    """An OCR'd book below the form-ratio threshold flags and queues."""
    out = tmp_path / "out"
    pdf = tmp_path / "lowq.pdf"
    pdf.write_bytes(make_pdf([{"text": None, "image": True}]))
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: "/fake/surya_ocr")
    # 50 real words + 70 fragments -> 120 distinct forms, ratio ~0.42 < 0.5.
    text = " ".join(_REAL_50 + _FRAGMENTS)
    monkeypatch.setattr(surya_worker, "_run_ocr_subprocess",
                        fake_ocr_writing_results(out, "lowq",
                                                {"lowq": [{"page": 1, "blocks": [
                                                    {"label": "text", "reading_order": 0,
                                                     "confidence": 0.9, "html": text}]}]}))

    md = surya_worker.run_surya_single(pdf, out, 1, 96, 4)
    assert md is not None
    quality = json.loads((md.parent / "quality.json").read_text(encoding="utf-8"))
    assert any(r["name"] == "book-quality" and r["verdict"] == "flag"
               for r in quality["rules"])
    queue = [json.loads(line) for line in (out / ".reprocess.jsonl").read_text(encoding="utf-8")
             .splitlines()]
    assert queue[0]["stem"] == "lowq"
    assert queue[0]["word_form_ratio"] < BOOK_FORM_RATIO_MIN


def test_archaic_book_quality_gate_not_flagged(tmp_path, monkeypatch, pypdfium2_available):
    """Roadmap 57: an archaic book (pre-1826 curated OPF date) with a low
    word-form ratio does not flag or join the reprocessing queue — the ratio is
    advisory for the era (the non-archaic contrast flags above)."""
    out = tmp_path / "out"
    pdf = tmp_path / "archaic.pdf"
    pdf.write_bytes(make_pdf([{"text": None, "image": True}]))
    write_opf(tmp_path, date="1776-01-01")          # curated publication date
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: "/fake/surya_ocr")
    # 50 real words + 70 fragments -> ratio ~0.42 < 0.5 (would flag if not archaic).
    text = " ".join(_REAL_50 + _FRAGMENTS)
    monkeypatch.setattr(surya_worker, "_run_ocr_subprocess",
                        fake_ocr_writing_results(out, "archaic",
                                                {"archaic": [{"page": 1, "blocks": [
                                                    {"label": "text", "reading_order": 0,
                                                     "confidence": 0.9, "html": text}]}]}))

    md = surya_worker.run_surya_single(pdf, out, 1, 96, 4)
    assert md is not None
    quality = json.loads((md.parent / "quality.json").read_text(encoding="utf-8"))
    bq = [r for r in quality["rules"] if r["name"] == "book-quality"]
    assert bq and bq[0]["verdict"] == "pass"        # archaic -> advisory, no flag
    assert "archaic era" in bq[0]["detail"]
    assert bq[0]["score"] < BOOK_FORM_RATIO_MIN     # the ratio still records low
    # no reprocessing queue entry for this book (the gate did not flag it)
    queue_path = out / ".reprocess.jsonl"
    # B64: assert the absence unconditionally — the old `if queue_path.exists():`
    # guard skipped the assertion entirely when the queue was absent (the
    # expected state), so the test ran zero assertions in that case.
    queue = ([json.loads(line) for line in queue_path.read_text(encoding="utf-8").splitlines()]
             if queue_path.exists() else [])
    assert not any(r["stem"] == "archaic" for r in queue)


def test_book_gate_passes_clean_output(tmp_path, monkeypatch, pypdfium2_available):
    """A clean text-layer book passes the gate and never joins the queue."""
    out = tmp_path / "out"
    pdf = tmp_path / "clean.pdf"
    words = " ".join(_REAL_150)
    pdf.write_bytes(make_pdf([{"text": words + " " + words}]))
    # OCR would fail if invoked — the text layer carries the book.
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: None)
    # Isolate the book gate from the agreement cross-check (item 46): the
    # synthetic single-line PDF overflows the page, so Tesseract reads only a
    # fraction of the layer and the agreement check would demote it. This test
    # is about the book gate, not the agreement gate (covered in test_agreement).
    class _NoAgreement:
        name = "agreement"

        def check(self, payload):
            payload["scores"] = []
            return None

    monkeypatch.setattr(surya_worker, "AgreementRule", _NoAgreement)

    md = surya_worker.run_surya_single(pdf, out, 1, 96, 4)
    assert md is not None
    quality = json.loads((md.parent / "quality.json").read_text(encoding="utf-8"))
    assert any(r["name"] == "book-quality" and r["verdict"] == "pass"
               for r in quality["rules"])
    assert not (out / ".reprocess.jsonl").exists()