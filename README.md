# pdfs-to-epub

[toc]

**Turn your scanned PDF library into readable EPUBs and LLM-ready Markdown — right on your own GPU.**

Scanned PDFs are a dead end: fine in a PDF viewer, flat the moment you want to read a book on a tablet, feed a chapter to an LLM, or organize a big collection. pdfs-to-epub fixes that — drop in a folder, walk away, get navigable EPUBs and clean Markdown back.

It's built for real libraries — 200+ books, where OCR quality matters more than speed and the output is meant to slot straight into an AI workflow.

**Quick start:** `./pdfs-to-epub.sh <source_dir>` (or the GUI: `./launch-gui.sh`) — from a repo checkout, with the `pdfs-to-epub` conda env active.

**Why you'll like it:**

- **AMD GPU first-class** — native ROCm support for RX 7000/7900 series. No CUDA drama, no NVIDIA card needed.
- **Surya 2.5 VLM** — 62% fewer output tokens, native table recognition (HTML with colspan/rowspan), inline LaTeX math, 0.1% failure rate.
- **Batch-first** — resume/checkpoint, parallel processing, run-during-hours scheduling for cheaper overnight GPU use.
- **Dual output** — EPUB *and* Markdown from a single pass.

Under the hood, `pdfs-to-epub.sh` (Bash) and `pdfs-to-epub-gui.py` (PySide6) share one friendly pipeline: OCR via `surya_ocr` (Surya 2.5) → metadata injection (PyPDFium2) → EPUB3 via Pandoc.

## How it stacks up

**Where this project sits:** the only tool that combines **Surya 2.5 + AMD GPU + batch-first workflow + dual output**. `epubOCR` is the closest in spirit (fidelity-first, confidence-aware) but is single-book and on the older Surya 2. `pdf-craft` is the most feature-rich (translation, 6.8k stars) but requires NVIDIA or a paid API. `pdf2epub3` is the best fit for born-digital PDFs, though it falls back to Tesseract for scans.

| | **pdfs-to-epub** | [epubOCR](https://github.com/rivaborn/epubOCR) | [pdf-craft](https://github.com/oomol-lab/pdf-craft) | [pdf2epub3](https://github.com/girisandeep/pdf2epub) |
|---|---|---|---|---|
| **OCR** | Surya 2.5 VLM | Surya 2 | DeepSeek OCR | PyMuPDF + Tesseract/RapidOCR |
| **GPU** | AMD ROCm + NVIDIA | NVIDIA/Apple | NVIDIA only | Apple MPS/CPU |
| **Batch + resume** | ✅ | ❌ | ⚠️ opt-in | ❌ |
| **Dual output (EPUB + MD)** | ✅ | ✅ | ✅ | ✅ (EPUB only) |
| **GUI** | ✅ | ❌ | ❌ | ❌ |

Also in the table: [pdf2epub](https://github.com/jfensign/pdf2epub) (inbox watcher, EPUBCheck gate).

**Why no translation?** Translation is a separate workload (model choice, API keys/quota, output policy) and belongs in a dedicated tool — translate the finished EPUB/Markdown (e.g. pdf-craft). The ❌ is intentional.

## What you get

`surya_ocr` is an OCR engine, not a workflow — it converts a PDF to Markdown and stops. pdfs-to-epub brings the rest of the toolbox:

- **Batch-first with crash-resume** — whole folders, sorted, deduplicated; `.progress.json` per output folder (`done` skipped, `failed`/`pending` retried, unknown PDFs fall back to a Markdown-existence check; GUI and CLI).
- **Dual output** — Markdown *and* EPUB3 from a single OCR pass (Pandoc inherits the front matter, so the EPUB matches the source).
- **Hardware auto-detection** — CPU cores, RAM, GPU VRAM (NVIDIA/AMD) → parallel workers and thread counts.
- **Processing windows** — pause outside, e.g. 00:00–06:59 (CLI sleeps; GUI warns).
- **Quality report** — per-block confidence scores flag bad scans so you know what to re-scan.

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

(tool availability: `pdfs-to-epub --check` / `--setup`; hardware detection: `--info`)

### OCR backend

The default engine is **surya** (Surya 2.5 VLM). The backend seam is designed for
further engines: a new backend = one `SuryaBackend`-style class + one
`register_backend` call in `pdfs_to_epub/ocr.py` — settings validation is
automatic (`_parse_backend` checks `available_backends()`).

- List registered backends: `pdfs-to-epub --list-backends` (`--json` for machine-readable).
- Override the backend for a run: `pdfs-to-epub --ocr-backend surya <source_dir>`
  (or `ocr_backend: surya` in settings.yml — the GUI dropdown writes the same key).

## Hardware requirements

| Component | Min (works) | Recommended | Notes |
|-----------|-------------|--------------|-------|
| GPU | none (CPU fallback) | AMD RX 7000/7900-series (ROCm) or NVIDIA | Surya 2.5 runs via llama.cpp; AMD ROCm is the reference path; Apple Silicon (Metal) experimental |
| VRAM | 4 GB | 8–16 GB+ | 4–8 GB → 2 workers, 8–16 GB → 4, ≥16 GB → 8 (`auto_parallel()`) |
| RAM | 4 GB | 16 GB+ | CPU-only: <2 GB → 1 worker, <8 GB → 2, else min(cores, 4) |
| CPU cores | 2 | 8+ | Caps parallel workers |
| Disk | several GB | — | miniconda env + Surya 2.5 model weights + llama.cpp ROCm build + pandoc + output space |
| OS | Linux (Ubuntu 22.04+) | Linux | macOS verified (see Platform support); Windows not supported (see roadmap) |

- **AMD (ROCm)** — primary path: `rocm-smi`/`amdsmi` probe, `llama-server` ROCm build in the `surya` env. RX 6700 XT / 7700 XT / 7900XTX (≥8 GB VRAM) is a sensible sweet spot.
- **NVIDIA** — `nvidia-smi` probe; tested path.
- **Apple Silicon** — Metal backend via llama.cpp, docs-only; no `--platform` flag yet.
- **CPU-only** — works (serial-ish, 4-worker cap), but Surya 2.5 is GPU-bound in practice; expect ~5–10× slower and no auto parallelism beyond 2–4 workers.
- `--parallel` overrides the VRAM/RAM auto-pick; `--dpi`/`--lang` are cosmetic.
- `pdfs-to-epub --setup` prints the detected CPU/RAM/GPU/VRAM bar before any conversion, and `--help` embeds the same numbers.

## Platform support

- **Linux** — fully tested; `pdfs_to_epub/platform.py` delegates to Linux probes (`/proc`, `nvidia-smi`/`rocm-smi`/`amdsmi`, conda). This is the reference platform.
- **macOS** — verified working (2026-12-27, M1 Pro): `sysctl`/`system_profiler`/`nvidia-smi` probes, `launch-gui.command` launcher, `surya` conda env (python 3.12), PySide6 GUI. See [docs/setup-macos.md](docs/setup-macos.md).
- **Windows** — not supported. The pipeline is POSIX-only; platform shims raise `UnsupportedPlatformError` by design (see `docs/roadmap.md` § A). The GUI launcher (`launch-gui.bat`) prints an experimental banner.
- **FreeBSD** — experimental, stubbed (detected via `os.uname()`).
- Dispatch lives in `pdfs_to_epub/platform.py`; call sites never touch `sys.platform` directly.

## Installation

```bash
# 1. miniconda (https://docs.conda.io/en/latest/miniconda.html)
conda create -y -n pdfs-to-epub python=3.12
conda activate pdfs-to-epub
pip install surya-ocr pypdfium2

# 2. pandoc (system package)
sudo apt-get install pandoc

# 3. optional: epubcheck
sudo apt-get install epubcheck

# 4. llama-server (required by Surya 2.5) — llama.cpp ROCm build, on PATH.
#    surya-ocr does not install it. Build from llama.cpp (cmake, ROCm backend):
#    https://github.com/ggml-org/llama.cpp — put the binary on PATH.
#    The CLI checks for it at startup and prints a build hint if it's missing.
```

> **Python packaging notes**
> - `requirements.in` (and its lockfile `requirements-lock.txt`) pins the
>   *runtime* deps only: `PyYAML`, `pypdfium2`, `PySide6`. Dev tools
>   (`pytest`, `pytest-qt`, `ruff`, `pytest-cov`) live in the `dev` extra — install with
>   `pip install -e '.[dev]'` (used by CI).
> - `surya-ocr` is intentionally not in `requirements.in`: it is installed by
>   `./setup.sh` into the `pdfs-to-epub` conda env (see below), which also brings
>   the `surya_ocr` binary and the llama-server Metal/ROCm build.

### Package managers

- **macOS (all Macs): Homebrew is preferred.** Use `brew install` for `pandoc`,
  `llama.cpp` (Metal build), `epubcheck`, and `brew install --cask miniconda` for
  conda itself. One consistent, reproducible baseline across the Macs; avoid
  mixing vendor installers.
- **x86 PCs (Linux/Windows): Homebrew is equally recommended for compatibility
  and reproducibility** — brew provides one consistent package set across
  distros instead of per-distro `apt`/`dnf`/`pkg` divergence, and its versioned
  bottles make a fresh machine reproducible from a single `brew bundle` list.
  On Linux, brew works on x86_64 (`https://brew.sh`). distro package managers
  (apt/dnf/pacman) remain supported where brew is impractical.

### Apple Silicon (macOS, `darwin-arm64`)

Same steps as Linux, except:
- Install miniconda via `brew install --cask miniconda`.
- `surya_ocr` runs via llama.cpp with the Metal backend (not ROCm) — the conda env ships the `llama-server` metal build. No ROCm wheels, no `rocminfo`.
- `pandoc`/`epubcheck` via `brew install pandoc` / `brew install epubcheck`.
- Linux-specific probes (`rocm-smi`/`amdsmi`, ROCm-specific docs) do not apply; `pdfs_to_epub/platform.py` dispatches `darwin` → `macos`, and the GUI/CLI fall back to plain llama.cpp. Apple Silicon is verified (2026-12-27); full macOS layout, traps and checklist: [docs/setup-macos.md](docs/setup-macos.md). There is no `--platform darwin-arm64` flag yet (docs-only first).

## Docker (optional)

A headless container wraps the CLI (OCR → Markdown → EPUB). The PySide6 GUI
stays on the host — it needs a display.

```bash
docker compose run --rm pdfs-to-epub            # converts ./samples → ./output
# or directly:
docker build -t pdfs-to-epub . && docker run --rm -v "$PWD/samples:/data/input:ro" -v "$PWD/output:/data/output" pdfs-to-epub /data/input /data/output
```

Smoke-test the image without invoking Surya/torch (CI, or a quick local check):

```bash
docker run --rm pdfs-to-epub --check   # probes tools, writes nothing
```

GPU passthrough (ROCm/CUDA): install the NVIDIA Container Toolkit and uncomment
the `deploy:` block in `docker-compose.yml`; the stock PyPI `surya-ocr` wheel
then uses the host GPU. CPU-only is the default.

## Usage

### Desktop GUI (recommended)

```bash
./launch-gui.sh
```

First run (or after a fresh clone) detects the environment and fixes it
automatically: creates the `pdfs-to-epub` conda env if missing, then installs
`PyYAML`, `pypdfium2`, `PySide6` and `surya-ocr` into it.

If you don't know what you're doing, just run **`./setup.sh`** once — it
walks you through the same checks with the plain-English explanation.

Flags for the GUI launcher: `./launch-gui.sh --check` (report only,
exit non-zero if anything is missing) and `./launch-gui.sh --no-install`
(report + print manual steps, no installs). The shared logic lives in
`scripts/lib/env.sh` (sourced by `scripts/ensure-env.sh`, `setup.sh`,
`launch-gui.sh` and `pdfs-to-epub.sh`).

Drag & drop PDFs/folders onto the drop zone (or Add PDFs… / Add Folder…), press Convert, and watch progress bars and a log console (hidden by default — click "Show Log"). EPUBs are saved next to the source PDFs (explicit output folder: inside it).

Settings (persisted to `settings.yml`): run-during-hours toggle + Start/Stop hours (unchecked by default), parallel workers, DPI, OCR backend, output folder, save logs (+Log file row), keep intermediary markdown (default on), sans/mono font with preview, dark/light theme toggle.

The GUI re-reads `.progress.json` per output folder each run: `done` PDFs are skipped, `failed`/`pending` are retried, untracked PDFs fall back to the Markdown-existence check. Markdown created this run is deleted if "Keep intermediary markdown files" is off (already-converted files are never touched, and only the `.md` files are removed — never the emptied-folder sweep — so EPUBs/covers in the same folder survive). The EPUB build runs on a temp copy of the Markdown, so the source `.md` is never rewritten by a failed/killed build.

### CLI

```bash
pdfs-to-epub [options] <source_dir> [output_dir]
```

**Live progress tail** — watch a run from another terminal:

```bash
pdfs-to-epub --watch <output_dir>
```

Renders a live TUI: progress bar, done/pending/failed counts, failure reasons
(with timestamps) and files currently in flight. Ctrl-C to exit.

Or from a repo checkout (no install required):

```bash
./pdfs-to-epub.sh [options] <source_dir> [output_dir]
```

Defaults come from `settings.yml` (the same file the GUI uses).
Precedence: CLI option > env var > `settings.yml` > auto-detection. Default file:
`~/.config/pdfs-to-epub/settings.yml` (repo `settings.yml` as dev fallback).

| Argument | Description | Default |
|----------|-------------|---------|
| `<source_dir>` | Folder containing the PDFs (or a single PDF file) | required |
| `[output_dir]` | Folder for Markdown files | `output` subfolder within the source folder |

**Conversion**

| Option | Description | Default |
|--------|-------------|---------|
| `--window <name>` | `off` (no pause), `default` (00:00–06:59) | `off` |
| `--parallel <n>` | `SURYA_INFERENCE_PARALLEL` | auto-detected (8 ≥16 GB VRAM, 4 ≥8 GB, 2 ≥4 GB, `min(cpu_cores,4)` no GPU) |
| `--jobs <n>` | — (cross-PDF thread pool) | `1` (serial) |
| `--dpi <n>` | `IMAGE_DPI_HIGHRES` | auto-detected (96/192) |
| `--settings <path>` | Path to the settings.yml file to read defaults from | `~/.config/pdfs-to-epub/settings.yml` |
| `--dry-run` | Print what would be done without doing it | — |
| `--verbose` | Print extra debug output (env vars, per-PDF actions) | — |
| `--version` | Print the version and exit | — |
| `--json` | Emit a machine-readable JSON summary (`total`/`converted`/`skipped`/`failed`/`window_count` + per-PDF status + failures) to stdout; human output suppressed, warnings to stderr | — |
| `--pages 1-50,83` | 1-indexed inclusive range to OCR (default: all pages) | — |
| `--lang <BCP47>` | EPUB language tag (also via `lang` in settings.yml) | `en` |
| `--calibre` | Push finished EPUBs into the Calibre library (also via `calibre` in settings.yml) | off |
| `--strict-epub` | Fail the EPUB job if epubcheck reports ERROR/FATAL (also via `strict_epub` in settings.yml) | off |
| `--watch <output_dir>` | Live-tail `.progress.json` (Ctrl-C to exit); positional arg = output dir | — |
| `--help` | Show help and exit | — |

**Backends**

| Option | Description | Default |
|--------|-------------|---------|
| `--list-backends` | List available OCR backends (name, availability, default) and exit | — |
| `--ocr-backend NAME` | OCR backend override for this run; persists to settings.yml (alias `--backend`); `--list-backends` shows registered names | settings `ocr_backend` (`surya`) |

**Environment**

| Option | Description | Default |
|--------|-------------|---------|
| `--setup` | Check + report environment and exit | — |
| `--check` | Probe the environment, list missing tools, exit (never writes files) | — |
| `--info` | Print OS / arch / CPU / GPU detection table and exit | — |
| `--snapshot` | Record the current environment into the lockfile and exit | — |
| `--verify` | Diff live environment against the lockfile; exit 0 match / 1 required drift / 2 optional-only drift | — |
| `--verify-restore` | Print exact reinstall commands for drifting tools (never modifies anything; refuses mid-run) | — |
| `--lock <path>` | Path to environment.lock | `<repo root>/environment.lock` |

**Maintenance**

| Option | Description | Default |
|--------|-------------|---------|
| `--cleanup` | Sweep orphan `.tmp`/`.lock`/`.progress.json` files older than 24h under the given dir (never touches `.run.lock`) and exit | — |
| `--cleanup-dry-run` | Report what `--cleanup` would remove without deleting (implies `--cleanup`) | — |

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
- Folder layout: source-relative subfolders are preserved under the output root
  (same-stem PDFs in different subfolders never collide); set `preserve_folders: false`
  in settings.yml (or uncheck it in the GUI) for a flat `<output>/<stem>/<stem>.md` layout.

## Testing

```bash
.venv/bin/python -m pytest tests/    # hermetic; no conda env needed
.venv/bin/python -m pytest -m gui    # pytest-qt widget tests (marker gui)
```

Full guide — what the suite covers, the layers (pure-logic real tests / end-to-end with OCR monkeypatched / pytest-qt GUI widget tests / integration-gated golden), the coverage gate, and the rules: [docs/testing.md](docs/testing.md).

## Running multiple instances

Per output folder, not per machine — one active run per `<output_dir>` (second instance fails fast, dry-run unaffected); different folders may run concurrently. Not guarded: cross-folder resource contention (each instance loads the OCR models). Full details: [docs/design.md](docs/design.md) → Running multiple instances.

## Limitations

- GUI namespaces by source parent, same as the CLI (`<output_dir>/<rel_subfolders>/<base>/`).
- Both use whole-hour windows only (CLI: `default` 00:00–06:59; GUI: Start/Stop Hour 00–23).
- CLI sleeps outside the window until it next opens; GUI only warns (no sleep).
- OCR'd Markdown is untrusted input: `sanitize_markdown` is regex-based and best-effort for the front matter/title; raw HTML in the body is passed to pandoc verbatim (it is how OCR page-anchor spans survive). Do not run this on untrusted PDFs without reviewing output; the EPUB is not sanitized end-to-end.

Patches welcome — see [CONTRIBUTING.md](CONTRIBUTING.md).

## Versioning

Semantic Versioning (`vMAJOR.MINOR.PATCH`). Changes between releases are tracked in [CHANGELOG.md](CHANGELOG.md).

## Guides

- [docs/user-guide.md](docs/user-guide.md) — batch conversion, GUI usage, troubleshooting FAQ.
- [docs/design.md](docs/design.md) — pipeline internals, CLI/GUI layout.
- [docs/testing.md](docs/testing.md) — test suite layout, coverage gate.
- [docs/benchmarking.md](docs/benchmarking.md) — comparing OCR backends on the CLI (bounded pages, `--json`, timed runs).
- [docs/environment-locking.md](docs/environment-locking.md) — environment snapshot/verify/restore workflow.
- [docs/roadmap.md](docs/roadmap.md) — planned improvements + out-of-scope decisions.
- [docs/refactoring-guide.md](docs/refactoring-guide.md) - a guide/prompt that can be used for refactoring the project.
- [docs/security.md](docs/security.md) — security rules: validation, secrets, file-system, deps, logging.
- [BUGS.md](BUGS.md) — confirmed defects.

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
docs/                user-guide.md, design.md, testing.md, roadmap.md, environment-locking.md, GUI images
samples/             Sample PDFs (gitignored)
output/              Default output folder (gitignored)
README.md / AGENTS.md / CONTRIBUTING.md / CHANGELOG.md / BUGS.md / docs/
LICENSE              MIT
```

## Author

Vijay Mahrra — [https://github.com/vijinho](https://github.com/vijinho) — vijay@yoyo.org

## License

MIT — see [LICENSE](LICENSE). The bundled fonts in `assets/fonts/` are licensed under the SIL Open Font License 1.1 — see `assets/fonts/OFL.txt` (Sora — The Sora Project Authors; Intel One Mono — The Intel One Mono Project Authors).
