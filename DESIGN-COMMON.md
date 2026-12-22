# DESIGN-COMMON.md — shared pipeline design

**Author:** Vijay Mahrra — [https://github.com/vijinho](https://github.com/vijinho) — vijay@yoyo.org

This document holds the parts of the `pdfs-to-epub` pipeline that are **shared
by both implementations**: the bash CLI (`pdfs-to-epub.sh`, see `DESIGN-CLI.md`) and
the PySide6 desktop GUI (`pdfs-to-epub-gui.py`, see `DESIGN-GUI.md`). It is the
single source of truth for the common design; the two per-implementation
documents reference it instead of duplicating it.

The pipeline converts a folder of PDF files into Markdown files and EPUB3
e-books. Both implementations are orchestration scripts around the same three
external tools:

- **marker_single** (Surya OCR engine) — PDF → Markdown
- **pandoc** — Markdown → EPUB3
- **pypdfium2** (via `lib/extract_pdf_meta.py`) — PDF metadata extraction

Optional: **epubcheck** (EPUB validation), **conda** (environment activation),
**torch** (GPU acceleration).

**EPUB is the only deliverable shown to the user.** Markdown files are
intermediate and hidden from the user (they live in the output folder but are
never presented as the result).

---

## Versioning

The project uses Semantic Versioning (`vMAJOR.MINOR.PATCH`) for stable releases.
Each stable version is a commit on the `stable` branch, tagged `vMAJOR.MINOR.PATCH`;
`CHANGES.md` lists the changes between each stable version.

## 1. High-level flow

```
parse args / launch
  → activate conda env (if needed)
  → detect hardware (CPU/RAM/GPU) and fill defaults
  → check requirements (print yes/no per dependency)
  → resolve source dir and output dir
  → for each PDF (sorted by path):
        skip if Markdown already exists (but still build EPUB)
        else:
          run marker_single      # OCR → Markdown
          inject metadata        # YAML front matter
          build EPUB
  → summary
```

PDFs are processed **serially** (one at a time) to keep GPU memory predictable.
EPUB generation runs in the background (bash CLI) or synchronously inside the
worker thread (GUI) so the log stays ordered and the progress bar is accurate.

---

## 2. Hardware auto-detection

Detected via:

- CPU cores: `nproc` (bash) / `os.cpu_count()` (GUI)
- RAM: `MemTotal` from `/proc/meminfo` (MB)
- GPU: `nvidia-smi` (NVIDIA), `rocm-smi` or `amdsmi` (AMD).
  VRAM in MB: NVIDIA → `memory.total` (already MB); AMD → `VRAM Total Memory (B)`
  bytes ÷ 1,048,576.

Auto-detected defaults (only applied when the user did not set the value):

- `SURYA_INFERENCE_PARALLEL`: VRAM ≥ 16 GB → 8; ≥ 8 GB → 4; ≥ 4 GB → 2; no GPU →
  `min(cpu_cores, 4)`; always capped by CPU cores
- `DETECTOR_BATCH_SIZE`: VRAM ≥ 16 GB → 64; ≥ 8 GB → 48; ≥ 4 GB → 32; no GPU →
  RAM ≥ 16 GB → 32; ≥ 8 GB → 16; else → 8
- `OMP_NUM_THREADS` / `MKL_NUM_THREADS` / `OPENBLAS_NUM_THREADS`: all CPU cores
  (only if unset)

Explicit CLI options, settings, and pre-existing environment variables take
precedence over auto-detection.

---

## 3. Conda / marker_single detection

If `marker_single` is not in PATH:

1. Look for `conda.sh` in `~/miniconda3`, `~/anaconda3`, `~/miniforge3`,
   `~/mambaforge`, `~/.conda` (each `etc/profile.d/conda.sh`).
2. Fallback: derive the path from `conda info --base`.
3. `source conda.sh`, then `conda activate markerpdf`.
4. If activation fails or `marker_single` is still missing, warn and continue
   (do not abort).

The bash CLI activates the env in the current shell; the GUI resolves the
absolute path to `marker_single` (via `shutil.which` or a scan of the conda
env's `bin/marker_single`) and calls it directly.

---

## 4. Requirements check

Prints a yes/no per dependency:

- Required: `marker_single`, `pandoc`, `python3`
- Optional: `pypdfium2` (metadata), `epubcheck` (validation), `conda`, `torch`

Prints "Required requirements met: yes/no". Does **not** abort on missing
required tools — it only reports.

---

## 5. Source/output resolution

- If the source is a file, use its parent folder.
- Resolve the source dir to an absolute path.
- Default output dir: `<source_dir>/output` (created with `mkdir -p`).
- Explicit output (CLI arg / GUI setting) controls where EPUBs go:
  - no explicit output → EPUBs go next to the source PDF
  - explicit output → EPUBs go next to the Markdown file

---

## 6. Per-PDF processing

For each PDF (sorted by path):

1. Compute `base` (filename without extension) and the output dir
   `<output_dir>/<dirname of rel_path>` (e.g. `output/subdir/` for a PDF in a
   subfolder).
2. Markdown path: `<output_dir>/<dirname of rel_path>/<base>/<base>.md`
3. EPUB path:
   - explicit output → `<output_dir>/<dirname of rel_path>/<base>/<base>.epub`
   - otherwise → `<dirname of PDF>/<base>.epub` (next to the source PDF)
4. If the Markdown already exists:
   - increment `skipped`
   - build the EPUB (background in the bash CLI, synchronous in the GUI)
   - continue
5. Otherwise:
   - Run `marker_single <pdf> --strip_existing_ocr --output_dir <output_dir>`
     with env vars:
     - `SURYA_INFERENCE_KEEP_ALIVE=true`
     - `SURYA_INFERENCE_PARALLEL=<parallel>`
     - `DETECTOR_BATCH_SIZE=<batch>`
     - `SURYA_OCR_DPI=<dpi>`, `SURYA_DETECTOR_DPI=<dpi>`, `SURYA_LAYOUT_DPI=<dpi>`
   - Failure is tolerated (logged, not fatal).
   - If the expected Markdown file exists:
     - increment `converted`
     - inject metadata (YAML front matter)
     - build the EPUB
   - Else: print `[WARN]`, count as failed.

---

## 7. Metadata injection (`inject_metadata`)

- If the Markdown file already starts with `---`, do nothing.
- Otherwise run `lib/extract_pdf_meta.py <pdf>` to stdout and prepend the
  output to the Markdown.

### `lib/extract_pdf_meta.py` (metadata extraction)

```
args: pdf path
try:
    doc = pypdfium2.PdfDocument(pdf)
    meta = doc.get_metadata_dict()  (drop empty values)
    doc.close()
except Exception:
    meta = {}

base = basename(pdf); stem = base without extension
title = meta['Title'] or stem with '_' and '-' replaced by spaces
author = meta['Author'] or ''
subject = meta['Subject'] or ''
creator = meta['Creator'] or ''
date = parse CreationDate or ModDate (regex D:YYYYMMDD...) → YYYY-MM-DD
        else today's date

print YAML front matter:
  ---
  title: "<title>"        (quotes escaped)
  author: "<author>"      (if present)
  subject: "<subject>"    (if present)
  creator: "<creator>"    (if present)
  lang: en
  date: "YYYY-MM-DD"
  ---
```

---

## 8. EPUB generation (`make_epub`)

```
args: md_file, epub_file (default: md_file with .epub extension)

if epub_file exists:
    log "[EPUB SKIP] <name>"; return

run:
    pandoc <md> --from=gfm --to=epub3 --output=<epub>
                --resource-path=<dirname of md> --toc --toc-depth=2 --split-level=1
    capture stderr; do NOT let set -e / the worker kill the process

if pandoc exits non-zero:
    log "[EPUB ✗] <name>"
elif epubcheck is available and reports warnings:
    log "[EPUB ⚠] <name>"
else:
    log "[EPUB ✓] <name>"
```

---

## 9. Environment variables

| Variable | Purpose | Default |
|---|---|---|
| `SURYA_INFERENCE_PARALLEL` | GPU inference workers | auto (CPU/GPU/RAM) |
| `DETECTOR_BATCH_SIZE` | Pages per detection batch | auto (CPU/GPU/RAM) |
| `SURYA_OCR_DPI` / `SURYA_LAYOUT_DPI` / `SURYA_DETECTOR_DPI` | OCR/layout/detector resolution | 96 |
| `SURYA_INFERENCE_KEEP_ALIVE` | Keep inference engine alive | `true` |
| `OMP_NUM_THREADS` / `MKL_NUM_THREADS` / `OPENBLAS_NUM_THREADS` | Thread counts | all cores |
| `CONDA_DEFAULT_ENV` | Read-only; used to detect active env | — |

---

## 10. Output layout

```
<source_dir>/
  book1.pdf
  subdir/book2.pdf

<output_dir>/                    (default: <source_dir>/output)
  book1/book1.md                 (intermediate, hidden from user)
  book1/book1.epub               (explicit output only)
  book1/_page_0_Picture_3.jpeg   (images from OCR)
  subdir/book2/book2.md
  subdir/book2/book2.epub        (explicit output only)

EPUBs (default, no explicit output): next to the source PDF
  <source_dir>/book1.epub
  <source_dir>/subdir/book2.epub
```

---

## 11. Error handling

- `marker_single` failure → tolerated (logged as `[WARN]`, not fatal); the file
  is counted as failed.
- `marker_single` timeout (1h) → logged, file counted as failed.
- `pandoc` failure → logged as `[EPUB ✗]`, not fatal.
- `epubcheck` warnings → logged as `[EPUB ⚠]`, not fatal.
- Metadata injection failure → logged as `[WARN]`, not fatal.
- Cancel → the worker breaks out of the loop and emits `finished`.
- No PDFs added → warning dialog, conversion not started.
- Conversion already running → Convert button disabled.

---

## 12. Dependencies

- **marker_single** (OCR, from `markerpdf` conda env)
- **pandoc** (EPUB)
- **python3** (metadata helper)
- **pypdfium2** (optional, metadata)
- **epubcheck** (optional, validation)
- `lib/extract_pdf_meta.py` (shared with the bash CLI)

The bash CLI additionally uses **bash** and **conda**; the GUI additionally
uses **PySide6**.
