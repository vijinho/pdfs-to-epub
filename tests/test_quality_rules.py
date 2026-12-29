"""Hermetic tests for the quality-rules harness (roadmap 55).

No OCR, no GPU — the harness is pure shape/protocol/evaluation logic.
The threshold-registry test pins that registered values reference the
owning modules' constants (single-sourced, never copied).
"""

from typing import Any

from pdfs_to_epub import lm_correction, metadata, structure, textlayer
from pdfs_to_epub.quality_rules import (
    THRESHOLDS,
    VERDICT_FAIL,
    VERDICT_FLAG,
    VERDICT_PASS,
    Finding,
    QualityRule,
    evaluate,
    merge_findings,
)


class _FixedRule:
    """A rule returning a canned Finding — conforms to the protocol."""

    name = "fixed"

    def __init__(self, finding: Finding | None):
        """Store the finding to return."""
        self._finding = finding

    def check(self, payload: Any) -> Finding | None:
        """Return the canned finding (None when configured to)."""
        return self._finding


class _RaisingRule:
    """A rule that always raises — the evaluator must skip it."""

    name = "raiser"

    def check(self, payload: Any) -> Finding | None:
        """Raise unconditionally."""
        raise ValueError("boom")


class _NotARule:
    """Missing both `name` and `check` — fails the protocol check."""


def test_finding_shape():
    """Finding carries name/score/verdict/detail and serialises via asdict."""
    f = Finding(name="demo", score=0.9, verdict=VERDICT_PASS, detail="ok")
    assert f.name == "demo" and f.score == 0.9
    assert f.verdict == "pass" and f.detail == "ok"
    from dataclasses import asdict
    assert asdict(f) == {"name": "demo", "score": 0.9,
                         "verdict": "pass", "detail": "ok"}


def test_verdicts_distinct():
    """The three verdict values are distinct strings."""
    assert len({VERDICT_PASS, VERDICT_FLAG, VERDICT_FAIL}) == 3


def test_protocol_conformance():
    """A conforming rule passes isinstance; a non-rule does not."""
    assert isinstance(_FixedRule(None), QualityRule)
    assert not isinstance(_NotARule(), QualityRule)


def test_evaluate_collects_in_order():
    """Findings are collected in rule order; None findings are skipped."""
    f1 = Finding(name="a", score=1.0, verdict=VERDICT_PASS, detail="a")
    f2 = Finding(name="b", score=0.5, verdict=VERDICT_FLAG, detail="b")
    rules: list[QualityRule] = [_FixedRule(f1), _FixedRule(None), _FixedRule(f2)]
    out = evaluate(rules, payload={"x": 1})
    assert [f.name for f in out] == ["a", "b"]


def test_evaluate_skips_raising_rule():
    """A raising rule is skipped; the others still run — never raises."""
    f = Finding(name="ok", score=1.0, verdict=VERDICT_PASS, detail="ok")
    rules: list[QualityRule] = [_RaisingRule(), _FixedRule(f)]
    out = evaluate(rules, payload=None)
    assert [x.name for x in out] == ["ok"]


def test_evaluate_empty_rules():
    """No rules → no findings, no error."""
    assert evaluate([], payload="anything") == []


def test_merge_findings_adds_rules_key():
    """Findings land under `rules`; existing keys are preserved."""
    quality = {"page_modes": [{"page": 1, "mode": "text"}],
               "mode_summary": {"text": 1, "ocr": 0}}
    f = Finding(name="demo", score=0.4, verdict=VERDICT_FLAG, detail="low")
    out = merge_findings(quality, [f])
    assert out["rules"] == [{"name": "demo", "score": 0.4,
                             "verdict": "flag", "detail": "low"}]
    assert out["page_modes"] == [{"page": 1, "mode": "text"}]


def test_merge_findings_empty_leaves_schema_untouched():
    """An empty finding list adds no `rules` key."""
    quality = {"mode_summary": {"text": 2, "ocr": 1}}
    out = merge_findings(quality, [])
    assert "rules" not in out


def test_merge_findings_appends_across_rules():
    """Two rules' findings append in order — the second merge never clobbers
    the first (roadmap 47 adds a second rule to the same quality.json)."""
    quality: dict = {}
    f1 = Finding(name="a", score=1.0, verdict=VERDICT_PASS, detail="a")
    f2 = Finding(name="b", score=0.4, verdict=VERDICT_FLAG, detail="b")
    merge_findings(quality, [f1])
    merge_findings(quality, [f2])
    assert [r["name"] for r in quality["rules"]] == ["a", "b"]


def test_thresholds_registry_complete_and_single_sourced():
    """Every entry documents value/owner/purpose; values reference the
    owning modules' constants (single-sourced, never copied)."""
    for name, entry in THRESHOLDS.items():
        assert set(entry) == {"value", "owner", "purpose"}, name
        assert isinstance(entry["value"], (int, float, str)), name
        assert entry["purpose"], name
    assert THRESHOLDS["min_chars_per_page"]["value"] == textlayer.MIN_CHARS_PER_PAGE
    assert THRESHOLDS["max_image_coverage"]["value"] == textlayer.MAX_IMAGE_COVERAGE
    assert THRESHOLDS["invisible_majority"]["value"] == textlayer.INVISIBLE_MAJORITY
    assert THRESHOLDS["word_space_min_em"]["value"] == structure.WORD_SPACE_MIN_EM
    assert THRESHOLDS["stacked_overlap_em"]["value"] == structure.STACKED_OVERLAP_EM
    assert THRESHOLDS["column_gutter_min_em"]["value"] == structure.COLUMN_GUTTER_MIN_EM
    assert THRESHOLDS["column_gutter_min_pt"]["value"] == structure.COLUMN_GUTTER_MIN_PT
    assert THRESHOLDS["column_min_side_spans"]["value"] == structure.COLUMN_MIN_SIDE_SPANS
    assert THRESHOLDS["column_side_overlap_min"]["value"] == structure.COLUMN_SIDE_OVERLAP_MIN
    assert THRESHOLDS["column_width_share_min"]["value"] == structure.COLUMN_WIDTH_SHARE_MIN
    assert THRESHOLDS["column_wide_span_share"]["value"] == structure.COLUMN_WIDE_SPAN_SHARE
    assert THRESHOLDS["lm_change_max_ratio"]["value"] == lm_correction.LM_CHANGE_MAX_RATIO
    assert THRESHOLDS["lm_chunk_max_chars"]["value"] == lm_correction.LM_CHUNK_MAX_CHARS
    assert THRESHOLDS["lm_max_new_tokens"]["value"] == lm_correction.LM_MAX_NEW_TOKENS
    assert THRESHOLDS["lm_model_default"]["value"] == lm_correction.LM_MODEL_DEFAULT
    assert THRESHOLDS["boilerplate_band"]["value"] == structure.BOILERPLATE_BAND
    assert THRESHOLDS["boilerplate_max_len"]["value"] == structure.BOILERPLATE_MAX_LEN
    assert THRESHOLDS["archaic_cutoff_year"]["value"] == metadata.ARCHAIC_CUTOFF_YEAR