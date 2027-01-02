# pdfs-to-epub

[toc]

**Turn a library of scanned PDFs into readable EPUBs and LLM-ready [Markdown](https://daringfireball.net/projects/markdown/) — entirely on your own hardware.**

Scanned PDFs are where books go to die: perfectly good pages, locked inside a format built for printing. A scanned manual cannot be read on a tablet, searched as a whole, or fed to a language model one chapter at a time. pdfs-to-epub opens that lock. Drop in a folder of PDFs, walk away, and return to a shelf of navigable [EPUB3](https://www.w3.org/publishing/epub3/) books and clean, metadata-carrying Markdown — OCR'd by the [Surya](https://github.com/datalab-to/surya) 2.5 vision model, on your own GPU.

It is built for real libraries — hundreds of books, where OCR quality matters more than speed, and where the output is meant to slot straight into an AI workflow.

**Quick start:** `./pdfs-to-epub.sh <source_dir>` (or the desktop GUI: `./launch-gui.sh`, or `./pdfs-to-epub.sh --gui`) — from a repo checkout, with the `pdfs-to-epub` [conda](https://docs.conda.io) env.

**Why you will enjoy using it:**

- **AMD GPUs are first-class** — native [ROCm](https://rocm.docs.amd.com) support for the RX 7000/7900 series; no CUDA required. NVIDIA works too; Apple Silicon is verified (experimental path).
- **Quiet, low-power Mac conversion** — with the opt-in [MLX](https://github.com/ml-explore/mlx) backend, a Mac mini M6 ran a live 5,465-book library (~660k pages) at a measured 0.87 s/page on real books: about a week at ~2–3 kWh — wall time comparable to the NVIDIA/AMD boxes at ~3% of the energy ([docs/user/benchmarking.md](docs/user/benchmarking.md) §15; full case study: [docs/user/large-library-guide.md](docs/user/large-library-guide.md)).
- **State-of-the-art OCR** — the Surya 2.5 VLM produces 62% fewer output tokens than its predecessor, with native table recognition (HTML with colspan/rowspan), inline LaTeX math, and a 0.1% failure rate in our runs.
- **Batch-first by design** — crash-resume, parallel processing, and overnight processing windows: queue a library in the evening and let the GPU work while you sleep.
- **Two deliverables, one pass** — every conversion yields both an EPUB3 and Markdown, so a single run serves your reading and your models alike.

Under the hood, the Bash launcher (`pdfs-to-epub.sh`) and the [PySide6](https://www.riverbankcomputing.com/software/pyside/) GUI share one pipeline: Surya 2.5 OCR → metadata injection ([PyPDFium2](https://pypdfium2.readthedocs.io), plus [Calibre](https://calibre-ebook.com) `metadata.opf` where present) → EPUB3 via [Pandoc](https://pandoc.org).

## Documentation

- **Start here: the [documentation index](docs/index.md)** — every guide, grouped by audience (users, maintainers, agents, records), each with a one-line summary.
- **Users** — [user guide](docs/user/user-guide.md) · [troubleshooting](docs/user/troubleshooting.md) · [environment setup](docs/user/conda-env-setup.md).
- **Maintainers** — [design](docs/dev/design.md) · [testing](docs/dev/testing.md) · [git workflow](docs/dev/git-workflow.md) · [releases](docs/dev/releases.md).
- **Agents** — [AGENTS.md](AGENTS.md) is the standing entry point; [docs/agents/](docs/agents/) carries the session briefings and role prompts; [skills/](skills/) packages them as Agent Skills.

## Comparison with similar tools

**Where this project stands** (facts verified 2026-12-28 against each project's
README/docs and the [GitHub](https://github.com) API): the only tool combining **Surya 2.5 + AMD ROCm /
NVIDIA CUDA / Apple Metal GPU acceleration + a batch-first workflow with
crash-resume + dual Markdown/EPUB3 output**.

The closest alternatives, and where each falls short:

- **`epubOCR`** — closest in spirit: fidelity-first, confidence-aware,
  pluggable engines, GPU-fleet fan-out. But it is a per-book CLI and ships no
  license file.
- **`pdf-craft`** (v2.0.0, ~7.0k★, MIT) — the most feature-rich: a full
  PDF/EPUB translation toolkit that writes translations back onto pages.
  Local OCR needs CUDA NVIDIA or a vendor API.
- **`pdf2epub3`** (AGPL) — the best layout-aware converter for born-digital
  PDFs: columns, tables, footnotes, equations, EPUB3 footnote asides. Folder
  batch but no resume; scans fall back to Tesseract/RapidOCR.

| | **pdfs-to-epub** | [epubOCR](https://github.com/rivaborn/epubOCR) | [pdf-craft](https://github.com/oomol-lab/pdf-craft) | [pdf2epub3](https://github.com/girisandeep/pdf2epub) |
|---|---|---|---|---|
| **OCR engine** | Surya 2.5 VLM (`surya_ocr` via llama-server) | Pluggable: Surya 2 (default, served VLM), Surya 0.17 (local), Qwen2.5-VL, [Tesseract](https://github.com/tesseract-ocr/tesseract), PaddleOCR | DeepSeek OCR / OCR 2, Unlimited OCR, MiniCPM-OCR — local or vendor API | PDF text layer first; scans → Tesseract or [RapidOCR](https://github.com/RapidAI/RapidOCR) |
| **GPU** | AMD ROCm + NVIDIA CUDA + Apple Metal | NVIDIA ([vLLM](https://github.com/vllm-project/vllm)) or [llama.cpp](https://github.com/ggml-org/llama.cpp) (CUDA/Metal/CPU) | CUDA NVIDIA (local) or remote API | Apple MPS/CPU ([Docling](https://github.com/docling-project/docling) layout ~1 s/page; formula model CPU/CUDA) |
| **Born-digital path** | ✅ per-page text-layer vs OCR decision | ✅ preserves born-digital text (PDF input) | ⚠️ page-render OCR (scanned-book focus) | ✅ text layer primary |
| **Batch + resume** | ✅ folders + `.progress.json` crash-resume (CLI + GUI) | ❌ per-book (GPU-fleet fan-out within a book) | ❌ no resume (concurrent OCR executor) | ⚠️ folder batch (`--report`), no resume |
| **Outputs** | Markdown + EPUB3 (Pandoc) | EPUB3 (adaptive reflow/facsimile, page-list nav) | Markdown, EPUB, translated/bilingual EPUB, translated PDF | EPUB3 + self-contained HTML (no Markdown) |
| **Quality signal** | ✅ per-block confidence report + opt-in cross-engine consensus (`--consensus`, Tesseract second pass) | ✅ per-page confidence, CER/WER eval harness, cross-engine consensus | ❌ | ❌ (dev-only corpus accuracy scripts) |
| **Metadata / cover / library** | ✅ PDF + Calibre `metadata.opf` metadata → front matter, rendered cover, optional Calibre push | ❌ | ❌ | ✅ cover + title/author/language detection |
| **GUI** | ✅ PySide6 desktop app | ❌ | ❌ (CLI + Python library) | ❌ |
| **License / maturity** | MIT · v3.15.0 | none · 0★ · 25 commits | MIT · ~7.0k★ · active | AGPL-3.0 · PyPI 1.1.0 · 2★ |

Also notable: [pdf2epub](https://github.com/jfensign/pdf2epub) (MIT — inbox
watcher, docling + [OCRmyPDF](https://ocrmypdf.readthedocs.io), [EPUBCheck](https://github.com/w3c/epubcheck) gate with quarantine reports);
[codicology](https://github.com/bennettftomlin/codicology) (Surya 2 + Tesseract;
EPUB from PDFs, page photos, or page-turn video);
[sahaf](https://github.com/arikusi/sahaf) (local [Marker](https://github.com/datalab-to/marker) + Surya → Markdown).
Marker, Docling, and [pymupdf4llm](https://pymupdf.readthedocs.io/pymupdf4llm/) are Markdown-first engines — no EPUB packaging.

**Why no translation?** Translation is a separate workload (model choice, API
keys/quota, output policy) and belongs in a dedicated tool — translate the
finished EPUB/Markdown (e.g. pdf-craft). The ❌ is intentional.

**Performance history — the marker → Surya switch.**

- **v1.0.x (2026-12-22):** the project began as a Bash pipeline driving
  `marker_single` (marker 1.x + surya-ocr, serial).
- **v2.0.0 (2026-12-25):** replaced that dependency with a native Surya 2.5
  backend (`surya_worker.py`, served via llama-server on the GPU).
- **Measured** on the same machine and input — a 4-page archive-scan slice,
  both sides forced re-OCR — the original took 796.5 s against 37.0 s today:
  **~21.5× faster** ([docs/user/benchmarking.md](docs/user/benchmarking.md) §14:
  measurement, reproduction procedure, quality note).
- **Why the gap:** engine + acceleration — a single VLM on the GPU instead of
  a serial multi-model pipeline — compounded by the born-digital fast path and
  the pipeline work since.

## What you get

`surya_ocr` is an OCR engine, not a workflow — it converts a PDF to Markdown and stops. pdfs-to-epub provides the rest of the toolbox:

- **Batch-first with crash-resume** — whole folders, sorted and deduplicated; `.progress.json` per output folder (`done` skipped, `failed`/`pending` retried, untracked PDFs fall back to a Markdown-existence check; GUI and CLI alike).
- **Dual output** — Markdown *and* EPUB3 from a single OCR pass (Pandoc inherits the front matter, so the EPUB matches the source).
- **Hardware auto-detection** — CPU cores, RAM, GPU VRAM (NVIDIA/AMD) determine parallel workers and thread counts automatically.
- **Processing windows** — run only during chosen hours (e.g. 00:00–07:00): the CLI sleeps outside the window; the GUI warns.
- **Quality report** — per-block confidence scores flag poor scans, so you know exactly what deserves a re-scan.
- **Accuracy-first quality gates** — "converted" never quietly means "good". Weak text layers are scored and re-OCR'd before being trusted, existing OCR overlays are verified rather than assumed good, and a book-level score flags anything weak into a reprocessing queue — the bar is output that *reads like the original*. How it works: [docs/user/large-library-guide.md](docs/user/large-library-guide.md) §8.
- **Covers, metadata, Calibre** — a rendered cover per book, PDF metadata (plus a Calibre library's curated `metadata.opf` when present) injected as front matter, and finished EPUBs optionally pushed into a Calibre library.

## Requirements

| Tool | Required | Purpose |
|------|----------|---------|
| `python3` | yes | Interpreter (3.10+; 3.12 recommended) |
| `surya_ocr` | yes | OCR (via `surya-ocr`, llama.cpp + ROCm) |
| `pandoc` | yes | EPUB generation |
| `llama-server` | no\* | Serves the Surya 2.5 VLM (llama.cpp, ROCm) |
| `pypdfium2` | optional | PDF metadata + cover rendering |
| `epubcheck` | optional | EPUB validation |
| `conda` | optional but recommended | `pdfs-to-epub` env activation |

\* `--setup` classifies `llama-server` as optional — a machine without it still
passes the required-tool check, but `--setup` exits 2 when only optional tools
are missing (`--check` does not probe it at all). The surya backend needs it at
OCR run time — install llama.cpp before converting.

Tool availability: `pdfs-to-epub --check` / `--setup`; hardware detection: `--info`.

### OCR backend

The default engine is **surya** (Surya 2.5 VLM). The backend seam is designed for further engines: a new backend is one `SuryaBackend`-style class plus one `register_backend` call in `pdfs_to_epub/ocr.py` — settings validation is automatic (`_parse_backend` checks `available_backends()`). Details: [docs/dev/design.md](docs/dev/design.md) §OCR backend abstraction.

- List registered backends: `pdfs-to-epub --list-backends` (`--json` for machine-readable).
- Override the backend for a run: `pdfs-to-epub --ocr-backend surya <source_dir>` (or `ocr_backend: surya` in settings.yml — the GUI dropdown writes the same key; alias `--backend`).

## Hardware requirements

| Component | Min (works) | Recommended | Notes |
|-----------|-------------|--------------|-------|
| GPU | none (CPU fallback) | AMD RX 7000/7900-series (ROCm) or NVIDIA | Surya 2.5 runs via llama.cpp; AMD ROCm is the reference path; Apple Silicon (Metal) experimental |
| VRAM | 4 GB | 8–16 GB+ | Workers auto-detect from VRAM: 4–8 GB → 2, 8–12 GB → 4, 12–20 GB → 6, ≥ 20 GB → 8 (`auto_parallel()`; full threshold table: [docs/dev/design.md](docs/dev/design.md) §Hardware auto-detection) |
| RAM | 4 GB | 16 GB+ | CPU-only: min(cores, 4), reduced to 1 below 2 GB and 2 below 8 GB |
| CPU cores | 2 | 8+ | Caps parallel workers |
| Disk | several GB | — | [miniconda](https://docs.conda.io/en/latest/miniconda.html) env + Surya 2.5 model weights + llama.cpp ROCm build + pandoc + output space |
| OS | Linux (x86_64) | Linux | Distro-agnostic — conda + pandoc + llama.cpp; CachyOS/Arch verified on the fleet, Ubuntu/Debian supported; macOS verified (see Platform support); Windows not supported (see roadmap) |

- **AMD (ROCm)** — the primary path: `rocm-smi`/`amdsmi` probes, `llama-server` ROCm build in the `pdfs-to-epub` env. An RX 6700 XT / 7700 XT / 7900XTX (≥ 8 GB VRAM) is a sensible sweet spot.
- **NVIDIA** — `nvidia-smi` probe; tested path.
- **Apple Silicon** — Metal backend via llama.cpp; verified (see Platform support). No `--platform` flag yet (docs-only first).
- **CPU-only** — works (serial-ish, 4-worker cap), but Surya 2.5 is GPU-bound in practice; expect roughly 5–10× slower and no auto parallelism beyond 2–4 workers.
- `--parallel` overrides the VRAM/RAM auto-pick; `--dpi`/`--lang` tune output quality and the EPUB language tag.
- `pdfs-to-epub --setup` prints the environment report (version, tools plus a CPU/RAM/GPU/VRAM summary); `--info` prints the OS/arch/CPU/GPU/NPU/MLX detection table.

## Platform support

- **Linux** — fully tested; `pdfs_to_epub/platform.py` delegates to Linux probes (`/proc`, `nvidia-smi`/`rocm-smi`/`amdsmi`, conda). This is the reference platform.
- **macOS** — verified working (2026-12-27, M1 Pro and a fresh arm64 Mac mini): `sysctl`/`system_profiler`/`nvidia-smi` probes, `launch-gui.command` launcher, `pdfs-to-epub` conda env (python 3.12), PySide6 GUI. See [docs/user/setup-macos.md](docs/user/setup-macos.md).
- **Windows** — not supported. The pipeline is POSIX-only; platform shims raise `UnsupportedPlatformError` by design (see `docs/roadmap.md` § A). The GUI launcher (`launch-gui.bat`) prints an experimental banner.
- **FreeBSD** — experimental, stubbed (detected via `sys.platform`, with an `os.uname()` fallback).
- Dispatch lives in `pdfs_to_epub/platform.py`; call sites never touch `sys.platform` directly.

## Installation

```bash
# 1. miniconda (https://docs.conda.io/en/latest/miniconda.html)
conda create -y -n pdfs-to-epub python=3.12
conda activate pdfs-to-epub
pip install surya-ocr pypdfium2

# 2. pandoc — the command depends on your platform:
#    Arch/CachyOS:   sudo pacman -S pandoc
#    Debian/Ubuntu:  sudo apt install pandoc
#    macOS:          brew install pandoc

# 3. optional: epubcheck — the same three options:
#    sudo pacman -S epubcheck / sudo apt install epubcheck / brew install epubcheck

# 4. llama-server (required by the surya backend) — llama.cpp ROCm build, on PATH.
#    surya-ocr does not install it. Build from llama.cpp (cmake, ROCm backend):
#    https://github.com/ggml-org/llama.cpp — put the binary on PATH.
#    The CLI checks for it at startup and prints a build hint if it is missing.
```

The launchers (`launch-gui.sh`, `pdfs-to-epub.sh`, `setup.sh`) create and populate the `pdfs-to-epub` conda env automatically when it is missing, so the steps above are the manual path; `./setup.sh` walks through the same checks with plain-English explanations. Full environment guide: [docs/user/conda-env-setup.md](docs/user/conda-env-setup.md).

> **Python packaging notes**
> - `requirements.in` (and its lockfile `requirements-lock.txt`) pins the
>   *runtime* deps only: `[PyYAML](https://pyyaml.org)`, `pypdfium2`, `PySide6`,
>   `tomli` (the PySide6 marker fix — inert on 3.11+), `watchdog` (inbox
>   watcher). Dev tools
>   (`[pytest](https://docs.pytest.org/)`, `pytest-qt`, `[ruff](https://docs.astral.sh/ruff/)`, `[mypy](https://mypy-lang.org/)`) live in the `dev` extra — install with
>   `pip install -e '.[dev]'` (used by CI). The full hermetic test suite also
>   exercises the GUI and the pypdfium2 page-count probes, so a contributor venv
>   needs those runtime deps too: `pip install -e '.[dev,gui,metadata]'`.
> - The optional `structure` extra (`pip install -e '.[structure]'`) adds
>   pymupdf4llm (AGPL) — the optional structure-aware enhancement of the
>   born-digital text-layer extraction (docs/dev/design.md §Born-digital fast
>   path). The license-clean baseline (pypdfium2 spans) needs no extra.
> - The optional `layout` extra (`pip install -e '.[layout]'`) adds Docling
>   (MIT, ~6.5 GB with its default CUDA torch; ~2 GB with CPU-only torch) —
>   the optional refinement layer of the `--layout` structure pass over
>   OCR'd pages (docs/dev/design.md §Layout-aware mode for scans). The
>   surya-structure core of `--layout` needs no extra.
> - `surya-ocr` is intentionally not in `requirements.in`: it is installed by
>   `./setup.sh` into the `pdfs-to-epub` conda env (see above), which also brings
>   the `surya_ocr` binary and the llama-server Metal/ROCm build.

### Package managers

- **macOS (all Macs): [Homebrew](https://brew.sh) is preferred.** Use `brew install` for `pandoc`,
  `llama.cpp` (Metal build), `epubcheck`, and `brew install --cask miniconda` for
  conda itself. One consistent, reproducible baseline across the Macs; avoid
  mixing vendor installers.
- **x86 PCs (Linux/Windows): Homebrew is equally recommended for compatibility
  and reproducibility** — brew provides one consistent package set across
  distros instead of per-distro `apt`/`dnf`/`pkg` divergence, and its versioned
  bottles make a fresh machine reproducible from a single `brew bundle` list.
  On Linux, brew works on x86_64 (`https://brew.sh`). Distro package managers
  (apt/dnf/pacman) remain supported where brew is impractical.
  Machine-by-machine install commands for this project's own fleet:
  [docs/user/conda-env-setup.md](docs/user/conda-env-setup.md) §Fleet install matrix.

### Apple Silicon (macOS, `darwin-arm64`)

Same steps as Linux, except:
- Install miniconda via `brew install --cask miniconda`.
- `surya_ocr` runs via llama.cpp with the Metal backend (not ROCm) — the conda env ships the `llama-server` metal build. No ROCm wheels, no `rocminfo`.
- `pandoc`/`epubcheck` via `brew install pandoc` / `brew install epubcheck`.
- Linux-specific probes (`rocm-smi`/`amdsmi`, ROCm-specific docs) do not apply; `pdfs_to_epub/platform.py` dispatches `darwin` → `macos`, and the GUI/CLI fall back to plain llama.cpp. Apple Silicon is verified (2026-12-27); full macOS layout, traps and checklist: [docs/user/setup-macos.md](docs/user/setup-macos.md). There is no `--platform darwin-arm64` flag yet (docs-only first).

## Docker (optional)

A headless container wraps the CLI (OCR → Markdown → EPUB). The PySide6 GUI
stays on the host — it needs a display.

New to Docker? A **container** is a sealed box that holds this program plus
everything it needs to run (Python, pandoc, the OCR engine), so it behaves the
same on any machine — no installation, no version clashes. You point it at two
folders (input PDFs, output directory) and it converts; your files stay in
your own folders. The GUI deliberately stays out of the box — containers have
no screen.

**Verification status: not human-tested yet.** The container definition
(`Dockerfile` + `docker-compose.yml`) and the `--check` smoke path exist, but
no end-to-end conversion has been run through the container on a real machine
yet (the image has never been built on the fleet). The conda environment
(`./setup.sh`) remains the reference path and what every fleet machine runs —
treat the Docker route as best-effort until someone builds it and converts a
book through it.

```bash
docker compose run --rm pdfs-to-epub            # converts ./samples → ./output
# or directly:
docker build -t pdfs-to-epub . && docker run --rm -v "$PWD/samples:/data/input:ro" -v "$PWD/output:/data/output" pdfs-to-epub /data/input /data/output
```

Smoke-test the image without invoking Surya/torch (a quick local check; the
image is not built by any CI job yet):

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

If you prefer a guided path, run **`./setup.sh`** once — it walks you through
the same checks with plain-English explanations.

Flags for the GUI launcher: `./launch-gui.sh --check` (report only,
exit non-zero if anything is missing), `./launch-gui.sh --no-install`
(report + print manual steps, no installs), and `--no-auto` (alias of
`--no-install` for the GUI). The shared logic lives in
`scripts/lib/env.sh` (sourced by `scripts/ensure-env.sh`, `setup.sh`,
`launch-gui.sh` and `pdfs-to-epub.sh`).

Equivalent entry point: `./pdfs-to-epub.sh --gui` — the CLI shim delegates to
`launch-gui.sh` (same flags, same behaviour, same exit codes); `--gui` may
appear anywhere and the remaining args are forwarded verbatim. CLI flags passed
alongside it are handled like this:

- **Merged into `settings.yml` before the GUI launches** — `--dpi`,
  `--parallel`, `--jobs`, `--ocr-backend`, `--lang`, `--calibre`, `--on-complete`,
  `--strict-epub`, `--window`, output dir. The GUI ignores argv, so
  settings.yml is the only channel.
- **CLI-only flags warn once and are ignored.**

Full detail: [docs/user/user-guide.md](docs/user/user-guide.md) §Desktop GUI.

Drag & drop PDFs/folders onto the drop zone (or 📄 Add PDFs… / 📁 Add Folder…), press Convert, and watch progress bars and a log console (hidden by default — click "📜 Show Log"). The **Dry run** checkbox next to Convert previews a run without converting anything (plan-only pass). EPUBs are saved next to the source PDFs (explicit output folder: inside it).

Settings (persisted to `settings.yml`): run-during-hours toggle + Start/Stop hours (unchecked by default), parallel workers, parallel books (cross-PDF concurrency, default 1 = serial — the GUI counterpart of `--jobs`), DPI, OCR backend, output folder, save logs (+Log file row), keep intermediary markdown (default on), on-complete script (item 41 hook), sans/mono font with preview, dark/light theme toggle.

Full GUI walkthrough, including pause/resume, the Failed listing, crash-resume, and the inbox watcher pane: [docs/user/user-guide.md](docs/user/user-guide.md).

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

**Inbox watcher** — drain a delivery folder (cron-friendly, one shot per run):

```bash
pdfs-to-epub --inbox ~/inbox            # convert everything present, exit
pdfs-to-epub --inbox ~/inbox --inbox-wait 30   # collect arrivals for 30s first
```

Failures are quarantined to `<inbox>/quarantine` with a fingerprint record;
a re-dropped name converts again only if its content changed.

Or from a repo checkout (no install required):

```bash
./pdfs-to-epub.sh [options] <source_dir> [output_dir]
```

Defaults come from `settings.yml` (the same file the GUI uses).
Precedence: CLI option > env var > `settings.yml` > auto-detection. Default file:
`~/.config/pdfs-to-epub/settings.yml` (repo `settings.yml` as dev fallback).
Schema: [docs/user/settings.md](docs/user/settings.md).

| Argument | Description | Default |
|----------|-------------|---------|
| `<source_dir>` | Folder containing the PDFs (or a single PDF file) | required |
| `[output_dir]` | Folder for Markdown files | `output` subfolder within the source folder |

**Conversion**

| Option | Description | Default |
|--------|-------------|---------|
| `-w, --window <name>` | `off` (no pause), `default` (00:00–07:00) | `off` |
| `-p, --parallel <n>` | `SURYA_INFERENCE_PARALLEL` | auto-detected (VRAM tiers: see Hardware requirements) |
| `-j, --jobs <n>` | — (cross-PDF thread pool; without the flag the `jobs` settings key applies; also bounds the per-file repair pool of `--fix-epub`. Tuning: `--jobs 2` on multi-book runs overlaps CPU stages with GPU OCR — a ~20–30% wall-time win measured on a GPU-shared machine; per-file durations stretch — GPU-bound) | `1` (serial) |
| `-d, --dpi <n>` | `IMAGE_DPI_HIGHRES` | auto-detected (96/192) |
| `-s, --settings <path>` | Path to the settings.yml file to read defaults from | `~/.config/pdfs-to-epub/settings.yml` |
| `-D, --dry-run` | Print what would be done without doing it | — |
| `--epub-inline` | Launch each book's EPUB as soon as its Markdown is final — the pandoc build overlaps the remaining books' OCR (the GUI's delivery shape). Bounded concurrent builds; every EPUB still lands exactly once (a failed inline launch is rebuilt at the drain). No short alias — the single-character space is exhausted | off |
| `-v, --verbose` | Print extra debug output (env vars, per-PDF actions) | — |
| `-V, --version` | Print the version and exit | — |
| `-J, --json` | Emit a machine-readable JSON summary (`total`/`converted`/`skipped`/`failed`/`window_count`/`quarantined` + per-PDF status + per-file `seconds` for converted/failed + failures) to stdout; human output suppressed, warnings to stderr | — |
| `-P, --pages 1-50,83` | 1-indexed inclusive range to OCR (default: all pages) | — |
| `-f, --force-ocr` | OCR every page — skip the born-digital text-layer fast path (pages with a good embedded text layer skip OCR; see [docs/dev/design.md](docs/dev/design.md) §Born-digital fast path) | off |
| `--fresh` / `--no-resume` | Clean restart — reconvert every discovered book, ignoring done marks and existing deliverables (they overwrite in place); mutually exclusive with `--reconvert` (queue-restricted). No short alias — the single-character space is exhausted (the built-in `-h` help holds the last letter) | off |
| `-F, --files-from PATH` | Convert only the PDFs listed in a newline-separated file (absolute paths, or relative to the working directory) — fleet splits and page-count-balanced subsets; resume state (`.progress.json`) unchanged; an unreadable list warns and converts everything discovered | — |
| `-K, --reconvert` | Re-run conversion for the sources named in the reprocessing queue (`.reprocess.jsonl` beside the output root — items 46/47 quality flags and item-80 repair-triage records): done marks and existing Markdown are bypassed, deliverables overwrite in place; every queue reason triggers, repair-triage records resolve through the source layout (undecidable records skipped), an unreadable queue warns and converts everything discovered; applies after the `--files-from` subset; resume state unchanged | — |
| `-Q, --reconvert-reason REASON` | Repeatable — reconvert only the books whose recorded evidence matches REASON (roadmap 95): `ocr-failed`, `epub-failed`, `retries-exhausted`, `abandoned` (the `.progress.json` statuses the failure stages record — an EPUB-build failure records an `epub failed` reason through the same retry-cap owner, separating it from an OCR failure) or `quality-flagged` (the items 46/47 queue flags). Replaces the `--reconvert` queue restriction when given (the reason is the selector; `--files-from` still intersects); requires `--reconvert`; resume state unchanged (a deferred book — roadmap 98, server health — records no reason: it resumes for free) | — |
| `-m, --min-pages N` | Convert only PDFs with at least N pages (inclusive; roadmap 90) — a discovery-stage page-count band; combines with `--max-pages` (AND); counts resolve through the `.progress.json` page-count cache (probe-and-persist, item 70), undecidable counts ride through with a warning (never a hard gate); applies after the `--files-from`/`--reconvert` restrictions; resume state unchanged. Without the flag the `min_pages` settings key applies (roadmap 96) | — |
| `-M, --max-pages N` | Convert only PDFs with at most N pages (inclusive; roadmap 90) — the upper side of the page-count band; combines with `--min-pages` (AND); same count resolution and undecidable-rides-through convention; resume state unchanged. Without the flag the `max_pages` settings key applies (roadmap 96) | — |
| `-r, --retries {auto,N}` | Cross-resume retry cap (roadmap 88): `auto` (default) caps a failed book by size tier — <250 pp: 3 retries, 251–500: 2, 501–1000: 1, 1001+: 0 — across both the extraction and EPUB-creation stages; `N` is a fixed cap override (0 = no retries). Only terminal failure events count — a restart or kill consumes none and the book resumes for free; at the cap the book is marked `retries-exhausted` and skipped on resume (`--reconvert` bypasses) | auto |
| `-H, --max-hours N` | Per-book wall-time cap in hours (roadmap 89): the default `3` bounds every book's attempt measured from its worker start (queue wait never counts); when the cap binds the book is marked `abandoned` — no retry event is recorded (manager-kill semantics; it resumes for free) and it is deferred on every resume unless the current cap is strictly higher (`--reconvert` bypasses). Raising the cap converts it; `0` disables the cap and re-attempts abandoned books. Without the flag the `max_hours` settings key applies (roadmap 96 — its default is `3`). Per-call budgets (B99) stay; cross-refs roadmap 88 | 3 |
| `-z, --max-size {auto,N}` | Skip PDFs larger than N MB at discovery (roadmap 91) — a per-run file-size cap: `auto` estimates the ceiling from available RAM/VRAM + the hardware tier (memory-proportional formula — `hardware.auto_max_size_mb`, K = 10 MB per GB per tier, fleet-anchored); `N` is a fixed whole-MB ceiling (`0` = no filter). Books too large to finish inside one run's wall-time cap (`--max-hours`) still consume a slot on every resume; the cap skips them instead. Unreadable sizes ride through with a warning (never a hard gate); composes with `--min-pages`/`--max-pages` (AND); resume state unchanged. Without the flag the `max_size` settings key applies (roadmap 96) | none |
| `-G, --order {alpha,size,pages}` | Processing order: `alpha` (default — by path, unchanged), `size` (smallest first, huge books last — restart-friendly; ties by path, unreadable last) or `pages` (fewest pages first — page counts measured once and cached in `.progress.json`, so a resume never re-probes; ties by path, unreadable last); applies after the `--files-from` subset; resume state unchanged — ordering steers dispatch only | alpha |
| `-n, --consensus` | Opt-in cross-engine consensus (roadmap 37): pages below the confidence floor or degenerate by repetition/length tests are re-transcribed with Tesseract; disagreements flag the page's blocks in `quality.json` for review (requires the `tesseract` binary; best-effort — never blocks a conversion; the default single-engine path is untouched) | off |
| `-L, --layout` | Opt-in layout-aware structure pass (roadmap 35) over OCR'd pages: surya's own block labels and heading levels restructure the Markdown — page-header/footer and page-number boilerplate stripped, heading levels kept, lists rendered, tables passed through; the optional Docling refinement (`pip install -e '.[layout]'`) adds footnote/code regions, predictions cached in the output directory; born-digital pages untouched; best-effort | off |
| `-x, --lm-correct` | Opt-in quality-gated LM post-correction (roadmap 48): after conversion, flagged books from the reprocessing queue (`.reprocess.jsonl` — items 46/47 quality flags and the repair modes' needs-reconversion records, reason `repair-triage`) are corrected by a small LM (roadmap 67 — a remote OpenAI-compatible endpoint via `PDFS_EPUB_LM_BASE_URL`, or the local MLX backend needing the optional `mlx-lm` package; `PDFS_EPUB_LM_MODEL` overrides the model, `PDFS_EPUB_LM_API_KEY` the remote auth header), self-verified (rewrite cap + structural + word-form non-regression), and rebuilt to EPUB when verification passes — the rebuilt EPUB is pushed back into the Calibre library when its setting is on (roadmap 61); rejected books keep their Markdown and stay flagged for review; absent backend warns and skips (the queue stays untouched) | off |
| `-l, --lang <BCP47>` | EPUB language tag (also via `lang` in settings.yml) | `en` |
| `-c, --calibre` | Push finished EPUBs into the Calibre library (also via `calibre` in settings.yml) | off |
| `-o, --on-complete SCRIPT` | Run a user script after each EPUB build completes — receives the EPUB/Markdown/source paths as arguments (also via `on_complete` in settings.yml; warn-only) | empty (disabled) |
| `-e, --strict-epub` | Fail the EPUB job if epubcheck reports ERROR/FATAL (also via `strict_epub` in settings.yml) | off |
| `--allow-mount-output` | Accept an explicitly named output directory under `/mnt` — the system-path check refuses any `/mnt` output by default (external storage); the opt-in accepts a named mount/NAS output (also via `allow_mount_output` in settings.yml). The resolved path must stay inside `/mnt` (a symlink escape is still refused), other system directories still refuse, and the default `<source>/output` branch is unchanged | off |
| `-W, --watch <output_dir>` | Live-tail `.progress.json` (Ctrl-C to exit); positional arg = output dir | — |
| `--help` | Show help and exit | — |

**Backends**

| Option | Description | Default |
|--------|-------------|---------|
| `-g, --list-backends` | List available OCR backends (name, availability, default) and exit | — |
| `-O, --ocr-backend NAME` | OCR backend override for this run; persists to settings.yml (alias `--backend`); `--list-backends` shows registered names | settings `ocr_backend` (`surya`) |

**Environment**

| Option | Description | Default |
|--------|-------------|---------|
| `-S, --setup` | Check + report environment and exit | — |
| `-C, --check` | Probe the environment, list missing tools, exit (never writes files) | — |
| `-N, --info` | Print OS / arch / CPU / GPU / NPU / MLX detection table and exit | — |
| `-T, --snapshot` | Record the current environment into the lockfile and exit | — |
| `-X, --verify` | Diff live environment against the lockfile; exit 0 match / 1 required drift / 2 optional-only drift | — |
| `-Y, --verify-restore` | Print exact reinstall commands for drifting tools (never modifies anything; refuses mid-run) | — |
| `-y, --lock <path>` | Path to environment.lock | `<repo root>/environment.lock` |

**Maintenance**

| Option | Description | Default |
|--------|-------------|---------|
| `-u, --cleanup` | Sweep orphan `.tmp`/`.lock`/`.progress.json` files older than 24h under the given dir (never touches `.run.lock`) and exit | — |
| `-U, --cleanup-dry-run` | Report what `--cleanup` would remove without deleting (implies `--cleanup`) | — |
| `-q, --corpus-verify [DIR]` | Read-only QA audit over converted EPUBs under DIR (default: the output dir, else the source dir, else the working directory) — epubcheck strict, title-page date vs curated date, literal-asterisk residue, U+FFFD/page-span/malformed-tag artifacts, image references vs files in the EPUB; per-book findings + aggregate `.corpus-verify.jsonl`; exit 0 clean / 1 findings / 2 error | — |
| `-t, --pattern-review [DIR]` | Build the batched pattern review queue under DIR (default: the output dir, else the source dir, else the working directory) — diff each corrected book's `.lm-original.md` against its corrected Markdown, group identical edits into patterns (frequency-based confidence + reasoning), and write `.pattern-review.jsonl` for the light-editing review prompts (editor.md §Light-editing); exits before conversion work | — |
| `--pattern-apply [DIR]` | Apply the accepted patterns recorded in DIR's `.pattern-decisions.jsonl` (default: the output dir, else the source dir, else the working directory) to the books the LM did not repair — pre-application Markdown preserved as `<stem>.lm-original.md` when absent, with a spot-check re-read; exits before conversion work. No short alias — the single-character space is exhausted (the built-in `-h` help holds the last letter) | — |
| `-a, --fix-markdown [PATH]` | Repair OCR markdown in place — PATH is a single `.md` file or a folder walked for `*.md` (default: the working directory). Applies the `sanitize_markdown` repairs (page-anchor spans, empty-src images, raw `<math>`, emphasis escapes under the legacy-emphasis gate, `<br>` → `<br />`, crossed inline tags, malformed `<img>`, U+FFFE/FFFF strip); files with findings are backed up before their repair write (default `.bak` — a clean file gets no backup) and the repair write is atomic (tmp + replace — a crash mid-write never leaves a half-written file); one bad file never kills the batch — a per-file failure records `failed` and counts as findings; each file gets a post-repair triage verdict (clean / repaired / partial / needs-reconversion / undecidable) — needs-reconversion means re-convert, not re-repair — needs-reconversion verdicts also append to the reprocessing queue (`.reprocess.jsonl`, reason `repair-triage`) beside the repair root, which `--lm-correct` consumes (dry runs never queue); `--dry-run` computes the repairs and prints a repairs-by-category table without writing; exit 0 clean / 1 findings / 2 error. Designed for OCR-derived markdown feeding pandoc — not a general-purpose formatter: the emphasis escape is deliberate (a feature, not a bug at this time) — unescaped `*`/`_` runs escape unless the legacy-emphasis gate fires (≥ 3 balanced `*word*`/`**word**` pairs and no `<b|i>**…**` index entries), so hand-written `**bold**` below the gate escapes too (`--plain-markdown` skips the pass entirely for hand-written trees); the default `.bak` backup (or `--undo`) restores the original. Mutually exclusive with `--fix-epub` and `--undo` — passing two modes exits 2 | — |
| `-E, --fix-epub [PATH]` | Repair built EPUBs in place — PATH is a single `.epub` file or a folder walked for `*.epub` (default: the working directory). Unzips each archive, applies the XHTML-level repairs to every content document (U+FFFE/FFFF strip, `<br>` → `<br />`, malformed `<img>` normalisation, unclosed block-tag balancing, crossed inline-tag repair — NOT the pandoc-specific Markdown-syntax passes), and re-zips preserving EPUB ordering (mimetype first, stored uncompressed); epubcheck runs before/after and a repair that raises the ERROR/FATAL count above the pre-repair count is auto-restored (status `restored` — a repair never makes a book worse); each file gets a post-repair triage verdict against the epubcheck baseline (clean / repaired / partial / needs-reconversion / undecidable) — needs-reconversion means re-convert, not re-repair — needs-reconversion verdicts also append to the reprocessing queue (`.reprocess.jsonl`, reason `repair-triage`) beside the repair root, which `--lm-correct` consumes (dry runs never queue); the in-place path also reconciles the package structure — container.xml (repointed/written from the sole `.opf` entry), OPF manifest↔spine (dangling itemrefs and unreachable xhtml manifest items dropped), EPUB3 nav (entries whose anchor href does not resolve dropped) — every finding an actual repair, a healthy archive byte-identical, idempotent (`--rebuild` skips it — pandoc re-derives the structure); backup semantics as `--fix-markdown`; one bad file never kills the batch — a per-file failure records `failed` and counts as findings; `--dry-run` computes the repairs and prints a table plus epubcheck counts before/after without writing; exit 0 clean / 1 findings (incl. residual epubcheck ERROR/FATAL lines) / 2 error. Mutually exclusive with `--fix-markdown` and `--undo` — passing two modes exits 2 | — |
| `-k, --backup [EXT]` | With `--fix-markdown`/`--fix-epub`/`--undo`: override the pre-repair backup extension (default `.bak` — `book.md` backs up to `book.bak`, `book.epub` to `book.bak`; `--backup=orig` gives `book.orig`); an existing backup wins (never overwritten) | `.bak` |
| `-A, --no-backup` | With `--fix-markdown`/`--fix-epub`/`--undo`: skip the pre-repair backup | — |
| `-Z, --no-epubcheck` | With `--fix-epub`: skip every epubcheck probe — the before/after counts record as None (the record shape is identical to an absent binary), triage is undecidable, and the worse-than-before guard stays silent (no evidence); with `--rebuild` the build-time check is suppressed too, so the repair runs without any epubcheck wait. Requires `--fix-epub` — otherwise exit 2 | — |
| `-R, --rebuild` | With `--fix-epub`: re-derive each EPUB from the source `<stem>.md` beside it through the pandoc build path (`make_epub`, force — the freshness skip is bypassed; the cached `cover-<stem>.png` beside the Markdown is embedded when present, otherwise the original EPUB's cover is extracted from its OPF so the book keeps it across a rebuild), producing a structurally clean book; a failed or regressed build restores the original; EPUBs with no source Markdown fall back to in-place patching (reported) | — |
| `--plain-markdown` | With `--fix-markdown`: treat the Markdown as hand-written — skip the emphasis-escape pass so asterisk and underscore runs stay raw (the default path escapes them unless the legacy-emphasis gate fires). Requires `--fix-markdown` — otherwise exit 2. No short alias — the single-character space is exhausted (the built-in `-h` help holds the last letter) | — |
| `--undo [PATH]` | Undo completed repair passes — PATH is a folder walked for backups (default: the working directory). Restores every backup of the chosen extension (see `--backup`) onto its original — the original is located by sniffing the backup's bytes (zip magic → an `.epub` sibling, anything else → an `.md` sibling) — copying the exact original bytes back, then removes the backup, so the tree returns to its pre-pass state; `--dry-run` reports what would restore without touching; exit 0 clean / 1 failed restores / 2 error. Mutually exclusive with `--fix-markdown` and `--fix-epub` — passing two modes exits 2. No short alias — the single-character space is exhausted (the built-in `-h` help holds the last letter) | — |

**Copy-back** (fleet workers return their finished EPUBs to the production tree — `pdfs-to-epub --copy-back …`; mechanism: [docs/dev/design.md](docs/dev/design.md) §Copy-back)

| Option | Description | Default |
|--------|-------------|---------|
| `--copy-back` | Fold a remote worker's finished EPUBs into the production tree and exit — merge every done book from a staged output tree into the output root and mark it done in `.progress.json` (library-relative keys); idempotent — the merge is atomic under the progress lock and a re-run skips what already landed (race insurance). Every copied book is verified byte-for-byte (size + sha256) right after its overlay — a mismatch triggers one bounded in-run re-copy before reporting (transient mount failures usually clear); a book that fails verification after the retry earns no done mark (reported with its mismatched files, counted under `verify_failed`) and the re-run re-copies it. Requires `--copy-back-source` or `--copy-back-stage`, plus `--copy-back-output` and `--copy-back-library` (flags, or their `copy_back_output` / `copy_back_library` settings keys; the resolver and layout also default to the `copy_back_resolver` / `copy_back_layout` settings keys); mutually exclusive with the repair/undo modes. Exit 0 — unresolved books are reported, not errors (re-run after staging completes). No short aliases — the single-character space is exhausted (the built-in `-h` help holds the last letter) | — |
| `--copy-back-layout [flat\|foldered]` | With `--copy-back` (path resolver): the staged tree's layout — `foldered` mirrors the library's relative layout (`<rel_parent>/<stem>`, what `preserve_folders: true` produces on both sides), `flat` keys off the stem alone (`<stem>`); defaults to the `copy_back_layout` settings key | `foldered` |
| `--copy-back-library PATH` | With `--copy-back`: the library root — merge keys are library-relative against it, and the skip checks read this tree's source layout; defaults to the `copy_back_library` settings key | — |
| `--copy-back-map PREFIX=LOCAL_PREFIX` | With `--copy-back` (path resolver), repeatable: map an absolute remote progress key under `PREFIX` to the same relative path under `LOCAL_PREFIX` — the legacy form on older remote hosts; source-relative keys (the current CLI's form) need no mapping | — |
| `--copy-back-marker TEXT` | With `--copy-back`: the `created_at` marker written for merged progress entries (an existing dict timestamp entry's `created_at` wins; a legacy plain-string entry is dropped on read — the progress reader's dict-only shape contract — so the marker applies) | `copy-back` |
| `--copy-back-matcher PATH` | With `--copy-back` (match resolver): a matcher executable run with `--json`; rows `{stem, status, candidates[{path, score}]}` — matched/probable rows with a best candidate resolve a book to its library folder (exactly one PDF — the `.epub`/`.md` rename to that PDF's stem; an EPUB-only library entry skips as epub-only) | — |
| `--copy-back-output PATH` | With `--copy-back`: the production EPUB root to merge into (holds `.progress.json` — the merged done marks are written there under the progress lock); defaults to the `copy_back_output` settings key | — |
| `--copy-back-resolver [path\|match]` | With `--copy-back`: how a done key maps to a library entry — `path`: a prefix overlay (`--copy-back-map`; source-relative keys resolve library-relative); `match`: an external matcher executable (`--copy-back-matcher`); defaults to the `copy_back_resolver` settings key | `path` |
| `--copy-back-source PATH` | With `--copy-back`: the staged remote output tree to merge from (holds `.progress.json` — its done keys are the merge input). Mutually exclusive with `--copy-back-stage` | — |
| `--copy-back-stage HOST:REMOTE_DIR\|PATH` | With `--copy-back`: rsync the output tree into `--copy-back-staging` first, then merge from it — `HOST:REMOTE_DIR` (ssh alias form) or a bare local directory path; the tree's contents, excluding `*.lock` and `.checkpoint` | — |
| `--copy-back-staging PATH` | With `--copy-back --copy-back-stage`: the local staging directory (created when missing) | — |

**Inbox watcher**

| Option | Description | Default |
|--------|-------------|---------|
| `-i, --inbox DIR` | Watch DIR for arriving PDFs and convert everything present in one shot (drain-first, cron-friendly — no resident process); failures are quarantined to `<DIR>/quarantine` with a fingerprint record; a re-dropped quarantined name converts again only if its content changed; partial files are skipped until stable | — |
| `-I, --inbox-wait SECONDS` | With `--inbox`: observe for up to SECONDS before draining (watchdog-based arrival detection); the drain converts everything present, arrivals during the window included | `0` (pure one-shot) |

**Benchmarking**

| Option | Description | Default |
|--------|-------------|---------|
| `-b, --benchmark [PATH]` | Append benchmark history rows — one per completed file during the run (`scope: "file"`) and one for the whole run at the end — per-file durations, wall time, hardware fingerprint, backend, page counts, failures. Optional explicit JSONL path; auto-resolves to the repo-root `benchmarks/history.jsonl` (in a checkout), then `<output_dir>/history.jsonl`, then `<cwd>/benchmarks/history.jsonl`, and logs the chosen location. Skipped on `--dry-run`. See [docs/user/benchmarking.md](docs/user/benchmarking.md) | off |
| `-B, --bench-report [PATH]` | Print a trend report over the benchmark history (per-machine latest run + per-file aggregates, wall-time mean/min/max, s/page throughput) and exit; optional explicit JSONL path, same auto-resolution | — |

```bash
pdfs-to-epub /path/to/pdfs                               # all PDFs in a folder
pdfs-to-epub /path/to/book.pdf                            # single PDF
pdfs-to-epub --json /path/to/pdfs | jq .failed            # machine-readable summary
pdfs-to-epub --window default /path/to/pdfs ./output
pdfs-to-epub --parallel 4 --dpi 120 /path/to/pdfs
```

## Output layout

- **Markdown** → `<output>/<rel_subfolders>/<base>/<base>.md` (images alongside; both CLI and GUI namespace by source parent).
- **EPUB** → next to the source PDF by default; inside the explicit output folder when one is given.
- **`.progress.json`** → `<output_dir>/.progress.json` — per-PDF status (`pending`/`converted`/`done`/`failed`/`retries-exhausted`/`abandoned`/`deferred`) keyed by source-relative PDF path (portable across hosts; legacy absolute keys still match); shared by CLI and GUI. Resume skips `done`, rebuilds the EPUB for `converted` (a crash between the live OCR-completion write and the drain), retries `failed`/`pending`.
- Already-converted PDFs (matching `.md`) are skipped; the CLI still rebuilds the EPUB on skip, the GUI skips entirely.
- Intermediary Markdown created this run is deleted when `keep_markdown` is false.

Full examples (explicit vs default output, covers, subfolder preservation): [docs/dev/design.md](docs/dev/design.md) §Output layout.

## Testing

```bash
.venv/bin/python -m pytest tests/    # hermetic; no conda env needed
.venv/bin/python -m pytest -m gui    # pytest-qt widget tests (marker gui)
```

Full guide — what the suite covers, the layers (pure-logic real tests / end-to-end with OCR monkeypatched / pytest-qt GUI widget tests / integration-gated golden), the coverage gate, and the rules: [docs/dev/testing.md](docs/dev/testing.md).

## Running multiple instances

Per output folder, not per machine — one active run per `<output_dir>` (second instance fails fast, dry-run unaffected); different folders may run concurrently. Not guarded: cross-folder resource contention (each instance loads the OCR models). Full details: [docs/dev/design.md](docs/dev/design.md) §Running multiple instances.

Splitting one large library across *several* machines instead? See [docs/user/large-library-guide.md](docs/user/large-library-guide.md) §6 — disjoint author-folder subsets, so no book is converted twice.

## Limitations

- GUI namespaces by source parent, same as the CLI (`<output_dir>/<rel_subfolders>/<base>/`).
- Both use whole-hour windows only (CLI: `default` 00:00–07:00; GUI: Start/Stop Hour 00–23).
- CLI sleeps outside the window until it next opens; GUI only warns (no sleep).
- OCR'd Markdown is untrusted input: `sanitize_markdown` is regex-based and best-effort for the front matter/title; raw HTML in the body is passed to pandoc verbatim (it is how OCR page-anchor spans survive). Do not run this on untrusted PDFs without reviewing output; the EPUB is not sanitized end-to-end.

Patches welcome — see [CONTRIBUTING.md](CONTRIBUTING.md).

## Versioning

Semantic Versioning (`vMAJOR.MINOR.PATCH`). Changes between releases are tracked in [CHANGELOG.md](CHANGELOG.md).

## Project structure

```
pdfs-to-epub.sh      Thin Bash shim — conda activation + console script;
                     `--gui` delegates to launch-gui.sh (unified entry point)
pdfs-to-epub-gui.py  Thin GUI entry — launches the gui/ package
launch-gui.sh        Bash wrapper for the GUI (.command/.bat variants too)
gui/                 PySide6 GUI package — app (MainWindow), worker (conversion
                     thread + repair thread), themes, fonts, settings_panel,
                     repair_dialog, widgets
pdfs_to_epub/        Installable package — pipeline (orchestration) + cli (main) +
                     surya_worker/epub (backends) + ocr (registry) + textlayer
                     (born-digital probe) + structure (structure-aware text-layer
                     extraction) + window_hours + epub_jobs + settings +
                     metadata + hardware + platform + progress + conda + verify +
                     eta + json_utils + cleanup + extract_pdf_meta (standalone helper)
                     + inbox (watcher mode: drain, quarantine, re-drop policy)
pyproject.toml       Package metadata + console script (`pdfs-to-epub`)
requirements.in      Runtime dependency pins (PyYAML, pypdfium2, PySide6,
                     tomli, watchdog)
requirements-lock.txt  Hash-pinned lockfile (pip-compile output)
environment.lock     Machine-record environment snapshot (verify/snapshot/restore)
setup.sh             Guided environment setup (plain-English walkthrough)
bench.py             Benchmark harness (N-iteration timing runs)
Dockerfile           Container image (ENTRYPOINT pdfs-to-epub)
docker-compose.yml   Container run config (samples/ → input, output/ → output)
scripts/             ensure-env.sh (env checks), release.sh,
                     check-latest-deps.py, lib/env.sh — the fleet ops scripts
                     (verification sweep, recovery sweep, checkout sync,
                     status aggregation) are setup-specific and live outside
                     the repo in this project
assets/fonts/        Bundled OFL 1.1 fonts (Sora + Intel One Mono, Reg+Bold) + OFL.txt
docs/                index.md — the documentation index; audience folders:
                     user/ dev/ agents/ records/ (see docs/index.md)
samples/             Sample PDFs (gitignored)
output/              Default output folder (gitignored)
README.md / AGENTS.md / CONTRIBUTING.md / CHANGELOG.md / BUGS.md / docs/
LICENSE              MIT
```

## Author

Vijay Mahrra — [https://github.com/vijinho](https://github.com/vijinho) — vijay@yoyo.org

## Show your appreciation

No payment is required and nothing is unlocked by giving — this project is
maintained for the love of old books and the open-source tools that read
them. But if you'd like to say thanks, here's how:

- **PayPal** — vijay@yoyo.org, any amount you like.
- **Gift vouchers** — I happily collect them: UK ones are preferred, but
  vouchers from anywhere work (ship internationally to the UK, or email the
  code).
- **Hardware** — a spare laptop, drive, or machine is always welcome; email
  me (UK preferred) and we'll arrange collection or postage.

Thank you for being here — it genuinely means a lot.

— Vijay

## License

MIT — see [LICENSE](LICENSE). The bundled fonts in `assets/fonts/` are licensed under the SIL Open Font License 1.1 — see `assets/fonts/OFL.txt` (Sora — The Sora Project Authors; Intel One Mono — The Intel One Mono Project Authors).
