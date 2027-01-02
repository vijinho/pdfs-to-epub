# User Guide — pdfs-to-epub

[toc]

Convert a folder of PDFs into metadata-carrying [EPUB3](https://www.w3.org/publishing/epub3/) books, fully automated.

## Quick start

```bash
pdfs-to-epub /path/to/pdfs
```

This converts every PDF (sorted, recursive): pages with a usable embedded text layer take the text layer instead of OCR, the rest go through OCR ([docs/dev/design.md](../dev/design.md) §Born-digital fast path); metadata is injected as YAML front matter and an EPUB is built. In a [Calibre](https://calibre-ebook.com) library the curated `metadata.opf` beside the PDF supplies the title, author, and publication date (it outranks the PDF's embedded dict; [docs/dev/design.md](../dev/design.md) §Metadata injection). [Markdown](https://daringfireball.net/projects/markdown/) is the intermediate; the EPUB is the deliverable.

- With an explicit output folder: `pdfs-to-epub /path/to/pdfs ./output`
- A single PDF: `pdfs-to-epub book.pdf`
- Machine-readable summary: `pdfs-to-epub --json /path/to/pdfs | [jq](https://jqlang.org) .`
- Preview without side effects: `pdfs-to-epub --dry-run /path/to/pdfs`

## Batch conversion (CLI)

```bash
pdfs-to-epub samples/ output/
```

CLI: files are dispatched to a cross-PDF thread pool bounded by `--jobs` (default 1 = serial); `--parallel` stays the per-run inference-worker count. GUI: the same pattern — the `jobs` setting (the **Parallel books** control in the settings dialog) bounds the cross-PDF pool (default 1 = serial; OCR is GPU-bound, speed is traded for quality). On re-run, `.progress.json` in the output folder decides: `done` skipped, `failed`/`pending` retried, `deferred` retried for free (roadmap 98 — the inference server was unhealthy at dispatch; no retry consumed), untracked PDFs fall back to the Markdown check — non-empty Markdown counts as converted.

**Covers** are emitted as `cover-<stem>.png` next to the Markdown (namespaced per PDF). A stale `cover.png` left by a pre-rename run is ignored and never reused — delete old covers manually if you want them gone.

**Progress v2**: `.progress.json` records `created_at` (first attempt) and `finished_at` (terminal) per file. A `done`-marked PDF without a `finished_at` is treated as untracked (warned as stale, re-processed).

Defaults come from `settings.yml` (same file the GUI uses). Precedence: CLI option > environment variable > `settings.yml` > auto-detection. Default file: `~/.config/pdfs-to-epub/settings.yml` (repo `settings.yml` as dev fallback).

The full option reference is README.md §Usage (canonical). The most common:
(Worked examples with **real captured output** for every option: the
§CLI examples section below.)

| Option | Effect |
|--------|--------|
| `-w, --window off` / `none` / `default` | no pause (default) / run only 00:00–07:00, then sleep until midnight |
| `-p, --parallel N` / `-d, --dpi N` | override the auto-detected OCR inference workers / raster DPI |
| `-j, --jobs N` | cross-PDF thread count (default 1 = serial); without the flag the `jobs` settings key applies (roadmap 118) |
| `-J, --json` | machine-readable summary to stdout |
| `-D, --dry-run` | print planned actions, no changes |
| `-e, --strict-epub` | fail the EPUB job if [epubcheck](https://github.com/w3c/epubcheck) reports ERROR/FATAL |
| `-o, --on-complete SCRIPT` | run a user script after each EPUB build completes — receives the EPUB/Markdown/source paths as arguments; warn-only on failure (also a GUI setting / `on_complete` in settings.yml) |
| `-P, --pages 1-50,83` | 1-indexed inclusive page range to OCR (default: all pages) |
| `-W, --watch <output_dir>` | live-tail `.progress.json` in the output folder (TUI, Ctrl-C to exit) — the positional arg is the output dir, not a source folder |
| `-i, --inbox DIR` | inbox watcher mode: convert everything present in DIR in one shot (cron-friendly); failures are quarantined to `<DIR>/quarantine`; a re-dropped name converts again only if its content changed |
| `-I, --inbox-wait SECONDS` | with `--inbox`: observe for up to SECONDS before draining (arrival detection via [watchdog](https://pypi.org/project/watchdog/)); default `0` = pure one-shot |

**Completion hook** (`--on-complete`) — your script runs after each EPUB build
completes and receives the output file paths as arguments (`"$1"` EPUB, `"$2"`
Markdown, `"$3"` source PDF), so it can do whatever you like with them. Example:
speak each book aloud with TTS as it finishes:

```bash
printf '#!/bin/sh\nsay -f "$2"\n' > ~/bin/tts-hook.sh && chmod +x ~/bin/tts-hook.sh
pdfs-to-epub --on-complete ~/bin/tts-hook.sh samples/ output/
```

The same hook is settable in the GUI (Settings → **On-complete script**) and via
`on_complete` in `settings.yml`. A failing or hung script warns (300 s timeout)
but never blocks the run.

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
[../dev/maintenance.md](../dev/maintenance.md) §Environment locking.

Named windows always start at midnight. A settings-based window (`--window off` + `running_hours_enabled` in settings.yml, or the GUI toggle) can start/stop mid-day and wraps midnight (e.g. 22–06); the CLI sleeps until the window next opens.

**The window is time-based, not quota-based.** `--window` / the running-hours setting caps *runtime hours* (the CLI only runs inside the window), not *files per window* — nothing limits how many files are processed per window. No per-window file cap exists today — use the `--jobs`/concurrency settings to bound throughput instead.

**Scheduling for cheap tariffs (Economy 7).** UK Economy 7 (and similar overnight tariffs) run at roughly 1/3 of the day rate — set the window to the cheap hours (e.g. running hours 0–6) and unattended conversions land on the cheap tariff. `--benchmark` runs measure CPU+GPU package power (docs/user/benchmarking.md §13), and the energy figure excludes the window pause — the Wh number is the conversion cost regardless of the pause length; cost = Wh / 1000 × tariff.

## CLI examples — learn by running

Every option group below shows a real command and its **real captured output**
(a fleet CUDA laptop — RTX 5060 Ti 16 GB, Linux, [surya](https://github.com/datalab-to/surya) backend; captures used
`samples/ONKYO_A-9030_datasheet_EN.pdf`). The canonical flag/default table is
README.md §Usage — this section is the worked-example walkthrough.

**Exit codes** (verified against `cli.py`): `0` success (including `--dry-run`
and every report mode) · `1` run failure (missing source, refused output
folder, mid-run `--verify-restore` conflict) · `2` environment/usage problem
(unknown OCR backend, missing benchmark history, missing lockfile, `--watch`
without an output dir, invalid option values, `--setup` with only optional
tools missing). `--setup` alone: `1` = a required tool missing, `2` =
optional-only missing, `0` = healthy.

### First run — dry-run, then convert

```bash
pdfs-to-epub --dry-run --pages 1-2 --window off samples/Manual.pdf out/
```

```
Hardware:  16 CPU cores, 15231 MB RAM, NVIDIA GeForce RTX 5060 Ti (16311 MB VRAM)
Threads:   OMP/MKL/OPENBLAS = 16 (cores: 16)
OCR:       surya
Parallel:  6  |  DPI: 96

Source:  /usr/local/src/pdfs-to-epub/samples
Output:  /tmp/cap-out
Window:  off (00:00–24:00)

=== Phase 1: Converting PDFs to Markdown (OCR) ===

Found 1 PDF(s) in /usr/local/src/pdfs-to-epub/samples
Already converted: 0 / 1

  [DRY-RUN] would run surya OCR on: ONKYO_A-9030_datasheet_EN.pdf
  [DRY-RUN] would inject PDF metadata into ONKYO_A-9030_datasheet_EN.md
  [DRY-RUN] would generate EPUB: ONKYO_A-9030_datasheet_EN.epub

Dry run — no EPUB generation.

✅ Dry run complete — nothing was converted.
   Would convert:     1
   Already converted: 0
   This window:       0
```

The banner is the auto-detection result: VRAM → parallel tier (16 GB → 6
workers), CPU/RAM → the thread env. Drop `--dry-run` to convert for real:

```bash
pdfs-to-epub --pages 1-2 --window off samples/Manual.pdf out/
```

```
Hardware:  (same banner as above)

=== Phase 1: Converting PDFs to Markdown (OCR) ===

Found 1 PDF(s) in /usr/local/src/pdfs-to-epub/samples
Already converted: 0 / 1

  [CONVERT] ONKYO_A-9030_datasheet_EN.pdf (0.1s)

Waiting for EPUB generation (up to 3 hours)…

✅ Conversion complete!
   Total converted:   1
   Skipped (done):    0
   This window:       1

   Per-file durations:
     ONKYO_A-9030_datasheet_EN.pdf: 0.1 s

   EPUBs saved to:    /tmp/cap-r1
   Markdowns:         /usr/local/src/pdfs-to-epub/samples → /tmp/cap-r1 (organized)

## Run summary

| Machine | Sample | Pages | Converted | Failed | EPUB failures | Wall time | Backend | GPU | Backend lib |
|---|---|---|---|---|---|---|---|---|---|
| CUDA laptop | ONKYO_A-9030_datasheet_EN.pdf | 1-2 | 1 | 0 | 0 | 2.6 s | surya | NVIDIA GeForce RTX 5060 Ti | /usr/lib/ggml/libggml-cuda.so |
```

Long runs emit a `[HEARTBEAT]` progress line every 10 minutes (`converted
X/M · in flight K · queued J · EPUBs built N · failures F · ETA`), so a
multi-day run that goes quiet between book boundaries still shows life.
Books over 25 pages also emit an `[HEARTBEAT] in flight: <book> — N/M
pages OCR'd` line at each OCR chunk boundary, so in-book progress is
visible in the log. Through the OCR phase of a long run, `converted`
advances as each book's OCR completes (a live count, roadmap 125; under
`--jobs` > 1 every finished book counts the moment its worker completes,
roadmap 145), while
`EPUBs built` sits at 0 by design — the CLI defers every EPUB build to the
end of the run (the drain), where it advances; that is not a
stall ([docs/dev/design.md](../dev/design.md) §CLI-specific design — "Two-phase
execution"). Every run also records machine-readable liveness telemetry:
one JSON line every 60 s through the log (`[LIVENESS]`) and to
`<output>/.liveness.jsonl` — the in-flight book, pages done, rolling
pages/min, server busy, and a verdict (progressing / idle / frozen /
no-data). A `frozen:true` record is the huge-book rule's worker-side
trigger, readable from the record instead of manual server-CPU sampling
([docs/dev/design.md](../dev/design.md) — "Liveness / throughput
telemetry"); the watchdog still checks the server before acting.

### Machine-readable output — `--json`

`--json` prints one JSON object to **stdout**; progress output stays off
stdout, so piping to `jq` works:

```bash
pdfs-to-epub --json --pages 1-2 --window off samples/Manual.pdf out/ | jq .summary
```

```json
{
  "machine": "cuda-laptop",
  "date": "2026-12-28 22:42:01",
  "sample": "ONKYO_A-9030_datasheet_EN.pdf",
  "pages": "1-2",
  "total": 1,
  "converted": 1,
  "skipped": 0,
  "failed": 0,
  "epub_failures": 0,
  "window_count": 1,
  "wall_seconds": 2.6,
  "backend": "surya",
  "gpu": "NVIDIA GeForce RTX 5060 Ti",
  "vram_mb": 16311,
  "cores": 16,
  "gpu_enabled": true,
  "backend_lib": "/usr/lib/ggml/libggml-cuda.so",
  "python": "3.14.11",
  "quarantined": []
}
```

The full object also carries `per_pdf` (one entry per PDF: `pdf`, `status`
(`converted`/`pending`/`failed`/`skipped`), `epub`, `code`) and `failures`
(one entry per failure: `pdf`, `error`). With `--dry-run` the same shape is
emitted with `converted: 0` and every `per_pdf` status `"pending"`.

### Know your machine

```bash
pdfs-to-epub --version
```

```
pdfs-to-epub v3.6.0-5-g31fb21d
```

In a git checkout the version can carry a git-describe suffix; an installed
package reports the plain version.

```bash
pdfs-to-epub --info
```

```
OS:          linux
Arch:        x86_64
CPU:         AMD Ryzen 7 H 255 w/ Radeon 780M Graphics (16 cores)
RAM:         15231 MB
GPU:         NVIDIA GeForce RTX 5060 Ti (nvidia)
VRAM:        16311 MB
GPU enabled: yes
Backend lib: /usr/lib/ggml/libggml-cuda.so
NPU:         (none detected)
MLX:         not installed
```

`--info` is the first thing to attach when reporting a problem — it shows the
GPU-enabled state, the backend lib, and the accelerator state (NPU/MLX lines).

```bash
pdfs-to-epub --list-backends
```

```
Available OCR backends:
 *surya           available
```

The `*` marks the default. `--ocr-backend NAME` selects a different engine
(unknown names exit 2).

```bash
pdfs-to-epub --check
```

```
pdfs-to-epub v3.6.0-5-g31fb21d
[INFO] conda_env — available (not active)
Environment OK — all tools present.
```

`--setup` is the full environment doctor — a version/hardware header plus a
tool table with status and install hints:

```bash
pdfs-to-epub --setup
```

```
Version:   v3.6.0-5-g31fb21d
Platform:  linux
Python:    3.14.11
Hardware:  16 cores, 15231 MB RAM, NVIDIA GeForce RTX 5060 Ti (16311 MB VRAM)

Tool            Status    Hint
✓ python3       ok        Install Python 3.10+
✓ surya_ocr     ok        conda activate pdfs-to-epub  (...)
✓ pandoc        ok        install pandoc: pacman (Arch/CachyOS), apt-get (Debian/Ubuntu), or brew (macOS)
✓ epubcheck     ok        Optional EPUB validation
✗ conda         missing   Install miniconda/mambaforge
✓ pypdfium2     ok
✓ llama-server  ok        Build llama.cpp with ROCm: ...
```

### Control the conversion

| Flag | Effect | What you see |
|---|---|---|
| `-w, --window default` / `off` / `none` | run only 00:00–07:00 / no pause (default) | the banner shows `Window: default (00:00–07:00)`; outside the window the CLI prints `Outside processing window (00:00–07:00). Sleeping Xh Ym…` and waits |
| `-p, --parallel N` | per-run OCR inference workers (1–64) | the banner's `Parallel:` value |
| `-j, --jobs N` | cross-PDF thread count (default 1 = serial); without the flag the `jobs` settings key applies (roadmap 118) | no CLI output line — the dispatch order changes; the GUI worker logs `Cross-PDF parallelism: N books concurrently` |
| `-d, --dpi N` | OCR raster DPI (50–1200) | the banner's `DPI:` value |
| `-P, --pages 1-50,83` | 1-indexed inclusive page range (default: all pages) | the run summary shows `Pages: 1-50,83` |
| `-f, --force-ocr` | OCR every page — skip the born-digital text-layer fast path | the per-file duration rises to the full OCR cost |
| `--fresh` / `--no-resume` | clean restart — reconvert every discovered book, ignoring done marks and existing deliverables (they overwrite in place); mutually exclusive with `--reconvert` | the `Fresh run (--fresh)` line; every book re-OCRs |
| `-K, --reconvert` | Re-run conversion for the sources named in the reprocessing queue (`.reprocess.jsonl` beside the output root); done marks and existing Markdown are bypassed, deliverables overwrite in place | a `Reconvert queue: N source(s) matched` line, then the queued books re-convert like any other run |
| `-Q, --reconvert-reason REASON` | Repeatable — reconvert only the books whose recorded evidence matches REASON (roadmap 95): `ocr-failed`, `epub-failed`, `retries-exhausted`, `abandoned` or `quality-flagged`; requires `--reconvert` and replaces its queue restriction when given (a deferred book — roadmap 98, server health — records no reason: it resumes for free) | a `Reconvert reasons (…): X/Y PDF(s) selected.` line, then only the matching books re-convert |
| `-m, --min-pages N` | Convert only PDFs with at least N pages (inclusive; roadmap 90) — combines with `--max-pages` (AND); undecidable page counts ride through with a warning; without the flag the `min_pages` settings key applies (roadmap 96) | a `Page-count band (>= N pages): X/Y PDF(s) selected.` line, then only the in-band books convert — skipped books are listed at run end (`[BAND-DEFERRED]` log lines + `deferred-band.txt`; roadmap 129) |
| `-M, --max-pages N` | Convert only PDFs with at most N pages (inclusive; roadmap 90) — combines with `--min-pages` (AND); undecidable page counts ride through with a warning; without the flag the `max_pages` settings key applies (roadmap 96) | a `Page-count band (<= N pages): X/Y PDF(s) selected.` line, then only the in-band books convert — skipped books are listed at run end (`[BAND-DEFERRED]` log lines + `deferred-band.txt`; roadmap 129) |
| `-z, --max-size {auto,N}` | Skip PDFs larger than N MB at discovery (roadmap 91); `auto` = hardware-calibrated ceiling from RAM/VRAM + tier, `N` = fixed whole-MB ceiling, `0` = no filter; unreadable sizes ride through with a warning; without the flag the `max_size` settings key applies (roadmap 96) | a `File-size cap (<= N MB, auto): X/Y PDF(s) selected.` line, then only the in-cap books convert — skipped books are listed at run end (`[BAND-DEFERRED]` log lines + `deferred-band.txt`; roadmap 129) |
| `-v, --verbose` / `-v` | extra debug output | plumbed through the pipeline; today's visible effect is minimal (reserved) |

### OCR quality

| Flag | Effect | What you see |
|---|---|---|
| `-n, --consensus` | opt-in [Tesseract](https://github.com/tesseract-ocr/tesseract) re-transcription of low-confidence/degenerate pages; disagreements flagged in `quality.json` | without tesseract on PATH: `--consensus requested but tesseract is not on PATH — skipping the consensus gate` |
| `-L, --layout` | layout-aware structure pass over OCR'd pages (opt-in; for scans) | structure applied during the OCR phase; no extra banner line |
| `-O, --ocr-backend NAME` | select an engine from `--list-backends` | the banner's `OCR:` line; unknown names exit 2 |

### EPUB, language & the completion hook

| Flag | Effect | What you see |
|---|---|---|
| `-l, --lang fr` | EPUB language tag (front matter only — the surya backend auto-detects the OCR language, 90+ languages) | no CLI line; the EPUB metadata changes |
| `-e, --strict-epub` | fail the EPUB job when epubcheck reports ERROR/FATAL | a strict failure marks the file failed; warnings alone never fail it |
| `-c, --calibre` | push finished EPUBs into the Calibre library (`calibredb add`) | warn-only on any failure (no `calibredb`, missing library, non-zero exit) |
| `-o, --on-complete SCRIPT` | run a user script after each EPUB build — receives the EPUB/Markdown/source paths as arguments | the hook's warning on failure; worked example in §Batch conversion above |

### Watch & automate

```bash
pdfs-to-epub --watch out/
```

```
pdfs-to-epub — live progress
  /tmp/cap-r1

  ████████████████████████████████████████
  1 done / 0 pending / 0 failed / 1 total

  0 refreshed — Ctrl-C to exit
```

The positional argument is the **output** dir (not a source folder); a missing
or failed watch exits 2 with a usage error.

```bash
pdfs-to-epub --inbox ~/inbox
```

Drains everything present in one shot (cron-friendly) and exits:

```
   EPUBs saved to:    same folder as source PDF (default)
   Markdowns:         /tmp/cap-in → /tmp/cap-in/output (organized)

## Run summary

| Machine | Sample | Pages | Converted | Failed | EPUB failures | Wall time | Backend | GPU | Backend lib |
|---|---|---|---|---|---|---|---|---|---|
| CUDA laptop | 1 PDF(s) in cap-in | all | 1 | 0 | 0 | 3.1 s | surya | NVIDIA GeForce RTX 5060 Ti | /usr/lib/ggml/libggml-cuda.so |
```

`--inbox-wait 30` observes arrivals for 30 s before draining. Failures are
quarantined to `<inbox>/quarantine` with a fingerprint record; a re-dropped
name converts again only if its content changed.

### Benchmark

```bash
pdfs-to-epub --benchmark samples/ out/     # append history rows — one per completed file + one for the run
pdfs-to-epub --bench-report                # trend report over history.jsonl
```

```
Benchmark report — 14 row(s) across 4 machine(s)

cuda-laptop: 2 run(s)
  latest: 2026-12-28T18:52:00+00:00 | backend surya | source /usr/local/src/pdfs-to-epub/samples | pages 1-2 (2) | wall 18.4 s | converted 1/1 failed 0
  wall: mean 10.5 s | min 2.7 s | max 18.4 s
  throughput: mean 5.3 s/page
```

Missing history exits 2 (`no benchmark history at ... — run with --benchmark
first`). `--benchmark PATH` / `--bench-report PATH` target an explicit JSONL
file. Full guide: [benchmarking.md](benchmarking.md) — §15 works through a
real-world estimate for a large library (5,465 files): time and energy per
machine.

### Environment & maintenance

```bash
pdfs-to-epub --settings /path/to/settings.yml   # redirect the settings file
```

A missing file is an error, not a silent fallback (exit 2):

```
Error: settings: file not found: /tmp/missing.yml
```

Default file: `~/.config/pdfs-to-epub/settings.yml`. Invalid option values
(`--parallel`, `--dpi`, `--lang`, `--pages`, `--settings`, `--lock`) also exit
2 with a specific error.

```bash
pdfs-to-epub --snapshot    # record environment.lock
```

```
Snapshot recorded: /usr/local/src/pdfs-to-epub/environment.lock
```

```bash
pdfs-to-epub --verify      # compare the environment against the lockfile
```

```
Environment matches lockfile.
```

`--verify-restore` prints the restore commands (exit 1 if a run is in
progress). `--lock PATH` redirects the lockfile for the snapshot/verify/
restore tools (default: `<repo root>/environment.lock`).

```bash
pdfs-to-epub --cleanup --cleanup-dry-run   # preview the orphan cleanup
```

```
Would remove 0 orphan file(s) under /usr/local/src/pdfs-to-epub
```

Drop `--cleanup-dry-run` to remove them for real.

```bash
pdfs-to-epub --fix-markdown --dry-run ./books   # preview Markdown repairs
pdfs-to-epub --fix-markdown ./books             # repair in place (.bak backups)
pdfs-to-epub --fix-markdown --plain-markdown ./books  # hand-written tree — emphasis stays raw
pdfs-to-epub --fix-epub --dry-run ./books       # preview EPUB repairs + epubcheck counts
pdfs-to-epub --fix-epub ./books                 # repair in place (.bak backups)
pdfs-to-epub --fix-epub --rebuild ./books       # rebuild from the source Markdown
pdfs-to-epub --fix-epub --no-epubcheck --jobs 8 ./books  # skip the epubcheck wait, 8 at a time
pdfs-to-epub --undo --dry-run ./books           # preview what the undo would restore
pdfs-to-epub --undo ./books                     # restore the backups, undoing the passes
```

The three repair modes are mutually exclusive — passing two of `--fix-markdown`,
`--fix-epub`, and `--undo` in one invocation exits 2; run one mode per invocation.

Ctrl-C stops a repair pass between files — the current file finishes first,
then the pass stops and the summary reports what ran (`cancelled`). The GUI's
Cancel button and the close confirmation do the same thing during a repair pass.

`--fix-markdown [PATH]` repairs OCR-derived Markdown in place — PATH is a
single `.md` file or a folder walked for `*.md` (default: the working
directory). It applies the same repairs the EPUB build runs, backs up each
file with findings first (a clean file gets no backup; `book.md` → `book.bak`;
`--backup=orig` changes the extension, `--no-backup` skips it — an existing
backup is never overwritten), and
prints a per-file repairs table. Every file is also classified after repair
(clean / repaired / partial / needs-reconversion / undecidable — the
word-form rescore against the quality reference): needs-reconversion tells
the quality-flag workflow to re-convert the book, not re-repair it. A
per-file failure records `failed` and the batch continues — one bad file
never kills the run. Exit 0
clean / 1 findings / 2 error. The repairs target OCR output feeding pandoc
— not a general-purpose formatter. A note on hand-written Markdown: the
emphasis escape is deliberate — a feature, not a bug at this time. OCR
markdown carries stray asterisks (footnote markers, index `**` inside
`<b>` tags) that make pandoc open emphasis spans crossing raw
`<i>`/`<sup>`/`<b>` tags — crossed tags are a fatal XML error that fails
every nav fragment into the chapter, so the repair escapes every
unescaped `*`/`_` run. Real emphasis stays raw only when the
legacy-emphasis gate fires: a body with at least 3 balanced `*word*` /
`**word**` pairs and no `<b|i>**…**` index entries keeps its asterisks.
Hand-written files below that threshold (a CMS page with one or two bold
pairs, say) get their `**` escaped — restore the original from the
default `.bak` backup or with `--undo`. `--plain-markdown` (a modifier on
`--fix-markdown` only — without it, exit 2) skips the emphasis-escape
pass entirely: asterisk and underscore runs stay raw, so a hand-written
tree keeps its real emphasis; every other repair still applies.

`--fix-epub [PATH]` repairs built EPUBs in place — PATH is a single `.epub`
file or a folder walked for `*.epub` (default: the working directory). It
unzips each archive, applies the XHTML-level repairs to every content
document (U+FFFE/FFFF strip, `<br>` → `<br />`, malformed `<img>`
normalisation, unclosed block-tag balancing, crossed inline-tag repair —
not the pandoc-specific Markdown-syntax passes), re-zips preserving EPUB
ordering, and runs epubcheck before/after (counts shown per file; an absent
binary records nothing, a failed run is recorded, never fatal).

A repair that raises the ERROR/FATAL count above the pre-repair count is undone
automatically — the file is restored to its pre-repair state and shown as
`restored` (a repair never makes a book worse; an unavailable epubcheck
leaves the repair in place). Every file is also classified after repair
against the epubcheck baseline (clean / repaired / partial /
needs-reconversion / undecidable): needs-reconversion means the residual
did not improve — re-convert the book, not re-repair it.

The in-place path also reconciles the EPUB package structure — container.xml
(repointed or written from the sole `.opf` entry when it dangles or is
missing), the OPF manifest↔spine (dangling itemrefs dropped; unreachable
xhtml manifest items dropped with their itemrefs), and the EPUB3 nav
(entries whose anchor href does not resolve dropped) — HTML named entities
(`&nbsp;` and similar, common in calibre-era EPUBs) are converted to
numeric references before parsing, so those books still reconcile — every
finding an actual repair, a healthy archive comes back byte-identical, and
the pass is idempotent. The `--rebuild` path skips it — pandoc re-derives the
structure from the source Markdown.

A per-file failure records `failed` and the batch continues — one bad file
never kills the run. Backup semantics as `--fix-markdown`. Exit 0 clean / 1 findings (including any residual
epubcheck ERROR/FATAL lines after the repair) / 2 error.

Large corpora have two speed knobs. `--jobs N` runs the per-file EPUB
repairs on a thread pool (default 1 — serial; the epubcheck probes are
subprocess waits, so they run N-way concurrent and the per-file results
are identical either way). `--no-epubcheck` skips every probe the mode
triggers — the before/after counts record as None (exactly as when the
binary is absent), triage is undecidable, the worse-than-before guard
stays silent, and under `--rebuild` the build-time check is suppressed
too, so a repair pays only the pandoc build. `--no-epubcheck` is a
modifier on `--fix-epub` only — without it, exit 2. `--fix-markdown` has
no probes and stays serial under any `--jobs`.

`--undo [PATH]` undoes completed repair passes — PATH is a folder walked
for backups (default: the working directory). Every backup of the chosen
extension (`--backup` selects it) is copied back onto its original — the
original is located by sniffing the backup's bytes (a zip-magic backup
restores its `.epub` sibling, anything else its `.md` sibling) — and the
backup is then removed, so the tree returns to its pre-pass state. Because
a backup is written only for a repaired file and the true original wins,
this undoes every completed pass exactly; the limitation is that backups
carry no pass identity, so a per-pass partial undo is impossible.
`--dry-run` reports what would restore without touching. Exit 0 clean /
1 failed restores / 2 error.

Both repair modes also feed the reprocessing queue: every
needs-reconversion verdict appends one record (reason `repair-triage`) to
`.reprocess.jsonl` beside the repair root — the queue `--lm-correct` and
`--reconvert` consume, so the quality-flag workflow acts on the verdict
automatically instead of a script reading the JSON. A dry run reports the
verdicts but never queues. Repair-triage records are keyed by the repaired
file (the Markdown or EPUB path the mode saw); the correction pass resolves
the book's Markdown and its rebuild target by the layout convention,
best-effort — an undecidable target is recorded, never fatal.

`--rebuild` (with `--fix-epub`) changes the per-file path: instead of
patching the archive in place, each EPUB whose source `<stem>.md` exists
beside it (the output-layout placement — run `--fix-markdown` on the tree
first) is re-derived through the pandoc build path (`make_epub`, forced —
the freshness skip is bypassed), producing a structurally clean book. The
cached `cover-<stem>.png` beside the Markdown (the pipeline's cover
convention) is embedded when present; otherwise the original EPUB's own
cover is extracted from its OPF and kept — the book is built cover-less
only when the archive carries no cover. A build that fails, or whose epubcheck count regresses above
the pre-repair count, restores the original (`rebuild-failed` /
`restored`) — a rebuild never leaves the book worse. EPUBs with no source
Markdown fall back to the in-place patching path and are reported in the
summary (`no source` count). The fleet workflow: `--fix-markdown` the
tree, then `--fix-epub --rebuild` it.

## OCR backends

`ocr_backend` (settings.yml, or the GUI dropdown) picks the engine:

| Backend | Needs | Notes |
|---------|-------|-------|
| `surya` (default) | `pdfs-to-epub` [conda](https://docs.conda.io) env + `llama-server` | AMD [ROCm](https://rocm.docs.amd.com) / NVIDIA; best quality; conda env auto-activated by CLI |

Adding another engine later: write a `SuryaBackend`-style class in a `<name>_backend.py` module and register it via `register_backend` in `pdfs_to_epub/ocr.py` — settings validation is automatic (`_parse_backend` checks `available_backends()`); pipeline/CLI/GUI code stays unchanged.

### Conda env

Prefer one env over a `.venv`? A single `pdfs-to-epub` conda env with surya-ocr works for every backend: [conda-env-setup.md](conda-env-setup.md). Both launchers (`launch-gui.sh`, `pdfs-to-epub.sh`) resolve this env by scanning the usual conda bases and create + populate it when missing. A working repo `.venv` is only a `launch-gui.sh` last resort; the legacy `surya`-env fallback exists only in the Windows launcher.

## Desktop GUI

```bash
./launch-gui.sh
```

Equivalent: `./pdfs-to-epub.sh --gui` — the CLI shim delegates to `launch-gui.sh`
(same flags, same behaviour, same exit codes).

**Passing CLI flags to the GUI.** `./pdfs-to-epub.sh --gui --dpi 300 --window
default` also works. The launcher merges the mappable CLI flags into
`settings.yml` before the GUI launches (the GUI ignores argv, so settings.yml
is the only channel that reaches it):

- **Merged flags:** `--dpi`, `--parallel`, `--jobs` (roadmap 118 — maps onto
  the `jobs` settings key), `--ocr-backend`/`--backend`,
  `--lang`, `--calibre`, `--strict-epub`, `--window`, `--on-complete`, the cap flags
  `--max-hours`, `--min-pages`, `--max-pages`, `--max-size` (roadmap 96 —
  they map onto their settings keys), and an output-directory positional.
- **The write is persistent:** the values also apply to later plain GUI
  launches.
- **CLI-only flags warn once and are ignored:** `--pages`,
  `--force-ocr`, `--fresh`, `--files-from`, `--inbox`, `--inbox-wait`, `--reconvert`, `--reconvert-reason`, `--retries`, `--consensus`, `--layout`, `--lm-correct`,
  `--benchmark`,
  `--bench-report`, `--order`, `--corpus-verify`, `--pattern-review`, `--pattern-apply`, `--fix-markdown`, `--fix-epub`, `--rebuild`, `--undo`, `--backup`, `--no-backup`, `--no-epubcheck`, `--plain-markdown`,
  `--copy-back`, `--copy-back-layout`, `--copy-back-library`, `--copy-back-map`, `--copy-back-marker`, `--copy-back-matcher`, `--copy-back-output`, `--copy-back-resolver`, `--copy-back-source`, `--copy-back-stage`, `--copy-back-staging`,
  `--json`, `--verbose`, `--version`,
  `--dry-run`, `--setup`, `--info`, `--list-backends`, `--watch`, `--check`,
  `--cleanup`, `--cleanup-dry-run`, `--snapshot`, `--verify`,
  `--verify-restore`, `--lock`, `--gui`, `--epub-inline`.

Schema detail: [docs/user/settings.md](settings.md) §CLI-args → GUI bridge.

1. Drag & drop PDFs/folders onto the drop zone (or 📄 Add PDFs… / 📁 Add Folder…).
   Queue entries show the file name and size — hover an entry for its full path;
   entries whose page count is already known append " · N pp". **Remove** and
   **🗑 Clear List** ask for confirmation before acting when the list is
   non-empty (the queue persists across restarts, so a lost window does not
   lose the working set, but an in-session clear is not undoable).
2. Press **Convert** — or **Ctrl+Return** — toggles ▶ Convert / Processing… /
   ▶ Resume. While a run is in flight, hovering the **Convert** button reveals
   "Pause" under the pointer; clicking it pauses dispatch between files —
   books already in flight finish first (with the default serial jobs, the
   current file finishes first). **Cancel** — red while a run is in flight, or
   press **Escape** — stops dispatching new books (the in-flight ones finish
   and their results are still recorded) and kills any outstanding EPUB jobs
   immediately.
   Clicking it flips the button to a yellow "Stopping…" state until the
   in-flight books finish, and the status bar explains the wait.
   Closing the window mid-run asks before cancelling the conversion —
   declining keeps the window and the run alive.
   If the page band or file-size cap filters out every queued PDF, the run
   ends immediately and the status bar names the reason (e.g. "Done — 0 of 6
   PDF(s) matched — page-count band (>= 2000000 and <= 3000000 pages)")
   instead of bare zero counts.
3. Watch the overall bar + ETA and the per-file bar. Before a run, the ETA
   label shows an estimate for the queued files (from this machine's benchmark
   history, or hardware-tier defaults — best-effort, never blocks Convert;
   hover the label to see where its estimate comes from);
   during the run it switches to the rolling average of the last 5 files —
   or, when more than one book converts at once, to the aggregate rate of
   completed books (books finish in bursts, so per-file wall times would
   over-estimate the tail; the count advances as each book completes, so
   the ETA updates throughout the run — and with more than one book at once
   the overall bar advances with the same live count, instead of sitting at
   0 until the end). The
   list auto-scrolls to the file being converted. The
   Failed listing shows each failure with its reason;
   **⚠️ Re-queue Failed** returns the selected (or all) failed files to the queue.

**Open Output.** The **Open Output** button opens the run's output folder in
the file manager; it is enabled once an output folder exists — after a run it
points at that run's folder, before a run at the configured output directory.

**Window size and position** are remembered: the window reopens where you left
it (stored as UI state, not in `settings.yml`).

**Help.** The **?** button at the far right of the header opens the Help
dialog — app name + version, a link to the project page, the MIT license, the
author, and a short usage summary.

**Dry run checkbox** (next to Convert) — tick it before pressing Convert to
run a plan-only pass: the log shows what would happen per file (`[DRY-RUN]
would run … OCR` / `would inject PDF metadata` / `would generate EPUB`, or
`would skip` / `would rebuild EPUB only` for already-converted files) and
nothing is converted — no Markdown, no EPUBs, no progress writes, no
benchmark row. Transient state: the box starts unticked on every launch (it
is not a settings.yml key). The CLI equivalent is `--dry-run`.

**LM post-correction checkbox** (next to Dry run) — tick it before pressing
Convert to run the quality-gated LM post-correction stage after the EPUB
stage: books flagged in the reprocessing queue are repaired by a small local
LM (item 48), self-verified, and rebuilt to EPUB when verification passes;
rebuilt EPUBs are pushed back into the Calibre library when the `calibre`
setting is on (item 61). The `mlx-lm` backend is optional — absent means the
log warns and the queue stays untouched (never a failure). Transient state:
the box starts unticked on every launch (it is not a settings.yml key). The
CLI equivalent is `--lm-correct`.

**🔧 Repair** (roadmap 84 — the GUI surface for the CLI repair modes) — press
the **🔧 Repair…** button to open the repair options dialog and run the same
repair runners the CLI exposes, over your own tree (the dialog is transient
per run — no settings.yml key):

- **Repair path** — a folder walked for the mode's files, or a single file
  typed into the field (Browse picks a folder). With PDFs queued the field
  prefills with the run's output folder — the repair target is usually the
  conversion output. An empty or nonexistent path warns and starts nothing.
- **Mode** — Markdown repair, EPUB repair, or Undo repairs (the CLI's
  `--fix-markdown` / `--fix-epub` / `--undo`): repairs apply in place
  through the same engines, with the per-file repairs table, triage
  verdicts, and the reprocessing queue identical to the CLI run; Undo
  restores a completed pass's backups onto their originals and removes
  them (the tree returns to its pre-pass state — the undo carries the
  backup-extension and dry-run options only).
- **Markdown repair modifier** (disabled under the EPUB and Undo modes —
  the CLI applies it with `--fix-markdown` only) — *Plain Markdown
  repair* (the CLI's `--plain-markdown`, default off) treats the tree as
  hand-written: the emphasis-escape pass is skipped, so asterisk and
  underscore runs stay raw instead of being escaped — real `**bold**`
  emphasis survives the repair.
- **EPUB-mode modifiers** (disabled under the Markdown and Undo modes,
  where the CLI ignores them) — *Rebuild from source Markdown* (the CLI's `--rebuild`),
  *Skip epubcheck probes* (the CLI's `--no-epubcheck` — faster, but no
  before/after counts and no worse-than-before guard), and *Parallel
  workers* (the CLI's `--jobs` — EPUB repair only; Markdown repair stays
  serial).
- **Backup** — write a backup before repairing each file (default on,
  extension field defaults to `.bak`; an existing backup always wins), or
  turn the checkbox off for no backups (the CLI's `--backup` /
  `--no-backup`).
- **Dry run** — compute the repairs and write nothing (the CLI's
  `--dry-run`): the table shows would-change/clean per file.

The pass runs off the window thread (the log console opens with the table);
Convert and Repair stay disabled until it finishes, and the status bar
carries the verdict (file count, findings vs clean, and any queued
needs-reconversion records). Progress bars track the pass — the current-file
label and the overall bar advance as each file starts (the overall total is
set when the pass begins). The Cancel button works during a repair pass —
the pass stops between files (the current file finishes first) and the status
bar reports what ran; closing the window mid-pass offers cancel-then-close.
Launch-time repair flags still warn-and-ignore
through the GUI bridge — the surface is in-window, not an argv channel.

**Inbox watcher pane** — press the **📥 Inbox** header button to open the
watched-folder pane (the GUI surface of the CLI's `--inbox` mode; drain-aligned,
no resident process):

1. **📂 Choose…** picks the inbox folder; the pane scans it and the queue mirrors
   what the folder holds (the `quarantine/` subfolder is excluded, partial files
   are skipped until stable, unchanged re-drops are skipped — the same policies
   as the CLI `--inbox` mode). The status line reports ready/skipped counts.
2. **🔄 Refresh** re-checks the folder — new arrivals are picked up; each scan is a
   one-shot snapshot (cron-style delivery tools like `rclone sync` into the
   folder between scans).
3. **Auto-scan** (opt-in checkbox) arms a timer that re-runs the same scan every
   10 seconds while it is checked, the pane is open, and an inbox folder is set —
   the pane then reflects arrivals without a manual click. Scans pause while a
   conversion or repair is in flight; partial files are skipped until stable, then
   picked up by the next scan. The checkbox is session-only state.
4. **Convert** drains the inbox in one shot — the existing conversion path, no
   new machinery.
5. After a run with failures, **🦠 Quarantine Failed** moves the failed files to
   `<inbox>/quarantine` (fingerprint recorded; a re-dropped name converts again
   only if its content changed) and **🔁 Retry Failed** re-queues them and starts
   the drain immediately. Selection semantics match Re-queue Failed: selected
   files, or all when nothing is selected. In the GUI quarantine is your
   decision; the CLI `--inbox` mode quarantines automatically after the run.

**settings.yml editor** — press the **✎ Config** header button to open the
`settings.yml` editor pane (hidden by default); it uses the monospace font so
keys stay column-aligned. Edit the file directly,
**💾 Save** validates the YAML and reloads it into the running settings (the next
conversion uses the new values), **🔄 Reload** discards unsaved edits and re-reads
the file.

Settings dialog — each row and its default:

- run-during-hours toggle + Start/Stop hours;
- parallel workers;
- parallel books (default 1 = serial — the GUI counterpart of `--jobs`,
  roadmap 118: how many books the queue converts concurrently; inert during
  a repair run — repair mode keeps its own knob, the Repair dialog's
  Parallel workers, and the control disables with a tooltip saying so,
  roadmap 139);
- DPI;
- OCR backend (surya);
- output folder;
- save logs (+Log file row);
- keep intermediary Markdown (default on);
- preserve folder structure (default on — the source's relative subfolders are
  mirrored under the output root; set off for a flat `<output>/<stem>/<stem>.md`
  layout);
- benchmark history row (default off — a completed run appends one `benchlog`
  run row; the CLI's `--benchmark` flag additionally records per-file rows
  during the run — roadmap 63);
- add EPUBs to the Calibre library (default off — finished EPUBs are pushed
  into the library at completion, fire-and-forget; the GUI counterpart of
  `--calibre` — roadmap 109);
- strict EPUB output (default off — build to strict conformance; the GUI
  counterpart of `--strict-epub` — roadmap 109);
- wall-time cap per book (default 3 h, `0` disables — roadmap 96, the GUI
  counterpart of `--max-hours`);
- page band (min/max pages, `0` = off — roadmap 96, the GUI counterparts of
  `--min-pages`/`--max-pages`);
- file-size skip (off / auto / fixed MB — roadmap 96, the GUI counterpart of
  `--max-size`);
- language (default `en`);
- on-complete script (empty = disabled — a user script run after each EPUB
  build completes, warn-only on failure);
- sans/mono fonts, dark/light theme.

A **🔄 Defaults** button (left of the OK/Cancel row) refills every field with the
default settings — the CLI's no-file defaults, with machine-derived values for
parallel workers and DPI. It only refills the form; press **OK** to apply
(**Cancel** still discards).

Settings persist to `settings.yml`.

Note on the `lang` key (BCP-47, e.g. "fr"): it feeds the EPUB front-matter
language tag only — the **surya** backend does not use it for OCR (no language
flag; OCR language is auto-detected by the backend, 90+ languages). For books
in a Calibre library the curated `metadata.opf` `dc:language` outranks the
default ("en"); an explicitly set `lang` still wins. Detail:
[docs/dev/design.md](../dev/design.md) §Metadata injection.

## Help & troubleshooting

Symptom-driven troubleshooting — installation, conversion & OCR, runs and
resume, EPUB & output, performance — plus a short FAQ:
[troubleshooting.md](troubleshooting.md). The most common fixes:

- **"surya_ocr not found"** → activate the conda env or install `surya-ocr`;
  the CLI activates it automatically when it can find it.
- **"GPU … detected but not enabled"** → the ggml backend lib is missing;
  inference falls back to CPU (warn, never blocks). `--info` shows the table.
- **No EPUB produced** → check [pandoc](https://pandoc.org); transient pandoc failures are retried up to 3 attempts inside the build, and a failed EPUB job is re-queued once with a 10 s backoff.
- **Calibre enabled but EPUBs don't push** → the CLI and the GUI now warn at
  startup when calibredb is missing or the library folder is absent (roadmap
  110); the conversion still runs, and each push warns again at completion.
- **A settings key seems ignored** → the CLI warns at startup naming the
  unrecognized keys (roadmap 114); fix the typo or remove the key — unknown
  keys are dropped on load and erased on the next save.
- **Crashed mid-run** → re-run the same command; `.progress.json` resumes.
  For a forced clean restart — redo every book from scratch, ignoring all
  done-marks — pass `--fresh` (alias `--no-resume`): done marks are bypassed,
  every discovered book reconverts, and deliverables overwrite in place.

## Logs

The GUI can save a timestamped log file per run — by default
`<first-pdf-folder>/pdfs-to-epub-<YYYY-MM-DD-HHMMSS>.log` (the folder of the
first queued PDF); a custom log path gets the timestamp inserted before its
extension. On demand, the GUI console has two export surfaces: the 💾 Save Log
button writes the console's current contents to a file you choose (the save
dialog suggests a timestamped name so saves don't clobber each other), and
right-clicking the console offers Copy all, putting the whole log on the
clipboard in one click. Both work whether or not the automatic per-run log
file is enabled. The CLI prints progress/warnings to stderr (stdout stays
clean for `jq` with `--json`).
