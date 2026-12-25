# ROADMAP — possible future improvements

Work items with no confirmed defect — improvements and optimizations, ordered roughly by impact. None of these are committed or promised; they are suggestions to evaluate.

Each section has an alphabetical abbreviation, and each item within that section is numbered in order with a checkbox and difficulty tag `(R/10)` — `- [ ] 3. (5/10) <title> — <detail>. Decision (YYYY-MM-DD): <chosen fix>.`
Workflow: propose options with a rank, ask the user, record the Decision line. Lifecycle: when a fix lands, tick the box and remove the item in the same commit — the done history lives in `CHANGES.md`.

Separation from `BUGS.md`: ROADMAP.md = improvements with no confirmed defect (theme sections). BUGS.md = confirmed defects (severity sections, B-numbers). A roadmap item that fixes an existing bug cross-references the B-number and never re-lists the defect. If an item here is really a confirmed defect, it belongs in `BUGS.md`.

[toc]

## A. Correctness & reliability (from 2026-12-24 code review)

- [ ] 1. (3/10) Single source of truth for output layout — make the CLI skip-check, `unconverted` filter, `_make_ctx`, and the GUI's `_md_path_for`/`_epub_path_for` all derive from `md_path_for`/`epub_path_for` (fixes B1/B2/B10, B20). Decision (2026-12-25): pipeline.py + stage chain + GUI all call md_path_for/epub_path_for; delete duplicate local layout logic.
- [ ] 2. (2/10) Fix `process_batch` chunk math — `math.ceil(len/workers)` per_worker or process sequentially; never drop PDFs (B5). Decision (2026-12-25): math.ceil per_worker + bounds-check per chunk.
- [ ] 3. (3/10) Route CLI auto-defaults through `hardware.auto_parallel()` / `auto_batch_size()` (fixes B8; `pipeline.py` currently uses `vram_mb // 2` / `// 32`, and `cli.py` main() overrides with 4/64). Decision (2026-12-25): pipeline.py + cli.py main use hardware helpers; defaults 0=auto.
- [ ] 4. (3/10) Preserve CreationDate/ModDate end-to-end — keep those keys in `extract_pdf_meta`, and have `inject_metadata`/`front_matter_for` reuse `parse_pdf_date` (B3, B9). Decision (2026-12-25): extract_pdf_meta keeps all keys; front_matter_for/inject_metadata filter + reuse parse_pdf_date.
- [ ] 5. (2/10) Use `marker_single_path()` everywhere — `run_marker_single` and CLI entry both resolve the conda-env path, not `shutil.which` alone (B4). Decision (2026-12-25): marker_single_path() everywhere (run_marker_single + CLI entry).
- [ ] 6. (4/10) Atomic, locked progress/status writes — single locked+rename write in `progress.py` (load-modify-save twice across PDF+failures is racy). Decision (2026-12-25): single locked+rename write in progress.py — load-modify-save once.
- [ ] 7. (1/10) Cancel takes effect between files — document the gap: cancel/pause only takes effect between files; Cancel never aborts mid-file OCR (B15). Decision (2026-12-25): document the gap (rank 1); retire token-threading.
- [ ] 8. (3/10) Persist finished EPUB outcome before status `done` — GUI ties `done` to the EPUB job's exit code, not to launch (B6); `finished.emit` short-circuits `_wait_for_epub_jobs` when cancelled (B7). Decision (2026-12-25): set done after `_wait_for_epub_jobs()` returns (rc-aware); kill outstanding EPUB jobs on cancel.
- [ ] 9. (2/10) Env-var int parsing + conda probes with timeouts — guard `int(...)` on SURYA_INFERENCE_PARALLEL/DETECTOR_BATCH_SIZE; 30–60s timeout on every conda `check_output` (B11, B12). Decision (2026-12-25): try/except int() warn-and-default + timeout=30-60 on every conda check_output.
- [ ] 10. (3/10) Unified launchers — .sh/.command/.bat all activate markerpdf and exec the env python; .bat uses `%~dp0` (B22). Decision (2026-12-25): all three launchers activate env + exec env python; .bat uses %~dp0.
- [ ] 11. (1/10) `--verify-restore` passes `--settings` (B17); fix wrong `processing` count log (B16). Decision (2026-12-25): pass args.settings into load_settings() in --verify-restore; log unconverted count.
- [ ] 12. (4/10) Deterministic pandoc retry — retry only transient failures; dedupe/skip empty stderr lines; make retry messages single-copy (B18). Decision (2026-12-25): classify retryable vs deterministic; retry only transient; dedupe stderr; skip empties.
- [ ] 13. (3/10) Keep_markdown semantics on cancel/skip — cleanup still runs for files actually created (B19). Decision (2026-12-25): track created-markdowns list through cancel; delete those only.

## F. Out of scope (by design)

- [ ] 1. (8/10) Non-PDF inputs (e.g. DOCX, images) — keep out of scope (no action) — the pipeline is PDF-only. Decision (2026-12-25): no action (by design).
- [ ] 2. (8/10) Non-EPUB3 output formats — keep out of scope (no action) — EPUB3 is the only deliverable. Decision (2026-12-25): no action (by design).
