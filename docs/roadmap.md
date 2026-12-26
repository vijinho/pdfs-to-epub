# ROADMAP — possible future improvements

Work items with no confirmed defect — improvements and optimizations, ordered roughly by impact. None of these are committed or promised; they are suggestions to evaluate.

Each section has an alphabetical abbreviation, and each item within that section is numbered in order with a checkbox and difficulty tag `(N/10)` — `- [ ] 3. (5/10) <title> — <detail>. Decision (YYYY-MM-DD): <chosen fix>.`.
Workflow: propose options with a rank, ask the user, record the Decision line. Lifecycle: tick the box (`- [x]`) and remove the item in the same commit — the done history lives in `CHANGELOG.md`.

Separation from `BUGS.md`: roadmap.md = improvements with no confirmed defect (theme sections). BUGS.md = confirmed defects (severity sections, B-numbers). A roadmap item that fixes an existing bug cross-references the B-number and never re-lists the defect. If an item here is really a confirmed defect, it belongs in `BUGS.md`.

[toc]

## A. Out of scope (by design)

Permanent design decisions — kept for context, not work items.

- Non-PDF inputs (e.g. DOCX, images) — the pipeline is PDF-only. Decision (2026-12-25): no action (by design).
- Non-EPUB3 output formats — EPUB3 is the only deliverable. Decision (2026-12-25): no action (by design).

## B. Improvements

(empty — nothing pending)

Done history lives in `CHANGELOG.md`.

## C. Future work / ideas

- [ ] 7. (7/10) surya backend: incremental/streaming markdown emission. Decision (2026-12-26): no action — surya emits a single pass; deferred.

## D. Future work / ideas — round 2

(empty — all items implemented, see `CHANGELOG.md`)

## E. Future work / ideas — round 3

(empty — all items implemented, see `CHANGELOG.md`)
