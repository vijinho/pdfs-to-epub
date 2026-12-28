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

- [ ] B16 (1/10). `docs/design.md` — settings key list stale on `preserve_folders`: says "false — legacy/ignored; layout now always namespaces by source parent", but `settings.py` DEFAULTS is `true` and the setting is honoured (v3.0.0 wired it through paths/pipeline; `docs/settings.md` agrees). Repro: grep `preserve_folders` in design.md vs settings.py. Expected vs actual: doc matches code default + behaviour / doc says false+ignored. Decision (2026-12-28): Option 2 — update the entry to `true` + honoured (mirroring docs/settings.md wording), AND audit the whole key-list paragraph against settings.py DEFAULTS/validate, fixing any other drift found in the same pass (including the `lang` description, cross-checked against the roadmap item 19 findings).
- [ ] B17 (1/10). `docs/refactoring-guide.md` — stale architecture: references the `marker_single`/`marker` module and the GUI monolith entry; both are gone (surya backend, `gui/` package). Repro: read lines 5–7. Expected vs actual: current module names / pre-rename names. Decision (2026-12-28): Option 2 — full refresh: update the stale names (surya backend via the `ocr` registry; current module list incl. the `gui/` package) AND verify the rest of the guide against the current architecture (invariants, allowed changes, process, CLI/GUI framing after the GUI split and helper extraction), fixing any wording that no longer matches reality.
- [ ] B18 (1/10). `ocr.py` module docstring — claims backend resolution has "legacy aliases"; `resolve_backend_name` has no alias table (returns the settings name or `"surya"`, nothing else). Repro: read `ocr.py:11` vs `resolve_backend_name`. Expected vs actual: docstring matches resolution behaviour / docstring promises aliases. Decision (2026-12-28): Option 2 — drop the alias claim from the docstring AND re-verify the rest of the module docstring (inputs/outputs/pipeline-position/adding-a-backend paragraphs) against the current code, fixing any other drift found in the same pass.
- [ ] B19 (2/10). Legacy `surya` conda-env name drift across launchers/docs. `launch-gui.bat` resolves `envs\surya` in all four candidate paths while `constants.CONDA_ENV` and `scripts/lib/env.sh` use `pdfs-to-epub` (missed in the env rename); `docs/conda-env-setup.md:11` says the `pdfs-to-epub` env "does not exist" yet shows its path in the same sentence; `docs/testing.md:60` says "Macs use the legacy `surya` env and rely on the launcher fallback" but `env_resolve_python` has no fallback, and the same file's machine table shows Macs on `envs/pdfs-to-epub`. Repro: compare `launch-gui.bat` env paths + the two doc lines against `env.sh:14`. Expected vs actual: one env name (`pdfs-to-epub`) everywhere / mixed `surya` vs `pdfs-to-epub`. Decision (2026-12-28): Option 1 — rename + align: `launch-gui.bat` resolves `envs\pdfs-to-epub` in all four candidate paths, keeping `envs\surya` as a secondary fallback for legacy installs; align `docs/conda-env-setup.md:11` and `docs/testing.md:60` wording with `env.sh` reality (macOS uses the `pdfs-to-epub` env; no legacy fallback exists).
- [ ] B20 (1/10). `README.md` flag/tool documentation gaps — line 60 claims "(all tools: see `pdfs-to-epub --help`)" but `--help` lists no tools (`--setup`/`--check`/`--info` do); the README documents 12 options while `cli.py` defines ~22 (undocumented: `--lang`, `--calibre`, `--setup`, `--info`, `--list-backends`, `--ocr-backend`, `--check`, `--cleanup`, `--cleanup-dry-run`, `--snapshot`, `--verify`, `--verify-restore`, `--lock`); `docs/user-guide.md` also omits `--info`/`--check`/`--cleanup`/`--cleanup-dry-run`. Repro: diff README options table against `cli.py` add_argument sites. Expected vs actual: every flag documented / gaps. Decision (2026-12-28): Option 1 — full doc sync: fix the `--help` claim; add every missing flag to the README options table (grouped: conversion / backends / environment / maintenance); add the missing rows to the user-guide table. One docs pass over both files, complete coverage.
- [ ] B21 (1/10). `docs/benchmarking.md` results table internally inconsistent — the section header names "SN10HR1B Datasheet_EN.pdf" but every row says "4 PDF(s) in samples"; the wall times (105.6/120.9/256.8/412.5 s) don't match the CHANGELOG v3.1.0 per-file figures for the same sample (11.7/12.8/93.1/19.7/27.8 s); the m1 row is missing from the table but present in the CHANGELOG; the "M1 is the slowest" note contradicts the CHANGELOG (m1 93.1 s vs macmini 27.8 s for pages 1-3). Repro: read the table + CHANGELOG §8 side by side. Expected vs actual: one consistent dataset per table / mixed runs and claims. Decision (2026-12-28): Option 2 — minimal consistency fix: correct the section header to describe the actual run (4-PDF, all pages) and fix or drop the contradictory "M1 is the slowest" note; leave the table data untouched; add a one-line pointer to CHANGELOG §8 for the pages 1-3 numbers.
- [ ] B22 (1/10). `gui/app.py` `_show_help()` — stale settings list: names "window, parallel workers, DPI, output folder" only, omitting `lang`, `ocr_backend`, `keep_markdown`, `preserve_folders`, `calibre`, `strict_epub`, fonts, theme, logs. Repro: open the GUI Help dialog. Expected vs actual: full settings surface / four entries. Decision (2026-12-28): Option 1 — full listing: update the help text to cover the complete settings surface, grouped for readability (e.g. "Settings: running hours, parallel workers, DPI, output folder, language, OCR backend, keep-markdown, preserve-folders, calibre push, strict-epub, fonts, theme, logs").
- [ ] B23 (1/10). `CHANGELOG.md` coverage-floor history gap — the v2.2.2 entry claims CI enforces `--cov-fail-under=65`; both workflows now enforce 60; the reduction was never recorded in any entry. Repro: grep `cov-fail-under` in CHANGELOG vs `.github/workflows/`. Expected vs actual: every floor change recorded / silent 65→60. Decision (2026-12-28): Option 2 — investigate then record: the reduction was made in 677a61f (2026-12-26, "ci: … set coverage gate to CI-measured floor") and never recorded; add a line under ## Unreleased noting the 65→60 reduction, citing 677a61f and the rationale (CI-runners-measured floor ~61.6% vs local ~67%; gate set just under the CI-measured floor, local floor restoration to follow).
