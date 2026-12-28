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
- **Doc drift is a bug too.** Docs-vs-code inconsistencies found during any work go under §F (name the stale surface with file:line and the code fact it contradicts) — or are fixed directly in the same commit. The fix updates the stale doc in the same commit (AGENTS.md §Docs maintenance).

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

(empty)

## C. Medium

(empty)

## D. Low

- [ ] B29 (2/10). keep_markdown truthy parsing inconsistent between the two settings views — `settings.validate_settings` coerces `keep_markdown` via `_parse_bool`/`check_bool` (truthy tokens true/yes/1/on; unparseable string → False), while `settings.cli_settings_json` inlines a different rule (falsy tokens false/no/0/off; unparseable string → True). Repro: settings.yml with `keep_markdown: bogus` — `validate_settings` says False, `cli_settings_json` says True. Expected vs actual: one settings value, one answer — the two views disagree on unparseable strings (and on non-bool truthy values like `42`). Decision (2026-12-28): unify `cli_settings_json` onto `_parse_bool` — `check_bool` is the canonical owner for every other boolean key; the JSON view's unparseable-string result flips True→False to match (no test pins the old JSON-view behaviour).
- [ ] B30 (2/10). GUI `_repopulate_failed` hardcodes `preserve_folders=True` — `gui/app.py` passes `True` to `deliverables_ok` regardless of the `preserve_folders` setting, while `ConversionWorker` places md/epub per the setting. Repro: `preserve_folders: false` + a nested source PDF (src/a/b.pdf) marked failed whose deliverables exist at the flat layout → the Failed listing keeps it at run start even though both deliverables are present. Expected vs actual: the Failed re-population should validate against the layout the worker writes (setting-driven), so stale failures are dropped. Decision (2026-12-28): pass `bool(self.settings.get("preserve_folders", True))` to `deliverables_ok`.
- [ ] B31 (2/10). "already converted" md-existence rule inconsistent — `pipeline.process_pdf` treats any existing md (incl. zero-byte) as converted, while the CLI's "Already converted" count and `progress.resolve_resume`/`reconcile_progress` require non-empty (`md_exists_nonempty`); `pipeline.run_pipeline`'s skip-count and unconverted filter also use `.exists()`. Repro: a zero-byte `<stem>/<stem>.md` (crash mid-write) — the resume path treats it as untracked, but `process_pdf` returns "skipped", so the CLI launches an EPUB-REBUILD from the empty markdown instead of re-OCRing. Expected vs actual: one rule everywhere — non-empty md = converted (the documented resume semantics in docs/design.md). Decision (2026-12-28): use `md_exists_nonempty` in `process_pdf` and in `run_pipeline`'s two checks; a zero-byte md now re-runs OCR instead of skip/rebuild.

## E. Not bugs (by design / out of scope)

- `cli.py` `live_window = window_count + len(_handle_jobs)` — `_handle_jobs` is appended-only, but it is drained only in the post-loop drain phase, so during the loop it equals exactly "dispatched but unhandled"; the window math uses it only for the printed count. Display-only; not a logic defect.
- `cli.py` EPUB-rebuild branch marks `key` done before the background EPUB job outcome is known — now tracked separately via the `epub_done` key in `.progress.json` (true = built, absent = legacy fallback); `done` still tracks OCR/metadata. Decision (2026-12-27): kept as-is; the `epub_done` key is the new source of truth for EPUB outcomes.

## F. Documentation inconsistencies (docs vs code)

Home for doc-vs-code drift: each entry names the stale surface (file:line) and the code fact it contradicts. Fixed by updating the doc — in the same commit as the finding when trivial, otherwise via its own `fix/` branch. Audit checklist: AGENTS.md §Docs maintenance. Verified against the code, never against other docs.

(empty)

