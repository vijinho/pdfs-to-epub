# BUGS

Tracked in git — working state here; the durable record of fixes is `CHANGELOG.md` (`fix: ...` entries). Each bug gets a unique number (B1, B2, ...) under its severity section, numbered globally.

## Entry Format

- `- [ ] BN (R/10). <title> — <detail>. Repro: <one-liner>. Expected vs actual: <one-liner>. Decision (YYYY-MM-DD): <chosen fix>.`
- R = difficulty 1 (easy) .. 10 (hard), estimated at add time — never re-estimate mid-flight.

## Lifecycle

- Open: `- [ ]`
- Closed: tick the box (`- [x]`) **and** remove the item in the same commit — removal = fixed. Closed items live in `CHANGELOG.md`.

## Workflow

### Scope & Ground Rules
- **One bug at a time.** Do not start work on a second bug until the current one is fully fixed, tested, and committed.
- **Exception:** If a second bug is *directly related* (same root cause, same file, or a regression introduced by the same change), it may be fixed in the same pass — but only after stating the relationship explicitly.

### Per-Bug Cycle
Work through each bug in this exact order:

1. **Understand** — Read the bug report. Confirm you can reproduce it. If you cannot, stop and ask the user for clarification.
2. **Decide** — Propose ranked options to the user, ask for a choice, record the Decision line in the entry.
3. **Fix** — Make the minimal change that resolves the bug. Do not refactor unrelated code in the same edit.
4. **Check for new bugs** — Review the changed code for side effects, regressions, or newly introduced issues. If you find one, note it (do not fix it yet unless it's the related-bug exception above).
5. **Test** — Run the relevant test suite. Confirm the original bug is gone and no existing tests fail.
6. **Commit** — Only after steps 1–5 are complete, commit the fix with a message that names the bug (e.g., `fix(auth): resolve null-pointer in token refresh`).

### User Interaction
- **Prompt early.** The moment you hit a decision point that requires user input (ambiguous spec, multiple valid fixes, missing reproduction steps, permission to proceed, etc.), **stop and ask immediately** with a numbered list of concrete options.
- Do not guess, do not proceed silently, and do not batch multiple questions together. One decision point per prompt.

### Completion
A bug is **done** when:
- The fix is committed.
- All relevant tests pass.
- Any newly discovered bugs are logged (not fixed, unless the related-bug exception applies).

## Separation from `docs/roadmap.md`

BUGS.md = confirmed defects (severity sections, B-numbers); roadmap.md = improvements with no confirmed defect (theme sections). A roadmap item that fixes an existing bug cross-references the B-number and never re-lists the defect.

---

## A. Critical

(empty)

## B. High

- [ ] B10 (R/8). Cross-PDF thread pool reuses `--parallel` as both thread count and inference-worker count — `_workers = max(1, parallel)` threads each calling `process_pdf(..., parallel=parallel, ...)` means `--parallel 8` launches 8 threads x 8 surya inference workers (64 concurrent), defeating the VRAM cap and the documented serial-by-default design. Repro: `pdfs-to-epub --parallel 8 folder/`. Expected vs actual: one inference-worker count (or a separate `--jobs`), actual: parallel^2. Decision (2026-12-26): user approved — add a separate `--jobs` flag for the cross-PDF thread count (default 1); `--parallel` stays the inference-worker count. Fix pending.


## C. Medium

- [ ] B11 (R/6). Run-during-hours window check is bypassed during cross-PDF parallel dispatch — `window_count` and `skipped` are only incremented in `_handle` after the dispatch loop finishes, so `_wait_for_window` during dispatch always sees stale counts and never blocks. Repro: `pdfs-to-epub --window default folder/` with parallel > 1. Expected vs actual: window enforced mid-run, actual: never enforced during dispatch. Decision (2026-12-26): user approved — enforce the window check per dispatch with a live count. Fix pending.


## D. Low


## E. Not bugs (by design / out of scope)

## F. Documentation inconsistencies (docs vs code)


