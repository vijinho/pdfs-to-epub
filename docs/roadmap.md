# ROADMAP — possible future improvements

Work items with no confirmed defect — improvements and optimizations, ordered roughly by impact. None of these are committed or promised; they are suggestions to evaluate.

Each section has an alphabetical abbreviation, and each item within that section is numbered in order with a checkbox and difficulty tag `(N/10)` — `- [ ] 3. (5/10) <title> — <detail>. Decision (YYYY-MM-DD): <chosen fix>.`.
Workflow: propose options with a rank, ask the user, record the Decision line. Lifecycle: when a fix lands, tick the box and remove the item in the same commit — the done history lives in `CHANGELOG.md`.

Separation from `BUGS.md`: roadmap.md = improvements with no confirmed defect (theme sections). BUGS.md = confirmed defects (severity sections, B-numbers). A roadmap item that fixes an existing bug cross-references the B-number and never re-lists the defect. If an item here is really a confirmed defect, it belongs in `BUGS.md`.

[toc]

## A. Out of scope (by design)

- Non-PDF inputs (e.g. DOCX, images) — the pipeline is PDF-only. Decision (2026-12-25): no action (by design).
- Non-EPUB3 output formats — EPUB3 is the only deliverable. Decision (2026-12-25): no action (by design).

## B. Improvements

- [ ] 1. (3/10) Confirm the bbox-scale fallback when surya omits `image_bbox` — extract_block_images falls back to `dpi/96.0`; surya always emits `image_bbox` in practice (verified on samples), but the fallback's units are unverified. Verify against a live run without `image_bbox`, or delete the fallback if surya guarantees it. Decision (2026-12-26): Verify against a live run without image_bbox, then keep/fix the fallback accordingly.
- [ ] 2. (2/10) `_first_heading` may pick up the orphaned span line (sanitize hoists `<span id="page-N-M">` above the heading) as the front-matter title fallback instead of the real heading. Verify with a live sample, or anchor the regex to headings without leading markup. Decision (2026-12-26): Anchor the title regex to real headings.
- [ ] 3. (1/10) `toc.py` chapterize: `order.index(t)` is O(n²) per call; trivial with a position dict. Cosmetic at <50 headings. Decision (2026-12-26): Build position dict in toc.py chapterize.
- [ ] 4. (2/10) CLI window/display strings print inclusive-end hours (`00:00–end:59`) while the window check uses exclusive-end semantics; cosmetic drift between what is printed and what is enforced. Decision (2026-12-26): Fix printed CLI strings to exclusive-end semantics.
- [ ] 5. (3/10) EPUB skip re-check: `make_epub` now skips only non-empty EPUBs; extend the same sanity check to zero-byte `.md` inputs and corrupt `.progress.json` to keep skip logic strictly deliverable-based. Decision (2026-12-26): Extend skip sanity check to zero-byte .md inputs and corrupt .progress.json.
- [ ] 6. (5/10) Future OCR backends: `ocr.py` registry + `surya_worker` contract are in place — wire one more real backend (e.g. a local PaddleOCR or easyocr path) behind the same interface and keep surya as the default. Decision (2026-12-26): Wire easyocr behind the registry, keep surya default.
- [ ] 7. (4/10) Background-EPUB retry queue: when an EPUB job fails, requeue the MD with backoff instead of leaving it unbuilt (cross-references B2). Decision (2026-12-26): Implement retry requeue with backoff.
- [ ] 8. (4/10) Progress-file hardening: `.progress.json` is written atomically but a killed run leaves a `done` marker with no deliverable; the CLI already falls back to deliverable-existence — extend the same check to GUI workers consistently. Decision (2026-12-26): Extend deliverable-existence fallback to GUI workers.
- [ ] 9. (3/10) Cover generation: `cover.png` is a single fixed name per stem folder; namespace covers per-PDF (e.g. `cover-<stem>.png`) so same-stem sources never collide (cross-references B1). Decision (2026-12-26): Namespace covers per-stem as cover-<stem>.png.
- [ ] 10. (3/10) Windows/GUI polish: `pdfs-to-epub-gui.py` fonts now cover the whole tree; consider a compact "settings.yaml editor" pane and a recent-runs history panel. Decision (2026-12-26): Add settings.yaml editor pane.
