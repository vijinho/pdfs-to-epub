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

## C. Medium

- [ ] B92 (2/10) suspected. `--fix-markdown` + `--fix-epub` together silently pre-order — no mutual exclusion in argparse; `_report_modes` checks markdown (cli.py:661) before epub (cli.py:673): both flags → only the markdown table runs, `--fix-epub` is ignored, and `--rebuild` passes its validation then is silently ignored too. Undocumented anywhere. Repro: `--fix-markdown DIR --fix-epub DIR` → only the markdown table. Expected vs actual: either a conflict error or a documented precedence; currently silent. Decision: keep open — verify at the post-release bug triage pass (fix = conflict group or doc note, maintainer's choice).

## D. Low

- [ ] B91 (2/10) suspected. Non-XML entities silently skip structural repair — `_repair_nav` (epub.py:819–820) and `_reconcile_opf` (epub.py:749) catch `ET.ParseError` and return; a nav/OPF carrying `&nbsp;` (common in calibre-era EPUBs; not in pandoc output) makes `ET.fromstring` raise → the entire structural pass for that document is skipped, including genuinely dangling entries. Undocumented. Repro: fixture with `&nbsp;` + a dangling href → findings `{}`, nav unchanged. Expected vs actual: the pass either handles entities or documents the limitation. Decision: keep open — verify at the post-release bug triage pass.

- [ ] B93 (2/10) suspected. `--pages` validation runs over already-converted PDFs — cli.py:1274–1282 validates the range against every discovered PDF before `init_resume` (~1287): a resumed run whose range exceeds a previously-converted (would-be-skipped) book's page count exits 2 even though that book is untouched. Pre-window behaviour preserved through the in-window `pdfinfo` refactor, but it now coexists with `--order pages`, which populates the page-count cache the validation bypasses (direct `pdfinfo.pdf_page_count` probes). Borderline intentional. Repro: resume with `--pages` beyond a done book's page count → exit 2. Expected vs actual: validate only books that will be processed, or document the behaviour. Decision: keep open — verify at the post-release bug triage pass.

- [ ] B94 (2/10) `_ensure_mathml_props` write phase still raises — the B90 widening covers only the read (`read_zip_entries`, epub.py:968–976); the rewrite phase (tmp zip write + `os.replace`, epub.py:1024–1028) sits outside the try, and the call site (epub.py:1332) is unwrapped. Repro: read-only directory + math-carrying EPUB → `PermissionError` propagates out of the pass. Expected vs actual: the pass's "never fails a build" promise degrades silently on reads (B90) but not writes; actual: the pipeline's EpubStage records a complete EPUB as failed, `lm_correction._default_builder` propagates, and `rebuild_epub_file` lands in the B89 guard → "failed". Decision (2026-12-31): fix now — extend the try to cover the rewrite phase (tmp cleanup in `finally`); also removes B96's only realistic trigger. Cross-refs: B90, B96.

- [ ] B95 (2/10) B89 failed records lose an already-written backup — `_failed_record` hardcodes `backup: "—"` (repair.py:165–166), but `_prepare_backup` runs before the failing write (md repair.py:430 / epub :662 / rebuild :796): a write-path failure after a successful backup records "—" while `b.bak` exists on disk, and the summary reads "backups: 0 written, 0 kept". Repro: monkeypatch `_write_text_atomically` to raise → record `backup: "—"`, `b.bak` exists. Expected vs actual: the record and summary should reflect the backup that exists; actual: invisible to the record, the BACKUP column, and `backups_written` — the backup file itself is correct and existing-backup-wins protects the original (accounting only). Decision (2026-12-31): fix now — pass the actual backup state into `_failed_record` and count it in the summary; the B89 write-failure tests update from `"—"` to the real state. Cross-refs: B89.

- [ ] B96 (2/10) Rebuild raise path skips the in-memory restore — `rebuild_epub_file` restores the original only when `make_epub` returns `ok=False` (repair.py:815–823); when the build raises (now caught by the B89 guard → "failed"), the file is left in whatever state the build left it. Repro: fake `make_epub` writing then raising → the file stays PARTIAL-NEW-CONTENT, not restored. Expected vs actual: the documented contract "a failed rebuild never leaves the book broken, missing, or partial" holds only on the ok=False path; `_failed_record`'s "the write that failed never completed" is also inaccurate here (the write may have completed). Pre-existing gap — B94's raise is the only realistic trigger; B89 made the raise path a recorded per-file failure, so the contract violation is now user-visible. Decision (2026-12-31): fix now — wrap the `make_epub` call so a raise takes the same restore path as `ok=False` (restore, then re-raise so the B89 guard records "failed"); makes the contract unconditional. Cross-refs: B94, B89, roadmap 74.

- [ ] B97 (2/10) suspected. B88's fragment skip does not cover `href=""` — `_repair_nav` keeps `#…` hrefs as same-document references (B88) but still drops empty-href anchors as dangling (epub.py:865), though HTML5 treats an empty href as a reference to the current document — the same rationale B88 applied. Pre-existing (B88 added only the `#` skip). Repro: nav carrying an `href=""` anchor → `nav_dangling=1`, entry dropped. Expected vs actual: either extend the skip to empty hrefs or document empty-href-as-dangling. Decision (2026-12-31): keep open — verify at the post-release bug triage pass. Cross-refs: B88.

- [ ] B98 (2/10) Tag regex misparses `>` inside attribute values — the balancer's `tag_re` (epub.py:277) parses `<span title="a>b"/>` as an open tag (the quoted `>` ends the match before `/>`), so a well-formed self-closing tag with a quoted `>` counts as an unclosed open → the B87 gate fires → a spurious `</span>` is appended. Pre-existing (the regex predates B87); the gate neither causes nor prevents the churn; idempotent on re-run. Repro: `<span title="a>b"/>` in a document → one spurious close, stable on re-run. Expected vs actual: well-formed self-closing tags with quoted `>` should not churn; actual: one spurious close. Decision (2026-12-31): keep open — verify at the post-release bug triage pass (fix direction: quoted-aware tag regex or attribute-value strip before counting). Cross-refs: B87.

## E. Not bugs (by design / out of scope)

- `cli.py` `live_window = window_count + len(_handle_jobs)` — `_handle_jobs` is appended-only, but it is drained only in the post-loop drain phase, so during the loop it equals exactly "dispatched but unhandled"; the window math uses it only for the printed count. Display-only; not a logic defect.
- `cli.py` EPUB-rebuild branch marks `key` done before the background EPUB job outcome is known — now tracked separately via the `epub_done` key in `.progress.json` (true = built, absent = legacy fallback); `done` still tracks OCR/metadata. Decision (2026-12-27): kept as-is; the `epub_done` key is the new source of truth for EPUB outcomes.
- `gui/worker.py` `_record_epub_state` writes absolute progress keys in the "skipped"/"failed" branches (lines 562–566) while every other worker write uses `rel_key` (roadmap 64 hygiene). Traced benign: `fresh_deliverables(True, True, None)` returns True, so the "skipped" branch is reachable only via a race, and the launch-failure branch leaves the portable rel "pending" intact — `map_get` reads the correct state on both hosts; the absolute entry is redundant clutter, not a functional failure. Decision (2026-12-31): not a bug — kept as-is; normalise both branches (test update required) only if strict roadmap-64 hygiene is ever wanted.
- `_balance_block_tags` B87 gate's global-count criterion skips symmetric damage — a document whose stray opens and closes cancel (`<p>a` / `</p>` / `</p>` / `<p>b` → opens == closes) skips the per-line pass; the criterion is documented (raw opens == raw closes outside fences) and the asymmetric B46/ch078 pins still fire — the edge of the intended trade-off, not a hidden defect. Decision (2026-12-31): not a bug — kept as-is; refine only if the symmetric case shows up in the corpus. Cross-ref: B87.
- `_run_repair_mode`'s widened `(ValueError, OSError)` catch includes `BrokenPipeError` (OSError subclass) from `print` — `--fix-markdown | head` raises mid-table → `Error: [Errno 32] Broken pipe`, exit 2. Pre-B89 this was a raw traceback (exit 1); the current behaviour is cleaner, though "usage error" is a slight misnomer for a closed pipe. Decision (2026-12-31): not a bug — kept as-is. Cross-ref: B89.

## F. Documentation inconsistencies (docs vs code)

Home for doc-vs-code drift: each entry names the stale surface (file:line) and the code fact it contradicts. Fixed by updating the doc — in the same commit as the finding when trivial, otherwise via its own `fix/` branch. Audit checklist: AGENTS.md §Docs maintenance. Verified against the code, never against other docs.

- `repair.py:479–482` + `:496–499` + `docs/design.md:405` — the Markdown repair mode's B89 docstring/comment/doc say the per-file guard handles "a decode error", but the md read uses `errors="replace"` (repair.py:414), so a UnicodeDecodeError cannot arise on that path; the strict-read trigger lives only in the epub rebuild path (`make_epub`, epub.py). Fixed directly in the recording commit — all three surfaces reworded (the `ValueError` arm stays: it guards repair/triage edge cases). Cross-ref: B89.

