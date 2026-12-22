# DESIGN-CLI.md — pdfs-to-epub.sh

**Author:** Vijay Mahrra — [https://github.com/vijinho](https://github.com/vijinho) — vijay@yoyo.org

A design reference for the `pdfs-to-epub.sh` script in this project. It explains
what the script does, in English, with pseudo-code, so the pipeline can be
re-implemented or re-coded in another programming language.

The script converts a folder of PDF files into a folder of Markdown files and
EPUB3 e-books. It is a bash orchestration script around three external tools:

- **marker_single** (Surya OCR engine) — PDF → Markdown
- **pandoc** — Markdown → EPUB3
- **pypdfium2** (via `lib/extract_pdf_meta.py`) — PDF metadata extraction

Optional: **epubcheck** (EPUB validation), **conda** (environment activation),
**torch** (GPU acceleration).

The shared pipeline design (hardware detection, conda activation, requirements
check, per-PDF processing, metadata injection, EPUB generation, environment
variables, output layout, error handling, dependencies) lives in
**`DESIGN-COMMON.md`** — read that first. This document covers only the bash
CLI-specific parts.

---

## Versioning

The project uses Semantic Versioning (`vMAJOR.MINOR.PATCH`) for stable releases.
Each stable version is a commit on the `stable` branch, tagged `vMAJOR.MINOR.PATCH`;
`CHANGES.md` lists the changes between each stable version.

## 1. High-level flow

```
parse CLI args
  → activate conda env (if needed)
  → detect hardware (CPU/RAM/GPU) and fill defaults
  → check requirements (print yes/no per dependency)
  → resolve source dir and output dir
  → map window name → end hour
  → for each PDF (sorted by path, null-separated):
        wait_for_window()          # pause outside processing window
        skip if Markdown already exists (but still build EPUB)
        else:
          run marker_single      # OCR → Markdown
          inject metadata        # YAML front matter
          build EPUB in background
  → wait for background EPUB jobs
  → print summary
```

PDFs are processed **serially** (one at a time) to keep GPU memory predictable.
EPUB generation runs in the **background** (`&`) so OCR of the next PDF is not
blocked by EPUB building.

---

## 2. Command-line interface

```
./pdfs-to-epub.sh [options] <source_dir> [output_dir]
```

| Option | Meaning | Default |
|---|---|---|
| `--window <name>` | Processing window: `default` (00:00–06:59), `economy7` (00:00–07:59), `off` | `default` |
| `--parallel <n>` | `SURYA_INFERENCE_PARALLEL` (GPU workers) | auto-detected from VRAM |
| `--dpi <n>` | `SURYA_OCR_DPI` / `SURYA_LAYOUT_DPI` / `SURYA_DETECTOR_DPI` | 96 |
| `--detector-batch-size <n>` | `DETECTOR_BATCH_SIZE` (pages per detection batch) | auto-detected from VRAM |
| `--output <dir>` | Output folder for Markdown files | `<source_dir>/output` |
| `--help` / `-h` | Print help + debug info + requirements check, exit 0 | — |

Both `--opt value` and `--opt=value` forms are accepted. `--` separates options
from positional arguments. Unknown options exit with code 2. No arguments →
print help, exit 0.

Positional args:

- `<source_dir>` (required) — folder containing PDFs, **or a single PDF file**
  (its folder is used as the source).
- `[output_dir]` (optional) — folder for Markdown files. Positional output wins
  over `--output`; `--output` wins over the default.

Default behaviour (no output folder): Markdown files go in `<source_dir>/output`,
and EPUBs go in the same folder as the source PDF. If an explicit output folder
is given, EPUBs go next to the Markdown file instead.

---

## 3. Window mapping

Window mapping (all windows start at midnight):

- `default` → end hour 7 (00:00–06:59)
- `economy7` → end hour 8 (00:00–07:59)
- `off` / `none` → end hour 24 (no pause)
- unknown → error, exit 2

---

## 4. Main processing loop

### 4.1 Counting

- `total` = number of `*.pdf` files in `source_dir` (case-insensitive, recursive,
  null-separated `find`).
- Pre-scan: count PDFs whose matching Markdown already exists
  (`output/<rel_dir>/<base>/<base>.md`) → `already_converted`.
- Counters: `count` (converted this run), `skipped` (already done),
  `window_count` (converted this window), `total_converted`.

### 4.2 Per-PDF processing (sorted by full path)

For each PDF:

1. `wait_for_window(remaining)` — if current hour ≥ window end hour, print a
   pause message, sleep until midnight, and reset `window_count`.
2. Compute `rel_path` (PDF path relative to source dir) and `base` (filename
   without extension).
3. Output dir for the book: `<output_dir>/<dirname of rel_path>`; create it.
4. Markdown path: `<out_dir>/<base>/<base>.md`
5. EPUB path:
   - explicit output given → `<out_dir>/<base>/<base>.epub`
   - otherwise → `<dirname of PDF>/<base>.epub` (next to the source PDF)
6. If the Markdown already exists:
   - increment `skipped`, print `[SKIPPED]`
   - run `make_epub` in the **background** and `continue`
7. Otherwise:
   - Run `marker_single` with env vars (see DESIGN-COMMON.md §6)
   - Command: `marker_single <pdf> --strip_existing_ocr --output_dir <out_dir>`
   - Failure is tolerated (`|| true`)
   - If the expected Markdown file exists:
     - increment `count`, `window_count`, `total_converted`
     - `inject_metadata <pdf> <md>`
     - `make_epub <md> <epub>` in the **background**
   - Else: print `[WARN]`

### 4.3 Background EPUB jobs

After the loop: `wait` (with `|| true`) to let background `make_epub` jobs finish.

### 4.4 Summary

Prints total converted, skipped, converted this window, and where EPUBs and
Markdowns were saved.

---

## 5. Helper: `wait_for_window`

```
args: remaining PDF count (for display)
now_hour = current hour (0-23)
if now_hour >= WINDOW_END_HOUR:
    wait_secs = seconds until midnight
    print "[PAUSE] Converted <window_count> file(s) this window."
    print "        <remaining> PDF(s) remaining in queue."
    print "        Outside processing window … Sleeping …"
    sleep "$wait_secs"
    window_count = 0
```

---

## 6. Helper: `print_help` / `print_debug_info` / `check_requirements`

- `print_help`: usage + environment variables (with auto-detected defaults and
  existing values) + debug info + requirements check.
- `print_debug_info`: CPU cores + model, RAM, GPU name + VRAM, ROCm/CUDA
  support, conda env/binary, tool availability.
- `check_requirements`: as in DESIGN-COMMON.md §4.

---

## 7. Exit codes and error handling

- `set -euo pipefail` (strict mode).
- Unknown option → exit 2. Unknown window → exit 2.
- No arguments → help, exit 0.
- `marker_single` failure → tolerated (`|| true`); missing Markdown → warning.
- `pandoc` failure → reported, not fatal.
- `inject_metadata` failure → not fatal (mktemp/trap cleanup).
- `wait` for background jobs → `|| true`.
