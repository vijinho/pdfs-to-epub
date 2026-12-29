"""Hermetic tests for the sampled agreement cross-check (roadmap 46).

No GPU, no real OCR — the Jaccard maths and page sampling are pure functions,
the rule is driven through an injected ``transcribe`` seam, and the worker
integration monkeypatches the rule class. Pins:

- word_jaccard: identical texts 1.0, disjoint 0.0, both letter-less None,
  case/punctuation normalisation (WORD_FORM_RE letter-only forms), partial
  overlap fraction,
- sample_pages: all keys when n <= k, endpoints included, even spread, no
  duplicates, k <= 1 single page,
- AgreementRule: protocol conformance, rescue of an agreeing invisible layer,
  text layers never rescued, demote below the re-OCR bar, PASS/FLAG/FAIL
  aggregate boundaries, per-page score recording, empty pages -> None, every
  transcribe failing -> None, no pdf_path without a seam -> None, the default
  seam routes through consensus.tesseract_transcribe,
- THRESHOLDS registers the agreement constants single-sourced,
- run_surya_single: an invisible layer rescued to text skips OCR and records
  agreement_scores; a demoted layer routes to OCR; a FAIL aggregate joins the
  reprocessing queue with reason "agreement-fail".
"""

import json
from pathlib import Path

import pytest
from helpers import fake_ocr_writing_results, make_pdf, touch_pdf

import pdfs_to_epub.consensus as consensus
import pdfs_to_epub.surya_worker as surya_worker
from pdfs_to_epub.agreement import (
    AGREEMENT_DPI,
    AGREEMENT_REROCR_MAX,
    AGREEMENT_TRUST_MIN,
    AgreementRule,
    sample_pages,
    word_jaccard,
)
from pdfs_to_epub.quality_rules import (
    THRESHOLDS,
    VERDICT_FAIL,
    VERDICT_FLAG,
    VERDICT_PASS,
    Finding,
    QualityRule,
)

# 100 distinct letter-only words (aa..dz) — the unit set for boundary
# arithmetic: sharing 95 gives Jaccard exactly 0.95 (the trust bar), sharing
# 90 exactly 0.90 (the re-OCR bar). Letter-only because WORD_FORM_RE keeps
# only [a-z]+ — digit-bearing tokens would collapse to one form.
_WORDS_100 = [chr(97 + i // 26) + chr(97 + i % 26) for i in range(100)]


@pytest.fixture
def pypdfium2_available():
    """Skip when pypdfium2 is absent (the fast path needs it to probe)."""
    pytest.importorskip("pypdfium2")


def _fake_rule(scores: list, finding: Finding):
    """Build a no-arg AgreementRule stand-in returning fixed scores + finding.

    The worker constructs ``AgreementRule()`` with no arguments, so the test
    injects a closure-built class whose ``check`` fills the payload exactly as
    the real rule would — hermetic, no Tesseract involved.
    """
    class _FakeAgreement:
        name = "agreement"

        def check(self, payload):
            payload["scores"] = list(scores)
            return finding

    return _FakeAgreement


# ── word_jaccard ──────────────────────────────────────────────────────────

def test_word_jaccard_identical_is_one():
    """Identical texts agree fully — distinct-word-set Jaccard 1.0."""
    assert word_jaccard("the quick brown fox", "the quick brown fox") == 1.0


def test_word_jaccard_disjoint_is_zero():
    """No shared words gives 0.0 — the re-OCR side of the scale."""
    assert word_jaccard("alpha beta gamma", "delta epsilon zeta") == 0.0


def test_word_jaccard_both_letterless_is_none():
    """Both sides carry no letters — undecidable, None (caller skips)."""
    assert word_jaccard("", "!!! ??? ...") is None


def test_word_jaccard_normalises_case_and_punctuation():
    """Case and punctuation are normalised away — letter-only word forms."""
    assert word_jaccard("The Fox!", "the fox") == 1.0
    assert word_jaccard("ONE two, THREE", "one two three") == 1.0


def test_word_jaccard_partial_overlap_fraction():
    """Partial overlap is the intersection-over-union fraction."""
    # {one,two,three,four} vs {one,two}: |A∩B|=2, |A∪B|=4 -> 0.5
    assert word_jaccard("one two three four", "one two") == 0.5


# ── sample_pages ──────────────────────────────────────────────────────────

def test_sample_pages_all_keys_when_few():
    """Fewer pages than the budget — every page is sampled."""
    assert sample_pages({1: "a", 5: "b", 9: "c"}, 8) == [1, 5, 9]


def test_sample_pages_spread_includes_endpoints():
    """A large page set is spread evenly and spans first to last page."""
    pages = {p: "x" for p in range(1, 101)}
    sampled = sample_pages(pages, 8)
    assert len(sampled) == 8
    assert sampled == sorted(sampled)          # page order preserved
    assert sampled[0] == 1 and sampled[-1] == 100   # endpoints always sampled
    assert len(set(sampled)) == len(sampled)   # no rounding-collision duplicates


def test_sample_pages_k_one_returns_single_page():
    """A budget of one samples a single (middle) page, not the endpoints."""
    assert sample_pages({1: "a", 2: "b", 3: "c"}, 1) == [2]


# ── AgreementRule (injected transcribe seam) ──────────────────────────────

def test_rule_conforms_to_protocol():
    """The rule satisfies the harness protocol (runtime_checkable)."""
    assert isinstance(AgreementRule(transcribe=lambda p: "x"), QualityRule)


def test_rule_rescues_agreeing_invisible_layer():
    """An invisible layer at the trust bar is rescued (provenance is not
    destiny — item-44 refinement): verdict pass, rescue flag set. Sharing 95
    of 100 distinct words gives exactly 0.95 — the trust boundary."""
    payload = {"pages": {1: " ".join(_WORDS_100[:95])}, "modes": {1: "invisible"},
               "scores": []}
    rule = AgreementRule(transcribe=lambda p: " ".join(_WORDS_100))
    finding = rule.check(payload)
    assert finding is not None
    assert finding.name == "agreement"
    assert finding.verdict == VERDICT_PASS
    assert finding.score == AGREEMENT_TRUST_MIN      # exactly 0.95
    assert payload["scores"][0]["rescue"] is True
    assert payload["scores"][0]["demote"] is False
    assert payload["scores"][0]["mode"] == "invisible"


def test_rule_text_layer_never_rescued():
    """Rescue applies only to invisible layers — a visible text page with the
    same agreement keeps mode "text" and rescue False."""
    payload = {"pages": {1: " ".join(_WORDS_100[:95])}, "modes": {1: "text"},
               "scores": []}
    rule = AgreementRule(transcribe=lambda p: " ".join(_WORDS_100))
    finding = rule.check(payload)
    assert finding.verdict == VERDICT_PASS
    assert payload["scores"][0]["rescue"] is False
    assert payload["scores"][0]["mode"] == "text"


def test_rule_demotes_disagreeing_layer():
    """A layer below the re-OCR bar is demoted; the aggregate fails."""
    payload = {"pages": {1: " ".join(_WORDS_100)}, "modes": {1: "invisible"},
               "scores": []}
    rule = AgreementRule(transcribe=lambda p: "alpha beta gamma delta")
    finding = rule.check(payload)
    assert finding.verdict == VERDICT_FAIL
    assert payload["scores"][0]["demote"] is True
    assert payload["scores"][0]["rescue"] is False


def test_rule_flag_band_between_bars():
    """Jaccard in [0.90, 0.95) flags for review — neither rescued nor demoted.

    Sharing 90 of 100 distinct words gives exactly 0.90: at/above the re-OCR
    bar (no demote), below the trust bar (no rescue) — the FLAG band.
    """
    payload = {"pages": {1: " ".join(_WORDS_100)}, "modes": {1: "text"},
               "scores": []}
    rule = AgreementRule(transcribe=lambda p: " ".join(_WORDS_100[:90]))
    finding = rule.check(payload)
    assert finding.verdict == VERDICT_FLAG
    assert finding.score == AGREEMENT_REROCR_MAX      # exactly 0.9
    assert payload["scores"][0]["demote"] is False    # >= 0.90: no demote
    assert payload["scores"][0]["rescue"] is False    # < 0.95: no rescue


def test_rule_empty_pages_no_finding():
    """An empty page set yields no finding (nothing to sample)."""
    assert AgreementRule(transcribe=lambda p: "x").check(
        {"pages": {}, "scores": []}) is None


def test_rule_all_transcribes_failing_no_finding():
    """Every sampled transcribe failing is undecidable — no scores, no finding."""
    payload = {"pages": {1: "alpha beta"}, "modes": {1: "text"}, "scores": []}
    rule = AgreementRule(transcribe=lambda p: None)
    assert rule.check(payload) is None
    assert payload["scores"] == []


def test_rule_no_pdf_path_without_seam_no_finding():
    """The default seam needs a PDF to render against — no pdf_path, no finding."""
    assert AgreementRule().check({"pages": {1: "alpha beta"}, "scores": []}) is None


def test_rule_default_seam_uses_tesseract_transcribe(tmp_path, monkeypatch):
    """Without an injected seam the rule routes through
    consensus.tesseract_transcribe at the configured DPI (pinned by a stub —
    no real Tesseract needed)."""
    pdf = touch_pdf(tmp_path / "book.pdf")
    seen: list = []

    def _stub(pdf_path, pno, dpi):
        seen.append((Path(pdf_path).name, pno, dpi))
        return " ".join(_WORDS_100[:95])

    monkeypatch.setattr(consensus, "tesseract_transcribe", _stub)
    payload = {"pages": {1: " ".join(_WORDS_100[:95])}, "modes": {1: "invisible"},
               "pdf_path": pdf, "scores": []}
    finding = AgreementRule().check(payload)
    assert finding.verdict == VERDICT_PASS
    assert seen == [("book.pdf", 1, AGREEMENT_DPI)]  # one call, configured DPI


# ── THRESHOLDS single-sourcing ────────────────────────────────────────────

def test_thresholds_register_agreement_constants():
    """The agreement thresholds register in THRESHOLDS referencing the owning
    module's constants — never copied (roadmap 55 registry discipline)."""
    import pdfs_to_epub.agreement as agreement_mod

    assert THRESHOLDS["agreement_trust_min"]["value"] == agreement_mod.AGREEMENT_TRUST_MIN
    assert THRESHOLDS["agreement_rerocr_max"]["value"] == agreement_mod.AGREEMENT_REROCR_MAX
    assert THRESHOLDS["agreement_sample_k"]["value"] == agreement_mod.AGREEMENT_SAMPLE_K
    assert THRESHOLDS["agreement_dpi"]["value"] == agreement_mod.AGREEMENT_DPI


# ── run_surya_single integration ──────────────────────────────────────────

def test_invisible_layer_rescued_to_text_skips_ocr(tmp_path, monkeypatch,
                                                  pypdfium2_available):
    """An invisible OCR overlay whose layer agrees is rescued to text mode:
    OCR is never invoked, the page mode flips to "text", and the agreement
    finding + per-page scores record in quality.json."""
    out = tmp_path / "out"
    pdf = tmp_path / "overlay.pdf"
    pdf.write_bytes(make_pdf([{"text": "The quick brown fox jumps over the lazy "
                                     "dog. " * 8, "invisible": True}]))
    # OCR would fail if invoked — prove the rescue keeps the page as text.
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: None)
    monkeypatch.setattr(
        surya_worker, "AgreementRule",
        _fake_rule([{"page": 1, "jaccard": 0.98, "mode": "invisible",
                     "rescue": True, "demote": False}],
                   Finding(name="agreement", score=0.98, verdict=VERDICT_PASS,
                           detail="rescued")))

    md = surya_worker.run_surya_single(pdf, out, 1, 96, 4)
    assert md is not None
    content = md.read_text(encoding="utf-8")
    assert "quick brown fox" in content          # the rescued layer text ships
    quality = json.loads((md.parent / "quality.json").read_text(encoding="utf-8"))
    assert quality["page_modes"] == [{"page": 1, "mode": "text"}]
    agree_rules = [r for r in quality.get("rules", []) if r["name"] == "agreement"]
    assert agree_rules and agree_rules[0]["verdict"] == "pass"
    assert quality["agreement_scores"][0]["rescue"] is True


def test_demoted_layer_routes_to_ocr(tmp_path, monkeypatch, pypdfium2_available):
    """A layer below the re-OCR bar is demoted to OCR; the page mode flips to
    "ocr", the OCR subprocess runs, and the demote flag records."""
    out = tmp_path / "out"
    pdf = tmp_path / "badlayer.pdf"
    pdf.write_bytes(make_pdf([{"text": " ".join(_WORDS_100)}]))
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: "/fake/surya_ocr")
    seen: list = []
    monkeypatch.setattr(
        surya_worker, "_run_ocr_subprocess",
        fake_ocr_writing_results(out, "badlayer",
                                {"badlayer": [{"page": 1, "blocks": [
                                    {"label": "text", "reading_order": 0,
                                     "confidence": 0.9, "html": "fresh ocr"}]}]},
                                seen=seen))
    monkeypatch.setattr(
        surya_worker, "AgreementRule",
        _fake_rule([{"page": 1, "jaccard": 0.4, "mode": "text",
                     "rescue": False, "demote": True}],
                   Finding(name="agreement", score=0.4, verdict=VERDICT_FAIL,
                           detail="demoted")))

    md = surya_worker.run_surya_single(pdf, out, 1, 96, 4)
    assert md is not None
    content = md.read_text(encoding="utf-8")
    assert "fresh ocr" in content                 # OCR ran on the demoted page
    assert len(seen) == 1 and "--page_range" in seen[0]
    quality = json.loads((md.parent / "quality.json").read_text(encoding="utf-8"))
    assert quality["page_modes"] == [{"page": 1, "mode": "ocr"}]
    assert quality["agreement_scores"][0]["demote"] is True


def test_agreement_fail_queues_reprocessing(tmp_path, monkeypatch,
                                            pypdfium2_available):
    """A FAIL aggregate joins the run's reprocessing queue with reason
    "agreement-fail" and the measured agreement score (item 48 consumes it)."""
    out = tmp_path / "out"
    pdf = tmp_path / "failbook.pdf"
    pdf.write_bytes(make_pdf([{"text": " ".join(_WORDS_100)}]))
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: "/fake/surya_ocr")
    monkeypatch.setattr(
        surya_worker, "_run_ocr_subprocess",
        fake_ocr_writing_results(out, "failbook",
                                {"failbook": [{"page": 1, "blocks": [
                                    {"label": "text", "reading_order": 0,
                                     "confidence": 0.9, "html": "re ocr"}]}]}))
    monkeypatch.setattr(
        surya_worker, "AgreementRule",
        _fake_rule([{"page": 1, "jaccard": 0.5, "mode": "text",
                     "rescue": False, "demote": True}],
                   Finding(name="agreement", score=0.5, verdict=VERDICT_FAIL,
                           detail="re-ocr the book")))

    md = surya_worker.run_surya_single(pdf, out, 1, 96, 4)
    assert md is not None
    queue = [json.loads(line) for line in
             (out / ".reprocess.jsonl").read_text(encoding="utf-8").splitlines()]
    assert any(r["reason"] == "agreement-fail" and r["agreement"] == 0.5
               for r in queue)