# ROADMAP — possible future improvements

Ideas for improving the project further, ordered roughly by impact. None of these are committed or promised; they are suggestions to evaluate.

Each section has an alphabetical abbreviation, and each suggestion within that section is numbered in order with a checkbox — tick the box when the change is actually made, then remove the item (the done history lives in CHANGES.md). The improvements would be referred to as A1 and B2 for example.

[toc]

## A. Correctness & reliability (from 2026-12-24 code review)

- [ ] 1. (3/10) Single source of truth for output layout — make the CLI skip-check, `unconverted` filter, `_make_ctx`, and the GUI's `_md_path_for`/`_epub_path_for` all derive from `md_path_for`/`epub_path_for` (fixes B1/B2/B10, B20).
- [ ] 2. (2/10) Fix `process_batch` chunk math — `math.ceil(len/workers)` per_worker or process sequentially; never drop PDFs (B5).
- [ ] 3. (2/10) Route CLI auto-defaults through `hardware.auto_parallel()` / `auto_batch_size()` (fixes B8; `pipeline.py` currently uses `vram_mb // 2` / `// 32`, and `cli.py` main() overrides with 4/64).
- [ ] 4. (2/10) Preserve CreationDate/ModDate end-to-end — keep those keys in `extract_pdf_meta`, and have `inject_metadata`/`front_matter_for` reuse `parse_pdf_date` (B3, B9).
- [ ] 5. (2/10) Use `marker_single_path()` everywhere — `run_marker_single` and CLI entry both resolve the conda-env path, not `shutil.which` alone (B4).
- [ ] 6. (4/10) Atomic, locked progress/status writes — single locked+rename write in `progress.py` (load-modify-save twice across PDF+failures is racy).
- [ ] 7. (5/10) Cancel-aware OCR/metadata stages — thread a token through `run_single_pdf`/`run_full_pipeline` so Cancel aborts mid-file, not just between files (B15).
- [ ] 8. (3/10) Persist finished EPUB outcome before status `done` — GUI ties `done` to the EPUB job's exit code, not to launch (B6); `finished.emit` short-circuits `_wait_for_epub_jobs` when cancelled (B7).
- [ ] 9. (3/10) Env-var int parsing + conda probes with timeouts — guard `int(...)` on SURYA_INFERENCE_PARALLEL/DETECTOR_BATCH_SIZE; 30–60s timeout on every conda `check_output` (B11, B12).
- [ ] 10. (3/10) Unified launchers — .sh/.command/.bat all activate markerpdf and exec the env python; .bat uses `%~dp0` (B22).
- [ ] 11. (2/10) `--verify-restore` passes `--settings` (B17); fix wrong `processing` count log (B16).
- [ ] 12. (4/10) Deterministic pandoc retry — retry only transient failures; dedupe/skip empty stderr lines; make retry messages single-copy (B18).
- [ ] 13. (3/10) Keep_markdown semantics on cancel/skip — cleanup still runs for files actually created (B19).
- [ ] 14. (2/10) Shared md/epub stem+subfolder helper for CLI and GUI flat/preserved modes (B20, B16) — one helper, two call sites.

## F. Out of scope (by design)

- [ ] 1. (8/10) Non-PDF inputs (e.g. DOCX, images) — keep out of scope (no action) — the pipeline is PDF-only.
- [ ] 2. (8/10) Non-EPUB3 output formats — keep out of scope (no action) — EPUB3 is the only deliverable.
