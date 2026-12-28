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
- **One bug at a time.** Finish and commit before starting the next.
- **Exception:** Directly related bugs (same root cause, same file/pass) may share a pass, stated explicitly.
### Per-Bug Cycle
Understand → Decide → Fix → Check for new bugs → Test → Commit.

### User Interaction
Prompt early on ambiguous specs, missing repro steps, or permission needed.

### Completion
Fix committed; relevant tests pass; new bugs logged.

---

## A. Critical

(empty)

## B. High

- [x] B1 (4/10). `verify.py` double definition of `_tool_version` — second definition shadows the first, so `_pandoc_version`/`_epubcheck_version` call it with 2 args → TypeError. `probe_environment()` crashes; `--snapshot` fails (caught → exit 2), `--verify`/`--verify-restore` crash uncaught. Repro: `python -c "from pdfs_to_epub.verify import probe_environment; print(probe_environment())"`. Expected vs actual: dict / TypeError. Decision (2026-12-27): rename the dict-extractor to `_extract_version`.

## C. Medium

- [x] B2 (3/10). `cli.py` — `_wait_for_window` prints via raw `print()`, bypassing the `--json` silencing shim → stdout gets non-JSON noise with `--json --window`. Decision (2026-12-27): thread the `_print` shim through.
- [x] B3 (2/10). `setup.sh` vs `scripts/lib/env.sh` — pandoc treated as advisory NOTE in Step 1 but required by `env_missing` (Step 4 fails setup on pandoc-less machines). Decision (2026-12-27): make pandoc required; fail Step 1 fast with a clear message.
- [x] B4 (2/10). `.github/workflows/release.yml` coverage floor 50 vs CI's 60 — release gate weaker than CI. Decision (2026-12-27): align release.yml to 60.
- [x] B5 (3/10). `tests/helpers.py` — `fake_backend.run` swallows `page_range` kwarg, so page-range behavior is untestable through the fake. Decision (2026-12-27): record `page_range` in the recorded call.

- [ ] B15 (2/10). `epub.py` — cover never embedded in the EPUB: `_pandoc_build` passes `--metadata cover:{cover}`, but pandoc 3.11's EPUB writer keys off `cover-image` (verified in pandoc's EPUB.hs: `lookupMeta "cover-image"` + `epub-cover-image` writer var). Every EPUB ships cover-less despite `cover-<stem>.png` being rendered beside the Markdown (render cost paid, nothing embedded); `make_epub` docstring claims it works. Repro: `unzip -l "samples/output/ONKYO_A-9030_datasheet_EN/ONKYO_A-9030_datasheet_EN.epub" | grep -i cover` → empty, while `cover-ONKYO_A-9030_datasheet_EN.png` exists beside it. Expected vs actual: `text/cover.xhtml` + `<meta name="cover">` + `properties="cover-image"` / nothing at all. Decision (2026-12-28): pass `--metadata cover-image:{cover}`; add a hermetic cmd-capture test and an integration assertion (cover.xhtml + OPF meta inside the zip).

## D. Low

- [x] B6 (2/10). `launch-gui.sh` silently forwards unknown flags to the GUI instead of rejecting (exit 2, like ensure-env.sh). Decision (2026-12-27): default case rejects unknown flags.
- [x] B7 (2/10). `launch-gui.sh` enforce-flag loop execs ensure-env with ALL enforce args in one go; `--check --no-install` relies on last-wins MODE overwrite. Decision (2026-12-27): validate at most one enforce flag.
- [x] B8 (1/10). `pdfs-to-epub.sh` — `ENV_PY="$(bash ensure-env.sh)"` under `set -e` exits silently on ensure-env failure. Decision (2026-12-27): explicit error message + exit 1.
- [x] B9 (1/10). `scripts/release.sh` assumes `.venv/bin/ruff`/`.venv/bin/python` exist — bare error on fresh checkout. Decision (2026-12-27): guard with a readable message.
- [x] B10 (2/10). `pipeline.py:746` — `auto_parallel(detect_vram_mb(), cpu_cores)` omits `ram_mb`, silently skipping low-RAM scaling on CPU-only boxes. Decision (2026-12-27): pass `detect_ram_mb()`.
- [x] B11 (1/10). `tests/test_pages.py:78` — vacuous `assert True` after a no-op `_remap_page_numbers`. Decision (2026-12-27): assert the payload is unchanged.

## E. Not bugs (by design / out of scope)

- `cli.py` `live_window = window_count + len(_handle_jobs)` — `_handle_jobs` is appended-only, but it is drained only in the post-loop drain phase, so during the loop it equals exactly "dispatched but unhandled"; the window math uses it only for the printed count. Display-only; not a logic defect.
- `cli.py` EPUB-rebuild branch marks `key` done before the background EPUB job outcome is known — now tracked separately via the `epub_done` key in `.progress.json` (true = built, absent = legacy fallback); `done` still tracks OCR/metadata. Decision (2026-12-27): kept as-is; the `epub_done` key is the new source of truth for EPUB outcomes.

## F. Documentation inconsistencies (docs vs code)

- [ ] B16 (1/10). `docs/design.md` — settings key list stale on `preserve_folders`: says "false — legacy/ignored; layout now always namespaces by source parent", but `settings.py` DEFAULTS is `true` and the setting is honoured (v3.0.0 wired it through paths/pipeline; `docs/settings.md` agrees). Repro: grep `preserve_folders` in design.md vs settings.py. Expected vs actual: doc matches code default + behaviour / doc says false+ignored. Decision (2026-12-28): update design.md to `true` + honoured.
- [ ] B17 (1/10). `docs/refactoring-guide.md` — stale architecture: references the `marker_single`/`marker` module and the GUI monolith entry; both are gone (surya backend, `gui/` package). Repro: read lines 5–7. Expected vs actual: current module names / pre-rename names. Decision (2026-12-28): update references to surya + `gui/` package.
- [ ] B18 (1/10). `ocr.py` module docstring — claims backend resolution has "legacy aliases"; `resolve_backend_name` has no alias table (returns the settings name or `"surya"`, nothing else). Repro: read `ocr.py:11` vs `resolve_backend_name`. Expected vs actual: docstring matches resolution behaviour / docstring promises aliases. Decision (2026-12-28): drop the alias claim from the docstring.
- [ ] B19 (2/10). Legacy `surya` conda-env name drift across launchers/docs. `launch-gui.bat` resolves `envs\surya` in all four candidate paths while `constants.CONDA_ENV` and `scripts/lib/env.sh` use `pdfs-to-epub` (missed in the env rename); `docs/conda-env-setup.md:11` says the `pdfs-to-epub` env "does not exist" yet shows its path in the same sentence; `docs/testing.md:60` says "Macs use the legacy `surya` env and rely on the launcher fallback" but `env_resolve_python` has no fallback, and the same file's machine table shows Macs on `envs/pdfs-to-epub`. Repro: compare `launch-gui.bat` env paths + the two doc lines against `env.sh:14`. Expected vs actual: one env name (`pdfs-to-epub`) everywhere / mixed `surya` vs `pdfs-to-epub`. Decision (2026-12-28): rename the `.bat` env paths to `pdfs-to-epub` (keep `surya` as a secondary fallback for legacy installs); align conda-env-setup.md + testing.md wording with env.sh.
- [ ] B20 (1/10). `README.md` flag/tool documentation gaps — line 60 claims "(all tools: see `pdfs-to-epub --help`)" but `--help` lists no tools (`--setup`/`--check`/`--info` do); the README documents 12 options while `cli.py` defines ~22 (undocumented: `--lang`, `--calibre`, `--setup`, `--info`, `--list-backends`, `--ocr-backend`, `--check`, `--cleanup`, `--cleanup-dry-run`, `--snapshot`, `--verify`, `--verify-restore`, `--lock`); `docs/user-guide.md` also omits `--info`/`--check`/`--cleanup`/`--cleanup-dry-run`. Repro: diff README options table against `cli.py` add_argument sites. Expected vs actual: every flag documented / gaps. Decision (2026-12-28): fix the `--help` claim; add the missing rows to the README table + user guide.
- [ ] B21 (1/10). `docs/benchmarking.md` results table internally inconsistent — the section header names "SN10HR1B Datasheet_EN.pdf" but every row says "4 PDF(s) in samples"; the wall times (105.6/120.9/256.8/412.5 s) don't match the CHANGELOG v3.1.0 per-file figures for the same sample (11.7/12.8/93.1/19.7/27.8 s); the m1 row is missing from the table but present in the CHANGELOG; the "M1 is the slowest" note contradicts the CHANGELOG (m1 93.1 s vs macmini 27.8 s for pages 1-3). Repro: read the table + CHANGELOG §8 side by side. Expected vs actual: one consistent dataset per table / mixed runs and claims. Decision (2026-12-28): rebuild the table from the recorded runs; keep the pages 1-3 and all-pages results as separate tables.
- [ ] B22 (1/10). `gui/app.py` `_show_help()` — stale settings list: names "window, parallel workers, DPI, output folder" only, omitting `lang`, `ocr_backend`, `keep_markdown`, `preserve_folders`, `calibre`, `strict_epub`, fonts, theme, logs. Repro: open the GUI Help dialog. Expected vs actual: full settings surface / four entries. Decision (2026-12-28): list the full settings surface in the help dialog.
- [ ] B23 (1/10). `CHANGELOG.md` coverage-floor history gap — the v2.2.2 entry claims CI enforces `--cov-fail-under=65`; both workflows now enforce 60; the reduction was never recorded in any entry. Repro: grep `cov-fail-under` in CHANGELOG vs `.github/workflows/`. Expected vs actual: every floor change recorded / silent 65→60. Decision (2026-12-28): note the reduction in Unreleased.
