# Re-implementation guide — pdfs-to-epub

[toc]

If you are rebuilding this project in another language, this is the contract.
Split out of [design.md](design.md) on 2026-12-29 (docs refactor): design.md
keeps the design and the guarded settings key list; this file holds the
rebuild contract. Design rationale and the full pipeline description live in
design.md; the settings schema lives in [../user/settings.md](../user/settings.md).

**Pipeline contract (per PDF):**
1. Scan source folder recursively for `*.pdf` (case-insensitive, sorted, skip symlinked directories).
2. For each PDF: compute `base` (filename stem), `rel` (source-relative parent subfolder), `md_file = <output>/<rel>/<base>/<base>.md`, `epub_file` = next to source PDF (default) or `<output>/<rel>/<base>/<base>.epub` (explicit output folder). Full examples: [Output layout](design.md#output-layout).
3. If non-empty [Markdown](https://daringfireball.net/projects/markdown/) already exists: skip OCR. CLI still builds the EPUB in the background; the GUI skips the file entirely.
4. Otherwise run the OCR backend (external tool) → Markdown appears in output folder.
5. If Markdown appeared: inject metadata (YAML front matter) and launch a background EPUB job ([pandoc](https://pandoc.org)).
6. Record status in `.progress.json` (`pending` / `done` / `failed` + reasons map + `timestamps` section: `created_at` on first pending, `finished_at` on done/failed, cleared on re-pending). Stale-but-done detection: a `done` status without `finished_at` is treated as untracked (no `stat` calls needed).

**Facade contract (`run_full_pipeline`):** returns `{success, md_file, epub_file, metadata_error?, epub_error?}`. `success` is False when EPUB generation fails (surfaced as `epub_error`); metadata injection failure is tolerated and surfaces as `metadata_error` only. CLI path unaffected (background jobs tracked separately).

**Settings precedence (highest first):** CLI flag > environment variable > `settings.yml` > hardware auto-detection. Schema: [../user/settings.md](../user/settings.md); the full key list is in [design.md](design.md) §Re-implementation guide.

**Files the pipeline owns:**
- `<output>/.progress.json` — per-PDF status, keyed by absolute PDF path; v2 adds a `timestamps` map (`{key: {created_at, finished_at}}`) beside `pdfs`/`failures`.
- `<output>/.progress.lock` — flock guarding progress-file writes.
- `<output>/<rel>/<base>/<base>.md` — Markdown + front matter (deleted at end of run when `keep_markdown: false`).
- `<base>.epub` — the deliverable.
- `cover-<stem>.png` — rendered cover next to the Markdown (see [Per-PDF processing](design.md#per-pdf-processing)); embedded via pandoc `cover-image` metadata.
- `quality.json` — per-block confidence report next to the Markdown (see [Per-PDF processing](design.md#per-pdf-processing)).
- `settings.yml` — `~/.config/pdfs-to-epub/settings.yml` (repo checkout = dev fallback).

**External tool contracts:**
- OCR (`surya_ocr`): `surya_ocr <pdf> --output_dir <output>` (plus `SURYA_INFERENCE_PARALLEL`, `IMAGE_DPI_HIGHRES` envs; `--keep_server` when the [conda](https://docs.conda.io) server should stay alive). Produces `<output>/<base>/<base>.md` + results.json. Bounded by a 1 h timeout.
- `pandoc`: Markdown → [EPUB3](https://www.w3.org/publishing/epub3/) with toc (depth 2), one chapter per top-level heading (after `toc.py` chapterization — see [Per-PDF processing](design.md#per-pdf-processing)). Bounded retries: 3 attempts, backoff 5 s → 10 s → 20 s on transient failure only.
- `[epubcheck](https://github.com/w3c/epubcheck)` (optional): log findings as warnings; only `--strict-epub` turns ERROR/FATAL into a failure.
- `calibredb` (optional, final stage): `calibredb add <epub>` pushes the finished EPUB into a [Calibre](https://calibre-ebook.com) library; fire-and-forget (see [Per-PDF processing](design.md#per-pdf-processing)).

**Exit codes:** 0 = success (including tolerated failures); 2 = usage error / unknown option; 1 = unexpected errors.

**CLI options:** the full flag set and defaults are documented in README.md §Usage (canonical reference). Environment variables owned by the conversion path: `SURYA_INFERENCE_PARALLEL` (`--parallel`), `IMAGE_DPI_HIGHRES` (`--dpi`).