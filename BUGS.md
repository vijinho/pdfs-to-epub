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

(empty)

## C. Medium

(empty)

## D. Low

(empty)

## E. Not bugs (by design / out of scope)

- `cli.py` `live_window = window_count + len(_handle_jobs)` — `_handle_jobs` is appended-only, but it is drained only in the post-loop drain phase, so during the loop it equals exactly "dispatched but unhandled"; the window math uses it only for the printed count. Display-only; not a logic defect.
- `cli.py` EPUB-rebuild branch marks `key` done before the background EPUB job outcome is known — now tracked separately via the `epub_done` key in `.progress.json` (true = built, absent = legacy fallback); `done` still tracks OCR/metadata. Decision (2026-12-27): kept as-is; the `epub_done` key is the new source of truth for EPUB outcomes.

## F. Documentation inconsistencies (docs vs code)

- [ ] B24 (1/10). `gui/app.py` help dialog — EPUB placement line wrong (regression from the B22 fix). The B22 edit changed "EPUBs are saved next to the source PDFs" to "EPUBs are saved into the output folder (default: `output` under the source folder)", but the actual rule (`paths.epub_path_for`; GUI `_epub_path_for` docstring; CLI summary "EPUBs saved to: same folder as source PDF (default)") is: default → EPUB beside the source PDF; explicit output folder → inside it (Markdown goes to the output folder either way). Repro: read `gui/app.py` `_show_help()` vs `paths.py:89-107`. Expected vs actual: help states the real placement rule / wrong default. Decision (2026-12-28): Option 1 — correct the line to "EPUBs are saved next to the source PDF (or into an explicit output folder)". README.md:191 verified CORRECT (same rule) — no change there.
- [ ] B25 (1/10). `docs/design.md` backend paragraph — stale validation claim + incomplete run signature. The paragraph says adding a backend = "one `register_backend` call + a settings-validation entry" (obsolete — `_parse_backend` validates against `available_backends()`, same drift as B18/B20) and lists `run(pdf, output_dir, *, parallel, dpi, cpu_cores, keep_alive, progress_cb)` — missing `page_range` (present in the `OCRBackend` Protocol). Repro: read design.md ~line 166-174 vs `ocr.py` Protocol. Expected vs actual: doc matches the Protocol + registration reality / two stale spots. Decision (2026-12-28): Option 1 — fix both in one pass (validation is automatic; add `page_range` to the signature), consistent with the B18/B20 corrections.

