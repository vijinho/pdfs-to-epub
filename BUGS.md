# BUGS

Tracked in git — working state here; the durable record of fixes is `CHANGELOG.md` (`fix: ...` entries). Each bug gets a unique number (B1, B2, ...) under its severity section, numbered globally.

- `- BN (R/10). <title> — <detail>. Repro: <one-liner>. Expected vs actual: <one-liner>. Decision (YYYY-MM-DD): <chosen fix>.`
- R = difficulty 1 (easy) .. 10 (hard), estimated at add time — never re-estimate mid-flight.
- Workflow: propose options with a rank, ask the user, record the Decision line.
- Lifecycle: the open list is the state; when a fix lands, remove the item in the same commit. Removal = fixed.

Separation from `docs/roadmap.md`: BUGS.md = confirmed defects (severity sections, B-numbers); roadmap.md = improvements with no confirmed defect (theme sections) — a roadmap item that fixes an existing bug cross-references the B-number and never re-lists the defect.

## A. Critical

## B. High

## C. Medium

- B1 (5/10). Flat-mode duplicate stems overwrite each other — GUI flat mode maps two same-stem PDFs (different subfolders) to one `<output>/<stem>/<stem>.md` and one `<stem>/cover.png`; the second conversion silently clobbers the first. Repro: convert two subfolder PDFs with identical stems from the GUI with preserve-folders off. Expected vs actual: one md per PDF vs two PDFs → one md. Decision (2026-12-26): PENDING — needs product direction (namespace flat layout by source parent, or refuse duplicate stems).
- B2 (3/10). md-existence skip defeats EPUB retry — cli.py (and the GUI worker) skip a PDF whose `.md` exists, so an EPUB job that failed on a previous run is never rebuilt; the summary reports SKIPPED even though the deliverable is missing. Repro: fail one EPUB job, re-run; the PDF is skipped. Expected vs actual: failed EPUB regenerated vs silent skip. Decision (2026-12-26): PENDING — needs product direction (re-run EPUB when the md exists but the EPUB is missing/failed).

## D. Low

- B3 (2/10). Cleanup rmdirs a pre-existing empty parent folder — cleanup.py:33-37 rmdirs `<stem>` parent and the output root's parents when empty, deleting folders the user created. Repro: keep_markdown=false, convert into `src/sub/`, delete; a pre-existing empty `src/sub/` is removed. Expected vs actual: only md-owned folders removed vs parent deletion. Decision (2026-12-26): PENDING — needs product direction (delete only md-owned folders).

## E. Not bugs (by design / out of scope)

## F. Documentation inconsistencies (docs vs code)
