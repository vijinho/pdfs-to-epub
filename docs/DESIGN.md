# DESIGN — pdfs-to-epub pipeline

**Author:** Vijay Mahrra — [https://github.com/vijinho](https://github.com/vijinho) — vijay@yoyo.org

The project consists of two implementations of the same pipeline:
- **CLI** (`pdfs-to-epub` console script, `pdfs_to_epub/cli.py`) — a Python entry point: conda activation, window-pausing, and background EPUB jobs. All pipeline orchestration lives in `pdfs_to_epub/pipeline.py` (shared with the GUI). `pdfs-to-epub.sh` is a thin Bash shim that activates the conda env and calls the console script (or `python3 -m pdfs_to_epub.cli` as a fallback).
- **GUI** (`pdfs-to-epub-gui.py` + `launch-gui.sh`) — a PySide6 desktop application.

This document is written in plain English pseudo-code (no programming language).
Read the **Overview** first; the **Appendix** carries the full detail.

---

## Overview

**Goal:** Convert PDFs into Markdown + EPUB3 books, fully automated.

**External tools:** `marker_single` (Surya) → PDF → Markdown (OCR); `pandoc` → Markdown → EPUB3; `pypdfium2` → PDF metadata; `epubcheck` (optional) → EPUB validation; `conda` (optional) → env activation; `torch` (optional) → GPU acceleration.

**Key constraint:** EPUB is the only deliverable shown to the user; Markdown is intermediate.

**The pipeline, in plain words:**

```
Start
  → read the command-line arguments (or launch the GUI)
  → activate the conda environment (marker backend only — if the engine is not already available)
  → detect the hardware (CPU / RAM / GPU) and fill in sensible defaults
  → check the requirements (print yes/no for each dependency)
  → resolve the source folder and the output folder
  → for each PDF, in sorted order:
        if the Markdown file already exists:
          skip the OCR (but the CLI still rebuilds the EPUB)
        else:
          run the selected OCR backend       (OCR → Markdown)
          inject the PDF metadata    (YAML front matter)
          build the EPUB
  → print a summary
```

PDFs are processed **serially** to keep GPU memory predictable.

**CLI vs GUI at a glance:**

| Aspect | CLI | GUI |
|--------|-----|-----|
| Output layout | Markdown `<output>/<rel>/<base>/<base>.md` (or `<source>/output/...` default); EPUB next to Markdown (explicit output) or next to source PDF (default). Skip-check + `unconverted` filter compute the same `<output>/<rel>/<stem>/<stem>.md` via `md_path_for` | Markdown `<output>/<base>/<base>.md` (flat — single stem) or `<output>/<rel>/<base>/<base>.md` (preserve_folders); EPUB next to Markdown (explicit output) or next to source PDF (default) |
| EPUB job | Background process | Background process (worker thread) |
| Window pause | `wait_for_window` sleeps until the window next opens | Warning dialog (no sleep) |
| Crash-resume | `.progress.json` per output folder | Same file, same rule |
| Settings | Shared `settings.yaml` (CLI reads for defaults; GUI edits + persists) | `settings.yaml` |
| PDF discovery | Directory scan (recursive, sorted) | Drag & drop / folder selection |
| Error handling | `|| true` tolerant; failures logged | Signals emitted; failures logged |
| Intermediate files | `keep_markdown: false` deletes this run's Markdown | Same (checkbox, default keep ✅) |
| File list / pause-resume | N/A | List widget (extended selection); Convert button toggles pause/resume (between files) |
| JSON output | `--json` → machine-readable summary | N/A |

---

## Appendix — detailed design

### Versioning

The project uses [Semantic Versioning](https://semver.org/): `vMAJOR.MINOR.PATCH`.
Each release is tagged on `main`. Changes are tracked in `CHANGES.md`.

### Linting & CI

`ruff` (config in `pyproject.toml`) enforces style/imports/bug-pattern rules; CI runs ruff, shellcheck over `*.sh`, and pytest. Lint runs in the `dev` extra.

### Hardware auto-detection

Detected via: CPU cores and RAM (cgroup v2 `cpu.max` / `memory.max` or v1 `cpu.cfs_quota_us` / `memory.limit_in_bytes` when the process is inside a constrained cgroup, falling back to host core count and `/proc/meminfo`), GPU memory (NVIDIA/AMD monitoring tools).

**Auto-detected defaults** (only when not set by the CLI/env var):

| Parameter | Threshold | Value |
|-----------|-----------|-------|
| `SURYA_INFERENCE_PARALLEL` | ≥ 16 GB VRAM | 8 |
| | ≥ 8 GB VRAM | 4 |
| | ≥ 4 GB VRAM | 2 |
| | no GPU | the smaller of (CPU cores, 4) |
| `DETECTOR_BATCH_SIZE` | ≥ 16 GB VRAM | 64 |
| | ≥ 8 GB VRAM | 48 |
| | ≥ 4 GB VRAM | 32 |
| | no GPU, ≥ 16 GB RAM | 32 |
| | no GPU, ≥ 8 GB RAM | 16 |
| | no GPU, < 8 GB RAM | 8 |
| `OMP_NUM_THREADS` / `MKL_NUM_THREADS` / `OPENBLAS_NUM_THREADS` | — | all cores |

Explicit CLI options, settings, and existing environment variables take precedence.

**Note (as of 2026-12-25):** the table above is what `hardware.auto_parallel()` / `auto_batch_size()` return — and it is what the live conversion path uses (`pipeline.py` `run_pipeline` and the standalone `marker.py` main() route auto-defaults through these helpers; `cli.py` main defaults `--parallel` / `--detector-batch-size` to 0 = auto). `cli.py` does not override the auto values with fixed 4/64 anymore. `hardware_json()` (`--detect`, verify report) reports the same.

### OCR backend abstraction

The pipeline never calls `marker_single` (or any other OCR engine) directly.
It resolves an `OCRBackend` from the factory in `pdfs_to_epub/ocr.py` and calls
`backend.run(...)`. Resolution order: CLI `--ocr-backend` flag >
`settings.yaml` `ocr_backend` key > `marker` (default). Unknown names fail fast
with a clear error (exit 2).

`ocr.py` exposes the interface (`is_available()`, `run(pdf, output_dir, *,
parallel, dpi, detector_batch_size, cpu_cores, keep_alive, progress_cb)`),
a registry (`register_backend` / `get_backend` / `available_backends`), and the
named factory. Built-in backend: `marker` (`marker.py`, `MarkerBackend`) — owns
the `SURYA_*`/`DETECTOR_BATCH_SIZE` env vars (values are parsed with `int()` guarded — an unparsable value warns and falls back to auto instead of crashing), the `marker_single` command, `i/n`
progress parsing, the `<out>/<stem>/<stem>.md` layout, the 1h timeout (on expiry the process group is killed via `killpg` and stdout is drained before `wait`), and the
`markerpdf` conda-env lookup. Adding a new engine = one new backend class +
one `register_backend` call + a settings-validation entry — pipeline/CLI/GUI
code stays unchanged.

### Platform dispatch

All OS-specific behavior routes through `pdfs_to_epub/platform.py` (D1):

- `detect_platform()` — sys.platform first (`linux`/`darwin`/`win32`), then
  `os.uname().sysname` for FreeBSD (`sys.platform == "freebsd"` is not
  guaranteed). Returns `linux` / `macos` / `windows` / `freebsd` / `unknown`.
- `locate_conda_sh()` / `activate_conda_cmd()` — conda.sh discovery + the bash
  activation command spec (Linux/macOS; delegates to `conda.py`).
- `locate_tool(name)` — PATH lookup (Linux/macOS; Windows/FreeBSD raise
  `UnsupportedPlatformError`).
- `gpu_mib()` / `total_memory_mib()` — Linux delegates to `hardware.py`
  probes (nvidia-smi/rocm-smi/amdsmi, /proc); macOS uses nvidia-smi /
  system_profiler / sysctl. Windows/FreeBSD stubs raise.
- `launcher_name()` / `launcher_command()` — per-platform `launch-gui`
  invocation (`.sh` Linux/FreeBSD, `.command` macOS, `.bat` Windows).

Call sites (`cli.py` report, `verify.py` restore hints) import from
platform.py; they never read `sys.platform` directly. Linux behavior is
byte-identical to the pre-shim code. Non-Linux backends are experimental.

### Conda / marker_single detection

If `marker_single` is not found in the PATH:

1. Search for the conda activation script in the usual conda install folders (`~/miniconda3`, `~/anaconda3`, `~/miniforge3`, `~/mambaforge`, `~/.conda/etc/profile.d/`).
2. Fallback: derive the path from `conda info --base`.
Both `conda info --base` probes and the bash activation attempt are bounded with timeouts (30s / 60s) — a hung conda is treated as conda-not-found, never as a hang.
3. Source the activation script, then activate the `markerpdf` environment.
4. If activation fails or `marker_single` is still missing, warn and continue.

The **CLI** activates in a subprocess and prepends the env's `bin` to PATH (conda activation cannot persist across processes). The **GUI** resolves `marker_single`'s absolute path via a PATH lookup or a scan of the conda env paths.

### Requirements check

Prints `yes`/`no` for each dependency (does not abort):

| Required | Optional |
|----------|----------|
| `marker_single` | `pypdfium2` (metadata) |
| `pandoc` | `epubcheck` (validation) |
| `python3` | `conda` (env activation) |
| — | `torch` (GPU acceleration) |

### Source and output resolution

| Source type | Behavior |
|---|---|
| Single PDF file | Uses its parent folder |
| Directory | Recursive scan for `*.pdf` |
| Explicit output folder | Markdown → `<output>/subdir/<base>/<base>.md`; EPUB → same folder as Markdown |
| No output folder | Markdown → `<source>/output/<base>/<base>.md`; EPUB → same folder as source PDF |

### Per-PDF processing

For each PDF (sorted by path):

```
compute base = the filename without its extension
compute rel_path = the PDF's path relative to the source folder
compute output_dir = <output_dir>/<subfolder of rel_path>
compute md_file = output_dir / base / base.md
compute epub_file = <folder of the PDF> / base.epub
  (or: output_dir / base / base.epub if an explicit output folder is given)
  # CLI: md_file = output_dir / <rel subfolders> / base / base.md (preserves source subfolders)
  # GUI: md_file = output_dir / <rel> / base / base.md (single-stem flat layout or preserved subfolder)

if Markdown file exists:
  skip count += 1
  # CLI: still build the EPUB (in the background); GUI: skip entirely (no EPUB rebuild)
else:
  run OCR (marker_single) on the PDF, output to the output folder
  if Markdown file exists:
    converted count += 1
    inject PDF metadata into the Markdown
    build the EPUB
  else:
    log a warning
```

**Metadata injection** (`pdfs_to_epub/metadata.py`):
- Reads the PDF's metadata via the PDF library.
- Constructs a YAML front matter: `title`, `author`, `subject`, `creator`, `date`, `lang: en`.
- Prepends the YAML to the Markdown file if it is not already present.
- Title falls back: PDF metadata title → first Markdown heading → filename stem → "Untitled".
- Date: `front_matter_for` (and therefore `inject_metadata`, which builds its front matter through the same shared path) uses CreationDate/ModDate when parseable, else today. `extract_pdf_meta` keeps every key lowercased (incl. creationdate/moddate) so the date path is live; `front_matter_for`/`inject_metadata` filter author/subject/creator and skip empty fields. `inject_metadata` writes the `meta.json` sidecar only when it actually prepends front matter.

**EPUB generation** (pandoc):
- Options: read Markdown as GitHub-flavored Markdown, write EPUB3, with a table of contents (depth 2) and one chapter per top-level heading.
- Optional `epubcheck` validation: findings are logged as warnings (`epubcheck: <line>`), never fatal; with `--strict-epub`, ERROR/FATAL lines make the job fail and are surfaced as `[EPUB ✗]`.
- Transient failures (disk full, temporary resource exhaustion) are retried (3 attempts, exponential backoff 5s → 10s → 20s); deterministic failures (pandoc missing, invalid input, usage error) are not retried. Each attempt's stdout/stderr is deduplicated and empty lines are skipped.
- Errors are logged but do not abort the entire pipeline.
- `--strict-epub` (CLI flag / `strict_epub` setting) makes epubcheck ERROR/FATAL lines fail the EPUB job instead.

### Error handling

| Error | Behavior |
|-------|----------|
| OCR backend failure | Tolerated (logged), counted as failed |
| OCR backend timeout (1h) | Logged, counted as failed |
| `pandoc` failure | Logged as `[EPUB ✗]`, not fatal |
| `epubcheck` warnings | Logged as warnings, not fatal (`[EPUB ✗]` only with `--strict-epub` + ERROR/FATAL) |
| Metadata injection failure | Logged as `[WARN]`, not fatal |
| Cancelled during run | Worker emits `finished`, conversion stops |
| No PDFs added | Warning dialog, no conversion started |
| Conversion already running | Convert button toggles pause/resume (between files) |

### Output layout

CLI (preserves source subfolders):

```
<source_dir>/book.pdf
<source_dir>/subdir/book2.pdf

<!-- explicit output -->
<output_dir>/subdir/book/book.md
<output_dir>/subdir/book/book.epub
<output_dir>/subdir/book/_page_0_Picture_3.jpeg

<!-- default -->
<source_dir>/book.epub           (next to source PDF)
<source_dir>/output/book/book.md (intermediate)
```

GUI (flat — no subfolder preservation): `<output_dir>/<base>/<base>.md`; EPUB next to source PDF (explicit output: `<output_dir>/<base>/<base>.epub`). GUI (preserve_folders): `<output_dir>/<rel>/<base>/<base>.md` — `<rel>` is the source-relative subfolder, mirroring the CLI.

### CLI-specific design (`pdfs_to_epub/cli.py`)

The CLI is a Python console script (`pdfs-to-epub`). It owns only:
- **conda activation** (delegates to `conda.ensure_marker_env()`)
- **window-pausing** (`_wait_for_window` — uses `window_hours.in_window()` / `seconds_until_open()`, then sleeps via `_interruptible_sleep`)
- **background EPUB jobs** (`_make_epub_bg` → `epub_jobs.make_epub_job()`, `EpubJobTracker` waits them at the end)

The window math, the job spawn/tracker, and the activation facade are shared
modules (CLI and GUI both delegate — orchestration-only extraction, D3):
`window_hours.py`, `epub_jobs.py`, `conda.py`. The GUI shell stays PySide6
(QThread signals, pause/resume, progress file, failed listing) and calls the
same shared helpers.

Everything else — PDF discovery, skip logic, OCR, metadata injection, EPUB path
computation, hardware auto-detection, summary — lives in `pdfs_to_epub/pipeline.py`
(shared with the GUI). `pdfs-to-epub.sh` is a thin Bash shim: conda activation + console script call (or `python3 -m pdfs_to_epub.cli` as fallback).

**Window mapping:**

| Window name | Processing window |
|-------------|-------------------|
| `default` | 00:00 – 06:59 |
| `economy7` | 00:00 – 07:59 |
| `off` / `none` | no pause (00:00–23:59) |

If the current time is outside the window, the script sleeps until the window next opens, then resumes. Two window sources:

- **Named windows** (`--window`, default `off`): `default` (00:00–06:59), `economy7` (00:00–07:59), `off`/`none` (no pause). A named window always starts at midnight, so "outside" means the current hour ≥ the window's end hour and the sleep is until midnight.
- **Settings window** (`--window off` with `running_hours_enabled` in `settings.yaml`): the window comes from `start_hour`/`stop_hour` (wraps midnight, e.g. 22–06). Inside-window check is `start <= hour < stop` (or the wrap); outside, the sleep is until the window next opens — not necessarily midnight.

The inside/outside predicate and the wait-until-open math live in `pdfs_to_epub/window_hours.py` (`in_window()`, `seconds_until_open()`, `settings_bounds()`) — shared by CLI and GUI.

**Main processing loop:**

```
load .progress.json (key = absolute PDF path)
resolve source (a single PDF file resolves to its parent folder) and output folder
compute hardware defaults + settings defaults (precedence: CLI option > env var > settings.yaml > auto-detection)
for each PDF (sorted, recursive):
  wait_for_window(remaining)              # sleep until the window next opens if outside it
  skip-if-done:
    if status is "done":
      skipped count += 1; move to next PDF    # no EPUB rebuild
    if status is "pending" or "failed":
      retry (fall back to existence check if untracked)
  else:
    run OCR (marker_single) into the output folder
    if Markdown file exists:
      converted count += 1
      set status "done" in .progress.json
      inject PDF metadata
      build the EPUB (background job — launched for both converted and already-converted files)
  on failure: set status "failed" in .progress.json, record the reason
  (--dry-run: print the planned actions per PDF, no OCR/EPUB, and exit without side effects)
after the loop:
  wait for background EPUB jobs (tolerating failures, 3h timeout each)
  if keep_markdown is false: delete intermediary Markdown created this run
  (both on success AND on cancel — the created-markdowns list is carried through cancel)
  print summary (or --json: emit JSON summary to stdout, human output suppressed; warnings stay on stderr)
```

**Background EPUB jobs** (both CLI and GUI): each PDF that converted launches `python3 -m pdfs_to_epub.epub <md> --output <epub>` as a subprocess (with `--strict-epub` when the strict setting/flag is on) via the shared `epub_jobs.make_epub_job()` spawn. The worker waits for the jobs after the loop via `epub_jobs.EpubJobTracker.wait_all()` (tolerating failures, 3h timeout each — the CLI kills a timed-out job; the GUI falls back to `kill_all()` on cancel, killing outstanding jobs immediately instead of blocking on them) and logs each `[EPUB ✓]` / `[EPUB ✗]`.

**Command-line interface:**

```
pdfs-to-epub [options] <source_dir> [output_dir]
```

| Option | Environment variable | Default |
|--------|---------------------|---------|
| `--window <name>` | — (no env var; settings-based window via `settings.yaml`) | `off` (default), `default` (00:00–06:59), `economy7` (00:00–07:59) |
| `--parallel <n>` | `SURYA_INFERENCE_PARALLEL` | auto-detected from VRAM |
| `--dpi <n>` | `SURYA_OCR_DPI`/`SURYA_LAYOUT_DPI`/`SURYA_DETECTOR_DPI` | 96 |
| `--detector-batch-size <n>` | `DETECTOR_BATCH_SIZE` | auto-detected from VRAM |
| `--output <dir>` | — | `<source_dir>/output` |
| `--settings <path>` | — | `~/.config/pdfs-to-epub/settings.yaml` |
| `--dry-run` | — | — (prints planned actions, no changes) |
| `--verbose` | — | — (extra debug output) |
| `--version` | — | — (prints version, exits) |
| `--json` | — | — (emits a machine-readable JSON summary to stdout) |
| `--ocr-backend <name>` | — | `marker` (settings.yaml `ocr_backend`) |

**Usage:**
- `pdfs-to-epub samples/ <output_dir>` — convert all PDFs in `samples/`
- `pdfs-to-epub --help` — show help, defaults, and requirements check

**Option parsing rules:**
- Both `--opt value` and `--opt=value` are accepted.
- `--` separates options from positional arguments.
- Unknown options → exit code 2.
- No arguments → print help, exit 0.

### GUI-specific design (`pdfs-to-epub-gui.py`)

**Entry points:**

| Script | Role |
|--------|------|
| `launch-gui.sh` / `.command` / `.bat` | Activates the `markerpdf` conda env, resolves the env's python explicitly (py launcher → env bin → `python3` fallback) and execs it; `.bat` resolves the script dir via `%~dp0` so it works from any cwd |
| `pdfs-to-epub-gui.py` | Standalone PySide6 application |

Run with: `launch-gui.sh` / `launch-gui.command` / `launch-gui.bat` (or `python3 pdfs-to-epub-gui.py` directly).

**Architecture:**

```
App starts → MainWindow:
  header (title, theme toggle, Settings, Help)
  hardware info bar (QApplication.setFont; explicit-font widgets swap family only — title 20pt bold, drop label 13pt bold, Convert 12pt bold)
  drop zone (drag & drop, folders scanned recursively)
  file list (extended selection; color-coded: muted=queued, amber=active, green=done, red=failed)
  controls (Add PDFs, Add Folder, Remove, Clear, Convert/Pause/Resume, Cancel, Re-queue Failed, Show Log)
  overall progress bar + ETA (rolling avg of last 5 durations × remaining; "ETA: —" with no timing yet)
  current-file label + per-file progress bar
  Failed listing (one entry per failed file + reason; Re-queue Failed resets to pending)
  log console (hideable)
  → ConversionWorker (background thread):
      signal emissions (log, per-file progress, status)
      completes → waits for background EPUB jobs → summary line;
      intermediate Markdown deleted unless keep_markdown is set
```

**Entry sequence:**

```
load settings → apply settings to the UI
build MainWindow with the configured theme (dark default) and configured fonts
  (sans = Sora, mono = Intel One Mono; both bundled OFL 1.1)
loop until the "Convert" button is pressed
  validate that PDFs were added
  resolve the output folder (or use the default from the first PDF's folder)
  start the conversion worker (PDF list, settings)
  wait for the worker to finish (user can pause/resume between files via the Convert button)
  summary → intermediate Markdown deleted (unless `keep_markdown` is true in settings, default true)
```

**Conversion worker (per-PDF):**

```
for each PDF (indexed):
  while paused:                       # pause is between files only
    if cancelled: break
    wait 0.1 s                        # re-check cancel/pause periodically
  if cancelled: break
  emit file_started(filename, index+1)
  base = the PDF's filename without extension
  out_dir = output_dir / base                # the GUI FLATTENS subfolders (or output_dir / rel when preserve_folders)
  md_file = out_dir / base / "<base>.md"     # <output>/<base>/<base>.md (flat) or <output>/<rel>/<base>/<base>.md
  epub_file = the PDF's folder / "<base>.epub"  # next to source PDF (explicit output: output folder)

  if Markdown file exists:
    skipped count += 1   # the GUI skips entirely — no EPUB rebuild (the CLI rebuilds)
  else:
    t0 = current time
    try:
      result = run OCR (marker_single) on the PDF
        (progress callback emits file_progress(filename, fraction) as page
         tokens are parsed from marker_single's output)
    on failure:
      result = none; reason = the error message
    elapsed = current time - t0
    if result is not none:
      converted count += 1
      inject PDF metadata
      build the EPUB  # shared epub_jobs.make_epub_job() (python3 -m pdfs_to_epub.epub),
                      # waited for after the loop via EpubJobTracker, like the CLI
      # status "done" is NOT set yet — it is set after the loop, rc-aware
    else:
      failed count += 1
      reason = reason or "OCR failed (no result)"
      set status "failed" + record reason
    emit file_done(filename, success, elapsed, done_count)
    emit failed(filename, reason)  # only on failure
  emit overall_progress(index+1, total)
wait for the background EPUB jobs (tolerating failures; kill_all() when cancelled)
set status "done" rc-aware ("done" only when the EPUB job exits 0; else "failed")
track intermediary Markdown cleanup (runs on success AND cancel; respects keep_markdown)
emit finished(converted, skipped, failed)
```

**Pause/Resume:**
- The Convert button is a single toggle: idle → "▶ Convert" (enabled only when the queue is non-empty); running → "Processing…" (click pauses); paused → "▶ Resume" (click resumes); finished → back to "▶ Convert".
- Pause is between files only: the current file runs to completion, then the worker waits (re-checking cancel every 0.1 s) until resumed. Cancel still works during pause.
- Cancel takes effect between files only (B15): Cancel never aborts mid-file OCR. The worker blocks in `run_single_pdf` for the duration of the current file; the cancel flag is only checked between files, and on cancel the worker kills outstanding EPUB jobs immediately (`EpubJobTracker.kill_all()`) rather than waiting.
- The worker holds a `_pause` event; the UI sets/clears it via `pause()` / `resume()`.

**Progress tracking / ETA / failures:**
- The worker records per-file elapsed seconds and emits `file_done(path, ok, elapsed, done_count)` — the done-count is carried through the signal so the ETA is computed from the live count, not the stale overall-bar value. The GUI keeps the last 5 durations and computes remaining time as `avg × remaining` via `pdfs_to_epub/eta.py` (`eta_seconds` / `format_eta`, unit-tested), shown in the ETA label next to the overall bar. With no completed file yet the label shows "ETA: —".
- Per-file progress: `run_marker_single` streams marker_single's output; every page token (`"i/n"`) parses to a 0..1 fraction, which the worker emits as `file_progress(path, fraction)` (monotonic). The GUI per-file bar follows this signal.
- Per-file items in the queue list are color-coded (queued muted, active amber, done green, failed red).
- Failed files are shown in a separate Failed listing with their reason; "Re-queue Failed" resets their status to `pending` in `.progress.json` and returns them to the queue (the worker retries pending/failed files).

**JSON output (`--json`):**
- The CLI's `--json` flag emits a single machine-readable summary to stdout: `{"total", "converted", "skipped", "failed", "window_count", "per_pdf": [{"pdf", "status"}], "failures": [{"pdf", "error"}]}`.
- Human-readable output is suppressed when `--json` is set; warnings and conda activation messages go to stderr, keeping stdout clean for `jq`.
- Shared JSON helpers live in `pdfs_to_epub/json_utils.py` (`load_json` / `save_json` / `emit_json`), used by `progress.py`, `pipeline.py`, and the CLI.

**Crash-resume (`.progress.json`):**
- A `.progress.json` file in the output folder records each PDF's status: `pending` / `done` / `failed`.
- Failures also record a short reason string in a `failures` map (key = absolute PDF path); setting any other status clears the reason. Keys whose status is invalid are ignored on load.
- Key = absolute PDF path. The file is loaded at the start of a run and updated after each PDF.
- All writes are single load-modify-save under an exclusive `flock` on `.progress.lock`, committed as a tmp-file + atomic rename (`_locked_progress` / `_atomic_save`) — no partial or torn `.progress.json` on crash, no lost middle updates across concurrent CLI/GUI writers.
- The GUI pre-populates its Failed listing from the `failures` map at the start of each run, so stale failures from previous runs are visible (and re-queueable) immediately.
- Resume logic (GUI and CLI): PDFs marked `done` are skipped entirely; PDFs marked `failed` or `pending` are retried; PDFs with no status fall back to the Markdown-existence check (current behavior) — if the Markdown exists, the PDF is treated as done and marked `done`.
- GUI: status is set to `done` after the EPUB jobs are waited for — rc-aware (`done` only when the job exits 0; a failed EPUB build marks `failed` with reason "EPUB build failed"). CLI: status is set to `done` after OCR + metadata (EPUB job launched in background) — EPUB failure is not tracked by the progress file.
- The progress file is per output folder, not per run — a fresh run in the same output folder resumes from the same file.

**Key difference from the CLI:** the GUI adds pause/resume, its own progress signals, and the Failed listing; both spawn background EPUB jobs and wait for them at the end.

**Settings dialog:**

| Field | Type | Default |
|-------|------|---------|
| Run during set hours | checkbox | ❌ |
| Start hour | dropdown (00–23) | 00 |
| Stop hour | dropdown (00–23) | 08 |
| Parallel workers | number spinner (1–64) | auto |
| Detector batch size | number spinner (1–256) | auto |
| DPI | dropdown (50, 64, 96, 128, 150, 200, 300, 400, 500, 600, 1200) | 96 |
| Output folder | text field + Browse… button | empty |
| Save logs | checkbox | ❌ |
| Log file | text field + Browse… button | `<source>/pdfs-to-epub.log` |
| Keep intermediary markdown | checkbox | ✅ |
| Sans font | combo (system + bundled) + preview label | `Sora` |
| Mono font | combo (system + bundled) + preview label | `Intel One Mono` |

Settings persist to `settings.yaml` on save and on close. The CLI reads the
same `settings.yaml` for default values (parallel, DPI, detector batch size,
output folder, `keep_markdown`, `theme`, `font_sans`, `font_mono`); precedence is
CLI option > environment variable > `settings.yaml` > auto-detection. The default settings file is `~/.config/pdfs-to-epub/settings.yaml` (repo checkout `settings.yaml` is used as a dev fallback). The GUI does **not** sleep like the CLI — it shows a warning dialog when the current hour is outside the configured window (Start/Stop Hour 00–23); the CLI sleeps via `wait_for_window` until the window next opens.

**Drag & drop / file selection:**
- **Drop zone:** accepts `.pdf` files and folders. Folders are recursively scanned.
- **Add PDFs…:** multi-select file dialog.
- **Add Folder…:** folder picker + recursive scan.
- **Duplicate handling:** resolved paths are checked against existing entries.
- **Delete key:** removes the selected file(s) from the list.

**Fonts (sans / mono):**
Two font families are configurable: a variable-width sans (UI text) and a
fixed-width mono (log console).
- Bundled OFL 1.1 fonts ship in `assets/fonts/`: Sora (regular + bold) and
  Intel One Mono (regular + bold), with `OFL.txt` (license + attribution).
  They are loaded at startup via `QFontDatabase.addApplicationFont`, so they
  work regardless of system availability.
- Defaults: `font_sans = Sora`, `font_mono = Intel One Mono`. If a family is
  somehow unavailable, the app silently falls back to the platform `Sans` /
  `Monospace` (same tolerance as the other settings).
- Settings dialog: combo for each family (system + bundled families, sorted,
  resolved default first) with a live preview label each (`PDF → EPUB
  Converter 0123456789`). Changing the combos updates the preview live;
  saving applies immediately (same pattern as the theme toggle) and persists
  `font_sans` / `font_mono` to `settings.yaml`.
- Applied: `QApplication.setFont(QFont(sans, 10))` at startup; explicit-font
  widgets keep their sizes/weights and only swap family (title 20pt bold,
  drop label 13pt bold, Convert button 12pt bold); log console swaps to the
  mono family (9pt).

**Themes (dark / light):**
A custom stylesheet is applied to the whole window; two themes are available: `dark` (default) and `light`.
- Both themes are built from a single color dict (`THEMES` in `pdfs-to-epub-gui.py`); a `build_qss(theme)` function renders the app-level stylesheet.
- Inline styles (info bar, drop zone, drop label, current-file label, log console) are registered as theme-aware widgets and re-applied on theme change.
- A toggle button in the header (`☀ Light` in dark, `🌙 Dark` in light) flips the theme immediately and persists `theme` to `settings.yaml` on toggle.
- Dark (default): main window/text area `#2b2b2b` with `#e8e8e8` text; progress bar dark bg with green fill; selected list items dark green with light text.
- Light: `#f3f3f3` bg with `#1e1e1e` text; white inputs/list surface; selected items `#cde6cd`; muted text `#666`; log console `#fafafa`.

This keeps colors consistent across all widgets in either theme.

**Log handling:**

| Setting | Behavior |
|---------|----------|
| "Save logs to a file" | Checked |
| Log file | `<source>/pdfs-to-epub-<YYYY-MM-DD-HHMMSS>.log` or user-specified (timestamp appended before the extension) |
| Each log line | Appended to the file |

The log console updates live via signals from the worker; the file is written asynchronously to avoid blocking the UI thread.

### Testing

`pytest tests/` is green before any `pdfs_to_epub/` change commits.

- **Real tests** cover the pure-logic modules: `settings.py` (validation /
  clamping / fallbacks / round-trip / cli json), `json_utils.py` (load / save /
  emit), `progress.py` (status filtering, round-trips, invalid-status
  rejection), `hardware.py` (auto_parallel / auto_batch_size thresholds —
  the machine-probes are stubs), `metadata.py` (front-matter injection,
  heading fallback, idempotence, control-char stripping, sidecars),
  `pipeline.py` pure path/orchestration logic (`find_pdfs` / `md_path_for` /
  `epub_path_for` / dry-run + already-converted paths).
- **Stubs** (`pytest.skip("<reason>")` — never a bare `pass`) exist for the
  GPU/subprocess/machine-dependent functions: `marker.py` OCR orchestration,
  `epub.py` pandoc invocation, `pipeline.py` `run_pipeline` / `run_single_pdf` /
  `run_full_pipeline` / `cli_main` / `hardware_json`, `cli.py` main / conda /
  window-wait / background EPUB / `_version`, `window_hours.py` / `epub_jobs.py` / `conda.ensure_marker_env` shared facade, `hardware.py` machine probes,
  `metadata.extract_pdf_meta`, `extract_pdf_meta.py` main.
- `pyproject.toml` carries `[tool.pytest.ini_options]` (`testpaths = ["tests"]`);
  `dev` extra holds `pytest>=8.0`.
- AGENTS.md "Tests" section is the rule: every library function must have at
  least a stub; pure-logic functions must be real tests.

### Main-program integration tests

With the OCR subprocess monkeypatched out, the whole main programs are
exercised end-to-end (via real `main()` / `ConversionWorker.run()` /
`run_pipeline()` calls):

- `tests/test_cli_integration.py` — argparse + settings + `--json` summary,
  converted / failed / skipped paths, `.progress.json` bookkeeping,
  keep_markdown deletion (both settings), conda-activation and EPUB-spawn
  stubbed.
- `tests/test_gui_worker.py` — real `ConversionWorker` (QThread) with
  `run_single_pdf` monkeypatched: skip/done/failed bookkeeping, signal
  emission, resume from `.progress.json`.
- `tests/test_pipeline_run.py` — real `run_pipeline`: total/converted/skipped/
  failed counting, the all-skipped early return, the no-PDFs path, the
  `ocr-only` single-PDF route.

Limit (documented, intentional): there is no automated test of real OCR —
`marker_single` requires the markerpdf env + a GPU and would take minutes
per fixture. A `integration` pytest marker (`pytest -m integration`) is
registered for such tests; it is unpopulated by design. Real conversions are
verified manually (`--dry-run --json` for the CLI, a small real sample run,
the offscreen GUI smoke test).
