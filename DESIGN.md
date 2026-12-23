# DESIGN.md — pdfs-to-epub pipeline

**Author:** Vijay Mahrra — [https://github.com/vijinho](https://github.com/vijinho) — vijay@yoyo.org

The project consists of two implementations of the same pipeline:
- **CLI** (`pdfs-to-epub.sh`) — Bash orchestration script.
- **GUI** (`pdfs-to-epub-gui.py` + `launch-gui.sh`) — PySide6 desktop application.

The shared pipeline logic is defined in `DESIGN-COMMON.md`. This document describes the CLI
and GUI specific differences.

---

## Versioning

The project uses [Semantic Versioning](https://semver.org/): `vMAJOR.MINOR.PATCH`.
Each stable release is tagged on the `stable` branch. Changes are tracked in
`CHANGES.md`.

---

## Shared pipeline design

**Goal:** Convert PDFs into Markdown + EPUB3 books, fully automated.

**External tools:**
| Tool | Purpose |
|------|---------|
| `marker_single` (Surya) | PDF → Markdown (OCR) |
| `pandoc` | Markdown → EPUB3 |
| `pypdfium2` (via `lib/extract_pdf_meta.py`) | Extract PDF metadata |
| `epubcheck` (optional) | Validate EPUB output |
| `conda` (optional) | Environment activation |
| `torch` (optional) | GPU acceleration |

**Key constraint:** EPUB is the only deliverable shown to the user. Markdown files are intermediate.

```
parse args / launch
  → activate conda env (if needed)
  → detect hardware (CPU/RAM/GPU) and fill defaults
  → check requirements (print yes/no per dependency)
  → resolve source dir and output dir
  → for each PDF (sorted by path):
         skip if Markdown already exists (but still build EPUB)
         else:
           run marker_single        # OCR → Markdown
           inject metadata          # YAML front matter
           build EPUB
  → summary
```

PDFs are processed **serially** to keep GPU memory predictable.

---

## Hardware auto-detection

Detected via:
- CPU cores: `nproc` / `os.cpu_count()`
- RAM: `/proc/meminfo MemTotal`
- GPU: `nvidia-smi` (NVIDIA), `rocm-smi` / `amdsmi` (AMD)

**Auto-detected defaults** (only when not set by CLI/env var):

| Parameter | Threshold | Value |
|-----------|-----------|-------|
| `SURYA_INFERENCE_PARALLEL` | ≥ 16 GB VRAM | 8 |
| | ≥ 8 GB VRAM | 4 |
| | ≥ 4 GB VRAM | 2 |
| | no GPU | `min(cpu_cores, 4)` |
| `DETECTOR_BATCH_SIZE` | ≥ 16 GB VRAM | 64 |
| | ≥ 8 GB VRAM | 48 |
| | ≥ 4 GB VRAM | 32 |
| | no GPU, ≥ 16 GB RAM | 32 |
| | no GPU, ≥ 8 GB RAM | 16 |
| | no GPU, < 8 GB RAM | 8 |
| `OMP_NUM_THREADS` / `MKL_NUM_THREADS` / `OPENBLAS_NUM_THREADS` | — | all cores |

Explicit CLI options, settings, and existing environment variables take precedence.

---

## Conda / marker_single detection

If `marker_single` is not found in PATH:

1. Search for `conda.sh` in `~/miniconda3`, `~/anaconda3`, `~/miniforge3`,
   `~/mambaforge`, `~/.conda/etc/profile.d/`.
2. Fallback: derive path from `conda info --base`.
3. `source conda.sh` then `conda activate markerpdf`.
4. If activation fails or `marker_single` is still missing, warn and continue.

The **CLI** activates the env in the current shell. The **GUI** resolves
`marker_single`'s absolute path via `shutil.which` or a scan of conda env paths.

---

## Requirements check

Prints `yes`/`no` for each dependency (does not abort):

| Required | Optional |
|----------|----------|
| `marker_single` | `pypdfium2` (metadata) |
| `pandoc` | `epubcheck` (validation) |
| `python3` | `conda` (env activation) |
| — | `torch` (GPU acceleration) |

---

## Source and output resolution

| Source type | Behavior |
|---|---|
| Single PDF file | Uses its parent folder |
| Directory | Recursive scan for `*.pdf` |
| Explicit output folder | Markdown → `<output>/subdir/<base>.md`<br>EPUB → same folder as Markdown |
| No output folder | Markdown → `<source>/output/<base>.md`<br>EPUB → same folder as source PDF |

---

## Per-PDF processing

For each PDF (sorted by path):

```
compute base = filename without extension
compute rel_path = PDF path relative to source_dir
compute output_dir = <output_dir>/<dirname of rel_path>
compute md_file = output_dir / base / base.md
compute epub_file = <dir of PDF> / base.epub
  (or: output_dir / base / base.epub if explicit output given)

if md_file exists:
  skip = skip + 1
else:
  run marker_single(pdf, --output_dir=output_dir)
  if md_file exists:
    converted = converted + 1
    inject_metadata(pdf, md_file)
    build_epub(md_file, epub_file)
  else:
    log [WARN]
```

**Metadata injection** (`lib/extract_pdf_meta.py`):
- Reads PDF metadata via `pypdfium2.PdfDocument.get_metadata_dict()`.
- Constructs a YAML front matter: `title`, `author`, `subject`, `creator`, `date`, `lang: en`.
- Prepends the YAML to the Markdown file if not already present.
- Fallback to filename-based title if metadata is missing.

**EPUB generation** (pandoc):
- Options: `--from=gfm --to=epub3 --toc --toc-depth=2 --split-level=1`
- Optional `epubcheck` validation reports warnings as `[EPUB ⚠]`.
- Errors are logged but do not abort the entire pipeline.

---

## Error handling

| Error | Behavior |
|-------|----------|
| `marker_single` failure | Tolerated (`|| true`), logged as `[WARN]`, counted as failed |
| `marker_single` timeout (1h) | Logged, counted as failed |
| `pandoc` failure | Logged as `[EPUB ✗]`, not fatal |
| `epubcheck` warnings | Logged as `[EPUB ⚠]`, not fatal |
| Metadata injection failure | Logged as `[WARN]`, not fatal |
| Cancelled during run | Worker emits `finished`, conversion stops |
| No PDFs added | Warning dialog, no conversion started |
| Conversion already running | Convert button disabled |

---

## Output layout

```
<source_dir>/
  book.pdf
  subdir/book2.pdf

<!-- explicit output -->
<output_dir>/
  subdir/book/book.md
  subdir/book/book.epub
  subdir/book/_page_0_Picture_3.jpeg
  ...

<!-- default (no explicit output) -->
<source_dir>/book.epub          (next to source PDF)
<source_dir>/output/book/book.md (intermediate, never shown to user)
```

---

## CLI-specific design (`pdfs-to-epub.sh`)

The CLI adds two extra concerns: **window-based pausing** and **background EPUB jobs**.

### Window mapping

| Window name | Processing window |
|-------------|-------------------|
| `default` | 00:00 – 06:59 |
| `economy7` | 00:00 – 07:59 |
| `off` / `none` | no pause (00:00–23:59) |

If the current hour exceeds `WINDOW_END_HOUR`, the script sleeps until midnight, resets `window_count`, and resumes.

### Main processing loop

```
for each PDF:
  wait_for_window(remaining)              # sleep until midnight if outside window
  if md_file exists:
    skipped += 1
    make_epub(md_file, epub_file, background)  # runs outside this process
    continue
  else:
    marker_single --output_dir=output_dir
    if md_file exists:
      converted += 1
      inject_metadata(pdf, md_file)
      make_epub(md_file, epub_file, background)
```

**Background EPUB jobs** (bash): After the loop, `wait` is called with `|| true`
to ensure background EPUB processes finish.

### Command-line interface

```
pdfs-to-epub.sh [options] <source_dir> [output_dir]
```

| Option | Environment variable | Default |
|--------|---------------------|---------|
| `--window <name>` | `WINDOW_END_HOUR` | `7` (default), `8` (`economy7`), `24` (`off`) |
| `--parallel <n>` | `SURYA_INFERENCE_PARALLEL` | auto-detected from VRAM |
| `--dpi <n>` | `SURYA_OCR_DPI`/`SURYA_LAYOUT_DPI`/`SURYA_DETECTOR_DPI` | 96 |
| `--detector-batch-size <n>` | `DETECTOR_BATCH_SIZE` | auto-detected from VRAM |
| `--output <dir>` | — | `<source_dir>/output` |

**Usage:**

- `./pdfs-to-epub.sh samples/ <output_dir>` — convert all PDFs in `samples/`
- `./pdfs-to-epub.sh --help` — show help, defaults, and requirements check

**Option parsing rules:**
- Both `--opt value` and `--opt=value` are accepted.
- `--` separates options from positional arguments.
- Unknown options → exit code 2.
- No arguments → print help, exit 0.

---

## GUI-specific design (`pdfs-to-epub-gui.py`)

The GUI implements the same pipeline with these additions.

### Entry points

| Script | Role |
|--------|------|
| `launch-gui.sh` | Activates `markerpdf` conda env, launches GUI |
| `pdfs-to-epub-gui.py` | Standalone PySide6 application |

Run with: `python3 pdfs-to-epub-gui.py` (or via `launch-gui.sh`).

### Architecture

```
App starts → MainWindow with:
  - header (title, Settings button, Help button)
  - hardware info bar
  - droppable zone (drag & drop)
  - file list (QListWidget with ExtendedSelection)
  - controls (Add PDFs, Add Folder, Remove, Clear, Convert, Cancel)
  - progress bar
  - log console (QTextEdit, hideable)
  → start ConversionWorker (QThread)
      → emits signals to UI (log, progress, status)
      → completes → summary dialog (keep/keep intermediate markdown?)
```

### Entry sequence

```
load_convergence_settings() → apply settings to UI
build MainWindow with dark theme
loop until "Convert" button pressed
  validate PDFs added
  resolve output_dir (or use default from first PDF folder)
  start ConversionWorker(pdf_list, settings)
  await worker.finished
  summary dialog → user chooses to keep or delete intermediate markdown files
```

### Conversion worker (per-PDF)

Same pipeline as the CLI, but with differences:

```
for idx, pdf in enumerate(pdf_files):
  if cancelled: break
  emit file_started(pdf.name, idx+1)
  base = pdf.stem
  out_dir = output_dir / base                # GUI FLATTENS subfolders
  md_file = out_dir / f"{base}.md"
  epub_file = pdf.parent / f"{base}.epub"    # EPUB next to source PDF

  if md_file.exists():
    skipped += 1
  else:
    marker_single(pdf, output_dir, env)
    if md_file.exists():
      converted += 1
      inject_metadata(pdf, md_file)
      make_epub(md_file, epub_file)  # SYNCHRONOUS in worker thread
    else:
      failed += 1
  emit overall_progress(idx+1, total)
emit finished(converted, skipped, failed)
```

**Key difference from CLI:** The worker runs synchronously. EPUB generation is not
spawned as a background process, so the GUI log stays ordered and the progress bar
accurately reflects completion.

### Settings dialog

Fields:
| Field | Type | Default |
|-------|------|---------|
| Run during set hours | QCheckBox | ❌ |
| Start hour | QComboBox (00–23) | 00 |
| Stop hour | QComboBox (00–23) | 08 |
| Parallel workers | QSpinBox (1–64) | auto |
| Detector batch size | QSpinBox (1–256) | auto |
| DPI | QComboBox (50–1200, step 64) | 96 |
| Output folder | QLineEdit + Browse… | empty |
| Save logs | QCheckBox | ❌ |
| Log file | QLineEdit + Browse… | `<source>/pdfs-to-epub.log` |

Settings are persisted to `pdfs-to-epub-gui-settings.yaml` on save and on close.
The GUI does **not** implement the hour-based pause — that is only in the CLI.

### Drag & drop / file selection

- **Drop zone:** accepts `.pdf` files and folders. Folders are recursively scanned.
- **Add PDFs…:** `QFileDialog.getOpenFileNames()` (multi-select).
- **Add Folder…:** `QFileDialog.getExistingDirectory()` + recursive `rglob`.
- **Duplicate handling:** resolved paths are checked against existing entries.
- **DELETE key:** removes selected file(s) from the list.

### Dark theme

A custom stylesheet is applied:

```css
QMainWindow { background: #2b2b2b; color: #e8e8e8; }
QProgressBar { background: #1e1e1e; border: 1px solid #555; }
QProgressBar::chunk { background: #2ea02e; }
QListWidget::item:selected { background: #2e5e2e; color: #fff; }
QCheckBox { color: #e8e8e8; }
```

This ensures consistent colors across all widgets in a dark GTK theme.

### Log handling

| Setting | Behavior |
|---------|----------|
| "Save logs to a file" | Checked |
| Log file | `<source>/pdfs-to-epub-<HHMM>.log` or user-specified |
| Each log line | Appended to file |

The log console in the GUI updates live via signals from the worker, and the
file is written asynchronously to avoid blocking the UI thread.

---

## Summary of differences

| Aspect | CLI (`pdfs-to-epub.sh`) | GUI (`pdfs-to-epub-gui.py`) |
|--------|-------------------------|------------------------------|
| **Output layout** | Markdown in `<source>/output/subdir/<base>.md`<br>EPUB next to source PDF | Markdown in `<output>/base/<base>.md`<br>EPUB next to source PDF |
| **EPUB job** | Background (`&`) process | Synchronous inside worker thread |
| **Window pause** | Active (`wait_for_window`) | Not implemented |
| **Settings persistence** | Environment variables | YAML file (`pdfs-to-epub-gui-settings.yaml`) |
| **PDF discovery** | `find` on a directory | Drag & drop, or folder selection |
| **Error handling** | `|| true` tolerant; failures logged | Signals emitted; failures logged |
| **Intermediate files** | Kept by default | Deletable via "Keep?" dialog |
| **File list** | N/A | `QListWidget` with extended selection |
