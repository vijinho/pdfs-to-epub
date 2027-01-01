"""Sampled agreement cross-check — fresh OCR vs the existing text layer (roadmap 46).

Purpose:
    A text layer — born-digital or an invisible OCR overlay — can be trusted
    only if it agrees with a fresh read of the page. The provenance label
    (item 44's render-mode check) cannot separate a good layer from a poor
    one: the docsapi measurement behind this item found good layers hold 100%
    of words while poor ones average 93.4% (worst page 67.8%), yet the label
    is identical across both. The fix is an agreement check — re-OCR a sample
    of pages with Tesseract (low-DPI render) and compare distinct-word-set
    agreement against the existing layer. **Provenance is not destiny**: an
    invisible layer that agrees is rescued (kept as text, skipping the OCR
    cost), and a layer that disagrees is re-OCR'd.

Integration:
    ``AgreementRule`` is a rule on the quality-rules harness (roadmap 55):
    ``check(payload)`` samples K pages across ``payload["pages"]`` (the
    layer-carrying pages — text-mode and invisible), transcribes each sampled
    page through the injected ``transcribe`` seam (default:
    ``consensus.tesseract_transcribe`` at ``AGREEMENT_DPI``), scores
    distinct-word-set Jaccard per page, records ``payload["scores"]``, and
    returns a book-level ``Finding`` (score = mean agreement, verdict
    PASS/FLAG/FAIL). surya_worker.py runs the rule after the text-layer
    quality gate (item 45): invisible pages at/above ``AGREEMENT_TRUST_MIN``
    are rescued to text mode, pages below ``AGREEMENT_REROCR_MAX`` are demoted
    to OCR, and the finding + scores merge into quality.json ("rules" +
    "agreement_scores"). A FAIL aggregate joins the run's reprocessing queue.
    ``word_jaccard``/``sample_pages`` are the pure computation halves,
    testable without the harness or a PDF.

Thresholds (calibrated 2026-12-29 by a dense-scan layer-vs-OCR pilot,
docs/user/benchmarking.md §17): a *good* invisible layer measured 95.9%
distinct-word-set Jaccard against fresh surya OCR with comparable artifact
rates, so the trust bar sits at 0.95 and the re-OCR bar at 0.90 (0.90–0.95
flags for review). K=8 pages spread across the book keep the cost bounded
(~8 low-DPI Tesseract transcribes per book with a text layer).

Pipeline position:
    Runs after the text-layer quality gate (item 45), before OCR routing
    (surya_worker). Never raises: an undecidable book (no layer pages, or
    every transcribe failing) yields no finding and the conversion proceeds.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from .text_quality import WORD_FORM_RE

if TYPE_CHECKING:  # pragma: no cover — typing only; runtime import is lazy (cycle)
    from .quality_rules import Finding

logger = logging.getLogger(__name__)

# Per-page agreement (distinct-word-set Jaccard) at/above which the existing
# layer is trusted. An invisible layer that reaches this bar is rescued to text
# mode (item-44 refinement — provenance is not destiny). Calibrated 2026-12-29:
# the pilot's good invisible layer measured 95.9% against fresh OCR.
AGREEMENT_TRUST_MIN = 0.95

# Agreement below which the layer is re-OCR'd: a demoted page drops to OCR, and
# a book-level mean below this flags the whole book for full-OCR reprocessing.
# Calibrated 2026-12-29 (the re-OCR boundary from the §17 pilot).
AGREEMENT_REROCR_MAX = 0.90

# Pages sampled per book (spread evenly across the layer-carrying pages). Keeps
# the Tesseract cost bounded while still catching a systematically bad layer.
AGREEMENT_SAMPLE_K = 8

# Low-DPI render for the agreement transcribe — the check compares word sets,
# not fine typography, so a cheap render is enough (and faster than the OCR DPI).
AGREEMENT_DPI = 150


def word_jaccard(a: str, b: str) -> float | None:
    """Distinct-word-set Jaccard between two texts; None when both are empty.

    Words are letter-only lowercase forms (``WORD_FORM_RE`` — the same
    normalisation the book-level gate uses, so a damaged layer's fragment
    explosion does not dominate). Jaccard = |A ∩ B| / |A ∪ B| over the distinct
    word sets; rounded to 4 decimals. Returns None when the union is empty
    (both texts carry no letters) so the caller treats the page as undecidable.
    """
    wa = set(WORD_FORM_RE.findall(a.lower()))
    wb = set(WORD_FORM_RE.findall(b.lower()))
    union = wa | wb
    if not union:
        return None
    return round(len(wa & wb) / len(union), 4)


def sample_pages(pages: dict[int, str], k: int) -> list[int]:
    """Evenly spread sample of up to ``k`` page numbers from ``pages``' keys.

    Includes the first and last page so the sample spans the whole book (a bad
    layer is rarely confined to one region). Returns every key when there are
    ``k`` or fewer pages; a single spread page when ``k <= 1``.
    """
    keys = sorted(pages)
    n = len(keys)
    if n <= k:
        return keys
    if k <= 1:
        return [keys[n // 2]]
    # Even spread including both endpoints; dedup guards rounding collisions.
    idx = sorted({round(i * (n - 1) / (k - 1)) for i in range(k)})
    return [keys[i] for i in idx]


class AgreementRule:
    """Roadmap 46 — sampled fresh-OCR agreement against the text layer.

    Conforms to the quality_rules.QualityRule protocol: ``check(payload)``
    samples ``payload["pages"]`` ({page: layer text}), transcribes each sampled
    page through the ``transcribe`` seam, scores per-page word-set Jaccard,
    fills ``payload["scores"]`` (page, jaccard, mode, rescue, demote), and
    returns a book-level Finding (score = mean agreement, verdict PASS at/above
    ``AGREEMENT_TRUST_MIN``, FLAG at/above ``AGREEMENT_REROCR_MAX``, FAIL below).
    An empty page set, or every transcribe failing, yields no finding.
    """

    name = "agreement"

    def __init__(
        self,
        transcribe: Callable[[int], str | None] | None = None,
        k: int = AGREEMENT_SAMPLE_K,
        dpi: int = AGREEMENT_DPI,
    ) -> None:
        """Store an injected transcribe seam and the sampling budget.

        ``transcribe`` maps a 1-indexed page number to fresh OCR text (or None
        when the page cannot be transcribed); None falls back to
        ``consensus.tesseract_transcribe`` at ``dpi`` against ``payload["pdf_path"]``
        at check time. ``k``/``dpi`` bound the per-book cost.
        """
        self._transcribe = transcribe
        self._k = k
        self._dpi = dpi

    def check(self, payload: Any) -> Finding | None:
        """Sample, transcribe, score agreement; record scores; return a Finding."""
        from . import quality_rules  # lazy — quality_rules imports this module at top

        pages = payload.get("pages") or {}
        if not pages:
            return None
        modes = payload.get("modes") or {}
        transcribe = self._transcribe
        if transcribe is None:
            pdf_path = payload.get("pdf_path")
            if pdf_path is None:
                return None  # default seam needs a PDF to render against
            from .consensus import tesseract_transcribe  # lazy — avoids the import cycle

            dpi = self._dpi
            transcribe = lambda pno: tesseract_transcribe(pdf_path, pno, dpi)  # noqa: E731

        scores: list[dict[str, Any]] = []
        for pno in sample_pages(pages, self._k):
            layer = pages.get(pno) or ""
            ocr = transcribe(pno)
            if ocr is None:
                continue  # best-effort — this page could not be transcribed
            j = word_jaccard(layer, ocr)
            if j is None:
                continue  # undecidable — neither side carries letters
            mode = modes.get(pno, "text")
            # An invisible layer that agrees is rescued (kept as text); any page
            # whose layer disagrees badly is re-OCR'd.
            rescue = mode == "invisible" and j >= AGREEMENT_TRUST_MIN
            demote = j < AGREEMENT_REROCR_MAX
            scores.append({"page": pno, "jaccard": j, "mode": mode,
                           "rescue": rescue, "demote": demote})

        payload["scores"] = scores
        if not scores:
            return None  # undecidable — every sampled transcribe failed

        agg = round(sum(s["jaccard"] for s in scores) / len(scores), 4)
        rescued = [s["page"] for s in scores if s["rescue"]]
        demoted = [s["page"] for s in scores if s["demote"]]
        verdict = (quality_rules.VERDICT_PASS if agg >= AGREEMENT_TRUST_MIN
                   else quality_rules.VERDICT_FLAG if agg >= AGREEMENT_REROCR_MAX
                   else quality_rules.VERDICT_FAIL)
        detail = (f"{len(scores)} sampled page(s): mean agreement {agg} "
                  f"(trust >= {AGREEMENT_TRUST_MIN}, re-OCR < {AGREEMENT_REROCR_MAX}); "
                  f"rescued pages: {rescued}; demoted pages: {demoted}")
        return quality_rules.Finding(
            name=self.name, score=agg, verdict=verdict, detail=detail)