# ROADMAP — possible future improvements

Ideas for improving the project further, ordered roughly by impact. None of these are committed or promised; they are suggestions to evaluate.

Each section has an alphabetical abbreviation, and each suggestion within that section is numbered in order with a checkbox — tick the box when the change is actually made. The improvements would be referred to as A1 and B2 for example.

[toc]

## B. Features

- [ ] 1. (6/10) GUI: drag & drop folders with subfolder preservation. The GUI flattens subfolders; an option to preserve them (like the CLI) would close the gap.
- [ ] 2. (8/10) MCP (Model Context Protocol) support. Expose the pipeline as a small MCP server so agentic clients (this project included) can drive it natively instead of shelling out. Sketch the scope in sub-items:
  - Scope: experimental, opt-in — keep the CLI and GUI as the primary frontends; the server is a thin integration layer that reuses `process_pdf`/`load_progress`/`pipeline --json`, never a second pipeline.
  - Entry point: `pdfs-to-epub-mcp` console script, stdio JSON-RPC (or the official MCP SDK), launched as a subprocess by the client.
  - Tools: `list_pdfs(source_dir)`, `dry_run(source_dir, output_dir?)`, `convert(source_dir, output_dir?)`, `status(output_dir)` (progress.json: done/pending/failed counts), `failures(output_dir)` (reasons map), `resume(source_dir, output_dir?)` (failed-but-retryable re-queue).
  - Output: same JSON shapes already produced by `--json` / `pipeline --list` — no new data model.
  - Dependency: keep core `pdfs_to_epub` light (PyYAML stays the only hard dep; MCP SDK behind an optional `mcp` extra or a separate subpackage, mirroring the existing `gui`/`metadata`/`dev` extras in pyproject).
  - Tests: hermetic JSON-RPC harness — no GPU, no pandoc, monkeypatch the pipeline; verify tool parity with CLI `--json` output.
  - Non-goals: no MCP-driven GUI, no streaming OCR progress (CLI/GUI retain the live ETA UX), no multi-PDF parallel orchestration inside MCP.

- [x] 3. (5/10) `pdfs-to-epub setup` (CLI report only; `--fix` and GUI `--gui` button still pending) (alias: `doctor`): check + explain + (opt-in) fix the environment.
  - Verify: python version, conda env `markerpdf` (marker_single), pandoc, epubcheck (optional), pypdfium2 (optional), torch/GPU (optional), per-platform detection (Linux/macOS/Windows/FreeBSD, see D1).
  - Output: a report table (tool | status | version | hint) — human-readable to stdout, `--json` for scripting (reuse the existing `--json` JSON emitter, same shapes as `--detect`/`--settings`).
  - Exit codes: 0 all required present; 1 any required missing; 2 optional missing (warning only). Machine-readable summary for CI.
  - `--fix` (opt-in, default off): idempotent, per-platform install guidance — `pip install` for Python deps, `conda`/apt/brew/choco/pkg guidance for pandoc (no silent sudo), pinned versions from a lockfile. Never modifies settings.yaml, never rewrites PATH; prints exact commands and exits 0.
  - `--gui`: surface the same report in the GUI Settings dialog (a "Check environment" button) reusing the CLI's `setup_report()` — one source of truth, no duplicated probes.
  - Tests: hermetic — monkeypatch `shutil.which`/probes; assert report shape and exit codes.

- [ ] 4. (6/10) `pdfs-to-epub verify`: known-good environment manifest + drift check + rollback. A committed `environment.lock` (or `.environment.yaml`) pins the exact versions of everything that went into the last known-good run — python, conda env, marker-pdf, pypdfium2, torch, pandoc, epubcheck, and (on Linux) the GPU probe result.
  - `pdfs-to-epub setup --snapshot` (or `verify --record`): captures the current verified-working environment into the lockfile. The lockfile is the project's pinned baseline, committed to the repo.
  - `pdfs-to-epub verify`: probes the live environment (via B3's report) and diffs it against the lockfile — reports mismatches (version drift, missing/extra tools, conda env missing). Human-readable table + `--json` for CI gating; exit 0 match, 1 mismatch, 2 partial (optional only).
  - `pdfs-to-epub verify --restore`: rollback to the setup state — reinstall pinned Python deps from the lockfile (`pip install <lockfile>`); for conda/pandoc/epubcheck it prints exact per-platform reinstall commands (no silent sudo). Idempotent; refuses (and exits with a clear message) if the current env is actively mid-run, since restoring mid-conversion would corrupt progress.
  - Lockfile vs lockfile hygiene: commit the lockfile; `--restore` updates it only via explicit `--snapshot`, never silently.
  - Tests: hermetic — monkeypatched probes + temp lockfiles; assert exit codes, drift output, and that `--restore` never touches files outside the lockfile path set.

## C. Robustness

- [x] 1. (3/10) Surface background-EPUB failures in the CLI's `--json` output (`failures` list currently only covers OCR failures; EPUB exit codes are counted in stderr but never reported).
- [ ] 2. (4/10) Run epubcheck in CI on a golden sample EPUB so RSC-005/RSC-007 regressions (empty dc:subject, broken image refs) are caught automatically.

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

- [x] 2. (3/10) Consolidate duplicated conda-activation (cli/marker/GUI consolidated via `pdfs_to_epub/conda.py`; `.sh` launchers still duplicate) / env-discovery logic. The same conda.sh lookup + activate sequence is copy-pasted in `cli.py`, `marker.py`, `pdfs-to-epub-gui.py`, and both `.sh` launchers (4+ copies). One helper (in `platform.py`, see D1) should own it.
- [ ] 3. (7/10) Split the GUI monolith. `pdfs-to-epub-gui.py` is ~1257 lines and re-implements orchestration the CLI shares: window-hours enforcement (lines ~936–948, duplicating `cli.py`'s WINDOWS logic), conda activation, background jobs. Extract a shared `gui_worker`/orchestration layer and keep the tkinter shell thin.
- [x] 4. (4/10) Narrow/log silent `except Exception` swallows. ~39 sites across `hardware.py`, `marker.py`, `cli.py`, `epub.py` (e.g. `hardware.py` VRAM/cgroup probes) silently return 0/None — add debug logging or re-raise where the failure is meaningful.
- [x] 5. (4/10) Make the window-pause interruptible. `cli.py` sleeps up to 24h (`time.sleep(wait_secs)`) — a single uninterruptible sleep blocks shutdown; use a short-sleep loop with signal handling (SIGINT/SIGTERM) so the user can Ctrl-C out.
- [x] 6. (3/10) Coverage tooling (floor 50% — raise toward 60–70 as coverage grows). CI runs pytest but does not enforce or report coverage; add `pytest-cov` with a floor (e.g. 60–70%) so pure-logic modules (`settings`, `eta`, `progress`, `json_utils`) regress loudly.
- [x] 7. (2/10) Stale build artifacts. `build/`, `pdfs_to_epub.egg-info/`, `__pycache__/` are gitignored but present in the tree; make sure clean-tree verification (`git status`) is part of release checklist, or remove tracked copies.

- [ ] 8. (6/10) Pipeline stages as composable chain (Strategy/Template Method). `run_full_pipeline`/`run_single_pdf` inline the OCR → metadata → EPUB sequence with `pipeline == "ocr-only"` branching scattered through the caller; turn the stage list into a small stage chain (`stages = [OcrStage, MetadataStage, EpubStage]`) so "ocr-only"/"full" compose instead of if/else chains, mirroring the existing OCR-backend Strategy pattern.
- [x] 9. (4/10) Progress store as an object (Repository). `progress.py` is free functions that re-load `.progress.json`, mutate, and re-save — `set_status` → `save_progress` → `load_failures` → `save_failures` does three read-modify-write cycles per status flip and risks inconsistency (status dict vs failures map). A tiny `ProgressStore` class mutating one in-memory dict and persisting once closes the bug class and reads cleaner for CLI/GUI.
- [ ] 10. (5/10) Typed settings value object (Factory). Settings are plain dicts with `settings.get(...)` threaded through `cli.py`, `pipeline.py`, `settings_json`, and the GUI. Validate once into a frozen `Settings` dataclass (defaults → file → CLI flag) and expose typed accessors; kills repeated `int(...)`/`float(...)` coercion at every call site.
- [ ] 11. (5/10) Unified option-resolution facade (Facade). The backend-resolution chain (CLI flag > settings.yaml > default "marker"), hardware defaults, and output-path resolution are re-implemented independently in `cli.py`, `pipeline.py` (`process_pdf`/`hardware_json`/`settings_json`), and the GUI. One `resolve_options(source_dir, output_dir, cli_args, settings_file)` facade returns a single options/context object the CLI, GUI, and pipeline all consume.

## E. Security

- [x] 1. (3/10) Shell-string interpolation in conda activation. `cli.py` builds `bash -c f"source {conda_sh} && conda activate {CONDA_ENV} && echo $CONDA_PREFIX"` — a path with spaces/shell metacharacters breaks the command or injects into the shell. Fix: `shlex.quote` the path, or drop the shell entirely (`conda info --base` → `bin/` prepend).
- [x] 2. (7/10) Untrusted content → pandoc (documented untrusted-input stance; pandoc `--strict`/bleach still open). OCR'd Markdown is untrusted input: `sanitize_markdown` is regex-based and best-effort, and OCR output legitimately carries raw HTML (page-anchor spans) that pandoc passes into the EPUB verbatim. A crafted PDF can inject arbitrary HTML into the resulting book. Mitigations: pandoc with HTML filtering/`--strict` strict mode, a real sanitizer (bleach) for the front-matter/title, or a documented "do not trust untrusted PDFs" stance.
- [ ] 3. (4/10) Dependency pinning / audit. Dependencies are `>=` minimums (PyYAML, PySide6, pypdfium2, pytest) with no lockfile or pip-audit in CI — a malicious or compromised upstream release would flow straight into the build. Add a lockfile or hashes + `pip-audit` in CI.
- [ ] 4. (4/10) Output path validation. `settings.yaml`/`--output`/`--output-dir` accept arbitrary paths; `find_pdfs` also follows symlinked dirs. Validate output paths resolve inside the intended tree (or at least log and refuse path-escape) when a strict mode is requested.
- [x] 5. (3/10) Silent background EPUB failures. `cli.py`/GUI/`epub.py` launch EPUB jobs with `stdout=DEVNULL, stderr=DEVNULL` — a failed `pandoc` (or `epubcheck` ERROR) is invisible except via exit codes. Surface exit codes and messages in `--json` output (see C1) rather than swallowing them.

## F. Out of scope (by design)

- [ ] 1. (8/10) Non-PDF inputs (e.g. DOCX, images) — the pipeline is PDF-only.
- [ ] 2. (8/10) Non-EPUB3 output formats — EPUB3 is the only deliverable.
