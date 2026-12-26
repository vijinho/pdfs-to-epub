# BUGS

Tracked in git — working state here; the durable record of fixes is `CHANGELOG.md` (`fix: ...` entries). Each bug gets a unique number (B1, B2, ...) under its severity section, numbered globally.

- `- [ ] BN (R/10). <title> — <detail>. Repro: <one-liner>. Expected vs actual: <one-liner>. Decision (YYYY-MM-DD): <chosen fix>.`
- R = difficulty 1 (easy) .. 10 (hard), estimated at add time — never re-estimate mid-flight.
- Workflow: propose options with a rank, ask the user, record the Decision line.
- Lifecycle: tick the box (`- [x]`) and remove the item in the same commit — removal = fixed. Each item carries a checkbox (`[ ]` open) and an `(N/10)` difficulty tag; closed items live in `CHANGELOG.md`.

Separation from `docs/roadmap.md`: BUGS.md = confirmed defects (severity sections, B-numbers); roadmap.md = improvements with no confirmed defect (theme sections) — a roadmap item that fixes an existing bug cross-references the B-number and never re-lists the defect.

## A. Critical

(empty)

## B. High

(empty)

## C. Medium

(empty — no open Medium bugs)

## D. Low

(empty)

## E. Not bugs (by design / out of scope)

## F. Documentation inconsistencies (docs vs code)
