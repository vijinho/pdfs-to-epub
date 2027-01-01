"""Book-level quality score + reprocessing gate (roadmap 47).

Purpose:
    The QA gate that answers "is this run's output acceptable?" — the
    British Library study's lesson is that character accuracy misleads; word
    and significant-word accuracy matter. This module scores each converted
    book Impresso-style (OCRQA): the proportion of DISTINCT word forms found
    in a language reference vocabulary, after normalising case/punctuation/
    digits — distinct forms so function words don't dominate a damaged text's
    fragment explosion — plus item 45's artifact metrics (short/long token
    shares, alphabetic density) as diagnostics.

Integration:
    ``BookQualityRule`` is a rule on the quality-rules harness (roadmap 55):
    ``check(payload)`` scores ``payload["text"]`` (the finished Markdown),
    records ``payload["metrics"]``, and returns a book-level ``Finding``
    (score = the word-form ratio, verdict pass/flag). surya_worker.py runs
    the rule after the Markdown is written, merges the finding into
    quality.json ("rules"), and books below the threshold are appended to
    the run's reprocessing queue (``.reprocess.jsonl`` in the output
    directory) — the queue that item 48 (LM correction) and full-OCR
    reprocessing consume. ``book_metrics`` is the pure computation half.

Vocabulary (roadmap 47 decision point — decided at Implement): the bundled
top-10k English frequency list (``text_quality.load_vocabulary``), the same
reference as the per-page gate — single-sourced, deterministic across the
fleet, no new dependency. Caveat: non-English books score low against an
English reference and flag — advisory only (the queue is reviewed, not
auto-reprocessed).

Threshold (calibrated 2026-12-29, not from the recorded decision): healthy
text-layer books measure 0.67–0.68 distinct-form ratio against the 10k list
(two healthy books measured); a 40%-corrupted variant drops to 0.245. The
flag threshold sits at 0.5 — safely between. Books with fewer than
MIN_BOOK_FORMS distinct forms are undecidable (no finding): a short text's
form set is too small to judge.

Pipeline position:
    After the Markdown is written, inside the quality.json assembly
    (surya_worker). Never raises: an undecidable book yields no finding; a
    queue-append failure is logged, never fatal.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .json_utils import append_jsonl
from .text_quality import WORD_FORM_RE, load_vocabulary, page_metrics

if TYPE_CHECKING:  # pragma: no cover — typing only; runtime import is lazy (cycle)
    from .quality_rules import Finding

logger = logging.getLogger(__name__)

# Flag threshold: distinct-form ratio below this flags the book for
# reprocessing/LM correction. Calibrated 2026-12-29 — healthy layers measure
# 0.67–0.68 against the bundled 10k reference; 40%-corrupted text drops to
# 0.245. Advisory: flags feed the queue, they never re-run the conversion.
BOOK_FORM_RATIO_MIN = 0.5

# Distinct word forms below which the ratio is undecidable — a short text's
# form set is too small to judge (no finding).
MIN_BOOK_FORMS = 100


def book_metrics(text: str, vocab: frozenset[str]) -> dict[str, Any]:
    """Book-level quality metrics for one converted document's text.

    Returns {"word_form_ratio", "distinct_forms", "short_token_share",
    "long_token_share", "alpha_ratio"} — the ratio is None when fewer than
    MIN_BOOK_FORMS distinct forms are present (undecidable). The artifact
    shares/density are item 45's page metrics over the whole text
    (single-sourced via text_quality.page_metrics).
    """
    forms = set(WORD_FORM_RE.findall(text.lower()))
    n = len(forms)
    ratio: float | None = None
    if n >= MIN_BOOK_FORMS:
        ratio = round(len(forms & vocab) / n, 4)
    m = page_metrics(text, vocab)
    return {
        "word_form_ratio": ratio,
        "distinct_forms": n,
        "short_token_share": m["short_token_share"],
        "long_token_share": m["long_token_share"],
        "alpha_ratio": m["alpha_ratio"],
    }


class BookQualityRule:
    """Roadmap 47 — score the finished book, flag below threshold (harness rule).

    Conforms to the quality_rules.QualityRule protocol: ``check(payload)``
    scores ``payload["text"]`` against the reference vocabulary, fills
    ``payload["metrics"]``, and returns a Finding (score = word-form ratio,
    verdict PASS at/above BOOK_FORM_RATIO_MIN, FLAG below). Undecidable
    inputs — empty text, no vocabulary, too few distinct forms — yield None.
    """

    name = "book-quality"

    def __init__(self, vocab: frozenset[str] | None = None) -> None:
        """Store an injected vocabulary; None loads the bundled file at check."""
        self._vocab = vocab

    def check(self, payload: Any) -> Finding | None:
        """Score the payload's text; record metrics; return a Finding or None."""
        from . import quality_rules  # lazy — quality_rules imports this module at top

        text = payload.get("text") or ""
        if not text.strip():
            return None
        # Era-aware (roadmap 57): an archaic book's distinct forms under-score
        # against the modern reference, so the word-form ratio is advisory —
        # it records but never flags (the ratio still rides for QA).
        archaic = bool(payload.get("archaic", False))
        vocab = self._vocab if self._vocab is not None else load_vocabulary()
        if vocab is None:
            return None  # no reference vocabulary — undecidable
        metrics = book_metrics(text, vocab)
        ratio = metrics["word_form_ratio"]
        if ratio is None:
            return None  # too few distinct forms — undecidable
        payload["metrics"] = metrics
        if archaic:
            verdict = quality_rules.VERDICT_PASS
        else:
            verdict = (quality_rules.VERDICT_PASS
                       if ratio >= BOOK_FORM_RATIO_MIN
                       else quality_rules.VERDICT_FLAG)
        detail = (f"{metrics['distinct_forms']} distinct word forms, {ratio} in the "
                  f"reference vocabulary (min {BOOK_FORM_RATIO_MIN}); artifacts: "
                  f"short {metrics['short_token_share']}, long {metrics['long_token_share']}, "
                  f"alpha {metrics['alpha_ratio']}"
                  + ("; archaic era — ratio advisory" if archaic else ""))
        return quality_rules.Finding(
            name=self.name, score=ratio, verdict=verdict, detail=detail)


def append_reprocess_queue(output_dir: Path, pdf_path: Path, metrics: dict[str, Any],
                           reason: str = "book-quality") -> None:
    """Append one flagged book to the run's reprocessing queue (.reprocess.jsonl).

    JSON-lines append (one record per line, atomic enough for small writes);
    best-effort — an unwritable queue is logged, never fatal. The queue is
    consumed by item 48 (LM correction) and full-OCR reprocessing runs.
    ``reason`` records why the book was queued ("book-quality" from item 47,
    "agreement-fail" from item 46, "repair-triage" from the repair-mode
    triage — roadmap 80, which appends the same shape keyed by the
    repaired file); only the metric keys present in
    ``metrics`` (word_form_ratio, distinct_forms, agreement) are recorded.
    """
    record: dict[str, Any] = {"source": str(pdf_path), "stem": pdf_path.stem, "reason": reason}
    for key in ("word_form_ratio", "distinct_forms", "agreement"):
        if key in metrics:
            record[key] = metrics[key]
    try:
        append_jsonl(output_dir / ".reprocess.jsonl", record)
    except OSError:
        logger.warning("Reprocessing queue append failed for %s", pdf_path.name)