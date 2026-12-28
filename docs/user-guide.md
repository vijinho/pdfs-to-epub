# User Guide — pdfs-to-epub

[toc]

Convert a folder of PDFs into metadata-carrying EPUB3 books, fully automated.

## Quick start

```bash
pdfs-to-epub /path/to/pdfs
```

This converts every PDF (sorted, recursive): pages with a usable embedded text layer take the text layer instead of OCR, the rest go through OCR ([docs/design.md](design.md) §Born-digital fast path); PDF metadata is injected as YAML front matter and an EPUB is built. Markdown is the intermediate; the EPUB is the deliverable.

- With an explicit output folder: `pdfs-to-epub /path/to/pdfs ./output`
- A single PDF: `pdfs-to-epub book.pdf`
- Machine-readable summary: `pdfs-to-epub --json /path/to/pdfs | jq .`
- Preview without side effects: `pdfs-to-epub --dry-run /path/to/pdfs`

## Batch conversion (CLI)

```bash
pdfs-to-epub samples/ output/
```

CLI: files are dispatched to a cross-PDF thread pool bounded by `--jobs` (default 1 = serial); `--parallel` stays the per-run inference-worker count. GUI: files are processed serially (OCR is GPU-bound; speed is traded for quality). On re-run, `.progress.json` in the output folder decides: `done` skipped, `failed`/`pending` retried, untracked PDFs fall back to the Markdown check — non-empty Markdown counts as converted.

**Covers** are emitted as `cover-<stem>.png` next to the Markdown (namespaced per PDF). A stale `cover.png` left by a pre-rename run is ignored and never reused — delete old covers manually if you want them gone.

**Progress v2**: `.progress.json` records `created_at` (first attempt) and `finished_at` (terminal) per file. A `done`-marked PDF without a `finished_at` is treated as untracked (warned as stale, re-processed).

Defaults come from `settings.yml` (same file the GUI uses). Precedence: CLI option > environment variable > `settings.yml` > auto-detection. Default file: `~/.config/pdfs-to-epub/settings.yml` (repo `settings.yml` as dev fallback).

The full option reference is README.md §Usage (canonical). The most common:

| Option | Effect |
|--------|--------|
| `--window off` / `--window default` | no pause (default) / run only 00:00–06:59, then sleep until midnight |
| `--parallel N` / `--dpi N` | override the auto-detected OCR inference workers / raster DPI |
| `--jobs N` | cross-PDF thread count (default 1 = serial) |
| `--json` | machine-readable summary to stdout |
| `--dry-run` | print planned actions, no changes |
| `--strict-epub` | fail the EPUB job if epubcheck reports ERROR/FATAL |
| `--pages 1-50,83` | 1-indexed inclusive page range to OCR (default: all pages) |
| `--watch <output_dir>` | live-tail `.progress.json` in the output folder (TUI, Ctrl-C to exit) — the positional arg is the output dir, not a source folder |
| `--inbox DIR` | inbox watcher mode: convert everything present in DIR in one shot (cron-friendly); failures are quarantined to `<DIR>/quarantine`; a re-dropped name converts again only if its content changed |
| `--inbox-wait SECONDS` | with `--inbox`: observe for up to SECONDS before draining (arrival detection via watchdog); default `0` = pure one-shot |

**Inbox watcher mode** (`--inbox`) is drain-first: one run converts everything
present in the watched folder and exits — no resident process, so cron (or a
scheduled task) provides the periodicity. Point a delivery tool (e.g. `rclone
sync remote:inbox ~/inbox`) at it and sync results back; the inbox is a trust
boundary — filenames never reach a shell, quarantine moves stay contained, and
partial files are skipped until their size is stable across two polls. Failed
conversions are quarantined to `<DIR>/quarantine` with a fingerprint record;
re-dropping the identical content does not re-convert it (the quarantined copy
stands, with a note), while a changed re-drop converts again.

Environment and maintenance options (`--setup`, `--check`, `--info`, `--snapshot`,
`--verify`, `--verify-restore`, `--lock`, `--cleanup`, `--cleanup-dry-run`,
`--list-backends`, `--ocr-backend`, `--lang`, `--calibre`, `--settings`,
`--verbose`, `--version`): README.md §Usage. Environment drift workflow:
[environment-locking.md](environment-locking.md).

Named windows always start at midnight. A settings-based window (`--window off` + `running_hours_enabled` in settings.yml, or the GUI toggle) can start/stop mid-day and wraps midnight (e.g. 22–06); the CLI sleeps until the window next opens.

**The window is time-based, not quota-based.** `--window` / the running-hours setting caps *runtime hours* (the CLI only runs inside the window), not *files per window* — nothing limits how many files are processed per window. If you need a per-window file cap that does not exist today; use the `--jobs`/concurrency settings instead.

## OCR backends

`ocr_backend` (settings.yml, or the GUI dropdown) picks the engine:

| Backend | Needs | Notes |
|---------|-------|-------|
| `surya` (default) | `pdfs-to-epub` conda env + `llama-server` | AMD ROCm / NVIDIA; best quality; conda env auto-activated by CLI |

Adding another engine later: write a `SuryaBackend`-style class in a `<name>_backend.py` module and register it via `register_backend` in `pdfs_to_epub/ocr.py` — settings validation is automatic (`_parse_backend` checks `available_backends()`); pipeline/CLI/GUI code stays unchanged.

### Conda env

Prefer one env over a `.venv`? A single `pdfs-to-epub` conda env with surya-ocr works for every backend: [conda-env-setup.md](conda-env-setup.md). Both launchers (`launch-gui.sh`, `pdfs-to-epub.sh`) resolve this env by scanning the usual conda bases and create + populate it when missing. A working repo `.venv` is only a `launch-gui.sh` last resort; the legacy `surya`-env fallback exists only in the Windows launcher.

## Desktop GUI

```bash
./launch-gui.sh
```

Equivalent: `./pdfs-to-epub.sh --gui` — the CLI shim delegates to `launch-gui.sh`
(same flags, same behaviour, same exit codes).

**Passing CLI flags to the GUI.** `./pdfs-to-epub.sh --gui --dpi 300 --window default`
also works: the launcher merges the mappable CLI flags — `--dpi`, `--parallel`,
`--ocr-backend`/`--backend`, `--lang`, `--calibre`, `--strict-epub`, `--window`,
and an output-directory positional — into `settings.yml` before the GUI launches
(the GUI ignores argv, so settings.yml is the only channel that reaches it).
The write is persistent: the values also apply to later plain GUI launches.
CLI-only flags (`--jobs`, `--pages`, `--force-ocr`, `--consensus`, `--layout`,
`--benchmark`, `--bench-report`, `--json`, `--verbose`, `--version`,
`--dry-run`, `--setup`, `--info`, `--list-backends`, `--watch`, `--check`,
`--cleanup`, `--cleanup-dry-run`, `--snapshot`, `--verify`, `--verify-restore`,
`--lock`, `--gui`) warn once and are ignored. Schema detail:
[docs/settings.md](settings.md) §CLI-args → GUI bridge.

1. Drag & drop PDFs/folders onto the drop zone (or Add PDFs… / Add Folder…).
2. Press **Convert** — toggles ▶ Convert / Processing… / ▶ Resume / Cancel. Pause is between files only; Cancel stops immediately.
3. Watch the overall bar + ETA and the per-file bar. Before a run, the ETA
   label shows an estimate for the queued files (from this machine's benchmark
   history, or hardware-tier defaults — best-effort, never blocks Convert);
   during the run it switches to the rolling average of the last 5 files. The
   Failed listing shows each failure with its reason;
   **Re-queue Failed** returns the selected (or all) failed files to the queue.

**Inbox watcher pane** — press the **📥 Inbox** header button to open the
watched-folder pane (the GUI surface of the CLI's `--inbox` mode; drain-aligned,
no resident process):

1. **Choose…** picks the inbox folder; the pane scans it and the queue mirrors
   what the folder holds (the `quarantine/` subfolder is excluded, partial files
   are skipped until stable, unchanged re-drops are skipped — the same policies
   as the CLI `--inbox` mode). The status line reports ready/skipped counts.
2. **Refresh** re-checks the folder — new arrivals are picked up; each scan is a
   one-shot snapshot (cron-style delivery tools like `rclone sync` into the
   folder between scans).
3. **Convert** drains the inbox in one shot — the existing conversion path, no
   new machinery.
4. After a run with failures, **Quarantine Failed** moves the failed files to
   `<inbox>/quarantine` (fingerprint recorded; a re-dropped name converts again
   only if its content changed) and **Retry Failed** re-queues them and starts
   the drain immediately. Selection semantics match Re-queue Failed: selected
   files, or all when nothing is selected. In the GUI quarantine is your
   decision; the CLI `--inbox` mode quarantines automatically after the run.

Settings dialog: run-during-hours toggle + Start/Stop hours, parallel workers,
DPI, OCR backend (surya), output folder, save logs (+Log file row),
keep intermediary Markdown (default on), preserve folder structure (default on —
the source's relative subfolders are mirrored under the output root; set off for a
flat `<output>/<stem>/<stem>.md` layout), benchmark history row (default off —
a completed run appends one `benchlog` row, mirroring the CLI's `--benchmark`),
sans/mono fonts, dark/light theme.
Settings persist to `settings.yml`.

Note on the `lang` key (BCP-47, e.g. "fr"): it feeds the EPUB front-matter
language tag only — the **surya** backend does not use it for OCR (no language
flag; OCR language is auto-detected by the backend, 90+ languages). Detail:
[docs/design.md](design.md) §OCR backend abstraction.

## Troubleshooting (FAQ)

**"surya_ocr not found / OCR will likely fail"**
Activate the conda env (`conda activate pdfs-to-epub`) or install
`surya-ocr`. The CLI activates the env automatically if it can find it; if
activation fails it warns and continues.

**"WARNING: GPU … detected but not enabled for this project"**
The CLI found a GPU but the matching llama.cpp ggml backend library
(ROCm/CUDA/Metal) is missing, so inference falls back to CPU — the run
continues (warn, never blocks). Check the ggml backend lib and GPU drivers.
`--info` prints the full detection table: the GPU-enabled state, the backend
lib, and the accelerator state (NPU / MLX lines). On Apple Silicon an
installed MLX stack is an opt-in GPU path even when the ggml lib is missing
(`SURYA_INFERENCE_BACKEND=mlx`; docs/surya.md §7).

**OCR is slow on a shared-GPU desktop — the GPU already runs a resident LLM**
An always-on local LLM server shares the card's VRAM with surya, so OCR runs
under contention (slower). On a 24 GB card leave **6–8 GB free** for surya (peak
4.3–4.8 GB) by keeping the LLM's model + context + reserves **≤ 16–18 GB**
(quantise down, cut `--ctx`, trim `--prefix-cache-mb`/`--vision-reserve`), and
check `rocm-smi --showmeminfo vram` shows ≥ 6 GB free before converting. Per-machine
budget: docs/surya.md §4.1 (VRAM floor §2).

**"NOTE: MLX is installed but not active"**
On Apple Silicon, surya's MLX backend is an opt-in GPU accelerator. The note means
MLX is installed but the run is using the default llama.cpp/Metal stack. It measured
~2.4× faster on the M6 16 GB Mac (parity on the M1 Pro 32 GB) — opt in with
`SURYA_INFERENCE_BACKEND=mlx` + `SURYA_MLX_MODEL` (docs/surya.md §7). Warn-only,
never blocks.

**No EPUB produced / `[EPUB ✗]`**
Check pandoc is installed (`pandoc --version`). The build is tolerated: the
pipeline continues and reports the failure. A failed build is retried up to
3 times with backoff (`[EPUB-RETRY]` lines; 10s/20s/40s) on both the CLI and
the GUI — only after all attempts fail is it reported. With `--strict-epub`
the job fails loudly when epubcheck reports ERROR/FATAL.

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
Identical: both namespace the output by source-relative subfolders, and the EPUB
policy matches (explicit output → output folder; default → next to the source
PDF). Details: [design.md](design.md) §Output layout.

## Logs

The GUI can save a timestamped log file (`<output>/pdfs-to-epub-<YYYY-MM-DD-HHMMSS>.log`
or a custom path) per run. The CLI prints progress/warnings to stderr (stdout stays
clean for `jq` with `--json`).
