"""Quality-rules harness — the shared shape of the quality chain (roadmap 55).

Roadmap items 45 (per-page text-layer score), 46 (sampled agreement
cross-check), 47 (book-level OCRQA + reprocessing gate) and 48
(quality-gated LM post-correction) all share one shape: compute a signal
→ compare a threshold → record in quality.json → demote/flag. This
module is the shared harness so those items become thin rule
implementations instead of four parallel mechanisms:

- `Finding` — the result shape (name, score, verdict, detail).
- `QualityRule` — the rule protocol (`check(payload) -> Finding | None`).
- `evaluate` — runs rules best-effort over a payload, collecting findings.
- `merge_findings` — records findings in the existing quality.json schema
  assembled in surya_worker.py (`page_modes`/`mode_summary`/`consensus`/
  `layout` keys; findings land under a `rules` key).
- `THRESHOLDS` — the consolidated threshold registry: the single
  documented home for the quality chain's thresholds. Existing constants
  stay single-sourced in their owning modules and are referenced here,
  never copied; new thresholds from items 45/46/47 register here when
  they land.

The harness never fails a conversion: a rule that raises is logged and
skipped, a rule that cannot evaluate its payload returns None.
"""

from __future__ import annotations

import logging
from dataclasses import asdict, dataclass
from typing import Any, Protocol, runtime_checkable

from . import (
    agreement,
    book_quality,
    lm_correction,
    metadata,
    ocr_preprocess,
    structure,
    text_quality,
    textlayer,
)

logger = logging.getLogger(__name__)

# Verdict values — a rule's gate outcome.
VERDICT_PASS = "pass"   # signal within threshold — no action
VERDICT_FLAG = "flag"   # below threshold — demote / reprocess / re-OCR
VERDICT_FAIL = "fail"   # severe damage — reprocess


@dataclass
class Finding:
    """One rule's result: name, score, verdict, detail.

    `score` is the rule's measured signal on its own scale (most rules:
    higher is better — each rule documents its scale in `detail`);
    `verdict` is the threshold comparison (`VERDICT_*`); `detail` is the
    human-readable explanation recorded in quality.json.
    """

    name: str
    score: float
    verdict: str
    detail: str


@runtime_checkable
class QualityRule(Protocol):
    """A quality rule: inspect a payload, return a Finding or None.

    Best-effort contract — a rule that cannot evaluate its payload
    returns None (no finding) rather than raising; the evaluator also
    guards against a raising rule (logged, skipped).
    """

    name: str

    def check(self, payload: Any) -> Finding | None:
        """Evaluate the payload; return a Finding, or None when not applicable."""
        ...


def evaluate(rules: list[QualityRule], payload: Any) -> list[Finding]:
    """Run every rule over the payload, collecting findings in rule order.

    A rule raising is logged and skipped; a rule returning None
    contributes no finding. The harness never raises — the conversion
    proceeds regardless of rule health.
    """
    findings: list[Finding] = []
    for rule in rules:
        try:
            finding = rule.check(payload)
        except Exception:
            logger.warning("Quality rule %s raised — skipped",
                           getattr(rule, "name", rule), exc_info=True)
            continue
        if finding is not None:
            findings.append(finding)
    return findings


def merge_findings(quality: dict[str, Any], findings: list[Finding]) -> dict[str, Any]:
    """Record findings in the quality.json schema, in place.

    Findings append to the `rules` list — multiple rules (the per-page
    text-layer gate and the book-level gate) contribute in run order —
    alongside the existing `page_modes`/`mode_summary`/`consensus`/`layout`
    keys assembled in surya_worker.py. An empty finding list leaves the
    dict untouched — no empty `rules` key without rules to report.
    """
    if findings:
        quality.setdefault("rules", [])
        quality["rules"].extend(asdict(f) for f in findings)
    return quality


def _threshold_registry() -> dict[str, dict[str, Any]]:
    """The consolidated threshold registry (roadmap 55).

    Each entry: the threshold's value (referenced from its owning module
    — never copied, so the source stays single-sourced), the owner, and
    its purpose. New thresholds from items 45/46/47 (damage ratio,
    agreement IoU/Jaccard, confidence floors) register here when they
    land. The consensus confidence floor is a default argument in
    `surya_worker.quality_report`, not a named constant — recorded here
    for documentation.
    """
    return {
        # textlayer — born-digital provenance gate (roadmap 44).
        "min_chars_per_page": {
            "value": textlayer.MIN_CHARS_PER_PAGE,
            "owner": "textlayer",
            "purpose": "a text page needs >= this many characters to be trusted",
        },
        "max_image_coverage": {
            "value": textlayer.MAX_IMAGE_COVERAGE,
            "owner": "textlayer",
            "purpose": "image coverage above this demotes a text page to OCR",
        },
        "invisible_majority": {
            "value": textlayer.INVISIBLE_MAJORITY,
            "owner": "textlayer",
            "purpose": "invisible-text page share above which the book is a scan",
        },
        # structure — gap-based word reconstruction (roadmap 50).
        "glyph_level_max_token": {
            "value": structure.GLYPH_LEVEL_MAX_TOKEN,
            "owner": "structure",
            "purpose": "median stripped span length at/under this is glyph-level",
        },
        "glyph_tight_max_em": {
            "value": structure.GLYPH_TIGHT_MAX_EM,
            "owner": "structure",
            "purpose": "tight-band ceiling for glyph-level gap clustering",
        },
        "glyph_default_space_em": {
            "value": structure.GLYPH_DEFAULT_SPACE_EM,
            "owner": "structure",
            "purpose": "fallback space threshold when no gap cluster split",
        },
        "word_space_min_em": {
            "value": structure.WORD_SPACE_MIN_EM,
            "owner": "structure",
            "purpose": "word-level: gaps above this are word boundaries",
        },
        "stacked_overlap_em": {
            "value": structure.STACKED_OVERLAP_EM,
            "owner": "structure",
            "purpose": "deeper overlap is a stacked duplicate copy, not kerning",
        },
        # structure — column/margin reading order (roadmap 51).
        "column_gutter_min_em": {
            "value": structure.COLUMN_GUTTER_MIN_EM,
            "owner": "structure",
            "purpose": "gutter >= this many em of body size splits column bands",
        },
        "column_gutter_min_pt": {
            "value": structure.COLUMN_GUTTER_MIN_PT,
            "owner": "structure",
            "purpose": "absolute gutter floor for tiny body sizes",
        },
        "column_min_side_spans": {
            "value": structure.COLUMN_MIN_SIDE_SPANS,
            "owner": "structure",
            "purpose": "each side of a candidate gutter must carry >= this",
        },
        "column_side_overlap_min": {
            "value": structure.COLUMN_SIDE_OVERLAP_MIN,
            "owner": "structure",
            "purpose": "MDPI adjacency: sides' vertical bands must overlap by >= this",
        },
        "column_width_share_min": {
            "value": structure.COLUMN_WIDTH_SHARE_MIN,
            "owner": "structure",
            "purpose": "MDPI: sides' combined width must reach >= this share of page",
        },
        "column_wide_span_share": {
            "value": structure.COLUMN_WIDE_SPAN_SHARE,
            "owner": "structure",
            "purpose": "spans wider than this share of the page do not fill the projection",
        },
        # structure — boilerplate removal (roadmap 49).
        "boilerplate_band": {
            "value": structure.BOILERPLATE_BAND,
            "owner": "structure",
            "purpose": "top/bottom fraction of the page height treated as band",
        },
        "boilerplate_max_len": {
            "value": structure.BOILERPLATE_MAX_LEN,
            "owner": "structure",
            "purpose": "characters — longer repeated lines need the band",
        },
        # text_quality — intrinsic text-layer scoring (roadmap 45).
        "fffd_suspect_ratio": {
            "value": text_quality.FFFD_SUSPECT_RATIO,
            "owner": "text_quality",
            "purpose": "U+FFFD share above which encoding damage is suspect (flag)",
        },
        "fffd_garbled_ratio": {
            "value": text_quality.FFFD_GARBLED_RATIO,
            "owner": "text_quality",
            "purpose": "U+FFFD share above which the layer is garbled — demote to OCR",
        },
        "dict_hit_min": {
            "value": text_quality.DICT_HIT_MIN,
            "owner": "text_quality",
            "purpose": "4+ char dictionary hit rate below which the page is demoted to OCR",
        },
        "dict_min_words": {
            "value": text_quality.MIN_DICT_WORDS,
            "owner": "text_quality",
            "purpose": "4+ char words needed before the dictionary check decides",
        },
        "long_token_min_chars": {
            "value": text_quality.LONG_TOKEN_MIN_CHARS,
            "owner": "text_quality",
            "purpose": "token length counting as a joined (glued) token",
        },
        "short_token_share_max": {
            "value": text_quality.SHORT_TOKEN_SHARE_MAX,
            "owner": "text_quality",
            "purpose": "short-token (<=2 char) share above which fragmentation flags",
        },
        "long_token_share_max": {
            "value": text_quality.LONG_TOKEN_SHARE_MAX,
            "owner": "text_quality",
            "purpose": "long-token share above which gluing flags",
        },
        "alpha_ratio_min": {
            "value": text_quality.ALPHA_RATIO_MIN,
            "owner": "text_quality",
            "purpose": "alphabetic share below which density flags (tables/indexes)",
        },
        # book_quality — book-level quality gate (roadmap 47).
        "book_form_ratio_min": {
            "value": book_quality.BOOK_FORM_RATIO_MIN,
            "owner": "book_quality",
            "purpose": "distinct-form ratio below which the book flags for reprocessing",
        },
        "min_book_forms": {
            "value": book_quality.MIN_BOOK_FORMS,
            "owner": "book_quality",
            "purpose": "distinct word forms needed before the book score decides",
        },
        # metadata — era-aware gate bypass (roadmap 57).
        "archaic_cutoff_year": {
            "value": metadata.ARCHAIC_CUTOFF_YEAR,
            "owner": "metadata",
            "purpose": "publication year below which the era-sensitive quality gates are bypassed",
        },
        # agreement — sampled agreement cross-check (roadmap 46).
        "agreement_trust_min": {
            "value": agreement.AGREEMENT_TRUST_MIN,
            "owner": "agreement",
            "purpose": "per-page word-set Jaccard at/above which the layer is trusted (rescue)",
        },
        "agreement_rerocr_max": {
            "value": agreement.AGREEMENT_REROCR_MAX,
            "owner": "agreement",
            "purpose": "Jaccard below which the page/book is re-OCR'd",
        },
        "agreement_sample_k": {
            "value": agreement.AGREEMENT_SAMPLE_K,
            "owner": "agreement",
            "purpose": "pages sampled per book for the agreement cross-check",
        },
        "agreement_dpi": {
            "value": agreement.AGREEMENT_DPI,
            "owner": "agreement",
            "purpose": "low-DPI render for the agreement transcribe",
        },
        # ocr_preprocess — OCR-path preprocessing (roadmap 53).
        "retry_conf_floor": {
            "value": ocr_preprocess.RETRY_CONF_FLOOR,
            "owner": "ocr_preprocess",
            "purpose": "mean TSV confidence below which the page retries with Sauvola",
        },
        "noise_line_min_conf": {
            "value": ocr_preprocess.NOISE_LINE_MIN_CONF,
            "owner": "ocr_preprocess",
            "purpose": "line mean confidence below which the line is dropped as noise",
        },
        "deskew_min_angle_deg": {
            "value": ocr_preprocess.DESKEW_MIN_ANGLE_DEG,
            "owner": "ocr_preprocess",
            "purpose": "estimated skew magnitude that triggers tesseract --deskew",
        },
        # surya_worker — consensus confidence floor (roadmap 37); a default
        # argument in quality_report, recorded here for documentation.
        "consensus_confidence_floor": {
            "value": 0.80,
            "owner": "surya_worker.quality_report",
            "purpose": "mean block confidence below which a page is re-transcribed",
        },
        # lm_correction — quality-gated LM post-correction (roadmap 48).
        "lm_change_max_ratio": {
            "value": lm_correction.LM_CHANGE_MAX_RATIO,
            "owner": "lm_correction",
            "purpose": "token change above this rejects the correction as a rewrite",
        },
        "lm_chunk_max_chars": {
            "value": lm_correction.LM_CHUNK_MAX_CHARS,
            "owner": "lm_correction",
            "purpose": "correction chunk size in characters (paragraphs atomic)",
        },
        "lm_chunk_retries": {
            "value": lm_correction.LM_CHUNK_RETRIES,
            "owner": "lm_correction",
            "purpose": "retries per failed chunk before falling back to the original",
        },
        "lm_chunk_retry_backoff_seconds": {
            "value": lm_correction.LM_CHUNK_RETRY_BACKOFF_SECONDS,
            "owner": "lm_correction",
            "purpose": "backoff before a chunk retry (transient backend failure)",
        },
        "lm_max_new_tokens": {
            "value": lm_correction.LM_MAX_NEW_TOKENS,
            "owner": "lm_correction",
            "purpose": "generation cap per chunk (bounds a runaway repair)",
        },
        "lm_model_default": {
            "value": lm_correction.LM_MODEL_DEFAULT,
            "owner": "lm_correction",
            "purpose": "default correction model (env PDFS_EPUB_LM_MODEL overrides)",
        },
    }


THRESHOLDS = _threshold_registry()