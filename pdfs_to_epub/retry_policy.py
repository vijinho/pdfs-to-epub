"""Cross-resume retry cap policy (roadmap 88).

A book that fails terminally — an OCR timeout/failure at the extraction stage,
or an EPUB-build failure that survives the in-run bounded retry — is retried
on every resume with the identical budget, unbounded: B99's deterministic
timeouts wasted ~10 h across six m1pro books (Mr Jacobs + Catterall Vols 1–5)
before the fix landed. This module owns the cap that bounds it: a per-book
attempt counter tiered by page count, persisted per key in `.progress.json`.

Policy (the maintainer's stated tiers — roadmap 88 Decision 2026-12-31):
<250 pp: 3 retries · 251–500 pp: 2 · 501–1000 pp: 1 · 1001+ pp: 0, applied to
BOTH stages (PDF extraction and EPUB creation) — a resume re-attempt consumes
one attempt regardless of which stage failed. `--retries N` overrides the
tiering with a fixed cap; `--retries auto` (the default) uses the tiers.

Counter semantics (roadmap 88 refinement): the counter increments only on a
terminal failure event — never at dispatch/resume time — so a book interrupted
mid-run by the fleet manager (SIGTERM/SIGINT restart, migration, shutdown) or
a hard crash records no event and resumes for free. In-run retries are
untouched: item 25's bounded EPUB-build retry, pandoc's attempts, and the LM
chunk retries count within a single attempt, not against the cap.

When the counter exceeds the cap the book is marked `retries-exhausted`
(a status in `.progress.json`), excluded from every resume (`--reconvert`
bypasses, like the done mark), and reported in the run summary. The tier
reads the item-70 page-count cache (`progress.page_counts_for` — cache-first,
probing and persisting misses through the shared `pdfinfo.pdf_page_count`
owner); an unmeasurable book (probe None) gets the smallest-book cap 3 — a
failed probe may be transient (``page_counts_for`` does not cache it) and an
unmeasurable file fails fast anyway, so the benefit of the doubt costs at
most a few quick retries, never the expensive giant-book budget.
"""

from pathlib import Path

# (upper bound inclusive, retry cap) — the size-tiered default policy:
# <250 pp: 3 · 251–500: 2 · 501–1000: 1 · 1001+: 0 (the fall-through).
RETRY_TIERS: tuple[tuple[int, int], ...] = ((250, 3), (500, 2), (1000, 1))


def retries_for_pages(pages: int | None) -> int:
    """Size-tiered retry cap: <250 pp → 3 · 251–500 → 2 · 501–1000 → 1 · 1001+ → 0.

    ``pages=None`` (unmeasured — the probe owner could not open the file)
    gets the smallest-book cap 3: a failed probe may be transient (the
    page-count cache does not keep failed probes), and an unmeasurable file
    fails fast anyway — the benefit of the doubt costs at most a few quick
    retries, never the expensive giant-book budget.
    """
    if pages is None:
        return RETRY_TIERS[0][1]
    for bound, cap in RETRY_TIERS:
        if pages <= bound:
            return cap
    return 0


def resolve_cap(retries: str | int, pages: int | None) -> int:
    """Effective cap for one failure event: fixed `--retries N` or the size tier.

    An int is the fixed override (clamped at 0 — a negative cap is meaningless);
    anything else resolves the size-tiered default against `pages`.
    """
    if isinstance(retries, int):
        return max(0, retries)
    return retries_for_pages(pages)


def record_failure(output_dir: Path, source: Path, pdf: Path, rel_key: str,
                   reason: str, retries: str | int) -> str:
    """Record one terminal failure event (roadmap 88) — the shared owner.

    Called by the CLI's OCR-failure branch (run_state.handle) and the
    EPUB-failure pass (cli.main) — one owner so the two stages cannot drift.
    Resolves the cap (a fixed `--retries N` override needs no probe; `auto`
    resolves the size tier through the item-70 page-count cache, probing and
    persisting misses), then persists the event through
    ``progress.record_retry_failure`` (counter, reason, status, timestamps —
    one lock acquisition). Returns the resulting status ("failed" or
    "retries-exhausted") so the caller can report it.
    """
    from .progress import page_counts_for, record_retry_failure

    pages = None
    if not isinstance(retries, int):  # "auto" — the tier needs a page count
        pages = page_counts_for(Path(output_dir), Path(source), [Path(pdf)]).get(Path(pdf))
    cap = resolve_cap(retries, pages)
    return record_retry_failure(Path(output_dir), rel_key, reason, cap)