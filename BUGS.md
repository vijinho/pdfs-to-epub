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

- [ ] B92 (2/10) confirmed by repro (2026-12-31). `--fix-markdown` + `--fix-epub` together silently pre-order — no mutual exclusion in argparse; `_report_modes` checks markdown (cli.py:667) before epub (cli.py:679): both flags → only the markdown table runs, `--fix-epub` is ignored, and `--rebuild` passes its validation then is silently ignored too. Undocumented anywhere. Repro: `--fix-markdown DIR --fix-epub DIR` → only the markdown table, EPUB untouched, rc 0. Expected vs actual: either a conflict error or a documented precedence; currently silent. Decision (2026-12-31): confirmed at the post-release bug triage pass — fix: conflict error (exit 2) when both repair flags are passed, a manual check beside the existing `--backup`/`--no-backup` and `--rebuild` validations (cli.py:1141–1157 pattern); pinned by a CLI test.

## D. Low

- [ ] B91 (2/10) confirmed by repro (2026-12-31). Non-XML entities silently skip structural repair — `_reconcile_opf` (epub.py:786–790) and `_repair_nav` (epub.py:859–862) catch `ET.ParseError` and return; a nav/OPF carrying `&nbsp;` (common in calibre-era EPUBs; not in pandoc output) makes `ET.fromstring` raise → the entire structural pass for that document is skipped, including genuinely dangling entries (an unparseable OPF also skips the nav pass — `_repair_nav` only runs when the OPF declares a nav). Undocumented. Repro: fixture with `&nbsp;` + a dangling href → findings all zero, nav unchanged (OPF entity: both passes skipped). Expected vs actual: the pass either handles entities or documents the limitation. Decision (2026-12-31): confirmed at the post-release bug triage pass — fix: entity-safe parsing; a shared helper replaces known HTML named entities (stdlib `html.entities.codepoint`; the XML predefined five pass through) with numeric character references before `ET.fromstring` in both paths; rewrite still happens only on an actual repair (churn-free holds). Pinned by tests.

- [ ] B93 (2/10) confirmed by repro (2026-12-31). `--pages` validation runs over already-converted PDFs — cli.py:1504–1512 validates the range against every discovered PDF before `init_resume` (cli.py:1518): a resumed run whose range exceeds a previously-converted (would-be-skipped) book's page count exits 2 even though that book is untouched. Pre-window behaviour preserved through the in-window `pdfinfo` refactor, but it now coexists with `--order pages`, which populates the page-count cache the validation bypasses (direct `pdfinfo.pdf_page_count` probes). Borderline intentional. Repro: resume with `--pages` beyond a done book's page count → exit 2 (the done book: `done_skip` True, untouched). Expected vs actual: validate only books that will be processed, or document the behaviour. Decision (2026-12-31): confirmed at the post-release bug triage pass — fix: move the validation below `init_resume` and validate only the books that will be processed (done-skip books skipped via the shared `resolve_resume` owner); best-effort probe semantics unchanged; direct probing kept (item-70 cache integration a possible follow-up).

- [ ] B97 (2/10) confirmed by repro (2026-12-31). B88's fragment skip does not cover `href=""` — `_repair_nav` keeps `#…` hrefs as same-document references (B88) but still drops empty-href anchors as dangling (epub.py:871–876), though HTML5 treats an empty href as a reference to the current document — the same rationale B88 applied. Pre-existing (B88 added only the `#` skip). Repro: nav carrying an `href=""` anchor → `nav_dangling=1`, entry dropped. Expected vs actual: either extend the skip to empty hrefs or document empty-href-as-dangling. Decision (2026-12-31): confirmed at the post-release bug triage pass — fix: extend the same-document skip to empty hrefs (HTML5: an empty href references the current document); pinned by a test. Cross-refs: B88.

- [ ] B98 (2/10) confirmed by repro (2026-12-31). Tag regex misparses `>` inside attribute values — the balancer's `tag_re` (epub.py:295) parses `<span title="a>b"/>` as an open tag (the quoted `>` ends the match before `/>`), so a well-formed self-closing tag with a quoted `>` counts as an unclosed open → the B87 gate fires → a spurious `</span>` is appended. Pre-existing (the regex predates B87); the gate neither causes nor prevents the churn; idempotent on re-run. Repro: `<span title="a>b"/>` in a document → one spurious close, stable on re-run. Expected vs actual: well-formed self-closing tags with quoted `>` should not churn; actual: one spurious close. Decision (2026-12-31): confirmed at the post-release bug triage pass — fix: quoted-aware `tag_re` (an attribute-value-aware alternation replaces `[^>]*?`); unbalanced-quote garbage falls back to the current misparse (conservative, no regression); the count gate and the per-line pass share the one regex. Cross-refs: B87.

## E. Not bugs (by design / out of scope)

- `cli.py` `live_window = window_count + len(_handle_jobs)` — `_handle_jobs` is appended-only, but it is drained only in the post-loop drain phase, so during the loop it equals exactly "dispatched but unhandled"; the window math uses it only for the printed count. Display-only; not a logic defect.
- `cli.py` EPUB-rebuild branch marks `key` done before the background EPUB job outcome is known — now tracked separately via the `epub_done` key in `.progress.json` (true = built, absent = legacy fallback); `done` still tracks OCR/metadata. Decision (2026-12-27): kept as-is; the `epub_done` key is the new source of truth for EPUB outcomes.
- `gui/worker.py` `_record_epub_state` writes absolute progress keys in the "skipped"/"failed" branches (lines 562–566) while every other worker write uses `rel_key` (roadmap 64 hygiene). Traced benign: `fresh_deliverables(True, True, None)` returns True, so the "skipped" branch is reachable only via a race, and the launch-failure branch leaves the portable rel "pending" intact — `map_get` reads the correct state on both hosts; the absolute entry is redundant clutter, not a functional failure. Decision (2026-12-31): not a bug — kept as-is; normalise both branches (test update required) only if strict roadmap-64 hygiene is ever wanted.
- `_balance_block_tags` B87 gate's global-count criterion skips symmetric damage — a document whose stray opens and closes cancel (`<p>a` / `</p>` / `</p>` / `<p>b` → opens == closes) skips the per-line pass; the criterion is documented (raw opens == raw closes outside fences) and the asymmetric B46/ch078 pins still fire — the edge of the intended trade-off, not a hidden defect. Decision (2026-12-31): not a bug — kept as-is; refine only if the symmetric case shows up in the corpus. Cross-ref: B87.
- `_run_repair_mode`'s widened `(ValueError, OSError)` catch includes `BrokenPipeError` (OSError subclass) from `print` — `--fix-markdown | head` raises mid-table → `Error: [Errno 32] Broken pipe`, exit 2. Pre-B89 this was a raw traceback (exit 1); the current behaviour is cleaner, though "usage error" is a slight misnomer for a closed pipe. Decision (2026-12-31): not a bug — kept as-is. Cross-ref: B89.

## F. Documentation inconsistencies (docs vs code)

Home for doc-vs-code drift: each entry names the stale surface (file:line) and the code fact it contradicts. Fixed by updating the doc — in the same commit as the finding when trivial, otherwise via its own `fix/` branch. Audit checklist: AGENTS.md §Docs maintenance. Verified against the code, never against other docs.

- `repair.py:479–482` + `:496–499` + `docs/design.md:405` — the Markdown repair mode's B89 docstring/comment/doc say the per-file guard handles "a decode error", but the md read uses `errors="replace"` (repair.py:414), so a UnicodeDecodeError cannot arise on that path; the strict-read trigger lives only in the epub rebuild path (`make_epub`, epub.py). Fixed directly in the recording commit — all three surfaces reworded (the `ValueError` arm stays: it guards repair/triage edge cases). Cross-ref: B89.

