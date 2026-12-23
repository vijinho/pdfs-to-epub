# pdfs-to-epub

**Status:** stable — v1.0.0

Convert PDFs to Markdown + EPUB books, fully automated.

`pdfs-to-epub.sh` is a Bash script that orchestrates a multi-stage conversion
pipeline: OCR (via [marker_single](https://github.com/datalab/marker) / Surya),
metadata injection (via PyPDFium2), and EPUB generation (via Pandoc). It is
built for batch-converting folders of PDFs into readable, EPUB3-formatted
books.

A desktop GUI (`pdfs-to-epub-gui.py`, launched via `launch-gui.sh`) re-implements
the same pipeline as a PySide6 application with drag & drop, file selectors, a
settings dialog, progress bars, a log console, and a dark theme.

## Abstract — why this is different from marker

`marker_single` (and the `marker` project it comes from) is an excellent OCR
engine, but it is a **tool**, not a workflow. It converts a PDF to Markdown and
stops there. `pdfs-to-epub` is built around it as a complete pipeline with a
specific purpose: turning a folder of PDFs into clean, metadata-carrying EPUB3
books that are **also usable as LLM-ingestible Markdown**.

What it does differently:

- **Metadata-first.** Before anything else, the PDF's own metadata (title,
  author, subject, creator, date — via PyPDFium2) is extracted and injected as
  YAML front matter into the Markdown. The Markdown is therefore not just raw
  OCR text: it is a self-describing document that other applications and LLM
  ingestion pipelines can read and route (title, author, date, subject) without
  re-parsing the PDF.
- **EPUBs carry the metadata.** The Pandoc EPUB3 output inherits the YAML front
  matter, so the EPUB's metadata (title, author, etc.) matches the source PDF
  instead of being a generic "untitled" book.
- **Deliberately slow OCR.** OCR is intentionally not rushed. The pipeline runs
  `marker_single` serially (one PDF at a time), with the OCR/layout/detector DPI
  set to a high value (default 96, up to 1200) and parallel inference workers
  and detector batch size auto-detected from the hardware. The trade-off is speed
  for maximum quality: a slow, careful scan beats a fast, sloppy one for
  printed text, and the serial order keeps GPU memory predictable.
- **Batch-oriented.** It processes a whole folder of PDFs (sorted, deduplicated,
  skipping already-converted files) rather than a single file, and it produces
  both deliverables (Markdown + EPUB) in one pass.
- **Desktop GUI.** The same pipeline is also available as a PySide6 desktop app
  with drag & drop, progress bars, a hideable log console, and persisted
  settings — so it can be run by non-technical users without touching the CLI.

In short: marker does the OCR; `pdfs-to-epub` adds the metadata layer, the
EPUB packaging, the batch orchestration, and the desktop interface on top of it.

## Features

- **OCR with GPU acceleration** — uses `marker_single` (Surya) with automatic
  GPU/CPU detection.
- **Hardware auto-detection** — detects CPU cores, RAM, and GPU VRAM
  (NVIDIA / AMD ROCm / AMD) and sets sensible defaults for parallel workers,
  detector batch size, and thread counts.
- **Metadata injection** — reads PDF metadata (title, author, subject, creator,
  date) and injects it as YAML front matter into the Markdown.
- **EPUB generation** — converts Markdown to EPUB3 via Pandoc, with optional
  `epubcheck` validation.
- **Processing windows** — pauses conversion outside a configurable window
  (e.g. 00:00–06:59) so the machine stays unbothered at night.
- **Desktop GUI** — a PySide6 application with drag & drop, file selectors, a
  settings dialog (with persisted settings), progress bars, a hideable log
  console, and a dark theme.
- **Conda auto-activation** — activates the `markerpdf` conda env if it is not
  already active.
- **Requirements check** — prints a yes/no answer per dependency at startup
  and on the help page.
- **Debug info** — the help page shows CPU, RAM, GPU, VRAM, ROCm/CUDA support,
  and tool availability.

## Requirements

| Tool | Required | Purpose |
|------|----------|---------|
| `marker_single` | yes | OCR (via `marker-pdf`) |
| `pandoc` | yes | EPUB generation |
| `python3` | yes | Metadata injection |
| `pypdfium2` | optional | PDF metadata extraction |
| `epubcheck` | optional | EPUB validation |
| `conda` | optional | Conda env activation |
| `torch` | optional | GPU acceleration |

## Installation

1. Install [miniconda](https://docs.conda.io/en/latest/miniconda.html).
2. Create the conda environment:

   ```bash
   conda create -y -n markerpdf python=3.11
   conda activate markerpdf
   pip install marker-pdf pypdfium2 torch
   ```

3. Install `pandoc` (system package):

   ```bash
   sudo apt-get install pandoc
   ```

4. Optionally install `epubcheck` for EPUB validation:

   ```bash
   sudo apt-get install epubcheck
   ```

## Usage

### Desktop GUI (recommended)

```bash
./launch-gui.sh
```

The GUI lets you drag & drop PDFs or folders onto the drop zone (or use the
Add PDFs… / Add Folder… buttons), press Convert, and watch progress bars and a
log console (hidden by default — click "Show Log" to reveal it). EPUBs are saved in a `<base>/` subfolder next to the source PDFs. Settings are persisted to
`pdfs-to-epub-gui-settings.yaml`. The settings dialog (wider than the original)
lets you toggle "Run During Set Hours?" (unchecked by default — Start/Stop Hour
rows are hidden when unchecked), set parallel workers, detector batch size, and
DPI (a dropdown of typical printed-text values: 50, 64, 96, 128, 150, 200, 300, 400, 500, 600, 1200), choose an output folder,
and optionally save logs (the Log file row appears only when "Save logs:" is
checked).

### Bash CLI

```bash
./pdfs-to-epub.sh [options] <source_dir> [output_dir]
```

### Arguments

| Argument | Description | Default |
|----------|-------------|---------|
| `<source_dir>` | Folder containing the PDFs (or a single PDF file) | required |
| `[output_dir]` | Folder for Markdown files | subfolder `output` within the source folder |

### Options

| Option | Description | Default |
|--------|-------------|---------|
| `--window <name>` | Processing window: `default` (00:00–06:59), `economy7` (00:00–07:59, midnight–8am), or `off` (no pause) | `default` |
| `--parallel <n>` | `SURYA_INFERENCE_PARALLEL` — parallel inference workers | auto-detected (8 on ≥16 GB VRAM, 4 on ≥8 GB, 2 on ≥4 GB, `min(cpu_cores, 4)` with no GPU) |
| `--dpi <n>` | `SURYA_OCR`/`SURYA_LAYOUT`/`SURYA_DETECTOR_DPI` | `96` |
| `--detector-batch-size <n>` | `DETECTOR_BATCH_SIZE` — pages per detection batch | auto-detected (64 on ≥16 GB VRAM, 48 on ≥8 GB, 32 on ≥4 GB; no GPU: 32 on ≥16 GB RAM, 16 on ≥8 GB, 8 otherwise) |
| `--output <dir>` | Output directory for Markdown files | subfolder `output` within the source folder |
| `--help` | Show help (including debug info) | — |

### Examples

```bash
# Convert all PDFs in a folder (defaults: ./output subfolder, EPUB next to PDF)
./pdfs-to-epub.sh /path/to/pdfs

# Convert a single PDF
./pdfs-to-epub.sh /path/to/book.pdf

# Use the economy7 window (midnight–8am) and a custom output folder
./pdfs-to-epub.sh --window economy7 /path/to/pdfs ./output

# Override auto-detected parameters
./pdfs-to-epub.sh --parallel 4 --detector-batch-size 32 --dpi 120 /path/to/pdfs
```

## Output layout

- **Markdown files** go into `<output_dir>/<book>/<book>/<book>.md` (with images and
  metadata JSON alongside). The CLI preserves subfolder structure; the GUI
  flattens subfolders.
- **EPUB files** (CLI) go next to the Markdown when an explicit output folder is
  given, or in the same folder as the source PDF by default. The GUI saves the
  EPUB in a `<base>/` subfolder next to the source PDF.
- PDFs already converted (with a matching `.md`) are skipped. The CLI still
  rebuilds the EPUB on skip; the GUI skips entirely.

## Environment variables

The script reads and respects these variables (existing values win over
auto-detection):

| Variable | Default | Notes |
|----------|---------|-------|
| `SURYA_INFERENCE_PARALLEL` | auto-detected | parallel inference workers |
| `DETECTOR_BATCH_SIZE` | auto-detected | pages per detection batch |
| `SURYA_OCR_DPI` | `96` | OCR resolution |
| `SURYA_LAYOUT_DPI` | `96` | layout prediction resolution |
| `SURYA_DETECTOR_DPI` | `96` | image detection resolution |
| `SURYA_INFERENCE_KEEP_ALIVE` | `true` | keep inference engine alive |
| `OMP_NUM_THREADS` | all cores | OpenMP threads |
| `MKL_NUM_THREADS` | all cores | MKL threads |
| `OPENBLAS_NUM_THREADS` | all cores | OpenBLAS threads |
| `CONDA_DEFAULT_ENV` | — | read-only; used to detect the active env |

## How it works

1. **Conda activation** — if not already in the `markerpdf` env, the script
   locates conda and activates it.
2. **Hardware detection** — reads CPU cores, RAM, and GPU VRAM; sets
   `SURYA_INFERENCE_PARALLEL`, `DETECTOR_BATCH_SIZE`, and thread counts
   (respecting existing env vars and CLI options).
3. **Requirements check** — prints yes/no per dependency.
4. **OCR** — `marker_single` converts each PDF to Markdown (serial, sorted
   order, to keep GPU memory predictable).
5. **Metadata injection** — `extract_pdf_meta.py` reads PDF metadata and
   prepends YAML front matter.
6. **EPUB generation** — Pandoc converts the Markdown to EPUB3 (in the
   background), with optional `epubcheck` validation.

## Project structure

```
pdfs-to-epub.sh      Main script (Bash)
pdfs-to-epub-gui.py  Desktop GUI (PySide6) — re-implements DESIGN.md
launch-gui.sh        Bash wrapper to launch the GUI
lib/
  extract_pdf_meta.py  PDF metadata → YAML front matter helper (Python)
docs/
  images/
    gui-screenshot.png  GUI screenshot (placeholder — replace with a real capture)
samples/
  *.pdf  Sample documents (any PDF in this folder is processed) — gitignored
output/              Default output folder (Markdown + images) — gitignored
DESIGN.md            Unified design reference (CLI + GUI pipeline) — plain-English pseudo-code, no programming language
README.md            User-facing documentation
AGENTS.md            Guidance for coding agents
CONTRIBUTING.md      Contribution guidelines
LICENSE              MIT license
.gitignore           Ignores output/ and samples/*.pdf
```

## Git workflow

This project is tracked in a git repository (branch `main`). The sample
PDF(s) in `samples/` and the generated `output/` folder are gitignored —
only source files are committed.

### Branches

- `main` — the working branch. All changes happen here.
- `stable` — the "known-good" snapshot. Updated only on a successful full
  verification (`bash -n` + full run producing `[EPUB ✓]`). Never force-pushed.

### How changes are managed

1. **Before every change** — commit the current state as a checkpoint so it
   can be rolled back:
   ```bash
   git add -A
   git commit -m "checkpoint: before <what you are about to change>"
   ```
2. **After a successful verification** — commit to the `stable` branch:
   ```bash
   git checkout stable
   git add -A
   git commit -m "stable: <what was verified>"
   git checkout main
   ```
3. **Rollback** — if a change breaks something, roll back to the last
   checkpoint or `stable`:
   ```bash
   git checkout stable
   ```

### Commit message conventions

Use a lowercase prefix so the history is scannable:

- `checkpoint:` — a rollback point before a change
- `stable:` — a successful-verification snapshot on the `stable` branch
- `fix:` — a bug fix
- `feat:` — a new feature
- `docs:` — documentation only
- `chore:` — maintenance (e.g. gitignore, structure)

Example: `fix: correct octal arithmetic in wait_for_window`

### De facto standards

- **One commit per logical step** — do not batch unrelated changes.
- **Commits are atomic** — each commit leaves the project in a working state.
- **Never commit secrets** — no API keys, tokens, or credentials in the repo.
- **Never commit generated files** — `output/`, `samples/*.pdf`, and any `*.log`
  files are gitignored.
- **Keep `.gitignore` in sync** — if a new generated file type appears, add it
  to `.gitignore` before committing.
- **Use `git status` before every commit** — verify what is staged.
- **Do not commit with a dirty working tree** — commit before starting a change,
  and commit after a successful verification.
- **Do not rewrite history** — no `git rebase`, `git reset --hard`, or
  `git commit --amend` on commits that may have been pushed.

## Limitations

The program was not designed for every kind of setup, and a few rough edges are
known:

- The GUI flattens subfolders: PDFs in subfolders are converted into
  `<output_dir>/<base>/` (the CLI preserves the subfolder structure).
- The GUI only supports whole-hour windows (Start/Stop Hour 00–23); the CLI
  also uses whole-hour windows (00:00–06:59 / 00:00–07:59).
- The processing-window pause (`sleep`) is enabled in the CLI, so a run started
  outside the window will wait until midnight before converting.

Patches are welcome — open an issue or submit a pull request. See
[CONTRIBUTING.md](CONTRIBUTING.md) for the workflow.

## Versioning

The project uses [Semantic Versioning](https://semver.org/) (`vMAJOR.MINOR.PATCH`)
for stable releases. Changes between stable versions are tracked in
[CHANGES.md](CHANGES.md).

## Design reference

See [DESIGN.md](DESIGN.md) for a unified design reference covering both
implementations. It is written in plain English pseudo-code (no programming
language), so it can be read without coding knowledge.

## Author

- **Name:** Vijay Mahrra
- **GitHub:** [https://github.com/vijinho](https://github.com/vijinho)
- **Email:** vijay@yoyo.org

## License

This project is licensed under the [MIT License](LICENSE) — see the LICENSE
file for the full text.