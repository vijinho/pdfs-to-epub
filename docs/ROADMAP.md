# ROADMAP — possible future improvements

Work items with no confirmed defect — improvements and optimizations, ordered roughly by impact. None of these are committed or promised; they are suggestions to evaluate.

Each section has an alphabetical abbreviation, and each item within that section is numbered in order with a checkbox and difficulty tag `(R/10)` — `- [ ] 3. (5/10) <title> — <detail>. Decision (YYYY-MM-DD): <chosen fix>.`
Workflow: propose options with a rank, ask the user, record the Decision line. Lifecycle: when a fix lands, tick the box and remove the item in the same commit — the done history lives in `CHANGES.md`.

Separation from `BUGS.md`: ROADMAP.md = improvements with no confirmed defect (theme sections). BUGS.md = confirmed defects (severity sections, B-numbers). A roadmap item that fixes an existing bug cross-references the B-number and never re-lists the defect. If an item here is really a confirmed defect, it belongs in `BUGS.md`.

[toc]

## A. Correctness & reliability (from 2026-12-24 code review)


## F. Out of scope (by design)

- [ ] 1. (8/10) Non-PDF inputs (e.g. DOCX, images) — keep out of scope (no action) — the pipeline is PDF-only. Decision (2026-12-25): no action (by design).
- [ ] 2. (8/10) Non-EPUB3 output formats — keep out of scope (no action) — EPUB3 is the only deliverable. Decision (2026-12-25): no action (by design).
