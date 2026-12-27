# User Guide — pdfs-to-epub

[toc]

Convert a folder of PDFs into metadata-carrying EPUB3 books, fully automated.

## Quick start

```bash
pdfs-to-epub /path/to/pdfs
```

This OCR-converts every PDF (sorted, recursive), injects PDF metadata as YAML front matter, and builds an EPUB. Markdown is the intermediate; the EPUB is the deliverable.

- With an explicit output folder: `pdfs-to-epub /path/to/pdfs ./output`
- A single PDF: `pdfs-to-epub book.pdf`
- Machine-readable summary: `pdfs-to-epub --json /path/to/pdfs | jq .`
- Preview without side effects: `pdfs-to-epub --dry-run /path/to/pdfs`

## Batch conversion (CLI)

```bash
pdfs-to-epub samples/ output/
```

CLI: files are dispatched to a cross-PDF thread pool bounded by `--jobs` (default 1 = serial); `--parallel` stays the per-run inference-worker count. GUI: files are processed serially (OCR is GPU-bound; speed is traded for quality). On re-run, `.progress.json` in the output folder decides: `done` skipped, `failed`/`pending` retried, untracked PDFs fall back to the Markdown-existence check.

**Covers** are emitted as `cover-<stem>.png` next to the Markdown (namespaced per PDF). A stale `cover.png` left by a pre-rename run is ignored and never reused — delete old covers manually if you want them gone.

**Progress v2**: `.progress.json` records `created_at` (first attempt) and `finished_at` (terminal) per file. A `done`-marked PDF without a `finished_at` is treated as untracked (warned as stale, re-processed).

Defaults come from `settings.yml` (same file the GUI uses). Precedence: CLI option > environment variable > `settings.yml` > auto-detection. Default file: `~/.config/pdfs-to-epub/settings.yml` (repo `settings.yml` as dev fallback).

Common options:

| Option | Effect |
|--------|--------|
| `--window off` | no pause (default) |
| `--window default` | only run 00:00–06:59, then sleep until midnight |
| `--parallel N` / `--dpi N` | override auto-detected OCR settings |
| `--jobs N` | cross-PDF thread count (default 1 = serial) |
| `--strict-epub` | fail the EPUB job if epubcheck reports ERROR/FATAL |
| `--json` | machine-readable summary to stdout |
| `--dry-run` | print planned actions, no changes |
| `--watch <output_dir>` | live-tail `.progress.json` in the output folder (TUI, Ctrl-C to exit) — positional arg is the output dir, not a source folder |
| `--lang <BCP47>` | EPUB language tag (default `en`; settings `lang` key) |
| `--calibre` | push finished EPUBs into the Calibre library (settings `calibre`) |
| `--pages 1-50,83` | 1-indexed inclusive page range to OCR (default: all pages) |
| `--setup` | print the detected environment report and exit |
| `--list-backends` | list registered OCR backends (name, availability, default) and exit — pairs with `--json` |
| `--ocr-backend NAME` | override the backend for this run (default: settings `ocr_backend` key) |
| `--snapshot` / `--verify` / `--verify-restore` | environment drift check against `environment.lock` (`--lock <path>` to override) — full guide: [environment-locking.md](environment-locking.md) |

Named windows always start at midnight. A settings-based window (`--window off` + `running_hours_enabled` in settings.yml, or the GUI toggle) can start/stop mid-day and wraps midnight (e.g. 22–06); the CLI sleeps until the window next opens.

## OCR backends

`ocr_backend` (settings.yml, or the GUI dropdown) picks the engine:

| Backend | Needs | Notes |
|---------|-------|-------|
| `surya` (default) | `surya` conda env + `llama-server` | AMD ROCm / NVIDIA; best quality; conda env auto-activated by CLI |
| `easyocr` | pip only | CPU, serial, lightweight; `lang` flag works |
| `unlimited_ocr` | torch + transformers + GPU | Baidu Unlimited-OCR: whole book in one request; `lang` ignored; model cached per process |

**Unlimited OCR backend** (`ocr_backend: unlimited_ocr` / `unlimited_ocr` in the GUI):

- Multi-page documents are parsed in a single request with cross-page context (`infer_multi`); one page → `infer`; single-page fallback if the model has no `infer_multi`.
- Requires a CUDA/ROCm GPU (ROCm 7.0+ works — RX 7000/7900) with torch + `transformers` in the project `.venv`, plus the model weights (downloaded from Hugging Face on first run). See [amd-gpu-rocm.md](amd-gpu-rocm.md) for the full setup.
- `--parallel`/`--jobs` are ignored — inference is serialized through one cached model.
- `UNLIMITED_OCR_MODEL` env var overrides the model name (default `baidu/Unlimited-OCR`; set `baidu/Unlimited-OCR-2` for the SR-SWA v2 model).
- If the backend reports unavailable or `run()` returns None (missing GPU/deps, empty OCR result), the job fails with a warning — check availability first:

  ```bash
  .venv/bin/python -c "from pdfs_to_epub.ocr import get_backend; print(get_backend('unlimited_ocr').is_available())"
  ```

> **Caveats (observed on ROCm 7.0 / RX 7900 XTX):**
> - **Console dump / repeat loops.** The model's streamer prints every generated token to stdout; a pathological generation can repeat the same line for thousands of tokens. This is captured and does **not** affect the output file — but do not be alarmed by a long console stream during a run.
> - **Hallucinated spec rows.** Greedy decoding with no EOS emission degenerates into repeated rows/tables in the markdown (e.g. the same Dixons spec line with an ascending y-box, dozens of times). This is model behavior, not a pipeline bug and not an artifact of the console dump — it lands in the EPUB as text. The output is capped at `MAX_LENGTH` (4096 by default) and bounded by free VRAM (see `_effective_max_tokens()` in `pdfs_to_epub/unlimited_ocr_worker.py`); on a low-VRAM card the cap shrinks so the KV budget fits, which can truncate long documents.
> - **No quality gate.** The backend has no hallucination detection — verify the markdown/EPUB output before shipping it.
> - **First run is slow** (~6 GB download); discard first-run wall times.

### Benchmarking backends

To compare `surya` / `easyocr` / `unlimited_ocr` on the CLI (bounded `--pages`, fresh output folder per backend, `--json` + `time`), see [benchmarking.md](benchmarking.md).

### Conda env with all backends

Prefer one env over `.venv` + `surya` conda env? A single `pdfs-to-epub` conda env with ROCm torch, transformers, easyocr and surya-ocr works for every backend: [conda-env-setup.md](conda-env-setup.md). Both launchers (`launch-gui.sh`, `pdfs-to-epub.sh`) prefer this env when it exists (resolved by scanning the usual conda bases) — it is used for every backend, surya included. The `.venv`/`surya`-env fallbacks remain only as a last resort.

## Desktop GUI

```bash
./launch-gui.sh
```

1. Drag & drop PDFs/folders onto the drop zone (or Add PDFs… / Add Folder…).
2. Press **Convert** — toggles ▶ Convert / Processing… / ▶ Resume / Cancel. Pause is between files only; Cancel stops immediately.
3. Watch the overall bar + ETA (rolling average of the last 5 files) and the
   per-file bar. The Failed listing shows each failure with its reason;
   **Re-queue Failed** returns the selected (or all) failed files to the queue.

Settings dialog: run-during-hours toggle + Start/Stop hours, parallel workers,
DPI, OCR backend (surya/easyocr/unlimited_ocr), output folder, save logs (+Log file row),
keep intermediary Markdown (default on), sans/mono fonts, dark/light theme.
Settings persist to `settings.yml`.

Note on the `lang` key (BCP-47, e.g. "fr"): it feeds the EPUB front-matter
language tag only — the **surya** backend does not use it for OCR (it has no
language flag; OCR language is detected by the backend). For non-English OCR,
use `ocr_backend: easyocr`, which passes `lang` to the Reader. (The
`unlimited_ocr` backend has no `lang` flag either — the model's tokenizer and
language coverage are fixed per model version.)

## Troubleshooting (FAQ)

**"surya_ocr not found / OCR will likely fail"**
Activate the conda env (`conda activate surya`) or install
`surya-ocr`. The CLI activates the env automatically if it can find it; if
activation fails it warns and continues.

**Unlimited OCR reports unavailable / returns None**
Check `is_available()` (see OCR backends). If it's False: the venv has a CUDA
torch build (reinstall ROCm torch, see [amd-gpu-rocm.md](amd-gpu-rocm.md)) or
no GPU is visible. If it's True but the run still fails: another process holds
the GPU (`/opt/rocm/bin/amd-smi`) — free the VRAM (stop e.g. a local agent
engine; OCR needs ~6+ GB). A `HIP out of memory … 0 bytes free` error means
exactly that.

**No EPUB produced / `[EPUB ✗]`**
Check pandoc is installed (`pandoc --version`). The build is tolerated: the
pipeline continues and reports the failure. With `--strict-epub` the job fails
loudly when epubcheck reports ERROR/FATAL.

**"Outside processing window"**
The CLI sleeps until the window next opens (named windows → midnight;
settings windows → next window open). The GUI only warns — adjust
running-hours in the GUI settings or pass `--window`.

**Crashed mid-run — resume?**
Just re-run the same command. `.progress.json` in the output folder records
`done`/`failed`/`pending` per PDF; `done` PDFs are skipped, `failed`/`pending`
are retried.

**epubcheck warnings**
Epubcheck is optional and non-fatal: findings are logged as warnings, never
raised as failures, unless `--strict-epub` is set.

**Markdown deleted after a run**
Intermediary Markdown created this run is deleted when
`keep_markdown` is false (settings checkbox / CLI `settings.yml`). Files
already converted are never touched, and only the `.md` files are removed —
never the emptied-folder sweep — so EPUBs/covers in the same `<stem>` folder
survive. Uncheck the box (or set `keep_markdown: true`) to keep them.
The EPUB build runs on a temp copy of the Markdown, so a failed or killed
build never rewrites the source `.md`.

**Resume after a failure — the failed file is marked "failed" forever**
Re-queue it: in the GUI press "Re-queue Failed"; in the CLI, delete the failure
entry from `.progress.json` or re-run (failed files are retried automatically).

**GUI flattening vs CLI subfolders**
Both the CLI and the GUI namespace the output by source-relative subfolders
(`<output_dir>/<rel>/<base>/<base>.md`), so same-stem PDFs from different
subfolders never collide. EPUB policy matches the CLI: explicit output →
output folder; default → next to the source PDF.

## Logs

The GUI can save a timestamped log file (`<output>/pdfs-to-epub-<YYYY-MM-DD-HHMMSS>.log`
or a custom path) per run. The CLI prints progress/warnings to stderr (stdout stays
clean for `jq` with `--json`).
