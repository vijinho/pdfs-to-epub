# User Guide — pdfs-to-epub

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

Files are processed **serially** (OCR is GPU-bound; speed is traded for quality). On re-run, `.progress.json` in the output folder decides: `done` skipped, `failed`/`pending` retried, untracked PDFs fall back to the Markdown-existence check.

Defaults come from `settings.yaml` (same file the GUI uses). Precedence: CLI option > environment variable > `settings.yaml` > auto-detection. Default file: `~/.config/pdfs-to-epub/settings.yaml` (repo `settings.yaml` as dev fallback).

Common options:

| Option | Effect |
|--------|--------|
| `--window off` | no pause (default) |
| `--window default` / `economy7` | only run 00:00–06:59 / 00:00–07:59, then sleep until midnight |
| `--output <dir>` | force the Markdown/EPUB output folder |
| `--parallel N` / `--detector-batch-size N` / `--dpi N` | override auto-detected OCR settings |
| `--strict-epub` | fail the EPUB job if epubcheck reports ERROR/FATAL |
| `--ocr-backend <name>` | OCR engine (`marker` default); also set via `ocr_backend` in settings.yaml |
| `--json` | machine-readable summary to stdout |
| `--dry-run` | print planned actions, no changes |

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
detector batch size, DPI, output folder, save logs, keep intermediary Markdown
(default on), sans/mono fonts, dark/light theme. Settings persist to
`settings.yaml`.

## Troubleshooting (FAQ)

**"marker_single not found / OCR will likely fail"**
Activate the conda env (`conda activate markerpdf`) or install
`marker-pdf`. The CLI activates the env automatically if it can find it; if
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
already converted are never touched. Uncheck the box (or set
`keep_markdown: true`) to keep them.

**Resume after a failure — the failed file is marked "failed" forever**
Re-queue it: in the GUI press "Re-queue Failed"; in the CLI, delete the failure
entry from `.progress.json` or re-run (failed files are retried automatically).

**GUI flattening vs CLI subfolders**
The CLI preserves source subfolders; the GUI flattens into the output folder
(`<output_dir>/<base>/<base>.md`) by default, or preserves the source
subfolder structure when the `preserve_folders` setting is on — matching the
CLI exactly. EPUB policy matches the CLI: explicit output → output folder;
default → next to the source PDF.

## Logs

The GUI can save a timestamped log file
(`<output>/pdfs-to-epub-<YYYY-MM-DD-HHMMSS>.log` or a custom path) per run.
The CLI prints progress lines and warnings to stderr (stdout stays clean for
`jq` with `--json`).
