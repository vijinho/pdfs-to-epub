"""Hermetic tests for the text-layer quality gate (roadmap 45).

No GPU, no real OCR — the metrics and verdict gates are pure functions, and
the worker integration builds a hand-written PDF (make_pdf) with the OCR
subprocess monkeypatched. Pins:

- page_metrics: U+FFFD ratio, dictionary hit rate (decidable / too few words /
  no vocabulary), short/long token shares, alphabetic ratio,
- verdict_for: garbled (U+FFFD > 10%) and lexical implausibility (dict < 0.6)
  demote; suspect U+FFFD and artifact/density thresholds flag; clean passes,
- TextLayerRule: protocol conformance, per-page score recording, book-level
  Finding shape (pass fraction, worst verdict, detail), empty pages → None,
- load_vocabulary: bundled file loads; missing file → None,
- run_surya_single: a damaged layer demotes to OCR and records in
  quality.json ("rules" + "text_scores"); a clean layer passes and skips OCR.
"""

import json

import pytest
from helpers import fake_ocr_writing_results, make_pdf, write_opf

import pdfs_to_epub.surya_worker as surya_worker
from pdfs_to_epub.quality_rules import (
    VERDICT_FAIL,
    VERDICT_FLAG,
    VERDICT_PASS,
    QualityRule,
)
from pdfs_to_epub.text_quality import (
    TextLayerRule,
    load_vocabulary,
    page_metrics,
    verdict_for,
)

# A small injected vocabulary — deterministic unit tests never depend on the
# bundled file's exact contents.
_V = frozenset({"the", "quick", "brown", "fox", "over", "lazy", "dog",
                "word", "text", "page"})

# A clean page: every metric inside its threshold (dict hits via _V).
_CLEAN = (" ".join(["the"] * 25))          # 25 decidable words, all hits
_DAMAGED = " ".join(["xqzwr", "vtrpl", "bkmzd", "qsfnj", "hdlwv", "zmkpq",
                     "wrtyu", "plkjh", "bnvcd", "mfghj", "qwrtv", "sldfk",
                     "ghjkl", "poiuy", "lkjhg", "fghjk", "ertyu", "dfghj",
                     "sdfgh", "ghjkl", "poiuz", "lkjhg", "ertyui", "dfghjk",
                     "sdfghj", "ghjkll", "poiuyt", "lkjhgg", "ertyuui", "dfghjkl",
                     "sdfghjj", "ghjkllo", "poiuytr", "lkjhggt", "ertyuuii",
                     "dfghjklk", "sdfghjjl", "ghjkllpo", "poiuytrq", "lkjhggtu"])
# 40 non-words x 5 chars + 39 spaces = 239 chars — clears MIN_CHARS_PER_PAGE
# so the page passes the char gate, then fails the dictionary gate (0 hits).


@pytest.fixture
def pypdfium2_available():
    """Skip when pypdfium2 is absent (the fast path needs it to probe)."""
    pytest.importorskip("pypdfium2")


def _metrics(**over):
    """Clean metrics with overrides — keeps verdict tests focused."""
    base = {"fffd_ratio": 0.0, "dict_hit_rate": 1.0, "short_token_share": 0.0,
            "long_token_share": 0.0, "alpha_ratio": 0.9}
    base.update(over)
    return base


# ── page_metrics ──────────────────────────────────────────────────────────

def test_page_metrics_fffd_ratio():
    """U+FFFD count over total characters is the encoding-damage ratio."""
    m = page_metrics("a\ufffdb", None)
    assert m["fffd_ratio"] == 0.3333


def test_page_metrics_dict_hit_rate():
    """Dictionary hit rate counts 4+ char words against the vocabulary."""
    text = " ".join(["the", "quick", "brown", "fox", "over", "lazy", "dog",
                     "word", "text", "page"] * 2)          # "the", "fox", "dog"
    text += " " + " ".join(["xqzwr"] * 10)                  # are 3 chars ->
    m = page_metrics(text, _V)                              # excluded; 14/24
    assert m["dict_hit_rate"] == 0.5833


def test_page_metrics_dict_undecidable_short_page():
    """Fewer than MIN_DICT_WORDS 4+ char words → dict metric is None."""
    m = page_metrics("the quick brown fox over", _V)
    assert m["dict_hit_rate"] is None


def test_page_metrics_dict_none_without_vocabulary():
    """No vocabulary → dict metric is None even with many words."""
    m = page_metrics(" ".join(["the"] * 25), None)
    assert m["dict_hit_rate"] is None


def test_page_metrics_token_shares_and_density():
    """Short/long token shares and the alphabetic ratio are measured."""
    m = page_metrics("a b of to " + "x" * 25 + " 1234 !!!!", None)
    # words: ["a", "b", "of", "to", "xxx…(25)", "1234", "!!!!"] = 7 tokens;
    # short (<=2): a, b, of, to = 4 -> 4/7 = 0.5714; long (>=20): 1 -> 0.1429
    assert m["short_token_share"] == 0.5714
    assert m["long_token_share"] == 0.1429
    # alpha: a,b,o,f,t,o (6) + 25 x's = 31 of 45 chars
    assert m["alpha_ratio"] == round(31 / 45, 4)


# ── verdict_for ───────────────────────────────────────────────────────────

def test_verdict_garbled_demotes():
    """U+FFFD above the garbled threshold fails the page (demote)."""
    assert verdict_for(_metrics(fffd_ratio=0.15)) == (VERDICT_FAIL, True)


def test_verdict_dict_low_demotes():
    """Lexical implausibility on a decidable page fails the page (demote)."""
    assert verdict_for(_metrics(dict_hit_rate=0.3)) == (VERDICT_FAIL, True)


def test_verdict_dict_undecidable_no_demote():
    """None dict rate (undecidable) never fires the dictionary gate."""
    assert verdict_for(_metrics(dict_hit_rate=None)) == (VERDICT_PASS, False)


def test_verdict_suspect_fffd_flags_only():
    """U+FFFD between suspect and garbled flags the page, no demotion."""
    assert verdict_for(_metrics(fffd_ratio=0.05)) == (VERDICT_FLAG, False)


def test_verdict_artifact_shares_flag():
    """Short/long token shares above their caps flag the page."""
    assert verdict_for(_metrics(short_token_share=0.6)) == (VERDICT_FLAG, False)
    assert verdict_for(_metrics(long_token_share=0.2)) == (VERDICT_FLAG, False)


def test_verdict_low_density_flags():
    """Alphabetic ratio below the floor flags the page (tables/indexes)."""
    assert verdict_for(_metrics(alpha_ratio=0.5)) == (VERDICT_FLAG, False)


def test_verdict_clean_passes():
    """A clean page passes with no demotion."""
    assert verdict_for(_metrics()) == (VERDICT_PASS, False)


def test_verdict_archaic_skips_dict_demote():
    """Roadmap 57: an archaic book's low dictionary hit does not demote — the
    encoding-damage gate (era-independent) still does."""
    assert verdict_for(_metrics(dict_hit_rate=0.0), archaic=True) == (VERDICT_PASS, False)
    assert verdict_for(_metrics(dict_hit_rate=0.0)) == (VERDICT_FAIL, True)  # contrast


def test_verdict_archaic_fffd_still_demotes():
    """The U+FFFD garbling gate is era-independent — it still demotes."""
    assert verdict_for(_metrics(fffd_ratio=0.2), archaic=True) == (VERDICT_FAIL, True)


# ── TextLayerRule ─────────────────────────────────────────────────────────

def test_rule_conforms_to_protocol():
    """The rule satisfies the harness protocol (runtime_checkable)."""
    assert isinstance(TextLayerRule(vocab=_V), QualityRule)


def test_rule_scores_pages_and_records():
    """check() fills payload["scores"] per page and returns a book Finding."""
    good = " ".join(["word"] * 25)          # 25 decidable 4+ char words, all hits
    payload = {"pages": {1: good, 2: _DAMAGED}, "scores": []}
    finding = TextLayerRule(vocab=_V).check(payload)
    assert finding is not None
    scores = payload["scores"]
    assert [s["page"] for s in scores] == [1, 2]
    assert scores[0]["verdict"] == VERDICT_PASS and not scores[0]["demote"]
    assert scores[1]["verdict"] == VERDICT_FAIL and scores[1]["demote"]
    # Book-level finding: pass fraction, worst verdict, detail mentions pages.
    assert finding.name == "text-layer"
    assert finding.score == 0.5
    assert finding.verdict == VERDICT_FAIL
    assert "demoted pages: [2]" in finding.detail


def test_rule_empty_pages_no_finding():
    """An empty page set yields no finding (nothing to score)."""
    assert TextLayerRule(vocab=_V).check({"pages": {}, "scores": []}) is None


def test_rule_archaic_payload_skips_dict_demote():
    """Roadmap 57: an archaic payload does not demote a low-dictionary page;
    the non-archaic contrast does (the era flag flows through the payload)."""
    archaic_payload = {"pages": {1: _DAMAGED}, "scores": [], "archaic": True}
    TextLayerRule(vocab=_V).check(archaic_payload)
    assert archaic_payload["scores"][0]["demote"] is False
    assert archaic_payload["scores"][0]["archaic"] is True
    plain_payload = {"pages": {1: _DAMAGED}, "scores": [], "archaic": False}
    TextLayerRule(vocab=_V).check(plain_payload)
    assert plain_payload["scores"][0]["demote"] is True


# ── load_vocabulary ───────────────────────────────────────────────────────

def test_bundled_vocabulary_loads():
    """The bundled frequency list loads as a lowercase frozenset."""
    vocab = load_vocabulary()
    assert vocab is not None
    assert len(vocab) > 1000
    assert "the" in vocab
    assert all(w == w.lower() for w in vocab)


def test_missing_vocabulary_file_returns_none(tmp_path):
    """A missing vocabulary file degrades to None — no dictionary gate."""
    assert load_vocabulary(tmp_path / "nope.txt") is None


# ── run_surya_single integration ──────────────────────────────────────────

def test_damaged_layer_demoted_to_ocr(tmp_path, monkeypatch, pypdfium2_available):
    """A text layer that passes the char gate but fails the dictionary check
    is demoted to OCR; quality.json records the finding and the scores."""
    out = tmp_path / "out"
    pdf = tmp_path / "damaged.pdf"
    pdf.write_bytes(make_pdf([{"text": _DAMAGED}]))
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: "/fake/surya_ocr")
    seen: list = []
    monkeypatch.setattr(surya_worker, "_run_ocr_subprocess",
                        fake_ocr_writing_results(out, "damaged",
                                                {"damaged": [{"page": 1, "blocks": [
                                                    {"label": "text", "reading_order": 0,
                                                     "confidence": 0.9,
                                                     "html": "re-ocr'd text"}]}]},
                                                seen=seen))

    md = surya_worker.run_surya_single(pdf, out, 1, 96, 4)
    assert md is not None
    content = md.read_text(encoding="utf-8")
    assert "re-ocr'd text" in content              # OCR ran on the damaged page
    assert "xqzwr" not in content                  # the damaged layer was not trusted
    assert "--page_range" in seen[0]               # OCR was routed to the page
    quality = json.loads((md.parent / "quality.json").read_text(encoding="utf-8"))
    assert quality["page_modes"] == [{"page": 1, "mode": "ocr"}]
    assert quality["rules"][0]["name"] == "text-layer"
    assert quality["rules"][0]["verdict"] == "fail"
    assert quality["text_scores"][0]["page"] == 1
    assert quality["text_scores"][0]["demote"] is True
    assert quality["text_scores"][0]["dict_hit_rate"] == 0.0


def test_clean_layer_passes_and_skips_ocr(tmp_path, monkeypatch, pypdfium2_available):
    """A clean text layer passes the gate; OCR is never invoked and the
    finding records a pass."""
    out = tmp_path / "out"
    pdf = tmp_path / "clean.pdf"
    pdf.write_bytes(make_pdf([{"text": "The quick brown fox jumps over the lazy dog. " * 8}]))
    # OCR would fail if invoked — prove the gate keeps the page as text.
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: None)

    md = surya_worker.run_surya_single(pdf, out, 1, 96, 4)
    assert md is not None
    content = md.read_text(encoding="utf-8")
    assert content.count("quick brown fox") == 8
    quality = json.loads((md.parent / "quality.json").read_text(encoding="utf-8"))
    assert quality["page_modes"] == [{"page": 1, "mode": "text"}]
    assert quality["rules"][0]["name"] == "text-layer"
    assert quality["rules"][0]["verdict"] == "pass"
    assert quality["rules"][0]["score"] == 1.0
    assert quality["text_scores"][0]["verdict"] == "pass"
    assert quality["text_scores"][0]["demote"] is False


def test_archaic_book_dict_gate_bypassed(tmp_path, monkeypatch, pypdfium2_available):
    """Roadmap 57: an archaic book (pre-1826 curated OPF date) with a
    low-dictionary text layer is NOT demoted to OCR — the dictionary gate is
    bypassed for the era (the non-archaic contrast demotes above)."""
    out = tmp_path / "out"
    pdf = tmp_path / "archaic.pdf"
    pdf.write_bytes(make_pdf([{"text": _DAMAGED}]))
    write_opf(tmp_path, date="1776-01-01")          # curated publication date
    # OCR would fail if invoked — prove the era bypass keeps the page as text.
    monkeypatch.setattr(surya_worker, "surya_ocr_path", lambda: None)

    # Isolate the era bypass from the agreement gate (item 46): the synthetic
    # single-line PDF overflows the page, so the agreement check would otherwise
    # demote it on its own.
    class _NoAgreement:
        name = "agreement"

        def check(self, payload):
            payload["scores"] = []
            return None

    monkeypatch.setattr(surya_worker, "AgreementRule", _NoAgreement)

    md = surya_worker.run_surya_single(pdf, out, 1, 96, 4)
    assert md is not None
    content = md.read_text(encoding="utf-8")
    assert "xqzwr" in content                        # the layer text ships
    quality = json.loads((md.parent / "quality.json").read_text(encoding="utf-8"))
    assert quality["page_modes"] == [{"page": 1, "mode": "text"}]   # not demoted
    assert quality["text_scores"][0]["archaic"] is True
    assert quality["text_scores"][0]["demote"] is False