# Testing

[toc]

How the test suite is laid out, how to run it, and what the gate is.

## Run it

```bash
# full suite (uses the project .venv — a test-only venv, NOT the surya env; see README.md "Installation")
.venv/bin/python -m pytest tests/

# with the coverage gate (CI: 50% floor — currently ~66%)
.venv/bin/python -m pytest tests/ -q --cov=pdfs_to_epub --cov-report=term --cov-fail-under=50

# single file / single test
.venv/bin/python -m pytest tests/test_progress.py
.venv/bin/python -m pytest tests/test_metadata.py::test_inject_metadata_writes_front_matter

# the opt-in integration test (real pandoc + fixture) — skipped by default
.venv/bin/python -m pytest tests/test_epub_integration.py -m integration

# just the pytest-qt GUI widget tests (marker gui)
.venv/bin/python -m pytest tests/test_gui_widgets.py
.venv/bin/python -m pytest -m gui
```

There is no pytest config beyond `testpaths = ["tests"]` and two markers
(`integration` and `gui`, registered in `pyproject.toml`). `gui` marks the
pytest-qt widget tests (`tests/test_gui_widgets.py`), which run offscreen under the
bundled `QT_QPA_PLATFORM=offscreen` and need no display or GPU. The suite is hermetic by
default: nothing in a plain `pytest tests/` run touches the GPU, conda env,
`surya_ocr`, or the network.

## Testing the AMD ROCm environment (`unlimited_ocr` backend)

The automated suite is hermetic and never touches the GPU or the network — the
backend's 9 contract tests use fakes. To verify the real ROCm setup end-to-end
you need the GPU **free** (see the caveat below). Everything below is a
plain-shell checklist; no pytest marker covers it.

**Caveat:** this test requires the GPU to be free of other tenants. In this
repo's reference setup, the Strata agent engine holds ~20 GB of VRAM
(`strata-inkling`, see `docs/amd-gpu-rocm.md`) — inference will fail with
`HIP out of memory ... 0 bytes free` until it is stopped. Stop it (or run
against a different GPU) before starting.

### Pre-flight

```bash
/opt/rocm/bin/amd-smi          # expect one device, low VRAM%; no strata-inkling row
```

### 1. Torch sees the GPU

```bash
.venv/bin/python -c "import torch; print(torch.__version__, torch.version.hip, torch.cuda.is_available(), torch.cuda.get_device_name(0))"
```

Expected: `2.10.0+rocm7.0 7.0.51831 True AMD Radeon RX 7900 XTX` (version numbers
vary by ROCm index). A `/opt/amdgpu/share/libdrm/amdgpu.ids` warning is benign.

### 2. Backend availability

```bash
.venv/bin/python -c "from pdfs_to_epub.ocr import get_backend; print(get_backend('unlimited_ocr').is_available())"
```

Expected: `True`. `False` = the venv has a CUDA torch build (reinstall ROCm torch, see
docs/amd-gpu-rocm.md §3) or torch can't see the GPU (recheck `amd-smi`).

### 3. Real smoke run (one page)

```bash
.venv/bin/python -c "
from pathlib import Path
from pdfs_to_epub.ocr import get_backend
b = get_backend('unlimited_ocr')
md = b.run(Path('samples/<small>.pdf'), Path('/tmp/unl_smoke'),
           parallel=1, dpi=150, page_range=[1])
print('result:', md)
"
```

Expected: one page rendered, model loaded (cached after first run), markdown
written to `/tmp/unl_smoke/<stem>/<stem>.md` — print its first lines. A
single page exercises render → load → infer → write. Do **not** start with a
full book.

### 4. Optional: multi-page smoke (cross-page context)

Repeat with `page_range=[1,2]` (or omit it for all pages) and confirm the
output contains one `<PAGE>` block per input page in order.

### Failure triage (in order)

| Symptom | Action |
|---|---|
| `HIP out of memory ... 0 bytes free` | Another process holds the GPU — check `amd-smi`. Stop the hog; OCR needs ~6+ GB free. |
| `matplotlib` required | `pip install matplotlib` into the venv. |
| Download stalls (xet) | Retry with `HF_HUB_DISABLE_XET=1` in the environment. |
| `result: None` with no exception | Backend logged a real failure — read the log; run with `UNLIMITED_OCR_MODEL=baidu/Unlimited-OCR-2` to try v2. |

A full-book run (all pages, `infer_multi`) is intentionally manual, not
automated — it is minutes-to-hours of GPU time and belongs in a human-driven
batch, not CI.

## The gate

- **CI:** `ruff check .` then `pytest tests/` (with the coverage floor).
- **Before any commit**: `ruff check .` + the full suite (all files, not just the
  touched one). `tests/` failing is never a merge.
- **`integration` is intentionally opt-in** — `pytest -m integration` runs only the
  real-subprocess golden test; it needs pandoc + a real fixture. Real OCR is never
  automated.

## Shared test scaffolding (`tests/helpers.py`)

Repeated test-side boilerplate lives in `tests/helpers.py` — import it with
`from helpers import ...` (pytest inserts the first parent directory without an `__init__.py` — here `tests/`, which has none — into `sys.path`):

| Helper | Use |
|---|---|
| `touch_pdf(path)` | write a placeholder PDF at `path` (creates parents) |
| `layout(tmp_path, names)` | `src/` + `out/` under `tmp_path` with one placeholder PDF per name → `(src, out, [pdfs])` |
| `write_md(out, stem, text)` | write `<out>/<stem>/<stem>.md` (the OCR write shape) and return it |
| `settings_file(tmp_path, content)` | write `tmp_path/settings.yml` → path |
| `fake_hw(**overrides)` | the full `hardware_json()` dict the end-to-end tests inject |
| `fake_backend(record)` | OCR-backend fake that writes the Markdown and records the call |
| `no_conda(monkeypatch)` / `no_epubs(monkeypatch)` | silence CLI conda activation / background EPUB spawn |
| `no_gui_epubs(gui, monkeypatch)` | silence pandoc spawning in the GUI worker |
| `load_gui_module()` + `qapp()` | offscreen `pdfs-to-epub-gui.py` loader + singleton QApplication |

Tests import these instead of re-defining them inline; a helper missing from
`tests/helpers.py` that is used in 2+ test files belongs there.

## How the tests are grouped

`tests/` is organized by *what kind of thing is under test*, not by module.
Three layers of tests plus one skip-stub file:

**1. Real pure-logic tests** — no subprocess, no GPU, no filesystem side effects
outside `tmp_path`. Fast and unconditional.

| File | Covers |
|------|--------|
| `test_eta.py` | `eta.py` — `eta_seconds` / `rolling_avg` / `format_eta` |
| `test_json_utils.py` | `json_utils.py` — `load_json` / `save_json` / `emit_json` |
| `test_settings.py` | `settings.py` — validation / load / save / `--json` |
| `test_new_features.py` | `ProgressStore`, `--setup` report, conda facade |
| `test_metadata.py` | `metadata.py` — front-matter injection, heading fallback, date path |
| `test_lang.py` | `--lang` flag / settings key flows into front-matter lang |
| `test_hardware.py` | `hardware.py` auto-detect thresholds (probes monkeypatched) |
| `test_ocr_backend.py` | `ocr.py` registry / backend factory (no GPU) |
| `test_orchestration.py` | shared layer: `window_hours`, `epub_jobs`, `conda` facade |
| `test_output_validation.py` | output-dir resolution, `find_pdfs` symlink-skip, containment |
| `test_parse_settings_resolve_context.py` | `parse_settings` + `resolve_context` |
| `test_pipeline_paths.py` | `md_path_for` / `epub_path_for` path math |
| `test_platform.py` | `platform.py` dispatch (31 tests, monkeypatched OS calls) |
| `test_progress.py` | `progress.py` status round-trips + locked atomic writes |
| `test_stage_chain.py` | pipeline stage chain composition + result shapes |
| `test_verify.py` | `verify.py` snapshot/restore facade (probes monkeypatched) |
| `test_init.py` | package `__init__` lazy-import surface |
| `test_epub.py` | `epub.py` `sanitize_markdown` (pure file transform) |
| `test_calibre.py` | `calibre.py` push — no-CLI path returns False, never raises |
| `test_cleanup.py` | `cleanup.py` `delete_intermediate_markdown` (EPUBs survive) |
| `test_cover.py` | `cover.py` cover image extraction |
| `test_surya_parsing.py` | `surya_worker.py` reading-order + markdown parsing helpers |
| `test_quality_report.py` | `surya_worker.py` `quality_report` aggregation |
| `test_toc.py` | `toc.py` `chapterize` heading demotion |
| `test_easyocr.py` | `easyocr_worker.py` — contract tests (availability, init failure, happy path, low-confidence filter) |
| `test_bug_fixes.py` | B1/B2/B3 audit fixes — cleanup parents, stale .progress.json, quarantine |

**2. End-to-end tests** — `run_single_pdf` / `run_full_pipeline` / `process_pdf` /
`cli.main()` / `ConversionWorker` with the OCR subprocess monkeypatched out; real
filesystem, real progress file. `tmp_path` everywhere.

| File | Covers |
|------|--------|
| `test_cli_integration.py` | CLI `main()` — dry-run JSON, converted/failed/skipped, keep-markdown, progress bookkeeping |
| `test_gui_worker.py` | GUI `ConversionWorker` — skip/done/failed loop, signals, resume |
| `test_pipeline_run.py` | `pipeline.run_pipeline` — counting, early-skip |

**3. GUI widget tests (pytest-qt, marker `gui`)** — `test_gui_widgets.py` (11 tests).
Drives the real `MainWindow`/`SettingsDialog` offscreen via the `qtbot` fixture and
`QTest` clicks; widgets are located by `objectName`. Covers: construction, objectName
findability, empty-list Convert disabled, add/clear list state, theme toggle, log
toggle, settings dialog running-hours/save-logs toggles, values round-trip, empty-list
warning. Skips nothing; never starts OCR or pandoc.

**4. Integration-gated golden test** — real subprocess, opt-in:
`test_epub_integration.py` (3 tests, `@pytest.mark.integration`, needs pandoc).

**Script tests** — `test_setup_scripts.py` (11) + `test_setup_scripts_isolated.py` (12) exercise `setup.sh` / `launch-gui.sh` / `pdfs-to-epub.sh` / `scripts/ensure-env.sh` / `scripts/lib/env.sh` via subprocess (never creates envs, never installs).

**Not a layer — skip-stubs** — `test_stubs.py`: 23 tests that document *why* the GPU/conda/
subprocess-bound code paths are not unit-testable. Each stub is `pytest.skip("<reason>")`
(never a bare pass) and names the reason. These are counted as skipped, not passed.

Current snapshot (2026-12-26): 349 passed, 23 skipped (coverage ~66%, floor 50% — CI gate). Drift expected; the floor, not this number, is the contract.

## Rules (AGENTS.md "Tests")

- Every function in the `pdfs_to_epub/` library modules has a test — a real test,
  or a stub (`pytest.skip("<reason>")`), unless it genuinely cannot be tested.
- Everything that CAN be tested gets a real test; stubs are for the GPU/conda/
  subprocess/machine-dependent paths (surya_worker, epub subprocess, pipeline
  orchestration, CLI main, hardware probes, extract_pdf_meta).
- When a stub becomes possible, promote it to a real test in the same change.
- Do not commit a `tests/` change that leaves the suite red.

Real OCR is never automated. Verify conversions manually with
`--dry-run --json` plus a small sample run; real OCR needs the surya env + a GPU.

## Rules for keeping tests

Canonical policy: [AGENTS.md](../AGENTS.md) §"Tests" — this section keeps only the short version.

A test may be deleted, merged, or simplified only when all of the following are true:

1. **It protects a specific observable behavior, invariant, or contract.**
2. **There is a concrete, credible regression its assertions would catch.**
3. **Its expected values are justified independently of the implementation.**
4. **It adds value beyond retained tests.**

Full conditions + the "kept anyway is invalid" rule: AGENTS.md §Tests.

Stubs (`pytest.skip("<reason>")`) are not exempt: they must still name a
concrete, credible reason (missing GPU, conda env, pandoc, display), not just
"not tested". When a stub's condition becomes meetable, promote it to a real
test in the same change rather than leaving it skipped.

## GUI Testing for Humans

The automated suite covers the non-GUI logic (pure functions, `ConversionWorker`
signals/progress bookkeeping, CLI) and the widget-tree wiring (pytest-qt, marker
`gui`). What remains **not** automated — windows, dialogs, drag & drop visuals,
real conversion end-to-end, and the real GPU OCR path — needs a human with a
display and the surya env. Launch the GUI with:

```bash
./launch-gui.sh            # Linux
# or:
.venv/bin/python pdfs-to-epub-gui.py
```

Prerequisites: pandoc and the surya conda env on PATH (see README.md
"Requirements"). Note this is distinct from the test-only `.venv` used above.
A real OCR run needs a GPU; the rest of this checklist does not.

For each item, every step is a clickable checkbox — tick one as you take it — and
"Expected Result" describes what the user should see in the interface. Note: `- [ ]`
checkboxes render as interactive checkboxes in GitHub issues/PRs, not in Markdown files
rendered in the repo; copy this checklist into an issue/PR body if you want live ticking. Nothing here should crash the window — if
any step causes a traceback or a silent freeze, that is a bug.

### Startup & hardware bar

- [ ] **GUI launches and shows hardware info.**
**Steps to take:**
- [ ] Launch the GUI (launch-gui.sh).
- [ ] Inspect the bar under the title row.
**Expected Result:** window opens with title "PDFs → EPUB Converter"; the bar reads
  e.g. "CPU: N cores | RAM: N MB | GPU: <name> (<N> MB VRAM)". On a machine with no
  GPU it reads "GPU: no GPU (0 MB VRAM)". The log console (hidden) is
  initialized; the status bar reads "Idle".

### File queue

- [ ] **Drag & drop files and folders.**
**Steps to take:**
- [ ] Drag a single .pdf onto the drop zone.
- [ ] Drag a folder containing PDFs onto the drop zone (multi-level).
**Expected Result:** each PDF appears in the file list (absolute path), deduplicated
  (dropping the same file twice shows it once); folders are expanded recursively.
  Non-PDF files / empty folders add nothing. Drop zone restyles to the drag hover
  look while a drag is in progress.

- [ ] **Add PDFs / Add Folder buttons.**
**Steps to take:**
- [ ] Click "Add PDFs…" and select several PDFs.
- [ ] Click "Add Folder…" and select a folder.
**Expected Result:** selected PDFs appear in the list in the same order as the
  file dialog returns them; folders recurse like drag & drop.

- [ ] **Remove / Clear / keyboard delete.**
**Steps to take:**
- [ ] Select one or more list entries (Ctrl/Shift-click) and click "Remove".
- [ ] Select entries and press Delete or Backspace.
- [ ] Click "Clear List".
**Expected Result:** Remove/Backspace remove only the selected entries and the
  status bar shows "Removed N file(s)". Clear List empties the list, resets both
  progress bars to 0, resets "No file selected" / "ETA: —", clears the Failed list,
  and the status bar returns to "Idle". "Convert" is disabled when the list is
  empty.

- [ ] **Convert button state.**
**Steps to take:**
- [ ] leave the list empty, add one PDF, remove it again.
**Expected Result:** "▶ Convert" is disabled with an empty list and enabled once
  at least one PDF is queued.

### Settings dialog (⚙ Settings)

- [ ] **Dialog opens and reflects current settings.**
**Steps to take:**
- [ ] click ⚙ Settings.
**Expected Result:** modal dialog opens titled "Settings" showing the saved values:
  running-hours checkbox+combos, parallel workers (1–64), OCR backend, language,
  DPI (50–1200), output folder, save-logs checkbox, keep-markdown,
  sans/mono font combos with live previews, log-file row
  (only visible when Save logs is checked).

- [ ] **Running hours toggle.**
**Steps to take:**
- [ ] Uncheck "Run During Set Hours?", then re-check it. Cancel.
**Expected Result:** unchecking hides Start/Stop Hour combos; re-checking shows
  them again.

- [ ] **Save logs toggle.**
**Steps to take:**
- [ ] toggle "Save logs to a file" on and off.
**Expected Result:** checking reveals the "Log file" row (text field + Browse…);
  unchecking hides it.

- [ ] **Browse buttons.**
**Steps to take:**
- [ ] click Browse… next to Output folder; click Browse… next to Log file.
**Expected Result:** native folder picker opens for output; native save-file picker
  opens for log file; the picks populate the text fields. Cancelling leaves the
  field unchanged.

- [ ] **Font preview.**
**Steps to take:**
- [ ] change Sans font and Mono font combos.
**Expected Result:** the preview labels ("PDF → EPUB Converter 0123456789") update
  to the chosen families live.

- [ ] **Dialog accept/cancel.**
**Steps to take:**
- [ ] change some values, click Cancel; then change again and click OK.
**Expected Result:** Cancel discards all edits (window reopens with old values on
  next open); OK applies them — fonts, theme/appearance of any widget using fonts,
  and conversion behavior reflect the new settings. Settings persist across a
  restart.

### Conversion

- [ ] **Start conversion.**
**Steps to take:**
- [ ] queue 2+ PDFs, click "▶ Convert".
**Expected Result:** Convert button becomes "Processing…", Cancel becomes enabled,
  status bar reads "Converting…", overall progress bar fills ("Overall: %p% (v / m)"),
  per-file bar + current-file label track the active PDF, ETA label shows a time or
  "ETA: —" once done. Log view (if shown) logs each stage.

- [ ] **Empty-list guard.**
**Steps to take:**
- [ ] click "▶ Convert" with an empty list.
**Expected Result:** warning dialog "Add at least one PDF first.", nothing starts.

- [ ] **Running-hours guard.**
**Steps to take:**
- [ ] enable Running hours in Settings; set a window that does NOT include the
   current hour; click Convert.
**Expected Result:** warning dialog naming the allowed window and current hour;
  no conversion starts. (Disable the toggle or place the window around now to
  proceed.)

- [ ] **Pause / resume.**
**Steps to take:**
- [ ] during a conversion, click the Convert button (becomes "▶ Resume"), wait
   a moment, click again.
**Expected Result:** button text flips Processing… ↔ Resume, status bar flips
  "Converting…" ↔ "Paused", conversion halts at the next file boundary and resumes.

- [ ] **Cancel.**
**Steps to take:**
- [ ] during a conversion, click "Cancel".
**Expected Result:** status bar shows "Cancelled — N converted, M skipped, K failed",
  the conversion stops at the next file boundary, Cancel is disabled and Convert
  is back to "▶ Convert".

- [ ] **Per-file outcome.**
**Steps to take:**
- [ ] convert several PDFs, at least one of which will fail (e.g. a corrupt or
   non-PDF file renamed .pdf).
**Expected Result:** a successful PDF turns green in the file list;
  a failed one is recorded in the "Failed" group (shows reason) with a red-ish
  entry; "Re-queue Failed" becomes enabled.

- [ ] **Re-queue failed.**
**Steps to take:**
- [ ] after a failure, select a failed entry and click "Re-queue Failed".
**Expected Result:** the entry moves back into the main file list (muted color),
  removed from the Failed list, and Re-queue Failed is disabled once empty.
  Re-queuing is also possible by simply clicking Convert again after failures
  (failed items from the progress file are surfaced automatically).

- [ ] **Done state.**
**Steps to take:**
- [ ] let a full conversion finish.
**Expected Result:** status bar shows "Done — N converted, M skipped, K failed",
  overall bar reaches 100%, ETA shows "ETA: —", per-file bar shows last file end
  state, Convert button re-enables as "▶ Convert".

### Output & cleanup

- [ ] **EPUBs land in the output folder.**
**Steps to take:**
- [ ] run a conversion; inspect the output folder (default
   `<source>/output`, or the Settings output folder).
**Expected Result:** one subfolder per converted PDF containing the EPUB
  (and intermediate Markdown if kept). Metadata/lang front matter present in the
  EPUB's metadata (open the EPUB in a reader and check title/author).

- [ ] **Keep intermediary markdown.**
**Steps to take:**
- [ ] (keep) Settings → keep_markdown on; convert; check the output folder.
- [ ] (delete) Settings → keep_markdown off; convert.
**Expected Result:** keeping on → each output subfolder contains `<stem>.md`;
  off → `<stem>.md` files (and their folders, if empty) are deleted after the run
  (log line "Deleted N intermediary markdown folder(s)"). EPUB is never deleted.

- [ ] **Log file output.**
**Steps to take:**
- [ ] Settings → Save logs on; set Log file to a path (e.g. `notes.log`);
   convert. Then also test with the field left empty.
**Expected Result:** the file is created/appended with timestamped lines
  ("[HH:MM:SS] message") matching the on-screen log. The file name gets a
  timestamp suffix (`notes.log` → `notes-<YYYY-MM-DD-HHMMSS>.log`); with the field
  empty the default is `<first PDF folder>/pdfs-to-epub-<ts>.log`. With Save logs
  off, no file appears.

### Appearance, logs, help

- [ ] **Theme toggle.**
**Steps to take:**
- [ ] click the ☀/🌙 button in the header.
**Expected Result:** whole window re-themes (header, bars, list, buttons, log,
  dialogs, drop zone) and the button flips to the opposite icon; preference
  persists across restart.

- [ ] **Fonts.**
**Steps to take:**
- [ ] set a Sans font and a Mono font in Settings; restart the GUI.
**Expected Result:** all Sans-family text (title, buttons, labels) uses the Sans
  font; log view and previews use the Mono font.

- [ ] **Show/Hide Log.**
**Steps to take:**
- [ ] click "Show Log", then "Hide Log".
**Expected Result:** log console appears/disappears with the window resizing to
  accommodate it; button text flips between "Show Log" and "Hide Log". Log lines
  remain readable and the view auto-scrolls to the newest line.

- [ ] **Help.**
**Steps to take:**
- [ ] click "?".
**Expected Result:** "Help" dialog appears with the quick-start (add → Convert →
  output), requirements line, and no unexpected missing-app error.

- [ ] **Resume across restart.**
**Steps to take:**
- [ ] convert a batch, kill the window mid-run (or just close after a failure),
   reopen the GUI, re-add the same PDFs, Convert.
**Expected Result:** progress file (`.progress.json` in the output folder) is
  reloaded; already-"done" files are skipped, failed files surface in the Failed
  group and are retried.