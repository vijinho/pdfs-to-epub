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

- [ ] B87 (3/10). Block-tag balancer churns well-formed multi-line markup — `_balance_block_tags` (epub.py:250) balances each line independently (per-line stack reset at line 284): a well-formed multi-line `<table>` on its own line gets `</table>` appended (lines 305–306) and the real `</tr>`/`</tbody>`/`</table>` on later lines are orphans of the empty per-line stack, stripped (lines 294–297) — a pandoc-built table flattens into a sibling `<table></table>` plus bare `<th>`/`<td>` elements. Every EPUB is built with `--toc` (epub.py:113), so every book churns: a healthy two-table book reports `block_balance: 26`, status "repaired"; with epubcheck the worse-than-before guard restores it (exit 1), but without epubcheck (`before=None`) the guard never fires and the damage persists. Contradicts the byte-identical guarantee (repair.py:71, repair.py:555) and "exit 0 clean" for healthy books. No test pins it — every EPUB fixture in test_repair.py is a hand-built single-line zip; test_epub_integration.py never runs the repair path against pandoc output. Repro: pandoc-built EPUB with GFM tables through `repair_epub_file` → `block_balance: 26`, tables flattened. Expected vs actual: a healthy archive comes back byte-identical with zero findings; it reports 26 `block_balance` findings and rewrites the file. Decision (2026-12-31): fix now (release-readiness loop) — a document-wide balance gate: skip balancing entirely when every tracked non-void tag's raw open count equals its raw close count outside code fences; the per-line logic stays for genuinely unbalanced documents, so the B46/RSC-005 pins hold (the split-table pin's stray `</p>` makes counts imbalanced → normalizes; a well-formed pandoc book balances → byte-identical).

- [ ] B88 (2/10). Structural pass treats fragment-only nav hrefs (`#toc`) as dangling — `_repair_nav` (epub.py:800) drops the `<li>` around any `<nav>` anchor whose href does not resolve, and `_resolve_in_archive` (epub.py:648) strips the fragment and returns None for an empty path (lines 657–659), so a fragment-only href reads as dangling. Every pandoc `--toc` EPUB carries a landmarks nav entry `<a href="#toc" epub:type="toc">`, so the first `--fix-epub` on a healthy book "repairs" it: `nav_dangling: 1`, landmarks emptied to `<ol />`, backup written, exit 1 — against the byte-identical guarantee. The guard does not catch it (the emptied nav is still valid EPUB, after == before), so the churn persists even with epubcheck. No test pins it — `_STRUCT_NAV_CLEAN` (test_repair.py:1380) uses document-portion hrefs only. Repro: `compute_structural_repairs` on a healthy pandoc EPUB → `nav_dangling: 1`. Expected vs actual: a healthy archive is byte-identical with zero findings; the landmarks entry is dropped. Decision (2026-12-31): fix now (release-readiness loop) — a fragment-only href is a same-document reference (the nav document itself is the target and exists in the archive): treat hrefs starting with `#` as resolvable in `_repair_nav`; `_resolve_in_archive`'s path contract is unchanged.

## C. Medium

- [ ] B89 (4/10). Repair-mode write-path exceptions escape the per-file loop — no per-file exception guard in `run_fix_markdown` (repair.py:472–473, list comprehension) or `run_fix_epub` (repair.py:855–864, loop), and `_run_repair_mode` (cli.py:516) catches only `ValueError`. Two confirmed triggers: (1) read-only directory + dirty EPUB → `PermissionError` from `_write_repaired_zip`'s mkstemp → raw traceback, exit 1 (violates the no-raw-tracebacks and `Error:`-message conventions); (2) `--fix-epub --rebuild` over a directory containing one non-UTF-8 `.md` → `UnicodeDecodeError` (a `ValueError` subclass) from `make_epub`'s strict read — the CLI catches it, but the whole batch dies: no table, no summary, no records for the remaining EPUBs, breaking `rebuild_epub_file`'s documented contract (a failed build records `rebuild-failed`, never raises). Same shape in `--fix-markdown` (`_write_text_atomically` OSError — read-only tree, full disk). No test exercises a write failure inside a repair run (only the read-side "unreadable" path is pinned). Repro: read-only dir + dirty EPUB through `cli.main()` → raw traceback, exit 1. Expected vs actual: a per-file failure records and the batch continues; the batch dies on one bad file. Decision (2026-12-31): fix now (release-readiness loop) — per-file try/except in both runners recording a failure record (triage undecidable), `_run_repair_mode` broadened to `(ValueError, OSError)` with the `Error:` message; the failure status joins the fixed-shape summary and counts as findings (exact shape decided at Implement).

- [ ] B92 (2/10) suspected. `--fix-markdown` + `--fix-epub` together silently pre-order — no mutual exclusion in argparse; `_report_modes` checks markdown (cli.py:661) before epub (cli.py:673): both flags → only the markdown table runs, `--fix-epub` is ignored, and `--rebuild` passes its validation then is silently ignored too. Undocumented anywhere. Repro: `--fix-markdown DIR --fix-epub DIR` → only the markdown table. Expected vs actual: either a conflict error or a documented precedence; currently silent. Decision: keep open — verify at the post-release bug triage pass (fix = conflict group or doc note, maintainer's choice).

## D. Low

- [ ] B90 (1/10). `_ensure_mathml_props` catches only `BadZipFile`, not `OSError` — epub.py:930 `except zipfile.BadZipFile`; the comment promises the pass "never fails a build" (lines 928–930), but an `OSError` (transient read failure, permissions) propagates, and the call site `_pandoc_build` (epub.py:1283) is unwrapped — in the background-job path the uncaught `OSError` becomes a traceback + exit 1 in the subprocess even though the EPUB built fine. Inconsistent with repair.py's `read_zip_entries` callers, which catch `(zipfile.BadZipFile, OSError)`. Repro: missing/unreadable file through `_ensure_mathml_props` → `FileNotFoundError`. Expected vs actual: the pass degrades silently (return 0, epubcheck reports); it raises. Decision (2026-12-31): fix now (release-readiness loop) — widen the except to `(zipfile.BadZipFile, OSError)`, matching the repair callers; pin with a test.

- [ ] B91 (2/10) suspected. Non-XML entities silently skip structural repair — `_repair_nav` (epub.py:819–820) and `_reconcile_opf` (epub.py:749) catch `ET.ParseError` and return; a nav/OPF carrying `&nbsp;` (common in calibre-era EPUBs; not in pandoc output) makes `ET.fromstring` raise → the entire structural pass for that document is skipped, including genuinely dangling entries. Undocumented. Repro: fixture with `&nbsp;` + a dangling href → findings `{}`, nav unchanged. Expected vs actual: the pass either handles entities or documents the limitation. Decision: keep open — verify at the post-release bug triage pass.

- [ ] B93 (2/10) suspected. `--pages` validation runs over already-converted PDFs — cli.py:1274–1282 validates the range against every discovered PDF before `init_resume` (~1287): a resumed run whose range exceeds a previously-converted (would-be-skipped) book's page count exits 2 even though that book is untouched. Pre-window behaviour preserved through the in-window `pdfinfo` refactor, but it now coexists with `--order pages`, which populates the page-count cache the validation bypasses (direct `pdfinfo.pdf_page_count` probes). Borderline intentional. Repro: resume with `--pages` beyond a done book's page count → exit 2. Expected vs actual: validate only books that will be processed, or document the behaviour. Decision: keep open — verify at the post-release bug triage pass.

## E. Not bugs (by design / out of scope)

- `cli.py` `live_window = window_count + len(_handle_jobs)` — `_handle_jobs` is appended-only, but it is drained only in the post-loop drain phase, so during the loop it equals exactly "dispatched but unhandled"; the window math uses it only for the printed count. Display-only; not a logic defect.
- `cli.py` EPUB-rebuild branch marks `key` done before the background EPUB job outcome is known — now tracked separately via the `epub_done` key in `.progress.json` (true = built, absent = legacy fallback); `done` still tracks OCR/metadata. Decision (2026-12-27): kept as-is; the `epub_done` key is the new source of truth for EPUB outcomes.
- `gui/worker.py` `_record_epub_state` writes absolute progress keys in the "skipped"/"failed" branches (lines 562–566) while every other worker write uses `rel_key` (roadmap 64 hygiene). Traced benign: `fresh_deliverables(True, True, None)` returns True, so the "skipped" branch is reachable only via a race, and the launch-failure branch leaves the portable rel "pending" intact — `map_get` reads the correct state on both hosts; the absolute entry is redundant clutter, not a functional failure. Decision (2026-12-31): not a bug — kept as-is; normalise both branches (test update required) only if strict roadmap-64 hygiene is ever wanted.

## F. Documentation inconsistencies (docs vs code)

Home for doc-vs-code drift: each entry names the stale surface (file:line) and the code fact it contradicts. Fixed by updating the doc — in the same commit as the finding when trivial, otherwise via its own `fix/` branch. Audit checklist: AGENTS.md §Docs maintenance. Verified against the code, never against other docs.

(empty)

