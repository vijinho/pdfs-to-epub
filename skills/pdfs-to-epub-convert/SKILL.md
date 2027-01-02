---
name: pdfs-to-epub-convert
description: Convert PDF books to EPUBs with the pdfs-to-epub CLI — surya OCR, quality gates, resume, background EPUB builds. Use when the user asks to convert PDFs or a book library to EPUBs, launch or resume a conversion run, set a processing window or parallelism, or check conversion progress, output location, or quality.
license: MIT
---

# Convert PDF books to EPUBs

pdfs-to-epub turns a folder of PDFs into EPUB3 books plus metadata-carrying
Markdown: scanned pages are OCR'd by the surya 2.5 vision model, born-digital
text layers are verified and reused, quality gates score every book, and
finished EPUBs are built in the background. Accuracy outranks speed — the
standing design principle (docs/dev/design.md §Overview).

## When to use this skill

- The user wants a folder of PDFs (or a whole library) converted to EPUBs.
- A conversion run needs launching, resuming, or stopping.
- The user asks about progress, output location, quality flags, or the
  processing window.

## Convert a folder

```bash
pdfs-to-epub <source_dir> <output_dir>   # explicit output folder
pdfs-to-epub <source_dir>                # default: deliverables beside the sources
```

- The console script `pdfs-to-epub` runs the CLI; `bash pdfs-to-epub.sh` is
  the thin conda-activation shim; `pdfs-to-epub.sh --gui` opens the GUI
  (the console script itself has no `--gui` — the shim dispatches it before
  the env scan; serial by design, the CLI parallelises with `--jobs N`,
  default 1 = serial).
- Output placement: with an explicit output folder the EPUB lands beside
  the Markdown inside it; by default the EPUB is placed beside the source
  PDF (`paths.epub_path_for` is the single owner).
- Processing window: `--window` pauses outside the configured hours; a
  paused run exits at once, a draining run finishes the in-flight book
  first (B83). Stop cleanly with `kill -INT`.
- Band and order: `--pages`, `--min-pages`/`--max-pages`, `--order
  {alpha,size,pages}`, and `--files-from` select which books run.
- Settings precedence: CLI option > env var > settings.yml >
  auto-detection (docs/user/settings.md is the canonical schema).
- Run shape: two phases — OCR dispatches go first, EPUB jobs launch after
  all OCR dispatches complete (the drain). Zero EPUBs mid-run is expected;
  a multi-day band delivers its EPUBs in one batch at its end (mechanism:
  docs/dev/design.md §CLI-specific design — "Two-phase execution"). For
  incremental delivery during a long run, run the EPUB prebuild companion
  loop alongside it (canonical: large-library-guide §7).

## Resume and progress

- Resume is automatic: `.progress.json` carries done marks; finished books
  are skipped on relaunch; a book killed mid-attempt continues from its
  furthest completed page (mid-book checkpoints) or restarts the attempt.
- Long runs emit `[HEARTBEAT]` lines every 10 minutes (converted / in
  flight / queued / EPUBs built / failures / ETA); books whose OCR plan
  exceeds 25 pages also emit an in-flight line at each OCR chunk boundary.
  Judge health from processes + the progress file + the log, never from
  log silence alone.

## Quality

- Every book is scored; weak books flag into the reprocessing queue
  (`.reprocess.jsonl`) and can be re-OCR'd (`--force-ocr`) or repaired
  (see the pdfs-to-epub-repair skill).
- `--dry-run` prints the plan without touching anything; `--json` emits a
  machine-readable run summary.

## Canonical detail

- CLI flags, defaults, usage examples: README.md §Usage.
- Pipeline internals (stages, thresholds, timeouts, retries, failure
  modes, output layout): docs/dev/design.md.
- Settings schema: docs/user/settings.md. End-user guidance: docs/user/user-guide.md.
- Multi-machine runs: docs/user/fleet-management.md and the
  pdfs-to-epub-fleet skill.