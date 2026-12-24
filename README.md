# pdfs-to-epub

**Status:** v1.3.0 (tagged on `stable`)

Convert PDFs to Markdown + EPUB3 books, fully automated.

`pdfs-to-epub.sh` (Bash) and `pdfs-to-epub-gui.py` (PySide6 GUI) implement the same pipeline: OCR via `marker_single` (Surya) → metadata injection (PyPDFium2) → EPUB3 via Pandoc. Built for batch-converting folders of PDFs into metadata-carrying EPUB3 books that are also usable as LLM-ingestible Markdown.

## Why it's different from marker

`marker_single` is an OCR engine, not a workflow — it converts a PDF to Markdown and stops. `pdfs-to-epub` adds:

- **Metadata-first** — PDF metadata (title, author, subject, creator, date) is extracted and injected as YAML front matter, so the Markdown is self-describing and routable without re-parsing the PDF.
- **EPUBs carry the metadata** — Pandoc inherits the front matter, so the EPUB's metadata matches the source PDF.
- **Deliberately slow OCR** — serial processing, high DPI (default 96, up to 1200), auto-detected parallel workers and detector batch size. Speed is traded for quality; serial order keeps GPU memory predictable.
- **Batch-oriented** — whole folders, sorted, deduplicated, skipping already-converted files; produces Markdown + EPUB in one pass.
- **Desktop GUI** — drag & drop, progress bars, hideable log console, persisted settings, light/dark theme toggle, Sora + Intel One Mono fonts (bundled, OFL).

## Features

- OCR with GPU acceleration (`marker_single`, auto GPU/CPU detection)
- Hardware auto-detection (CPU cores, RAM, GPU VRAM — NVIDIA/AMD) → sensible defaults for parallel workers, detector batch size, thread counts
- Metadata injection (title, author, subject, creator, date → YAML front matter)
- EPUB generation (Pandoc → EPUB3, optional `epubcheck` validation)
- Processing windows (pause outside e.g. 00:00–06:59)
- Crash-resume (`.progress.json` per output folder: `done` PDFs are skipped, `failed`/`pending` retried, unknown PDFs fall back to the Markdown-existence check — GUI and CLI)
- Configurable markdown retention (`keep_markdown` checkbox on the settings panel, default keep; the CLI honors the same setting)
- Machine-readable output (`--json` flag — JSON summary to stdout, human output suppressed, warnings on stderr, for scripting with `jq`)
- Desktop GUI (drag & drop, settings dialog with persisted settings, progress bars, hideable log console, light/dark theme toggle, sans/mono font selector with bundled OFL fonts, crash-resume)
- Conda auto-activation (`markerpdf` env)
- Requirements check + debug info (CPU/RAM/GPU/VRAM/tool availability) on startup and help page

## Requirements

| Tool | Required | Purpose |
|------|----------|---------|
| `marker_single` | yes | OCR (via `marker-pdf`) |
| `pandoc` | yes | EPUB generation |
| `python3` | yes | Interpreter |
| `pypdfium2` | optional | PDF metadata extraction |
| `epubcheck` | optional | EPUB validation |
| `conda` | optional | Conda env activation |
| `torch` | optional | GPU acceleration |

## Installation

```bash
# 1. miniconda (https://docs.conda.io/en/latest/miniconda.html)
conda create -y -n markerpdf python=3.11
conda activate markerpdf
pip install marker-pdf pypdfium2 torch

# 2. pandoc (system package)
sudo apt-get install pandoc

# 3. optional: epubcheck
sudo apt-get install epubcheck
```

## Usage

### Desktop GUI (recommended)

```bash
./launch-gui.sh
```

Drag & drop PDFs/folders onto the drop zone (or Add PDFs… / Add Folder…), press Convert, and watch progress bars and a log console (hidden by default — click "Show Log"). EPUBs are saved next to the source PDFs (explicit output folder: inside it).

Settings persist to `settings.yaml` (dialog): "Run During Set Hours?" (unchecked by default; Start/Stop Hour rows hidden when unchecked), parallel workers, detector batch size, DPI, OCR backend, output folder, save logs (Log file row appears only when "Save logs:" is checked), keep intermediary markdown (default checked), sans/mono font with live preview, and dark/light theme via the header toggle (`☀ Light` / `🌙 Dark`).

Per output folder, the GUI re-reads `.progress.json` each run: `done` PDFs are skipped, `failed`/`pending` are retried, untracked PDFs fall back to the Markdown-existence check. Markdown created this run is deleted if "Keep intermediary markdown files" is unchecked (already-converted files are never touched).

### CLI

```bash
pdfs-to-epub [options] <source_dir> [output_dir]
```

Or from a repo checkout (no install required):

```bash
./pdfs-to-epub.sh [options] <source_dir> [output_dir]
```

Default values come from `settings.yaml` — the same file the GUI uses.
Precedence: CLI option > environment variable > `settings.yaml` >
auto-detection. The default settings file is `~/.config/pdfs-to-epub/settings.yaml`
(repo checkout `settings.yaml` is used as a dev fallback).

| Argument | Description | Default |
|----------|-------------|---------|
| `<source_dir>` | Folder containing the PDFs (or a single PDF file) | required |
| `[output_dir]` | Folder for Markdown files | `output` subfolder within the source folder |

| Option | Description | Default |
|--------|-------------|---------|
| `--window <name>` | `off` (no pause), `default` (00:00–06:59), `economy7` (00:00–07:59) | `off` |
| `--parallel <n>` | `SURYA_INFERENCE_PARALLEL` | auto-detected (8 ≥16 GB VRAM, 4 ≥8 GB, 2 ≥4 GB, `min(cpu_cores,4)` no GPU) |
| `--dpi <n>` | `SURYA_OCR`/`SURYA_LAYOUT`/`SURYA_DETECTOR_DPI` | `96` |
| `--detector-batch-size <n>` | `DETECTOR_BATCH_SIZE` | auto-detected (64 ≥16 GB VRAM, 48 ≥8 GB, 32 ≥4 GB; no GPU: 32 ≥16 GB RAM, 16 ≥8 GB, 8 otherwise) |
| `--output <dir>` | Output directory for Markdown files | `output` subfolder within the source folder |
| `--settings <path>` | Path to the settings.yaml file to read defaults from | `~/.config/pdfs-to-epub/settings.yaml` |
| `--dry-run` | Print what would be done without doing it | — |
| `--verbose` | Print extra debug output (env vars, per-PDF actions) | — |
| `--version` | Print the version and exit | — |
| `--json` | Emit a machine-readable JSON summary (`total`/`converted`/`skipped`/`failed`/`window_count` + per-PDF status + failures) to stdout; human output suppressed, warnings to stderr | — |
| `--strict-epub` | Fail the EPUB job if epubcheck reports ERROR/FATAL (also via `strict_epub` in settings.yaml) | off |
| `--ocr-backend <name>` | OCR engine; default `marker` (also via `ocr_backend` in settings.yaml) | `marker` |
| `--help` | Show help (including debug info) | — |

```bash
pdfs-to-epub /path/to/pdfs                               # all PDFs in a folder
pdfs-to-epub /path/to/book.pdf                            # single PDF
pdfs-to-epub --json /path/to/pdfs | jq .failed            # machine-readable summary
pdfs-to-epub --window economy7 /path/to/pdfs ./output
pdfs-to-epub --parallel 4 --detector-batch-size 32 --dpi 120 /path/to/pdfs
```

## Output layout

- **Markdown** → `<output>/<subfolders>/<base>/<base>.md` (images alongside; CLI preserves source subfolders, GUI flattens).
- **EPUB** → CLI: next to the Markdown (explicit output) or next to the source PDF (default). GUI: same rule as the CLI.
- **`.progress.json`** → `<output_dir>/.progress.json` — per-PDF status (`pending`/`done`/`failed`), keyed by absolute PDF path. Shared by CLI and GUI; resume skips `done`, retries `failed`/`pending`.
- PDFs already converted (matching `.md`) are skipped. CLI still rebuilds the EPUB on skip; GUI skips entirely.
- Intermediary Markdown created this run is deleted when `keep_markdown` is false — CLI and GUI.

## Testing

```bash
python3 -m pytest tests/    # with the markerpdf conda env active
```

`tests/` covers the pure-logic library modules and, with the OCR subprocess
monkeypatched out, the main programs themselves — the CLI's `main()`
(dry-run JSON summary, converted/failed/skipped paths, keep-markdown,
progress-file bookkeeping) and the GUI's `ConversionWorker` (skip/done/failed
loop, signals, resume) and `pipeline.run_pipeline` (counting/early-skip).

What cannot be tested this way: the real OCR run itself — `marker_single`
needs the markerpdf env and a GPU. Those live behind the `integration`
pytest marker (`pytest -m integration`), which is unpopulated by design: there
is no CI GPU, and a full conversion would take minutes and a multi-PDF
fixture. Verify real conversions manually via `--dry-run --json` plus an
actual run on a small sample.

The stubs (`pytest.skip` with a reason) cover the pure-OCR/subprocess/GPU-bound
helpers (`marker`, `epub`, pipeline orchestration, CLI main, hardware probes,
`extract_pdf_meta`). See [AGENTS.md](AGENTS.md)
("Tests") for the rules — every library function must have at least a stub.

## Environment variables

Existing values win over auto-detection:

| Variable | Default | Notes |
|----------|---------|-------|
| `SURYA_INFERENCE_PARALLEL` | auto-detected | parallel inference workers |
| `DETECTOR_BATCH_SIZE` | auto-detected | pages per detection batch |
| `SURYA_OCR_DPI` / `SURYA_LAYOUT_DPI` / `SURYA_DETECTOR_DPI` | `96` | OCR / layout / detection resolution |
| `SURYA_INFERENCE_KEEP_ALIVE` | `true` | keep inference engine alive |
| `OMP_NUM_THREADS` / `MKL_NUM_THREADS` / `OPENBLAS_NUM_THREADS` | all cores | thread counts |
| `CONDA_DEFAULT_ENV` | — | read-only; detects the active env |

## How it works

1. Conda activation (if not already in `markerpdf`)
2. Hardware detection → sets parallel workers, batch size, thread counts (respecting existing env vars and CLI options)
3. Requirements check (yes/no per dependency)
4. Crash-resume check — `.progress.json` skips `done` PDFs, retries `failed`/`pending`
5. OCR — `marker_single` per PDF, serial, sorted order
6. Metadata injection — `metadata.py` (standalone helper `extract_pdf_meta.py`) prepends YAML front matter
7. EPUB generation — Pandoc → EPUB3 (background in CLI), optional `epubcheck` validation
8. Intermediary cleanup — delete the Markdown created this run if `keep_markdown` is false

The GUI loads the bundled OFL fonts (Sora + Intel One Mono) at startup and applies the configured theme (dark/light) and font families; `main()` sets the app font and stylesheet before the window is built.

## Project structure

```
pdfs-to-epub.sh      Thin Bash shim — conda activation + calls the console script
pdfs-to-epub-gui.py  Desktop GUI (PySide6)
launch-gui.sh        Bash wrapper to launch the GUI
pdfs_to_epub/        Installable package: pipeline, marker, epub, metadata, hardware, settings, progress, json_utils, cli (CLI and GUI both use it)
pyproject.toml       Package metadata + console script (`pdfs-to-epub`)
assets/fonts/        Bundled OFL 1.1 fonts (Sora + Intel One Mono, Regular + Bold) with OFL.txt — loaded via QFontDatabase at startup
docs/images/         GUI screenshot
samples/             Sample PDFs (gitignored)
output/              Default output folder (gitignored)
DESIGN.md            Unified design reference (plain-English pseudo-code)
README.md            User docs
AGENTS.md            Guidance for coding agents
CONTRIBUTING.md      Contribution guidelines
LICENSE              MIT
.gitignore           Ignores output/, samples/*.pdf, samples/output/, settings.yaml, BUGS.md, REFACTORING.md, build/, *.egg-info/, dist/, *.log
```

## Git workflow

Branches: `main` (working) and `stable` (known-good snapshot, updated only after full verification). Before every change: `git add <files you changed> && git commit -m "checkpoint: before <change>"` — never `git add -A`. After successful verification: commit on `main`, bump `pyproject.toml`'s version in the same commit, and update `CHANGES.md` (Unreleased section). At release time: rename the `Unreleased` section in `CHANGES.md` to the version section, merge `main` to `stable`, tag `vX.Y.Z`. Commit prefixes: `checkpoint:`, `stable:`, `fix:`, `feat:`, `docs:`, `chore:`. See [AGENTS.md](AGENTS.md) for details.

## Limitations

- GUI flattens subfolders (`<output_dir>/<base>/`); CLI preserves them.
- Both use whole-hour windows only (CLI: 00:00–06:59 / 00:00–07:59; GUI: Start/Stop Hour 00–23).
- CLI sleeps outside the window until it next opens; GUI only warns (no sleep).

Patches welcome — see [CONTRIBUTING.md](CONTRIBUTING.md).

## Versioning

Semantic Versioning (`vMAJOR.MINOR.PATCH`). Changes between stable versions are tracked in [CHANGES.md](CHANGES.md).

## Design reference

See [DESIGN.md](DESIGN.md) — a unified design reference covering both implementations, written in plain English pseudo-code (no programming language).

## Guides

See [docs/USER-GUIDE.md](docs/USER-GUIDE.md) — batch conversion, GUI usage, troubleshooting FAQ.

## Author

- **Name:** Vijay Mahrra
- **GitHub:** [https://github.com/vijinho](https://github.com/vijinho)
- **Email:** vijay@yoyo.org

## License

MIT — see [LICENSE](LICENSE). The bundled fonts in `assets/fonts/` are
licensed under the SIL Open Font License 1.1 — see `assets/fonts/OFL.txt`
(Sora — The Sora Project Authors; Intel One Mono — The Intel One Mono
Project Authors).
