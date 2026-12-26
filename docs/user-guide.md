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

Defaults come from `settings.yaml` (same file the GUI uses). Precedence: CLI option > environment variable > `settings.yaml` > auto-detection. Default file: `~/.config/pdfs-to-epub/settings.yaml` (repo `settings.yaml` as dev fallback).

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
| `--snapshot` / `--verify` / `--verify-restore` | environment drift check against `environment.lock` (`--lock <path>` to override) — full guide: [environment-locking.md](environment-locking.md) |

Named windows always start at midnight. A settings-based window (`--window off` + `running_hours_enabled` in settings.yaml, or the GUI toggle) can start/stop mid-day and wraps midnight (e.g. 22–06); the CLI sleeps until the window next opens.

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
DPI, OCR backend (surya/easyocr), output folder, save logs (+Log file row),
keep intermediary Markdown (default on), sans/mono fonts, dark/light theme.
Settings persist to `settings.yaml`.

Note on the `lang` key (BCP-47, e.g. "fr"): it feeds the EPUB front-matter
language tag only — the **surya** backend does not use it for OCR (it has no
language flag; OCR language is detected by the backend). For non-English OCR,
use `ocr_backend: easyocr`, which passes `lang` to the Reader.

## Troubleshooting (FAQ)

**"surya_ocr not found / OCR will likely fail"**
Activate the conda env (`conda activate surya`) or install
`surya-ocr`. The CLI activates the env automatically if it can find it; if
activation fails it warns and continues.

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
`keep_markdown` is false (settings checkbox / CLI `settings.yaml`). Files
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
