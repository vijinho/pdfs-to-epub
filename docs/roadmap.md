# ROADMAP — possible future improvements

Work items with no confirmed defect — improvements and optimizations, ordered roughly by impact. None of these are committed or promised; they are suggestions to evaluate.

Each section has an alphabetical abbreviation, and each item within that section is numbered in order with a checkbox and difficulty tag `(N/10)` — `- [ ] 3. (5/10) <title> — <detail>. Decision (YYYY-MM-DD): <chosen fix>.`.
Workflow: propose options with a rank, ask the user, record the Decision line. Lifecycle: tick the box (`- [x]`) when a fix lands and keep the item in the file as the done history — the matching `feat:`/`fix:` line goes in `CHANGELOG.md` at commit time.

Separation from `BUGS.md`: roadmap.md = improvements with no confirmed defect (theme sections). BUGS.md = confirmed defects (severity sections, B-numbers). A roadmap item that fixes an existing bug cross-references the B-number and never re-lists the defect. If an item here is really a confirmed defect, it belongs in `BUGS.md`.

[toc]

## A. Out of scope (by design)

- Non-PDF inputs (e.g. DOCX, images) — the pipeline is PDF-only. Decision (2026-12-25): no action (by design).
- Non-EPUB3 output formats — EPUB3 is the only deliverable. Decision (2026-12-25): no action (by design).

## B. Improvements — all items implemented (2026-12-26)

- 1. BBox-scale fallback: verified — surya always emits `image_bbox`; the wrong-units fallback (`dpi/96.0`) is removed. Missing `image_bbox` now logs a warning and skips block-image render for that page.
- 2. `_first_heading`: regex anchored — orphaned/markup-leading lines (e.g. hoisted `<span id="page-N-M">`) are skipped, real headings only.
- 3. `toc.py` chapterize: position dict replaces O(n^2) `order.index`.
- 4. CLI window strings: print exclusive-end semantics (00:00–07:00).
- 5. Skip sanity check: skip requires non-empty `.md` + non-empty EPUB; corrupt `.progress.json` treated as untracked with a warning (CLI + GUI).
- 6. easyocr backend: `easyocr_worker.py` wired behind the registry (`ocr_backend: easyocr`); surya remains default. Unavailable without the optional dep — is_available() False, run() returns None.
- 7. Background EPUB retry queue: failed jobs requeued with exponential backoff (10s/20s/40s, max 3 attempts) in the CLI.
- 8. GUI deliverable fallback: skip requires non-empty md + non-empty epub; corrupt `.progress.json` treated as untracked (GUI).
- 9. Covers namespaced per-stem: `cover-<stem>.png`.
- 10. Settings.yaml editor pane in the GUI (✎ YAML button, collapsible pane, Save/Reload).

Done history lives in CHANGELOG.md. Section B intentionally empty of pending items.

## C. Future work / ideas

- [x] 1. (4/10) Per-PDF language tag — surya OCR doesn't honor it; easyocr does. Surface a clear note in docs/UI when `ocr_backend: surya` is chosen with a non-English `lang`. Decision (2026-12-26): implement — note added to docs/user-guide.md + design.md; GUI logs a warning at conversion start when surya + non-English lang.
- [x] 2. (5/10) `results.json`/`quality.json` sidecar cleanup. Decision (2026-12-26): implement — deleted alongside the .md in `delete_intermediate_markdown`.
- [x] 3. (6/10) GUI: per-file EPUB outcome (✓/✗) live in the file list. Decision (2026-12-26): implement — `epub_outcome` signal colors the queue item green/red after each EPUB build.
- [x] 4. (3/10) surya `image_bbox` warning: single warning per run instead of per-page spam. Decision (2026-12-26): implement — `_bbox_warned` set reset per run; first missing-bbox page logs once.
- [x] 5. (5/10) GUI: Re-queue/Add/Clear disabled during a run. Decision (2026-12-26): implement — disabled in `_start_conversion`, re-enabled in `_on_finished`; `_refresh_failed_ui` stays conservative while running.
- [x] 6. (4/10) CLI `--json`: per-file EPUB outcome (built/skipped/failed). Decision (2026-12-26): implement — `epub` field added to each per_pdf entry.
- [ ] 7. (7/10) surya backend: incremental/streaming markdown emission. Decision (2026-12-26): no action — surya emits a single pass; deferred.
- [x] 8. (3/10) Windows/macOS launcher smoke test. Decision (2026-12-26): implement — `test_launcher_command_points_at_existing_file` asserts per-platform command + file existence.

Done history lives in CHANGELOG.md.

## D. Future work / ideas — round 2 suggestions

- [x] 1. (5/10) `run_full_pipeline` facade: surface EPUB/metadata outcome in the result dict (cross-references BUGS.md B1). Decision (2026-12-26): implement — `epub_error` surfaced; `success` flips to False on EPUB failure (CLI unaffected).
- [x] 2. (3/10) GUI: emit file_started/file_done for EPUB-REBUILD files (cross-references BUGS.md B2). Decision (2026-12-26): implement — rebuild branch emits both signals with elapsed time + idx.
- [x] 3. (6/10) CI: GitHub Actions workflow running `pytest` on push — tests exist but are never run in CI. Decision (2026-12-26): implement — `.github/workflows/ci.yml` (ubuntu, py3.12, pip install -e ., pytest).
- [x] 4. (4/10) `.progress.json` v2: add a `created_at`/`finished_at` timestamp per file so resume decisions can detect stale-but-done files without stat calls. Decision (2026-12-26): implement — `timestamps` section in .progress.json; set_status stamps created_at on first pending and finished_at on done/failed (clears finished_at on re-pending); `load_timestamps()` helper added.

## E. Future work / ideas — round 3 suggestions

- [x] 1. (4/10) Wire `load_timestamps()` into stale-but-done detection — `.progress.json` v2 writes created_at/finished_at but nothing reads them; CLI/GUI could treat done-but-stale files without stat calls. Decision (2026-12-26): implement — `stale_done_keys()` helper; CLI + GUI treat done-marked-without-finished_at as untracked (with warning); tests added.
- [x] 2. (5/10) CI: coverage floor + ruff — CI runs bare pytest only; add ruff + `--cov=pdfs_to_epub --cov-fail-under=50`. Decision (2026-12-26): implement — `.github/workflows/ci.yml` now installs `.[dev]`, runs `ruff check .` then `pytest --cov=pdfs_to_epub --cov-fail-under=50` (ruff-clean repo; 13 pre-existing ruff errors fixed).
- [x] 3. (4/10) easyocr backend tests — registry/is_available/run paths have no tests; add `tests/test_easyocr.py` with a fake backend mirroring the surya fake-backend tests. Decision (2026-12-26): implement — `tests/test_easyocr.py` (8 tests: availability, missing-pdf, Reader init failure, happy path, low-confidence filter, progress callback).
- [x] 4. (3/10) CLI `epub_outcome` for EPUB-REBUILD files — rebuild path sets `status: epub-rebuilt` but no per-file `epub` field/timing for `--json`. Decision (2026-12-26): implement — explicit `epub-rebuilt` branch in `_per_pdf_with_epub` (same outcome mapping as converted files); test asserts the field.
- [x] 5. (2/10) Docs: design.md for epub_error/timestamps — facade contract changed (epub_error, success flip) and progress v2 added; design.md documents the old contract. Decision (2026-12-26): implement — design.md documents the facade contract (success flips on EPUB failure, metadata_error tolerated), the timestamps section, and stale-done detection.
- [x] 6. (2/10) Cover naming migration note — covers namespaced `cover-<stem>.png`; stale `cover.png` from pre-change runs has no migration note. Decision (2026-12-26): implement — user-guide.md notes the new namespacing (stale covers ignored, manual cleanup) plus progress v2 timestamps.
- [x] 7. (2/10) Launcher bat/.command checks — launcher smoke test exists; no automated check for `launch-gui.bat`/`.command`. Decision (2026-12-26): implement — `test_launcher_bat_and_command_reference_existing_gui` asserts both reference the GUI script.
