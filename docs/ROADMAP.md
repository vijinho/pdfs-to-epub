# ROADMAP — possible future improvements

Ideas for improving the project further, ordered roughly by impact. None of these are committed or promised; they are suggestions to evaluate.

Each section has an alphabetical abbreviation, and each suggestion within that section is numbered in order with a checkbox — tick the box when the change is actually made. The improvements would be referred to as A1 and B2 for example.

[toc]

## B. Features

- [x] 1. (6/10) GUI: drag & drop folders with subfolder preservation. Done: `preserve_folders` setting (default False) — Settings dialog checkbox; `default_settings()`/`validate_settings()` carry it (validated booleans); `ConversionWorker` routes markdown placement, the skip-exists check, and the OCR out-dir through `md_path_for`-equivalent preserved layout (common-ancestor source root = the dragged folder), reusing `epub_path_for` for the EPUB path (same CLI semantics: explicit output → output folder, default → next to source PDF); flat layout unchanged when off. Tests: settings defaults/validation + worker preservation (folder drag with two subfolders) + existing flat-path tests. The GUI flattens subfolders; an option to preserve them (like the CLI) would close the gap.
- [ ] 4. (6/10) `pdfs-to-epub verify`: known-good environment manifest + drift check + rollback. A committed `environment.lock` (or `.environment.yaml`) pins the exact versions of everything that went into the last known-good run — python, conda env, marker-pdf, pypdfium2, torch, pandoc, epubcheck, and (on Linux) the GPU probe result.
  - `pdfs-to-epub setup --snapshot` (or `verify --record`): captures the current verified-working environment into the lockfile. The lockfile is the project's pinned baseline, committed to the repo.
  - `pdfs-to-epub verify`: probes the live environment (via B3's report) and diffs it against the lockfile — reports mismatches (version drift, missing/extra tools, conda env missing). Human-readable table + `--json` for CI gating; exit 0 match, 1 mismatch, 2 partial (optional only).
  - `pdfs-to-epub verify --restore`: rollback to the setup state — reinstall pinned Python deps from the lockfile (`pip install <lockfile>`); for conda/pandoc/epubcheck it prints exact per-platform reinstall commands (no silent sudo). Idempotent; refuses (and exits with a clear message) if the current env is actively mid-run, since restoring mid-conversion would corrupt progress.
  - Lockfile vs lockfile hygiene: commit the lockfile; `--restore` updates it only via explicit `--snapshot`, never silently.
  - Tests: hermetic — monkeypatched probes + temp lockfiles; assert exit codes, drift output, and that `--restore` never touches files outside the lockfile path set.

## C. Robustness

- [x] 2. (4/10) Run epubcheck in CI on a golden sample EPUB. Done: checked-in golden markdown `tests/fixtures/golden.md` (+ a committed tiny PNG asset); CI installs pandoc + pinned EPUBCheck v5.4.0 (pinned URL + sha256 checksum, `sha256sum -c` before use), builds the EPUB from the fixture, and runs `epubcheck` — ERROR/FATAL fails the build. `make_epub` runs epubcheck leniently (warnings only); the CI step is the gate. so RSC-005/RSC-007 regressions (empty dc:subject, broken image refs) are caught automatically.

## D. Technical debt

- [ ] 1. (7/10) Platform abstraction: wrap OS-dependent code in a thin `pdfs_to_epub/platform.py` shim so the backend can be swapped for FreeBSD / macOS / Windows later. Steps:
  - Inventory every OS-specific touchpoint (hardware.py: cgroup paths, nvidia-smi/rocm-smi/amdsmi; conda activation in marker.py/cli.py; bash launchers; pandoc/marker_single subprocess discovery; GUI entry).
  - Create `pdfs_to_epub/platform.py` with thin shim functions: `detect_platform()`, `locate_conda_sh()` / `activate_conda_cmd()`, `locate_tool(name)`, `gpu_mib()`, `total_memory_mib()`, `launcher_name()`, `launcher_command()`. Dispatch on `sys.platform` + `uname` (FreeBSD has neither `sys.platform == "freebsd"` nor `darwin`/`win32` — needs an `os.uname()`-based branch).
  - Move existing Linux logic in unchanged; call sites import from `platform.py`. No Linux behavior change.
  - Add macOS backend (sysctl, `nvidia-smi`/`system_profiler`, `.command` launcher).
  - Add Windows backend (tasklist/PowerShell probing, `.bat` launcher, marker_single under Scripts/) — stub that raises a clear `UnsupportedPlatformError` if untested.
  - Consolidate launchers: one `launch-gui` per OS (or a Python GUI entry choosing the invocation); keep the bash shim working.
  - Unit-test dispatch + per-backend tool discovery with monkeypatched subprocesses; verify Linux output unchanged.
  - Update README/DESIGN/AGENTS.md with a "Platform support" note; mark non-Linux backends experimental.

- [ ] 3. (7/10) Split the GUI monolith. `pdfs-to-epub-gui.py` is ~1257 lines and re-implements orchestration the CLI shares: window-hours enforcement (lines ~936–948, duplicating `cli.py`'s WINDOWS logic), conda activation, background jobs. Extract a shared orchestration/worker layer (window-hours enforcement, conda activation, background jobs); keep the tkinter shell as the thin frontend. (Decided: orchestration only.)
- [ ] 8. (6/10) Pipeline stages as composable chain (Strategy/Template Method). `run_full_pipeline`/`run_single_pdf` inline the OCR → metadata → EPUB sequence with `pipeline == "ocr-only"` branching scattered through the caller; turn the stage list into a small stage chain (`stages = [OcrStage, MetadataStage, EpubStage]`) so "ocr-only"/"full" compose instead of if/else chains, mirroring the existing OCR-backend Strategy pattern.
- [x] 10. (5/10) Typed settings value object (Factory). Done: `parse_settings(settings_file, overrides)` in settings.py — defaults <- settings.yaml <- CLI/GUI overrides (None values skipped, unknown keys ignored), validated via `validate_settings()`; `ocr_backend` is preserved verbatim so `get_backend()` raises on an unknown name (CLI maps that to exit 2). No dataclass. Settings are plain dicts with `settings.get(...)` threaded through `cli.py`, `pipeline.py`, `settings_json`, and the GUI. Validate once via a parsed settings helper (defaults → file → CLI flag) with typed accessors; kills repeated `int(...)`/`float(...)` coercion at every call site. (Decided: parse helper, no dataclass.)
- [x] 11. (5/10) Unified option-resolution facade (Facade). Done: `resolve_context(source_dir, output_dir=None, *, settings_file=None, overrides=None, explicit_output=None, settings=None)` in settings.py — one facade returning a single context dict (settings, backend_name, backend, cores/ram_mb/vram_mb/gpu_name, parallel, dpi, detector_batch_size, keep_markdown, strict_epub, output_dir, explicit_output); lazy imports (settings → ocr/pipeline); consumed by cli.main (flags/env → overrides → ctx; conda + backend warnings + `--setup`/`--version` paths unchanged; exit 2 on unknown backend preserved) and the GUI output-resolution block (same refusal → dialog). GUI `ConversionWorker` unchanged (unified context flows in `settings` via resolve_context). pipeline cli_main keeps its explicit-args contract (`settings_json` unchanged). The backend-resolution chain (CLI flag > settings.yaml > default "marker"), hardware defaults, and output-path resolution are re-implemented independently in `cli.py`, `pipeline.py` (`process_pdf`/`hardware_json`/`settings_json`), and the GUI. A shared resolution helper returns a single options/context object the CLI, GUI, and pipeline all consume. (Decided: shared helper, no new facade module.)

## E. Security

- [x] 3. (4/10) Dependency pinning / audit. Done: `requirements.in` -> `requirements-lock.txt` (pip-compile, exact pins + sha256 hashes); CI audits with `pip-audit` and installs from the lockfile; `pip-audit` added to `dev` extra. Dependencies are `>=` minimums (PyYAML, PySide6, pypdfium2, pytest) with no lockfile or pip-audit in CI — a malicious or compromised upstream release would flow straight into the build. Add a lockfile or hashes + `pip-audit` in CI.
- [x] 4. (4/10) Output path validation. Done: `resolve_output_dir` (shared, in pipeline.py) expands ~, resolves (incl. symlinks) non-existent sub-paths, refuses system/root paths (`/`, `/etc`, `/usr`, `/opt`, `/var`, `/boot`, `/sys`, `/proc`, ...) always; `find_pdfs` skips symlinked dirs (logged) and no longer follows them; `md_path_for`/`epub_path_for`/`process_pdf` validate containment under the output dir; CLI (`main`, `--list`, `--pdf`, `pipeline.main`) and the GUI output resolution route through it; explicit CLI/GUI/pipeline-exit paths refuse with a clean error. `/etc`-style refusal applies to the default `<source>/output` and to explicitly-given paths alike. `settings.yaml`/`--output`/`--output-dir` accept arbitrary paths; `find_pdfs` also follows symlinked dirs. Validate output paths resolve inside the intended tree (and refuse/log path-escapes) — always, not behind a strict-mode flag. (Decided: always log+refuse.)

## F. Out of scope (by design)

- [ ] 1. (8/10) Non-PDF inputs (e.g. DOCX, images) — keep out of scope (no action) — the pipeline is PDF-only.
- [ ] 2. (8/10) Non-EPUB3 output formats — keep out of scope (no action) — EPUB3 is the only deliverable.
