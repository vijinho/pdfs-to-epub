# CHANGES.md — Changes between stable versions

**Author:** Vijay Mahrra — [https://github.com/vijinho](https://github.com/vijinho) — vijay@yoyo.org

This file lists the changes between each stable version of the project.
Each stable version is a commit on the `stable` branch (the "known-good"
snapshot) and is tagged with a semantic version (`vMAJOR.MINOR.PATCH`).
When the `stable` branch is updated, a new section is added here and a new
tag is created.

Versioning follows [Semantic Versioning](https://semver.org/):

- **MAJOR** — breaking changes (incompatible CLI/GUI/pipeline behavior)
- **MINOR** — new features, backward compatible
- **PATCH** — bug fixes, backward compatible

## Unreleased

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
