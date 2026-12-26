# BUGS

Tracked in git — working state here; the durable record of fixes is `CHANGELOG.md` (`fix: ...` entries). Each bug gets a unique number (B1, B2, ...) under its severity section, numbered globally.

- `- [ ] BN (R/10). <title> — <detail>. Repro: <one-liner>. Expected vs actual: <one-liner>. Decision (YYYY-MM-DD): <chosen fix>.`
- R = difficulty 1 (easy) .. 10 (hard), estimated at add time — never re-estimate mid-flight.
- Workflow: propose options with a rank, ask the user, record the Decision line.
- Lifecycle: tick the box (`- [x]`) when a fix lands and keep the item in the file as the done history — the file is the durable state. The matching `fix:` line goes in `CHANGELOG.md` at commit time. Each item carries a checkbox: `[ ]` open, `[x]` fixed.

Separation from `docs/roadmap.md`: BUGS.md = confirmed defects (severity sections, B-numbers); roadmap.md = improvements with no confirmed defect (theme sections) — a roadmap item that fixes an existing bug cross-references the B-number and never re-lists the defect.

## A. Critical

## B. High

## C. Medium

(empty — no open Medium bugs)

## D. Low

- [x] B1 (2/10). run_full_pipeline reports `success: true` even when the EPUB stage fails — EpubStage/MetadataStage swallow their exceptions, so callers of the pipeline facade cannot distinguish OCR success from EPUB failure (CLI path unaffected; the CLI tracks background jobs separately). Repro: `run_full_pipeline(pdf, ...)` with pandoc missing — returns success, no epub failure surfaced. Expected vs actual: failure propagates; actual: swallowed. Decision (2026-12-26): implement — EpubStage records epub_error; run_full_pipeline returns success=False + "epub_error" when EPUB fails (metadata_error kept for front-matter failures). CLI path unaffected (tracks background jobs separately).
- [x] B2 (2/10). GUI EPUB-REBUILD branch never emits file_started/file_done, so per-file ETA/timing and the per-file bar skip those files. Repro: kill an EPUB, re-run — rebuild files advance overall progress but show no per-file bar/timing. Expected vs actual: per-file signals for rebuild files too. Decision (2026-12-26): implement — GUI EPUB-REBUILD branch emits file_started/file_done (success/elapsed/idx) symmetrically with the re-run path.

## E. Not bugs (by design / out of scope)

## F. Documentation inconsistencies (docs vs code)
