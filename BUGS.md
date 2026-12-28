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
- **One bug at a time.** Finish and merge before starting the next.
- **Each bug gets its own working branch** — `fix/B<N>-<slug>` off `main`; squash-merged into `main` when ready, then deleted (docs/git-workflow.md).
- **Exception:** Directly related bugs (same root cause, same file/pass) may share a pass and one branch, stated explicitly.
### Per-Bug Cycle
Understand → Decide → Branch → Fix → Check for new bugs → Test → Squash-merge into main → Delete branch.

### User Interaction
Prompt early on ambiguous specs, missing repro steps, or permission needed.

### Completion
Fix committed; relevant tests pass; new bugs logged.

---

## A. Critical

(empty)

## B. High

- [ ] B26 (7/10). CI `epub-conformance` job — pandoc not actually pinned (the job comment claims environment.lock). `ci.yml` installs pandoc via `apt-get` (Ubuntu resolute ships 3.7.0.2), but `environment.lock` pins 3.11; pandoc 3.7's EPUB writer differs — no `<meta name="cover">`/`properties="cover-image"` for `cover-image` metadata, and `xml:lang` falls back to the runner locale ("C" → OPF-092 errors). Every push since the B15 integration test landed fails `test_cover_embedded_in_epub` (first observed on e244b1a, 2026-12-28 13:50 UTC); the `test` job (lint/mypy/coverage) passes. Repro: `gh run view 52314301289 --log-failed`; compare the apt pandoc version in the install log vs `environment.lock:13-15`. Expected vs actual: CI runs the locked toolchain / apt drift. Decision (2026-12-28): Option 1 — pin pandoc in the job from `environment.lock` (parse the version with awk, fetch the official release tarball, put its bin dir on `$GITHUB_PATH`), replacing the apt install; test assertions unchanged (they assert the locked toolchain's behaviour, verified locally on 3.11).

## C. Medium

(empty)

## D. Low

(empty)

## E. Not bugs (by design / out of scope)

- `cli.py` `live_window = window_count + len(_handle_jobs)` — `_handle_jobs` is appended-only, but it is drained only in the post-loop drain phase, so during the loop it equals exactly "dispatched but unhandled"; the window math uses it only for the printed count. Display-only; not a logic defect.
- `cli.py` EPUB-rebuild branch marks `key` done before the background EPUB job outcome is known — now tracked separately via the `epub_done` key in `.progress.json` (true = built, absent = legacy fallback); `done` still tracks OCR/metadata. Decision (2026-12-27): kept as-is; the `epub_done` key is the new source of truth for EPUB outcomes.

## F. Documentation inconsistencies (docs vs code)

(empty)

