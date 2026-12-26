# pdfs-to-epub

[toc]

**Turn your scanned PDF library into readable EPUBs and LLM-ready Markdown — right on your own GPU.**

Here's the deal: scanned PDFs are a dead end. They look fine in a PDF viewer and fall flat the moment you want to read a book on a tablet, feed a chapter to an LLM, or organize a big collection. pdfs-to-epub fixes that. Drop in a folder, walk away, and come back to navigable EPUBs and clean Markdown sitting right next to the sources.

It's built for real libraries — 200+ books, where OCR quality matters more than speed and the output is meant to slot straight into an AI workflow.

**Quick start:** `./pdfs-to-epub.sh <source_dir>` (or the friendly GUI: `./launch-gui.sh`).

**Why you'll like it:**

- **AMD GPU first-class** — native ROCm support for RX 7000/7900 series. No CUDA drama, no NVIDIA card needed.
- **Surya 2.5 VLM** — 62% fewer output tokens, native table recognition (HTML with colspan/rowspan), inline LaTeX math, 0.1% failure rate. Genuinely impressive.
- **Batch-first** — resume/checkpoint, parallel processing, run-during-hours scheduling for cheaper overnight GPU use.
- **Dual output** — EPUB *and* Markdown from a single pass.

Under the hood, `pdfs-to-epub.sh` (Bash) and `pdfs-to-epub-gui.py` (PySide6) share one friendly pipeline: OCR via `surya_ocr` (Surya 2.5) → metadata injection (PyPDFium2) → EPUB3 via Pandoc.

## How it stacks up

**Where this project sits:** the only tool that combines **Surya 2.5 + AMD GPU + batch-first workflow + dual output**. `epubOCR` is the closest in spirit (fidelity-first, confidence-aware) but is single-book and on the older Surya 2. `pdf-craft` is the most feature-rich (translation, 6.8k stars) but requires NVIDIA or a paid API. `pdf2epub3` is the best fit for born-digital PDFs, though it falls back to Tesseract for scans.

| | **pdfs-to-epub** | [epubOCR](https://github.com/rivaborn/epubOCR) | [pdf-craft](https://github.com/oomol-lab/pdf-craft) | [pdf2epub3](https://github.com/girisandeep/pdf2epub) | [pdf2epub](https://github.com/jfensign/pdf2epub) |
|---|---|---|---|---|---|
| **OCR engine** | Surya 2.5 (VLM) | Surya 2 (VLM) + pluggable | DeepSeek OCR / Unlimited OCR | PyMuPDF (born-digital) + Tesseract/RapidOCR (scans) | Docling + OCRmyPDF |
| **GPU** | AMD ROCm (RX 7000/7900) + NVIDIA | NVIDIA (vLLM) / Apple Silicon (llama.cpp) | NVIDIA CUDA only | Apple Silicon MPS / CPU | CPU/GPU (Docker) |
| **Batch mode** | ✅ Folder, resume/checkpoint, parallel | ❌ Single book | ⚠️ Concurrent executor (opt-in) | ✅ Folder | ✅ Inbox watcher |
| **Output** | EPUB3 + Markdown | EPUB3 | EPUB3 + Markdown | EPUB3 | EPUB3 |
| **Tables** | ✅ Native HTML (Surya 2.5) | ✅ (Surya 2) | ✅ | ✅ (Docling) | ✅ (Docling) |
| **Math** | ✅ Native LaTeX (Surya 2.5) | — | ✅ | ✅ (MathML, opt-in) | — |
| **Chapter/TOC** | ✅ (heading detection) | ✅ | ✅ | ✅ | ✅ |
| **Resume / checkpoint** | ✅ | ❌ | ❌ | ❌ | ❌ |
| **Scheduling** | ✅ Run-during-hours (economy window) | ❌ | ❌ | ❌ | ❌ |
| **Hardware auto-detect** | ✅ (CPU/RAM/VRAM) | ❌ | ❌ | ❌ | ❌ |
| **Quality report** | ✅ Per-block confidence | ✅ Confidence → facsimile fallback | ❌ | ❌ | ✅ EPUBCheck gate |
| **EPUBCheck gate** | ⚠️ Optional (`--strict-epub`) | ❌ | ❌ | ❌ | ✅ Always-on, failures quarantine |
| **Watch / inbox mode** | ❌ (one-shot batch) | ❌ (per-book) | ❌ | ❌ | ✅ Docker watch service + quarantine |
| **Verification depth** | ⚠️ Per-block confidence | ✅ Fidelity verifier + degeneracy guards + cross-engine consensus | ❌ | ❌ | ⚠️ EPUBCheck + report |
| **Excerpt / page-window** | ❌ Whole books only | ❌ | ❌ | ❌ | ✅ `--start-page N` / `--max-pages M` |
| **Per-book report artifact** | ⚠️ JSON summary + `.progress.json` | ⚠️ manifest + page-image manifest | ❌ | ❌ | ✅ `.report.md` / `.report.json` + `.metadata.json` |
| **Translation** | ❌ | ❌ | ✅ | ❌ | ❌ |
| **GUI** | ✅ PySide6 | ❌ | ❌ | ❌ | ❌ |

**Why no translation?** Translation (body text in the Markdown/EPUB, optionally bilingual, PDF write-back) is a deliberately separate step, not a pipeline stage. pdfs-to-epub converts aggressively and stops; translation is a different workload — model choice, API keys/quota, output policy — that belongs in a dedicated tool. Pipeline:

```
pdfs-to-epub <source_dir> [output_dir]   # OCR → Markdown → EPUB
# then translate the finished EPUB/Markdown, e.g. pdf-craft, epub-translator
```

A `translate_to` flag would mean embedding an LLM backend, pipeline stage, and resumed-progress semantics into this tool — which is what pdf-craft is for. The ❌ in the matrix is intentional and not a gap.

## What you get

`surya_ocr` is an OCR engine, not a workflow — it converts a PDF to Markdown and stops. pdfs-to-epub brings the rest of the toolbox:

- **Metadata-first** — PDF metadata (title, author, subject, creator, date) becomes YAML front matter, so your Markdown self-describes and routes itself without re-parsing the PDF.
- **EPUBs carry the metadata** — Pandoc inherits the front matter, so the EPUB matches the source.
- **Quality-first OCR** — serial, high DPI (default 96, up to 1200), auto-detected parallelism. Speed trades for quality, and serial order keeps GPU memory predictable.
- **Batch-oriented** — whole folders, sorted, deduplicated, resumable; Markdown + EPUB in one pass.
- **Desktop GUI** — drag & drop, progress bars + ETA, hideable log console, persisted settings, light/dark theme, bundled OFL fonts, crash-resume.
- **Quality report** — per-block confidence scores flag bad scans so you know what to re-scan.
- **Hardware auto-detection** — CPU cores, RAM, GPU VRAM (NVIDIA/AMD) → parallel workers and thread counts.
- **EPUB generation** — Pandoc → EPUB3, optional `epubcheck` validation.
- **Processing windows** — pause outside, e.g. 00:00–06:59.
- **Crash-resume** — `.progress.json` per output folder: `done` skipped, `failed`/`pending` retried, unknown PDFs fall back to a Markdown-existence check (GUI and CLI).
- **Configurable markdown retention** — `keep_markdown`, default keep; honored by CLI and GUI.
- **Machine-readable output** — `--json`: JSON summary to stdout; human output suppressed, warnings on stderr.
- **Conda auto-activation** — the `surya` env.
- **Requirements check + debug info** — CPU/RAM/GPU/VRAM/tool availability on startup and the help page.

## Changes from the previous Surya 2 version

Upgraded Surya 2 → 2.5: 1.3–1.7× faster, native tables/math, 0.1% failure rate. Full detail: [CHANGELOG.md](CHANGELOG.md).

## Requirements

| Tool | Required | Purpose |
|------|----------|---------|
| `surya_ocr` | yes | OCR (via `surya-ocr`, llama.cpp + ROCm) |
| `pandoc` | yes | EPUB generation |
| `python3` | yes | Interpreter |
| `pypdfium2` | optional | PDF metadata extraction |
| `epubcheck` | optional | EPUB validation |
| `conda` | optional but recommended | Conda env activation (`surya` env) |
| `llama-server` | yes | Serves the Surya 2.5 VLM (llama.cpp, ROCm) |

(all tools: see `pdfs-to-epub --help`)

## Hardware requirements

| Component | Min (works) | Recommended | Notes |
|-----------|-------------|--------------|-------|
| GPU | none (CPU fallback) | AMD RX 7000/7900-series (ROCm) or NVIDIA | Surya 2.5 runs via llama.cpp; AMD ROCm is the reference path; Apple Silicon (Metal) experimental |
| VRAM | 4 GB | 8–16 GB+ | 4–8 GB → 2 workers, 8–16 GB → 4, ≥16 GB → 8 (`auto_parallel()`) |
| RAM | 4 GB | 16 GB+ | CPU-only: <2 GB → 1 worker, <8 GB → 2, else min(cores, 4) |
| CPU cores | 2 | 8+ | Caps parallel workers |
| Disk | several GB | — | miniconda env + Surya 2.5 model weights + llama.cpp ROCm build + pandoc + output space |
| OS | Linux (Ubuntu 22.04+) | Linux | macOS/Windows are stubbed (see Platform support) |

- **AMD (ROCm)** — primary path: `rocm-smi`/`amdsmi` probe, `llama-server` ROCm build in the `surya` env. RX 6700 XT / 7700 XT / 7900XTX (≥8 GB VRAM) is a sensible sweet spot.
- **NVIDIA** — `nvidia-smi` probe; tested path.
- **Apple Silicon** — Metal backend via llama.cpp, docs-only; no `--platform` flag yet.
- **CPU-only** — works (serial-ish, 4-worker cap), but Surya 2.5 is GPU-bound in practice; expect ~5–10× slower and no auto parallelism beyond 2–4 workers.
- `--parallel` overrides the VRAM/RAM auto-pick; `--dpi`/`--lang` are cosmetic.
- `pdfs-to-epub --setup` prints the detected CPU/RAM/GPU/VRAM bar before any conversion, and `--help` embeds the same numbers.

## Platform support

- **Linux** — fully tested; `pdfs_to_epub/platform.py` delegates to Linux probes (`/proc`, `nvidia-smi`/`rocm-smi`/`amdsmi`, conda). This is the reference platform.
- **macOS** — experimental. `sysctl`/`system_profiler`/`nvidia-smi` probes and a `launch-gui.command` launcher; untested.
- **Windows** — experimental, stubbed. The GUI launcher (`launch-gui.bat`) prints an experimental banner; platform shims raise `UnsupportedPlatformError` rather than mis-detect.
- **FreeBSD** — experimental, stubbed (detected via `os.uname()`).
- Dispatch lives in `pdfs_to_epub/platform.py`; call sites never touch `sys.platform` directly.

## Installation

```bash
# 1. miniconda (https://docs.conda.io/en/latest/miniconda.html)
conda create -y -n surya python=3.12
conda activate surya
pip install surya-ocr pypdfium2

# 2. pandoc (system package)
sudo apt-get install pandoc

# 3. optional: epubcheck
sudo apt-get install epubcheck
```

### Apple Silicon (macOS, `darwin-arm64`)

Same steps as Linux, except:
- Install miniconda via `brew install --cask miniconda`.
- `surya_ocr` runs via llama.cpp with the Metal backend (not ROCm) — the conda env ships the `llama-server` metal build. No ROCm wheels, no `rocminfo`.
- `pandoc`/`epubcheck` via `brew install pandoc` / `brew install epubcheck`.
- Linux-specific probes (`rocm-smi`/`amdsmi`, ROCm-specific docs) do not apply; `pdfs_to_epub/platform.py` dispatches `darwin` → `macos`, and the GUI/CLI fall back to plain llama.cpp. Apple Silicon is verified via this docs page; there is no `--platform darwin-arm64` flag yet (docs-only first).

## Usage

### Desktop GUI (recommended)

```bash
./launch-gui.sh
```

First run (or after a fresh clone) detects the environment and fixes it
automatically: creates the `surya` conda env if missing, then installs
`PyYAML`, `pypdfium2`, `PySide6` and `surya-ocr` into it.

If you don't know what you're doing, just run **`./setup.sh`** once — it
walks you through the same checks with the plain-English explanation.

Flags for the GUI launcher: `./launch-gui.sh --check` (report only,
exit non-zero if anything is missing) and `./launch-gui.sh --no-install`
(report + print manual steps, no installs). The shared logic lives in
`scripts/lib/env.sh` (sourced by `scripts/ensure-env.sh`, `setup.sh`,
`launch-gui.sh` and `pdfs-to-epub.sh`).

Drag & drop PDFs/folders onto the drop zone (or Add PDFs… / Add Folder…), press Convert, and watch progress bars and a log console (hidden by default — click "Show Log"). EPUBs are saved next to the source PDFs (explicit output folder: inside it).

Settings (persisted to `settings.yaml`): run-during-hours toggle + Start/Stop hours (unchecked by default), parallel workers, DPI, OCR backend, output folder, save logs (+Log file row), keep intermediary markdown (default on), sans/mono font with preview, dark/light theme toggle.

The GUI re-reads `.progress.json` per output folder each run: `done` PDFs are skipped, `failed`/`pending` are retried, untracked PDFs fall back to the Markdown-existence check. Markdown created this run is deleted if "Keep intermediary markdown files" is off (already-converted files are never touched, and only the `.md` files are removed — never the emptied-folder sweep — so EPUBs/covers in the same folder survive). The EPUB build runs on a temp copy of the Markdown, so the source `.md` is never rewritten by a failed/killed build.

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
| `--window <name>` | `off` (no pause), `default` (00:00–06:59) | `off` |
| `--parallel <n>` | `SURYA_INFERENCE_PARALLEL` | auto-detected (8 ≥16 GB VRAM, 4 ≥8 GB, 2 ≥4 GB, `min(cpu_cores,4)` no GPU) |
| `--dpi <n>` | `IMAGE_DPI_HIGHRES` | `96` |
| `--settings <path>` | Path to the settings.yaml file to read defaults from | `~/.config/pdfs-to-epub/settings.yaml` |
| `--dry-run` | Print what would be done without doing it | — |
| `--verbose` | Print extra debug output (env vars, per-PDF actions) | — |
| `--version` | Print the version and exit | — |
| `--json` | Emit a machine-readable JSON summary (`total`/`converted`/`skipped`/`failed`/`window_count` + per-PDF status + failures) to stdout; human output suppressed, warnings to stderr | — |
| `--strict-epub` | Fail the EPUB job if epubcheck reports ERROR/FATAL (also via `strict_epub` in settings.yaml) | off |
| `--help` | Show help (including debug info) | — |

```bash
pdfs-to-epub /path/to/pdfs                               # all PDFs in a folder
pdfs-to-epub /path/to/book.pdf                            # single PDF
pdfs-to-epub --json /path/to/pdfs | jq .failed            # machine-readable summary
pdfs-to-epub --window default /path/to/pdfs ./output
pdfs-to-epub --parallel 4 --dpi 120 /path/to/pdfs
```

## Output layout

- **Markdown** → `<output>/<rel_subfolders>/<base>/<base>.md` (images alongside; both CLI and GUI namespace by source parent).
- **EPUB** → CLI/GUI: next to Markdown (explicit output) or next to source PDF (default).
- **`.progress.json`** → `<output_dir>/.progress.json` — per-PDF status (`pending`/`done`/`failed`) keyed by absolute PDF path; shared by CLI and GUI. Resume skips `done`, retries `failed`/`pending`.
- Already-converted PDFs (matching `.md`) are skipped; the CLI still rebuilds the EPUB on skip, the GUI skips entirely.
- Intermediary Markdown created this run is deleted when `keep_markdown` is false — CLI and GUI.

## Testing

```bash
.venv/bin/python -m pytest tests/    # hermetic; no conda env needed
```

Full guide — what the suite covers, the four layers (pure-logic real tests / end-to-end with OCR monkeypatched / integration-gated golden / skip-stubs), the coverage gate, and the rules: [docs/testing.md](docs/testing.md).

## Internals

Environment variables (values win over auto-detection), the 8-step pipeline (conda activation → hardware detection → requirements check → crash-resume → OCR → metadata injection → EPUB generation → cleanup), and the GUI's asset loading are developer internals — see [docs/design.md](docs/design.md).

## Running multiple instances

CLI and GUI runs are guarded per output folder, not per machine:

- One active run per `<output_dir>` — the second instance (CLI or GUI) fails fast with `Error: output folder is locked by another instance` (exit 1). Dry-run is not locked. Different output folders may run concurrently (GUI + CLI, CLI + CLI) without conflict.
- Progress bookkeeping (`.progress.json`) is already atomic and flocked, so resume/skip logic stays consistent across instances.
- What is NOT guarded: cross-folder resource contention. Two instances on different folders each load the OCR models, doubling RAM/GPU; runs on the same machine may OOM or thrash. Calibre adds are not deduplicated across instances.

## Limitations

- GUI namespaces by source parent, same as the CLI (`<output_dir>/<rel_subfolders>/<base>/`).
- Both use whole-hour windows only (CLI: `default` 00:00–06:59; GUI: Start/Stop Hour 00–23).
- CLI sleeps outside the window until it next opens; GUI only warns (no sleep).
- OCR'd Markdown is untrusted input: `sanitize_markdown` is regex-based and best-effort for the front matter/title; raw HTML in the body is passed to pandoc verbatim (it is how OCR page-anchor spans survive). Do not run this on untrusted PDFs without reviewing output; the EPUB is not sanitized end-to-end.

Patches welcome — see [CONTRIBUTING.md](CONTRIBUTING.md).

## Versioning

Semantic Versioning (`vMAJOR.MINOR.PATCH`). Changes between releases are tracked in [CHANGELOG.md](CHANGELOG.md).

## Design reference

See [docs/design.md](docs/design.md) — a unified design reference covering both implementations, written in plain English pseudo-code (no programming language).

## Guides

See [docs/user-guide.md](docs/user-guide.md) — batch conversion, GUI usage, troubleshooting FAQ.

## Project structure

```
pdfs-to-epub.sh      Thin Bash shim — conda activation + console script
pdfs-to-epub-gui.py  Desktop GUI (PySide6)
launch-gui.sh        Bash wrapper for the GUI (.command/.bat variants too)
pdfs_to_epub/        Installable package — pipeline (orchestration) + cli (main) +
                     surya_worker/epub (backends) + ocr (registry) + window_hours +
                     epub_jobs + settings + metadata + hardware + platform +
                     progress + conda + verify + eta + json_utils + cleanup +
                     extract_pdf_meta (standalone helper)
pyproject.toml       Package metadata + console script (`pdfs-to-epub`)
assets/fonts/        Bundled OFL 1.1 fonts (Sora + Intel One Mono, Reg+Bold) + OFL.txt
docs/                user-guide.md, design.md, testing.md, roadmap.md, GUI images
samples/             Sample PDFs (gitignored)
output/              Default output folder (gitignored)
README.md / AGENTS.md / CONTRIBUTING.md / CHANGELOG.md / BUGS.md / docs/
LICENSE              MIT
```

## Author

Vijay Mahrra — [https://github.com/vijinho](https://github.com/vijinho) — vijay@yoyo.org

## License

MIT — see [LICENSE](LICENSE). The bundled fonts in `assets/fonts/` are licensed under the SIL Open Font License 1.1 — see `assets/fonts/OFL.txt` (Sora — The Sora Project Authors; Intel One Mono — The Intel One Mono Project Authors).
