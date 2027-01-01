"""Intrinsic text-layer quality scoring before the layer is trusted (roadmap 45).

Purpose:
    A born-digital PDF's embedded text layer can be damaged — encoding
    corruption (U+FFFD), broken words, glued tokens — and trusting it blindly
    ships unreadable text. Before the layer is trusted, each text page is
    scored with cheap intrinsic checks from the community (codeandproof /
    docslurp): U+FFFD/encoding-damage ratio, dictionary hit rate on 4+ char
    words, spacing/joining artifact rates (short- and long-token shares), and
    character density (alphabetic ratio). Per-page scores are recorded in
    quality.json; pages below the gate are demoted to OCR by the caller.

Integration:
    ``TextLayerRule`` is a rule on the quality-rules harness (roadmap 55):
    ``check(payload)`` scores ``payload["pages"]`` ({page: text}), records
    per-page scores into ``payload["scores"]``, and returns a book-level
    ``Finding``. surya_worker.py runs the rule right after text-layer
    extraction, demotes pages marked ``demote`` to OCR, and merges the
    findings + scores into quality.json ("rules" + "text_scores").
    ``page_metrics``/``verdict_for`` are the pure computation halves,
    testable without the harness or a PDF.

Thresholds (roadmap 45 recorded decision): U+FFFD above 2% is suspect, above
10% garbled; dictionary hit rate below 0.6 on 4+ char words is suspect.
Demotion fires on garbled (U+FFFD > 10%) OR lexical implausibility (hit rate
< 0.6 with at least MIN_DICT_WORDS decidable words) — both make the page
unreadable, and re-OCR is the fidelity-preserving fallback. Suspect-only
signals (2–10% U+FFFD, artifact rates) are recorded as flags, never demoted.
The artifact thresholds (SHORT_TOKEN_SHARE_MAX, LONG_TOKEN_*, ALPHA_RATIO_MIN)
are not from the recorded decision — sensible starting points, to be
calibrated against the corpus when item 47 (book-level score) lands.

The vocabulary is the bundled top-10k English frequency list
(`data/english_10k.txt`, ~70 KB). Measured margin: a good text layer hits
0.77 (calibration pages of a dense scan) against 0.6 — damaged layers fall well
below. A missing vocabulary file means the dictionary metric is None
(undecidable) and the rule still scores with the remaining metrics.

Pipeline position:
    Runs after text-layer extraction, before OCR routing (surya_worker).
    Never raises: a raising rule is skipped by the harness evaluator; an
    undecidable dictionary check contributes no gate.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # pragma: no cover — typing only; runtime import is lazy (cycle)
    from .quality_rules import Finding

logger = logging.getLogger(__name__)

# U+FFFD (replacement character) share above which the layer's encoding damage
# is suspect (> 2%) — recorded as a flag, never demoted on its own.
FFFD_SUSPECT_RATIO = 0.02

# U+FFFD share above which the layer is garbled (> 10%) — the page is demoted
# to OCR rather than trusted.
FFFD_GARBLED_RATIO = 0.10

# Dictionary hit rate below which the page is lexically implausible (< 0.6 on
# 4+ char words) — demoted to OCR. Measured margin: a good layer hits 0.77.
DICT_HIT_MIN = 0.6

# 4+ char words needed before the dictionary check decides. Below this the
# metric is None (undecidable — a short page or a page of fragments cannot be
# judged fairly), and no gate fires on the dictionary.
MIN_DICT_WORDS = 20

# A token of at least this many characters counts as a "long" (joined) token —
# glued words from broken spacing.
LONG_TOKEN_MIN_CHARS = 20

# Shares above which the spacing/joining artifact rates flag the page: short
# tokens (<= 2 chars) indicate fragmentation; long tokens indicate gluing.
# Diagnostic only (flag, never demote) until calibrated in item 47.
SHORT_TOKEN_SHARE_MAX = 0.5
LONG_TOKEN_SHARE_MAX = 0.1

# Character density: alphabetic share below which the page is mostly
# punctuation/digits (tables, indexes, formula pages) — diagnostic flag.
ALPHA_RATIO_MIN = 0.7

# Bundled English frequency vocabulary (top 10k words, one per line).
_VOCAB_PATH = Path(__file__).parent / "data" / "english_10k.txt"

# 4+ char alphabetic words — the dictionary-check unit (roadmap 45).
_DICT_TOKEN_RE = re.compile(r"[A-Za-z]{4,}")
# Whitespace-delimited tokens — the short/long artifact-rate unit.
_WORD_RE = re.compile(r"\S+")

# Word forms: letters only (case/punctuation/digits normalised away) — the
# shared unit for the book-level distinct-form score (item 47) and the
# agreement Jaccard (item 46). Single-sourced here; book_quality imports it.
WORD_FORM_RE = re.compile(r"[a-z]+")

# Cache for the bundled vocabulary load (None = not loaded or load failed).
_VOCAB_CACHE: frozenset[str] | None = None


def load_vocabulary(path: Path | None = None) -> frozenset[str] | None:
    """Load the English vocabulary as a lowercase frozenset; None on failure.

    Loads the bundled ``data/english_10k.txt`` by default (cached); an
    explicit ``path`` bypasses the cache (used by tests). Returns None when
    the file is missing or unreadable — callers degrade to no dictionary gate.
    """
    global _VOCAB_CACHE
    if path is None and _VOCAB_CACHE is not None:
        return _VOCAB_CACHE
    target = _VOCAB_PATH if path is None else path
    try:
        vocab = frozenset(
            w.strip().lower() for w in target.read_text(encoding="utf-8").splitlines()
            if w.strip()
        )
    except OSError:
        logger.warning("Vocabulary file %s unreadable — dictionary check skipped", target)
        return None
    if path is None:
        _VOCAB_CACHE = vocab
    return vocab


def page_metrics(text: str, vocab: frozenset[str] | None) -> dict[str, Any]:
    """Intrinsic quality metrics for one page's text (roadmap 45).

    Returns {"fffd_ratio", "dict_hit_rate", "short_token_share",
    "long_token_share", "alpha_ratio"} — dict_hit_rate is None when the
    vocabulary is missing or fewer than MIN_DICT_WORDS 4+ char words are
    present (undecidable). All ratios are rounded to 4 decimals.
    """
    n = len(text)
    fffd_ratio = text.count("\ufffd") / n if n else 0.0
    tokens = _DICT_TOKEN_RE.findall(text.lower())
    dict_hit_rate: float | None = None
    if vocab is not None and len(tokens) >= MIN_DICT_WORDS:
        dict_hit_rate = sum(1 for t in tokens if t in vocab) / len(tokens)
    words = _WORD_RE.findall(text)
    nw = len(words)
    short_share = (sum(1 for w in words if len(w) <= 2) / nw) if nw else 0.0
    long_share = (sum(1 for w in words if len(w) >= LONG_TOKEN_MIN_CHARS) / nw) if nw else 0.0
    alpha = (sum(1 for c in text if c.isalpha()) / n) if n else 0.0
    return {
        "fffd_ratio": round(fffd_ratio, 4),
        "dict_hit_rate": None if dict_hit_rate is None else round(dict_hit_rate, 4),
        "short_token_share": round(short_share, 4),
        "long_token_share": round(long_share, 4),
        "alpha_ratio": round(alpha, 4),
    }


def verdict_for(metrics: dict[str, Any], archaic: bool = False) -> tuple[str, bool]:
    """Map page metrics to (verdict, demote) per the roadmap 45 gates.

    FAIL + demote: U+FFFD above FFFD_GARBLED_RATIO, or dictionary hit rate
    below DICT_HIT_MIN on a decidable page — the layer is unreadable. FLAG:
    suspect U+FFFD or artifact/density thresholds exceeded — recorded only.
    PASS otherwise. The harness verdict constants are imported lazily:
    quality_rules imports this module at module level (the registry), so a
    top-level import here would cycle.

    Era-aware (roadmap 57): when ``archaic``, the dictionary-hit gate does not
    demote — an archaic book's vocabulary under-scores against the modern
    reference, so a low hit rate is expected, not damage. The U+FFFD
    encoding-damage gate is era-independent and still demotes.
    """
    from . import quality_rules  # lazy — quality_rules imports this module at top

    fffd = metrics["fffd_ratio"]
    dict_hit = metrics["dict_hit_rate"]
    # Era-aware: the dictionary gate is suppressed for archaic books; the
    # encoding-damage gate (era-independent) still fires.
    dict_damaged = (not archaic and dict_hit is not None and dict_hit < DICT_HIT_MIN)
    if fffd > FFFD_GARBLED_RATIO or dict_damaged:
        return quality_rules.VERDICT_FAIL, True
    if (fffd > FFFD_SUSPECT_RATIO
            or metrics["short_token_share"] > SHORT_TOKEN_SHARE_MAX
            or metrics["long_token_share"] > LONG_TOKEN_SHARE_MAX
            or metrics["alpha_ratio"] < ALPHA_RATIO_MIN):
        return quality_rules.VERDICT_FLAG, False
    return quality_rules.VERDICT_PASS, False


class TextLayerRule:
    """Roadmap 45 — score text-layer pages with intrinsic checks (harness rule).

    Conforms to the quality_rules.QualityRule protocol: ``check(payload)``
    scores ``payload["pages"]`` ({page: text}), fills ``payload["scores"]``
    with one record per page (page, verdict, demote, and the metrics), and
    returns a book-level Finding (score = pass fraction, verdict = worst
    page verdict, detail = counts + demoted/flagged page lists). An empty
    page set yields no finding.
    """

    name = "text-layer"

    def __init__(self, vocab: frozenset[str] | None = None) -> None:
        """Store an injected vocabulary; None loads the bundled file at check."""
        self._vocab = vocab

    def check(self, payload: Any) -> Finding | None:
        """Score the payload's pages; record per-page scores; return a Finding."""
        from . import quality_rules  # lazy — see verdict_for's note

        pages = payload.get("pages") or {}
        if not pages:
            return None
        # Era-aware (roadmap 57): an archaic book's vocabulary under-scores
        # against the modern reference — the dictionary-hit gate is suppressed
        # for it (the encoding-damage gate still applies).
        archaic = bool(payload.get("archaic", False))
        vocab = self._vocab if self._vocab is not None else load_vocabulary()
        scores: list[dict[str, Any]] = []
        for page, text in sorted(pages.items()):
            metrics = page_metrics(text, vocab)
            verdict, demote = verdict_for(metrics, archaic=archaic)
            scores.append({"page": page, "verdict": verdict, "demote": demote,
                           "archaic": archaic, **metrics})
        payload["scores"] = scores

        n = len(scores)
        passed = sum(1 for s in scores if s["verdict"] == quality_rules.VERDICT_PASS)
        flagged = [s["page"] for s in scores if s["verdict"] == quality_rules.VERDICT_FLAG]
        demoted = [s["page"] for s in scores if s["demote"]]
        worst = (quality_rules.VERDICT_FAIL if demoted
                 else quality_rules.VERDICT_FLAG if flagged
                 else quality_rules.VERDICT_PASS)
        detail = (f"{n} text-layer page(s): {passed} pass, {len(flagged)} flag, "
                  f"{len(demoted)} demoted to OCR")
        if demoted:
            detail += f"; demoted pages: {demoted[:10]}{'...' if len(demoted) > 10 else ''}"
        if flagged:
            detail += f"; flagged pages: {flagged[:10]}{'...' if len(flagged) > 10 else ''}"
        return quality_rules.Finding(
            name=self.name, score=passed / n, verdict=worst, detail=detail)