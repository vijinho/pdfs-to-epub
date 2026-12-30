# BUGS

Tracked in git — working state here; the durable record of fixes is `CHANGELOG.md` (`fix: ...` entries). Each bug gets a unique number (B1, B2, ...) under its severity section, numbered globally.

## Entry Format

- `- [ ] BN (R/10). <title> — <detail>. Repro: <one-liner>. Expected vs actual: <one-liner>. Decision (YYYY-MM-DD): <chosen fix>.`
- R = difficulty 1 (easy) .. 10 (hard), estimated at add time — never re-estimate mid-flight.

## Lifecycle

- Open: `- [ ]`
- Closed: tick the box (`- [x]`) **and** remove the item in the same commit — removal = fixed. Closed items live in `CHANGELOG.md`.

## Workflow

### Scope & Ground Rules
- **One bug at a time.** Finish and merge before starting the next.
- **Each bug gets its own working branch** — `fix/B<N>-<slug>` off `main`; squash-merged into `main` when ready, then deleted (docs/git-workflow.md).
- **Exception:** Directly related bugs (same root cause, same file/pass) may share a pass and one branch, stated explicitly.
- **Doc drift is a bug too.** Docs-vs-code inconsistencies found during any work go under §F (name the stale surface with file:line and the code fact it contradicts) — or are fixed directly in the same commit. The fix updates the stale doc in the same commit (AGENTS.md §Docs maintenance).

### Per-Bug Cycle
Understand → Decide → Branch → Fix → Check for new bugs → Test → Squash-merge into main → Delete branch.

### Bug triage pass

A portfolio-level review of every open bug in one session — the analogue of docs/roadmap.md §Triage pass. Trigger: after a release, or on maintainer request. Procedure:

1. **One bug per prompt, in severity order (A → F).** For each open bug: re-validate it — reproduce it or read the touched code (bugs go stale: fixed as a side effect, mooted by changes); confirm the severity section still fits; confirm any Decision line is still the right fix. Present ranked options interactively and await the maintainer's choice.
2. **Option vocabulary:** fix now (schedule immediately) · keep open · defer priority · move severity (up/down between sections) · reclassify — to a roadmap item (improvement, no confirmed defect), to §E (not a bug / by design), or to §F (doc drift) · close as moot (remove with the reason in CHANGELOG). Directly related bugs (same root cause) may be grouped into one shared prompt, matching the shared-pass exception above.
3. **Record on the entry.** Outcomes land on the entry itself: the Decision (YYYY-MM-DD) line for the fix approach, or the reclassification/moot decision with its reason. A material scope change updates the difficulty tag with a reason; otherwise tags never change mid-flight.
4. **End state — an actionable file.** Every open bug is re-validated, severity-placed, and carries a current Decision line; the pass is recorded in CHANGELOG. Triage commits are docs-only — no code changes (fixes happen on their own `fix/B<N>-…` branches per the per-bug cycle).

### User Interaction
Prompt early on ambiguous specs, missing repro steps, or permission needed.

### Completion
Fix committed; relevant tests pass; new bugs logged.

---

## A. Critical

(empty)

## B. High

> B48–B81 (added 2026-12-30) come from the read-only test-bug audit of the
> 908-test suite. Fixes land per the per-bug cycle on test-only branches;
> B48–B50 shared one pass (same file, same root cause: success-only fakes) —
> landed 2026-12-30, items removed; B53–B54 shared one pass (same file,
> presence-only asserts) — landed 2026-12-30.
> The refactor protocol forbids editing tests *for the refactor* — this
> backlog is the separate test-quality workstream.
- [ ] B84. (4/10) Flat-layout output overwrites same-stem books — `preserve_folders: false` in settings.yml on both the production and k12 hosts (verified 2026-12-30) makes the output flat `<output>/<stem>/<stem>.{md,epub}` (paths.py:134), so two source PDFs sharing a stem in different source folders map to the same output path: the second EPUB build overwrites the first and both are marked done — silent, no failure emitted. Verified on the k12 split: "The Secret Relationship Between Blacks and Jews" Volume 1 (89,979,702 B) + Volume 2 (83,347,624 B), distinct md5s, identical PDF stem — both done, one EPUB on disk (Volume 1's content won; its EPUB-RETRY wrote last): 39 done marks / 38 EPUB files. The default `preserve_folders: true` already prevents this (paths.py:125-127 — "same-stem PDFs in different subfolders never collide"); the flat layout is a configured choice, not a code gap. Production exposure (measured 2026-12-30): 180 same-stem groups among 5,463 PDFs — 176 differ in file size (real content → real loss), 4 identical (benign overwrite); 290 EPUBs at risk while the production CLI (running since 2026-12-29 12:05 with the setting) converts them. Repro: convert two same-stem PDFs under different folders with `preserve_folders: false` → one EPUB file + two done marks. Expected vs actual: both books survive under distinct paths vs the second overwrites the first. Decision: pending (proposed 2026-12-30 — options: (a) flip the setting to `preserve_folders: true` + restart the production CLI — verify resume first: done marks are keyed by source path (layout-independent) but the `already` count + md_exists checks use the new layout, and the corpus would end up mixed-layout (done books flat, new books foldered); the copy-back script's STAGING/<stem> merge assumes the flat layout and needs updating too; (b) keep flat + code-level collision disambiguation (same-stem groups get a disambiguated output name — pure function of the discovery set; mid-run subtlety: the running CLI holds old code while EPUB spawns pick up new code); (c) post-hoc repair — re-convert the ~290 overwritten books after the run (15-48 h extra). Restart timing interacts with the two-computer migration cutover — the user decides.)

## E. Not bugs (by design / out of scope)

- `cli.py` `live_window = window_count + len(_handle_jobs)` — `_handle_jobs` is appended-only, but it is drained only in the post-loop drain phase, so during the loop it equals exactly "dispatched but unhandled"; the window math uses it only for the printed count. Display-only; not a logic defect.
- `cli.py` EPUB-rebuild branch marks `key` done before the background EPUB job outcome is known — now tracked separately via the `epub_done` key in `.progress.json` (true = built, absent = legacy fallback); `done` still tracks OCR/metadata. Decision (2026-12-27): kept as-is; the `epub_done` key is the new source of truth for EPUB outcomes.

## F. Documentation inconsistencies (docs vs code)

Home for doc-vs-code drift: each entry names the stale surface (file:line) and the code fact it contradicts. Fixed by updating the doc — in the same commit as the finding when trivial, otherwise via its own `fix/` branch. Audit checklist: AGENTS.md §Docs maintenance. Verified against the code, never against other docs.

(empty)

