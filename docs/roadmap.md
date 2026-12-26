# ROADMAP — possible future improvements

Last reviewed: 2026-12-26 — all items decided (build)

Work items with no confirmed defect — improvements and optimizations, ordered roughly by impact. None are committed or promised; suggestions to evaluate.

## Entry Format

- `- [ ] N. (R/10) <title> — <detail / motivation>.`
- R = difficulty 1 (easy) .. 10 (hard), estimated at add time — never re-estimate mid-flight.
- N is a global sequential number (1, 2, 3, …) shared across all sections.

## Lifecycle

- **Open:** `- [ ]`
- **Done:** tick the box (`- [x]`) and remove the item in the same commit — removal = shipped. Closed items live in `CHANGELOG.md` (`feat: ...` or `perf: ...` entries).
- **Rejected / out of scope:** move to section A with a Decision line. Do not delete.
- **Escalated to a bug:** if working on a roadmap item uncovers a confirmed defect, file it in `BUGS.md` with a B-number and cross-reference it here. The roadmap item stays open (or is closed if the fix was the whole point).

## Workflow

### Scope & Ground Rules
- **One item at a time.** Do not start work on a second roadmap item until the current one is fully implemented, tested, and committed.
- **No scope creep.** A roadmap item covers exactly what its title and detail describe. If the work expands, split it into a new item.
- **No bug-fixing in disguise.** If the "improvement" is actually a confirmed defect, file it in `BUGS.md` instead.

### Per-Item Cycle
Work through each item in this exact order:

1. **Understand** — Read the item. Confirm the motivation is still valid and the approach is feasible. If blocked, stop and ask the user.
2. **Decide** — Propose ranked options to the user, ask for a choice, record the decision in the entry (append `Decision (YYYY-MM-DD): <chosen approach>.`).
3. **Implement** — Make the change. Keep it focused; do not refactor unrelated code in the same edit.
4. **Check for new issues** — Review the changed code for side effects, regressions, or newly introduced bugs. If you find one, file it in `BUGS.md` (do not fix it here unless it's a direct regression of this item's change).
5. **Test** — Run the relevant test suite. Confirm the improvement works and no existing tests fail.
6. **Commit** — Only after steps 1–5 are complete, commit with a conventional message (e.g., `feat(docker): add docker-compose.yml for one-command setup`).

### User Interaction
- **Prompt early.** The moment you hit a decision point that requires user input (ambiguous scope, multiple valid approaches, missing context, permission to proceed), **stop and ask immediately** with a numbered list of concrete options.
- Do not guess, do not proceed silently, and do not batch multiple questions together. One decision point per prompt.

### Completion
A roadmap item is **done** when:
- The implementation is committed.
- All relevant tests pass.
- Any newly discovered bugs are filed in `BUGS.md`.

## Separation from `BUGS.md`

| | `BUGS.md` | `ROADMAP.md` (this file) |
|---|---|---|
| Contains | Confirmed defects | Improvements with no confirmed defect |
| Numbering | B1, B2, … (global) | 1, 2, 3, … (global) |
| Severity sections | Yes (A–E) | No — ordered by impact |
| When to file | A reproducible defect exists | An improvement is desired but nothing is broken |

A roadmap item that fixes an existing bug cross-references the B-number and never re-lists the defect.

---

## A. Out of scope (by design)

Permanent design decisions — kept for context, not work items.

- Non-PDF inputs (e.g. DOCX, images) — the pipeline is PDF-only. Decision (2026-12-25): no action (by design).
- Non-EPUB3 output formats — EPUB3 is the only deliverable. Decision (2026-12-25): no action (by design).
- Real-time / streaming OCR — surya emits a single pass; batch-first is the design. Decision (2026-12-26): no action (by design).
- Windows — pipeline is POSIX-only; `platform.py` raises `UnsupportedPlatformError` deliberately. Decision (2026-12-26): no action (by design), revisit only with a real need.
- DRM / protected PDFs — not supported, no plan. Decision (2026-12-26): no action (by design).

## B. Improvements

- [ ] 1. (4/10) Docker / `docker-compose.yml` — `marker-pdf` + `pandoc` + `torch` is a painful manual install. Decision (2026-12-26): DECIDED — build it.
- [ ] 2. (5/10) CI pipeline — GitHub Actions running ruff + pytest + the gui smoke test on push/PR (currently only the release gate runs ruff/pytest locally). Decision (2026-12-26): DECIDED — build it.
- [ ] 3. (4/10) Parallel OCR via surya workers — surya is currently invoked serial per-PDF; a work queue across `parallel` would cut wall-clock for many-PDF batches. Decision (2026-12-26): DECIDED — build it.
- [ ] 4. (3/10) Progress/logging viewer — live tail of the run's `progress.json`/log in a TUI or small web view (debugging long batches currently means reading files). Decision (2026-12-26): DECIDED — build it.
- [ ] 5. (3/10) EPUB validation harness — `verify.py` exists; add a conformance suite (epubcheck) in CI so broken output fails early. Decision (2026-12-26): DECIDED — build it.
- [ ] 6. (3/10) GUI polish — closeEvent kills EPUB jobs but not the OCR subprocess (cross-ref BUGS.md B2); unify launcher scripts (BUGS.md B8). Decision (2026-12-26): DECIDED — build it.
- [ ] 7. (2/10) `requirements.in` ↔ `pyproject.toml` alignment — move dev tools to the dev extra only, drop duplicate pins (cross-ref BUGS.md B7). Decision (2026-12-26): DECIDED — build it.
- [ ] 8. (2/10) Coverage gate — enforce `--fail-under` in CI so the ~306-test suite can't silently degrade. Decision (2026-12-26): DECIDED — build it.
