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

- [ ] B1 (4/10) GUI worker `actual_md` path drift — `run()` prefers the pipeline-reported md path (`result.get("path")`) but metadata injection / `_make_epub` still key off `md_path_for()`; if the backend returns a different path the EPUB job may target the stale path while metadata lands in the new one. Repro: patch `run_single_pdf` to return a different `path`. Expected: all downstream steps use the same md path. Decision (2026-12-26): DECIDED — Use md_path_for() everywhere (drop result-path override).

## D. Low

- [ ] B2 (3/10) closeEvent detaches QThread without killing the OCR subprocess — `pdfs-to-epub-gui.py` closeEvent kills EPUB jobs but not the surya/easyocr subprocess; a detached worker keeps running past window close. Repro: start a long OCR, close window. Decision (2026-12-26): DECIDED — Track OCR subprocess handle; kill on closeEvent (short grace) then detach.
- [ ] B3 (2/10) `SETTINGS_FILE` computed at import time in `settings.py` — stale after a cwd change post-import; tests see a stale path. Decision (2026-12-26): DECIDED — Lazy SETTINGS_FILE resolution at call time.
- [ ] B4 (2/10) cli.py epub-rebuild branch increments `count`/`window_count` and prints `[EPUB-REBUILD]` in dry-run mode for PDFs process_pdf would skip anyway (dry-run status `dry-run`), mismatching summary counts. Decision (2026-12-26): DECIDED — Skip epub-rebuild branch entirely in dry-run mode.
- [ ] B5 (2/10) `metadata.py` `inject_metadata` refreshes/writes the `meta.json` sidecar even when front matter exists and injection was skipped — can rewrite sidecars for hand-edited files. Decision (2026-12-26): DECIDED — Only write/refresh meta.json sidecar when injection actually happened.
- [ ] B6 (2/10) `scripts/release.sh` — version sed regex unescaped (dots act as wildcards) and the `"## Unreleased\n"` marker check is brittle. Decision (2026-12-26): DECIDED — Escape version in sed regex; tolerant Unreleased-marker check.

## E. Not bugs (by design / out of scope)

## F. Documentation inconsistencies (docs vs code)

- [ ] B7 (2/10) `requirements.in` pins dev tools (pytest, ruff, coverage) as top-level requirements while `pyproject.toml` puts them in `[project.optional-dependencies] dev`; `requirements.in` omits `surya-ocr` though `setup.sh` installs it. Decision (2026-12-26): DECIDED — Move dev tools to dev extra; align requirements.in; document surya-ocr install.
- [ ] B8 (2/10) Duplicated launchers with different semantics — `launch-gui.command` (byte-identical copy of `.sh`) vs `.sh` vs `.bat` differ in arg handling. Decision (2026-12-26): DECIDED — Make launch-gui.command a thin wrapper over launch-gui.sh.
