# pdfs-to-epub

**Status:** v1.6.0 (tagged on `main`)

Convert PDFs to Markdown + EPUB3 books, fully automated.

`pdfs-to-epub.sh` (Bash) and `pdfs-to-epub-gui.py` (PySide6 GUI) implement the same pipeline: OCR via `marker_single` (Surya) → metadata injection (PyPDFium2) → EPUB3 via Pandoc. Built for batch-converting folders of PDFs into metadata-carrying EPUB3 books that are also usable as LLM-ingestible Markdown.

## Features

`marker_single` is an OCR engine, not a workflow — it converts a PDF to Markdown and stops. `pdfs-to-epub` adds:

- **Metadata-first** — PDF metadata (title, author, subject, creator, date) is injected as YAML front matter; Markdown is self-describing and routable without re-parsing the PDF.
- **EPUBs carry the metadata** — Pandoc inherits the front matter, so EPUB metadata matches the source.
- **Deliberately slow OCR** — serial, high DPI (default 96, up to 1200), auto-detected parallelism; speed trades for quality, and serial order keeps GPU memory predictable.
- **Batch-oriented** — whole folders, sorted, deduplicated, resumable; Markdown + EPUB in one pass.
- **Desktop GUI** — drag & drop, progress bars + ETA, hideable log console, persisted settings, light/dark theme, bundled OFL fonts, crash-resume.
- **Hardware auto-detection** — CPU cores, RAM, GPU VRAM (NVIDIA/AMD) → parallel workers, detector batch size, thread counts.
- **EPUB generation** — Pandoc → EPUB3, optional `epubcheck` validation.
- **Processing windows** — pause outside e.g. 00:00–06:59.
- **Crash-resume** — `.progress.json` per output folder: `done` skipped, `failed`/`pending` retried, unknown PDFs fall back to Markdown-existence check (GUI and CLI).
- **Configurable markdown retention** — `keep_markdown`, default keep; honored by CLI and GUI.
- **Machine-readable output** — `--json`: JSON summary to stdout; human output suppressed, warnings on stderr.
- **Conda auto-activation** — `markerpdf` env.
- **Requirements check + debug info** — CPU/RAM/GPU/VRAM/tool availability on startup and help page.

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

(all tools: see `pdfs-to-epub --help`)

## Platform support

- **Linux** — fully tested. `pdfs_to_epub/platform.py` delegates to the Linux probes (`/proc`, `nvidia-smi`/`rocm-smi`/`amdsmi`, conda). This is the reference platform.
- **macOS** — experimental. `sysctl`/`system_profiler`/`nvidia-smi` probes and a `launch-gui.command` launcher; untested.
- **Windows** — experimental, stubbed. The GUI launcher (`launch-gui.bat`) prints an experimental banner; platform shims raise `UnsupportedPlatformError` rather than mis-detect.
- **FreeBSD** — experimental, stubbed (detected via `os.uname()`).
- Dispatch lives in `pdfs_to_epub/platform.py`; call sites never touch `sys.platform` directly.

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

Settings (persisted to `settings.yaml`): run-during-hours toggle + Start/Stop hours (unchecked by default), parallel workers, detector batch size, DPI, OCR backend, output folder, save logs (+Log file row), keep intermediary markdown (default on), sans/mono font with preview, dark/light theme toggle.

The GUI re-reads `.progress.json` per output folder each run: `done` PDFs are skipped, `failed`/`pending` are retried, untracked PDFs fall back to the Markdown-existence check. Markdown created this run is deleted if "Keep intermediary markdown files" is off (already-converted files are never touched).

### CLI

```bash
pdfs-to-epub [options] <source_dir> [output_dir]
```

Or from a repo checkout (no install required):

```bash
./pdfs-to-epub.sh [options] <source_dir> [output_dir]
```

Defaults come from `settings.yaml` (the same file the GUI uses).
Precedence: CLI option > env var > `settings.yaml` > auto-detection. Default file:
`~/.config/pdfs-to-epub/settings.yaml` (repo `settings.yaml` as dev fallback).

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

- **Markdown** → `<output>/<rel_subfolders>/<base>/<base>.md` (images alongside; CLI preserves subfolders, GUI flattens by default, `preserve_folders` setting mirrors the CLI exactly).
- **EPUB** → CLI/GUI: next to Markdown (explicit output) or next to source PDF (default).
- **`.progress.json`** → `<output_dir>/.progress.json` — per-PDF status (`pending`/`done`/`failed`) keyed by absolute PDF path; shared by CLI and GUI. Resume skips `done`, retries `failed`/`pending`.
- Already-converted PDFs (matching `.md`) are skipped; the CLI still rebuilds the EPUB on skip, the GUI skips entirely.
- Intermediary Markdown created this run is deleted when `keep_markdown` is false — CLI and GUI.

## Testing

```bash
python3 -m pytest tests/    # with the markerpdf conda env active
```

Full guide — suite layout, the three layers (pure-logic real tests / end-to-end
with OCR monkeypatched / integration-gated golden / skip-stubs), the coverage gate,
and the rules: [docs/TESTING.md](docs/TESTING.md).

`tests/` covers the pure-logic library modules and, with the OCR subprocess
monkeypatched out, the main programs: CLI `main()` (dry-run JSON, converted/failed/skipped,
keep-markdown, progress-file bookkeeping), GUI `ConversionWorker` (skip/done/failed loop,
signals, resume), `pipeline.run_pipeline` (counting/early-skip).

Not testable this way: the real OCR run — `marker_single` needs the markerpdf env and a GPU.
The `integration` marker (`pytest -m integration`) is registered but intentionally empty.
Verify real conversions manually via `--dry-run --json` plus a small sample run.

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
2. Hardware detection → parallel workers, batch size, thread counts (respecting CLI options and env vars)
3. Requirements check (yes/no per dependency)
4. Crash-resume check — `.progress.json` skips `done`, retries `failed`/`pending`
5. OCR — `marker_single` per PDF, serial, sorted order
6. Metadata injection — `metadata.py` (standalone helper `extract_pdf_meta.py`) prepends YAML front matter
7. EPUB generation — Pandoc → EPUB3 (background in CLI), optional `epubcheck` validation
8. Intermediary cleanup — delete Markdown created this run if `keep_markdown` is false

The GUI additionally loads the bundled OFL fonts (Sora + Intel One Mono) at startup and applies the configured theme and font family before the window is built.

## Project structure

```
pdfs-to-epub.sh      Thin Bash shim — conda activation + calls the console script
pdfs-to-epub-gui.py  Desktop GUI (PySide6)
launch-gui.sh        Bash wrapper to launch the GUI
pdfs_to_epub/        Installable package (CLI and GUI both use it): pipeline (orchestration), cli (CLI main), marker/epub (OCR/EPUB backends), ocr (backend abstraction),
                     window_hours + epub_jobs (shared window math + background job spawn/tracker), settings, metadata, hardware, platform (OS dispatch), progress,
                     conda, verify, eta, json_utils, cleanup (intermediary-Markdown deletion), extract_pdf_meta (standalone helper)
pyproject.toml       Package metadata + console script (`pdfs-to-epub`)
assets/fonts/        Bundled OFL 1.1 fonts (Sora + Intel One Mono, Regular + Bold) with OFL.txt — loaded via QFontDatabase at startup
docs/                User guide, design reference, roadmap, GUI images
samples/             Sample PDFs (gitignored)
output/              Default output folder (gitignored)
README.md            User docs
AGENTS.md            Guidance for coding agents
CONTRIBUTING.md      Contribution guidelines
LICENSE              MIT
.gitignore           Ignores output/, samples/*.pdf, samples/output/, settings.yaml, build/, *.egg-info/, dist/, *.log
```

## Git workflow

Branches: `main` (working + released). Before every change: checkpoint commit;
never `git add -A`. After verification: commit on `main`, bump `pyproject.toml`'s version,
update `CHANGES.md`. Release: rename Unreleased → version section, tag on `main`.
Prefixes: `checkpoint:`, `stable:`, `fix:`, `feat:`, `docs:`, `chore:`. See [AGENTS.md](AGENTS.md).

## Limitations

- GUI flattens subfolders (`<output_dir>/<base>/`) by default; `preserve_folders` setting mirrors the CLI (`<output_dir>/<rel_subfolders>/<base>/`).
- Both use whole-hour windows only (CLI: 00:00–06:59 / 00:00–07:59; GUI: Start/Stop Hour 00–23).
- CLI sleeps outside the window until it next opens; GUI only warns (no sleep).
- OCR'd Markdown is untrusted input: `sanitize_markdown` is regex-based and best-effort for the front matter/title; raw HTML in the body is passed to pandoc verbatim (it is how OCR page-anchor spans survive). Do not run this on untrusted PDFs without reviewing output; the EPUB is not sanitized end-to-end.

Patches welcome — see [CONTRIBUTING.md](CONTRIBUTING.md).

## Versioning

Semantic Versioning (`vMAJOR.MINOR.PATCH`). Changes between releases are tracked in [CHANGES.md](CHANGES.md).

## Design reference

See [docs/DESIGN.md](docs/DESIGN.md) — a unified design reference covering both implementations, written in plain English pseudo-code (no programming language).

## Guides

See [docs/USER-GUIDE.md](docs/USER-GUIDE.md) — batch conversion, GUI usage, troubleshooting FAQ.

## Author

Vijay Mahrra — [https://github.com/vijinho](https://github.com/vijinho) — vijay@yoyo.org

## License

MIT — see [LICENSE](LICENSE). The bundled fonts in `assets/fonts/` are
licensed under the SIL Open Font License 1.1 — see `assets/fonts/OFL.txt`
(Sora — The Sora Project Authors; Intel One Mono — The Intel One Mono
Project Authors).
