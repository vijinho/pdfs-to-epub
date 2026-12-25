# CHANGES.md — Changes between releases

**Author:** Vijay Mahrra — [https://github.com/vijinho](https://github.com/vijinho) — vijay@yoyo.org

This file lists the changes between each release of the project.
Each release is a commit on `main` and is tagged with a semantic version
(`vMAJOR.MINOR.PATCH`). When `main` is tagged, a new section is added
here and a tag is created.

Versioning follows [Semantic Versioning](https://semver.org/):

- **MAJOR** — breaking changes (incompatible CLI/GUI/pipeline behavior)
- **MINOR** — new features, backward compatible
- **PATCH** — bug fixes, backward compatible

## Unreleased

- refactor: shared test scaffolding in `tests/helpers.py` (touch_pdf/layout/write_md/settings_file/fake_hw/no_conda/no_epubs/load_gui_module+qapp); tests import it instead of re-defining inline
- refactor: shared `text_utils.clean_text()` in `metadata.py` + `epub.py` (was duplicated HTML-strip/link-strip)
- refactor: settings `_parse_int`/`_parse_bool`/`_parse_str`/`_parse_backend` hoisted module-level (was nested per-function); `cli_settings_json` keeps its loose, no-range-check behavior
- refactor: `cli._setup_report` reuses `hardware_json()` instead of re-probing cores/RAM/VRAM/GPU
- refactor: shared `pipeline.common_ancestor()` for the GUI's source-root computation
- chore: docstrings on every previously-undocumented function (library + nested); rule added to AGENTS.md ("Every code block is documented") and AGENTS.md/TESTING.md (shared-code library rule)

- fix: pipeline skip-check + unconverted filter now use md_path_for (B1)
- fix: _make_ctx md_file doubled path — now output/base/stem.md, matching the marker write path (B2)
- fix: extract_pdf_meta keeps all keys (creationdate/moddate now parse-able; front_matter_for filters) (B3)
- fix: run_marker_single + CLI entry use marker_single_path() (PATH → conda env fallback) (B4)
- fix: process_batch chunk math uses math.ceil + bounds-check so no PDFs are dropped (B5)
- fix: GUI done-status now rc-aware after EPUB wait; cancel kills outstanding EPUB jobs instead of blocking on them (B6+B7)
- fix: pipeline/marker auto-detect uses hardware.auto_parallel()/auto_batch_size(); CLI defaults 0=auto (B8)
- fix: inject_metadata builds front matter via front_matter_for (one date path); sidecar only on real write (B9)
- fix: _make_ctx epub_file derived from epub_path_for (B10)
- fix: conda check_output probes bounded (30-60s); expiry treated as conda-not-found (B11)
- fix: guard int() on SURYA_INFERENCE_PARALLEL/DETECTOR_BATCH_SIZE (B12)
- fix: GUI log path computed once and cached, not re-timestamped per line (B13)
- fix: marker subprocess kill drains stdout + kills the process group (B14)
- docs: GUI cancel-between-files gap documented in DESIGN.md (B15)
- fix: pipeline log uses unconverted count as numerator (B16)
- fix: --verify-restore reads the --settings file (B17)
- fix: pandoc retry classifies retryable vs deterministic, dedupes stderr, skips empties (B18)
- fix: cancelled runs delete intermediary markdowns (only the created ones) (B19)
- fix: GUI flat-mode EPUB path mirrors CLI layout (source-relative parent preserved) (B20)
- fix: ETA computed from done-count carried through file_done signal (B21)
- fix: launch-gui.bat resolves script dir via %~dp0 + env python (B22)
- feat: progress writes are single locked+atomic (flock + tmp rename) (A6)
- feat: launchers exec the env python explicitly (A10)
- feat: GUI flat-mode md_path_for routes through md_path_for (single-stem layout) (A1)
- fix: ruff check clean (import sort, parens, drop unused var)
- docs: trimmed markdown docs (DESIGN.md testing/integration sections -> pointer to docs/TESTING.md; README testing + structure tightened; AGENTS.md tests/structure tightened; CHANGES.md v1.6.0 condensed to bullets; BUGS.md prose tightened)
- docs: new docs/TESTING.md — how to run the suite + how tests are grouped (pure-logic / end-to-end / integration-gated / skip-stubs); README links it from Testing
- docs: DESIGN.md/README.md/USER-GUIDE.md reflect session changes (locked atomic progress writes, env-python launchers, flat-mode layout, rc-aware done status, cancel cleanup, pandoc retry classes, ETA done-count, conda timeouts, env-var int guards, marker process-group kill); AGENTS.md push note (end-user owns push); launch-gui.bat experimental banner restored
- chore: ROADMAP A1–A13 all landed — removed from docs/ROADMAP.md (A6/A10/A1 via commits; A2–A5/A7–A9/A11–A13 via bug fixes)

## v1.6.0 — tagged v1.6.0 (stable branch) (2026-12-24)

- Duplication consolidation: new `pdfs_to_epub/cleanup.py` (`delete_intermediate_markdown`: dedupe folders, rmdir empty parents) shared by CLI + GUI; `DEFAULTS` dict in `settings.py` as the single source of truth (`default_settings()` builds from it); `marker_single_path()`/`ensure_marker_single()` delegate to `conda.find_env_bin()`/`ensure_marker_env()`; `cli.py` `_window_bounds()` delegates to `window_hours.settings_bounds()` and the already-converted count to `md_path_for()`; `ProgressStore` loads via free `load_progress()`/`load_failures()`; stale untracked `build/` and `pdfs_to_epub.egg-info/` removed.
- Test-suite audit: latent correctness fixes (stage-chain `_fake_metadata` injected `{}` via `list.append`; no-op `pytest.raises` in `test_verify.py`; dead `if False` in `test_cli_integration.py`); real sanitize/hardware-cgroup tests moved out of stub files; tautological `test_verify_restore_hint_key_mapping` → real `restore_commands(platform=…)` dispatch tests; 5 duplicated `hardware_json` monkeypatch blocks → one `ctx_env` fixture; 7 stub files merged into `tests/test_stubs.py`; 6 new `parse_pdf_date`/`front_matter_for` tests; style cleanup. Behavior-neutral, test-only.
- Docs: README project-structure block fixed; AGENTS.md slimmed and split (release process moved to CONTRIBUTING.md → "Releases").
- Shared orchestration layer (D3): `window_hours.py` (`in_window` / `seconds_until_open` / `settings_bounds`), `epub_jobs.py` (`make_epub_job` + `EpubJobTracker` — ordered `wait_all()`, timeout→-1, rc-or--1), `conda.ensure_marker_env()` — CLI and GUI delegate to them; PySide6 shell untouched. 24 hermetic tests; 217 passed.
- Platform abstraction (D1): `pdfs_to_epub/platform.py` shim — `detect_platform()` (sys.platform → os.uname()), `locate_conda_sh` / `locate_tool` / `gpu_mib` / `total_memory_mib` / `launcher_name` / `launcher_command`; Windows/FreeBSD raise `UnsupportedPlatformError`. Launchers consolidated (`.command` + `.bat` added). 29 hermetic tests. Linux byte-identical.
- Pipeline stage chain (D8): `pipeline.py` composes OCR → metadata → EPUB as `OcrStage` / `MetadataStage` / `EpubStage` (`StageContext`); `OCR_ONLY_CHAIN` for ocr-only. Byte-identical output; 8 stage-chain tests.
- Environment verification (B4): committed `environment.lock` (YAML) pins the last known-good env (python, conda env, marker-pdf, pypdfium2, torch/CUDA, pandoc, epubcheck, GPU probe). CLI flags: `--snapshot` (atomic write), `--verify` (exits 0 match / 1 required drift / 2 optional-only drift), `--verify-restore` (reinstall hints; refuses while a conversion is pending). GPU probe recorded-but-warn. `--lock` overrides the lockfile path. 15 hermetic tests.
- GUI subfolder preservation (B1): `preserve_folders` setting (default false); settings dialog checkbox; markdown placement/skip-exists/OCR out-dir route through the preserved layout (common-ancestor root; `md_path_for`/`epub_path_for` reused). Flat unchanged when off.
- Shared option-resolution facade + parsed settings (D10/D11): `parse_settings()` (defaults ← yaml ← overrides; unknown keys ignored; `ocr_backend` kept verbatim so a bad name raises → exit 2) and `resolve_context()` in `settings.py` — one options dict with lazy imports; CLI `main()` is a thin consumer; GUI output resolution routes through it.
- Golden EPUB + epubcheck in CI (C2): `tests/fixtures/golden.md` (+ committed PNG); CI installs pandoc + pinned EPUBCheck v5.4.0 (sha256-verified), builds + runs epubcheck — ERROR/FATAL fails the job. Integration-gated test via `pytest -m integration`.
- Output path validation (E4): `resolve_output_dir` (expand `~`, resolve symlinks incl. not-yet-existing paths, refuse system/root dirs) shared by CLI + GUI; `find_pdfs` skips symlinked dirs; Markdown/EPUB paths containment-checked.
- Dependency pinning/audit (E3): `requirements-lock.txt` (exact pins + sha256, via pip-compile); CI audits with pip-audit before installing; CI installs from the lockfile + `pip install -e . --no-deps`; `pip-audit>=2.0` in the `dev` extra.

## v1.5.0 — tagged v1.5.0 (stable branch) (2026-12-24)

- `--setup` flag: `pdfs-to-epub --setup` prints a per-tool environment report (python, conda env/marker_single, pandoc, epubcheck, pypdfium2, torch/GPU) with exit codes 0 (all required present) / 1 (required missing) / 2 (optional missing); `--json` emits the same report machine-readably.
- `pdfs_to_epub/conda.py`: shared conda discovery + activation helper (find_conda_sh / find_env_bin / activate_conda_env) — replaces the copy-pasted lookup in cli.py, marker.py, GUI. Activation uses `shlex.quote` for the source/activate command.
- `pdfs_to_epub/progress.py` now exposes `ProgressStore` — one in-memory dict per output dir, one save() per status flip (was three read-modify-write cycles in set_status).
- CLI `--json` output now includes `epub_failures` and appends EPUB failures to the `failures` list (was: stderr-only count).
- CLI window pause is interruptible: short-sleep loop honoring SIGINT/SIGTERM; exits 130 on Ctrl-C.
- CI: `pytest-cov` with a 50% floor (pure-logic modules well above; total 53%).
- Silent `except Exception` sites now log at debug level (hardware/marker/metadata/settings/pipeline/json_utils).
- Docs: untrusted-input stance for OCR'd Markdown noted in README Limitations; release checklist gained a clean-git-status step.

## v1.4.0 — tagged v1.4.0 (stable branch) (2026-12-24)

- Docs: AGENTS.md streamlined further — merged branch/prefix tables, compacted structure/commands/GUI-headless/deps sections, fixed typo.

- Docs: markdown docs tightened and consolidated — `DESIGN.md` and `ROADMAP.md` moved to `docs/`; README.md, docs/USER-GUIDE.md, AGENTS.md, CONTRIBUTING.md, docs/DESIGN.md made more concise and unambiguous; a single CLI-vs-GUI matrix in DESIGN.md; AGENTS.md gained a docs/*.md update rule and a BUGS.md/CHANGES.md bridge rule; ROADMAP items carry difficulty tags (x/10).

- OCR backend abstraction: `pdfs_to_epub/ocr.py` — `OCRBackend` interface + registry + factory. The pipeline, CLI and GUI resolve the backend once and dispatch through it, so marker/Surya is no longer hard-wired. `marker.py` gained `MarkerBackend` (env vars, command, progress parsing, output layout, timeout, conda-env lookup all owned there); `run_marker_single` kept as a compatible alias. CLI gains `--ocr-backend` (default: settings.yaml `ocr_backend`, else `marker`); GUI gains an OCR backend dropdown in the settings dialog. Unknown backend name fails fast (exit 2). `settings.yaml` supports `ocr_backend` (validated against registered names). Tests: `tests/test_ocr_backend.py` (factory, dispatch via fake backend, settings round-trip).

- Linting/formatting: `ruff` configured in pyproject.toml (E,F,I,UP,B,RUF,FURB; `E501` and ambiguous-unicode rules ignored), wired into a new CI workflow alongside shellcheck and pytest; `dev` extra now includes ruff. Ruff findings fixed, including a real bug in `front_matter_for` (`date` local shadowed `datetime.date`, causing UnboundLocalError when PDF metadata date was missing).

- Hardware detection now honors cgroup limits — CPU cores and RAM are read from cgroup v2 (`cpu.max` / `memory.max`) or v1 (`cpu.cfs_quota_us` / `cpu.cfs_period_us`, `memory.limit_in_bytes`) when present, falling back to host `os.cpu_count()` / `/proc/meminfo`. The cgroup root is overridable via `PDFS_TO_EPUB_CGROUP_ROOT` for testing.

- GUI: background EPUB jobs — the worker spawns `python3 -m pdfs_to_epub.epub` per PDF (like the CLI) and waits for them after the loop, logging each `[EPUB ✓]` / `[EPUB ✗]`. Strict EPUB failures are surfaced the same way.
- GUI: per-file progress — `run_marker_single` streams marker_single's output; each page token parses to a 0..1 fraction emitted as a `file_progress` signal, driving the per-file bar.
- CLI: `--strict-epub` flag (and `strict_epub` setting) — epubcheck ERROR/FATAL lines fail the EPUB job instead of being logged as warnings.
- ETA: `pdfs_to_epub/eta.py` — rolling-average ETA + formatting, unit-tested; GUI uses it instead of the inline math.
- `pdfs_to_epub/pipeline.py` main now uses argparse (was hand-rolled argv parsing).
- `metadata.py` is the single source of PDF metadata extraction; `extract_pdf_meta.py` is a thin YAML-printing shim. Dead `figures.json` sidecar dropped.
- GUI EPUB path uses the shared `epub_path_for` rule (explicit output → output folder; default → next to source PDF).
- Tests: pandoc-backed golden test for sanitize_markdown → make_epub (integration-gated); real ETA tests.
- Docs: `docs/USER-GUIDE.md` (batch conversion, GUI usage, troubleshooting FAQ).
- Docs: DESIGN.md/README.md updated for all of the above.


- Docs: DESIGN.md rewritten as English pseudo-code; CLI design section updated to current behavior (settings-based window, recursive Markdown layout, dry-run, background EPUB jobs for already-converted files). AGENTS.md: new rules — DESIGN.md must stay pseudo-code, and CLI/GUI changes must update DESIGN.md in the same change.

## v1.3.0 — tagged v1.3.0 (stable branch) (2026-12-24)

- EPUB: epubcheck errors are non-fatal — once pandoc generates the EPUB, any epubcheck ERROR/FATAL/WARNING is logged as warnings and ignored (never surfaced as a build failure).

- GUI: estimated time remaining — the worker timestamps each file (`file_done` signal); the GUI keeps the last 5 durations and shows a rolling-average ETA next to the overall bar (`ETA: ~N min (~Xs/file)`), plus muted/amber/green/red per-file color coding.
- GUI: failed-files listing — worker captures errors from `run_single_pdf` and emits `failed(path, reason)`; `progress.py` records a `failures` map (path → reason) in `.progress.json`; the GUI shows a "Failed (n)" list with reasons and a "Re-queue Failed" button that resets selected (or all) failed files to pending for retry.
- GUI: ETA/failed-files work wired to tests — `tests/test_progress.py` (failures map round-trip) and `tests/test_gui_worker.py` (elapsed timing, failed signal, exception capture).

- Bugs: `inject_metadata` omits empty `author`/`subject`/`creator` front-matter keys (empty `dc:subject` made every OCR'd EPUB fail epubcheck RSC-005).
- Bugs: `pipeline --pdf` now exits 1 when the per-PDF OCR fails (was always 0).
- Bugs: `python3 -m pdfs_to_epub.metadata` no longer emits a RuntimeWarning — `metadata` import made lazy in `__init__.py`.
- Bugs: `make_epub` now calls `sanitize_markdown` — collapses empty-src images (`![alt]()`) into italic alt text, moves empty page-anchor spans out of headings into standalone HTML blocks, strips empty `subject`/`author`/`creator` front-matter keys. Real OCR'd manual rebuilt: epubcheck 0 errors.
- Bugs: installed package metadata was stale (1.2.0 vs pyproject 1.3.0) — reinstalled as editable, `--version` now reports 1.3.0.
- CLI: now honors `running_hours_enabled`/`start_hour`/`stop_hour` from settings.yaml (wrap-midnight aware) when `--window` is left at default; `cli_settings_json` exports the hours keys.

- Tests: main-program integration tests — CLI `main()` (dry-run JSON summary,
  converted/failed/skipped, keep_markdown, progress file), GUI `ConversionWorker`
  (skip/done/failed, signals, resume), `run_pipeline` counting — with the OCR
  subprocess monkeypatched out. Real OCR stays manual; the `integration`
  pytest marker is registered but intentionally empty.

- Tests: real tests for the pure-logic library modules (settings,
  json_utils, progress, hardware auto-detect thresholds, metadata injection,
  pipeline path computation / dry-run / skip) plus explicit `pytest.skip`
  stubs with documented reasons for the GPU/subprocess-bound functions
  (`marker`, `epub`, pipeline orchestration, CLI main, hardware probes,
  `extract_pdf_meta`). Adds `[tool.pytest.ini_options]` and an AGENTS.md
  "Tests" rule (every library function must have at least a stub).

- GUI: font selector — variable-width sans (Sora) and fixed-width mono
  (Intel One Mono) families, with fallback to the platform default when a
  family is unavailable. Sora and Intel One Mono TTFs are bundled in
  `assets/fonts/` under the SIL OFL 1.1 (`OFL.txt` included, attribution in
  README); loaded via `QFontDatabase.addApplicationFont` at startup. Two
  combos + live preview in the Settings dialog (default `Sora` / `Intel One
  Mono`). `font_sans` / `font_mono` persist to `settings.yaml`.

- GUI: light/dark theme toggle — a header button (`☀ Light` / `🌙 Dark`)
  flips between two themes immediately and persists `theme` to `settings.yaml`
  (default `dark`). Both themes are built from a single color dict; inline
  styles (info bar, drop zone, drop label, current-file label, log console)
  are re-applied on toggle.

- CLI: new `--json` flag — emits a machine-readable JSON summary to stdout
  (`total`/`converted`/`skipped`/`failed`/`window_count` + per-PDF status +
  failures list) for scripting. Human-readable output is suppressed; warnings
  go to stderr.
- Shared JSON helpers in `pdfs_to_epub/json_utils.py` (`load_json` / `save_json` /
  `emit_json`), used by `progress.py`, `pipeline.py`, and the CLI.
- GUI: the "Keep markdown files?" yes/no end-of-run popup is replaced by a
  "Keep intermediary markdown files" checkbox on the settings panel (default
  keep). The CLI honors the same `keep_markdown` setting — intermediary
  Markdown created this run is deleted when the checkbox is off.
- Crash-resume: a `.progress.json` file in the output folder records each PDF's
  status (`pending`/`done`/`failed`). On resume, PDFs marked `done` are skipped
  entirely; PDFs marked `failed` or `pending` are retried; PDFs with no status
  fall back to the Markdown-existence check. Applies to both GUI and CLI.

## v1.2.0 — tagged v1.2.0 (stable branch) (2026-12-23)

- Package: `lib/` renamed to `pdfs_to_epub/` and made installable via `pyproject.toml`
  (`pip install .`). The CLI is now a console script (`pdfs-to-epub`) backed by
  `pdfs_to_epub/cli.py` — conda activation, window-pausing, and background EPUB
  jobs moved from bash into Python. `pdfs-to-epub.sh` is a thin Bash shim.
  Version is read from package metadata (git fallback for dev).
- Settings: default settings file is now `~/.config/pdfs-to-epub/settings.yaml`
  (repo checkout `settings.yaml` is used as a dev fallback).
- GUI: pause/resume for the active job — the Convert button toggles between
  "▶ Convert" (idle, queue non-empty), "Processing…" (running; click pauses),
  and "▶ Resume" (paused; click resumes). Pause is between files only; cancel
  still works during pause. The button reverts to "Convert" when the queue is
  ready and the job is not running.
- Docs: added a "Stalled / looping agents" rule to `AGENTS.md` — when an agent is blocked by a repeating condition, it must stop, describe what was tried, suggest a fix, and prompt the user (cancel/undo, attempt fix, or do nothing further) instead of looping.
- Docs: added a rule to `AGENTS.md` requiring GUI changes to be reflected in `DESIGN.md` in the same change.

- CLI: new `--settings <path>` option — specify the settings.yaml file to read
  defaults from (default: `<repo>/settings.yaml`).
- Both CLI and GUI now use `settings.yaml` for default values (parallel, DPI,
  detector batch size, output folder). The file was renamed from
  `pdfs-to-epub-gui-settings.yaml` to `settings.yaml`. CLI precedence:
  CLI option > environment variable > `settings.yaml` > auto-detection.
- CLI: orchestration moved from bash into `lib/pipeline.py` (shared with the GUI).
  `pdfs-to-epub.sh` is now a thin wrapper — conda activation, window-pausing, and
  background EPUB jobs only. Hardware detection delegated to `lib/hardware.py`
  (with fixes: VRAM parsing, CPU model, GPU vendor detection).
- CLI: new options `--dry-run` (print planned actions without converting),
  `--verbose` (extra debug output), and `--version` (print version and exit).
- CLI: default processing window changed from `default` (00:00–06:59) to `off`
  (no pause) — conversion begins immediately unless `--window` is explicitly
  specified. `default` and `economy7` remain available via `--window`.

## v1.0.0 — tagged v1.0.0 (stable branch) (2026-12-22)

**Initial release to GitHub:**

- `pdfs-to-epub.sh` — main Bash script (PDF → Markdown → EPUB pipeline)
- `pdfs-to-epub-gui.py` — PySide6 desktop GUI (drag & drop, settings dialog, EPUB pipeline)
- `launch-gui.sh` — launches the GUI with the `markerpdf` conda env
- `lib/extract_pdf_meta.py` — PDF metadata → YAML front matter helper
- `README.md`, `AGENTS.md`, `CONTRIBUTING.md`, `DESIGN.md` — docs
- `LICENSE` — MIT license
- `.gitignore`, `.gitattributes` — repo hygiene
