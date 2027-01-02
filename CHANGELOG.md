# CHANGELOG.md — Changes between releases

[toc]

**Author:** Vijay Mahrra — [https://github.com/vijinho](https://github.com/vijinho) — vijay@yoyo.org

This file lists the changes between each release of the project.
Each release is a commit on `main` and is tagged with a semantic version
(`vMAJOR.MINOR.PATCH`). When `main` is tagged, a new section is added
here and a tag is created.

Versioning follows [Semantic Versioning](https://semver.org/):

- **MAJOR** — breaking changes (incompatible CLI/GUI/pipeline behavior)
- **MINOR** — new features, backward compatible
- **PATCH** — bug fixes, backward compatible

> **Pre-release note:** `0.x.y` versions are **unstable** per SemVer —
> the public API and CLI may change between minor versions without notice.
> Treat them as development builds.

## Unreleased

- feat: generalise copy-back into a codebase tool (roadmap 128) — the fleet's three ad-hoc ~/ copy-back scripts (a flat-overlay split copy-back, a foldered-overlay share-band copy-back, and a matcher-driven publisher-wave copy-back) duplicated one flow — stage → resolve each done book to its library entry → copy → merge the done mark, idempotent re-run as race insurance; the design pass (mining all three on the production box) confirmed the resolver variation the item assumed — path-overlay (the two overlay scripts) vs matcher `--json` (the publisher-wave script) — and added a third axis: flat vs foldered output layout. New shared module `pdfs_to_epub/copyback.py` + the `--copy-back` early-exit CLI mode (flat-argparse, like the repair modes): optional rsync staging (`--copy-back-stage HOST:REMOTE_DIR` → `--copy-back-staging`, argv list + 1 h timeout, `*.lock`/`.checkpoint` excluded), pluggable resolver (`--copy-back-resolver path|match` — path overlay via repeatable `--copy-back-map PREFIX=LOCAL_PREFIX` with component-boundary prefix matching, or an external matcher executable run with `--json` whose matched/probable rows with a best candidate resolve to a library folder), `--copy-back-layout flat|foldered` (path resolver; foldered default mirrors the library's relative layout), `--copy-back-output`/`--copy-back-library` roots, `--copy-back-marker` for the merged `created_at`. Merge semantics kept from the mined scripts and hardened: library-relative keys (roadmap 64 canonical form; legacy absolute keys map through and read through `map_get`'s relative-first/absolute-fallback), skip-when-already-done, EPUB-only library entries skip as `epub-only` (no PDF stem to key by), stem rename to the library PDF under the match resolver, and the merge now runs under the progress lock (the same flock the running CLI holds) with an atomic fsync write — the per-event-rewrite race is closed for lock-taking writers, and re-running stays idempotent as the insurance for others. Reports merged/skipped/epub-only/unresolved counts; exit 0 always on success (unresolved = re-run after staging, not an error); `--json` keeps stdout pure; `--dry-run` reports the plan; the mode joins the B92 mutual-exclusion check (repair/undo modes) and every `--copy-back-*` dest is a bridge-ignored CLI-only flag (the GUI never launches a merge). No short aliases — the single-character space is exhausted (NO_SHORT pinned). Tests: tests/test_copyback.py NEW (+38 — resolver units incl. prefix-boundary safety, stage argv/exclusions/bad specs with rsync monkeypatched, matcher contract filtering + non-list payload, copy_book overlay/rename, run_copy_back under both resolvers (foldered/flat, legacy absolute keys via mapping, skip incl. the legacy absolute fallback + already-done, epub-only, every unresolved branch, dry-run, idempotent re-run, marker preservation, bad inputs) + the CLI surface (end-to-end, `--json`, match resolver, stage path, dry-run, every validation conflict, mode exclusivity, bridge ignore)). README flag table (new Copy-back group, 11 rows), design.md §Copy-back (canonical mechanism home) + Contents, settings.md + user-guide.md CLI-only lists, testing.md layout table, large-library-guide §6 + fleet-management §4 copy-back prose synced to the CLI surface. Roadmap item 128 removed. Gates: ruff + mypy (full scope) + full suite green.

- fix: in-book health monitor tolerates the cold-start load window (B113) — a cold start spawns the inference server on the first dispatch and `/health` stays down for the length of the model load (2–5 min on the docker runtime), but the 3-failure streak (≈3 min) condemned the server mid-load — books dispatched during the window failed/deferred even though the container was alive and loading (live: runs 48545de4 and 944d614a, 2027-01-02, converted 0/25 + failed 3 + deferred 1 on a cold start; every warm-server relaunch converted cleanly). B111 closed the stale-sentinel gap in the pre-dispatch probe, not this race. `server_health.ServerMonitor.check()` now tolerates health failures while the keep-alive sentinel (rewritten at spawn time) is younger than `LOAD_WINDOW_SECONDS` (300 s) — the streak resets (a fresh spawn is a fresh server); the tolerance keys off the sentinel's age (deterministic, runtime-agnostic, no GPU-memory heuristic) and is gated on the sentinel-derived URL (a pinned external URL has no local spawn — the strict streak rule keeps applying there). A genuinely dead server's sentinel ages out of the window, so condemnation is delayed by at most the window, never skipped. Design pass recorded the rejected alternative: a pre-warm gate before dispatch cannot work from the repo side — the spawn happens on demand inside surya at dispatch time, so there is nothing to probe until the first dispatch (chicken-and-egg). Tests: tests/test_server_health.py +3 (fresh-sentinel tolerance beyond a full streak, aged-sentinel expiry → verdict, external-URL boundary not tolerated). design.md §Inference-server health guard (detailed prose + summary list) synced; BUGS.md entry removed in this commit per the lifecycle rule. Live-validation owed on the next docker cold start — recorded in docs/records/live-validation.md. Gates: ruff + mypy (full scope) + full suite green.

- docs: explicit two-phase run-shape documentation — design.md §Overview gains a run-level two-phase paragraph (the CLI converts every book's Markdown first and builds every EPUB at the drain; the GUI hands off per book, roadmap 136) pointing at the canonical "Two-phase execution" section; the roadmap-118 boundary-2 text is annotated as superseded for the GUI by roadmap 136 (verified against `gui/worker.py` `_epub_handoff` + commit 77247f1); large-library-guide "Zero EPUBs mid-run" bullet gains the batched-delivery planning note (long band → EPUBs in one batch at band end; smaller bands for incremental delivery) + a design.md pointer. Fleet-session docs edit under the user's docs-only exception (option b, 2027-01-02); the canonical mechanism home is unchanged, verified accurate against `run_state.py`/`cli.py`. Docs-only — no behaviour change.

- docs: reconcile the no-PR rule with the standing exception — git-workflow.md records that roadmap/bug-fix branch pushes register no CI run (`ci.yml` triggers on `main` pushes and `pull_request` only), so the PR is the CI mechanism: push the branch, open the PR, watch its CI green, then squash-merge and watch `main`'s CI; the "Agents never open PRs" rule now carries the standing-exception clause, and §After pushing documents the working-branch/PR CI path. AGENTS.md §Boundaries carries the one-line summary. A new docs-sync pin (`test_ci_trigger_surface_matches_git_workflow_doc`) pins `ci.yml`'s trigger surface (main/master + pull_request) against git-workflow.md — a trigger change must sync the doc in the same commit (B16/B19/B20/B22 class). Found during the 2027-01-02 multi-session work (the user asked why PRs were used despite the no-PR rule; the docs never reconciled the standing exception with the CI-watch requirement). Docs + test — no behaviour change.

- docs: add the multi-session coordination guide (docs/agents/multi-session.md) — how to run two or more sessions on the repo at once: the OpenCode cross-session messaging mechanism (`tools.opencode.session.prompt`; the `[From session …]` message format; self-contained replies), the clash-check workflow (dirty-set enumeration, mtime liveness, edit-set comparison, named-files-only staging, the CHANGELOG race sequencing, announce-your-edit-set, async state to the handoff log), and a worked example by role (a dev session + a conversion/fleet session under a docs-only edit exception — the 2027-01-02 overnight work). Indexed in docs/index.md; cross-linked from AGENTS.md §Concurrent sessions and git-workflow.md §Concurrent sessions (the tiered git rule stays canonical there — the new doc covers the OpenCode-side coordination only). Docs-only — no behaviour change.
- docs: roadmap triage pass (2027-01-02) — full portfolio review per docs/roadmap.md §Triage pass (trigger: after the v3.15.0 release + on maintainer request); every open Section-B item re-validated against the code, one interactive prompt per item: 142 keep open, decision stands — caveat recorded on the entry (the setup-contract 35–45 min pole includes the serial suite run, which pip caching does not shorten — the saving is install/download only) · 150 keep open, decision stands — mechanism verified feasible against the code (cli.py drain-time `_make_epub_bg` batching vs gui/worker.py's roadmap-136 bounded handoff; the CLI dispatch loop can reuse `launch_epub_job`/`EpubJobTracker` + a bounded semaphore). Implementation-order note unchanged (no decision changed); Last-reviewed line replaced per the capped convention (the previous round — items 146–149 add + Decide step — lives in this file). Docs-only — no behaviour change.
- docs: land three session learnings (2027-01-02) — AGENTS.md §Conventions gains the unmeasured-runtime-claims rule (answers about behaviour that cannot be measured at write time are inferences until live-validated — B111 lesson); AGENTS.md §Repo hygiene gains the scan-scope note (`test_repo_hygiene.py` covers tracked files only — clean forbidden tokens before `git add`); docs/dev/releases.md gains the lightweight-tags note (v3.x tags are lightweight; bare `git describe` under-reports to the last annotated tag — `version.py` uses `--tags` so `--version` is correct; use `git describe --tags` for manual checks). Docs-only — no behaviour change.
- docs: add roadmap items 151–152 + bug B114, decided (2027-01-02, one interactive prompt per item) — item 151 (real-rsync copy-back staging integration test: bare local directory spec in `--copy-back-stage` + the `-m integration` real-rsync test; the hermetic test monkeypatches `subprocess.run`, so the real rsync surface is never exercised end-to-end) · item 152 (configurable health-monitor load window: settings key, default 300 s unchanged — `LOAD_WINDOW_SECONDS` is hardcoded by the B113 fix; fleet-measured docker model-load window ~2–5 min) · B114 (`test_bounded_drain_abandons_worker_on_stop` flaky under `-n auto` load — failed 1 of 2 observed full runs, passes in isolation; the test races the 0.2 s drain grace against thread scheduling; fix now per the suite-infrastructure urgency rule). large-library-guide gains the measured cold-start load-window calibration (case-study fleet, sanctioned — measured values stay). Implementation-order note updated (open items: 142, 151, 152, 150); Last-reviewed line replaced. Docs-only — no behaviour change.
- fix: make the bounded-drain interrupt test deterministic (B114) — `test_bounded_drain_abandons_worker_on_stop` released the abandoned worker (`release.set()`) **before** its assertions, so the worker's live-conversion status write ("converted", run_state.py:324 — the roadmap-124 mid-run signal) raced the main thread's `load_progress` read asserting "pending"; under `-n auto` load the worker occasionally won (`assert 'converted' == 'pending'`, reproduced 6× under a 20-worker stress loop). Fix: release the worker only after every assertion has read its state (the worker stays blocked on `release.wait(2)` meanwhile, then finishes cleanly — no lingering thread; a failing assertion leaves the worker to its 2 s timeout, no hang). Verified: 0 failures under the same stress (was 6), full suite `-n auto` green, ruff + mypy (full scope) green. BUGS.md entry removed in this commit per the lifecycle rule. Test-only — no behaviour change.
- feat: CI pip caching for the manual setup-contract run (roadmap 142) — the `setup-python` step in `.github/workflows/setup-contract.yml` gains `cache: pip` + `cache-dependency-path: pyproject.toml`, so manual-run re-installs reuse cached wheels — an install-only saving (the 35–45 min pole's other half, the serial suite, still runs in full; the measured improvement awaits the next manual run). New docs-sync pin `test_setup_contract_caches_pip` keeps the cache from being dropped silently. Docs synced: long-running-commands.md (CI-timing note — saving phrased as pending measurement), testing.md + design.md (job descriptions). Item removed from the roadmap; order note updated (open items: 151, 152, 150); Last-landed pointer replaced. Workflow + test + docs.
- feat: real-rsync copy-back staging integration test + bare local directory spec in `--copy-back-stage` (roadmap 151) — `stage_remote` (pdfs_to_epub/copyback.py) now accepts a bare local directory path (no colon): rsync copies locally with the same exclusions + timeout; the local form is validated at the boundary (a missing directory is a clear ValueError, security.md). New `tests/test_copyback_integration.py` runs the full staging→merge flow with real rsync against a temp dir (opt-in `-m integration`; rsync is the only real dependency) — pinning the real rsync surface (argv list, trailing-slash normalisation, `*.lock`/`.checkpoint` exclusions) the hermetic tests cannot (they monkeypatch the subprocess seam). Hermetic tests updated: new `test_stage_remote_local_dir_spec` (local-form argv shape), `test_stage_remote_bad_specs` restructured (the no-colon spec is now valid — empty/`:remote`/`host:`/missing-directory remain errors). CLI help + validation message updated (long-form only; no internal item references); docs synced: README flag table + design.md §Copy-back flow. Item removed from the roadmap; order note updated (open items: 152, 150); Last-landed pointer replaced.

- docs: document incremental EPUB delivery during large runs — large-library-guide §7 gains an "Optional — incremental EPUB delivery" paragraph (an operational EPUB prebuild companion loop: polls the progress file, builds the EPUB for each `converted` book via the EPUB module, reads the run's `preserve_folders` so paths match the drain, drain skips existing EPUBs so nothing is rebuilt; detached launch, exits when the run's CLI is gone; quality.json gate optional); the "Zero EPUBs mid-run" troubleshooting bullet's planning note now offers both incremental options (smaller bands OR the prebuild companion → §7) and notes the EPUB count is no longer zero mid-run with it; fleet-management §6 expected-noise bullet gains the zero-EPUBs-mid-run observation + a pointer to the canonical home. Fleet-session docs edit under the user's docs-only exception (2027-01-02); operational practice — the CLI's two-phase batched delivery is unchanged (design.md untouched). Docs-only — no behaviour change.

- feat: configurable health-monitor load window (roadmap 152) — new settings key `health_load_window_seconds` (number ≥ 0, default 300.0 = the B113 `LOAD_WINDOW_SECONDS`; 0 disables the tolerance — the pre-B113 strict behaviour), validated like `max_hours` (invalid → default, never clamped), applied at `resolve_context` — the single run-context owner both frontends pass through, so one key covers CLI + GUI — via `server_health.set_load_window()` (defensive coercion: negatives clamp to 0; a module-level override, the run-wide-constant class like the liveness tracker / progress-hook globals). `ServerMonitor.check()` reads the effective window through `load_window_seconds()`. SCHEMA_VERSION 1→2 (`migrate_settings` converges older files). Tests: validation + default-shape (test_settings.py), resolve_context wiring pin (test_parse_settings_resolve_context.py), monitor override behaviour — 0 disables the tolerance, a widened window tolerates a 400 s-old sentinel past the 300 s default — and setter clamp (test_server_health.py). Docs synced: settings.md schema table + design.md guarded key list + design.md health-guard sections (the docs-sync pin covers the key list). Settings-only surface — no CLI flag, no GUI widget (the key is file-editable; the GUI's full-dict save/load round-trips it). Item removed from the roadmap; order note updated (open items: 150); Last-landed pointer replaced. Live-validation owed on the fleet (per-machine load times are the motivation) — recorded in docs/records/live-validation.md.

- docs: capture the fleet session's operational learnings in the agent skills — pdfs-to-epub-convert SKILL.md gains a two-phase run-shape bullet (the CLI converts every book's Markdown first and builds every EPUB at the drain; a zero EPUB count mid-run is expected; incremental delivery during a long run via the EPUB prebuild companion loop → large-library-guide §7); pdfs-to-epub-fleet SKILL.md gains a copy-back-over-a-flaky-mount bullet (move bytes over ssh when mount writes fail or sizes look padded; verify with sha256 computed over ssh, never mount stat) + an EPUB-prebuild companion-loop monitoring bullet (zero-EPUBs-mid-run is expected noise; reap companion processes by the worker-script name, not the loop wrapper — orphaned builds accumulate across relaunches) + the large-library-guide §7 canonical-pointer update (monitoring + incremental delivery). Skills remain operating summaries that link to the canonical homes rather than restate them; tests/test_skills.py frontmatter + body-length pins green. Fleet-session docs edit under the user's docs-only exception (2027-01-02); no new skill (existing task surfaces). Docs-only — no behaviour change.

- feat: per-book EPUB build option for the CLI — `--epub-inline` (roadmap 150) — the GUI's roadmap-136 bounded handoff ported to the CLI: with the flag on, the OCR worker's finally hands the book's final Markdown to a bounded launch path (`EPUB_BUILD_CONCURRENCY` semaphore — the constant moves to the shared `epub_jobs` module as the canonical home; `gui/worker.py` imports it) and launches the EPUB through the same `make_epub_bg` seam the drain uses, so the pandoc build overlaps the remaining books' OCR. `RunState._inline_epub` records the outcome ("launched" | "skipped" | "drain"), written by the worker and read by the drain after the join (the happens-before edge — the GUI's contract); `handle()`'s converted branch relaunches only when the outcome is not launched/skipped — the drain-time fallback preserves exactly-once for a handoff failure, a stop request observed at the bounded acquire (the worker re-checks the stop probe after acquiring), and the flag off. `RunConfig.epub_inline` (default False — drain-time batching unchanged, accuracy-first). Flag: long-form only (NO_SHORT pinned); gui_bridge mirror + CLI_ONLY_FLAGS entry (the GUI always hands off — the flag warns once and is ignored there); settings.md + user-guide.md CLI-only lists updated (the docs-sync pin covers them). Tests: 6 new in test_run_state.py — handoff launches once / no drain relaunch, default unchanged, overlap pinned by order recording (B's EPUB launches while A's OCR is in flight), handoff-failure fallback, exists-skip "skipped" outcome, stop-at-acquire deferral (thread-driven, blocking launches hold the slots). Docs synced: README flag table + design.md §Overview run-level shape + §Two-phase execution (new inline-handoff paragraph + boundary-2 update). Item removed from the roadmap; order note updated (open items: none — the backlog is empty); Last-landed pointer replaced. Live-validation owed on a fleet band — recorded in docs/records/live-validation.md.

- docs: add roadmap items 153–154 (copy-back post-copy verification; surface per-book strict-epubcheck failures), decided (2027-01-02, fleet-operations session at the maintainer's request) — item 153 (3/10, [agent-led]: verify each copied deliverable against its source — sha256 + size — report mismatched books for re-run, the merge stays idempotent; motivated by the 2027-01-02 83-book copy-back over a macfuse mount needing 8 manual byte-exact ssh re-runs after EPERM write failures + stat-padding artifacts; `copyback.py` has no verify today) · item 154 (4/10, [live-validate]: record each book's `--strict-epub` validation errors in a structured surface — progress sidecar / run summary / quality flag — so operators triage without grepping logs; motivated by 3 books failing strict epubcheck on 2027-01-02, triaged via the prebuild log; verify the current reporting surface first, B24 lesson). Implementation-order note updated (open items: 153, 154, 150 — difficulty order). Fleet-session docs edit under the user's docs-only exception. Docs-only — no behaviour change.

- docs: surface the fleet-status non-empty EPUB count in the user docs + fleet skill (2027-01-02, fleet-operations session) — `fleet-status.sh` now reports `EPUBS_NONEMPTY` (non-empty EPUBs = the actual Markdown→EPUB conversions; empty files are failed builds) per host and in the summary, so a watchdog judges deliverables by real conversions, not raw file counts (pinned by tests/test_fleet_status.py — new empty-EPUB exclusion test; external `~/fleet` tooling, not repo-tracked). large-library-guide §7 "Aggregated fleet status" gains the full statement (canonical home); fleet-management §6 "The watchdog itself" gains a focused pointer (the tick report carries per-host non-empty EPUB + copy-back counts); the fleet SKILL.md monitoring section gains a one-line operating detail. One-canonical-home respected — stated in full once, pointed to elsewhere. Fleet-session docs edit under the user's docs-only exception. Docs-only — no behaviour change.

- feat: copy-back post-copy verification (roadmap 153) — every copied book is verified byte-for-byte immediately after its overlay: `verify_copies` in pdfs_to_epub/copyback.py compares size first (a stat mismatch ends the comparison — the flaky-mount stat-padding shape), then a streamed sha256 of both files in MiB chunks (a large EPUB never loads whole); placement mirrors `copy_book` exactly (subdirs recursive, `.epub`/`.md` at their renamed destinations under the match resolver), and any OSError reads as a mismatch, never a crash. A mismatch keeps the book UNMERGED — no done mark, so the resume does not honour a copy the flaky mount corrupted (the 2027-01-02 83-book copy-back shape: EPERM write failures + stat-padding over a macfuse mount needed 8 manual ssh re-runs); the mismatched files are reported per book and counted under `verify_failed` (the summary dict gains `verify_failed` + `verify_detail` — both flow through the existing `--json`/emit surface); the re-run is the fix path (the overlay overwrites in place, so the merge stays idempotent). Always on the copy path — no new flag (the cost is one streamed hash pass per copied byte at copy time; accuracy-first). Exit contract unchanged: verify failures are reported, not errors (exit 0, same as unresolved). Tests: 3 new in tests/test_copyback.py — verify_copies clean copy; content (same-size)/size/missing-destination mismatches incl. renamed + subdir placement; run_copy_back verify-failure stays unmerged + the re-run recovery path (corruption lifted → re-copy verifies clean → merges, idempotent). Docs synced: README `--copy-back` row, design.md §Copy-back flow, testing.md inventory row, fleet-management §4 + large-library-guide copy-back prose. Item removed from the roadmap; order note updated (open items: 154); Last-landed pointer replaced. Note: this branch carries the conversion session's three unpushed docs commits (365bda7 / 944a9ac / 374d115) — item 153 was recorded there, so the tick + removal needs their content on the branch; the squash-merge lands everything, and their local main rebases to empty afterwards. Live-validation owed against a flaky mount (the fleet's macfuse band) — recorded in docs/records/live-validation.md.

- docs: add roadmap items 155–159 (2027-01-02, user interactive prompt — every suggested candidate except the scheduled setup-contract revisit) — item 155 (2/10, [agent-led]: in-repo live-validation ledger — `docs/records/live-validation.md` lists each owed live-validation with its trigger condition and due date, cross-referenced from the originating entry's Decision line; motivation: the owed validations currently live only in the external fleet handoff log, invisible from a clean clone) · item 156 (4/10, [agent-led]: run-summary sidecar — one machine-readable `.run-summary.json` per run: converted/failed/deferred/skipped counts, EPUB outcomes incl. `--epub-inline` handoff results, copy-back verify failures, per-book `--strict-epub` errors; SUBSUMES item 154's slice — the 154-vs-156 decision is owed before implementing either) · item 157 (2/10, [live-validate]: bounded auto re-copy on verify failure — follow-up to 153: retry the copy once in-run on a mismatch, report only if the retry also fails; the in-run-retry vs report-and-re-run trade-off is decided at implementation; live-validate against a flaky mount first) · item 158 (3/10, [agent-led]: failure-reason classification — structured failure cause per failed book in the progress file; pairs with 156) · item 159 (2/10, [agent-led]: copy-back defaults in settings — `copy_back` settings keys for output/library roots, resolver, layout; CLI flags still win, precedence unchanged). Implementation-order note updated (open items: 155, 157, 159, 158, 154, 156 — difficulty order, ties by item number; 156 subsumes 154's slice). Docs-only — no behaviour change.

- fix: make the stop-at-acquire inline-EPUB test deterministic (B115) — `test_epub_inline_stop_at_acquire_defers_to_drain` raced two orderings: the dispatch loop's `is_stopped()` probe (run_state.py:850) could observe the stop before book c's dispatch (the loop breaks, c never earns an outcome entry — KeyError, CI run 53307841371 on PR #96), and c's handoff could race b's for the second EPUB slot under scheduling inversion. Fix: book c's test conversion now waits until b's handoff has recorded its slot (`make-b`) before converting, and the test waits for c's conversion record (`conv-c`) before setting the stop — the loop probe and the slot ordering are both deterministic; the pinned behaviour is unchanged (a/b "launched", c "drain", the drain launches c exactly once). Verified: 0 failures under a 30-run stress loop (was intermittent under `-n auto` load in CI). BUGS.md entry removed in this commit per the lifecycle rule (recorded record-first in the preceding commit). Test-only — no behaviour change.

- docs: add the in-repo live-validation ledger (roadmap 155) — new docs/records/live-validation.md is the canonical home for owed live-validations: each entry carries the origin, what the validation must confirm, the owed date, the trigger condition, and how to validate; completed entries are pruned at the next release (anti-bloat convention — the outcome folds into the originating CHANGELOG entry if material). Four validations recorded at creation: B113 (the next docker cold start), roadmap 152 (the fleet load window — same cold-start trigger), roadmap 150 (`--epub-inline` on a fleet band), roadmap 153 (the flaky-mount copy-back). Motivation: the owed validations lived only in the external fleet handoff log (`~/fleet` — personal state, outside the product repo), invisible from a clean clone; the repo ships product-only (AGENTS.md §Repo hygiene). The originating CHANGELOG entries (B113, 150, 152, 153) gain pointer cross-references; docs/index.md gains the entry (Records and backlog) + a new docs-sync pin (`test_every_doc_is_indexed`) fails any future doc added without an index entry. Item removed from the roadmap; order note updated (open items: 157, 159, 158, 154, 156); Last-landed pointer replaced. Docs + test — no behaviour change.

- feat: bounded auto re-copy on copy-back verify failure (roadmap 157) — a verify mismatch (roadmap 153) now triggers one bounded in-run re-copy and re-verify before reporting: transient mount failures (an EPERM write blip, a stat-padding artifact) usually clear on a second pass, healing the book in-run instead of requiring a re-run; a second failure reports as before (`verify failed after retry`, the verify_failed count, verify_detail) and the book stays unmerged — the re-run remains the fallback path, and a persistently broken mount fails both passes (one retry, never a loop). The done mark stays gated on verification (accuracy-first unchanged); the merge stays idempotent. Decision recorded (the item's implementation-time trade-off): in-run retry chosen over report-only — the retry is best-effort healing that cannot weaken the contract. Tests: 1 new (transient failure healed by the retry — the first copy corrupts, the retry copies cleanly, the book merges without a re-run); the existing verify-failure test now covers the retry-also-fails path (docstring updated). Docs synced: README `--copy-back` row, design.md §Copy-back flow, testing.md inventory row. Item removed from the roadmap; order note updated (open items: 159, 158, 154, 156); Last-landed pointer replaced. Live-validation owed: the retry's value on the flaky-mount band (153's owed validation covers the same trigger).

- docs: correct stale "restarts from scratch" resume claims — roadmap 97's mid-book checkpointing (25-page chunks, per-page fragments) superseded them: an interrupted book continues from its furthest completed page, so at most the partial chunk is redone (large-library-guide §7, fleet-management §5, power-cut.md — aligned with design.md §CLI-specific design "Mid-book checkpointing" and the B106 drain wording already in the guides); large-library-guide §7's incremental-delivery paragraph now names `--epub-inline` (roadmap 150) as the launch-time flag the companion loop predates (the companion remains the way to add progressive delivery to a run already in flight), and the fleet SKILL.md points to it. Found during the fleet docs audit at the maintainer's request; verified against the `surya_worker.py` checkpoint code, not docs. Docs-only — no behaviour change. Fleet-session docs edit under the user's docs-only exception.

- docs: record bug B116 (High) — a native heap abort kills the production CLI mid-band with `--epub-inline` on the Mac mini: two identical SIGABRT crashes on 2027-01-02 (~20–24 s after fast-path book completions; faulting thread libsystem_kernel → libsystem_pthread → libsystem_c → libsystem_malloc ×2 — a native heap abort, no Python traceback; completion marks persisted in both, no lost work; not deterministic). Recorded record-first per the fleet-operations session's request; investigation first — a `PYTHONFAULTHANDLER=1` diagnostic pins the abort site before any fix decision; Mac mini auto-restart held pending the diagnosis. Docs-only — no behaviour change.

- feat: copy-back defaults in settings (roadmap 159) — the `copy_back_output` / `copy_back_library` / `copy_back_resolver` / `copy_back_layout` settings keys supply the stable deployment values (production output root, library root, resolver, layout) so scheduled `--copy-back` invocations stop repeating the flags: empty string = unset (the CLI built-ins apply), resolver/layout are closed choices (invalid → unset), roots are stripped strings (non-string → unset). Precedence unchanged — CLI flag > settings key (the copy-back flags carry no env vars); the source/stage stay arguments (per-run, per-host values). The missing-output/library error names the settings keys as the alternative source. Settings schema v3 (migrate_settings converges older files). Tests: settings shape extended + closed-choice/round-trip test; 3 new CLI tests (settings supply the roots/resolver/layout; the match resolver via settings; CLI flags beat settings — decoy roots untouched); the validation-conflict test's missing-output case is now hermetic via a minimal --settings file and pins the settings-keys error wording. Docs synced: README flag rows, design.md key list + §Copy-back flow, settings.md schema table, fleet-management.md copy-back section, testing.md inventory rows. Item removed from the roadmap; order note updated (open items: 158, 154, 156); Last-landed pointer replaced.
- fix: serialize every pypdfium2 session behind one module-level lock (B116) — the production CLI died with a native heap SIGABRT mid-band (~20–24 s after fast-path completions; the faulthandler diagnostic pinned the shape: two worker threads inside PDFium at once — an in-flight born-digital probe racing the inline handoff's cover rasterisation under `--epub-inline`). Fix: `pdfs_to_epub/pdfium.py` — a re-entrant module-level lock (`pdfium_lock()`); every pypdfium2 session now runs under it: the cover render (`cover_image`, `rasterize_page`), the born-digital probe (`probe_pages`, `extract_text`), the consensus-gate render, the block-image extractor, and the metadata/page-count/page-height/structure probes — the whole class (any two concurrent PDFium uses at any `--jobs` value), not just the demonstrated pair. Nested sessions (the consensus gate and the cover delegate through `rasterize_page`) re-acquire safely (RLock). The serialized surface is small (probes + renders — OCR itself is a subprocess), so wall-time cost is negligible; accuracy-first unchanged. Tests: new `tests/test_pdfium.py` — exclusivity across threads, re-entrancy (hang-safe), direct `rasterize_page` serialization, and 8 concurrent site+probe crash-shape pins against a recording fake pypdfium2 (regression-sensitive: the overlap assertion fires with the lock neutered). BUGS.md entry removed in this commit per the lifecycle rule (recorded record-first in 38e350b). Live-validation owed: a fleet band with `--epub-inline` completes with zero SIGABRT (faulthandler stays on) — recorded in docs/records/live-validation.md. Docs synced: design.md §Overview (PDFium serialization), testing.md inventory row. Fix direction (fleet-operations session's question): serialize (option 1) chosen over isolating the cover render into a separate process — the lock fixes the class, not just the instance, with the smallest diff.
- docs: add roadmap items 160–166 (2027-01-02, user interactive prompt — conversion-session review) — item 160 (2/10, [live-validate]: disk-space preflight — estimate the output footprint before OCR and compare against the output volume's free space; `shutil.disk_usage` appears nowhere in the codebase today; an `--check` free-space line is the natural surface) · item 161 (2/10, [agent-led]: progress-file schema versioning — `schema_version` + `migrate_progress()` on load, the settings `migrate_settings` precedent; legacy shapes are handled ad hoc per field today, e.g. `page_counts` accepts `<int>` or dict) · item 162 (3/10, [agent-led]: content-identity dedupe — `--dedupe` converts once per content fingerprint (`content_fingerprint` serves the inbox quarantine only today), duplicates marked done with a note; off by default, accuracy-first) · item 163 (5/10, [agent-led]: PDFium document-handle reuse across stages — a per-book document cache removes the ~6 re-opens per book now serialized under B116's lock; evaluate-first, item 166's measurement is the evidence base) · item 164 (2/10, [agent-led]: faulthandler on by default in the CLI — `faulthandler.enable()` at the entry point so native crashes self-dump without host-side setup; B116 needed `PYTHONFAULTHANDLER=1` added host-side mid-diagnosis) · item 165 (2/10, [agent-led]: static pin — an AST scan over `pdfs_to_epub/` fails the suite when a new pypdfium2 site appears without a `pdfium_lock()` wrapper; B116's fix is class-wide by hand, the docs-sync pin precedent applied to the lock invariant) · item 166 (2/10, [live-validate]: measure PDFium lock contention — a benchmark-row field or timing harness validates B116's unmeasured "wall-time cost is negligible" claim (B111 lesson) and feeds item 163's evaluate step). Implementation-order note updated (open items: 160, 161, 164, 165, 166, 158, 162, 154, 156, 163 — difficulty order) and trimmed to live constraints per its own rule — the landed-item history annotations (103/104/106/107/108/110/112–116/118–121/123) removed; the done record stays CHANGELOG.md (doc drift fixed directly per AGENTS.md §Docs maintenance). New shared-file constraint recorded: 158 + 162 both touch `progress.py`. Docs-only — no behaviour change.
- fix: copy-back staging keeps the leading slash of an absolute remote path (B117) — `stage_remote` built the rsync source with `remote.strip('/')`, which removed leading slashes too: the documented `HOST:/abs/path` form mangled to a home-relative source (`alias:/home/user/share` → `alias:home/user/share/`, resolved under the remote user's home), while the home-relative form worked (strip was a no-op there). Fix: `remote.rstrip('/')` — trailing slashes still normalise to the contents form, leading slashes survive, the empty-remote validation is unchanged (`host:/` still raises). Found by the fleet session's copy-back run (2027-01-02, handoff log — routed to dev); verified against the code before recording. Tests: new `test_stage_remote_absolute_remote_path_keeps_leading_slash` — the absolute form keeps its leading slash (with and without an input trailing slash), the home-relative form unchanged; the existing argv-shape / local-dir / bad-spec tests pin the unchanged surface. BUGS.md entry removed in this commit per the lifecycle rule (recorded record-first in 7793fd5). Docs: no doc restated the slash behaviour — the CLI help `HOST:REMOTE_DIR|PATH` is now accurate for absolute paths; no sync needed. Gates: ruff + mypy (full scope) + full suite green.
- docs: switch the implementation-order axis to production importance (2027-01-02, user decision) — §Implementation order now orders Section B by production importance (the fleet production process is the product's real use — order by the value each item delivers to it), difficulty as the tiebreak among equal-importance items, Decision-line sequencing constraints overriding both axes; the difficulty-order rule was a risk-minimisation heuristic that fits an interactive tool, not a production fleet. Section B order note rewritten to the new ordering (156 first — the observability foundation; then 158, 160, 164, 154, 162, 165, 166, 161, 163). AGENTS.md §Roadmap discipline one-liner synced. Docs-only — no behaviour change.
- docs: roadmap triage pass (2027-01-02, on maintainer request) — every open Section-B item re-validated against the code, one interactive prompt per item in file order (154/156/158/160/161/162/163/164/165/166): 154 merge into 156 — the per-book strict-epub errors surface rides in the run-summary sidecar; 154 closes as subsumed in 156's landing commit (Decision line updated on the entry) · 156/158/160/161/162/163/164/165/166 keep open, decisions stand unchanged. Implementation-order note updated (154 removed from the sequence — merged into 156; the production-importance order otherwise stands, switched the same day by user decision). Last-reviewed line replaced per the capped convention. B118 recorded in BUGS.md §D Low (the --copy-back-marker history-preservation promise fails for legacy plain-string timestamp entries — _read_all drops non-dict entries on read; decision: fix the docs, not the behaviour). Docs-only — no behaviour change.
- docs: dev-process rules from the 2027-01-02 session lessons — testing.md §Rules gains "every documented form of a user-supplied value has a pinned test" (B117 lesson — the --copy-back-stage absolute form was documented but untested, so the strip bug survived to a production run); the AGENTS.md docs-audit checklist item 6 extends the aspirational-wording check to code comments that promise behaviour (B118 lesson — a merge comment promised history-preservation the progress reader's shape contract silently broke). Also records the same-day hygiene token cleanup (6496192 — the B118 BUGS.md entry carried a machine nickname; the hygiene pin caught it, as designed) and the gate lesson: the triage commit's gate piped pytest through tail, masking its exit code so a red suite committed — the large-library-guide §11 "verify CI claims / exit codes get masked by pipes" lesson recurring; the rerun confirmed one persistent failure (the hygiene test) and one non-reproducing failure (inference: a parallel-load flake; no BUGS entry owed unless it recurs). Docs-only — no behaviour change.
- docs: fleet-process procedures from the 2027-01-02 session lessons (large-library-guide) — §10 "Verify, don't assume" gains "a fleet finding is a hypothesis, not a decision" (re-verify against the code before acting on a routed finding; B118's proposed fix was mechanically wrong — verification turned it into a docs-only fix; B117/B118 both found by production fleet runs, routed via the handoff log). §6 gains the verified two-phase copy-back merge procedure (dry-run plan → production run matching it exactly → byte-exact sha256 spot-check → done-mark count delta; the 2027-01-02 production merge ran this shape: 116 merge / 88 skip / 0 unresolved, done 155 → 271). §7 gains the hold-condition live-validation pattern (keep a mitigated configuration until a stated release condition is met; record mitigation + pid + crash-free window + release condition in the handoff log — the B116 fleet validation shape). Docs-only — no behaviour change.
- fix: copy-back marker help and merge comment state the real timestamp shape contract (B118) — the `--copy-back-marker` help, the README flag row, and the merge comment promised "an existing marker is kept — the book's real history wins" unconditionally, but `_read_all` keeps only dict timestamp entries: a legacy plain-string entry is dropped on read, so its history is lost and the marker applies via a fresh dict. Per the recorded decision, fix the docs, not the behaviour (the dict-only shape contract is intended; graceful promotion rejected as disproportionate): the merge comment, the CLI help, and the README row now state the contract — an existing dict entry's `created_at` wins; a legacy plain-string entry is dropped on read (informational only; the done-status gate decides skip/merge). Tests: new test_run_copy_back_legacy_string_timestamp_replaced_by_marker pins the documented behaviour (string entry replaced by the marker dict; the done mark lands); the existing dict-preservation test pins the unchanged case. BUGS.md entry removed per the lifecycle rule (recorded record-first in BUGS.md earlier the same day). Gates: ruff + mypy (full scope) + full suite green.

## v3.15.0 — tagged v3.15.0 (main) (2027-01-02)

- docs: remove the stale `[x]` entries B109/B110/B111 from BUGS.md — all three landed on their fix branches with their CHANGELOG fix lines as the durable record, but the in-tree entries were never removed (the lifecycle rule is "tick **and** remove in the same commit"; §C/§D now read `(empty)`, the §A precedent). Found during the overnight batch's docs pass. Docs-only — no behaviour change.

- feat: per-machine jobs recommendation from benchmark history (roadmap 148) — evaluation first, per the item's Decision: the history carries per-machine `jobs` variants on exactly one machine today (the AMD desktop: jobs=1 1281.3 s → jobs=2 988.7 s → jobs=4 768.3 s on the same 6-book corpus and version, monotonically improving); the other four machine records predate the `jobs` field (roadmap 137) and will populate as `--jobs-sweep` runs accumulate. Finding: the recommendation-line mechanism is supported (it fires only where the machine's own history has ≥2 measured variants); a settings default is not (single-machine evidence, and the serial default stays per the roadmap-119 stance) — implemented the line, no settings key. `benchlog.jobs_recommendation` is a pure function over history rows: candidates are this machine's rows (exact hostname match, the identity build_row stamps) with int `jobs` ≥ 1, positive wall time, and positive pdfs; wall times only compare within one corpus size — the most frequent pdfs count wins, ties break to the smaller corpus (deterministic over row order) — so a `--jobs-sweep` over the same corpus wins over unrelated runs; the jobs value with the lowest mean wall time (averaged over iterations) is recommended when ≥2 distinct variants were measured and it differs from the current value. Guidance, never a clamp (the roadmap-119 stance: measured data informs, it does not switch) — the message names both means and states that this run uses the current value; silent on thin history, one variant, or current-already-best. Both front ends surface it at the roadmap-140 oversubscription seam: the CLI via stderr (explicit `--benchmark` PATH wins over the auto-resolved history — the same resolve as the write side) and the GUI worker via its log seam (shared resolve with the worker's output dir); best-effort both sides (a history problem is silent, never fatal). Tests: tests/test_benchlog.py (+7 — best-variant pick with iteration averaging + the message shape, silent when the current value is already best, silent on thin/other-machine-only history, the corpus guard (majority corpus wins; tie → smaller corpus), unmeasured current value, malformed rows ignored, CLI end-to-end fires with `--benchmark` and stays silent at the measured best) + tests/test_gui_worker.py (+1 — the worker fires with a scripted history and the book converts either way, silent at the measured best). design.md §Overview pool paragraph + settings.md `jobs` row document the mechanism. Roadmap item 148 removed. Gates: ruff + mypy (full scope) + full suite green.

- fix: NVIDIA driver-file fallback reports the vendor string, not the raw device content (B112) — `detect_gpu_vendor`'s last-resort fallback read `/proc/driver/nvidia/gpu` and returned its content verbatim (the device line), so every downstream `vendor == "nvidia"` comparison failed (`gpu_enabled`, the ggml backend-lib priority, the benchmark fingerprint, the surya backend auto-selection) and the GPU was silently treated as absent on a machine with the NVIDIA kernel driver loaded but no nvidia-smi/nvcc on PATH. The fallback now returns "nvidia" on driver presence — mirroring env.sh's `/proc/driver/nvidia/version` presence check (`scripts/lib/env.sh` lines 52/244 precedent) — and the model name stays unprobeable without the CLI (`detect_gpu_vendor_and_name` already reports "NVIDIA GPU" for this vendor-known/no-tool case). Tests: tests/test_hardware.py — the fallback pin rewritten to the vendor string (driver version file present → "nvidia"; absent → "unknown"; the test-overridable `_NVIDIA_DRIVER_VERSION_FILE` root, the `_ACPI_DEVICE_ROOT` pattern). BUGS entry recorded in the docs commit + removed in the fix commit; the CHANGELOG fix line is the durable record. Gates: ruff + mypy + full suite green.

- test: coverage floor 85 → 90 (roadmap 149) — the floor ratcheted 60 → 75 (roadmap 31) → 85 (roadmap 112) on measured-minus-margin; this pass closed the gap with behaviour-pinning tests and moved the floor to measured-minus-margin again (measured 92% locally, 1595 tests; the 90 floor keeps a 2-point safety margin). ~500 statements covered across the hermetic surface, all faked/no-GPU: tests/test_run_state.py (+7 — handle()'s skipped branches with both deliverables / EPUB-only rebuild, the worker-died synthesised failure, the worker-exception seam, the B106 stop-at-semaphore slot release, the heartbeat emission-swallow, the drain flush-failure tolerance); tests/test_epub_jobs.py NEW (kill_all exited/live/poll-raising outcome shapes + consumption, _kill_proc None/raise tolerance, _wait_one_job cancel/timeout/finished/late-poll, _backoff_wait cancel-interruptible wait, wait_all timeout + B106 stop aborts with reap-failure tolerance, make_epub_job argv shape — strict-epub only when requested, --cover only when the file exists, the warn-only hook's OSError branch); tests/test_metadata.py (+1 — the extract_pdf_meta shim prints YAML front matter between --- fences); tests/test_pipeline_paths.py (+4 — cli_main numeric validation errors, --detect/--settings modes, --list error branches, --pdf mode success/failure + every usage refusal; the stale test_pipeline_stub.py docstring pointer corrected to the real surfaces); tests/test_settings.py (+10 — the repo-checkout settings fallback + stray-file guard, the _LazySettingsFile path protocol, corrupt-file defaults on load/cli-json/_read_raw, save/_write_raw failure swallow, explicit_parallel non-dict None, resolve_context settings fallback, migrate_settings drop-unknown + file-only version stamp + idempotence); tests/test_surya_subprocess.py NEW (the OCR process seams — _run_ocr_subprocess success drain + reader-thread failure tolerance + deadline timeout kills the group + health-verdict ServerUnhealthy + unstartable None, kill helpers' killpg-with-fallback semantics, surya_ocr_path lookup order, ensure_surya_ocr delegation, _save_checkpoint manifest-write failure (fragments survive), run_surya_single failure shapes (unhealthy-server deferral, None OCR result, missing/corrupt results.json, empty Markdown, md write failure) + page-mode recording + quality-write/progress-cb tolerances, SuryaBackend availability/run delegation, _auto_parallel delegation, process_batch sequential collect, the __main__ CLI block via runpy — success/failure/validation exits); tests/test_hardware.py (+3 cgroup + 15 probe-path pins — detect_vram_mb probe chain (nvidia-smi MB parse + malformed fall-through, amdsmi bytes→MiB, macOS hw.memsize ValueError), detect_cpu_cores cgroup-failure degrade, detect_ram_mb macOS-unparsable + probe-failure, detect_cpu_model read-failure, detect_gpu_vendor CLI precedence + the driver-file fallback (pinning B112's current raw-content behaviour until its fix lands), detect_gpu_vendor_and_name all vendor/name paths, _macos_gpu_chip absent tool, _cgroup_self_path unreadable root, v2 zero-period None, v1 unreadable quota/limit files + outer seam, detect_npu/detect_mlx probe failures, auto_parallel low-RAM tiers, the hardware __main__ JSON entry, detect_arch uname-raise fallback chain, _backend_lib_priority per-vendor, _find_lib search roots (non-dir skip, match, raising-walk tolerance), gpu_backend_lib first-resolve + all-miss None); tests/test_epub_build.py NEW (pandoc retry classification — deterministic reported once without retry, transient retried with the linear backoff, timeout/missing/generic-error failure shapes, the strict-epub epubcheck gate + probe-raise tolerance, the __main__ CLI block via runpy — validation/success/failure exits); tests/test_pipeline_stages.py NEW (the pipeline stage/orchestrator failure seams — run_pipeline handled-failure counting + auto-detect, run_full_pipeline deferral / un-creatable output dir / metadata-error surfacing, process_pdf failed/deferred/metadata paths, run_single_pdf ServerUnhealthy propagation, _backend default resolution, resolve_output_dir containment guard, cover_for resolve fallback, cli_main help/list-refusal branches, the __main__ entry via runpy). CI hardening (same item, run 53239110022): the runpy CLI test's Popen patch uses a subscriptable class stand-in — the module's `subprocess.Popen[str]` annotation evaluates eagerly on Python < 3.14 (PEP 649 defers annotation evaluation only from 3.14), so a lambda patch raised TypeError at module-execution time on the py3.10/py3.12 CI legs while the local 3.14 suite stayed green; the `_subscriptable_popen` helper carries the lesson. The CI coverage floor moved 85 → 90 in .github/workflows/ci.yml (the ratchet comment records the measured 92% at 1595 tests); AGENTS.md + testing.md coverage-floor text synced; testing.md layout table gained the three new test files + test_pipeline_stages.py (docs-sync pin satisfied). Roadmap item 149 removed. Gates: ruff + mypy (full scope) + full suite green.

- feat: GUI plain-markdown repair option — mode-gated checkbox in the repair dialog (roadmap 147) — completes the product surface of roadmap 135: 135 shipped `--plain-markdown` CLI-only and the GUI repair dialog rode the default, so hand-written notes lost genuine `**bold**` to the emphasis-escape pass in the GUI. The dialog gains a "Plain Markdown repair" checkbox (markdown repair mode only — disabled under EPUB and Undo modes, mirroring the CLI modifier semantics where the flag applies with `--fix-markdown` only; default off, transient per-run state per the item-42/62 precedent — not a settings key), threaded through `RepairWorker` (a `plain_markdown` keyword, the markdown dispatch only — the other modes never receive it) to `repair.run_fix_markdown` (the runner keyword exists since 135 — plumbing only, no new dependency). The bridge's CLI_ONLY_FLAGS entry stays (the flag remains CLI-only in the mirror parser — the dialog knob is not driven by a launch-time CLI flag; the stale "no surface change" comment updated). Tests: tests/test_gui_widgets.py — the mode-toggle pin extended (default off; enabled under Markdown mode only; EPUB/Undo modes gate it off; the accessor reflects the checkbox); tests/test_gui_worker.py — end-to-end contrast on the real runner (plain_markdown=True keeps `**bold**` raw; the default pass escapes the same content — pins the threading end-to-end). user-guide GUI repair section + design.md (the 135 modifier mentions ×2 + the repair-surface enumeration) + testing.md (worker test-surface row, the manual GUI checklist) synced; the testing.md widget-test count 64→73 corrected (drift since 2026-12-26, found in this pass). Roadmap item 147 removed. Gates: ruff + mypy + full suite green.

- fix: heartbeat `queued` no longer double-counts drain-side skips (B109) — `_Heartbeat._emit_line` subtracted `st.skipped` alongside `len(st._handle_jobs)`, but `st.skipped` conflates two families: the dispatch-side inline done-skip (never dispatched; needs the subtraction) and the `handle()`-side skips in the drain branches (dispatched; already subtracted via `len(_handle_jobs)`) — the second family was subtracted twice, so a heartbeat firing during/after the drain read `queued` low by the drain-side skip count. The queued formula now subtracts a dedicated dispatch-side counter (`state.dispatch_skipped`, incremented at the inline done-skip site) instead of `st.skipped`; `st.skipped` stays the total for the summary/completed formula, and each family counts exactly once at every beat. Supersedes the drafted decision's drain-side-counter + derived subtraction with a direct dispatch-side counter (cleaner; robust against future handle() branches). Observability-only (no gating consumer). Tests: tests/test_run_state.py — the B103 resume-skip pin updated to the dispatch-side counter (its done-skip is dispatch-side; queued 0 / ETA 0.0h assertions unchanged), plus a new pin: a drain-side skip flip leaves `queued` identical before/after (4 − 1 dispatched − 1 dispatch-side skip). BUGS entry ticked + Decision updated in the fix commit; the CHANGELOG fix line is the durable record. Gates: ruff + mypy + full suite green.

- fix: docker-runtime servers cold-start instead of deferring against their stale sentinel (B111) — `server_health_check`'s B105 stale-sentinel escape requires an INT dead pid, but the docker runtime never records a host pid (the sentinel carries `pid: null` — the container's pid lives in its own namespace), so a stale docker sentinel that fails the probe twice fell through to DEFER and the cold-start spawn that would overwrite the record never fired: every OCR run on a docker-runtime host after the server exits between runs deferred its first book(s) (live observation: a highcap pass on the docker-runtime host deferred pre-dispatch, "pid unknown"). A pid-null sentinel now reads as a cold start when `runtime == "docker"` — scoped to the runtime that never records a host pid; a pid-null record on any other runtime keeps the defer (conservative boundary), and the external-URL gate stays (no local spawn to fall back to). Tests: tests/test_server_health.py — pid-null + docker → cold start (the observed sentinel shape); pid-null non-docker → defer (the boundary); the dead-int-pid and live-pid behaviours keep their B105 pins. BUGS entry recorded + landed in the fix commit; the CHANGELOG fix line is the durable record. Gates: ruff + mypy + full suite green.

- feat: GUI overall bar driven by the live completion feed under jobs>1 (roadmap 146) — 145 made the ETA label live but the overall bar stayed drain-driven: under jobs>1 with no resume-skips the bar sat at 0 until the drain jumped it, while the ETA label could meanwhile read a partial count — one feed, two truths on screen. `_on_completion_tick` now also advances the bar under jobs>1 (`max` with the current drain-driven value, so a lagging or out-of-order tick never regresses it), and `_on_progress` (the drain-driven setter) takes the `max` with the live count instead of an unconditional set — the worker's `finally` bumps `live_done` at every completion, so mid-run the live feed leads and the drain's `completed` lags; the unconditional set was regressing the bar as the drain caught up. Neither the ETA nor the bar regresses now. jobs = 1 unchanged (drain-driven bar, rolling-average ETA — the recorded Decision of 145 governs both surfaces); `file_done` and dispatch order stay drain-driven. Tests: tests/test_gui_widgets.py — the bar advances from the tick under jobs>1 + the jobs=1 bar untouched (extends the 145 handler pin), a lagging tick never regresses an ahead drain-driven bar, a lagging drain emission never regresses an ahead live bar + jobs=1 sets directly. design.md GUI pseudocode (overall bar + ETA bullet, live-completion-feed bullet) + the Progress-tracking ETA bullet and user-guide GUI progress prose synced. Roadmap item 146 removed. [live-validate] — covered by the 145 live-validation ride (a jobs>1 run observing the live feed); the hermetic pins stand regardless.

- fix: inbox observation-window tests hardened against the watch-establishment race (B110) — both arrival tests delivered a single PDF drop at +0.3 s inside a 1.5 s window; the watchdog path's `observer.start()` establishes the inotify watch asynchronously, so under CI load the drop can land before the watch exists and its single event is lost (`seen` read 0 — the py3.12 CI leg of run 53226715830; the test passes locally 3/3). The polling fallback test shared the single-drop shape (a thread delayed past the deadline reads 0 too). Both helpers now repeat the drop five times through the window (every 0.25 s, last drop ~1.25 s) so any watch establishment or poll cycle catches one; the assertion stays `seen >= 1` — the contract is unchanged, only the test shape is hardened. BUGS.md item removed in the same commit (the CHANGELOG is the durable record).

- docs: roadmap triage pass 2027-01-02 — added items 146–149 from the roadmap-145 post-landing review and ran the Decide step for each (one interactive prompt per item): 146 implement as drafted — drive the GUI's overall bar from the live completion feed under jobs>1 (monotonic max vs drain-driven values; jobs=1 unchanged per 145's Decision) · 147 implement, mode-gated — GUI plain-markdown repair checkbox (markdown repair mode only, default off, threaded to run_fix_markdown; mirrors 135's modifier semantics) · 148 evaluate first as drafted — per-machine jobs recommendation from benchmark history (confirm per-machine variant coverage, then choose the mechanism — recommendation line first, opt-in settings key only if the data supports it; serial default stays) · 149 implement as drafted — coverage-floor ratchet 85→90 (measured 87% at 1492 tests today; close the 4-point gap with behaviour-pinning tests, ratchet only at measured-minus-margin). Items 128/142 carry their 2027-01-01 decisions unchanged. Implementation-order note updated (6 open); Last-reviewed line replaced.

- feat: progressive ETA under jobs>1 via a live completion feed (roadmap 145) — the join-all-then-drain-all result template (the GUI worker and the CLI's `run_conversion` share the shape) fires the drain-driven signals only at the final drain, so under cross-PDF parallelism the roadmap-138 throughput ETA showed "—" for the whole of a pure-OCR run (live observation, m1: jobs=2, 6 small books, the done counter stayed 0 across all 80 samples and jumped to 6 at the final sample). Completion-count feed, separate from the result drain — each front end's dispatch point owns a shared counter every completion advances: the CLI's `RunState.live_completed` (a set the worker adds to at completion, any outcome, after the semaphore release — the bench recorder's contract; `handle()`'s skipped branches discard the key when they flip the book into `skipped`, so every book counts exactly once — the live-converted flip precedent) and the GUI worker's `live_done` counter + `completion_tick(int)` signal (each worker's finally bumps + emits at completion, right after the slot release; a dispatch-side resume skip bumps + emits inline — every book advances the queue exactly once, so the counter is the completed count made live, and an all-skips run produces ticks too). The CLI heartbeat's completed count and its displayed `converted` counter read the live feed under jobs > 1; jobs = 1 keeps the drain-driven formula and display unchanged (the recorded Decision). The GUI's `_on_completion_tick` stores the live count and refreshes the ETA label mid-run; `_update_eta` takes the max with any drain-driven argument so interleaved emissions stay monotonic; the drain-driven signals (bar, `file_done`, dispatch order) are untouched and jobs = 1 ignores the feed entirely. Tests: tests/test_run_state.py (the jobs>1 live-feed formula + the jobs=1 no-count pin — deterministic `_emit_line` over pinned counters) + tests/test_gui_worker.py (per-completion tick emission under jobs=2, the inline bump on a resume skip) + tests/test_gui_widgets.py (the live feed wins over the lagging drain count, the jobs=1 ignore pin, the handler's jobs gate; FakeRunningWorker carries the new signal). design.md heartbeat paragraph + two-phase "Observable consequence" + GUI pseudocode/bullet sections, user-guide heartbeat + GUI ETA prose synced. Roadmap item 145 removed. [live-validate] — live validation on a jobs>1 GUI run pending after landing (the hermetic pins stand regardless).

- docs: session-learnings pass — roadmap items 143 (suite-runtime budget guard — the B107 lesson: a mechanical duration check catches the next runtime regression) + 144 (single-owner page-count lookup for the GUI annotation — the roadmap-127 lesson: one shape change should touch one surface), each with its drafted Decision line; implementation-order note updated (11 open). large-library-guide.md §7 huge-book rule: a parked N/M heartbeat across ticks is never by itself a violation on very large books — the counter advances at chunk/results boundaries; sample the server CPU before judging (fleet tick 40 observation).

- fix: CLI drains on SIGINT/SIGTERM at every blocking point (B106) — the stop handlers existed only during the --window sleep, and a background launch from a non-job-control shell (ssh+nohup+&, scripts) inherits SIGINT=SIG_IGN across exec, so `kill -INT` was a kernel-level no-op on those hosts while foreground launches drained (confirmed live: a running run pid showed SigIgn with the SIGINT bit set, SIGTERM unaffected; identical probes on macOS and Linux — launch context, not platform; the B83-pull window hypothesis superseded). `cli.main()` now installs explicit SIGINT/SIGTERM handlers for the whole run (`_install_run_handlers`/`_restore_run_handlers`; the finally restores them alongside the run-lock release), overriding the inherited disposition host-independently. The stop flag (`_stop_requested`) is polled at every blocking point: `RunState.dispatch` takes a stop-aware semaphore acquire (returns False without a slot; the loop breaks to the drain), the drain join is stop-aware and bounded (`RunConfig.interrupt_drain_grace`, default `INTERRUPT_DRAIN_GRACE_SECONDS` = 300 s) — a worker still running at the deadline is abandoned: `handle()` skipped (no retry event), an `[INTERRUPTED]` line, the book stays "pending" and resumes from its checkpoint (the manager-kill semantics); the EPUB wait (`wait_all`/`wait_with_progress` gain `is_stopped`) aborts on a stop request (remainder killed+reaped, the kill_all semantics) and a stopped run skips the B7 retry pass. Exit 130 via the existing stop check. Tests: tests/test_run_state.py (dispatch-stop, bounded-drain abandonment; the B83 wrapper honours the bool contract) + tests/test_new_features.py (the handler install overrides an inherited SIG_IGN; restore) + tests/test_orchestration.py (wait_all stop kills+reaps the remainder). design.md run-identity bullet + loop/drain/two-phase paragraphs, fleet-management.md stop protocol + quirks bullet, large-library-guide.md §7 + tick procedure, troubleshooting.md lock guidance updated; refactor-findings.md D4 partially superseded; BUGS.md B106 removed.

- feat: settings `_version` key recognised — internal keys (roadmap 134) — every saved file carries the stamp-only `_version` key (`migrate_settings` stamps it), but `unknown_keys` didn't recognize it, so the CLI warned "unrecognized key(s): _version — ignored, and dropped on the next save" on every run (churn — the key is internal, not a typo), and `save_settings` erased it on the GUI's write path. `settings.INTERNAL_KEYS` (frozenset — `_version`) is the new recognition surface: `unknown_keys` never names internal keys (genuine typos still named, sorted); `save_settings` carries internal keys over from the existing file (carry-over, not stamping — a file without the stamp gains none; `migrate_settings` owns stamping). `validate_settings` is unchanged (the schema view carries no internal keys). Tests: tests/test_settings.py (save carries `_version` over; a fresh file gains none) + tests/test_settings_warning.py (unknown_keys recognises `_version`; main --dry-run names a typo but never the stamp). design.md unknown-keys warning paragraph updated; roadmap item 134 removed.

- feat: suite-runtime budget guard (roadmap 143) — the B107 lesson (a leaked GUI timer took the suite ~4 min → ~35 min and nothing mechanical caught it): `tests/conftest.py` accumulates per-test durations via `pytest_runtest_logreport` (every phase) and `pytest_sessionfinish` fails the session when the total exceeds `SUITE_BUDGET_SECONDS` (180 s — 3× the recorded ~57 s baseline; the constant updates when the suite changes materially), printing the ten slowest tests so the cause is visible immediately; an already-failed session keeps its exit code (the message only informs). `check_duration_budget` is the pure-formatting testable surface — tests/test_conftest_budget.py feeds synthetic durations (no timing dependency; exact-set assertion on the ten slowest names). testing.md gate bullet updated (stale "~4 min baseline" claim corrected to the current ~1-min baseline) and its layout table lists the new test file. Roadmap item 143 removed.

- feat: throughput-based overall ETA under jobs>1 (roadmap 138) — under cross-PDF parallelism books finish in bursts and each per-file wall time includes waiting on peer books, so the GUI's overall ETA (rolling avg × remaining) over-estimates tail time. `eta.throughput_eta(completed, elapsed, remaining)` is the new pure function — the aggregate rate (completed/elapsed) tracks the parallel reality, best-effort contract matching eta_seconds (None without a usable measurement, 0.0 when remaining <= 0). The GUI captures `_run_start`/`_run_jobs` at launch (the worker reads `jobs` once at dispatch, so a mid-run settings change does not re-base the ETA); `_update_eta` branches — jobs = 1 keeps the rolling-average path identical, jobs > 1 uses throughput. The per-file suffix (~Ns/file) is unchanged; the tooltip explains both bases. Tests: tests/test_eta.py (rate tracking, rolling-average contrast, unknown/zero boundaries) + tests/test_gui_widgets.py (throughput path pin, identical serial path pin with a stale `_run_start` that must not be consulted, launch-capture pin incl. mid-run non-rebasing; the tooltip pin carries the parallel clause). design.md GUI ETA bullets + user-guide ETA description synced. Roadmap item 138 removed.

- feat: jobs spinbox inert during repair mode (roadmap 139) — the settings dialog's "Parallel books" (`jobs`) key governs conversion only; repair mode keeps its own knob (the Repair dialog's Parallel workers) and markdown repair stays serial under any value, so during a repair run the spinbox was visible but inert. `_open_settings` now disables the spinbox while a repair worker runs (`_repair_worker` — cleared at finish, so idle and conversion runs keep it live) with a tooltip naming the repair-mode knob. Tests: tests/test_gui_widgets.py (idle enabled, repair-run disabled + tooltip — the exec seam intercepted so the dialog state is read without blocking). user-guide settings-dialog list + design.md pool paragraph synced. Roadmap item 139 removed.

- feat: jobs×parallel oversubscription guidance (roadmap 140) — the product of the two concurrency knobs is the real GPU pressure (concurrent OCR streams), undocumented and unguarded; the roadmap-119 A/B showed the GPU is the bottleneck at jobs=4 alone (durations stretched; one book failed). `hardware.ocr_stream_budget` = 2× the `auto_parallel` tier (the line between comfortable and stretched per the A/B); `hardware.oversubscription_warning` returns the soft notice when jobs×parallel exceeds it — surfaced, never clamped (the run proceeds regardless; boundary inclusive; non-positive inputs floor to 1). Both front ends emit at run start: the CLI via stderr (the other pre-run warnings' convention — never suppressed, --json consumers parse stdout untouched) from the resolved context values; the GUI worker via its log seam from the context-or-probe values (the worker's existing pattern). design.md §Overview pool paragraph + settings.md `parallel`/`jobs` rows document the interaction. Tests: tests/test_hardware.py (budget tiers, warning fires/silent/floor) + tests/test_cli_integration.py (main --dry-run names both numbers over budget, silent at it, RUN-START either way) + tests/test_gui_worker.py (worker notice over budget with the book still converting, silent at it). Roadmap item 140 removed.

- feat: single-owner page-count lookup for the GUI annotation (roadmap 144) — the roadmap-127 lesson: `gui/app.py::_annotate_page_counts` re-implemented the cache lookup (exact key + posix-suffix endswith) and read the raw `.progress.json` instead of the progress module's owner, so 127's shape change needed a separate GUI-side fix. `progress.page_count_for_path(output_dir, path)` is the new single lookup owner: `load_page_counts` (cache reader), the `map_get` rel/abs key convention with the PDF's parent as source root, the posix-suffix fallback for deeper source-relative keys (the run's source root is the queue's common ancestor — unknown per item), and `page_count_value` (the shape owner); display-only (no 127 verification) and never raises. The annotation consumes the owner — its re-implementation and per-file cache dict are gone. Tests: tests/test_progress.py (the owner — absolute/relative/suffix keys, rel-first convention, malformed + missing cache); the widget annotation test is the regression pin per the Decision (both cache shapes + malformed unannotated, unchanged). Roadmap item 144 removed.

- feat: explicit mount/NAS output override (roadmap 133) — `pipeline._is_system` refuses any output under `/mnt` (external storage), forcing a bind-mount workaround on the CUDA box; the opt-in accepts a named mount/NAS output when the user names it. `resolve_output_dir` gains the `allow_mount` keyword: an explicitly named `/mnt` output is accepted only with it (default refusal unchanged), only when the resolved path still sits inside `/mnt` (a symlink escape to a system directory is still refused — `_is_mount_path` is the boundary, `/mntx` is not inside), and only on the explicit branch (the default `<source>/output` branch keeps its unconditional refusal). The settings key `allow_mount_output` (bool, false; `_parse_bool`, static default — round-trips verbatim) carries the opt-in through `resolve_context` (CLI + GUI); the CLI `--allow-mount-output` flag (long-form only — the alias space is exhausted; NO_SHORT) rides the same key through overrides (standard precedence), mirrored in gui_bridge; `pipeline.cli_main`'s `--list`/`--pdf` surface carries the flag too. `process_pdf`/`RunConfig`/dispatch thread the flag so the per-PDF re-resolution accepts the same mount. Tests: tests/test_output_validation.py (refusal without opt-in, acceptance with it — /mnt root included, no widening beyond /mnt, escape refusal via the resolved-path check, default branch untouched, `_is_mount_path` boundary) + tests/test_cli_integration.py (flag and settings key end-to-end on --dry-run, hermetic via the `_locked_progress` nullcontext seam — /mnt is root-owned on most hosts) + tests/test_settings.py (key default/bool/round-trip) + tests/test_gui_bridge.py (mirror mapping). README flag table + settings.md row + design.md key list and §Source-and-output-resolution synced. Roadmap item 133 removed.

- feat: GUI two-phase overlap — EPUB/OCR handoff (roadmap 136) — roadmap 118 made the GUI strictly two-phase (EPUB jobs launch at the drain after ALL OCR); the pre-118 serial GUI overlapped one book's EPUB build under the next book's OCR — that overlap was gone. Producer/consumer hand-off: each OCR worker (producer) hands its final Markdown to the bounded launch path (consumer) — `_epub_handoff` injects the metadata and launches the EPUB under the fixed `EPUB_BUILD_CONCURRENCY` semaphore (2 — small and fixed; no settings knob needed), after the OCR slot releases (the next book's OCR dispatches immediately) — the CPU pandoc build overlaps the remaining books' GPU-bound OCR. The drain template is unchanged (join-all + dispatch-order drain): it reads the hand-off outcome (`epub_outcomes`) and falls back to a drain-time launch only when none was recorded (a raising hand-off). All counters, signals, progress writes, and pending_done appends stay on the QThread — the worker thread touches only file operations, the EPUB tracker, and the shared outcome dict (the join is the happens-before edge). jobs=1 keeps its serial dispatch shape — the overlap is exactly the pre-118 behaviour restored. Cancel keeps the in-flight-completion semantics (the slot frees at launch, never at the build's end; outstanding builds die at _wait_for_epub_jobs — B7). design.md §Overview pool paragraph + the GUI pseudocode block synced. Tests: tests/test_gui_worker.py — the timing pin (the fast book's EPUB launch lands before the slow book's OCR finishes — fails pre-136) + the fallback pin (no hand-off outcome → drain-time launch, identical run completion). Roadmap item 136 removed.

- feat: handwritten-markdown mode for `--fix-markdown` (roadmap 135) — the repair engine's B46 emphasis escape treats every unescaped `*`/`_` run as an OCR stray and escapes it; the legacy-emphasis gate keeps real emphasis raw only above its pair count, so hand-written markdown below the gate lost its `**bold**` to escapes (deliberate for the OCR corpus — no opt-out existed). `--plain-markdown` (long-form only — the alias space is exhausted; NO_SHORT) is a modifier on `--fix-markdown` only (without it a usage error, exit 2, like every other modifier validation; the GUI repair dialog rides the default, no surface change — gui_bridge reports the flag ignored): `compute_markdown_repairs` gains the `plain_markdown` keyword (default False — the pipeline/sanitize path unchanged), skipping the emphasis-escape pass entirely — the gate check included, so every asterisk/underscore run stays raw; every other pass is unaffected. The flag rides `run_fix_markdown`/`repair_markdown_file` through the CLI dispatch; the mirror parser + CLI_ONLY_FLAGS carry it. Tests: tests/test_epub.py (the escape skipped under the flag, the default path unchanged) + tests/test_repair_markdown.py (the modifier validation exit 2, the CLI behaviour pin — hand-written body stays raw/clean under the flag, escapes without it, the bridge ignore) + tests/test_cli_help.py NO_SHORT. README flag table, user-guide.md CLI-only flag list + usage example + repair prose, settings.md CLI-only flag list, design.md Markdown-repair-mode + Markup-sanitisation entries, repair.py module docstring synced. Roadmap item 135 removed.

- feat: persist page counts with size+mtime invalidation (roadmap 127) — the item-70 page-count cache trusted any cached entry forever, so a changed file kept a stale count and a slow mount (rclone) re-probed the whole set on every resume/re-scan (observed: the scan phase over the rclone mount took minutes). The `page_counts` cache entries now carry the measured file's size + mtime (`st_mtime_ns`): `page_counts_for` stats each file at lookup and treats an entry as a hit only when both still match — a changed file or a legacy int entry (pre-127 shape, no metadata) re-probes once and upgrades; over a slow mount the stat check replaces the whole-file re-probe. A stat that fails trusts the entry (verification is best-effort — a flaky mount never forces a full re-probe); `save_page_counts`/`_read_all` validate both shapes (legacy int kept, incomplete dicts dropped) and `page_count_value` is the single shape owner for display consumers. `page_counts_for`'s public `{pdf: int|None}` contract is unchanged (retry_policy/cli consumers unaffected); `gui/app.py`'s " · N pp" annotation reads the count through `page_count_value` so a dict entry never prints a dict. Tests: tests/test_progress.py (round-trip both shapes, sanitizer malformed-entry filter, cache-first + verified-hit/legacy-reprobe/stale-reprobe/upgrade pins) + tests/test_cli_integration.py (2 shape-tolerant assertions) + tests/test_run_state.py (shape-tolerant assertion) + tests/test_gui_widgets.py (both shapes annotate, malformed stays unannotated). design.md --order paragraph updated; roadmap item 127 removed.
- feat: `--jobs` A/B bench sweep (roadmap 141) — `bench.py --jobs-sweep 1,2,4` sweeps the cross-PDF jobs bound over a fixed source: one CLI pass per variant (the CLI seam carries the jobs thread-pool dispatch — run_pipeline has no jobs pool), each with an isolated settings file (the `jobs` key only — no leftover values, the roadmap-119 spike lesson) and a per-variant output dir (`<output>/jobs-<N>`, wiped per variant unless `--no-repeat-clean`). The CLI's `--benchmark` tail writes the rows, so each variant's run-end row carries that variant's `jobs` value (roadmap 137) and run id (roadmap 126) — variants are filterable inside the shared history. Manual/opt-in trigger — never automated in CI (A/B bench runs are manual tests). `--jobs-sweep` replaces `--runs`; a failing variant is reported and the sweep continues (non-zero exit if any failed). Tests: tests/test_benchlog.py (2 new — sweep pins per-variant jobs/run-id/output-dirs/isolated-settings + validation rc-2). benchmarking.md §5 + design.md bench paragraph updated; roadmap item 141 removed.
- feat: bench rows carry the `jobs` value (roadmap 137) — `benchlog.build_row` gains a `jobs` key (default None — stable schema, no backfill of old rows); the CLI run-end row stamps the resolved cross-PDF thread-pool bound (`settings["jobs"]` — flag > settings key > 1, roadmap 118) and the GUI worker stamps its own resolved bound. Per-file rows and `bench.py` rows carry the key as None (the harness doesn't use the jobs pool). append_row/load_rows are key-agnostic — no reader changes. The roadmap-119 spike recorded jobs variants by hand; the row is now self-describing (roadmap 141's sweep keys off this). Tests: tests/test_benchlog.py (schema-key pin + jobs default/stamp + per-file-row key + CLI `--jobs` stamp pin) + tests/test_gui_worker.py (GUI stamp pin). benchmarking.md schema table + design.md bench paragraph updated; roadmap item 137 removed.
- feat: stream logs live when piped (roadmap 130) — the CLI block-buffers stdout through a pipe, so `pdfs-to-epub … | tee run.log` left the log empty until multi-KB chunks accumulated (the fleet launchers exported `PYTHONUNBUFFERED=1` as a workaround). `cli.main()` now reconfigures stdout to line-buffered at start-up (guarded — a replaced stdout may lack `reconfigure`), so piped logs stream live; behaviour on a terminal is identical (stdout is already line-buffered there). The `PYTHONUNBUFFERED=1` launcher workarounds are dropped host-side (they are inert until each host's next restart boundary anyway). Tests: tests/test_cli_integration.py (the reconfigure call pinned via a recording double). design.md JSON-output bullet updated; roadmap item 130 removed.
- feat: run-end deferred-band report (roadmap 129) — books skipped by the discovery caps (`--min-pages`/`--max-pages` page band, `--max-size` file-size cap) were silently left for a follow-up high-cap pass, and the follow-up set had to be rediscovered by hand (observed: dense bands required a manual page-count scan). The CLI now records the skipped books at discovery (path + page count + the cap that skipped them; page counts resolve through the item-70 owner cache-first for the record — undecidable counts report as none) and lists them at run end: `[BAND-DEFERRED]` log lines + a `deferred-band.txt` report beside the output root (run id + UTC timestamp header, tab-separated records; overwritten per run; `_emit` keeps a `--json` stdout clean). Report only — no auto-relaunch of the follow-up pass; interrupted runs write no report (matching the bench policy). Tests: tests/test_cli_integration.py (1 new — human-mode log-line pin; 3 extended — band/size report contents + no-cap absence). design.md band+cap paragraphs + user-guide flag rows updated; roadmap item 129 removed.
- feat: scope bench records to a run id (roadmap 126) — every CLI invocation generates one uuid run id (`run_id` key on every bench row — per-file + run-end; the GUI worker stamps one per GUI run, `bench.py` one per harness invocation), and the CLI emits `[RUN-START] <id>` / `[RUN-END] <id> converted X/Y failed Z · rows in <hist>` log delimiters — the jsonl history accumulates across runs/restarts while `.progress.json` carries the current resume state, so monitoring/reporting filters by run id to scope "this run" vs "ever". Rows predating the key read `run_id: null` (no backfill); `build_row` carries the key either way (stable schema); `--bench-report` stays the "ever" view. Tests: tests/test_benchlog.py (schema-key pin, stamping passthrough, CLI delimiter pins with and without `--benchmark`) + tests/test_gui_worker.py (GUI row stamp). benchmarking.md §3 + schema table + design.md bench paragraph updated; roadmap item 126 removed.
- feat: stable run identity in the run lock (roadmap 131) — while held, `<output_dir>/.run.lock` carries a one-line JSON identity record `{"pid", "started_at"}` (UTC): `run_lock.acquire()` writes it under the flock (best-effort — a raising write never fails the acquire; the lock is the guarantee, the identity is observability), and `read_run_identity(output_dir)` reads it back (None when absent, empty, or malformed — a legacy/empty lock reads as "no identifiable run"). A watchdog identifies the primary CLI by the recorded pid instead of pgrep-guessing among transient subprocess pids, and the pid doubles as a graceful-stop handle. `release()` now REMOVES the file (unlock → unlink; the held-guard makes a repeat release a no-op so it can never unlink a fresh holder's file); `cli.main()` wraps its post-acquire body in try/finally so every return releases it — a clean exit takes the record with it, a killed run leaves a stale pid (check liveness with `kill -0` before acting; a host that ignores SIGINT needs `kill -TERM`, B106). The CLI lock fd is no longer kept to process exit via atexit — main's finally releases it on return. design.md §Running multiple instances + troubleshooting.md + conda-env-setup.md killed-run entries updated to the identity-then-liveness diagnosis. Tests: tests/test_refactor_helpers.py (3 new — identity written/removed + re-acquire, absent/empty/malformed reads, idempotent release never removes a fresh holder) + tests/test_cli_integration.py (1 new — identity observed mid-run through the process_pdf seam, removed on clean exit).
- feat: heartbeat reports the live converted count (roadmap 125) — the heartbeat's `converted` counter now advances through the OCR phase: `RunState.live_converted` (an in-memory set of rel_paths) is populated by the dispatch worker at the item-124 live-write site (BEFORE `set_status`, so the count survives a raising write), and the heartbeat emits `total_converted + len(live_converted)` and counts the live books as completed for its ETA; `handle()`'s converted flip discards the entry as it moves the book into `total_converted` — each book is counted exactly once, no double count. Observed motivation: the heartbeat read `converted 0/4936 … ETA —` mid-run on the Mac mini while work was plainly progressing. eta.py untouched. Tests: tests/test_run_state.py (4 new — worker tracks at the write seam, tracking survives a raising write, handle()'s flip discards, direct `_emit_line` count pin). design.md + user-guide.md + large-library-guide.md + testing.md updated; roadmap item 125 removed.
- fix: fleet-management.md §3 stale script inventory (B108) — the §3 layout named `watch.sh` ("the §6 status loop"); no such script exists — the actual tooling is the fleet-status.sh (read-only status view: CLI liveness / git drift / heartbeat / progress / EPUB counts, machine-readable KEY=VALUE) + fleet-sync.sh (checkout-freshness owner: drift report, --pull ff-only, restart recommendation, never restarts) split that large-library-guide.md §7 already names. The §3 layout now lists both with their roles; §6 gains the checkout-freshness duty + per-host-quirk recording pointer (canonical detail stays in large-library-guide.md §7); the same stale `watch.sh` name is fixed in the launch examples of large-library-guide.md §7 and power-cut.md §2 (same root cause, shared pass). Same-commit additions from the finding, verified against the fleet handoff + ~/fleet/tests/: the disk-floor halt-and-hold pattern (§6 check 4 + §10, synced with large-library-guide.md §7 check 4 — below floor → stop the CLI, bounded drain, TERM if it hangs, no relaunch, hold until the user restarts; a halted host is not a violation on later ticks) and the hermetic script-testing pattern (§3 — stub ssh/pgrep/ps + fixture git repo, never the real fleet). Docs-only — no behaviour change.
- docs: record the chunk-size (25-page) design rationale — `CHECKPOINT_CHUNK_PAGES` is a durability/observability knob, not a resource lever (server memory = weights + parallel workers; the client accumulates the whole book; the B45 timeout floor dominates ≤240-page chunks); 25 stays the default, decision 2027-01-01, roadmap-119 precedent. design.md mid-book-checkpointing paragraph + surya.md §6 general rules (the real knobs: ocr_backend, parallel, jobs, max_hours, model quantization).
- feat: per-book live completion state in `.progress.json` (roadmap 124) — the CLI's dispatch worker writes a live `converted` status when a book's OCR completes (mid-run, next to the bench-row recording, best-effort — a raising status write never stalls the pool), so the resume file reflects finished books before the run-end drain; the drain's `handle()` still flips `converted` → `done` when the EPUB lands (the atomicity gate is unchanged: the resume-skip stays keyed off `done` + deliverables — `converted` is a monitoring-only signal). `progress.py`: `converted` added to VALID_STATUSES + a `converted_at` timestamp (the OCR-completion stamp; coexists with the drain's `done`/`finished_at` — the OCR-completion time is never lost); the resume predicates (`epub_rebuild_due`, `resume_existence`, `resolve_resume`) treat `converted` as a done-candidate for the rebuild branch — a crash between the live write and the drain rebuilds the EPUB only (no re-OCR) instead of full re-converting. Old progress files never carry `converted` — no data migration; the GUI's resume branches inherit the same predicate change (shared owners). Heartbeat/fleet-status live counts land in roadmap 125 (consumes this state). Tests: tests/test_progress.py (round-trip + `converted_at` coexistence, rebuild-not-skip predicates, truncated-md demotion under `converted`) + tests/test_run_state.py (live-write ordering before the drain's done, no live write for failed results, best-effort contract; the bench-row test updated to expect the live write). design.md + README.md + reimplementation.md + testing.md updated.
- fix: GUI window close stops the inbox auto-scan timer (B107) — `MainWindow.closeEvent` now stops `_inbox_timer`. A parented QTimer outlives the window close; `test_inbox_auto_scan_timer_fires` arms it with a monkeypatched 50 ms interval and never unchecks it, so the closed-but-referenced window kept firing ticks under pytest-qt's session QApplication during every later test's event processing — each tick ran `stable_pdfs`' synchronous 0.5 s stability-poll sleep, saturating the loop and slowing the whole suite (observed 2027-01-01: ~35 min vs the ~4 min baseline; found via py-spy stack sampling — the main thread was permanently in the tick's sleep). One line in `closeEvent` + a pinning test (`tests/test_gui_widgets.py::test_close_stops_inbox_auto_scan_timer`: arm → close → timer inactive). AGENTS.md §Bug handling gains the suite-wide-test-bug urgency rule (user decision 2027-01-01) + a docs/dev/testing.md pointer; testing.md's stale GUI test count (55 → 64) and the missing roadmap-107 coverage description fixed in the same commit (doc drift).
- feat: pipeline-side liveness / throughput telemetry (roadmap 132) — every CLI run emits one JSON liveness record per 60 s (a `[LIVENESS]` line in the log AND `<output>/.liveness.jsonl`): the in-flight book, pages done/total, rolling pages/min, server busy, and a verdict (no-data / progressing / idle / frozen) — the huge-book rule's trigger (a book in flight past 45 min with no chunk response inside it) readable from the record instead of manual ~20 s server-CPU sampling. `liveness.py` owns the tracker + emitter; the OCR worker feeds it chunk events through a `set_liveness_tracker` seam installed/cleared by `run_conversion` (same lifecycle as the roadmap-100 progress hook): an in-flight anchor at dispatch (after the item-98 health check — a deferred book never anchors), one response event per completed chunk (every book shape, single-dispatch included — the hook fires only above the chunk size), the anchor's clear when the attempt ends (try/finally — every exit path), so a book wedged before its first chunk boundary still fires frozen and a completed/failed book never reads frozen. Non-overlap with item 98: that guard judges SERVER health (→ defer the book); this judges WORKER progress — the record is a trigger, not a verdict (the watchdog still checks the server per the huge-book rule). Spike-validated live on both backends before landing (2027-01-01): vllm (records matched the heartbeat chunk counts; server_busy matched GPU samples; frozen on a ~7-min subprocess stall + recovery) and mlx (busy/idle from response recency despite invisible GPU/ANE CPU; slow-but-moving under contention never false-frozen). `liveness_interval` <= 0 disables. Tests: tests/test_liveness.py (verdict scenarios on a fake clock + the emitter contract) + tests/test_surya_checkpoint.py (the worker event sequences: chunked, single-dispatch, abandonment, zero-dispatch, raising tracker) + tests/test_run_state.py (wiring, clearing, status file, disable hatch). design.md + user-guide + large-library-guide §7 updated.
- docs: session-learnings documentation pass — (1) releases.md: trigger the manual setup-contract (`gh workflow run setup-contract.yml`) before every release (the 2027-01-01 CI exclusion removed its automatic run — the readiness pass now covers the gap); (2) new agent ops note docs/agents/long-running-commands.md (the 600 s harness cap, CI-watch re-establishment, detached release.sh execution with a completion waiter, mid-run recovery checks, gh CLI quirks) + docs/index.md entry; (3) new skill skills/pdfs-to-epub-release/ (spec frontmatter pinned by test_skills.py; links to the canonical docs, no restatement); (4) roadmap 141 decision note: bench runs use an isolated settings file via --settings (the 119 spike lesson); (5) roadmap item 142 added: CI pip caching for the manual setup-contract run (2/10, low priority). Docs-only — no behaviour change.
- docs: decision pass re-confirmed all 8 non-fleet roadmap items (128 copy-back tool, 133 mount/NAS output override, 134 `_version` settings key, 135 `--plain-markdown` handwritten mode, 136 GUI EPUB/OCR overlap, 138 throughput-based ETA, 139 repair-mode spinbox clarity, 140 `jobs`×`parallel` guidance + soft warning) — recorded Decision lines stand unchanged; order note updated. Docs-only — no behaviour change.
- docs: roadmap 137 + 141 reassigned to the fleet agent (decision 2027-01-01) — the agent-led bench pair fits its multi-host bench-evidence role; 137 (bench rows carry the `jobs` value) lands before 141 (the manual-trigger `--jobs` sweep). Order note updated; the fleet agent instructed by follow-up prompt. Dev session keeps 135/136/138/139/140 + 128/133/134. Docs-only — no behaviour change.
- ci: `setup-contract` is manual-only — moved out of ci.yml into `.github/workflows/setup-contract.yml` (`workflow_dispatch` trigger; decision 2027-01-01, same manual-only class as the A/B bench rule). Every automatic run (push to main, PRs) now stays fast — the job was the 35–45 min pole (fresh venv + full dependency install + serial suite); run it by hand after setup-surface changes (CONTRIBUTING.md, pyproject.toml, launchers, environment.lock) or periodically. The contract itself is unchanged (job body moved verbatim). docs/dev/testing.md + AGENTS.md updated in the same commit; the docs-sync CI pin is unaffected (it pins the epub-conformance toolchain, which stays in ci.yml).

## v3.14.0 — tagged v3.14.0 (main) (2027-01-01)

- docs: A/B bench runs are manual tests — never automated in CI. Pinned in docs/user/benchmarking.md: the automated suite (hermetic pytest + CI jobs) proves the code works; a benchmark measures the machine and only a human invokes one — the roadmap-119 `--jobs` spike (three full multi-book conversions, ~50 min of wall time on a contended GPU machine) is the precedent; its rows land in benchmarks/history.jsonl via `--benchmark`. No CI job waits on a benchmark. Roadmap 141 amended to match: its jobs sweep stays a bench mode but runs on a manual/opt-in trigger only. Docs-only — no behaviour change.
- docs: hardware-derived `--jobs` default evaluated — KEEP THE SERIAL DEFAULT (roadmap 119). A/B on the GPU-shared AMD desktop (6 books ~277 pp, isolated settings, 2027-01-01): jobs=1 1281.3 s (6/6) / jobs=2 988.7 s (6/6, 1.30×) / jobs=4 768.3 s (5/6 — one book failed fast, "Failed to load page"). Per-file durations STRETCH under parallelism (Electrical 533→755 s, Science 610→739 s) — the win is CPU/GPU stage overlap, not OCR throughput; the GPU is the bottleneck. A VRAM-table-mirroring default would be too aggressive (jobs=4 already failed on this machine); the evidence base is one contended machine (the always-on local LLM holds ~22.4/25.75 GB VRAM). Accuracy-outranks-speed governs → the default stays 1; `--jobs 2` is documented as the multi-book tuning (README flag table + design.md §Overview). Benchmark rows recorded in benchmarks/history.jsonl (one per variant, explicit `jobs` key). Docs-only landing — no code/test change.
- docs: roadmap backlog additions 136–141 (dev-session observations during the 118/119/120 work) — 136 GUI two-phase overlap (restore the EPUB/OCR overlap 118 removed), 137 benchmark rows carry the `jobs` value, 138 throughput-based overall ETA under jobs>1, 139 repair-mode jobs-spinbox clarity, 140 `jobs`×`parallel` oversubscription guidance + soft warning, 141 automated `--jobs` A/B bench sweep. Each carries its recorded Decision line (all implement); dev-session items, not in the fleet agent's set. Docs-only backlog addition — no behaviour change.
- docs: content-addressed OCR cache evaluated — NO ACTION (roadmap 120, item-36-style spike). The resume file (`.progress.json`, per-output-folder) + checkpoint fragments (roadmap 97) + the EPUB-only rebuild branch already cover the routine repeated-conversion cases (stable output folders per source tree — the fleet's actual pattern); the gap a cache would close (an unchanged book re-pointed at a DIFFERENT output folder, or an output-folder cleanup) is rare and non-routine in the observed workflow. The complexity surface outweighs the rare payoff: the key fingerprint must carry dpi/force_ocr/page_range/backend AND the OCR model version (a model upgrade changes output — without it in the key, entries go stale silently), cache placement outside the repo (XDG/`$HOME`), stale-entry safety riding the existing `force` bypass, atomic-write integrity, and a disk cap/prune policy for a 5,000-book library (~1–5 GB worst case). Revisit trigger: re-pointing becomes routine (regular library reorganisations or fleet workflows that move books between output trees) — then implement with the force-bypass + model-version key + XDG placement + disk cap. design.md's resume documentation now records the limitation (re-pointed/cleaned books re-OCR by design). No code or test change (docs-only landing).
- feat: GUI cross-PDF parallelism (roadmap 118) — the GUI worker's queue now dispatches through the CLI's semaphore pattern: bounded by the `jobs` settings key (default 1 = serial, CLI parity), dispatch-order-preserving with a serial drain mirroring `run_conversion`; pause stops dispatch (in-flight books finish first), cancel breaks to the drain (in-flight results still handled — the B83 spirit). The settings panel exposes "Parallel books" (the `--jobs` vocabulary); the CLI's `--jobs` flag now overrides the key (precedence --jobs > settings > 1) and `gui_bridge` maps the flag onto it (it left CLI_ONLY_FLAGS); the overall bar rides a completed counter (monotonic under parallelism; identical to the queue index at jobs=1). The GUI's EPUB jobs now launch at the drain — the serial overlap is gone (design.md §Two-phase execution updated). Tests: 3 hermetic worker pins (jobs=2 barrier concurrency + dispatch-order drain + monotonic bar; pause-at-boundary; cancel-at-boundary drain), settings round-trip/bounds, panel spinbox (+ the keyless fallback), CLI precedence (key consumed / flag overrides), bridge mapping + invalid-value skip.
- fix: Calibre duplicate-add log honesty (§F) — `calibredb add` exits 0 with an "already exist" notice on a duplicate (non-zero only for genuine add errors), so the rc==0 path now logs "already in library" when the output carries that phrasing and "added" only for a genuine add; the return value stays True either way (the book is in the library — best-effort module). The old comment claimed calibredb exits non-zero on duplicate/invalid adds — an overstatement (verified against the Calibre docs + behaviour reports). Tests: 2 hermetic pins (duplicate notice → "already in library"; genuine add → "added").
- docs: `--fix-markdown` hand-written-markdown behaviour documented as deliberate — the README flag table, user-guide, CLI help, design.md (markup-sanitisation + repair-mode entries), and the repair.py docstring claimed "safe on hand-written markdown (real emphasis stays raw)"; verified against the code, the legacy-emphasis gate keeps emphasis raw only when it fires (a body with ≥ 3 balanced `*word*`/`**word**` pairs and no `<b|i>**…**` index entries), so hand-written `**bold**` below the gate escapes — every surface now states the escape is deliberate (a feature, not a bug at this time) and names the `.bak`/`--undo` restore path. Roadmap item 135 added (a `--plain-markdown` opt-out flag for hand-written trees; dev-session item).
- fix: stale keep-alive sentinel no longer defers every book (B105) — `server_health_check` now treats a dead-pid sentinel as a cold start when no external `SURYA_INFERENCE_URL` is pinned (returns healthy, "stale sentinel ... cold start", so surya spawns a fresh server on demand); a live pid (hung/wedged) or a pinned external URL keeps the defer behaviour. The stale record never self-healed because the spawn that overwrites it only fires on a cold start. Tests: 3 hermetic pins (dead-pid cold start, external-URL defer, live-pid defer).
- feat: GUI repair per-file progress (roadmap 108) — all three repair
  runners (`run_fix_markdown` / `run_fix_epub` / `run_undo`) gain a
  `progress(index, total, path)` callback fired at each file's start
  (markdown: file start; epub: dispatch in both the serial path and the
  pool path — dispatch order = target order, deterministic; undo: backup
  restore start). `RepairWorker` surfaces it as `file_started` /
  `overall_progress` signals (at file i's start, i - 1 files are complete —
  the same observable sequence the conversion run produces); the app wires
  them to the per-file label/bar (the shared `_on_file_started` handler —
  its queue-item colour/scroll steps no-op for files outside the queue) and
  the overall bar (its maximum set on the first callback — the repair total
  is unknown at launch), and resets the per-file bar at pass end. Under
  `jobs > 1` the completed count at dispatch is the lower bound
  (best-effort feedback; the final value is exact). The CLI path stays
  silent (no progress callback passed). Tests: callback-sequence pins for
  all three modes (serial + pool + undo), the worker signal sequence, the
  widget overall-bar pin; the widget fake repair worker carries the new
  surface. Docs synced: design.md (three repair-mode entries + repair
  surface), user-guide.md (GUI repair paragraph).
- feat: repair cancel seam (roadmap 104) — all three repair runners
  (`run_fix_markdown` / `run_fix_epub` / `run_undo`) gain a `cancel`
  keyword (`threading.Event`), checked between files: when set, the pass
  stops before the next file and the summary reports what ran with a
  fixed-shape `cancelled` key. The EPUB pool path switches from `pool.map`
  to a staged submit + ordered result collection — same target-order
  determinism, but a set event stops further dispatch and the pool exit
  waits for the in-flight work (the current files finish first). A
  `KeyboardInterrupt` (Ctrl-C) is caught at the same boundary — the CLI
  gains the same clean between-files stop as the GUI event (the B83
  break-to-report convention, repair side); the partial summary still
  reports the processed files. GUI: `RepairWorker.cancel()` mirrors
  `ConversionWorker.cancel`; the Cancel button and Esc now reach a repair
  pass, the close confirmation offers cancel-then-close, and a cancelled
  pass reports the processed-file counts in the status bar without a
  verdict. `exit_code_for` unchanged. Tests: runner cancel pins for all
  three modes (pre-set event + Ctrl-C partial) and the worker cancel
  end-to-end. Docs synced: design.md (three repair-mode entries + repair
  surface), user-guide.md (CLI interruptibility + GUI repair paragraph).
- feat: repair undo mode (roadmap 103) — `--undo [PATH]` undoes completed
  repair passes: a stateless walk-restore (`repair.run_undo`) finds every
  backup of the chosen extension (`--backup` selects it) under the target,
  sniffs each backup's first bytes to locate its original (zip magic →
  `.epub` sibling, anything else → `.md` sibling), copies the exact original
  bytes back with `shutil.copy2`, then removes the backup — the tree returns
  to its pre-pass state. True-original-wins makes it an exact undo of every
  completed pass (recorded limitation: backups carry no pass identity, so a
  per-pass partial undo is impossible); `--dry-run` reports without
  touching; per-file failures record and the batch continues (B89); exit 0
  clean / 1 failed restores / 2 usage error. The B92 mutual-exclusion check
  now covers all three modes (`--fix-markdown`/`--fix-epub`/`--undo` —
  passing two exits 2). The GUI repair dialog gains the Undo mode (the
  RepairWorker runs the same runner); `--undo` is a CLI-only bridge flag.
  No short alias — the single-character space is exhausted.
- feat: deliverable integrity check on resume (roadmap 123) — the resume
  skip's existence predicates accepted a non-empty-but-truncated deliverable
  (power loss before fsync), silently treating it as done. New integrity
  helpers in `paths.py` — `md_intact` (the Markdown decodes as UTF-8) and
  `epub_intact` (the zip opens and its OPF entry reads; container.xml
  full-path with a *.opf fallback) — plus a shared demotion owner
  `progress.resume_existence`: for the done-candidate statuses ("done" and
  untracked) a truncated Markdown reads as missing (the book re-converts)
  and a truncated EPUB reads as missing (the EPUB rebuilds from the
  Markdown). Wired into `resolve_resume` (CLI + run_state), the GUI worker's
  inline resume check, and `process_pdf`'s already_converted check (layer 2
  never re-skips what the demotion caught). Other statuses keep the
  existence-only contract — 123 covers done-skips. Cost gate measured
  first: ~0.4 ms per book on real deliverables. 6 new tests pin the
  predicates, the demotion, and both end-to-end rebuild paths; resume
  fixtures using fake EPUB bytes moved to the real `build_epub` helper.
  design.md records the demotion in the resume logic.

- feat: crash-durable fsync at the crash-critical commit points
  (roadmap 121) — `json_utils.atomic_replace` gains an opt-in `fsync`
  (write + flush + fsync the fd before the rename, then fsync the parent
  directory so the rename itself persists) with new `fsync_file` /
  `fsync_dir` helpers for binary sites. Enabled at: the done-mark writers
  (`progress.set_status` / `set_epub_done` — the resume-predicate sources,
  forwarded through `_atomic_save` / `save_json`), the surya checkpoint
  manifest (now on the shared atomic mechanism), the EPUB mathml rewrite
  (`epub._ensure_mathml_props` — B94's best-effort wrap unchanged, a fsync
  failure still degrades to 0), and the repair deliverable writes
  (`repair._write_text_atomically` / `_write_repaired_zip`). The rest of
  the progress-write family (page counts, failures, retries, bulk saves)
  stays non-fsync — cheap rewrites need no per-write durability. 9 tests
  pin the ordering (file fsync → rename → dir fsync) and reachability at
  every site; design.md records the commit-point list.

- chore: strict mypy for the shared pipeline modules (roadmap 117) —
  pyproject.toml gains an explicit per-module strict-flag override for
  `pdfs_to_epub/*` (the `strict = true` bundle inside an override leaks to
  every module — verified with a minimal repro — so the flags are listed
  explicitly; `warn_redundant_casts` lives globally because mypy 2.x rejects
  it per-module). 410 errors fixed across 42 files, annotation-only (no
  behavior changes): bare generics parameterized, missing signatures
  annotated, re-export hubs (pipeline/repair/corpus_verify/constants names)
  converted to redundant-alias form under `no_implicit_reexport`, precise
  `Popen`/`re.Match`/watchdog types, four commented casts in surya_worker,
  two justified pymupdf ignores in structure.py (untyped upstream), and a
  gui/worker.py progress lambda de-defaulted (mypy cannot infer defaulted
  lambdas against precise callables; B023 noqa with the synchronous-fire
  justification). GUI override stays lenient; tests stay non-strict. 0 mypy
  errors, ruff clean, full suite green. design.md §Linting & CI documents the
  strictness.

- feat: optional inbox auto-scan timer in the GUI watcher pane (roadmap 107) —
  an opt-in Auto-scan checkbox arms a QTimer that re-runs `_scan_inbox` every
  `INBOX_AUTO_SCAN_SECS` (10 s) while checked + pane open + folder set
  (`_update_inbox_timer` gates all three); the tick skips while a run/repair is
  in flight (`_auto_scan_tick`). Scan machinery unchanged — apply_inbox_policy's
  size-stability guard carries partial files; checkbox is session-only state.
  3 tests (timer state gating, timer fires + arrival picked up, skip-while-
  running); user-guide + design.md updated.

- feat: GUI queue persistence across restarts (roadmap 106) — the queued PDF
  paths persist via QSettings beside the window geometry (UI state, not a
  settings.yml key): every mutation (add/remove/clear/re-queue) re-persists,
  closeEvent syncs, and the next launch restores through the existing dedup —
  paths that no longer exist on disk are dropped at restore (logged). 3 tests
  (restart round-trip + dedup, missing-file drop, removal persistence) + an
  autouse QSettings-isolation fixture for the widget suite; design.md +
  user-guide.md updated (the "queue is not saved anywhere" claims retired).

- feat: `--pattern-apply [DIR]` CLI surface for the pattern-review apply half
  (roadmap 102) — runs `pattern_review.apply_accepted` under the same root
  resolution as `--pattern-review` (shared `_early_exit_root` helper:
  explicit DIR > output > source > cwd), the same exit-code mapping (2 on a
  non-directory root), and `--json` (emit silenced under --json so stdout
  stays pure JSON — the pattern-review block gets the same purity fix). No
  short alias — the single-character space is exhausted (NO_SHORT). CLI-only
  (bridge ignores with a warning). 4 tests; README/user-guide/settings/
  design/editor/testing/AGENTS docs updated.

- feat: opt-in `--fresh`/`--no-resume` clean-restart flag (roadmap 122) — a
  whole-run force flag (the same `RunConfig.force` `--reconvert` carries):
  done marks are bypassed, every discovered book reconverts, and deliverables
  overwrite in place; a startup line announces the bypass. No queue restriction
  (unlike `--reconvert`); the two contradict and exit 2 together. CLI-only —
  the GUI bridge ignores it with a warning (CLI_ONLY_FLAGS + mirror parser).
  3 tests; README/user-guide/settings/troubleshooting/design docs updated.

- refactor: split tests/test_repair.py by concern (roadmap 116) — the 2342-line
  file becomes four files that each map to one part of `repair.py`:
  `test_repair_markdown.py` (markdown repair + roadmap-75 atomic writes),
  `test_repair_epub.py` (EPUB repair + guards + structural doctor + corpus-scale
  performance), `test_repair_rebuild.py` (`--fix-epub --rebuild`), and
  `test_repair_triage.py` (triage verdicts + reprocessing queue). The shared
  fixtures (markdown/EPUB builders, epubcheck/make_epub seam patches) move to
  `tests/helpers.py` under public names. No behaviour change — the same 140
  tests carry over verbatim. testing.md + design.md updated.

- feat: parallel CI test runs via pytest-xdist (roadmap 115) — the dev extra
  gains pytest-xdist (floor 3.6: per-worker main-thread execution keeps the
  PySide6 legs safe); the CI test job runs `-n auto` (verified locally: 1339
  tests in ~20 s vs ~48 s serial, coverage aggregates to 85.96% ≥ the floor).
  Every worker gets its own QApplication; the offscreen conftest pin
  (roadmap 111) keeps GUI legs headless. Serial fallback documented in
  testing.md (drop -n or pass -n 0).

- feat: report-only unknown-key warning for settings.yml (roadmap 114) —
  `settings.unknown_keys()` names the keys the schema doesn't recognize;
  `cli._unknown_keys_warning` prints one stderr line before any work (mirrors
  `_stale_parallel_warning`). Unknown keys still drop silently — no behaviour
  change; the next save erases them, and the nudge surfaces a typo'd key
  before that. 5 tests; settings.md/troubleshooting.md/user-guide.md/design.md
  updated.

- refactor: dedup the archive-path resolver (roadmap 113) — epub.py's
  `_resolve_in_archive` and corpus_verify.py's `_resolve_in_zip` carried
  identical resolution logic; both now delegate to one shared library
  helper, `archive_paths.resolve_in_archive` (the epub superset canonical:
  fragments/queries stripped, percent-decoding decoded). corpus_verify's
  resolution gains the superset's fragment/percent handling — a
  fragment-carrying image href now resolves instead of reporting missing.
  7 unit tests; testing.md updated.

- chore: ratchet the CI coverage floor 75 → 85 (roadmap 112) — measured
  hermetic coverage is 86% (2027-01-01, 1326 tests), so the floor moves to
  measured-minus-margin with a 1-point safety margin; testing.md + AGENTS.md
  updated. The floor ratchets up again whenever the suite gains covered code.

- feat: early calibre-target validation (roadmap 110) — when the `calibre`
  setting/flag is on, the CLI (`cli._calibre_warning`, one stderr line before
  any work) and the GUI (`MainWindow._check_calibre` at startup) now warn when
  calibredb is missing from PATH or the library folder is absent — the
  unusable target is no longer discovered only after a long conversion, when
  every push fails. Warn-only: the run starts regardless and the push stays
  fire-and-forget. design.md/settings.md/user-guide.md updated.

- feat: GUI settings-panel calibre/strict_epub parity (roadmap 109) — the
  Settings dialog gains two checkboxes: "Add EPUBs to the Calibre library"
  (the `calibre` setting — finished EPUBs are pushed into the library at
  completion, fire-and-forget) and "Strict EPUB output" (the `strict_epub`
  setting — build to strict conformance). Both load from settings.yml,
  round-trip through values(), refill via 🔄 Defaults, and persist on OK;
  the CLI flags --calibre / --strict-epub keep working unchanged.
  user-guide.md settings list updated.

- feat: GUI log export/copy (roadmap 105) — the log console gains two
  on-demand surfaces: a 💾 Save Log button on the main row writes the
  console's current contents to a user-chosen file (the save dialog
  suggests a timestamped name so saves don't clobber; a cancelled dialog
  does nothing; a write failure warns in the console without disturbing
  the run), and a right-click context menu on the console leads with
  Copy all, putting the whole log on the clipboard in one click. Both
  complement the automatic per-run log file (save_logs setting).
  user-guide.md + design.md + testing.md updated.

- chore: tests — move the offscreen platform pin to conftest.py
  (roadmap 111) — the B81-class import-time pin (pytest-qt's session
  fixture creates the QApplication from the ambient environment before
  function-scoped fixtures run; without it a GUI test file can pick
  wayland/xcb, where `QTest.keyClick` is not delivered to window-scoped
  shortcuts) now lives once at `tests/conftest.py` module level — the
  canonical home every current and future pytest-qt file inherits —
  instead of per-file in `test_gui_widgets.py`. setdefault semantics and
  the per-test B81 restore guard are unchanged; testing.md updated.

- feat: GUI repair surface (roadmap 84) — the repair wave gets its GUI
  counterpart: the 🔧 Repair… button opens a RepairDialog
  (gui/repair_dialog.py — path picker prefilled with the resolved output
  folder, Markdown/EPUB mode selector, EPUB-only modifiers — rebuild, skip
  epubcheck, parallel workers — backup options mirroring the CLI's
  --backup/--no-backup pair, and a dry-run checkbox; transient per the
  item-42/62 precedent, no settings.yml key) and the pass runs through a
  RepairWorker (gui/worker.py — the same runners the CLI calls,
  repair.run_fix_markdown / run_fix_epub, with the worker's log signal as
  the emit seam so the per-file table streams into the GUI log). The app
  validates the path before launching (empty/nonexistent warns, nothing
  starts — no cwd guess), keeps the single-worker state machine (Convert
  and Repair disable while either runs; queue edits route through the same
  guard), and the finished verdict re-enables the controls with the status
  bar carrying the triage verdict single-sourced through
  repair.exit_code_for plus the reprocessing-queue count. The worker never
  raises: usage errors (ValueError/OSError) log and report an empty
  summary (the CLI's usage-exit mapping). Launch-time repair flags still
  warn-and-ignore through the GUI bridge — the surface is in-window, not an
  argv channel. Decision re-recorded (a) keep open until the corpus settles
  → (b) implement now (user, interactive prompt — the B87–B90 hardening
  rationale is resolved, 0 open bugs, and the item-77 landing finalized the
  CLI contract; the corpus pass can proceed in parallel as a fleet
  operation). Test hygiene (B81 class, found on this pass):
  test_gui_widgets.py pins QT_QPA_PLATFORM=offscreen at module import —
  pytest-qt's session fixture creates the app from the ambient environment,
  so the file alone picked wayland/xcb where QTest.keyClick is not delivered
  to window-scoped shortcuts (test_keyboard_shortcuts failed standalone);
  the file now passes standalone, in any order, with or without the
  variable. README (project structure), docs/dev/design.md (GUI section:
  repair surface + the repair-mode entries' CLI-only notes),
  docs/user/user-guide.md (Desktop GUI: the 🔧 Repair surface),
  docs/dev/testing.md, and docs/roadmap.md (item removed; implementation-
  order note + Last landed pointer) updated in the same commit; pinned by
  tests/test_gui_widgets.py (dialog defaults + mode toggle, button opens the
  dialog with the prefilled path, launch/finish verdicts, path validation,
  the Help bullet) and tests/test_gui_worker.py (markdown mode end-to-end on
  a fixture tree, usage-error empty summary, EPUB-mode modifier dispatch).
- feat: remote LM backend for lm_correction (roadmap 67) — the correction
  pass gains a second backend behind the same `generate` seam: setting
  `PDFS_EPUB_LM_BASE_URL` to an OpenAI-compatible endpoint (llama.cpp, vLLM,
  an Ollama OpenAI shim) runs correction against that host, so any compute
  host can use any LLM host. `remote_generate` posts one chat-completion
  request per chunk (the prompt as a system message, the model name from
  `PDFS_EPUB_LM_MODEL`, bounded by `LM_MAX_NEW_TOKENS`, a per-request
  `LM_REMOTE_TIMEOUT_SECONDS` cap; `PDFS_EPUB_LM_API_KEY` adds the Bearer
  auth header when set) and returns the content; a raising backend integrates
  with the unchanged per-chunk retry budget (roadmap 60) and the fidelity
  gates. `make_lm_generate` is the new dispatcher both the CLI and the GUI
  worker call — remote when `PDFS_EPUB_LM_BASE_URL` is set, else the local
  MLX adapter when `mlx_lm` is installed, else None (warn and skip). Decision
  re-recorded (b) skip → (a) implement now (user, interactive prompt — the
  fleet is becoming permanently multi-machine and the backend is a small
  self-contained feature; the recorded revisit trigger was not clearly met,
  the user chose to proceed). Stdlib HTTP only (`urllib.request`, matching
  `server_health.py` — no new dependency). README, docs/dev/design.md,
  docs/user/surya.md, docs/dev/testing.md, and docs/roadmap.md (item removed;
  implementation-order note and item-84's superseded sequencing constraint
  recorded) updated in the same commit; pinned by `tests/test_lm_correction.py`
  (fake `urlopen` — backend selection, payload shape, auth header, the
  empty-base-URL guard, and the failure-keeps-original retry integration) and
  `tests/test_gui_worker.py` (the worker's backend-absent warning).
- feat: corpus-scale repair performance (roadmap 77) — the EPUB repair
  path gains two mechanisms against the per-file epubcheck cost: `--jobs N`
  runs the per-file work of `--fix-epub` on a thread pool (default 1 —
  serial, today's behaviour; the rebuild dispatch resolves once on the
  calling thread, `pool.map` keeps target order, every worker carries the
  B89 per-file failure guard; the probes are subprocess waits that release
  the GIL) and `--no-epubcheck` (short `-Z`, a modifier on `--fix-epub`
  only — without it a usage error, exit 2; CLI-only, the GUI bridge reports
  it ignored) skips every probe the mode triggers: the before/after counts
  record None (the record shape is identical to an absent binary), triage
  is undecidable, the worse-than-before guard never fires, and under
  `--rebuild` the skip passes through `make_epub`'s new `epubcheck` keyword
  (default True) so the build-time probe is suppressed too. Divergence from
  the recorded mechanism: the item's batch-in-one-invocation option is
  impossible against the tool — epubcheck 5.4.0 validates exactly one file
  per invocation (verified 2026-12-31: a second file argument is rejected
  "Unrecognized argument", a directory needs `--mode`) — and the decision
  moved (a) defer → (b) implement now (user, interactive prompt); both
  remaining mechanisms shipped. `--fix-markdown` has no probes and stays
  serial under any `--jobs`. The summary shape is unchanged (no new keys);
  findings still drive the exit code. README, docs/user/settings.md,
  docs/user/user-guide.md (CLI-only lists), docs/dev/design.md, and
  docs/roadmap.md (item removed, implementation-order note and
  item-84's settling-event wording preserved against the fleet pass, not
  the item) updated in the same commit; pinned by `tests/test_repair.py`
  and `tests/test_epub.py`.

## v3.13.0 — tagged v3.13.0 (main) (2026-12-31)

- docs: reorganised the documentation into audience folders — `docs/user/`
  (converting books, running the tool), `docs/dev/` (changing the project),
  `docs/agents/` (coding agents), `docs/records/` (history and audit records) —
  and added `docs/index.md`, the navigation hub and canonical home of the doc
  list (every doc grouped by audience, Diátaxis kind tagged per entry).
  README.md gains a §Documentation section near the top; the flat 20-entry
  §Guides list at the bottom is removed in favour of the index. AGENTS.md
  §Docs maintenance points at the index (update it when docs move). All
  cross-links, root-relative doc-path mentions in code comments, and the
  doc-path strings printed by the CLI were rewritten to the new paths;
  CHANGELOG history entries deliberately keep their original paths.
- docs: rewrote the session-start guides into generic procedures —
  `docs/agents/session-start.md` now carries the orientation pass every agent
  session runs (git sync, suite, backlog verification against the repo,
  readiness report), replacing the fill-in prompt template; the machine notes
  move out in favour of pointers to the canonical setup docs.
  `docs/agents/session-start-roadmap.md` now describes the roadmap-item
  session procedure (working on `docs/roadmap.md`: verify the item against
  the file, branch, gates, docs-sync, land immediately) instead of the
  fill-in template, and is self-contained (no dangling §What not to put in
  the prompt cross-reference). AGENTS.md §Session start, `docs/index.md`,
  and `docs/user/fleet-management.md` updated to the new descriptions.
- docs: full documentation audit pass — every doc verified against the code,
  not other docs (the AGENTS.md §Docs maintenance checklist). Drift fixed
  directly in this commit: README (requirements.in package list — tomli +
  watchdog were missing; FreeBSD detection wording; `.progress.json` status
  enumeration; `--benchmark` path-resolution tiers; `launch-gui.sh --no-auto`
  flag; `llama-server` optional/exit-code wording; project-structure tree
  completed with bench.py/setup.sh/environment.lock/Dockerfile/
  docker-compose.yml/requirements.in/lock); CONTRIBUTING (mislinked pytest
  marker); docs/index.md (roadmap "(repo root)" label + audience-folder
  intro); AGENTS.md (the "pre-commit" gate is a manual discipline, not a
  hook); requirements.in (dangling environment-locking.md reference);
  design.md (DPI dropdown missing 192; GUI log-file default; integration-test
  count 6→8; test_structure count 14→39; gui_bridge mappable-flags list;
  pandoc backoff schedule; `sys.executable` not `python3`; integration-marker
  wording aligned with actual default-run behaviour); testing.md (widget-test
  count 23→24 + the B104 out-of-range test bullet; integration count 7→8 +
  the B87/B88 bullet; marker mislinks); git-workflow.md (`mypy .` full scope,
  was `mypy pdfs_to_epub/`); security.md + reimplementation.md (OCR timeout
  is `max(1 h, 15 s/page)`, not a flat 1 h; reimplementation contract: progress
  keys source-relative, full status list, calibredb add <library> <epub>,
  exit-code semantics); maintenance.md (flag mutual-exclusion + `--snapshot`/
  `--verify-restore` exit codes); releases.md (exit non-zero, not 1);
  user-guide.md (GUI log-file default location; `--on-complete` in the merged
  flags; window `none`; retry wording; settings-dialog enumeration → bullets;
  broken sentence; `--fix-epub` paragraph split); troubleshooting.md (GUI log
  path; retry wording; VRAM figure aligned to surya.md §2 — the ~11–12 GB
  figure contradicted the canonical 4.3/4.8 GB records); settings.md (default
  cells `""` → unset = off, matching `None` in DEFAULTS); conda-env-setup.md +
  setup-macos.md (stale `surya` env name → `pdfs-to-epub`); skills (convert:
  `pdfs-to-epub.sh --gui`, the console script has no `--gui`; fleet: the
  SSH/no-IP rule's canonical home is fleet-management.md); BUGS.md (stale
  file:line citations); roadmap.md (BUGS.md severity sections A–D, not A–E);
  history.md (908-test count put in the past tense); refactor-findings.md
  (stale IN PROGRESS status → COMPLETE). Structure pass: design.md's
  two-phase-execution and background-EPUB mega-paragraphs split at topic
  seams; user-guide.md settings-dialog and `--fix-epub` blocks split;
  reimplementation.md `[toc]` removed (under the ~60-line rule).
- docs: index.md §Repo-root conventions — the four repo-root files
  (README.md, AGENTS.md, CONTRIBUTING.md, CODE_OF_CONDUCT.md) are now real
  relative links (`../…`) instead of bold names, matching the linked style
  of every other section in the index.
- fix: CLI `--help` no longer carries internal roadmap-item references —
  the `(roadmap N)` annotations are stripped from the `--reconvert-reason`,
  `--min-pages`, `--max-pages`, `--retries`, `--max-hours`, `--max-size`,
  and `--lm-correct` help strings; behaviour descriptions unchanged (the
  deferred-book note keeps its substance — server health — minus the item
  number).
- fix: CLI `--help` options are now listed alphabetically — the
  `add_argument` calls are reordered hyphen-insensitively (`--benchmark`
  before `--bench-report`), positionals unchanged, and a comment at the top
  of the block pins the ordering invariant for future flags.
- feat: every CLI flag carries a single-dash short alias — `--help`
  now shows both forms (e.g. `-w, --window`, `-k, --backup`). Mapping
  rule: first letter of the flag, lowercase then uppercase, else the
  next free letter alphabetically; all unique (the existing `-v`/`-V`
  kept). The gui_bridge mirror gains the same aliases plus the four
  CLI flags it was missing (`--inbox`, `--inbox-wait`, `--rebuild`,
  `--reconvert` — the inbox pair joins CLI_ONLY_FLAGS, and the docs
  CLI-only lists follow) and is alphabetised like the CLI. Flag tables
  (README, user-guide, design.md) list the short forms; the surface is
  pinned by tests/test_cli_help.py (existence, uniqueness, bridge
  mirror — new row in testing.md).
- fix: strip last internal references from CLI help; add help-surface
  rules and pins — AGENTS.md §Conventions "CLI help surface" records the
  standing rules (every flag carries a unique single-dash short alias;
  options registered alphabetically so `--help` lists them sorted; help
  strings carry no internal item references), the help strings lose
  their last internal references (items 46/47, item-80, item 70, the B99
  cross-ref — the behaviour notes stay: "Per-call budgets stay"), and
  tests/test_cli_help.py gains the ordering + no-internal-reference pins
  (testing.md row updated).
- feat: GUI Help button moved to the far right of the header and the Help
  dialog slimmed from the feature wall to a compact About panel — app name +
  version (canonical `version()` derivation), a clickable link to the project
  page, the MIT license, and the author line, plus four usage bullets; the
  feature/settings detail stays in docs/user/user-guide.md (one canonical home
  per fact). Rich-text dialog (QMessageBox opens the external link); the
  docs-sync pin retargeted: the GUI help must point at the user guide and the
  guide must enumerate the settings surface (the B22 class moved with the
  text); two widget tests pin the far-right placement + the dialog content;
  design.md and the user guide document the Help dialog and (drift fixed in
  the same commit) the previously undocumented ✎ YAML settings.yml editor pane.
- feat: GUI action-button icons + the YAML button relabelled "Config" —
  each action button gains a leading icon to the left of its unchanged label
  (📄 Add PDFs…, 📁 Add Folder…, "-" Remove, 🗑 Clear List, 📜 Show/Hide Log,
  ⚠️ Re-queue Failed; the log toggle keeps the icon in both label states, its
  fixed width raised for the icon); Cancel carries the themed dialog-cancel
  icon (QStyle.SP_DialogCancelButton — the same icon the settings dialog's
  standard Cancel button shows); the ✎ YAML header button reads "✎ Config"
  (the pane still edits settings.yml; object names unchanged, width raised
  for the longer label). README, user guide, troubleshooting, the testing.md
  manual checklist, and design.md follow the label/icon surfaces; a widget
  test pins every button label.
- feat: icons for the remaining pane buttons — the inbox pane's 📂 Choose…,
  🔄 Refresh, 🦠 Quarantine Failed, 🔁 Retry Failed and the config pane's
  💾 Save, 🔄 Reload; the help button keeps its conventional "?" glyph, the
  checkboxes and the Convert button's ▶ are unchanged, and the settings
  dialog keeps its own buttons (separate window). The user guide and design.md
  button references follow, and the widget test pins every label.
- feat: GUI polish batch — three main-window changes: the settings.yml editor
  uses the monospace font so keys stay column-aligned (`_apply_fonts` keeps it
  mono, like the log console, and a `showEvent` re-apply holds it through the
  theme QSS's style polish — a Qt quirk that reset the editor's font to the
  platform monospace alias on non-first windows in a process, observed
  2026-12-31); the Convert button becomes a `HoverButton` —
  while a conversion runs (not paused), hovering reveals "Pause" under the
  pointer and leaving restores the state-correct label (clicking still
  pauses); the Cancel button carries a red background while a conversion is
  in flight and reverts to the theme styling when the run ends or is
  cancelled. Widget tests pin the log console's automatic scrollbar +
  stick-to-bottom autoscroll, the YAML editor's mono font, the hover label
  cycle, and the Cancel red/revert transitions; design.md, the user guide,
  and the testing.md manual checklist follow. User-guide drift fixed in the
  same commit: Cancel stops at the next file boundary (matching design.md
  §Pause/Resume), not "immediately".
- feat: GUI — an empty run now names its reason in the status bar: when the
  discovery filters (page-count band / file-size cap) empty the picked list,
  the worker records which filters ran (`no_work_reason`) and the finish path
  surfaces "Done — 0 of N PDF(s) matched — page-count band (>= X and <= Y
  pages)" instead of the bare zero counts (the log console is hidden by
  default — the motivating report: clicking Convert "did nothing" because the
  saved page-band filtered every queued PDF, with no visible explanation).
  A widget test drives the real start/finish paths and pins the status-bar
  surface; a worker test pins the reason string and the empty summary; the
  page-band filter test additionally pins `no_work_reason == ""` on a
  non-empty run.
- feat: GUI settings dialog gains a "🔄 Defaults" button (the icon follows the
  app's action-button convention — 🔄 is the established restore glyph) — it
  refills every field from `settings.default_settings()` (the CLI's no-file
  defaults: the static schema defaults plus the machine-derived
  parallel/DPI). It only refills the form — OK still applies and Cancel
  discards; the theme is untouched (header toggle). A widget test pins the
  label and the full refill against `default_settings()` (fonts compared
  against the resolved default families, since DEFAULTS carry "" =
  auto-resolve).
- feat: GUI Cancel button gains a "Stopping…" indication — clicking Cancel
  mid-run flips the button to a yellow background ("Stopping…") and the
  status bar reports "Cancelling — the current file finishes first", making
  the between-files cancel semantics visible (Cancel never aborts mid-file
  OCR, B15); `_set_cancel_running` owns the revert (plain label + theme
  styling) at run end. A widget test pins the click → stopping state →
  revert cycle; design.md and the user guide follow.
- feat: GUI interaction batch — confirmations, shortcuts, list display, Open
  Output, ETA tooltip, window geometry: Remove/Clear List confirm before acting
  on a non-empty list (the queue is not persisted, so an accidental clear is
  unrecoverable), and closing the window mid-run confirms before cancelling the
  in-flight conversion (declining keeps the window and the run alive). Keyboard
  shortcuts: Ctrl+Return mirrors the Convert button (start/pause/resume),
  Escape cancels while a run is in flight (no-op when idle) — both
  window-scoped. An Open Output button opens the run's output folder in the
  system file manager (QDesktopServices), enabled once an output folder exists.
  The ETA label carries a tooltip explaining where its estimate comes from. The
  window's size and position persist across launches via QSettings (UI state,
  deliberately not a settings.yml key). Queue entries show the file name +
  human-readable size (the full path travels in the tooltip and item data — the
  display text is never the internal key), with cached page counts appending
  " · N pp" from the item-70 progress cache; the list auto-scrolls to the
  active file when a run reaches it. Widget tests pin all of it (34 → 43),
  including an autouse fixture that auto-answers `QMessageBox.question` so
  pytest-qt's teardown-close of a mid-run window never blocks offscreen; the
  geometry test pins the QSettings round-trip on both platforms (offscreen
  drops x). design.md, the user guide, and testing.md follow.

## v3.12.0 — tagged v3.12.0 (main) (2026-12-31)

MINOR bump rationale (docs/releases.md §Choosing the version): new
user-visible capabilities — the Agent Skills surface (`skills/`, roadmap
101) and chunk-boundary progress lines for long books (roadmap 100);
everything else in this release is fixes (B91/B92/B93/B97/B98), docs,
and repo hygiene.

### Added
- feat: Agent Skills for agent clients (roadmap 101) — `skills/` at the
  repo root packages the project's agent-facing guidance in the Agent
  Skills format (agentskills.io/specification): `pdfs-to-epub-convert`
  (conversion operation), `pdfs-to-epub-repair` (the repair modes),
  `pdfs-to-epub-fleet` (fleet operation). Each SKILL.md carries spec-valid
  frontmatter and links to the canonical docs rather than restating them
  (one canonical home per fact); `tests/test_skills.py` pins the
  frontmatter against the spec (name rules + directory match, description
  length, body under 500 lines). README + AGENTS.md point at `skills/`;
  no pipeline code changes — skills instruct agents, the docs stay
  canonical. Decision (a) via interactive prompt.
- feat: chunk-boundary progress visibility for long books (roadmap 100) —
  each completed OCR chunk of a chunked book emits one `[HEARTBEAT] in
  flight: <book> — N/M pages OCR'd` line through a progress hook installed
  by the CLI run (`surya_worker.set_progress_hook`, wired by `run_conversion`
  around the run and cleared in its finally) — so a long book stays
  judgeable from the log alone without worker probing mid-book (the
  progress-file mtime stalls while the OCR server bursts on huge books).
  The done count seeds from the checkpointed pages in scope (a resumed book
  reports its resumed position); single-dispatch books emit nothing; the
  GUI worker and the stage-chain entry points stay silent (no hook
  installed); best-effort — a raising emitter never kills the book. Pinned
  by three tests in tests/test_surya_checkpoint.py + tests/test_run_state.py;
  design.md + large-library-guide.md §7 synced; roadmap item 100 removed.
- docs: roadmap 101 — Agent Skills adaptation — research the
  agentskills.io specification (SKILL.md frontmatter + scripts/
  references/ assets, progressive disclosure, skills-ref validation),
  create skills from examining the codebase, adapt the code to use them;
  Decision recorded (added at user request; the concrete skill set +
  directory layout is chosen at the cycle's Decide step). The roadmap
  implementation-order note gains entries for 100 (back-fill — b49d598
  added the item without a note update) and 101.
- docs: fleet-management guide (`docs/fleet-management.md`) — a generic
  operational guide for managing a fleet of machines: machine classes and
  roles, SSH access and aliases, fleet state outside the repo
  (`$HOME/fleet/` handoff + scripts), disjoint work assignment
  (`--files-from`, size bands, copy-back), detached launch, monitoring and
  watchdogs (four checks, watch rules), recovery and resume cautions,
  scaling up/down, delegation, troubleshooting patterns. Examples use
  machine classes, not hostnames (repo-hygiene clean); links to the
  conversion case study instead of restating it (one canonical home per
  fact). README docs list updated.
- docs: roadmap 100 — sub-book progress visibility for long books
  (fleet-watch idle-duty idea, observed 2026-12-31: progress mtime stalls
  while the OCR server bursts on long in-flight books; chunk-boundary
  heartbeat lines would let the watchdog judge from the log alone — options
  recorded, Decision pending)
- Repo-hygiene rule + mechanical pin (roadmap 99 follow-up) — `AGENTS.md`
  §Repo hygiene (product-only): personal setup state lives outside the repo
  (`~/fleet/`), user-varying parts are arguments/settings/discovery, facts
  stay and setup goes, setup-leaking files move out wholesale;
  `tests/test_repo_hygiene.py` scans every tracked file for
  hostname/personal-path/machine-id/example-book-title tokens with the
  sanctioned exceptions — a leak fails the suite. `docs/benchmarking.md`
  verify-fleet references point at `~/fleet/scripts/`.
- feat(ocr): mid-book checkpointing (roadmap 97) — a book killed mid-attempt
  (wall-time cap, manager kill, server wedge) no longer loses its in-book
  progress: `run_surya_single` dispatches the OCR in 25-page chunks
  (`surya_worker.CHECKPOINT_CHUNK_PAGES`) and each completed chunk persists
  its per-page results as checkpoint fragments under `<mdc_dir>/.checkpoint/`
  (one JSON fragment per page + a manifest carrying the page-count
  validation key; `_load_checkpoint`/`_save_checkpoint` own the format). A
  resume validates the manifest's page count against the source PDF (mismatch
  discards the checkpoint and removes the folder; undecidable keeps it —
  never-a-hard-gate; corrupt fragments re-OCR only their own page) and
  dispatches only the pages without fragments, merging checkpointed + fresh
  results before the unchanged assembly (the fragments hold the raw per-page
  results — the work unit images/layout/consensus/quality all read — so
  nothing downstream changes). The checkpoint is consumed when the book
  completes. Books at or below the chunk size keep the single-dispatch shape
  (no `--page_range` unless the fast path decided a subset, no checkpoint
  folder). The wall-time check re-runs before every chunk; abandonment and
  deferral propagate as today and the attempt's checkpointed pages survive —
  the wall-time cap turns the redo into a continuation (an abandoned book
  still defers until the cap is raised — roadmap 89 semantics unchanged —
  and its re-attempt continues from the furthest completed page; a manager
  kill consumes no retry — roadmap 88 — and resumes for free). Per-chunk B45
  timeout (`ocr_timeout_seconds(chunk size)`); the server-health probe runs
  once before the first chunk and one `ServerMonitor` spans the attempt's
  chunks (roadmap 98 semantics unchanged). Docs synced: design.md (checkpoint
  entry + pseudocode + `--order` rationale + resume logic + inventory),
  testing.md. Tests: tests/test_surya_checkpoint.py new (11 — unit owner
  round-trip + validation, chunked dispatch + consumption, resume,
  abandon-then-continue, stale discard, no-dispatch, small-book shape) +
  test_ocr_timeout pins updated to the chunked dispatch.
- feat(gui): GUI levers for the new caps (roadmap 96) — four settings keys
  join the schema (`settings.DEFAULTS` + `validate_settings`): `max_hours`
  (number ≥ 0, default `DEFAULT_MAX_HOURS` = 3 — the `--max-hours`
  counterpart; 0 disables), `min_pages`/`max_pages` (int ≥ 0, None = off —
  the page-band counterparts) and `max_size` ("auto" or int ≥ 0 MB, None =
  off — the file-size counterpart); new `validation.check_max_hours` /
  `check_page_bound` / `check_max_size` owners mirror the CLI parsers. The
  GUI worker reads the keys: the wall-time cap replaces its hardcoded
  always-on default (abandon deferral + `run_single_pdf` + the abandonment
  record), and the page band / file-size cap apply the CLI's pure discovery
  filters (`paths.filter_pdfs_by_page_count` / `filter_pdfs_by_size` + the
  item-70 count cache) to the picked list with the CLI's log-line shape.
  SettingsDialog gains the controls (wall-time spinbox, min/max-pages
  spinboxes, Off/Auto/Fixed size combo + MB spinbox — the CLI's value
  space); the CLI reads the keys when the flag is absent (precedence:
  flag > settings.yml > default — `--max-hours` default None). gui_bridge
  maps the four flags onto their keys (CLI_ONLY_FLAGS shrinks; the four
  CLI-only tests become mapping tests). Docs synced: design.md key list +
  items 89/90/91 paragraphs + resume line, settings.md schema + bridge
  lists, user-guide.md (bridge lists, flag table, GUI settings dialog),
  README flag rows, walltime_policy docstrings, GUI help text. Tests:
  test_settings.py (key validation), test_gui_bridge.py (mapping),
  test_gui_worker.py (cap threading + band/size filters), test_gui_widgets.py
  (dialog round-trip).
- feat(ocr): surya server health guard (roadmap 98) —
  new `pdfs_to_epub/server_health.py` (stdlib only — no new dependency):
  the inference server (user-managed, never blind-killed per the fleet
  rules) is probed before each OCR dispatch (`/health`, two attempts with a
  pause between — a transient blip never defers a book; a cold start is
  healthy — the backend spawns one on demand) and periodically during a book
  (`ServerMonitor`: a 3-failure `/health` streak or a token counter frozen
  across the 10-minute wedge window — the fleet wedge rule's zero token
  progress — condemns the server); server discovery mirrors surya's own
  spawn lifecycle (`SURYA_INFERENCE_URL` wins, else the keep-alive
  sentinel's port; backend via `SURYA_INFERENCE_BACKEND` env, else auto —
  vllm on NVIDIA, else llamacpp — through `hardware.detect_gpu_vendor()`);
  token progress read from mlx JSON `/metrics`
  (`summary.generated_tokens_total`) or Prometheus
  (`tokens_predicted_total`, absent on servers without `--metrics` — there
  the health probe alone is the guard). A verdict raises `ServerUnhealthy`:
  the OCR process group is killed and the book is DEFERRED — status
  `deferred` (new `VALID_STATUSES` member), NO retry event (the outage is
  not the book's fault), resumes for free; the guard never kills the server
  (restart per the huge-book rule — roadmap 94). CLI `[DEFERRED]` lines +
  `deferred` summary/JSON keys + per-file code 6 + heartbeat completion;
  GUI counts it as skipped and logs `[DEFERRED]`; `run_pipeline` counts the
  `deferred` result key — never failed; design.md + fleet-handoff §2 +
  troubleshooting.md + user-guide.md + README + surya.md + testing.md
  synced; tests/test_server_health.py new (hermetic) + extensions across
  test_run_state/test_pipeline_run/test_progress/test_gui_worker/
  test_cli_integration/test_fleet_status; the OCR-path test fakes accept
  the health_probe kwarg + conftest gains an autouse healthy-server stub
- feat(fleet): fleet watchdog tick procedure (roadmap 94) —
  the fleet handoff record §2 gains the "Watchdog tick" procedure (user
  decision (a): tick-based via the automation tooling + the item-93 status
  script; no new daemon): probe via the fleet-status script, evaluate per
  the §2 watch rules + huge-book/frozen-worker rules, bounded restart of 1
  per tick (INT → bounded drain ≤12 min → TERM → relaunch via the host's
  launcher), record in the §4 handoff log, escalate to an alert on
  recurrence. The "fleet watchdog (roadmap 94)" automation job (30-min
  tick) now runs it — its manual per-host re-probe steps are superseded,
  its delivery target moved to the live session (the old one was gone —
  the cause of the last failed run), and it is resumed.
- feat(fleet): aggregated fleet status script (roadmap 93) —
  `scripts/fleet-status.sh`: read-only per-host status over ssh — CLI
  liveness + lifetime-average CPU, checkout head vs origin/main with
  code/docs drift classification, the newest [HEARTBEAT] line + the newest
  per-book activity line (bounded 2000-line log tail), .progress.json
  status counts, and the EPUB count under the output dir (symlinked dirs
  followed — the CUDA-laptop shape) as copy-back readiness. KEY=VALUE blocks per
  host + a SUMMARY line each for the item-94 watchdog; per-host log/output
  defaults mirror fleet-handoff §2 roles with FLEET_STATUS_LOG_/OUT_ env
  overrides; never pulls or restarts (fleet-sync.sh owns updates). The
  /fleet-status slash command now runs it; large-library-guide §7, README
  scripts list, testing.md suite table, fleet-handoff §5 pointers synced;
  tests/test_fleet_status.py pins the report contract hermetically (stub
  ssh — incl. an unreach host — stub pgrep/ps, fixture repo + symlinked
  output dir).
- feat(retry): in-run EPUB retry cooldown (roadmap 92) —
  `EPUB_RETRY_ATTEMPTS` 3 → 1: a persistently failing EPUB build is deferred
  after 2 consecutive in-run failures (the initial build failure + the retry
  failure) instead of consuming all three in-run retries; the deferred book
  re-attempts at the next resume, composing with item 88's cross-resume cap
  via the existing failure counter (untouched — one terminal failure event
  either way). The OCR stage dispatches once per run (no in-run retry), so a
  failed book already defers to the next resume. Both front ends share the
  owner; design.md (cooldown entry + EPUB-job paragraphs) + troubleshooting.md
  synced; tests updated + the default pinned in tests/test_epub_retry.py.
- feat(cli): reconvert by recorded failure reason (roadmap 95) —
  `--reconvert-reason REASON` (repeatable, CLI-only) on `--reconvert`
  (usage error without it) replaces the queue restriction with an
  evidence-based selector: `ocr-failed`, `epub-failed`, `retries-exhausted`,
  `abandoned`, `quality-flagged`. Classification reads existing state only —
  `.progress.json` statuses, the failure-reason string separating an EPUB
  failure from an OCR failure (a legacy explicit `epub_done=False` also
  marks it), and the queue's quality reasons; OR across the requested
  reasons, `--files-from` still intersects; resume state unchanged; new
  `paths.classify_reconvert_reasons` + `paths.filter_pdfs_by_reconvert_reason`
  + shared queue reader `paths._read_queue_reasons`; gui_bridge
  CLI_ONLY_FLAGS += reconvert_reason; README + design.md +
  settings.md/user-guide.md CLI-only lists synced.
- feat(cli): file-size cap for a run (roadmap 91) — `--max-size {auto,N}`
  (CLI-only at landing; roadmap 96 adds the `max_size` settings key + GUI
  controls) skips PDFs larger than N MB at discovery: `auto` estimates the
  ceiling from available RAM/VRAM + the hardware tier (memory-proportional
  formula `hardware.auto_max_size_mb` — K = 10 MB per GB per tier,
  fleet-anchored), `N` is a fixed whole-MB ceiling (`0` = no filter). Books
  too large to finish inside one run's wall-time cap (`--max-hours`) still
  consume a slot on every resume; the cap skips them instead. New
  `paths.filter_pdfs_by_size` pure filter (unreadable sizes ride through —
  never-a-hard-gate); composes with the page-count band (AND); resume state
  unchanged; gui_bridge CLI_ONLY_FLAGS += max_size; README + design.md +
  settings.md/user-guide.md CLI-only lists synced.
- feat(cli): page-count band for a run (roadmap 90) — `--min-pages N` /
  `--max-pages N` (CLI-only at landing; roadmap 96 adds the
  `min_pages`/`max_pages` settings keys + GUI controls) convert only PDFs
  within the inclusive
  page-count band, AND-combined; counts resolve through the item-70
  page-count cache (`progress.page_counts_for` — probe-and-persist, so a
  resume never re-probes), undecidable counts ride through with a warning
  (never a hard gate), applied after the `--files-from`/`--reconvert`
  restrictions; resume state unchanged; new `paths.filter_pdfs_by_page_count`
  pure filter; gui_bridge CLI_ONLY_FLAGS += min_pages/max_pages; README +
  design.md + settings.md/user-guide.md CLI-only lists synced; tests added
  in tests/test_pipeline_paths.py + tests/test_cli_integration.py +
  tests/test_gui_bridge.py.
- feat(retry): size-tiered cross-resume retry cap (roadmap 88) —
  `--retries {auto,N}` (CLI-only): `auto` (default) caps a failed book by
  size tier — <250 pp: 3 retries · 251–500: 2 · 501–1000: 1 · 1001+: 0 —
  across both the extraction and EPUB-creation stages; `N` is a fixed cap
  override (0 = no retries). New `retry_policy.py` — the single owner:
  `resolve_cap()` (a fixed override skips the page-count probe; `auto`
  resolves the tier through the item-70 cache; unmeasured → the
  smallest-book cap 3 — a failed probe may be transient and an
  unmeasurable file fails fast anyway) and `record_failure()`, called by
  the OCR-failure branch and the cli.main EPUB-failure pass. `progress.py`
  gains the `retry_attempts` section + `record_retry_failure` /
  `load_retry_attempts` (counter, reason, status, timestamps under one
  lock — the failure event is atomic; the section is carried by every
  writer, like the item-70 cache). Only terminal failure events count — a
  manager kill or hard crash records nothing and the book resumes for
  free (the user's refinement); in-run retries (item 25's EPUB-build
  retry, pandoc's attempts, LM chunk retries) are untouched. At the cap
  the book is marked `retries-exhausted` — skipped on every resume
  (status code 4, JSON `retries_exhausted`, summary line "Retries
  exhausted: N"), `--reconvert` bypasses like the done mark; gui_bridge
  CLI_ONLY_FLAGS += retries + mirror parser (warn-and-ignore, the
  item-68/70/85 precedent). README + settings.md + user-guide.md
  CLI-only lists + design.md + testing.md synced; 18 new tests — 6 in
  tests/test_retry_policy.py (tier boundaries, override resolution,
  recorder semantics, manager-kill consumes nothing) + 3 in
  test_progress.py + 5 in test_run_state.py (resume skip, force bypass,
  fixed-cap exhaustion, free interrupt, real-page-count tier probe) + 3
  in test_cli_integration.py + 1 in test_gui_bridge.py.
- feat(walltime): per-book wall-time cap (roadmap 89) —
  `--max-hours N` (CLI-only), default 3 h always-on applying to every run
  including the GUI worker; `0` disables. New `walltime_policy.py` — the
  policy owner: `DEFAULT_MAX_HOURS` (3.0), `WallTimeAbandoned`,
  `make_deadline()` (measured from the worker start — the `process_pdf` /
  `run_single_pdf` entry — so a queued book is never penalised for
  waiting), `abandon_retry_due()` (only a strictly higher or disabled cap
  re-attempts an abandoned book). Enforcement threads the deadline through
  the OCR path — StageContext → `OCRBackend.run` → `run_surya_single` →
  `_run_ocr_subprocess`: the effective subprocess timeout is the tighter
  of the per-call (B45/B99) budget and the remaining wall time, so one
  owner enforces the cap exactly under `--jobs > 1` with no cross-thread
  kill race — a mechanism divergence from the item's "cancel the current
  job" wording, chosen at Implement (user decision 2026-12-31: deadline
  threading). A wall-bound timeout (or a cap already spent before the
  call) raises `WallTimeAbandoned`; a per-call timeout stays a normal
  failure that consumes a retry (roadmap 88). Abandonment semantics (the
  manager-kill convention): an abandoned book records NO terminal failure
  event — item 88's counter stays unchanged and it resumes for free.
  `progress.py` gains the `abandoned` status + the `abandon_caps` section
  + `record_abandonment` / `load_abandon_caps` (status + cap + reason +
  terminal stamp under one lock — no retry-counter touch; the section is
  carried by every writer, like the item-70 cache and the item-88
  counter). On every resume the book is deferred (never blocks the queue)
  unless the current cap is strictly higher — raising `--max-hours`
  converts it, `0` re-attempts, `--reconvert` bypasses like the done mark
  (user decision 2026-12-31: skip-until-cap-raised, the cap recorded in
  `.progress.json`); a missing recorded cap re-attempts (self-heal). The
  GUI worker applies the always-on default (no settings key yet — the
  GUI-surface precedent) + the same deferral, counting an abandonment as
  skipped (never failed) with an `[ABANDONED]` log line; the dry-run plan
  mirrors the deferral branch. The CLI reports `abandoned` +
  `abandoned_deferred` in the summary and JSON, per-file code 5, and the
  heartbeat counts an abandoned book as completed (it consumed its cap
  and moved on); the exit code is unaffected by abandons. The public batch
  API `run_pipeline` takes the same `max_hours` parameter (default the
  always-on cap) and counts abandonments in its `abandoned` result key —
  never `failed` (the exception from the ocr-only path is caught per book;
  bench.py consumes the shape via `.get()`, the row schema is unchanged).
  gui_bridge CLI_ONLY_FLAGS += max_hours + mirror parser (warn-and-ignore, the
  item-68/70/85/88 precedent — roadmap 96 replaces this with the `max_hours`
  settings key mapping). README + settings.md + user-guide.md
  CLI-only lists + design.md + testing.md synced; 31 new tests — 15 in
  tests/test_walltime_policy.py (policy units, abandon storage, surya
  wall-bound-vs-per-call timeout classification + pre-call check, pipeline
  abandonment statuses) + 16 extensions (6 in test_run_state.py — abandoned
  recording, resume deferral/re-attempt/force, heartbeat counter; 4 in
  test_cli_integration.py — flag parsing, wiring, deferral, reporting;
  3 in test_gui_worker.py — deferral, dry-run mirror, WallTimeAbandoned
  recording; 2 in test_pipeline_run.py — the batch-API abandoned count,
  full-path dict + ocr-only exception catch; 1 in test_gui_bridge.py —
  CLI-only ignore) + 2 pins updated (test_progress VALID_STATUSES,
  test_pipeline_run exact result shape).
- feat(repair): cover preservation on rebuild (roadmap 87) — `--fix-epub
  --rebuild` keeps the book's cover: the cached `cover-<stem>.png` beside
  the Markdown still wins (roadmap 74), and when absent the cover is
  extracted from the original archive's OPF — `epub.extract_cover`
  (EPUB3 `cover-image` property or EPUB2 cover meta; read-only OPF
  location through the container rootfile with a sole-`.opf` fallback;
  the href resolved through `_resolve_in_archive`; the extension sniffed
  from magic bytes, undecidable → `.png`) — and `_rebuild_cover` writes
  it beside the Markdown under its real extension so later rebuilds
  re-use it (a dry run rides a temp file the caller removes, nothing
  written). `_cached_cover` extends its lookup to `.jpg`/`.jpeg`. The
  book is built cover-less only when the archive carries no cover (the
  roadmap 74 contract). cli.py help + README flag table + user-guide.md +
  design.md synced; 6 new tests in tests/test_repair.py (hermetic cover
  fixtures — EPUB3/EPUB2 extraction, magic-byte sniffing, dangling href,
  dry-run no-write, cached-wins).
- feat(cli): `--reconvert` reconverts the reprocessing-queue books (roadmap
  85) — the queue (`.reprocess.jsonl` beside the output root — items 46/47
  quality flags and item-80 repair-triage records) gets its designed
  full-OCR consumer: `paths.filter_pdfs_by_queue` bridges the queue to the
  convert list (every record's source resolved via the new
  `paths.queue_source_pdf` — standard PDF keys as-is, repair-triage md/epub
  keys through the same-stem sibling then the layout inversion; malformed
  lines and undecidable records skipped; a missing/unreadable queue warns
  and converts everything discovered — the `--files-from` convention). The
  run bypasses the done mark for queued sources (`RunConfig.force` — the
  done-skip and EPUB-only-rebuild branches bypassed in `run_conversion`)
  and re-OCRs over the existing Markdown (`process_pdf(force=True)` —
  overwrite in place, the item-47 design); the EPUB jobs relaunch with
  force (overwrite in place — `launch_epub_job`/`_make_epub_bg` gain the
  `force` bypass; the build's mtime freshness check still guards). CLI-only
  — `gui_bridge` CLI_ONLY_FLAGS += reconvert. README flag table + design.md
  (queue paragraph + CLI-specific entry) + settings.md/user-guide.md
  CLI-only lists + user-guide queue paragraph + flag table synced; 10 new
  tests — 6 in tests/test_pipeline_paths.py, 2 in tests/test_run_state.py,
  1 in tests/test_epub_retry.py, 1 in tests/test_cli_integration.py.

### Changed
- feat(lm-correction): era-aware triage guard extended to repair-triage
  records (roadmap 86) — the archaic-era skip (item 57) now covers item-80
  repair-triage records: the repair-mode triage rescore uses the same
  word-form metric item 57 made era-aware, so a pre-1826 book could queue a
  spurious needs-reconversion verdict. `lm_correction._repair_triage_archaic`
  resolves the era through the original source — the source PDF beside the
  EPUB (same folder, same stem — the default layout) or the layout-inverted
  PDF derived from the Markdown (`is_archaic_era` — the curated OPF wins);
  otherwise the EPUB's OPF `dc:date` via the new `epub.epub_year` (read-only
  OPF location — container rootfile / sole-`.opf` fallback — the shared
  `_year_from_date` extractor); undecidable → the standard path, never
  raises. Same verdict (skipped-archaic) and counter (skipped_archaic);
  book-quality and agreement-fail behaviour unchanged. design.md
  (LM post-correction entry) + README `--lm-correct` queue-producer accuracy
  (item-80 gap fixed in the same commit) synced; 5 new tests in
  tests/test_lm_correction.py (hermetic — dated-EPUB fixtures, curated-OPF
  fixtures).
- docs: roadmap candidates 85–87 added (post-v3.11.0 triage, decisions via
  interactive prompts) — 85 (--reconvert, 5/10): CLI --reconvert consumes
  the reprocessing queue (.reprocess.jsonl — items 46/47 quality flags +
  item-80 repair-triage verdicts) and re-runs conversion on the queued
  source PDFs (paths.filter_pdfs_by_file_list bridge + run_conversion
  loop) — closes the full-OCR-reprocessing consumer gap item 47 designed;
  Decision (a) implement now, defaults resolved (done-mark bypass for
  queued sources, overwrite in place, all reasons trigger; --reasons
  filter deferred). 86 (era-aware triage guard, 3/10): extend
  lm_correction.py's archaic-era guard to repair-triage records
  (skip-archaic verdict, same counter; era resolved through the original
  source — curated OPF wins); Decision (a) implement now. 87 (cover
  preservation on rebuild, 2/10): extract the cover from the original
  EPUB's OPF when no cached cover PNG exists and pass it through
  make_epub's cover kwarg (written beside the Markdown for reuse) —
  closes item 74's cover-less rebuild fallback; Decision (a) implement
  now. Implementation-order note + Last-reviewed updated — cycles start
  at Implement with 87, then 86, then 85.

### Fixed
- fix: GUI settings dialog preserves out-of-range cap values (B104) —
  the spin ranges were narrower than the validated settings space, so
  opening the dialog and saving silently clamped valid values:
  max_hours 200 -> 96.0, page bounds over 1 000 000 -> 1 000 000, and
  sharpest max_size 0 -> 1, flipping no-filter -> skip-everything-over-
  1MB — violating the settings round-trip invariant (load -> save ->
  load identical). The ranges now match the validated space documented
  in docs/settings.md (any non-negative value, unbounded above — Qt's
  integer max is the practical ceiling; the MB spinbox starts at 0 so
  0 = no filter round-trips). Pinned by
  test_settings_dialog_cap_controls_preserve_out_of_range_values.
  Decision (2026-12-31): widen the spin ranges to the validated space
  (user, interactive prompt — option (a) fix-all-first). BUGS.md entry
  removed.
- fix: heartbeat counts resume-skips as completed and clears them from
  queued (B103) — the resume-skips (retries-exhausted / abandoned-deferred)
  are skipped at dispatch and never entered `_handle_jobs`, so they sat in
  "queued" forever and inflated the ETA denominator on resume runs. The
  heartbeat now subtracts them from queued AND counts them in completed
  (they are instant, so counting them zeroes the ETA — truthful: nothing
  remains that will consume wall time); the `_Heartbeat` docstring's promise
  (total - dispatched - resume-skipped) now holds in both terms. Pinned by
  test_heartbeat_resume_skips_leave_queue_and_zero_eta. Decision
  (2026-12-31): subtract from queued AND count in completed (user,
  interactive prompt — option (a) fix-all-first). BUGS.md entry removed.
- fix: token-progress counter match is exact, not a prefix (B102) — the
  Prometheus scan matched `line.startswith("tokens_predicted_total")`,
  which also matched the export's own companion lines
  (`tokens_predicted_total_created` / `_bucket`); if one preceded the
  sample line, `ServerMonitor.check` baselined the constant creation
  timestamp instead of the counter and would call a wedge after 600 s while
  the server was generating tokens → book deferred. The scan now compares
  the exact metric name (the label set is stripped, so a labelled vllm
  sample line still matches); comment lines never match. Latent on current
  servers (prometheus_client emits the sample first; llama.cpp emits no
  `_created`) — fragility against export reordering. Pinned by two tests.
  Decision (2026-12-31): exact metric-name match (user, interactive prompt
  — option (a) fix-all-first). BUGS.md entry removed.
- fix: every completed chunk persists its checkpoint, not only the
  multi-chunk case (B101) — the roadmap-97 save was gated on
  `len(dispatch_chunks) > 1`, so a resume whose remaining pages fit one
  chunk (e.g. 50/60 checkpointed, 10 left) completed that chunk without
  persisting it; a kill between chunk completion and the Markdown write
  (quality pass + image extraction + md write run after the loop) lost the
  chunk's work and the next resume redid those pages. The save now runs for
  every completed chunk (the module docstring's "each completed chunk
  persists" contract now holds in all shapes); the completion consumption
  still deletes the folder, so fresh single-dispatch runs end exactly as
  before; the roadmap-100 boundary line stays multi-chunk-only. Pinned by
  test_single_chunk_remainder_resume_checkpoints_its_chunk. Decision
  (2026-12-31): persist every completed chunk (user, interactive prompt —
  option (a) fix-all-first). BUGS.md entry removed.
- fix: server-health probe gated on having a dispatch (B100) — the
  roadmap-98 probe ran for every book in the `need_ocr` branch, so a
  resumed book whose every planned page was already checkpointed (zero
  dispatches needed) with a dead server was deferred instead of
  completing from its fragments — while the wall-time cap (checked
  inside the chunk loop) did not gate the zero-dispatch case. The probe
  is now gated on `dispatch_chunks` being non-empty: both caps bind
  attempts, not books that need none. design.md health-guard entry
  synced (also correcting the pre-chunking "before each OCR dispatch /
  after the wall-time check" wording against the code shape); pinned by
  test_fully_checkpointed_book_ignores_unhealthy_server. Decision
  (2026-12-31): gate the probe on dispatch_chunks (user, interactive
  prompt — option (a) fix-all-first). BUGS.md entry removed.
- quote-aware tag scan in the balancer (B98) — the tag regex ended a
  match at the first `>`, so a `>` inside a quoted attribute value
  (`<span title="a>b"/>`) misread a well-formed self-closing tag as an
  unclosed open and the B87 gate fired, appending a spurious close. The
  scan is now quote-aware (double- and single-quoted attribute values are
  consumed as units); unbalanced-quote garbage falls back to the
  first-`>` misparse (conservative, no regression). The count gate and
  the per-line pass share the one regex. Pinned by three tests in
  tests/test_epub.py; design.md synced.
- nav empty-href anchors are same-document references (B97) — the
  structural pass dropped `<a href="">` anchors as dangling, though
  HTML5 treats an empty href as a reference to the current document (the
  same rationale B88 applied to fragment-only `#…` hrefs). The skip now
  covers empty hrefs too; a healthy book stays byte-identical. Pinned by
  a test; design.md synced.
- `--pages` validation covers only books the run will process (B93) — the
  range was validated against EVERY discovered PDF before `init_resume`,
  so a resumed run whose range exceeded a previously-converted
  (done-skip) book's page count exited 2 even though that book was
  untouched. The validation now runs below `init_resume` and skips
  done-skip books through the shared `resolve_resume` owner (the
  conversion loop's own check); `--reconvert` (force) bypasses the done
  mark so those books validate like any other; best-effort probe
  semantics unchanged. Pinned by two tests in tests/test_pages.py;
  design.md synced.
- entity-safe structural repair parsing (B91) — `_reconcile_opf` and
  `_repair_nav` skipped the whole document when an HTML named entity
  (`&nbsp;` etc., common in calibre-era EPUBs) made `ET.fromstring`
  raise, so genuinely dangling OPF/nav entries went unrepaired. A shared
  helper (`epub._entity_safe_xml`) replaces known HTML5 named entities
  (stdlib `html.entities.html5`) with numeric character references before
  the parse; the XML predefined five and unknown names pass through
  untouched, so the undecidable skip and the churn-free rewrite-only-on-
  repair guarantee hold. Mechanism note: the recorded triage decision
  named `html.entities.codepoint` (no such attribute) — the implementation
  uses `html.entities.html5` (more complete: case variants included).
  Pinned by five tests in tests/test_repair.py; design.md/user-guide.md
  synced.
- `--fix-markdown` + `--fix-epub` conflict error (B92) — the two repair
  modes silently pre-ordered: passing both ran only the markdown table
  and ignored `--fix-epub` (and `--rebuild` passed its validation only
  to be silently ignored). The CLI now fails fast with a mutually-
  exclusive conflict error (exit 2) before any mode dispatch, matching
  the existing option-conflict convention; pinned by a CLI test, and
  README/user-guide/design.md updated in the same commit.
- OCR subprocess timeout budget raised 10 → 15 s/page (B99) —
  `ocr_timeout_seconds` now caps at `max(1 h, 15 s/page)`: three dense
  scans on a slower M1 Pro machine exceeded the B45 10 s/page
  calibration — a 314 pp book (3600 s floor), 530-page and 679-page
  plans (5300 s, 6790 s); each logged
  "OCR failed" and the CLI skipped-and-continued, and every resume retry
  re-fails with the identical budget. The 15 s/page rate gives a 30–50%
  margin on the observed lower bound (floor boundary moves 360 → 240
  pages; 314pp → 4710 s, 682pp → 10230 s, 1088pp → 16320 s); the
  escalation path (per-hardware budget) is recorded in BUGS.md. design.md
  timeout appendix + testing.md synced; tests updated to the new boundary
  and pin the observed slow-MLX plans.

### Docs
- docs: release-readiness re-audit after B100–B104 — two stale "before
  each OCR dispatch" wordings corrected against the B100 gate shape
  (server_health.py module docstring, docs/surya.md §Server resilience);
  no other findings (design.md checkpointing entry already B101-accurate,
  its health-guard summary carries the gate detail). No findings block
  the release.
- docs: v3.12.0 release-readiness pass — docs audit found one trivial
  drift (design.md mid-book-checkpointing entry: the single-dispatch
  enumeration missed the fully-checkpointed case — fixed in the same
  commit); bug sweep (fresh review of the post-v3.11.0 cap surfaces —
  retry cap, wall-time cap, server-health guard, mid-book checkpointing,
  heartbeat, GUI cap levers; every finding probe-confirmed) filed
  B100–B104 (Low) + three §E observations; refactor/cohesion scan found
  no candidates (policy modules single-owner, no duplication). No
  findings block the release.
- docs: roadmap.md anti-bloat trim (user request 2026-12-31) — dropped
  the two append-logs that had grown the file to 104 KB: the 61 KB
  Landed history and the ~16 KB cumulative Last-reviewed line. The
  roadmap now carries only the format/lifecycle spec + the live backlog
  (3 open items: 67/77/84, each with its recorded Decision); done
  history stays in CHANGELOG.md (canonical). Capped convention recorded
  in AGENTS.md §Roadmap discipline + the roadmap §Implementation order:
  each landing replaces a one-line "Last landed" pointer (never appends
  mechanism detail); the "Last reviewed" line carries only the latest
  round — replace, never append. 104 KB → 18 KB.
- post-release bug triage pass (B91/B92/B93/B97/B98) — every open bug
  re-validated by repro against current main, all confirmed: B92 the
  repair-mode silent pre-order, B91 the entity-skip of the structural
  pass (nav + OPF), B93 the pre-resume `--pages` validation over
  done books, B97 the empty-href nav drop, B98 the quoted-`>` tag
  misparse. Fix decisions recorded on each entry — B92 conflict error
  (exit 2, both repair flags), B91 entity-safe parsing (known HTML
  named entities → numeric character references before `ET.fromstring`,
  both structural paths), B93 validate processed books only (move below
  `init_resume`, done-skip via the shared `resolve_resume` owner), B97
  extend the same-document skip to empty hrefs, B98 quoted-aware
  `tag_re`; stale line references refreshed against the code
  (epub.py:295/786–790/859–862/871–876, cli.py:667/679/1141–1157/
  1504–1512/1518).
- design.md §CLI-specific design — "Two-phase execution" clarification: the
  CLI's dispatch loop (Phase 1) runs OCR + metadata injection only; every
  EPUB build for a freshly converted book launches at the drain (the
  crash-resume-exact boundary, B83), so the heartbeat's converted /
  EPUBs-built counters legitimately sit at 0 through the OCR phase; the
  EPUB-REBUILD resume branch and the GUI's per-book EPUB launch are the two
  boundaries. user-guide.md heartbeat note cross-references it.

## v3.11.0 — tagged v3.11.0 (main) (2026-12-31)

### Added
- feat(repair): repairability-triage → reprocessing-queue wiring
  (roadmap 80) — the repair modes' needs-reconversion verdicts now both
  say it and queue it: `repair._queue_reprocess` appends one
  `{source, stem, reason: "repair-triage"}` record to
  `<root>/.reprocess.jsonl` beside the repair root (a single-file PATH
  queues beside the file's own directory) per needs-reconversion record
  — the queue shape `book_quality.append_reprocess_queue` writes and
  `run_lm_correction` reads — best-effort (an unwritable queue is logged,
  never fatal), dry runs never queue, the consumer dedupes by source so
  repeated passes are safe. Both repair summaries gain a fixed-shape
  `queued` count + a summary-line segment; `exit_code_for` unchanged (the
  verdict stays advisory). The queue consumer accommodates the new
  keying (repair-triage records are keyed by the repaired file, not the
  source PDF): `lm_correction._resolve_queued_markdown` resolves an
  `.md` source directly and an `.epub` source through the layout
  derivation with the explicit-output sibling convention as fallback;
  `_resolve_rebuild_target` rebuilds an `.epub`-keyed record in place and
  an `.md`-keyed record by the layout convention (explicit output —
  beside the Markdown; default — beside the source PDF, inverted through
  the source-relative relative path); an undecidable target is a recorded
  verdict (missing-markdown / a skipped rebuild — the corrected Markdown
  stands), never a raise; standard PDF-keyed records keep their exact
  prior behaviour. `book_quality.append_reprocess_queue` docstring lists
  the new reason. README flags + user-guide.md + design.md (both repair
  modes, the LM post-correction entry, the queue description) synced.
  9 new tests — 4 in tests/test_repair.py (producer: queue record shape,
  dry-run no-queue, single-file root) + 5 in tests/test_lm_correction.py
  (consumer: md/epub keying in both layouts, undecidable target skips
  the rebuild).
- feat(repair): structural EPUB doctor for the in-place repair path
  (roadmap 78) — `--fix-epub` now reconciles the EPUB package structure
  over every repaired archive, the one surface the content-document passes
  never touched: `epub.compute_structural_repairs` (pure, ElementTree-based)
  runs container.xml → OPF manifest↔spine → EPUB3 nav. `_locate_opf`
  repoints a dangling container rootfile to the sole `.opf` entry and
  writes a standard container (after the mimetype) when one is missing —
  both only when exactly one `.opf` exists; `_reconcile_opf` drops
  xhtml-family manifest items whose href does not resolve inside the
  archive with their itemrefs (`manifest_dangling`) and every spine
  itemref whose idref resolves to no manifest item (`spine_dangling` —
  non-xhtml items are never dropped on their own, an unparseable OPF is
  left untouched); `_repair_nav` drops the `<li>` around any `<nav>`
  anchor whose href does not resolve relative to the nav document's
  directory (`nav_dangling`). `STRUCTURAL_REPAIR_CATEGORIES` joins the
  record's findings (fixed shape across repair AND rebuild records),
  feeds `findings_total`/the exit code, and renders in the REPAIRS
  column. Every finding is an actual repair — a healthy archive comes
  back byte-identical, only damaged files are rewritten (declaration/
  DOCTYPE prologs preserved verbatim across the ET round-trip), and the
  pass is idempotent. The `--rebuild` path skips it — pandoc re-derives
  the structure from the source Markdown (the recorded post-74 decision:
  implement anyway — the doctor serves no-source EPUBs, whose in-place
  patching previously left structural damage in place). Decision line
  recorded on the roadmap item (user, interactive prompt). README flags
  + user-guide.md + design.md synced. 9 new tests in tests/test_repair.py
  (hermetic — structural zip fixtures, pure engine assertions, monkeypatched
  epubcheck probe).
- feat(repair): `--fix-epub --rebuild` re-derives EPUBs from the source
  Markdown (roadmap 74) — an opt-in modifier on `--fix-epub` (CLI-only; the
  GUI bridge reports it ignored; `--rebuild` without `--fix-epub` is a usage
  error, exit 2). Each EPUB whose source `<stem>.md` exists beside it (the
  output-layout placement — run `--fix-markdown` on the tree first) is
  re-derived through `epub.make_epub` with the pipeline conventions
  (`use_resource_path=True`, defaults; `force=True` — `make_epub` gains the
  keyword, default False, every existing call site unchanged — so an
  explicit rebuild bypasses the freshness skip); the cached
  `cover-<stem>.png` beside the Markdown (the `cover.cover_image`
  convention) is embedded when present, otherwise the book is built
  cover-less. The original zip entries are held in memory and restored when
  the build fails (status `rebuild-failed`, after count re-aligned — a
  failed rebuild never leaves the book broken, missing, or partial) or when
  the worse-than-before guard undoes a regressed rebuild (status `restored`
  — roadmap 75 reuse). EPUBs with no source Markdown fall back to the
  in-place patching path (summary `no_source` count). Records keep the
  `repair_epub_file` shape (fixed-shape zero findings); triage (roadmap 73):
  clean baseline stays clean, undecidable probe undecidable, otherwise the
  standard epubcheck mapping. Summaries gain fixed-shape `rebuilt`,
  `no_source`, `rebuild_failed` keys (zeros without `--rebuild`);
  `exit_code_for` treats `rebuild_failed` as findings; the summary line gains
  a `rebuild:` segment. README flag table + user-guide.md (example + rebuild
  section + CLI-only list) + design.md + settings.md (CLI-only list) synced.
  12 new tests (tests/test_repair.py — hermetic fake `make_epub` seam, zip
  fixtures, monkeypatched epubcheck probe; tests/test_epub.py — force bypasses
  the freshness skip).
- feat(repair): repairability triage for both repair modes (roadmap 73) —
  every file repaired by `--fix-markdown`/`--fix-epub` now carries a
  `triage` verdict — clean / repaired / partial / needs-reconversion /
  undecidable — so the tool says when it cannot fix a book and the
  quality-flag workflow knows to re-convert instead of re-repair. Markdown
  is rescored through the existing quality scoring (`book_quality.
  book_metrics` word-form ratio against the bundled 10k vocabulary —
  single-sourced with the pipeline's own gate, no new computation): at/above
  `BOOK_FORM_RATIO_MIN` → repaired; improved but below the bar → partial;
  not improved → needs-reconversion; short-book/missing-vocabulary/
  unreadable → undecidable. EPUB compares its epubcheck ERROR/FATAL
  residual against the pre-repair baseline (the shared probe): cleared →
  repaired; improved → partial; not improved — including a guard-restored
  record (roadmap 75, after count re-aligned to before) → needs-re-
  conversion; undecidable probe → undecidable. Advisory throughout — the
  verdict is recorded per file (the machine-readable `--json` surface),
  counted in the summary's fixed-shape `triage` map, and shown in the
  table's TRIAGE column + summary line; it never gates the repair or the
  exit codes. README flags + user-guide.md + design.md (both repair-mode
  entries) + roadmap.md (item removed; implementation-order note + landed
  history) synced. 10 new tests in tests/test_repair.py (hermetic — pure
  verdict mappers, monkeypatched epubcheck probe, vocabulary fixtures).
- docs: roadmap — item 76 closed as moot — both repair modes already emit
  the JSON repair summary via the shared `emit_json` seam (verified
  end-to-end: `--fix-markdown --json` / `--fix-epub --json` print one
  machine-readable object with the per-file records, the human table
  suppressed; pinned by test_cli_fix_markdown_json / test_cli_fix_epub_json
  since 71/72 landed — `git log -S` confirms the surface landed with them);
  moved to Section A per the item-16 precedent (user, interactive prompt);
  implementation-order note updated — cycles start at Implement with 73.
- feat(repair): repair safety bundle (roadmap 75) — two pure safety wins on
  the on-demand repair modes. (1) `--fix-epub` worse-than-before guard: when
  the after-repair epubcheck ERROR/FATAL count exceeds the pre-repair count
  (both decidable), the repair is undone — the original zip entries held in
  memory are re-zipped back (the exact pre-run state for every backup state,
  including `--no-backup`, a failed backup copy, and a stale "kept" backup
  this repair must not undo past), the record is flagged `status: "restored"`
  with its after count re-aligned to the before count, the summary gains a
  `restored` count, the STATUS column shows `restored` (outranking the
  backup-kept display rule), and `exit_code_for` treats it as findings — a
  repair must never make a book worse; improved/equal repairs stay and
  undecidable probes (None counts) never fire the guard; the guard applies
  to the real run only (dry runs report the counts for judgment). (2)
  atomic Markdown writes: `repair_markdown_file` writes through
  `_write_text_atomically` (tmp in the target directory + `os.replace`,
  permission bits preserved — mkstemp creates 0600), so a crash mid-write
  never leaves a half-written file (the `_write_repaired_zip` convention
  applied to the Markdown path). README flags + user-guide.md + design.md
  (both repair-mode entries) + roadmap.md (item removed; implementation-
  order note + landed history) synced. 8 new tests in tests/test_repair.py
  (hermetic — monkeypatched epubcheck probe + os.replace failure injection).
- feat(cli): `--order pages` page-count processing order (roadmap 70) — the
  `--order` choices gain `pages` (fewest pages first): bytes is a poor
  OCR-cost proxy (the fleet scan found the size-ordering misordering benign,
  but the CUDA-laptop band holds the OCR tail and page count is the honest planning
  signal). `progress.page_counts_for` resolves the counts for the final list
  before ordering: the `.progress.json` `page_counts` cache (source-relative
  keys — portable across hosts, roadmap 64 convention; carried by `_read_all`
  so every writer preserves it, normalised by `_normalize_legacy_keys`)
  serves prior measurements, only the misses are probed through the shared
  `pdfinfo.pdf_page_count` owner (never raises — pypdfium2 optional) and
  persisted back (a failed probe is not cached — retried next run); the
  pre-pass is one-time (~30–60 s over a full library; negligible with
  `--files-from`). `paths.order_pdfs` pages mode sorts ascending, ties by
  path, `None`/missing counts last. Page count alone over-ranks cheap
  born-digital transcripts (the fast path mutes the misordering) — a
  planning aid, not a magic ordering; smallest-first remains the
  restart-friendly default (item 68 rationale). Decision at the CUDA-laptop
  boundary migration tick (user, 2026-12-30): implement now — the CUDA laptop
  the natural first
  user; its launcher switch to `--order pages` is a follow-up at its next
  restart boundary (recorded in fleet-handoff.md §2). CLI-only — the GUI
  bridge reports `--order` ignored (unchanged). README flags + design.md
  --order entry + roadmap.md (item removed; implementation-order note +
  landed history) synced. 7 new tests (2 paths-ordering + 4 progress-cache +
  1 CLI-integration dispatch steering with inverted byte sizes; the existing
  empty-mode test extended).
- feat(cli): `--fix-markdown [PATH]` on-demand Markdown repair (roadmap 71) —
  an early-exit CLI mode repairing OCR-derived Markdown in place through the
  same engine the EPUB build uses: PATH resolves to a single `.md` file or a
  folder walked for `*.md` (bare flag → the working directory; no output/
  source fallback chain — the repair target is the user's own markdown tree).
  Prerequisite refactor landed with it: `epub.sanitize_markdown` split into
  the pure `compute_markdown_repairs(text)` engine + an in-place wrapper that
  now returns per-category findings (`REPAIR_CATEGORIES` — every key always
  present) so `--dry-run` and the real run share one code path; the pipeline
  call site ignores the return value. The asterisk escape gains an idempotency
  guard (`(?<!\\)` — `\*` stays `\*`), so repeated repairs are stable (a
  re-run of `--fix-markdown` finds nothing). Backup default-on: `<stem>.bak`
  copied (`shutil.copy2`, exact original bytes) before the repair write;
  `--backup[=EXT]` overrides the extension (replaces the `.md` suffix —
  `--backup=orig` → `book.orig`), `--no-backup` disables it; an existing
  backup wins — the true original is never overwritten by a later run
  ("kept"). `--dry-run` computes the repairs and prints a file |
  repairs-by-category | status table without writing. Exit 0 clean / 1
  findings / 2 usage error (bad path, non-`.md` file, empty directory — the
  `--corpus-verify` convention); `--json` emits the summary. `--backup`/
  `--no-backup` require `--fix-markdown` and conflict with each other (exit 2,
  validated in main before dispatch). Caveat documented: the repairs target
  OCR-derived Markdown feeding pandoc — safe on hand-written Markdown (the
  legacy-emphasis gate keeps real emphasis raw) but not a general-purpose
  formatter. CLI-only — gui_bridge CLI_ONLY_FLAGS += fix_markdown, backup,
  no_backup; README flags + design.md (new Markdown-repair-mode entry +
  markup-sanitisation refactor/idempotency notes) + settings.md/user-guide.md
  CLI-only lists + user-guide.md §Environment & maintenance + testing.md
  layout table synced; 28 new tests in tests/test_repair.py (hermetic) +
  16 existing tests updated to the findings contract (15 in test_epub.py,
  1 in test_epub_integration.py).
- feat(cli): `--fix-epub [PATH]` post-hoc EPUB repair (roadmap 72) — the
  counterpart of `--fix-markdown` for built EPUBs: PATH resolves to a single
  `.epub` file or a folder walked for `*.epub` (bare flag → the working
  directory; same target semantics). Each archive is unzipped; every
  `*.xhtml` content document goes through the new `epub.compute_xhtml_repairs`
  engine — the XHTML-level subset of the repair vocabulary
  (`XHTML_REPAIR_CATEGORIES`: U+FFFE/FFFF strip, `<br>` → `<br />`, malformed
  `<img>` normalisation, unclosed block-tag balancing, crossed inline-tag
  repair); the pandoc-specific passes (emphasis escaping, front-matter
  cleaning) stay out — a built EPUB carries no Markdown syntax. Non-xhtml
  entries pass through byte-identical; the archive is re-zipped atomically
  preserving EPUB ordering (entry order, per-entry compress_type/external_attr
  — the `_ensure_mathml_props` convention: mimetype first, stored
  uncompressed). The structural passes are extracted as shared helpers
  (`_strip_fffe_ffff`, `_normalize_img_tags`, `_balance_block_tags` — one
  owner per pass) so both engines share them. Backup semantics as item 71
  (default-on `.bak`, `--backup[=EXT]`, `--no-backup`, existing backup wins,
  "backup-kept" STATUS display); `--backup`/`--no-backup` now accept either
  repair mode. epubcheck runs before/after via the shared `run_epubcheck`
  owner — per-file ERROR/FATAL counts before → after; absent binary records
  None, a failed run is recorded never fatal, a clean file reports after ==
  before; `--dry-run` validates the repaired copy from a temp file and deletes
  it. Exit 0 clean / 1 findings — including a nonzero residual epubcheck count
  after the repair — / 2 usage error; `--json` emits the summary. Every pass
  is idempotent, so re-runs are stable. CLI-only — gui_bridge CLI_ONLY_FLAGS
  += fix_epub; README flags + design.md (new EPUB-repair-mode entry +
  markup-sanitisation shared-helper note) + settings.md/user-guide.md
  CLI-only lists + user-guide.md §Environment & maintenance + testing.md
  layout table synced; 34 new tests in tests/test_repair.py (hermetic — zip
  fixtures, monkeypatched epubcheck probe).
- docs: git-workflow sync-before-push rule — `git pull --rebase` before
  pushing so the push lands first try (fleet drift: multiple machines and
  sessions write the same repo — item 66's fleet-sync exists because of it);
  clean tree required (checkpoint first; never `--autostash` — it hides
  uncommitted work from the rebase); a pre-push rebase replays only unpushed
  local commits, so it never needs a force-push to `main`; pulling mid-run on
  a box with a live conversion is acceptable (the running CLI picks up new
  code at its next subprocess spawn); a post-sync rejection still follows the
  existing reactive resolve-and-repush rule. AGENTS.md §Git workflow summary
  line added. Full rule: docs/git-workflow.md §Sync before pushing.
- docs: roadmap-item session prompt template — new
  docs/session-start-roadmap.md, the roadmap-item specialisation of
  docs/session-start.md: a fill-in template for item cycles (item number +
  recorded Decision reference, scope, sequencing, fleet access rules, push
  policy, gates), with filling notes, the 71/72 repair-mode cycle named
  as the worked precedent, and an intake mode — a one-line new-session
  instruction that makes the agent read the template and pop the blanks as
  questions (question tool; recommended options where the repo already
  constrains the answer); pointer added to docs/session-start.md.
- docs: roadmap items 73–79 added — the repair-tool improvement wave (fleet-watch
  session 2026-12-30, post-item-70; user request after the --fix-markdown /
  --fix-epub improvement analysis): 73 repairability triage (4/10 — a
  clean/repaired/partial/needs-reconversion verdict so the tool says when it
  cannot fix a book), 74 rebuild-from-Markdown `--fix-epub --rebuild` (5/10 —
  re-derive the EPUB through the existing pandoc path), 75 safety bundle (2/10
  — worse-than-before epubcheck guard + atomic Markdown writes), 76 `--json`
  repair output (2/10 — honour the global flag via the shared emit seam), 77
  corpus-scale repair performance (4/10 — batched epubcheck / parallel probes /
  --no-epubcheck), 78 structural EPUB doctor (6/10), 79 repair-vocabulary
  expansion loop (1/10). Decision lines recorded via interactive prompts
  (user, 2026-12-30): 73/74/75/76 implement now (a), 77 defer until a
  corpus-scale pass is planned (a), 78 decide after 74's outcome (a), 79
  standing practice — moved to Section A (a); implementation-order note
  updated — cycles start at Implement with 75.
- docs: roadmap items 71–72 added — `--fix-markdown [PATH]` and `--fix-epub
  [PATH]` on-demand repair modes (feature-design session 2026-12-30). 71
  (3/10) reuses `epub.sanitize_markdown` on any markdown file/folder behind a
  findings refactor so `--dry-run` and the real run share one code path; 72
  (5/10) adds the post-hoc EPUB repair path (unzip → XHTML-level repairs on
  content documents → re-zip with mimetype-first ordering → epubcheck
  before/after), sequenced after 71. Backup design decided via interactive
  prompts: default-on `.bak` backups, `--backup[=EXT]` extension override,
  `--no-backup` disable, existing backup wins on collision (the true original
  is never overwritten by a later run). Both modes follow the
  `--corpus-verify` early-exit pattern (file-or-folder PATH resolution, exit
  0 clean / 1 findings); `--dry-run` prints a repairs-by-category table.
  Implementation-order note + last-reviewed line updated.
- docs: roadmap item 70 added — `--order pages` (page-count processing order;
  Decision (a): defer until the CUDA laptop's boundary migration — the natural first user;
  the scan showed the current size-ordering misordering is benign). Extend the
  `--order` choices with `pages`: probe page counts at enumeration via the
  shared `pdfinfo.pdf_page_count` owner, cache them in `.progress.json`, sort
  ascending. Motivation from the 2026-12-30 fleet-watch library scan (5,463
  PDFs): bytes is a poor OCR-cost proxy — the longest books are byte-light
  born-digital transcripts (fast path), the scan-monsters are page-heavy AND
  byte-heavy; the CUDA-laptop band is 8× enriched in >1,000-page books (25/183).
  Caveat recorded: page count alone over-ranks cheap digital transcripts — a
  planning aid, not a magic ordering. Implementation-order note +
  last-reviewed line updated.
- docs: fleet-handoff.md — two user decisions recorded (2026-12-30): the
  archived-collection matcher stays Mac-mini-local (no repo move; the 1
  unmatched book is handled ad-hoc when the collection copy-back script is
  built), and the CUDA laptop
  migrates to current code at the next book boundary — the watch tick runs the
  migration recipe once the in-flight book is no longer Vol XXIX (the pre-B83
  code loses the in-flight book on a mid-book SIGINT, so the boundary is the
  safe point). §2 decisions + §4 handoff log updated; watch automation prompt
  updated to act on both.
- docs: fleet-handoff.md driver-line correction — the session model is the
  AMD engine (Qwen4-35B-A3B SC117, engine running, ~22.3 GB VRAM held), but
  §0 still said the CPU 4B driver from the 18:30 switch; corrected in place +
  §4 handoff log appended with the 19:30 fleet verification (Mac mini / CUDA
  laptop / M1 Pro machine all healthy, copy-back re-run merged 0 — the CUDA
  laptop's done marks land at its drain, the M1 machine pulled 20 commits to
  main, 30-min watch automation set up, the CUDA laptop's pre-B83 migration
  available but deferred).
- docs: fleet-handoff.md — secondary CPU endpoints (`:8082`/`:8083`) documented
  with the 2026-12-30 verdict (a local 9B runtime fine for light watch cycles, too slow
  for multi-host orchestration) and the llama-server wedge health rule
  (verify `/metrics` token deltas, not process liveness); §2 updated: the M1
  machine provisioned (ollama auto-start + local runtime + opencode), Mac mini
  disk rescue + a share symlink, AMD-host scheduler facts (no cron daemon — use OpenCode
  automation) and the duplicate-checkout note; §4 handoff log appended with
  the supervisor fleet-maintenance pass (config unification, DB overwrite,
  LaunchAgents, model rationalisation, the local-runtime verdict).
- docs: fleet-handoff.md — durable handoff for the 2026-12-30 model switch
  (AMD engine Qwen4-35B-A3B ⇄ CPU Qwen3.8-4B-Uncensored)
  and the three-way fleet split adding the AMD host as the third conversion machine
  (large tail band of the Calibre library per large-library-guide.md §6
  size-band split; band selection, rsync source copy, launcher recipe,
  copy-back on the Mac mini, giant-book escalation, balance rule). Current-driver
  marker + handoff log included; AGENTS.md pointer added; config default
  switched to the AMD-host CPU endpoint (session switch via the API; the AMD
  engine stopped, ~22.3 GB VRAM freed).
- docs: pre-commit self-review rule — every commit gets a deliberate
  defect-review pass over the changed code AND its tests before staging:
  code edge/error paths (exceptions, signals, empty/missing/corrupt input),
  concurrency hazards, caller side effects; test assertions must pin the
  intended behaviour (no wrong-reason passes, no timing-dependent flakiness,
  helpers match what the code calls). Full rule: docs/git-workflow.md
  §Reminder of the hard gates; summaries + links in AGENTS.md §Git workflow
  and CONTRIBUTING §Workflow step 5. Motivation (2026-12-30 session): gates
  (ruff/mypy/pytest) do not catch a wrong assertion or a missed error path —
  this session's item-69 review (warn-only seam, status filter, lock
  placement, resume double-write check) and the nohup-script quoting audit
  are exactly this kind of pass; the rule makes it standing practice.
- feat: roadmap 69 — per-file benchmark rows recorded by the OCR worker at
  completion — the `--benchmark` per-file row is now written in the worker's
  `finally` (`run_state.dispatch._work`, after the semaphore release so a
  raising recorder can never stall the pool; lock-serialised for `--jobs` > 1
  via `RunState._bench_lock`) instead of `handle()` at drain, so per-file
  timing survives abnormal termination (power cut/SIGKILL/OOM) that skips the
  drain — the "a crash loses only the in-flight file" claim now holds for
  hard crashes, not just clean exits. Done marks stay at drain (resume
  rebuilds them via md-skip → EPUB-REBUILD); `handle()` keeps counters/marks
  only; policy unchanged (converted files only, never
  skipped/failed/dry-run). Decision (2026-12-30): (a) — user choice via
  interactive prompt. benchmarking.md §3 + design.md benchmarking entry
  synced; 2 new tests (worker-time recording without drain; concurrent-
  workers lock) + the converted-only bench test docstring updated.
- docs: roadmap item 69 added — bench-row + done-mark hard-crash resilience
  (record at worker completion vs at drain; Decision PENDING — user choice
  pending). Motivation from the 2026-12-30 fleet session: B83 fixed the
  Ctrl-C drain gap (clean exits always drain), so only abnormal termination
  (power cut/SIGKILL/OOM) still loses per-file timing rows and done marks —
  resume rebuilds them via md-skip (OCR-safe, timing lost); the empty
  Mac mini bench file observed in the session is the no-drain-reached case.
- docs: fleet-split accuracy pass from the 2026-12-30 shared-conversion work —
  large-library-guide.md §6 gains the size-band split variant (slower machine
  takes the largest-N% band via `--files-from`, both run `--order size`, they
  converge smallest-first and the fast machine skips the tail once copy-back
  lands), the duplicate-work nuance (the resume md-exists fallback skips an
  overlapping book rather than re-OCRed, when copy-back lands first), and the
  foldered copy-back detail (`preserve_folders: true` on both machines makes
  copy-back a direct directory overlay + `done` entry, idempotent against the
  production box's per-event progress rewrites). design.md `--files-from`
  clarified — discovery is a full `find_pdfs` walk and the list filters the
  result, so a short list still pays a full tree scan (slow/silent on network
  sources). The preserve_folders lesson note updated (the fleet now runs
  `true`, foldered output).
- docs: testing.md fleet notes — the CUDA laptop and the AMD desktop share one
  `/etc/machine-id` (the CUDA laptop's install cloned from the AMD box), so
  machine-id does not
  distinguish the two Linux hosts; identify fleet machines by
  hostname/hardware, never machine-id (an identity check keyed on
  machine-id conflated them during the 2026-12-30 fleet work).
- feat: roadmap 64 — path-portable resume state — `.progress.json` keys are
  now source-relative PDF paths (`progress.rel_key`; a PDF outside the source
  root keeps its absolute path as a degraded key), so a done mark written
  under one source root matches the same file discovered under a different
  root — resume survives a host migration (gates the two-computer
  Mac mini→AMD-host plan). Reads fall back to legacy absolute keys
  (`progress.map_get` — relative first, absolute second), and `init_resume`
  normalizes legacy absolute keys under the source to the relative form once
  at run start (step 0, locked, saved only on change, corrupt files skipped,
  the relative form wins in a mixed file); `reconcile_progress`/`prune_stale`
  resolve relative keys against the source. CLI + GUI write sites moved to
  `rel_key` (the GUI keeps absolute keys for internal maps, signals, and the
  retry path). design.md progress-file section + README output layout synced;
  5 new tests (rel_key, map_get, cross-host init_resume, normalization,
  cross-host run resume) + 13 updated to the relative key form.
- docs: troubleshooting.md (the FAQ) gains two folded operational tips —
  VRAM-limited / GPU-committed machines: keep the LLM on the CPU and run the
  OCR through the vendor ggml backend (`SURYA_INFERENCE_BACKEND=llamacpp` +
  `libggml-cuda.so`/`libggml-hip.so`; the validated tail-offload split,
  benchmarking.md §19; the MLX per-Mac alternative → surya.md §7); and the
  silent-log-mid-run symptom: judge by worker/server CPU activity + the
  `[HEARTBEAT]` line, not log silence (large-library-guide.md §Monitoring).
  Folded into the existing homes per the canonical-home rule — no new tips.md.
- docs: overnight-monitoring guidance refreshed from the production + wave
  runs (2026-12-30) — large-library-guide.md §Monitoring: split-backend CPU
  check (the client waits on the inference server; sample the server's CPU),
  fresh-conversion done marks land at drain so a flat done count mid-run is
  not a stall, and the `[HEARTBEAT]` line as the periodic signal (roadmap 65);
  user-guide.md notes the heartbeat line on long runs.
- feat: roadmap 65 — in-run progress heartbeat — `run_conversion` now runs a
  timer thread alongside the main loop emitting one `[HEARTBEAT]` line every
  `HEARTBEAT_INTERVAL_SECONDS` (600 s; `RunConfig.heartbeat_interval <= 0`
  disables) through the emit seam — converted X/M · in flight K · queued J ·
  EPUBs built N · failures F · ETA — so a healthy multi-day run that speaks
  only at book boundaries (done marks land at drain only, item 27) reads as
  progress instead of a stall; the loop blocks on the jobs semaphore while a
  huge book converts, so an in-loop check cannot fire (production + the CUDA
  laptop misreads verified 2026-12-29/30). Pure observability: writes nothing,
  changes no counters, swallows its own read errors (debug log); daemon
  thread stopped in the run's finally (Ctrl-C and loop exceptions too); the
  ETA extrapolates the file rate from the run start, queued is an
  approximation (total − dispatched − resume-skipped), EPUBs-built counts
  existing EPUB files among the tracked ones (`EpubJobTracker` has no
  completion counter). CLI default-on — no new flag; `--json` silences it
  through the emit seam; the GUI worker is unchanged. design.md +
  large-library-guide.md monitoring bullet synced; 1 new test (heartbeat
  fires while the loop runs; interval 0 starts no thread). The stop Event
  is named `_done`, not `_stop` — CPython <= 3.12's `Thread` has an
  internal `_stop()` that `join()` calls on completion, so shadowing it
  broke `join()` on 3.10/3.12 (CI-caught; 3.14/3.15 refactored it away).
  Suite 946.
- feat: roadmap 63 — per-file benchmark rows for long runs — `--benchmark` now
  appends one incremental history row per completed file (`scope: "file"`,
  pdfs/total 1, the file's duration, a best-effort page-count probe, no power
  section — the sampler is run-level) alongside the unchanged run-end row
  (`scope: "run"`), so multi-day runs carry per-file timing from the first book
  onward and a crash loses only the in-flight file (production-verified
  motivation: the bench file had not materialised 1.5 days into the 5,465-book
  run). The scope marker is a stable-schema key on every row (rows predating it
  read as "run"); `--bench-report` groups by scope — run-row statistics
  unchanged, per-file rows aggregate per machine (count, mean s/page over
  known-page rows, total duration). The CLI's per-file seam is warn-only (an
  append failure never fails the run — the run-end row keeps its error policy);
  the fingerprint is probed once and the history path resolves with the
  run-end row's arguments, so both land in the same file. `RunConfig.bench_file`
  is the loop seam — run_state fires it after each converted file; the GUI
  worker and bench.py keep run-only rows. README flags + benchmarking.md
  §3/§4 + design.md CLI/GUI surfaces synced; 5 new tests (build_row scope,
  record_file_row shape + page-count probe, report scope grouping + legacy
  rows, run_state firing, CLI e2e updated to the two-row shape). Suite 945.
- docs: roadmap triage decisions recorded (2026-12-30, user via interactive prompts) —
  63: (a) per-file benchmark rows with a scope marker on each book's completion (run-end
  row unchanged, `--bench-report` groups them); 65: (a) periodic heartbeat line through
  the existing emit seam (~10 min: converted/in-flight/queued/EPUBs/failures/ETA), pure
  observability; 67: (b) skip — the two-computer plan runs correction locally on the LLM
  host, revisit only if that changes. Implementation-order note updated — cycles start at
  Implement in the order 63, 65, 64; Last-reviewed line synced.
- docs: benchmarking.md §19 — tail-offload bake-off (AMD HIP, 2026-12-30): the
  two-computer migration plan's mechanism (A) validated — a tail window from an archived book
  (pages 1300–1500, 201 pp) on the RX 7900 XTX via `SURYA_INFERENCE_BACKEND=llamacpp`
  + `/usr/lib/ggml/libggml-hip.so` ran at 0.29 s/page with a clean EPUB (3.37 Wh,
  59,655 pages/kWh); the CUDA-laptop recipe's mechanism carries over to AMD (the vendor ggml
  library differs), and the assistant ran on llama-server CPU/mmap during the window
  (the LLM-off mode demonstrated; amd-engine restored after). The bake-off row is
  appended to `benchmarks/history.jsonl` (an AMD-host machine record — 27 rows); caveats recorded
  (n=1 window, content mix differs from the §15 anchor, CPU figure includes the
  resident assistant). Mechanism (B) stays gated by roadmap 64.
- feat(cli): `--order {alpha,size}` processing-order control (roadmap 68) — `paths.order_pdfs`
  reorders discovered PDFs after the single-file and `--files-from` restrictions: `alpha`
  (default) is the path sort unchanged; `size` sorts by file size ascending (smallest first,
  ties by path, unreadable last) so huge books land at the end of the run and a restart
  interrupts a small book instead of a 900-page one (Markdown writes at completion only — no
  mid-book resume). Resume state keyed by source path — ordering steers dispatch only.
  CLI-only — gui_bridge CLI_ONLY_FLAGS += order; README flags + design.md §CLI-specific +
  settings.md/user-guide.md CLI-only lists synced; 6 new tests (4 unit + e2e dispatch order +
  bridge ignore).
- feat(fleet): fleet-sync.sh running-CLI awareness (roadmap 66) — each host now reports any
  running pdfs-to-epub CLI (pid + raw start time) and, when a running CLI on a drifted box
  faces a code gap (pdfs_to_epub/ or environment.lock), recommends a restart with the count
  of code commits it predates (`git rev-list --count` over those paths in HEAD..origin/main).
  Report-only — never restarts; exit semantics unchanged (the drift check decides). Detection
  pattern `pdfs_to_epub[.]cli` verified on the production and wave boxes (excludes
  keep-alives/multiprocessing children that match via the conda env path). Decision: option
  (a), no date math — a running process never reloads regardless of timing; the start time is
  shown raw for context. large-library-guide.md + docs/testing.md synced; 7 new tests in
  tests/test_fleet_sync.py (stub ssh runs the remote body locally; stub pgrep/ps; fixture git
  repo with a bare origin — hermetic).
- docs: roadmap 63–67 — five improvement proposals from the 2026-12-30 session learnings (user grant: "add improvement ideas to the roadmap") — 63 incremental benchmark rows for long runs (one row per run today; production-verified the bench file has not materialised 1.5 days into the 5,465-book run), 64 path-portable resume state (absolute `.progress.json` keys block cross-host resume — the gating item for the two-computer fallback plan), 65 in-run progress heartbeat (drain-only done marks + lazy enqueue read as stalls by watchers), 66 fleet-sync running-CLI awareness (report whether a host's running CLI predates origin/main), 67 remote LM backend for lm_correction (OpenAI-compatible option; low priority — the current plan runs correction locally on the LLM host). Decision lines pending — the triage pass pre-decides one per prompt. Implementation order updated: 63/65/66 first, then 64, then 67.
- docs: refactor-pass findings table + test-bug audit backlog — new `docs/refactor-findings.md`: the consolidated duplication/dead-code/constants inventory from three read-only scans (A1–A19 repeated blocks, B constants-in-two-places, C dead-code candidates, D CLI↔GUI cohesion set, E completed steps, F execution order — owner-exists-and-ignored first, dead-code removals last after keep-rule verification). 34 confirmed test-suite defects recorded as B48–B81 in BUGS.md (High: success-only fakes in tests/helpers.py inherited by every end-to-end test, unrestored QMessageBox class mutation, silent-return skip; Medium: presence-only/tautological/trivial-disjunct assertions, wall-clock flakes, state leaks; Low: substring matches, over-broad patches, singleton leak), each with a Decision line. The audit was read-only; fixes land per the per-bug cycle on test-only branches (B48–B50 share one pass — same file, same root cause).
- feat: roadmap 62 — GUI surface for --lm-correct — a transient "LM post-correction" checkbox next to Dry run (item 42's precedent — NOT a settings.yml key) passes `lm_correct=True` to ConversionWorker, which runs the item-48 stage after the EPUB jobs settle and the benchmark row, mirroring the CLI's ordering: absent mlx-lm backend logs the same warning as the CLI and leaves the queue untouched; otherwise the reprocessing queue is consumed with the GUI log as the emit seam, the Calibre push gated on the `calibre` setting (roadmap 61). Dry runs and cancels skip the stage. The CLI flag remains bridge-ignored (the GUI surface is the checkbox). user-guide.md checkbox section + design.md GUI controls/section + testing.md synced. 3 new tests in tests/test_gui_worker.py + the widget pin in tests/test_gui_widgets.py.
- feat: roadmap 61 — Calibre library sync for corrected EPUBs (option A) — `run_lm_correction` takes an injected `push_calibre` seam; each verified book's rebuilt EPUB is pushed back into the library through `calibre.push_to_library`, gated by the CLI's calibre setting (the C3 push precedes the correction stage, so a detached pass would otherwise leave a stale library copy). Best-effort: a failed or raising push is recorded in the report (`calibre_pushed`), never fatal; the summary counts pushes. README flags + design.md + testing.md synced. 3 new tests in tests/test_lm_correction.py.
- feat: roadmap 56 — batched pattern review queue (light-editing tooling; partial scope: diff + context evidence only — source-image crops and true LM per-edit confidence are follow-ups) — new `pdfs_to_epub/pattern_review.py`: `extract_edits` diffs each corrected book's `.lm-original.md` against its corrected Markdown into edit instances with locating context; `classify_edit` names the operation (space/punctuation/case/word repair); `group_patterns` collapses identical before/after pairs into patterns with a frequency-based confidence tier + one-line reasoning (the pre-trust proxy); `make_batches` splits ~12-per-prompt with hard cases flagged (anti-rubber-stamping); `record_decision` + `apply_accepted` record and apply the human's answers to the books the LM did not repair (rejected verdicts — untouched Markdown by design — with backup + spot-check). CLI `--pattern-review [DIR]`: early-exit queue-build mode (DIR resolution mirrors `--corpus-verify`); the review prompts themselves are the agent-driven editor.md workflow. CLI-only — `gui_bridge` CLI_ONLY_FLAGS += pattern_review. README flags + design.md + settings.md/user-guide.md CLI-only lists + editor.md §Light-editing tooling pointer + testing.md synced. 17 new tests in tests/test_pattern_review.py (hermetic — fixture diff pairs).
- feat: roadmap 60 — chunk-level retry on transient backend failure — `_correct_one_chunk` retries a failed generation once after `LM_CHUNK_RETRY_BACKOFF_SECONDS` (2 s); persistent failure keeps the original text unchanged (best-effort by design). Transient Metal OOM under OCR contention is a real failure mode on the 16 GB production machine, and a blip silently left one chunk uncorrected while the book still verified whole. Constants register in THRESHOLDS (`lm_chunk_retries`, `lm_chunk_retry_backoff_seconds`). 2 new tests in tests/test_lm_correction.py + the existing failed-chunk test pinned to the no-real-sleep seam.
- feat: roadmap 59 — LM-correction progress visibility — `correct_markdown`/`correct_book` accept an optional progress callback fired after every chunk with book-level counters (front matter and `<table>` blocks carry no chunks, so the total is the true prose count; `_correct_segments` pre-chunks the prose so the count is exact); `run_lm_correction` reports per-chunk progress through the existing emit seam — chunk n/m of the current book, elapsed time, the rolling chunks/min rate, and a pass-level ETA once at least one book has finished (every terminal verdict counts toward the pace). Pure observability — verification, writes, and the summary lines unchanged. Motivation: the production correction pass runs 1–3 days (~20 MB of flagged Markdown) on the 16 GB production machine and the silent log gave the overnight watch nothing to read. 2 new tests in tests/test_lm_correction.py.
- feat: roadmap 48 — quality-gated LM post-correction (mechanism choice at Implement: the reprocessing queue's designed consumer — `lm_correction.py` runs a small local LM repair pass over flagged books, never polish). `run_lm_correction` consumes `.reprocess.jsonl` (items 46/47 flags): dedupe by source, skip archaic-era book-quality flags (item 57 — the word-form ratio is advisory pre-1826, no damage to repair; agreement-fail flags are era-independent and still corrected), correct the book's Markdown chunk-by-chunk (paragraphs atomic, `LM_CHUNK_MAX_CHARS` 4000) under the fidelity-restoration prompt (repair fused words/broken spacing/garbled fragments; never change the author's words; preserve Markdown structure and archaic spelling as printed). Self-verification is objective and reuses the existing gates: token change ratio ≤ `LM_CHANGE_MAX_RATIO` (0.30 — above it the LM rewrote rather than repaired; flagged books measure word-form ratios 0.22–0.38 on the live queue, so the cap sits above the legitimate-repair band), the word-form ratio must not drop (`book_metrics` single-sourced; undecidable ratios skip the check), and the structure must not drop: the front matter block, the opening-tag counts of the structural/inline tags (table/tr/td/b/i/em/strong), and the pipe-table row count are counted explicitly — the change ratio cannot see a two-tag loss. The front matter block and every `<table>` block are protected deterministically: split off before chunking, corrected around, reattached byte-identical. Verified books: original preserved beside (`<stem>.lm-original.md` — the review/diff pair roadmap 56's pattern review consumes), corrected text in place, EPUB rebuilt via the existing path conventions (`epub_path_for`, cached cover via `cover_for`). Rejected books keep their untouched Markdown and stay flagged for human review (editor.md tiered workflow); `.lm-correction.jsonl` report beside the queue; already-corrected books skipped (idempotent re-runs — a backup identical to the Markdown means the previous pass died between the backup write and the in-place write, so it is retried instead of skipped forever); failed/empty chunks keep the original text. CLI `--lm-correct` post-conversion stage (after the EPUB stage, before Markdown cleanup). MLX backend optional and machine-conditional: `mlx_lm` adapter loads `LM_MODEL_DEFAULT` (Qwen3-4B-Instruct 8-bit, Apache-2.0, sized for the 16 GB production machine sharing memory with the surya server) once per process, overridable via `PDFS_EPUB_LM_MODEL`, greedy generation bounded by `LM_MAX_NEW_TOKENS`; no `mlx-lm` package warns and skips — the queue stays untouched, never a failure. CLI-only — `gui_bridge` CLI_ONLY_FLAGS += lm_correct. README flags + design.md quality-chain (incl. the crash-recovery idempotency detail) + settings.md/user-guide.md CLI-only lists + editor.md §Light-editing (incl. a backend pointer) + testing.md synced; the Mac mini install recipe (`pip install mlx-lm` + model download + 16 GB memory coexistence) recorded in surya.md §7 under a new MLX text-LM backend subsection. 35 new tests in tests/test_lm_correction.py (hermetic — injected generate seam, fake mlx_lm module; includes the crash-recovery retry and the structural protection pins).
- feat: roadmap 51 — column / margin-note reading order (mechanism choice at Implement: column detection + column-first reading order on the text path; the alternative — demote layout-suspicious pages to full OCR — was rejected because the digital text stays exact and OCR would pay a re-read to fix ordering). `structure._column_bands` + `_reassemble_columns`: the page's x-projection (span intervals merged; wide spans excluded via `COLUMN_WIDE_SPAN_SHARE` so a running header cannot hide the split) reveals a gutter at/above `max(COLUMN_GUTTER_MIN_EM × body, COLUMN_GUTTER_MIN_PT)`; the MDPI adjacency test validates it (≥ `COLUMN_MIN_SIDE_SPANS` spans per side, vertical-band overlap ≥ `COLUMN_SIDE_OVERLAP_MIN` of the smaller, combined width ≥ `COLUMN_WIDTH_SHARE_MIN` of the page width); the bands are read column-first (EB-387 ordering — head → left band → … → spanning tail/foot; wide spans take no side, spanning spans split head/tail by vertical position). The grouping helper is extracted from `_assemble_lines` as `_group_lines` (one implementation, two callers — single-column path and per band) and now guarantees the reading order; `_render_page` no longer re-sorts (a re-sort re-merged the column bands by vertical position). Table pages keep the single-pass grouping — column-first would split aligned rows apart (the existing table groups make that call). Calibration 2026-12-29 on the two audited failures (samples pulled from the live corpus): Spanish Constitution p23 — body column + right margin notes (11 pt gutter = 1.47 em of body); the notes now group after the body instead of scattering into it. Hardware Maintenance Manual TOC p3 — two 226 pt columns (29 pt gutter = 3.2 em); entries no longer merge across columns. Regression: 4/6 samples byte-identical; the 2 differing samples (A-9050 cover+TOC, SN10HR1B bullets+spec callouts) are genuine multi-zone pages the old code interleaved. All thresholds register in THRESHOLDS. design.md born-digital fast path synced. 10 new tests in tests/test_structure.py (hermetic — synthetic spans + make_pdf pages).
- feat: roadmap 58 — corpus verifier (read-only post-run QA audit over converted EPUBs, the magazine-refresh verify pattern automated). New `pdfs_to_epub/corpus_verify.py`: `verify_epub` audits one EPUB — epubcheck strict (ERROR/FATAL lines are findings; an absent binary records "unavailable" and skips), title-page date vs the curated OPF `dc:date` (full ISO dates on the first spine document; undecidable when either side is dateless — the magazine's failure mode was a title page carrying the add date), literal `*...*` emphasis residue, U+FFFD count, page-span anchors leaked into headings, unclosed/malformed tags (strict XML parse), and `<img src>` references that must resolve inside the archive; never raises — a corrupt zip is a finding. `audit_corpus` walks `*.epub`, writes one record per book to `.corpus-verify.jsonl` beside the audit root (the `.progress.json` convention), and returns the summary. CLI `--corpus-verify [DIR]`: early-exit report mode, DIR defaults to the output dir, else the source dir, else the working directory (mirroring `epub_path_for` placement); exit 0 clean / 1 findings / 2 usage error for triage; `--json` emits the summary. Findings are advisory — the audit writes nothing to the audited tree except the JSONL. CLI-only — `gui_bridge` CLI_ONLY_FLAGS += corpus_verify (the bare optional-value flag's empty-string case now reports too). README flags + design.md quality-chain section + settings.md/user-guide.md CLI-only lists synced. 18 new tests in tests/test_corpus_verify.py (zipfile fixtures — hermetic).
- feat: roadmap 57 — era-aware quality gates for archaic English. New `metadata.is_archaic_era` + `publication_year` (curated OPF publication date wins; the PDF embedded date is a best-effort fallback proxy that can only under-detect; cliff `ARCHAIC_CUTOFF_YEAR` = 1826, registered in THRESHOLDS). `surya_worker` computes the era once per book and passes `archaic` into the quality-rule payloads: `verdict_for`/`TextLayerRule` suppress the dictionary-hit demotion for archaic books (the U+FFFD encoding-damage gate is era-independent and still demotes); `BookQualityRule` forces the word-form ratio to advisory (records, never flags, detail notes the era). Pre-1826 books (~40, 0.7% of dated OPFs — docs/editor.md §Archaic English) keep their layers and avoid false reprocessing flags; post-1826 or undecidable dates keep the standard gates; detection never raises (best-effort). editor.md gate-behaviour + Decision updated; design.md metadata + quality-chain sections synced. 13 new tests.
- feat: roadmap 54 — CLI `--files-from` option (explicit file-list subsets for fleet splits). New `paths.filter_pdfs_by_file_list`: a newline-separated list of source paths (absolute, or relative to the working directory; blank lines ignored) restricts discovery — each listed path is resolved and matched against the discovered PDFs by resolved path (symlinks/`..` compare consistently), matched PDFs keep discovery order, unlisted ones are excluded; an unreadable list warns and converts everything discovered (best-effort, never a hard gate). `cli.main` applies the filter at discovery; resume state (`.progress.json`) unchanged. CLI-only — `gui_bridge` reports it ignored (CLI_ONLY_FLAGS += files_from). README flags + design.md §CLI-specific + settings.md/user-guide.md CLI-only lists synced. 8 new tests (6 paths-filter unit + CLI integration + GUI-bridge ignored).
- feat: roadmap 46 — sampled agreement cross-check (fresh OCR vs existing layer). New `pdfs_to_epub/agreement.py`: `AgreementRule` on the quality-rules harness samples K=8 pages spread evenly across the layer-carrying pages (text-mode + item-44 invisible), transcribes each through the consensus Tesseract machinery at low DPI (150), and scores distinct-word-set Jaccard against the existing layer (letter-only word forms — `WORD_FORM_RE` lifted to `text_quality` as the shared normalisation unit; `book_quality` imports it). **Provenance is not destiny** (item-44 refinement): an invisible layer at/above the 0.95 trust bar is rescued to text mode (skipping its OCR cost), below the 0.90 re-OCR bar the page is demoted to OCR, 0.90–0.95 flags for review; a book-level mean below 0.90 (FAIL) joins the run's reprocessing queue (reason `agreement-fail`). Thresholds calibrated 2026-12-29 by the dense-scan layer-vs-OCR pilot (benchmarking.md §17 — a good invisible layer measured 95.9% against fresh surya OCR with comparable artifact rates); all register in `THRESHOLDS`. `_plan_pages` now returns the invisible-page set so the agreement gate — not the render-mode label — makes the trust call; per-page scores record in quality.json `agreement_scores`, the book-level finding rides in `rules`. Best-effort — an undecidable book (no layer pages, every transcribe failing, absent Tesseract) yields no finding and the item-44/45 decisions stand. design.md + testing.md synced; roadmap item removed (done history here). 21 new tests in tests/test_agreement.py (injected transcribe seam — hermetic).
- feat: scripts/fleet-sync.sh — keeps every fleet host up to date with main while code is being updated. Per ssh alias: fetch origin, compare HEAD against `origin/main`, report drift (commits behind/ahead, and whether the gap touches runtime code — `pdfs_to_epub/` or `environment.lock` — or is docs-only); `--pull` applies `git pull --ff-only` per host. Production-box pull safety is reported (the running CLI keeps its loaded modules; EPUB builds pick up new code at spawn; OCR-path changes need a restart). Motivated by the 2026-12-29 observation that the production box sat 14 commits behind main, missing the B46 strict-epub fix — its EPUB builds would have failed on dense scans. Check-before-act and idempotent like the other fleet scripts; env-overridable config, no secrets/IPs. README §Project structure + large-library-guide §7 synced. bash -n clean; dry-run tested against the live fleet.

### Changed
- refactor: cycle 4 — `_observe_backup` owner for the backup-state
  observation (R2): the B95 state-slot block (`state["backup"] =
  record["backup"]`) appeared verbatim at all three per-file repair/rebuild
  owners (`repair_markdown_file`, `repair_epub_file`, `rebuild_epub_file`);
  one owner beside `_failed_record` receives the state slot and the record,
  the three call sites collapse to a single call. Behaviour-preserving —
  tests are never edited for the refactor. Gates green: 1094 tests, ruff,
  mypy.
- refactor: cycle 4 — shared git fixture helpers (R1): `_git`/`_git_config`
  were duplicated verbatim between test_fleet_sync.py and test_release.py
  (each defines them inline for its fixture git repo); both now import them
  from tests/helpers.py — the sanctioned test-reuse home. Behaviour-preserving:
  same names, same bodies, call sites unchanged; the helpers' docstrings note
  the script-test-suite sharing. Gates green: 1094 tests, ruff, mypy.
- test: hermetic suite for scripts/release.sh (roadmap 83) — new
  tests/test_release.py (9 tests): the script runs via subprocess against a
  fixture git repo (bare origin, the test_fleet_sync.py precedent) with
  stubbed gh/curl on PATH and stubbed gate binaries under the fixture's
  .venv. Pins the preflight checks (on main, clean tracked tree — untracked
  files pass, non-empty Unreleased, tag absent), the semver bump arithmetic
  for all three bump kinds, the dry-run no-mutation contract, and the full
  run's version bump + Unreleased rename + release-prep commit + tag push.
  The 6582418 SIGPIPE regression (pipefail + `grep -q` reading a large
  section returned a false "empty" verdict) gets a pin on a >64 KB
  Unreleased section; the suite lands before the v3.11.0 cut runs the
  script. The script is copied into the fixture because it resolves every
  path from its own location (SCRIPT_DIR/..). docs/testing.md layout table
  synced.
- docs: CHANGELOG B82/B83 number-reuse disambiguation (roadmap 82) — the
  older entry of each reused pair carries a one-line note: the heading-math
  mathml entry (B82, first holder `f9fc65b` — the later consensus-gate fix
  `e04930e` reused the number) and the EPUB-language entry (B83, first
  holder `c865554` — the later Ctrl-C-drain fix `1cc4a18` reused the
  number); git history and commit subjects stay truthful, no renumbering;
  docs-only.
- ci: GitHub Action versions bumped to the Node-24 generation (roadmap 81) —
  `actions/checkout@v4`→`v7` + `actions/setup-python@v5`→`v7` across ci.yml
  (all three matrix legs) + release.yml (both jobs): the Node-20 deprecation
  annotations GitHub attaches to every run were noise today and become an
  enforcement failure later. Current majors verified against the GitHub API
  (checkout v7.0.1, setup-python v7.1.0) — the v7 generation was already
  proven on this repo by 3033888 ("ci: checkout v7 for SHA256 repo", v2.0.0
  era) before 6e8f4e8's feature commit silently downgraded it; matrix legs
  (3.10/3.12/3.15) + the pinned toolchain unchanged; CI green validates the
  bump before the v3.11.0 cut runs on it.
- docs: roadmap early triage pass (pre-release, 2026-12-31) — items 81–84
  decided via interactive prompts: 81 (a) bump CI actions now (checkout@v4→v7 +
  setup-python@v5→v7 — current majors verified against the GitHub API:
  checkout v7.0.1, setup-python v7.1.0; lands before the v3.11.0 cut so the
  release gate validates the bump), 82 (a) annotate the older B82/B83
  CHANGELOG entries in place (docs-only, git history truthful), 83 (a)
  implement now (hermetic release-script suite — preflight checks, bump
  arithmetic, rename — lands before the cut; the 6582418 SIGPIPE fix gets a
  regression pin), 84 (a) keep open until the repair workflow settles on the
  corpus (the item-77 pass is the settling event); implementation-order note
  and Last-reviewed updated; the file is actionable.
- refactor: release-readiness re-audit cycle 3 — `_iter_fence_lines` owner
  for the balancer's fence classification: the B87 balance-gate loop and the
  per-line loop each tracked the code-fence toggle inline; one owner yields
  `(line, in_fence)` per line, behaviour-preserving (the closing marker yields
  False — a marker line carries no tracked tags, so both consumers treat it as
  ordinary with identical results). Gates green: 1083 tests, ruff, mypy.
- docs: release-readiness docs audit fixes (2026-12-31) — testing.md stale test counts corrected (gui widgets 20→22 with the on-complete/dry-run bullets, epub integration 4→7 with the legacy-emphasis/bold/heading-math bullets, setup isolated 24→26); benchmarking.md dangling `§Window` pointer repointed to user-guide.md §Control the conversion; the backup claim qualified on all three surfaces (README flag table, `--fix-markdown` help, user-guide.md) to mirror the code owner — files with findings are backed up, a clean file gets no backup; window notation standardized on the banner's `00:00–07:00` (README/design.md/user-guide.md — the CLI help and banner print it; `window_hours` end 7 is exclusive). The audit verified the repair wave, settings prose, hardware tiers, scripts, and troubleshooting clean against the code.
- refactor: release-readiness pass step 6 — CLI repair-mode adapter — `_run_repair_mode` owns the shared early-exit flow for `--fix-markdown`/`--fix-epub` (target resolution, usage-error mapping, JSON emit, triage exit code); the two CLI blocks call it with their own runner and mode-specific kwargs, per-mode comments stay at the call sites. Behaviour unchanged; gates green: 1074 tests, ruff, mypy. Findings A25 synced.
- refactor: release-readiness pass step 5 — triage-count owner — `repair._triage_counts` owns the five-class verdict count; both repair runners call it, so the fixed-shape key set the quality-flag workflow consumes stays in sync. Behaviour unchanged; gates green: 1074 tests, ruff, mypy. Findings A26 synced.
- refactor: release-readiness pass step 4 — zip-write owner — `epub.write_zip_entries` owns the order/compress_type/external_attr-preserving entry write; the repair write and the mathml pass route through it, each keeping its own tmp naming, atomic replace, and cleanup (the repair write keeps its B86 mode preservation). Behaviour unchanged; gates green: 1074 tests, ruff, mypy. Findings A21 synced.
- refactor: release-readiness pass step 3 — zip-read owner — `epub.read_zip_entries` owns the archive read (`ZipInfo` + bytes in archive order); the two repair read sites and the mathml pass route through it, each keeping its own error policy (repair: unreadable record; mathml: 0). Behaviour unchanged; gates green: 1074 tests, ruff, mypy. Findings A20 synced.
- refactor: release-readiness pass step 2 — exit-code constants — the `EXIT_CLEAN`/`EXIT_FINDINGS`/`EXIT_ERROR` audit triplet (defined identically in corpus_verify.py and repair.py) moves to `constants.py`; both modules import the names (the module attributes the tests reference survive), repair re-exports `EXIT_ERROR` for the CLI. The `exit_code_for` bodies stay site-side — they genuinely differ. Behaviour unchanged; gates green: 1074 tests, ruff, mypy. Findings B synced.
- refactor: release-readiness pass step 1 — atomic-write seam — `repair._write_text_atomically` routes its tmp write + rename through `json_utils.atomic_replace` (the A1-family owner it bypassed), keeping its mkstemp naming, mode preservation, and cleanup; the owner's rename is unified from `Path.replace` to `os.replace` so the crash-safety tests' `os.replace` patch stays live on Python ≤ 3.12 (its import-time-bound accessor ignores the patch there — verified on 3.10). Behaviour unchanged; gates green: 1074 tests, ruff, mypy. Findings A22 synced.
- fleet: the CUDA laptop migrated to current code at the book boundary (user decision
  executed by the watch tick) — checkout pulled 1c5772d → 70177b4 (9 commits:
  B82/B83/item-69 + roadmap 71/72 `--fix-markdown`/`--fix-epub` repair modes);
  old CLI pid 1626932 SIGINT-exited promptly (pre-B83 lost the in-flight
  5500 pp reference book — bounded one-time loss per the decision),
  relaunched under nohup as pid 2009840; resume verified (183 enumerated,
  15 already converted via the md-existence rule — Vol XXIX EPUB-rebuilds
  from its landed md without re-OCR). fleet-handoff.md §2 (pid + snapshot +
  pre-B82/B83 note removed) and §4 log updated.
- fleet: Mac mini Calibre library dedup — 46 duplicate books removed
  (records + folders via `calibredb remove` with the GUI closed; `.caltrash`
  emptied on user direction). Policy (user decision, 2026-12-30, recorded in
  fleet handoff record §2): byte-identical → keep oldest-dated; high-
  probability duplicate (same title + page count, <1% size spread) → keep the
  least compressed (ties → oldest); different editions left for judgment
  (83 sets listed in the Mac mini's `/tmp/dup-final.txt`). Scan found zero
  byte-identical pairs library-wide; all 46 deletions were near-identical
  re-imports, none `done` (no EPUBs orphaned; 46/46 keepers verified, one
  PDF each). Post-state: 5,799 → 5,753 books, 5,463 → 5,417 library PDFs,
  ~59 GB. The running CLI holds the pre-deletion enumeration and will log the
  46 deleted paths as failed when it reaches them (expected noise, not a
  regression); restarts enumerate cleanly.
- docs+scripts: fleet launches moved off `screen` to `nohup` — the conversion
  job needs no terminal: detachment via `nohup` + `disown`, stopping via
  `kill -INT` (drains during conversion — B83), monitoring via log, progress
  file, and the overnight check. `scripts/resume-fleet.sh` LAUNCH/WATCH
  defaults relaunch detached (env-overridable config unchanged);
  large-library-guide.md §7 + the troubleshooting rule + the tools table, and
  power-cut.md §2 relaunch recipe synced. Fleet machines migrated
  2026-12-30: the Mac mini + M1 Pro machine relaunched under nohup, the CUDA
  laptop at its next restart; `.screenrc` btop/top auto-launch removed
  fleet-wide — orphaned btop instances reparented to init and burned ~7 of
  the Mac mini's 12 cores at
  100% CPU (killed); screen remains for interactive use only.
- refactor: cohesion pass step 24 — pipeline.main removal — the dead full-conversion `main` entry is removed after re-verification (no callers/tests/docs; `__main__` calls `cli_main`; helpers shared; OCR_ONLY_CHAIN survives via run_pipeline + tests). Module docstring documents `cli_main`'s surface. The cohesion pass is complete. Gates green: 912 tests, ruff, mypy.
- refactor: cohesion pass step 23 — dead-code removal — the dead `ProgressStore` class and its two tests are removed (keep-rules verified: no production constructor; `set_status` is independent; the free-function tests retain the contracts). docs/testing.md inventory synced. Suite 914 → 912. Gates green.
- refactor: cohesion pass step 22 — bridge validators — the three identical dpi/parallel/lang try/except override blocks in `gui_bridge.map_cli_args` collapse into one loop; same order, messages, and skip-own-key semantics. Findings A19 synced; the A-item set is complete. Gates green: 914 tests, ruff, mypy.
- refactor: cohesion pass step 21 — hardware probes — `hardware._probe(argv)` owns the shared bounded-probe mechanics; all eight probe blocks (sysctl, system_profiler, three VRAM probes, three GPU-name probes) route through it. Per-site parsing and degradation paths unchanged; test seam intercepts unchanged. Findings A18 synced. Gates green: 914 tests, ruff, mypy.
- docs: cohesion pass step 20 — repo-detection evaluation (no action, false friend) — version's `.git` probe, settings' `pyproject.toml` check (third site found), and benchlog's walk answer two different questions with deliberately different markers; no shared block, benign disagreement, and every unification option fails the no-test-edits/no-behavior-change rules. Same conclusion as D4/A16.
- refactor: cohesion pass step 19 — page-count probe — `pdfinfo.pdf_page_count` owns the shared open-and-count probe; surya_worker, benchlog, and the CLI --pages validation route through it (a third site found during implementation); benchlog keeps its availability gate for exact behaviour. design.md shared-helpers list extended. Findings A11 synced. Gates green: 913 tests, ruff, mypy.
- refactor: cohesion pass step 18 — sibling-EPUB rule — `paths.sibling_epub` owns the shared "EPUB beside the source" rule; `epub_path_for`'s default branch and the epub CLI's --output fallback route through it. Findings A12 synced. Gates green: 912 tests, ruff, mypy.
- refactor: cohesion pass step 17 — flat-md-path owner — `pattern_review.find_markdown` builds its flat candidate via the shared `paths.flat_md_path` owner; nested-fallback search unchanged. Findings A13 synced. Gates green: 911 tests, ruff, mypy.
- refactor: cohesion pass step 16 — metadata CLI preamble — `metadata.parse_pdf_arg` owns the shared one-PDF-path preamble (usage/expanduser/is_file/exit 2); both metadata CLIs delegate, keeping their own usage text. New focused tests pin the helper. Findings A9 synced. Gates green: 911 tests, ruff, mypy.
- refactor: cohesion pass step 15 — interrupt-primitive evaluation (docs-only, no code change) — D4 evaluated as a false friend: the CLI's signal-driven flag and the GUI worker's cross-thread Event are structurally different and each fits its context; `_backoff_wait` already owns the shared backoff wait. A16 stands with it. The GUI cohesion set (D2–D7) is complete. Findings D4 + A16 synced.
- refactor: cohesion pass step 14 — EPUB-launch consolidation (worker-side) — one `_launch_epub` worker adapter owns mkdir + strict-epub read + the `launch_epub_job` hand-off for `_make_epub` and the retry `_relaunch` closure; the CLI adapter stays thin. `launch_epub_job` remains the one launch owner and the test-patchable module attribute (no test edits). Findings D2 synced. Gates green: 908 tests, ruff, mypy.
- refactor: cohesion pass step 13 — benchmark-row collector — `benchlog.record_history_row` owns the shared flow (resolve history path + build row + append); the CLI --benchmark tail and the GUI worker's `_append_benchmark_row` route through it, keeping their gates, page-range semantics, and error policies. Findings D3 synced. Gates green: 908 tests, ruff, mypy.
- refactor: cohesion pass step 12 — worker uses the resolved context wholesale — `ConversionWorker` takes an optional `context` keyword; `gui/app.py` passes the `resolve_context` output so backend_name/backend/cores come from the context instead of being re-derived. Hermetic callers keep the derive-as-before fallback (no test edits). `backend_name` normalises a falsy ocr_backend to "surya". Findings D5 synced. Gates green: 908 tests, ruff, mypy.
- refactor: cohesion pass step 11 — GUI window-bounds + defaults single source — `settings_bounds` owns the bounds and reads its missing-key fallbacks from `settings.DEFAULTS` (annotated `dict[str, Any]`); `gui/app.py` calls `settings_bounds` instead of re-deriving; `settings_panel.py` display defaults read `DEFAULTS`. Bounds values int-coerced (robustness normalisation). Findings D7/A14 + B synced. Gates green: 908 tests, ruff, mypy.
- refactor: cohesion pass step 10 — setup.sh → env.sh — `env.sh` gains `env_setup` (explicit-setup contract delegating to `env_auto_fix`); setup.sh steps 2+3 collapse into one call — hardcoded env names die, the CONDA_PREFIX fallback comes with the owner, verify/GPU steps renumber to 3/3b. Findings A10 + B synced. Gates green: 908 tests, ruff, mypy, bash -n.
- refactor: cohesion pass step 9 — front-matter single owner — `text_utils.FRONT_MATTER_RE` (grouped line-based pattern; the epub sanitiser's `_clean_fm` keeps its header/body/footer group indices) + `split_front_matter` + `has_front_matter` own the block shape; epub.py (both sites), lm_correction and epub_text route through the owner; metadata keeps its loose existence check via `has_front_matter` (a truncated hand-edited header still counts as present). Edge normalised: an empty `---\n---\n` block now matches at the regex sites. Findings A8 synced. Gates green: 908 tests, ruff, mypy.
- refactor: cohesion pass step 8 — WINDOWS single owner + env-name merge — `window_hours.WINDOWS` owns the window map; `cli` re-exports it (test import unchanged) and `gui_bridge` derives `WINDOW_SETTINGS` from it (end hour → stop_hour; end 24 → disabled-only write). `ALL_BACKENDS_ENV` dropped (same literal as `CONDA_ENV`); `conda.find_env_bin` compares against `CONDA_ENV`, behaviour unchanged. Findings A7 + B synced. Gates green: 908 tests, ruff, mypy.
- refactor: cohesion pass step 7 — B43 subprocess wrapper — `subprocess_utils.run_text(cmd, timeout)` owns the B43 decode contract (captured output, text mode, invalid-byte replacement, explicit timeout); calibre, consensus, epub (pandoc) and epub_jobs route through it, each keeping its own timeout; error policies unchanged. The two epubcheck sites keep `run_epubcheck`'s injectable seam (step 3) by design. Module-attribute test patches intercept the call unchanged. Findings A3 synced. Gates green: 908 tests, ruff, mypy.
- refactor: cohesion pass step 6 — JSONL family — `json_utils.append_jsonl` + `load_jsonl` own the append/read mechanics; the five append sites (benchlog, reprocessing queue, correction report, pattern-review report, pattern-decision report) route through them; `record_decision` delegates to `_append_line` (message parameter keeps each report's log text); `benchlog.load_rows` + the pattern_review readers delegate to `load_jsonl`. Deviations recorded: lm_correction's queue read stays inline (`summary["queued"]` counts raw lines — site semantics); corpus_verify's bulk write is a whole-report write, not an append. Findings A2 synced. Gates green: 908 tests, ruff, mypy.
- refactor: cohesion pass step 5 — atomic-write family — `json_utils.atomic_replace` owns the tmp+rename+cleanup mechanics shared by the five atomic writers; `save_json`, `layout._save_cache`, `inbox.save_record`, `settings._write_raw`, `verify.write_lock` route through it, each keeping its own tmp-naming convention, payload format, mkdir, and error policy (the family's differences are legitimate — the mechanics are the shared part). `verify.write_lock`'s locale-default encoding normalises to UTF-8 (YAML lock content is ASCII). Findings A1 synced. Gates green: 908 tests, ruff, mypy.
- refactor: cohesion pass step 4 — exists-non-empty consolidation — private `_exists_nonempty` in `paths.py` owns the check; `md_exists_nonempty`/`epub_exists_nonempty` are thin wrappers (byte-identical bodies gone); `epub_jobs.launch_epub_job` + the `run_state` skipped branch call `epub_exists_nonempty` instead of inlining the stat check. Findings A5/D6 synced. Gates green: 908 tests, ruff, mypy.
- refactor: cohesion pass step 3 — epubcheck owner + timeout constant — `epub.run_epubcheck` owns the epubcheck invocation and ERROR/FATAL classification (B43 hardening included); `EPUBCHECK_TIMEOUT` moves to `constants.py` (the build-time literal 60 and the audit's named constant unify). `corpus_verify._check_epubcheck` delegates, passing its own `subprocess.run` as the injectable seam so its test-patchable module reference is unchanged — no test edits; the now-unused `shutil` import drops. Findings A4 + B synced. Gates green: 908 tests, ruff, mypy.
- refactor: cohesion pass step 2 — resume-condition predicates shared — `progress.fresh_deliverables` + `progress.epub_rebuild_due` own the done-skip/EPUB-rebuild conditions; `resolve_resume` composes them and the GUI worker's four inline copies (two dry-run mirror, two real loop) call the shared predicates. Full `resolve_resume` adoption in the worker rejected on behavior grounds: the worker's path policy carries a lone-pdf flat fallback the owner doesn't model (`md_path_for` raises outside the source dir), and its skip rule deliberately omits the done-status gate. Pure logic extraction — paths, existence checks, and every emitted line unchanged. Findings table A6/D1 + §E/§F synced. Gates green: 908 tests, ruff, mypy.
- refactor: cohesion pass step 1 — canonical version owner extracted — the `_version` body moves from `cli.py` to a new `pdfs_to_epub/version.py` (`version()`), so `gui/worker.py` and `bench.py` import it directly instead of pulling in the whole CLI module (argparse/signal/socket). `cli._version()` delegates to it, passing cli's own repo-root and `subprocess.check_output` seams so the four version tests' existing patches (`cli.__file__`, `cli.subprocess`) drive the derivation unchanged — no test edits (refactor protocol). `import subprocess` restored in cli.py for the seam. design.md §Implementation-notes version paragraph synced. Gates green: 908 tests, ruff, mypy. Findings table: docs/refactor-findings.md.
- docs: production-run lesson capture (the user instruction — update docs once the roadmap is down to just the big calibre task; items 48/59/60/56/61/62 all landed) — history.md Chapter 8 gains the LM post-correction validation episode (the Mac mini pass repaired correctly but broke the EPUB build — dropped YAML front matter, reflowed HTML table, two lost italic tags — and the deterministic structural protection + validation fix) and the night the roadmap emptied (items 46/51/54/57/48/59/60/56/61/62 under the delegated grant); the state-of-union line updated (suite 767 → 908; the chain now carries the LM repair pass + pattern-review queue); the CUDA laptop's pandoc drift recorded as resolved. large-library-guide §11 gains five lessons (machine settings beat CLI defaults — the flat layout was the production box's own settings file; the change ratio cannot see a tag; a silent log is the weakest monitoring surface; share the GPU not the memory — one 4B model coexists with the OCR server on 16 GB, a second OOMs; validate on a copy — no write contention) + troubleshooting entries (zero EPUBs mid-run — the drain phase; the LM correction pass runs for days — expected, ~36 s/chunk under contention, progress in the log). surya.md §7 gains the measured pass timing (~36 s/chunk under GPU contention; ~2 days projected for the production queue at the contended pace; the item-59 progress lines are the honest unit).
- docs: roadmap items 59–62 added (2026-12-29, delegated grant, user away) — post-48 bug-hunt pass: 59 (LM-correction progress visibility — per-chunk progress through the emit seam), 60 (chunk-level retry on transient backend failure — one retry with backoff, persistent failure keeps the original text), 61 (Calibre library sync for corrected EPUBs — best-effort push-to-library gated on the calibre setting), 62 (GUI surface for --lm-correct — opt-in checkbox mirroring the item-42 transient-checkbox pattern). Decision lines recorded; implementation-order note updated — open order 59, 60, 56, 61, 62 (59/60 first so the boundary-launched production pass carries them; 56 next — its after-45/47/48 constraint satisfied now 48 has landed); Last-reviewed updated.
- tests: shared `settings_file` fixture + test-bug pass — new `tests/conftest.py` owns the pytest fixture wrapping `helpers.settings_file`; the three identical local wrappers (test_cli_integration, test_inbox, test_parse_settings_resolve_context) are removed (test_cli_integration keeps its direct import — it writes custom-content settings files). Test-bug pass: two no-raise tests strengthened to pin their documented contracts — `test_append_reprocess_queue_failure_not_fatal` now asserts the failure is logged (caplog), and `test_save_json_swallows_errors` asserts the failure leaves nothing behind (no partial file, no stale tmp). AST scan of the suite: every test function carries a real assertion or a `pytest.raises` block. Suite count unchanged (refactoring, not new coverage); ruff + full suite green.
- docs: roadmap triage re-review 2026-12-29 (post-B47) — portfolio review of every open Section-B item per the maintainer: item 54 (`--files-from`) pulled forward — implement right after 46, ahead of 51 (easy, independent); item 57 (era-aware gates) un-deferred — implement now (small, independent), joining the post-46 cluster; item 58 added (corpus verifier — read-only post-run QA audit of converted EPUBs: epubcheck strict, cover/title date match, literal-asterisk residue, artifact + media integrity; sequenced after the post-46 cluster 54/57, before 51/48); items 48/51/56 keep their recorded order (48 after 51, 56 after 48). Implementation-order note + Last-reviewed updated; the file is actionable — cycles start at Implement in the listed order (46, 54, 57, 58, 51, 48, 56).
- chore: CUDA-laptop pandoc drift resolved (3.11 → 3.15) — the CUDA laptop now runs the lock-pinned pandoc: static 3.15 binary installed to `~/.local/bin`, and a guarded PATH block added to `~/.profile` so login shells (incl. screen-launched runs) resolve it — the `.bashrc` PATH block covers interactive sessions only (`.bash_profile` sources `.profile`, not `.bashrc`). The pacman 3.11 at `/usr/bin` stays in place; a bare non-interactive ssh command still resolves it unless the binary is installed system-wide (one optional sudo command, documented). conda-env-setup.md fleet matrix CUDA-laptop cell + drift note synced (resolved). Verified: `bash -lc` on the CUDA laptop resolves pandoc 3.15; its checkout pulled to current main by fleet-sync.
- docs: `ia` fleet install matrix + upload-auth gotcha — conda-env-setup.md §Fleet install matrix gains an `ia` row (pipx 5.13.0 on the Mac mini / M1 Pro machine / dev box; venv + symlink 5.13.0 on the CUDA laptop — no system pip, PEP 668; old 5.0.5 removed on the M1 Pro machine + the M1 machine), and a note records the 2026-12-29 upload-auth incident: IA-S3 `Authorization: LOW access:secret` simple mode fails `ia upload` with `SignatureDoesNotMatch` on a stale `[s3] secret` while `ia list` on public items keeps working (reads do not validate the key); the Mac mini, M1 Pro machine, and M1 machine were stale — synced to the working secret and verified per host with a test upload + delete. No secrets in docs.
- docs: resume outcomes, chapterize caveat, B46 escape clarification — design.md main-loop pseudocode now documents the real resume behaviour (verified against `progress.resolve_resume` + `run_state.run_conversion`): done-skip requires status `done` **and both deliverables present**; the **EPUB-REBUILD** branch (Markdown present, EPUB missing or recorded-failed, status done/untracked → OCR skipped, EPUB stage only, `[EPUB-REBUILD]` log line, immediate launch on the same tracker) — the path legacy md-only books take on resume; `epub_done` marker semantics (v3: `False` = recorded EPUB failure → never skip; `None` = pre-v3 writer → existence-check fallback); `init_resume` stale-drop (done marks whose deliverables are gone → treated as untracked, WARNING count). Chapterization: the frequency heuristic presumes repeated heading text — unique-heading input falls back to first-occurrence promotion regardless of level (observed: magazine-marker Markdown 13 chapters vs the natural 9; the refresh build skips chapterize). B46 item (2): all asterisk/underscore runs escape with no emphasis-pair protection (generators emit `<b>`/`<em>`, not Markdown emphasis; ch213 crossing); legacy Markdown-emphasis input must pre-convert to `<em>`/`<strong>` before the build (the magazine refresh, 2026-12-29). history.md Chapter 8 gains the magazine-refresh episode (audit, cover-date truth, the two assumptions the refresh exposed).
- docs: Docker plain-language note + verification status — README §Docker gains a "what is a container" paragraph for non-technical readers and an explicit **verification status: not human-tested yet** (container definition + `--check` smoke path exist, but no end-to-end conversion has run through the container; the image has never been built on the fleet; the conda env remains the reference path). Stale claim fixed: the smoke-test line no longer says "CI" — no CI job builds the image. large-library-guide glossary gains a Docker/container entry (same status note).
- docs: formatting + first-use link pass (maintainer request) — (1) dense prose blocks split into lists/tables for readability: testing.md remote-verification steps → numbered list, GUI-widget/integration/script-test coverage → bullets + a focused-tests table; settings.md and user-guide.md CLI-args→GUI bridge → bullets (mappable flags / persistent write / ignored flags); README comparison alternatives → per-tool bullets, performance history → timeline bullets, GUI-launcher flag handling → bullets; design.md born-digital "Execution" bullet → sub-bullets (boilerplate stripping / gap-driven joining / optional enhancement / fallback / OCR scope / output); conda-env-setup samples bullet → nested steps. test_docs_sync bridge-list test updated to extract the new bullet-run form (same exhaustive lists). (2) Every md page now links each external project/tool at first use (267 links: pandoc, epubcheck, PySide6, pypdfium2, pymupdf4llm/MuPDF, miniconda/conda, Calibre, Markdown, EPUB3, Surya, llama.cpp, MLX, Tesseract, OCRmyPDF, GNU screen, GitHub CLI, Internet Archive, EbookAutomation, Guiprep, Marker, Docling, MinerU, RapidOCR, vLLM, ollama, PyYAML, OpenCV, jq, ruff, mypy, pytest, ROCm, watchdog, Homebrew, GitHub) — canonical URLs reused from large-library-guide §14; code blocks and headings skipped, already-linked and in-URL occurrences left alone.
- docs: power-cut recovery runbook — new docs/power-cut.md: survives-vs-dies table, automated recovery via scripts/resume-fleet.sh, ordered manual recovery with per-step checks, cautions (mount check before relaunch; compare resume counts; spot-check one book after recovery), full-rebuild fallback, safe-to-expose notes. README §Guides synced.
- docs: large-library fleet guide — new docs/large-library-guide.md: the 5,465-book (~660k-page) [Calibre](https://calibre-ebook.com) conversion as a real-world case study for regular users — dual-track phases (exact commands + delegate prompts), per-phase checkpoints, and decision rationale: §1 records why each machine got its role (measured rate × stability-over-days × noise × energy, assigned from bake-off evidence — production run to the quiet low-energy Mac mini, OCR-heavy subset to the GPU box, QA to the slow laptop, coordination to its own machine); §13 records the full decisions-and-why list (accuracy-first, source untouched, split method, monitoring method, atomic resume state, page-count-scaled timeouts, IA links as reference, non-English advisory caveat, fidelity-only editing); a start-here planning checklist (inventory → acceptance bar → SSH → bake-off → role assignment → split → recovery plan → launch) with overkill guidance; §14 external-software-tools reference (what each tool does + homepage, verified against the code and project homepages — runtime deps marked). Privacy: role names + placeholders, no IPs/credentials (public repo).
- docs: scripts/resume-fleet.sh — post-outage recovery sweep codifying the runbook: per ssh alias, check-before-act and idempotent (healthy machines reported and left alone, dead conversion sessions relaunched); production box gets library-mount check + resume-state integrity + relaunch-when-dead; worker boxes get a checkout/process report; --dry-run and --verify modes; env-overridable config (no secrets, no IPs). bash -n clean; dry-run tested against the live fleet. README §Project structure synced.
- docs: archaic-English modernisation tier — editor.md §Archaic English (canonical home, decision 2026-12-29): books 200+ years old (measured 40 of ~5,795 dated OPFs — 3 pre-1626, 16 pre-1726, 21 pre-1826; ~0.7%) use archaic forms the modern top-10k gates under-score (expected, advisory — same class as the non-English caveat; a good layer may be demoted to full OCR — time cost, not accuracy loss). Modernisation is a distinct editorial mode outside fidelity restoration (changes the author's words): full editor conversion to modern English, per-book human decision, LM-assisted bulk via the light-editing workflow; source untouched so any mode is re-derivable. Scope exception recorded in editor.md §Scope; guide §8 caveat added.
- docs: roadmap item 57 added (era-aware quality gates for archaic English) — Decision (2026-12-29): advisory-only, no code — the modern top-10k gates under-score the measured 40-book archaic set (editor.md §Archaic English records the behaviour as advisory + the modernisation tier); revisit if exposure grows or false demotions become a real time cost (era-aware vocabulary or pre-1826 gate bypass then). Implementation-order note updated (57 deferred, not in the active sequence).
- docs: large-library-guide §10 — "Where the language model runs — local inference": the two LM roles mapped to machines (orchestration assistant on the dev box; light-editing model on the production box's [MLX](https://github.com/ml-explore/mlx) stack), the privacy/zero-API-cost case for local inference, and a measured example (a ~3B-active MoE at aggressive quant on a 24 GB AMD GPU with speculative decoding — ~350 tokens/sec decode, ~0.5 s TTFT) with the caveat that reasoning effort/context/tool calls dominate real-task speed; §8 step 5 cross-references it.
- docs: large-library-guide — added the [toc] [marker](https://github.com/datalab-to/marker) under the title (matches the repo's existing docs convention — benchmarking.md, design.md) so [markdown](https://daringfireball.net/projects/markdown/) tooling can render a navigable table of contents.
- docs: large-library-guide improvements — fixed `ssh-copy-key` → `ssh-copy-id` (§4, the real command); added a plain-language glossary (§Glossary, before Related reading) for the non-developer audience; added an ASCII fleet-topology diagram (§1) showing the roles and their jobs; the intro now points readers to the glossary.
- docs: large-library-guide — added a short troubleshooting gotcha list (## Troubleshooting, after §11): symptom → meaning → one action for the eight things a user will encounter (idle-looking job, failed book, quality flag, dropping disk, post-cut count, dropped session, duplicate work, slow dense book) — deliberately brief and self-teachable rather than exhaustive, cross-referencing the relevant sections.
- docs: README enhanced from the large-library-guide — accuracy-first quality-gates bullet added to §What you get (shipped gates only: text-layer scoring/demotion, provenance verification, book-level score + reprocess queue; links guide §8); the Mac-mini headline bullet now links the full case study; a multi-machine cross-link added under §Running multiple instances (guide §6). Guide §6: `--files-from` marked planned (roadmap item 54 — not yet shipped; the disjoint author-folder split works today). Accuracy/truthfulness pass per the maintainer.
- OCR-path preprocessing (roadmap 53 — partial scope: consensus path; surya-path integration for demoted pages deferred pending dependency + calibration decisions) — new `pdfs_to_epub/ocr_preprocess.py`, pure Python (no PIL/numpy assumed — the requirements-lock pins neither; [pypdfium2](https://pypdfium2.readthedocs.io) bitmaps consumed directly): grayscale conversion + Otsu global binarisation, Sauvola local-threshold retry when the page's mean TSV word confidence is below 90 (keep the better result — the phone-photo fix that cut errors one division), noise-line drop (lines whose mean word confidence < 40 are stamps/show-through/page edges — the source of garbage lines and "[tesseract](https://github.com/tesseract-ocr/tesseract) exit 1" corrupt pages), and a deskew angle estimate (projection-profile variance over a bounded probe) triggering `tesseract --deskew` above 0.3°. Wired into `consensus.tesseract_transcribe`: the Tesseract pass now runs with TSV output, the confidence signal drives the adaptive retry, and noise lines are dropped from the kept variant; B43's replace-decode preserved. Thresholds (`retry_conf_floor`, `noise_line_min_conf`, `deskew_min_angle_deg`) register in `THRESHOLDS`. 16 new tests in tests/test_ocr_preprocess.py (hermetic — monkeypatched tesseract); 2 consensus tests updated to the TSV contract; shared TSV builder in tests/helpers.py; design.md + testing.md + roadmap.md synced.
- Book-level quality gate (roadmap 47) — new `pdfs_to_epub/book_quality.py`: `BookQualityRule` (the second rule on the roadmap-55 harness) scores each finished book Impresso-style (OCRQA) — distinct word-form ratio against the bundled top-10k English reference (case/punctuation/digits normalised; distinct forms so function words don't dominate) plus item 45's artifact metrics as diagnostics. Books below the calibrated threshold (0.5 — healthy layers measure 0.67–0.68, 40%-corrupted 0.245) flag in quality.json (`rules`) and join the run's reprocessing queue (`<output_dir>/.reprocess.jsonl`), consumed by item 48 and full-OCR reprocessing; flags are advisory. Books under 100 distinct forms are undecidable (no finding). Harness `merge_findings` now appends (multiple rules contribute in run order); thresholds register in `THRESHOLDS`. 16 new tests in tests/test_book_quality.py + 1 harness append test; design.md + testing.md synced.
- Text-layer quality gate (roadmap 45) — new `pdfs_to_epub/text_quality.py`: `TextLayerRule` (the first rule on the roadmap-55 harness) scores each text-layer page before it is trusted with intrinsic checks (U+FFFD/encoding-damage ratio, dictionary hit rate on 4+ char words against the bundled top-10k English frequency list `data/english_10k.txt`, short/long token artifact shares, alphabetic density). Garbled (U+FFFD > 10%) or lexically implausible (dict hit < 0.6 on ≥ 20 decidable words) pages demote to OCR in `run_surya_single`; suspect U+FFFD (2–10%) and artifact/density deviations flag only. Per-page scores record in quality.json (`text_scores`); the book-level finding rides in `rules`. All thresholds register in the harness `THRESHOLDS` registry (single-sourced). Bundled vocabulary packaged via `[tool.setuptools.package-data]`. Corpus-validated: the dense-scan calibration layer 15/15 pages pass (dict 0.64–0.82). 19 new tests in tests/test_text_quality.py; design.md + testing.md synced.
- Quality-rules harness (roadmap 55) — new `pdfs_to_epub/quality_rules.py`: `Finding` shape (name/score/verdict/detail), `QualityRule` protocol (`check(payload) -> Finding | None`, best-effort — None/raising never fails the conversion), `evaluate` (collects findings in rule order, raising rules logged and skipped), `merge_findings` (records under the `rules` key alongside page_modes/mode_summary/consensus/layout in quality.json), and the `THRESHOLDS` consolidated registry — the single documented home for the quality chain's thresholds; existing constants stay single-sourced in their owning modules (textlayer provenance gate, structure join/boilerplate constants, consensus confidence floor) and are referenced, never copied. Roadmap 45/47 implement as thin rules on it; 46 shares the Finding/verdict shape. 9 new tests in tests/test_quality_rules.py; design.md + testing.md synced.
- EPUB line joining + hyphen repair (roadmap 52) — new `pdfs_to_epub/epub_text.paragraphize`, applied to the scratch copy at EPUB build time (`make_epub`); the source `.md` keeps its line structure for LLM consumption, the EPUB gets real paragraphs. Heuristics (fidelity only): wrapped-line joining; paragraph boundaries at sentence punctuation + capital start; line-end hyphen repair (lowercase start joins without the hyphen, uppercase keeps the compound intact — never auto-join all); drop-cap rejoin ("T" + "he" → "The", pronoun "I" exempt); page-break merge after `,` `;` `:` when the next content starts lowercase; whitespace collapse; front matter/code fences/structural lines pass through verbatim. Corpus-validated on [surya](https://github.com/datalab-to/surya) OCR output (234 lines joined, front matter/headings/images intact, character count preserved). 15 new tests in tests/test_epub_text.py; design.md + testing.md synced.
- Hardened boilerplate removal on the text path (roadmap 49) — `structure._strip_boilerplate`: decorated folios ("— 53 —", "[69]", "· 53 ·") have their decoration stripped before the page-number match (`_folio_stripped`; `PAGE_NUMBER_RE` extended with optional p/pp/no prefixes); repetition keyed on a normalised fingerprint (`_boilerplate_fingerprint` — digit runs masked, letter-spaced tokens collapsed above 3 single-char tokens) so varying running headers ("Chapter 4 … 35" vs "… 36") and letter-spaced headers ("T HE S UFFERING S ERVANT 131") are caught; masked-only matches require the line's own top/bottom band, so mid-page content whose digits carry meaning ("Age at impact: 33 years old", bibliography years) survives; a heading-sized first line is preserved as the chapter's title ([Guiprep](https://github.com/DistributedProofreaders/guiprep)). Corpus-validated on a dense scan + a word-level-layer book: scan marker "3•" removed, chapter/title headings preserved, content lines survive (19 added lines on the dense scan, 5 on the word-level book; 1 banded fragment + 1 scan marker removed). 4 new tests in tests/test_structure.py.
- docs: benchmarking.md §18 — the M1 Pro machine's role decision: QA/editor host, not a converter (slowest node — [llama.cpp](https://github.com/ggml-org/llama.cpp) 41.8 s/file vs the Mac mini's MLX 17.5; MLX slower than llama.cpp on M1 Pro, reverse of the Mac mini's MLX win); hosts per-book editorial/readability review, verification cross-checks, and the roadmap-56 review queue; auto-mounts the Mac mini library at its mount point (the EPUB share's visibility confirmed 2026-12-29 — 103 EPUB folders readable); verify-fleet clean (drift noted: active env `base`).
- docs: benchmarking.md §17 + roadmap item 46 — old books (100+ years) are the item-46 side-by-side stress cases (dense old-style typography, faded ink, historic print quality stress the layer; the hard tail where the trust/re-OCR boundary is crossed); measured on the live library: 985 pre-1926 books, 479 pre-1900 of 5,801 dated OPFs — the calibration set draws from that pool.
- docs: light-editing workflow recorded — editor.md §Light-editing workflow (canonical home): hybrid mechanism (item-48 LM does the bulk fidelity restoration on flagged books; the human reviews uncertain decisions and audits the automation — hundreds, not thousands), six-step design (hard gate via 45/46/47 → tiered triage by the LM's confidence + self-verification → review patterns not instances → batched decision prompts ~10–15 with evidence packets → calibrate-once then trust the proxy → feedback loop shrinking the escalated set), anti-rubber-stamping guards, the M1 Pro machine hosts the review queue. Roadmap item 56 added — batched pattern review queue (the tooling build: evidence-packet generation, pattern grouping, queue, feedback loop; 5/10, sequenced after 45/47/48); item 48 decision cross-references the workflow; implementation-order note updated (56 after 47+48).
- docs: benchmarking.md §17 — item-46 pilot on a dense scan (228 pp, OCRmyPDF/Tesseract invisible layer): layer-vs-full-OCR side-by-side. Document agreement A↔B 96.9%/99.0%, Jaccard 95.9% (a *good* layer); artifact rates comparable (short 23.5% vs 23.4%, joined 0.2%, 0 U+FFFD) — item 50 brings the layer to fresh-OCR cleanliness. Aligned samples: p81 both engines share the "ca 't" curly-apostrophe misread (a fidelity edit, not an OCR choice); p6 letter-spacing is the book's own typography (both engines reproduce it; item 50 correctly leaves it). Derived rules feed roadmap 45/46: trust the layer at ≥ ~95% Jaccard + comparable artifacts + no U+FFFD; re-OCR below ~90% / >2% U+FFFD / <90% coverage; item 44 refinement — an agreement gate (46), not blanket demotion, decides (provenance is not destiny). Roadmap item 46 decision updated with these calibrated thresholds.
- docs: roadmap item 55 added — quality-rules harness (`pdfs_to_epub/quality_rules.py`: Finding shape, rule protocol, evaluator into the existing quality.json schema, consolidated thresholds) — systemisation decision recorded per the maintainer: build before item 45; items 45/47 implement as rules on the shared harness, 46 shares the Finding/verdict shape; implementation-order note updated (55 inserted before 45; constraints 55 before 45+47).
- Gap-based word reconstruction on the text-layer fast path (roadmap 50) — `structure._join_spans` replaces the flat `" ".join` of text-object spans with gap-driven joining: a space goes between consecutive spans only where the horizontal gap exceeds the line's adaptive threshold. Glyph-level layers (median stripped span length ≤ 2, `_is_glyph_level`) get per-line gap-clustering thresholds (`_line_space_threshold`, tight band ≤ 0.25 em, default 0.30 em); word-level layers join above `WORD_SPACE_MIN_EM` (0.08 em — TeX tight justification at 0.147 em stays spaced); deep overlaps (`STACKED_OVERLAP_EM` -0.75 em) are stacked duplicate copies and are spaced (the pre-50 behaviour); typographically tracked headers re-join (`_is_spaced_header`). Calibration measured on a dense-scan page (word-end gaps 0.81 em vs within-word 0.11 em) and a word-level-layer book; validated on the 101-file live corpus in both error directions: short-token artefacts mean 21.4% → 16.2%, worst 97.5% → 67.5% (books > 40%: 6 → 2); merged-token artefacts mean 0.61% → 0.75%, worst ~11% unchanged — the residual merges are fragmented OCR layers whose merged output reads better than the old letter-spaced fragments. 12 new tests in tests/test_structure.py.
- docs: roadmap item 54 added — CLI `--files-from` option (explicit file-list subsets for fleet splits; 3/10) — added at the maintainer's request as a follow-up to the CUDA-laptop symlink split; implementation-order note updated (54 independent, no sequencing constraint).
- docs: benchmarking.md §16 — the CUDA-laptop fleet-split plan with the maintainer's 2026-12-29 decisions: conversion split + QA role; source access solved (rclone mount → live library); [conda](https://docs.conda.io) env mirroring the Mac mini; 3–5 book CUDA-vs-MLX bake-off before trust; disjoint author-folder split via staged symlinks; the CUDA laptop takes the OCR-heavy subset; output to its local data disk with periodic rclone copy-back into a Mac mini staging folder; rates pending measurement.
- docs: history.md gains Chapter 8 — the conversion stage (5,465-book Calibre library), narrated in the house style from the 61 commits since v3.9.0: the estimate + B41 (v3.9.1), metadata.opf + B42/B43 (v3.10.0/v3.10.1), the conversion-quality audit + triage pass, the quality chain (harness 55, provenance 44/B44, text-layer 45, book-level 47, boilerplate 49, word reconstruction 50, paragraphisation 52, preprocessing 53), the dense-scan pilot (95.9% agreement — provenance is not destiny; 985 pre-1926 calibration pool), editor.md light-editing + items 56/57, the fleet split (§16/§18) + power-cut runbook + large-library guide, the Mac mini run + B45/B46 (258 → 0 strict-epub findings), the CachyOS map correction, and the README appreciation section. Chapter 7's closing line stands as the period beat.
- docs: README gains a "Show your appreciation" section (after Author) — a personal thanks with no transactional framing (nothing to unlock, no payment required): PayPal (vijay@yoyo.org), gift vouchers (UK preferred; international vouchers to the UK or emailed codes), and hardware donations (spare machines/drives, UK preferred, email to arrange collection or postage).

### Fixed
- Rebuild raise path restores the original like the failed path (B96) —
  `rebuild_epub_file` restored the in-memory original only when `make_epub`
  returned `ok=False`; when the build raised, the file was left in whatever
  state the build left it (a partial write), and the raise propagated to the
  B89 guard — against the documented contract "a failed rebuild never leaves
  the book broken, missing, or partial". The real-run `make_epub` call is
  now wrapped: any raise restores the same way (the in-memory entries are
  re-zipped back) and re-raises into the runner's per-file failure record —
  the contract holds on both paths; the docstring states it; 1 new test pins
  the restore + "failed" record path.
- Failed repair records keep the backup they already wrote (B95) —
  `_failed_record` hardcoded `backup: "—"`, but `_prepare_backup` runs
  before the failing write, so a write-path failure after a successful
  backup recorded "—" while `book.bak` sat on disk and the summary read
  "backups: 0 written, 0 kept" — the backup was real but invisible to the
  record, the BACKUP column, and the counts. The three per-file functions
  now take an optional `state` observation slot: the backup state lands in
  `state["backup"]` the moment `_prepare_backup` returns, and both runners
  pass it to `_failed_record` — the failed record reports the real state
  ("written"/"kept"/"off"/"failed"), `backups_written`/`backups_kept` count
  it, and "—" remains only when the failure happened before the backup
  phase or nothing was observed. 3 B89 tests updated/extended with the
  real-state pins.
- MathML pass survives a write-path IO failure (B94) — the B90 widening
  covered only the read (`read_zip_entries`); the rewrite phase (tmp zip
  write + `os.replace`) sat outside the try and the call site is unwrapped,
  so a read-only directory or ENOSPC propagated `PermissionError` out of
  the pass: the pipeline's EpubStage recorded a complete EPUB as failed,
  `lm_correction._default_builder` propagated, and the rebuild path
  recorded the book as failed — against the pass's own "never fails a
  build" promise. The try now covers the rewrite phase with tmp cleanup (the
  partial tmp is removed, the original stands); the docstring states the
  both-phase best-effort policy; 1 new test pins the degrade-silently +
  cleanup path. Also removes B96's only realistic trigger.
- MathML property pass survives an IO failure (B90) — `_ensure_mathml_props`
  caught only `BadZipFile`, so an `OSError` (missing/unreadable file)
  propagated through the unwrapped call site — in the background-job path
  it became a traceback + exit 1 even though the EPUB built fine, against
  the pass's own "never fails a build" promise and the repair callers'
  `(BadZipFile, OSError)` convention. The except is widened to match;
  1 new test pins the degrade-silently path.
- Repair-mode batches survive a per-file failure (B89) — a write-path
  OSError or a non-UTF-8 source killing the rebuild's strict read escaped
  the per-file loop: a read-only directory + dirty EPUB raised through the
  CLI's ValueError-only catch as a raw traceback (exit 1), and a raising
  rebuild killed the whole batch — no table, no summary, no records for
  the remaining EPUBs, breaking the documented contract that a failed
  build records `rebuild-failed`, never raises. Both runners now guard
  each file: a failure records status `failed` (triage undecidable, the
  shared `_failed_record` shape), the batch continues, `failed` joins the
  fixed-shape summary and counts as findings in `exit_code_for`;
  `_run_repair_mode` broadened to `(ValueError, OSError)` with the `Error:`
  message (an IO failure on the target path is a usage error, never a raw
  traceback). 4 new tests + the exit-code mapping extended; README,
  user-guide.md, and design.md (both repair modes) synced.
- Structural pass keeps fragment-only nav hrefs (B88) — `_repair_nav`
  treated every `<nav>` anchor href that did not resolve against the
  archive as dangling, so a fragment-only href (`#toc`) read as dangling
  (the path resolver strips the fragment and finds an empty path). Every
  pandoc `--toc` EPUB carries `<a href="#toc" epub:type="toc">` in its
  landmarks, so the first `--fix-epub` on a healthy book "repaired" it:
  `nav_dangling: 1`, the landmarks emptied to `<ol />`, a backup written,
  exit 1 — against the byte-identical guarantee, and the worse-than-before
  guard could not catch it (the emptied nav is still valid EPUB). A
  fragment-only href is now a same-document reference — the nav document
  itself is the target and exists in the archive — and always resolves;
  `_resolve_in_archive`'s path contract is unchanged. 1 hermetic test in
  tests/test_repair.py + 1 integration test pinning a pandoc-built EPUB
  (with a GFM table) coming back byte-identical through `repair_epub_file`
  — jointly pinning B87 and B88; design.md structural-pass entry synced.
- Block-tag balancer leaves well-formed markup untouched (B87) —
  `_balance_block_tags` balanced every line independently (per-line stack
  reset), so well-formed multi-line markup churned: a pandoc-built `<table>`
  on its own line got its `</table>` appended and the real closes on later
  lines were stripped as orphans of the empty per-line stack. Every EPUB is
  built with `--toc`, so every book churned — a healthy two-table book
  reported `block_balance: 26` and the worse-than-before guard could not
  catch it without epubcheck. A document-wide balance gate now skips the
  pass entirely when every tracked non-void tag's raw opens equal its raw
  closes outside code fences; the per-line logic stays for genuinely
  unbalanced documents, so the B46/RSC-005 pins hold (the split-table pin's
  stray `</p>` keeps the counts imbalanced) and healthy archives come back
  byte-identical as documented. 2 new tests in tests/test_epub.py;
  design.md markup-sanitisation entry synced.
- EPUB repair keeps the file's permission bits (B86) — `_write_repaired_zip`
  mkstemp's a 0600 tmp and `os.replace` moved that inode onto the target, so
  a repaired or guard-restored EPUB dropped to 0600 while fresh builds land
  at 0644 (umask) and the markdown repair path explicitly preserves mode
  (the roadmap-75 convention). The zip write now preserves the target's mode
  like `_write_text_atomically` documents; new test pins the mode through the
  public repair path (red against the unfixed code, green with the fix).
- Heading counts rebuilt EPUBs as changed (B85) — `run_fix_epub`'s Summary
  "changed" bucket keyed on ("would-change", "repaired", "would-rebuild"),
  missing the real-run rebuild status "rebuilt": a successfully rebuilt
  EPUB (--fix-epub --rebuild over a source Markdown) fell out of every
  heading bucket while the rebuild segment right after it counted both (the
  dry run counted "would-rebuild", the real run never counted "rebuilt" —
  asymmetry from the roadmap-74 rebuild). The changed tuple now includes
  "rebuilt"; guard-restored ("restored") and failed-build ("rebuild-failed")
  records end at the original content and stay excluded. New test pins the
  heading count (red against the unfixed code, green with the fix).
- Release tooling: the `scripts/release.sh` empty-Unreleased check no longer
  false-fails on a large section — the check piped the section into
  `grep -q`, which exits on the first match while `echo` is still writing,
  so `echo` died of SIGPIPE and `pipefail` turned the pipeline into a
  failure (deterministic above the 64 KB pipe buffer; the v3.11.0
  Unreleased measures 117 KB). The check now runs as a bash regex match
  (`[[ "$section" =~ [^[:space:]] ]]`) — no pipe, no subprocess; the
  empty/whitespace/content branches are verified. Found during the
  release-readiness pass.
- Drain skipped on Ctrl-C during dispatch (B83) — `run_conversion`'s dispatch
  loop sat outside the drain `try/finally`, and the SIGINT/SIGTERM handlers only
  cover the `--window` sleep (by design, refactor-findings D4), so a
  KeyboardInterrupt raised while the main thread blocked on the jobs semaphore —
  the common case during a huge book — propagated raw: daemon workers died
  unjoined, completed-but-unhandled jobs lost their done marks/bench rows until
  resume, and the progress flush was skipped. `run_state.py` now catches
  KeyboardInterrupt around `state.dispatch` and breaks to the existing drain
  (join + handle + flush); the interrupted pdf stays pending (its worker never
  started) and resume re-runs it from scratch. The `run_conversion` docstring
  synced. 1 new test in tests/test_run_state.py (red against the unfixed code,
  green with the fix).
- Consensus gate dead on macOS (B82) — Leptonica (inside tesseract) rewrites
  `/tmp`-prefixed paths on macOS (`/tmp` is a symlink to `/private/tmp`), so every
  consensus TSV call failed with "image file not found" when the temp dir sat under
  `/tmp` (a fleet bash startup set `TMPDIR` under a user tmp dir); the `--consensus` gate
  silently recorded nothing while books still converted on the primary engine
  (8,058/8,058 tesseract failures in the Mac mini's production log). `consensus.py`
  now hands tesseract a symlink-resolved temp path (`Path.resolve` strips the
  component; no-op on Linux), pinned by a hermetic test; design.md +
  troubleshooting.md updated. Fleet hardening: bash startup `TEMP`/`TMPDIR` moved
  to `$HOME/tmp` on all machines; both Mac CLIs restarted (resume-safe). Upstream:
  tesseract#4333, leptonica#735 (Leptonica's fix #896 not yet released).
- Flat-layout same-stem collision resolved (B84) — user decision: option (a).
  `preserve_folders: true` flipped on the Mac mini, CUDA laptop, and M1 Pro machine; `move-flat-to-folded.py`
  v3 moved the flat artifact dirs of done AND pending books to foldered paths
  (moved=350, already-foldered=40, sibling-skipped=10, no-flat-artifact=3,
  verify-missing=0, done=41, tracked=403); the production CLI restarted at the
  910-page book's boundary (old pid 99014 → new pid 15015, `--order size` + foldered
  layout active). The 910-page book (OCR complete at kill): its md moved to the
  foldered path → B31 skip → EPUB-REBUILD — no OCR redo. Another book's stale done
  mark does not skip (done_skip requires both deliverables; both absent) → full
  re-conversion at dispatch; its Mac mini done entry + copy-back re-run follow the
  re-conversion. The corpus's 180 same-stem groups no longer collide.
- CUDA-laptop split benchmark row reconstructed — the row for the 2026-12-29/30 split
  run (39 PDFs, 14,257 pages, wall 26395.2 s, 737.45 Wh, RTX 5060 Ti via the CUDA
  llamacpp path) was lost to a transient ImportError at CLI exit (benchlog import
  after the summary; not reproducible — the checkout verified sound). Reconstructed
  from the split log on the CUDA laptop: 38 per-file OCR durations (one book
  took the EPUB-REBUILD path — its md already existed — so it carries no OCR
  duration), version `v3.10.2-49-g69d5121` (the checkout at run start), the hardware
  fingerprint re-probed on the host, and the power section rebuilt from the summary's
  energy line (CPU 20.35 W + GPU 80.23 W avg over 26395.2 s — energy_wh recomputes
  to exactly 737.45 Wh, pages_per_kwh 19332.8). Verified via `--bench-report`: the
  the CUDA-laptop group now reports 3 runs.
- EPUB language from the curated OPF, never the host locale (B83) — pandoc derives `xml:lang` from the front matter, falling back to the host locale when it carries no `lang` (measured: `LANG=C` → `xml:lang="C"`, invalid RFC 5646, OPF-092 ERROR under epubcheck 5.4.0 strict). `read_calibre_opf` now reads `dc:language`, and `front_matter_for` resolves the tag: an explicitly supplied lang (non-default) outranks auto-detection per the precedence chain (CLI > env > settings > auto-detect); otherwise the curated OPF `dc:language` is the source — read through the merged dict so it also arrives via `inject_metadata_for`'s OPF merge when the Markdown sits beside no OPF (the date path's pattern); absent → "en". Normalized through `clean_lang`; the tag is always written, so the host locale never leaks into the EPUB. 5 new tests (extraction, curated-OPF source, injected-merge path, explicit-override, normalization). Suite 927. Number disambiguation (roadmap 82): this B83 is the first holder — the later Ctrl-C-drain fix (`1cc4a18`) reused the number; see the newer entry above.
- Audit summary asserts the exact finding count (B79) — `test_audit_corpus_summary_and_jsonl` used `findings_total >= 2`, so an inflated count (an extra finding class firing on the bad fixture) would pass. The bad fixture yields exactly two findings (U+FFFD + literal emphasis); the assertion is now `== 2`, verified against the live audit. Suite 922.
- Dependency pins asserted exactly (B80) — `test_real_repo_files_parse` checked each pin value with `re.match(r"^\d", v)` — any digit-leading string passed ("1abc"). The pins are now asserted as an exact dict (PySide6 6.12.1, PyYAML 6.0.5, epubcheck 5.4.0, pandoc 3.15, pypdfium2 5.16.1, surya_ocr 0.24.1, tomli 2.5.0, watchdog 6.0.0); a dependency bump edits the dict — the recorded trade-off over the old "structure only" docstring. Suite 922.
- Qt platform env restored in teardown (B81) — `qapp()` (tests/helpers.py) does a plain `os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")` that no monkeypatch can undo, so the first GUI test leaked the variable process-wide; later non-GUI tests saw it. A shared `helpers.qt_env_guard()` (snapshot + restore callable) now backs an autouse conftest fixture that restores the pre-test state after every test — covering every `qapp()` call site without changing their signatures; the `QApplication` singleton persists by design. Pinned both ways (absent-before and value-before) by `test_qt_env_guard_restores_platform`. Suite 922.
- Metadata date assertion pins the value (B78) — `test_inject_metadata_writes_front_matter` asserted `"date:" in text`, which passed on any date (or a stale one). The front matter is yaml.safe_dump output (quoted strings), so the test now parses the block and asserts `front["date"] == date.today().isoformat()` — the same pattern as the `front_matter_for` test, quoting-independent. Suite 921.
- Deskew tolerance tightened to one probe step (B75) — `test_estimate_deskew_angle_recovers_skew` asserted `abs(abs(est) - 1.72) <= 1.0` around the ideal angle, accepting (0.72, 2.72) — a third of the whole probe range, so a badly-biased estimate passed. The probe scores at `DESKEW_ANGLE_STEP` (0.5°) steps and the measured estimate on the fixture is 1.0° (nearest-neighbour bias, documented); the window is now one probe step around the measured value, anchored to `DESKEW_ANGLE_STEP` so a step change moves the tolerance with it. No test added — the existing test is tightened; suite 921.
- Corpus-audit epubcheck probe patched per-module, not the stdlib (B77) — `_no_epubcheck` (and the error-lines test) replaced the stdlib `shutil` module's `which`, leaking the stub to every library calling `shutil.which` during the test. The probe lives in `epub.run_epubcheck`, so the patches now replace the epub module's own `shutil` reference with a `SimpleNamespace` stub — the stdlib module stays intact in-test. (The decision line said `cv.shutil`; `corpus_verify` has no shutil of its own — its probe delegates to `epub.run_epubcheck`, whose module reference is the real seam.) Suite 922.
- Docs-sync guards match whole tokens (B76) — `test_cli_flags_documented_in_readme` and `test_settings_keys_documented_in_design` used substring containment, so a prefix-sharing name passed hidden inside a longer one (`--v` satisfied by `--verbose`, `--cleanup` by `--cleanup-dry-run`, a key `v` by `verbose`). A shared `_has_whole_token` helper (name-bounded by non `[A-Za-z0-9_-]` characters on both sides — hyphens/underscores are name characters, so `--strict` is not satisfied by `--strict-epub`) now backs both guards; verified the current README/key list pass and the prefix cases fail. Suite 921.
- Second exit code asserted + conda neutralised (B71) — `test_cli_backend_flag_persists_and_exit_2` assigned the second rc (the surya run against the missing source dir) but never checked it, and the test never neutralised conda activation (environment leak — the CLI could activate a real conda env mid-test). The second rc is now asserted (1 — the pipeline run fails on the missing source dir) and `no_conda(monkeypatch)` from tests/helpers.py pins the activation seam. Suite 917.
- TOC demotion test pinned by line equality (B72) — `test_rare_headings_demoted` asserted `"# Rare" in out` / `"## Common" in out` as substrings, but `"## Common"` is a prefix of `"## Common2"` and `"# Rare"` is a substring of `"## Rare"` — the assertions passed even when the frequency tie broke the wrong way (Common kept, Rare demoted). The test now counts exact heading lines (`# Rare` ×2 kept, `## Common` ×2 demoted, `## Common2` ×1 demoted), which fails the wrong tie-break (verified against a simulated wrong-tie output). Suite 917.
- cover_for cache covered (B73) — the per-(pdf, out_dir) cover cache had no test: a stale entry surviving invalidation, or a truthiness check re-resolving a cached None, would go unnoticed. New hermetic test in tests/test_cover.py (fake cover_image + fresh module cache) pins all three: repeated calls resolve once, invalidation re-resolves to a fresh cover, and a None result is cached (key presence, not truthiness). Suite 918.
- MLX adapter state save/restored per test (B74) — the two `_MLX_STATE` tests reset the module cache at their start but never restored it, leaking a fake `"model"` into later tests — `mlx_generate` short-circuits on the cached model, so an order-dependent test could silently reuse the previous test's fake instead of exercising the load path. A `fresh_mlx_state` fixture (tests/test_lm_correction.py) saves and restores the cache around every test that touches it; the manual mutations are gone. Suite 920.
- Heading math fails the strict EPUB gate — mathml property declared post-build (B82) — when a heading contains math, pandoc's epub3 output puts `<math>` into nav.xhtml but marks only the chapter items `properties="mathml"`, so the nav item trips OPF-014 under --strict-epub (the same gap an older calibre export left on the archived collection — measured: `# The $E=mc^2$ chapter` fails strict; production heading-math books would fail their EPUB builds). `make_epub` now post-processes the built zip before validation: every manifest item whose document contains `<math` gains `properties="mathml"` (existing property lists extend; the zip rewrite is skipped entirely when no document carries math, so the batch path pays nothing; an unreadable result is best-effort — epubcheck reports it). 2 new tests in tests/test_epub.py (hermetic zip fixtures) + the heading-math strict-build pin in tests/test_epub_integration.py. Suite 920. Number disambiguation (roadmap 82): this B82 is the first holder — the later consensus-gate fix (`e04930e`) reused the number; see the newer entry above.
- Setup-report rc hard-coded under a sealed probe environment (B70) — `test_setup_json_exit_codes` recomputed the expected rc from the same `report["tools"]` the CLI used to derive it (tautology — an rc-logic change would pass unnoticed). The test now seals the probe environment (private HOME + a PATH carrying only the checked tools minus conda/surya_ocr, so neither the home-layout scan nor `conda info --base` resolves) — surya_ocr (required) is missing by construction on every machine — and the expected rc is hard-coded (1), with the surya-missing premise pinned explicitly. Suite 917.
- Env-dependent repo-root probe made hermetic (B69) — `test_find_repo_root` asserted `find_repo_root(tmp_path/"elsewhere") is None`, but the real ancestor walk escapes tmp_path into /tmp and /, so the verdict depends on whether the environment carries a pyproject.toml up there (passes on the devbox, fails wherever TMPDIR sits inside a checkout). The marker check is now stubbed: the fixture's pyproject.toml (resolved, symlink-safe) is the only marker the probe can see, so the None branch is hermetic everywhere. Suite 917.
- Inbox stability guard driven by poll count (B68) — the partial-file-guard tests mutated fixtures inside a patched `time.sleep` callback (grow/unlink between the two polls), so the stability verdict was coupled to the sleep side effect. `stable_pdfs` now takes an explicit `polls` count (default 2 — behavior unchanged) and resolves `poll_s` from `_STABILITY_POLL_S` at call time, a patchable seam tests zero for speed. A shared `count_driven_size` helper (tests/helpers.py) scripts the `_size` sequence per poll (sticky after exhaustion, so a poll-count change cannot silently flip the verdict) — the stability verdict follows the count-driven sequence in every inbox test (2 in tests/test_inbox.py, 5 in tests/test_gui_widgets.py); no test patches `time.sleep` for inbox stability anymore. Suite 917.
- Power-sampler tests on a frozen clock (B67) — the linux/macos sampler tests used real `time.sleep` + `approx(abs=3.0)` windows (wall-clock flake under load) and the add-inactive test mutated the private `_t0`. A `FakeClock` + `FakeStopEvent` pair (wait() advances the clock and ends by a fixed poll budget) makes the sampling loop deterministic: every timing assertion is now exact (10.0 W = 500000 µJ / 0.05 s, 0.2 s windows, 6.0 s net after subtracting 4 s), the unsupported-platform result compares exactly, and the add-inactive test drives time through the public API. Suite 917.
- Trivial disjuncts pinned per branch (B66) — five tests let one disjunct pass trivially: the no-install guidance test (`"manual"` disjunct), the setup.sh missing-env test (first message never matched the stubbed output), the seconds-until-open test (`wait >= 0` structurally guaranteed), the pattern-review tier test (either tier accepted), and the epubcheck summary test (either phrase accepted). Each is now two unconditional assertions pinning both branches: guidance shape, both failure messages, None-exactly-inside-window via `in_window` with a positive wait outside, the exact medium tier (count 2; high needs 3), and both epubcheck summary surfaces. Suite 917.
- Setup-script rc assertions exact per stubbed host (B65) — the ensure-env/launch-gui tests used `rc in (0, 1)` windows and an `if rc == 1:` MISSING guard, so either outcome passed and the MISSING branch was conditional. A controlled HOME+PATH stub (`_stub_env`) makes the env probe deterministic: healthy host -> rc 0, missing host -> rc 1; the MISSING lines and the never-installed check are now asserted unconditionally. Suite 917.
- Book-quality queue-absence assertion runs unconditionally (B64) — the `if queue_path.exists():` guard skipped the assertion entirely when the queue was absent (the expected state), so the test ran zero assertions in that case. The queue is now read-or-emptied and the absence asserted unconditionally. Suite 917.
- Interrupt test pins the drain its docstring claims (B63) — `test_window_interrupt_breaks_loop_and_drains` asserted the loop broke but never checked the dispatched file was still drained. It now pins the drain effect: the dispatched file's EPUB is launched (`make_calls`) and its progress is flushed (`"done"`), matching the sibling drain test. Suite 917.
- Dry-run benchmark test asserts the effect, not a mocked call (B62) — the old test mocked `_append_benchmark_row` and asserted `rows == []`, which passes when the method is never called and misses writes through other paths. It now uses the redirected history path and asserts `not hist.exists()`, matching the no-benchmark-row-by-default test. Suite 917.
- Idle-window test pins the disabled convert button (B61) — the old disjunct (`text() == "▶ Convert"`) was always true, so the assertion never failed. The idle-state contract (`isEnabled() is False`) is now asserted alone. Suite 917.
- EPUB-rebuild per-file outcome pinned to the exact status (B60) — the assertion accepted any of four outcomes ("built"/"failed"/"skipped"/"pending"), so any outcome passed. The fake EPUB job reports rc=0, making the outcome deterministically "built"; the test now asserts it exactly. Suite 917.
- Restore-command default-platform test builds its expectation from a fixed platform list (B59) — the old test derived `expected` from `detect_platform()` itself, so the expectation restated the dispatch, and the `if expected:` guard passed unknown platforms with nothing asserted. The host is now pinned per fixed platform (macos/windows/linux) with an independent hint assertion. Suite 917.
- Power unit-rule test exercises the mW branch (B58) — the mW-scale card's realistic cap (180000) can never beat the µW cap (315000000) in the raw-int selection, so the `raw / 1e3` branch never ran and the docstring overstated the coverage. A synthetic higher cap (400000000) makes the mW card win; the test now asserts both conversions (71.0 via /1e6 and 25.0 via /1e3). Suite 917.
- Zero-assertion test pinned with caplog (B57) — `test_record_decision_swallows_errors` never asserted, so a silent swallow passed. The logging half is now pinned: `caplog.set_level(logging.WARNING, logger="pdfs_to_epub.pattern_review")` + the "Pattern decision append failed" record asserted (same pattern as the book-quality queue test). Suite 917.
- Dead conjunct dropped from the fusion check (B56) — `and n in t` was False for all 12 body/note pairs, so the `any(...)` was constant False and the assertion unfalsifiable. The disjunct alone is the real fusion check; the notes-after-body ordering pin stays as the structural assertion. Suite 917.
- Arg-blind auto_parallel fake records its arguments (B55) — the delegation test's fake ignored vram/cores/ram, so wrong hardware values passed undetected. The fake now records the call and the test asserts `calls == [(100, 8, 1000)]` — pinning what `parallel_default` hands to `auto_parallel`. No new tests; suite 917.
- Info-report tests assert probe values, not label/key presence (B53/B54, one shared pass — same file, same root cause) — the `--info` table and JSON tests asserted only labels/keys, so an all-None report passed and the real-machine probes cached into the session. An `info_probes` fixture patches every cached hardware probe (all 12 `@cache` functions + `detect_platform`) to known values and clears the caches before/after each test; the table test pins the rendered rows ("CPU: Test CPU 9000 (4 cores)", VRAM/GPU/NPU/MLX lines, backend lib) and the JSON test pins every field value. Suite 917 unchanged (tests strengthened in place); testing.md inventory synced.
- Silent return replaced with a visible skip (B52) — `test_find_conda_sh_returns_path_or_none` returned without asserting anything when no conda.sh was found, so the test reported a green pass while its body never ran. `pytest.skip("no conda.sh")` makes the unrun state visible. On machines with conda.sh the body runs unchanged (verified here: the path assertions execute). No new tests; full suite 917.
- QMessageBox.warning leak in the widget test (B51) — `test_empty_list_conversion_warns` assigned a plain lambda to the shared PySide6 class; the mutation persisted session-wide, so any later test saw the leaked lambda. `monkeypatch.setattr` now restores the real method after the test. 0 new tests (the restoration is the mechanism); widget suite green (22 tests), full suite 917.
- Shared test fakes gain opt-in failure modes (B48/B49/B50, one pass — same file, same root cause: success-only fakes) — `tests/helpers.py`: `fake_backend` accepts `available=False` (unavailable branch) and `run_error` (raising run, recorded before raising so calls stay assertable); `fake_ocr_writing_results` parameterises `rc`/`out` (a non-zero rc reaches the caller even with results.json written); `no_epubs`/`no_gui_epubs` accept `rc` (the failed-job branch of both front ends). Defaults keep the historical success behaviour — 0 existing-test edits. 5 new tests in tests/test_helper_failure_modes.py (one per previously-unreachable branch, with controls): unavailable warning via `backend_unavailable_warning`, raising run fails `run_single_pdf`, rc=1 fails `run_surya_single`, no_epubs rc=1 records a CLI EPUB failure (rc 1), no_gui_epubs rc=1 marks the worker's file failed after retry exhaustion. Suite 912 → 917; testing.md inventory synced.
- EPUB build path preserves real Markdown emphasis and repairs crossed inline tags (B47, legacy-emphasis lessons) — `epub.sanitize_markdown` gains legacy-emphasis detection: a body with ≥ `LEGACY_EMPHASIS_MIN_PAIRS` (3) balanced `*word*`/`**word**` pairs and no `<b|i>**…**` index entries (the ch213 guard wins over the count — conservative) keeps its asterisks/underscores raw, so pandoc's gfm reader parses emphasis natively (CommonMark flanking rules resolve the footnote/emphasis collisions a regex pre-pass mispairs); every other shape keeps the B46 escape-everything behaviour unchanged. Motivation: B46's "no generator emits markdown emphasis" premise holds only for surya output — calibre- and marker-era Markdown carry real emphasis (a 1913 calibre output: 23 emphasis + 81 bold pairs; other archived titles: 154–221 emphasis pairs each) that the blanket escape destroys (the emphasis-refresh lesson, 2026-12-29). Two further lessons: bare `<br>` normalises to `<br />` (XHTML void elements require the slash — epubcheck RSC-005/016; 973 occurrences corpus-wide in the emphasis refresh, mostly table cells; pandoc passes raw `<br>` through unchanged); crossed/unclosed `<em>`/`<strong>`/`<b>`/`<i>` are repaired by a whole-text stack walk after the per-line balancer — a crossing's closings are reordered (the buried opener's inner tag closes first), orphan closers dropped, unclosed openers closed in reverse order; content and code fences untouched. Validated empirically: the emphasis collision case renders `<em>`/`<strong>` with zero mid-text literal asterisks, epubcheck-clean; ONKYO (surya-era) unchanged on the escape path. 10 new tests in tests/test_epub.py + tests/test_epub_integration.py (suite 767 → 777); design.md markup-sanitisation paragraph synced. The Mac mini run picks the change up for subsequent EPUB builds (subprocesses re-import from the checkout at spawn; the OCR path is untouched).
- Removed an unused `type: ignore` in tests/test_quality_rules.py — CI's type-check step (`[mypy](https://mypy-lang.org/) .`, `warn_unused_ignores = true`) had been failing on every run since the harness tests landed (item 55): the join inference for `[_RaisingRule(), _FixedRule(f)]` satisfies `list[QualityRule]` without the ignore. Root cause of the misses: the local gate ran `mypy pdfs_to_epub/` only, while CI checks the whole tree (115 files). AGENTS.md updated — run the full-scope `mypy .` locally. No runtime change; 0 new tests (the type-check itself is the gate).
- OCR subprocess timeout now scales with the page count (B45) — `surya_worker.ocr_timeout_seconds`: `max(3600, 10 s/page)` replaces the fixed 1-hour cap. The fixed cap killed large dense scans: a 682-page dense scan exceeded 3600 s on the Mac mini's MLX backend (the same book completes in 2003 s on the CUDA laptop — dense scans hit the MLX backend harder than the fleet-average ratio suggests). The budget scales with the OCR workload: the fast-path page plan when decided, else the PDF's own page count (`_pdf_page_count`), degrading to the 1 h floor when unprobeable — the timeout never gates on a failed probe. Calibration: library mean 120 pages → floor unchanged; 682 pages → 6820 s; 1088 pages (library largest) → 10880 s. 3 new tests in tests/test_ocr_timeout.py; the shared OCR test fake records call kwargs; design.md timeout appendix + testing.md synced.
- Dense-scan EPUBs build clean under strict-epub (B46) — `epub.sanitize_markdown` repairs the four markup classes that failed [epubcheck](https://github.com/w3c/epubcheck) 5.4.0 on OCR Markdown (the library's densest book, 682 pp — baseline 258 findings). Fidelity only: the author's words never change. (1) `<math>` tags — LaTeX-only content converts to `$...$` (pandoc 3.15 gfm renders it as MathML — verified empirically); pure MathML gains its `xmlns`; mixed content unwraps with empty `<td>` dropped, so `<sup>`/`<td>` children no longer break the math element (RSC-005 + OPF-015 eliminated). (2) Lone literal `*` and `___` runs escape — pandoc opened emphasis on them and the span crossed raw `<i>`/`<sup>`/`<b>` tags, emitting crossed tags (RSC-016 FATAL) and failing every nav fragment into the unparsable chapters (RSC-012 cascade); no `**bold**` protection because no generator emits markdown emphasis (bold flows as `<b>` tags) and a protected pair inside a raw `<b>` parses as `<strong>` and still crosses (ch213's index markers); front matter is excluded — YAML values are taken raw, so escapes would show literally. (3) Malformed OCR `<img>` tags normalise per-tag — well-formed src-less become alt italics, src is kept, numeric/garbage attribute names repaired, nested-`<img>` alts cleaned; per-tag matching, not an end-of-line grab (the dense scan's tables carry many img tags per line — the grab left later tags raw, a regression found during verification). (4) Raw block/formatting tags unclosed at end of line are balanced — missing closes appended, orphan closes stripped (split-table continuation lines), code fences untouched (ch078's `<p>`-in-`<p>`). Verified: the dense scan's strict build 258 findings → 0 (no errors or warnings); 8 fidelity spot-checks pass (words, alt text, passages intact). 4 new tests in tests/test_epub.py (suite 761 → 765); design.md gains a markup-sanitisation paragraph. The Mac mini run picks the fix up at its end-of-run EPUB phase (subprocesses re-import from the checkout).
- Install instructions and tool hints no longer assume Ubuntu/Debian — the fleet's Linux machines run CachyOS (Arch-based). README fleet table OS row: distro-agnostic (conda + pandoc + llama.cpp), CachyOS/Arch fleet-verified; README §Installation: per-platform commands (`pacman` / `apt` / `brew`) for pandoc + epubcheck; `setup.sh` install hint is distro-aware (pacman present → Arch hint); cli health-check hint and `verify.PLATFORM_RESTORE` linux hint list pacman alongside apt/brew; troubleshooting.md pandoc hint covers all three. New canonical **Fleet install matrix** in docs/conda-env-setup.md — per-machine install commands with verified versions (Mac mini, M1 Pro machine, CUDA laptop, dev box; checked 2026-12-29), flagging the CUDA-laptop pandoc drift (pacman 3.11 vs lock 3.15 — update before it joins a run) and the linuxbrew non-PATH location on both Linux machines. user-guide.md health-output example synced to the new cli hint. New test pins the setup.sh pacman-hint branch (hermetic via stub); the test_verify linux-hint pin is unchanged (substring preserved).

## v3.10.2 — tagged v3.10.2 (main) (2026-12-29)

### Changed
- docs: roadmap triage pass completed 2026-12-29 — items 44–53 each carry a Decision line (44+B44: implement now, same pass; 45: implement now; 46–53: record approach, implement in order); implementation-order note and Last-reviewed updated; the file is actionable.
- docs: roadmap items 44–53 added from the 2026-12-29 conversion-quality audit (20 random books, 101-file artifact scan) + community research — invisible-text provenance check (44), text-layer quality score (45), agreement cross-check (46), book-level OCRQA score + reprocessing gate (47), quality-gated MLX LM post-correction (48), hardened text-path boilerplate removal (49), gap-based word reconstruction (50), column/margin reading order (51), line joining + hyphen repair (52), adaptive binarisation + noise-line drop (53); decisions pending per item.
- BUGS.md: B44 filed — born-digital image-coverage probe under-reports on [OCRmyPDF](https://ocrmypdf.readthedocs.io) scans (0.0 coverage on 227/228 pages of a real scan), so the fast-path gate trusts a letter-spaced machine text layer instead of demoting to OCR.
- README: new "Why you will enjoy using it" bullet — the measured M6 Mac mini MLX performance as a USP (0.87 s/page on real books, ~week/~2–3 kWh for a 5,465-book library; summary + link, canonical home stays benchmarking.md §15).
- benchmarking.md §15: results table now anchored on the measured Mac mini MLX row (≈6.7 days / ≈2.1 kWh from the live job); all other machine rows marked `*` as scaled estimates (measured anchor × §13 same-content ratios for time, §13 pages/kWh × ~119k OCR pages for energy), plus a fast-path caveat — the born-digital fast path does not scale with GPU speed, so the GPU machines' times may sit toward the upper end.
- benchmarking.md §15: real-world validation note from the live overnight job — the first 38 files (7,244 pages, v3.10.1 accuracy-first flags) measured 0.87 s/page overall → ≈6.7 days / ≈2.1 kWh time-based check, confirming the Mac mini MLX estimate (4–9 days / 2.7 kWh). New lesson: extrapolate by pages, not files (a heavy-biased early sample over-projects by ~2×).
- docs: new `docs/editor.md` — a guide/prompt for the book-editor role an agent can assume on converted output: scope (the mechanical/structural layer — layout, reading order, formatting, OCR artifacts; NOT the author's prose, for now), editorial principles, a 12-class artifact taxonomy table (each with example, detection heuristic, resolution, and its pipeline owner — roadmap 34/35/44/45/46/47/48/49/50/51/52 + B44), layout/reading-order checks, a per-stage editorial checklist, quality signals (OCRQA word-form ratio, agreement cross-check, confidence-as-triage, gated LM correction), and rules of thumb. Linked from README §Guides. Codifies the 2026-12-29 conversion-quality audit + community research.
- docs: recorded the maintainer's 2026-12-29 triage decisions — (a) editor light-editing scoped to **fidelity restoration only** (recover the author's words from OCR damage — typos, broken/merged words, letter-spacing, duplicates; no grammar/rephrasing/style improvement; editor.md scope + principle 2 updated, Decision line added); (b) roadmap **item 50 pulled forward** to the head of the implementation order (gap-based word reconstruction fixes the worst readability artefacts directly); (c) the **accuracy bar set to a readability standard** — output must read like the original, judged per book; the word-form/agreement metrics are diagnostic inputs feeding that judgement, not the bar (editor.md quality-signals note).

### Fixed
- **B44** (roadmap item 44) — the born-digital fast path trusted invisible-text OCR overlays: `textlayer.probe_pages` now records a per-page `text_invisible` flag (a sampled majority of the page's text objects render in PDF render mode 3, the invisible-text signature of an OCR layer stamped over a scan — read via `FPDFTextObj_GetTextRenderMode`), and `textlayer.classify_page` demotes such pages to OCR regardless of character count or image coverage. B44's image-coverage probe was investigated and found correct for the observed scans — the calibration scan's body pages carry an empty form and no raster image, so its 0.0 coverage is accurate; the defect was the trusted invisible overlay, now demoted. Note: the visible-but-letter-spaced OCR text on such body pages is a quality concern addressed by roadmap items 45/50, not by this provenance gate. Pinned by 3 new tests in `tests/test_born_digital.py`; design.md §Born-digital fast path updated.

## v3.10.1 — tagged v3.10.1 (main) (2026-12-29)

### Fixed
- **B43** — subprocess output carrying book content now decodes with `encoding="utf-8", errors="replace"` instead of the strict locale decode: one invalid byte (observed: `0x89` from tesseract on 22 real-book pages overnight) raised `UnicodeDecodeError` and silently dropped the page's consensus check. Hardened at all five book-content call sites — `consensus.py` (tesseract, the confirmed defect, pinned by `tests/test_consensus.py::test_tesseract_transcribe_replaces_invalid_bytes`), `epub.py` ([pandoc](https://pandoc.org) + [epubcheck](https://github.com/w3c/epubcheck)), `epub_jobs.py` (completion hook), `calibre.py` (calibredb). Best-effort gates degrade to replacement chars, never exceptions.
- **B42** — the CLI pipeline now routes `MetadataStage` through `inject_metadata_for`, the shared metadata path the GUI already used: v3.10.0's Calibre `metadata.opf` merge never fired on the CLI path (the stage called `extract_pdf_meta` + `inject_metadata` directly, and `front_matter_for`'s re-check looks beside the Markdown — the output folder on explicit-output runs — not the source PDF). Explicit-output Calibre conversions now get the curated title/author/date; a failed extract/inject is recorded (`ctx.metadata_error`) and the conversion continues with empty metadata. Pinned by `tests/test_stage_chain.py::test_metadata_stage_merges_calibre_opf`; `write_opf` promoted to `tests/helpers.py` (shared by both test files). The new test also caught a second gap: `front_matter_for`'s date chain ignored an already-merged `date` (the OPF date was dropped whenever the Markdown sits in a different folder than the source PDF) — the chain now honours OPF date → merged date → CreationDate/ModDate → today.

## v3.10.0 — tagged v3.10.0 (main) (2026-12-29)

### Added
- Calibre `metadata.opf` metadata source: in a Calibre library, the curated
  `metadata.opf` beside a source PDF now outranks the PDF's embedded Info
  dict for the EPUB front matter — `dc:title` → title, `dc:creator` (joined;
  `dc:contributor`'s calibre backer excluded) → author, curated `dc:date` →
  date (ahead of CreationDate/today). Fixes stem-mangled titles and missing
  authors on scanned books, and replaces "today" with the real publication
  date where Calibre knows it. Stdlib XML parsing — no new dependency;
  best-effort: absent/unparseable OPF or non-Calibre folders behave exactly
  as before. Merged in `inject_metadata_for` (pipeline path) and
  `front_matter_for` (standalone path); design.md §Metadata injection
  updated; pinned by tests/test_metadata.py. MINOR bump — new user-visible
  behaviour.

## v3.9.1 — tagged v3.9.1 (main) (2026-12-29)

### Fixed
- MLX opt-in without `SURYA_MLX_MODEL` now warns up front instead of failing
  per-file with raw surya tracebacks (B41): `_mlx_not_active_warning` returned
  None as soon as `SURYA_INFERENCE_BACKEND=mlx` was set, never checking the
  model half of the opt-in — a half-complete opt-in proceeded silently and
  every file died on `SpawnError: SURYA_MLX_MODEL is not set` (found during
  the 2026-12-29 library-calibration MLX run on the Mac mini). The warning now
  fires when backend=mlx is set but `SURYA_MLX_MODEL` is unset, naming the
  missing half and pointing at the full docs/surya.md §7 recipe (model +
  isolated `HF_HUB_CACHE`). Warn, never block — consistent with the existing
  warning family. troubleshooting.md gains the symptom entry; tests pin both
  branches (complete opt-in silent, incomplete opt-in warns).

### Docs
- benchmarking.md §15 — real-world example: estimating a large library
  (2026-12-29). Calibrated on 8 real Calibre files through the default hybrid
  path (483 pages measured: 18.2% OCR-demoted; one garbage-text-layer file
  took 86% of the run's time) plus a `--force-ocr` backend calibration (MLX
  1.53× faster, 23% less energy than llama.cpp on real books), scaled to a
  5,465-file / ≈660k-page library with §13 same-content fleet ratios.
  Per-machine time + energy table (Mac mini MLX ≈2.7 kWh vs the AMD host ≈95–100 kWh
  for the same job) and the lessons: content beats hardware (5.4× on books
  vs archive scans), demotion tails dominate, energy decides the machine.
  user-guide.md §Benchmark gains the pointer.

## v3.9.0 — tagged v3.9.0 (main) (2026-12-29)

### Added
- Power/energy tracking for benchmark runs (roadmap 43): new
  `pdfs_to_epub/power.py` `PowerSampler` — platform-dispatched CPU+GPU package
  power (Linux: RAPL energy-counter deltas + nvidia-smi/amdgpu-hwmon reads, no
  sudo; macOS: per-second `sudo -n powermetrics` calls that never prompt —
  rows record `source: "unavailable"` without the scoped sudoers entry in
  docs/setup-macos.md). `--benchmark` rows (CLI + GUI) gain a `power` section
  (cpu_w/gpu_w/total_w/seconds/energy_wh/pages_per_kwh; window sleeps
  subtracted so the figure is conversion cost only); the run summary prints an
  energy line; `--bench-report` gains an energy line. benchmarking.md §13
  documents the methodology, the realistic archive workload (*Science and
  Invention* 1920-08, 25-page spread — obtain per
  docs/conda-env-setup.md §Troubleshooting via `ia`/`curl`) and the Economy 7
  cost note; §14 records the then-vs-now comparison (the original
  marker_single script 796.5 s vs v3.8.0 37.0 s on a 4-page archive slice —
  ~21.5×, with a reproduction procedure); user-guide.md §Window gains the
  tariff-scheduling note. 20 new tests (650 total).

### Docs
- Docs refactor (2026-12-29): docs/ organisation pass — design.md's
  re-implementation guide split out to docs/reimplementation.md (the guarded
  settings key list stays in design.md per the canonical-home rule);
  environment-locking.md + dependency-updates.md merged into
  docs/maintenance.md (two sections, heading anchors preserved); appimage.md
  folded into the roadmap item-22 landed record (file removed — this CHANGELOG
  carries the full findings); README §Guides indexes the previously-unindexed
  docs (reimplementation, git-workflow, releases, surya, maintenance) and the
  project-structure line is synced. Inbound links updated across README,
  AGENTS.md, testing.md, user-guide.md, verify-fleet.sh, check-latest-deps.py
  and its test.
- benchmarks/history.jsonl: recorded the 2026-12-28 evening fleet timing
  rows — 11 rows recovered from the machines' working copies (M1 Pro machine /
  Mac mini re-verification 20:50–20:56; the M1 machine's fleet rejoin
  22:56–23:01 — its first
  canonical-history rows, showing the §7 cold 149.6 s vs warm 123.3 s
  pattern); sorted by timestamp, every row verified. The 25-page energy
  runs used explicit `--benchmark` paths and are recorded in
  benchmarking.md §13.
- docs/history.md added — an informal narrative history of the project
  from the first commit to the present: the day-zero sprint (v0.1.0–v1.0.2,
  all on 2026-12-22), the marker era (v1.x), the v2.0.0 engine switch with
  the measured ~21.5× then-vs-now figure, the failed backend experiments
  (easyocr/unlimited_ocr, removed pre-v3.0.0), the fleet era (v3.x), the
  changelog retrospective, and the present (energy tracking). Written
  against git history and the recovered pre-release CHANGES.md, in a
  deliberately loose voice — metaphors, exaggeration, and a light dusting of
  Cockney rhyming slang (glossed on first use); README §Guides indexes it.
- CHANGELOG retrospective (2026-12-29): every release entry cross-checked against
  the tagged commits and corrected/expanded. v1.x and v2.x entries rewritten in
  grouped Added/Changed/Fixed/Docs form, with corrections: the v1.4.0–v1.6.0
  entries carried anachronistic surya names (the tagged trees are marker-era —
  `markerpdf` env, `marker.py`/`MarkerBackend`, default backend `marker` —
  throughout, until v2.0.0); the v1.0.0 entry's launch-gui env corrected to
  `markerpdf`; v2.2.2's entry had absorbed six post-tag commits (Docker,
  parallel OCR, `--watch`, epub-conformance, coverage floor, pytest-qt) that now
  sit under v3.0.0 where they actually landed; v2.2.1's gui-smoke CI claim
  removed (it entered CI in the v3.0.0 era). v1.1.0's missing section added
  (25 commits). The pre-release stable-branch era (v0.1.0–v1.0.2) recovered from
  the first commit's CHANGES.md and appended — its commit SHAs are unrecoverable
  (squashed into main). v3.x coverage gaps filled (18 substantive): the v3.0.0
  easyocr/unlimited_ocr removal (BREAKING) + review-pass fixes + mypy-gate wiring,
  the v3.1.0 macOS-setup/conda-resolution cluster + `--info` GPU table +
  run-summary table + canonical env rename, the v3.2.0 hardware-derived DPI/
  parallel tiers, and the decision/re-verification records for v3.3.0/v3.4.0/
  v3.7.0/v3.8.0.
- Workflow lessons recorded (2026-12-28 session): releases.md §Post-release
  convention gains the README comparison-matrix cell bump as a named step;
  §Release-readiness bug sweep gains the "fresh review of the code itself"
  clause (landing-time reviews and a green suite don't substitute for it);
  benchmarking.md §7 checklist gains the rejoin warm-up rule (the M1 machine's cold
  145.9 s vs warm 119.4 s); testing.md — fleet-list coupling rule
  (§Remote machine verification) + verified-results snapshot semantics.
- README comparison section gains a performance-history note: the v2.0.0
  marker_single → native Surya 2.5 switch measured ~21.5× faster (796.5 s →
  37.0 s, same machine/input, 4-page archive-scan slice) — a one-line summary
  pointing at benchmarking.md §14 (the canonical measurement + reproduction
  procedure + quality note).

## v3.8.0 — tagged v3.8.0 (main) (2026-12-28)

### Added
- GUI dry-run surface (roadmap 42): a transient "Dry run" checkbox next to
  Convert runs the queued files as a plan-only pass — the log shows what
  would happen per file, mirroring the GUI's own three resume branches
  (already-done → `would skip`; md-present-EPUB-missing → `would rebuild
  EPUB only`; otherwise the OCR → metadata → EPUB plan). Nothing is
  converted: no progress-status writes from the run (the resume-start
  prune matches CLI parity), no EPUB jobs, no benchmark row (CLI `--dry-run`
  parity), no completion hook. Transient state — not a settings.yml key (a
  per-run action like rsync `-n`). `_on_finished` labels "would convert /
  would skip". 5 new tests (4 worker dry-run tests + a widget test; the
  docs-sync help-terms pin extended). Docs synced: user-guide §Desktop GUI,
  design.md §GUI-specific design (architecture line + dry-run paragraph +
  entry sequence), README GUI walkthrough, GUI help text.

### Docs
- verify-fleet.sh: the M1 machine joins the fleet sweep (the machine rejoined the fleet
  2026-12-28 after a power-cycle; its test venv exists per CONTRIBUTING's
  documented command) — the FLEET list + testing.md §Remote machine
  verification updated.
- The M1 Air re-verification (2026-12-28): the machine rejoined the fleet after a
  power-cycle. testing.md — verified-results table gains the M1 row (630 tests
  at `690a7c0`: 28.6 s [pytest](https://docs.pytest.org/), 3.5 s e2e conversion; every row refreshed to the
  current suite), the hardware-profile macOS cell corrected 27.2.1 → 27.3.1
  (verified against `sw_vers`), the offline note replaced. benchmarking.md §11 —
  M1 rows added (default 0.1 s/file fast path; `--force-ocr` 119.4 s warm —
  3.2× the M1 Pro, thermally and memory-bound on the fanless 16 GB Air; cold
  first run 145.9 s, ~26 s warmup penalty, the warm run recorded per §12's
  warm rule) + the intro (the M1 rows live in its local history record) and the
  GPU-fingerprint / version-stamp notes updated (the M1 rows report `Apple M1`
  via item 32's probe + `v3.7.0-2-g690a7c0`). The stale machine-record
  commit (`2b6c5b2`, environment.lock only) was reset to origin/main on the M1 machine —
  the committed lock stays canonical (environment-locking.md §Machine records).
- docs/roadmap.md Section A: project-license decision recorded — keep MIT. The maintainer's other projects are GPLv3, so the switch question was raised and answered 2026-12-28: no technical pressure either way — every linked dependency is permissive (PyYAML/pypdfium2/watchdog MIT, [PySide6](https://www.riverbankcomputing.com/software/pyside/) LGPLv3 dynamic linking), and the GPL tools (pandoc GPL-2+, Calibre GPL-3) are invoked as subprocesses only (mere aggregation, not linking); the maintainer is the sole copyright holder, so any future relicense is unilateral and applies from the next release forward (published PyPI versions keep their published licenses). Decision (2026-12-28): keep MIT (no action by design) — maximum permissiveness, the PyPI norm, already documented; a GPLv3-or-later switch stays a clean one-commit option.
- README comparison matrix: maturity cell v3.4.0 → v3.7.0 — the matrix restates the released version; it drifted after the v3.5.0/v3.6.0/v3.7.0 releases without an update. Post-release doc-audit finding (release-readiness pass of the next cycle) — fixed directly per the doc-drift rule.

## v3.7.0 — tagged v3.7.0 (main) (2026-12-28)

### Added
- Post-conversion completion hook (roadmap 41): an opt-in user script
  (`--on-complete` CLI flag / `on_complete` settings key / GUI "On-complete
  script" field) fires after each EPUB build completes, receiving the
  EPUB/Markdown/source paths as pass-through arguments (argv-list, no shell,
  300 s timeout, warn-only on failure — never blocks the run). Shared runner
  `epub_jobs.run_completion_hook()`, called by both front ends at their final
  EPUB-resolution point (initial builds and successful retries alike; failures
  never fire). 13 new tests (tests/test_on_complete.py + a settings-dialog
  widget test); docs synced: README flag table + bridge list + GUI settings
  list, settings.md schema + bridge, design.md key list, user-guide example
  (TTS), GUI help text + docs-sync pin.
- Stale-pin nudge (report-only): `cli._stale_parallel_warning` +
  `settings.explicit_parallel()` — when settings.yml pins `parallel` at most half
  the hardware-suggested value, a NOTE names both values and the fix (explicit
  overrides win over auto-detection and can go stale after a hardware change; a
  CLI `--parallel` or `SURYA_INFERENCE_PARALLEL` override on the same run
  silences it). Warn-only, never blocks — mirrors the accelerator warnings.
  8 new tests (tests/test_settings_warning.py). Docs: design.md warning state,
  troubleshooting.md performance entry.

### Docs
- CLI examples reference (user-guide §CLI examples — learn by running): every
  CLI option group with a real command and its **real captured output** (a fleet
  CUDA laptop, RTX 5060 Ti): the first-run flow (dry-run → convert), the `--json`
  shape (`summary`/`per_pdf`/`failures`), `--version`/`--info`/`--list-backends`/
  `--check`/`--setup`, the control/quality/EPUB tables (verified behaviour
  strings from the code), `--watch` TUI + `--inbox` drain, `--benchmark`/
  `--bench-report`, and the environment tools (`--settings`/`--snapshot`/
  `--verify`/`--lock`/`--cleanup`). Exit-code contract documented (0/1/2 +
  `--setup` semantics) — verified against `cli.py`, not other docs (B24).
- Roadmap item 41 added (post-conversion completion hook, 7/10) with its
  Decision line: per-file `--on-complete` user script fires on EPUB-build
  completion, receiving EPUB/Markdown/source paths as pass-through arguments
  (argv-list, no shell, explicit timeout, warn-only); full settings surface
  (settings.yml `on_complete` + CLI flag + GUI field). Sole open item;
  implementation-order note updated.
- End-user help hub: new docs/troubleshooting.md — symptom-driven troubleshooting
  (installation, conversion & OCR, runs/resume, EPUB & output, performance) plus a
  short FAQ, gathered from docs/user-guide.md §Troubleshooting (FAQ). The
  user-guide section shrinks to a pointer + the four most common fixes; setup/
  dev deep dives stay in conda-env-setup.md / setup-macos.md and are linked, not
  duplicated (canonical-home rule). README §Guides indexes the new doc; the
  design.md accelerator-state pointer is updated to the new home.
- docs/testing.md verified-results table refreshed — 625 tests re-verified on the fleet (pre-v3.7.0 release-readiness pass): every machine pulled to `64e1c53`, full suite + one e2e ONKYO conversion re-measured — AMD host 20.7 s / CUDA laptop 22.0 s / M1 Pro machine 26.2 s / Mac mini 21.0 s, 625 passed everywhere, 1 EPUB each (2.2–3.0 s). Suite state 598 → 625 (the suite grew with the completion-hook tests — item 41). The M1 machine still unreachable (note kept).
- docs/roadmap.md Section A: settings.yml auto-load decision recorded — opt-in-by-default rejected. The CLI auto-loads `~/.config/pdfs-to-epub/settings.yml` when present (the shared GUI↔CLI settings contract); hardware-derived keys are stripped on save so they track the machine and cannot go stale; stale explicit pins get the report-only nudge (`cli._stale_parallel_warning`). Opt-in would break the GUI↔CLI contract and add cron/inbox friction. Decision (2026-12-28): no action (by design) — status quo, rely on auto + the nudge.

## v3.6.0 — tagged v3.6.0 (main) (2026-12-28)

### Changed
- Docs-sync guard: the settings.md + user-guide.md CLI-only flag lists are now exhaustive and pinned to `gui_bridge.CLI_ONLY_FLAGS` exactly (`test_cli_only_flags_lists_match_bridge`) — adding a CLI-only flag without updating both docs fails the suite instead of waiting for a later audit (the lists' dest-vs-flag underscore/dash mismatch was caught by the pin on first run). 586 tests total.
- Test infrastructure: `fake_backend` records each call as a dict keyed by argument name (`.calls[0]["force_ocr"]`) instead of a positional tuple — the tuple shape forced index-assertion updates on every backend-kwarg addition (consensus, layout; three test files), dict recording removes the drift class. Assertions updated in test_born_digital.py, test_consensus.py, test_ocr_backend.py.
- Roadmap 35 evaluation (evaluation-first, Docling-first — outcome **gate passed**; the item becomes an integration task, tag re-estimated 7/10 → 5/10, cycle now starts at Implement). Measured on the AMD host (CPU) and the CUDA laptop (RTX 5060 Ti, torch 2.16.0+cu132, CUDA verified): (a) boilerplate stripping demonstrated on a purpose-built fully-OCR'd book — tesseract searchable-PDF of the 23-page EcoFlow manual (recipe: `pdftoppm -png -r 200 <book> page` → `tesseract "$f" "${f%.png}" pdf` per page → `qpdf --empty --pages page-*.pdf -- book-ocr.pdf`); the book closes the fully-OCR'd-corpus gap item 34 recorded and classifies all-OCR under the fast-path probe (image coverage 1.0, text layer present); [Docling](https://github.com/docling-project/docling)'s output carried 0 page-number lines, 0 repeated short lines, and the repeated nav header was removed. (b) Heading/table fidelity on the manuals/datasheets: section headers on every sample (A-9050 172, EcoFlow 71, ONKYO 12, SN10HR1B 3), tables incl. TOC-as-table, lists/footnotes/captions labelled — more structure than the item-34 baseline; integration caveats recorded (markdown export flattens to H2 — use item labels + bboxes; `picture` items on full-page-image scans — filter). (c) Weight: 6.5 GB standard install (torch 1.2 G + CUDA libs 3.2 G + transformers + [rapidocr](https://github.com/RapidAI/RapidOCR) + docling-parse + ~90 packages), ~2 GB CPU-only torch, +506 MB one-time model cache; no torch anywhere in the fleet → wholly additive; optional-extra pattern (item 34's `structure` extra precedent). GPU steady-state 0.5–2.4 s/document vs 2–17 s CPU, identical quality.
- CLI conversion-loop orchestrator (roadmap 27): the `cli.main()` conversion loop (the `_dispatch`/`_handle` closures over large captured state, ~220 lines) extracted into `pdfs_to_epub/run_state.py` — `RunConfig` (immutable run configuration), `RunState` (mutable counters/collectors + the `dispatch`/`handle` steps), `run_conversion()` (main loop + drain). Behaviour-preserving: same jobs semaphore, window wait with the live window count, resume checks, and always-drain-on-interrupt; `cli.main()` passes the real callables (`process_pdf` / `_make_epub_bg` / `_wait_for_window` / the `_stop_requested` probe) and reads the results back off the state object (downstream EPUB wait/summary stages unchanged). The extraction is the loop's test seam: `run_conversion` takes its external dependencies as injected callables, so tests drive the loop hermetically without monkeypatching — 8 new tests (test_run_state.py: converted/failed/dry-run/early-EPUB-rebuild/done-skip/window-interrupt/drain/empty) pin the behaviour; the unchanged test_cli_integration.py pins the same behaviour end-to-end through `main()` (531 tests total). cli.py shrinks ~190 lines; orphaned imports removed (threading, EpubJobTracker, progress helpers). Docs synced: docs/design.md §CLI-specific design (run_state paragraph), docs/testing.md (layout-table row).
- Coverage-floor ratchet (roadmap 31): the CI floor moves 60 → 75 in both workflows (ci.yml + release.yml). Measured CI hermetic coverage on the matrix legs (2026-12-28): 75.82% (3.15), 75.87% (3.12), 75.87% (3.10) — the 2026-12-28 audit's sample-independent tests closed the old CI-vs-local gap the 60 floor guarded against (the stale "61.6% / local ~67%" comment in ci.yml is replaced). Floor = measured-minus-margin (0.82 points ≈ 32 statements of headroom on the tightest leg); re-measure and ratchet up whenever the suite gains covered code. Docs synced: docs/testing.md (run command + snapshot note), AGENTS.md §Tests.

### Fixed
- B40: layout pass dropped every skipped image block — a regression the B37 fix introduced (hoisting the skipped/error guard above the image branch diverged from the base path, which handles image blocks first: error check inside the image branch, skipped guard applying only to non-image blocks). surya marks image blocks "skipped" by design (skipped as OCR targets, not dropped — 127 skipped image blocks across the four corpus samples, zero skipped non-image blocks), so `--layout` silently lost every picture from the Markdown. Found reviewing the new tests themselves: the B37 pin used a Text block, so it could not see the image divergence. Reproduced by a discriminating test (skipped image + normal image — the regression dropped the skipped block AND shifted the normal block's index). Fixed by restoring the base ordering in `render_page`: image branch first (base rules verbatim), then the skipped/error guard for non-image blocks, then the role branches (B36 guarantees images never take roles; the B37 pin stays valid). Verified: the CUDA laptop's e2e re-run on the fix embeds the images under `--layout`. 1 new pin in tests/test_layout.py (587 tests total).
- B36–B39: layout-pass review fixes (found in the post-landing bug review of item 35's code, all reproduced by test before fixing) — **B36**: `refine_roles` promoted image blocks (a Picture inside a Docling footnote region took the role), skipping `render_page`'s `img_idx` increment while the `images` map still held its key — every later image on the page embedded the wrong crop; `refine_roles` now skips image-label blocks (images keep their base rendering). **B37**: the role branch ran before the skipped/error guard, so a role could resurrect an excluded block; the guard now precedes the role branches (base parity regardless of role). **B38**: footnotes were numbered per page (`[^fn1]` on every page), but pages join into one document before pandoc — duplicate names resolve to one definition and a reference shows the wrong page's text; names are now page-prefixed (`[^p<PAGE>fn<N>]`). **B39**: `annotate_pages`' cache-hit path returned the cached page set unfiltered — a `--pages` subset query over unchanged content got pages outside its set; the loaded cache is now filtered to the requested pages (contract: {page: items} for the requested set). Also fixed doc drift found in the same audit: design.md §Output layout showed the stale block-image example `_page_0_Picture_3.jpeg` — the current naming is `images/p<page>_<order>.png` (verified against `_render_block_image` + a live CUDA-laptop conversion). 4 new pinning tests in tests/test_layout.py (image-label skip, skipped-block parity, cross-page footnote uniqueness, cache subset filtering).
- B35: [watchdog](https://pypi.org/project/watchdog/) pin downgraded 7.1.1 → 6.0.0 — item 38 pinned `watchdog==7.1.1` per the recorded "watchdog 7.x" decision, but 7.x requires Python ≥3.11 while the declared minimum is 3.10 (item 28's matrix leg); the py3.10 CI leg went red at pip-audit's strict nested install (run 52380756645). Fixed by pinning `watchdog==6.0.0` (requires-python ≥3.9 — the newest release installable on the whole matrix; the 6.x Observer/PatternMatchingEventHandler API is identical for the inbox use) and relaxing pyproject to `watchdog>=6.0`; the "7.x" decision is superseded (same dependency-compatibility check pattern as item 28's 3.10-leg precondition). Lock regenerated (watchdog-only diff, no pin drift); verified: full-suite hash-mode resolution at py3.10 (`pip download --require-hashes --python-version 3.10` — all 10 packages incl. watchdog 6.0.0), pip-audit clean, 516 tests green on the 6.0.0 install, mypy/ruff/bash -n green.
- B34: requirements-lock.txt omitted the marker-gated `tomli` — PySide6 6.12.1 declares `tomli>=2.0.1; python_version < "3.11"`; the lock compiles on Python 3.14 (marker false), so tomli was absent and strict pip (`--require-hashes` mode) rejected the unpinned transitive dep — `pip install -r requirements-lock.txt` failed on Python 3.10. Surfaced by the first CI matrix run (roadmap 28): the 3.10 leg red at pip-audit (3.12/3.15 legs + epub-conformance green — the marker is false there). Fixed by pinning `tomli==2.5.0` unconditionally in requirements.in (a marker-gated pin would be excluded by pip-compile's marker evaluation on 3.14) and regenerating the lock with the same pip-compile flags — purely additive diff, no pin drift. Verified: strict-pip install on a fresh 3.10 venv (tomli 2.5.0 installed), pip-audit clean, full suite green; `test_real_repo_files_parse` pin-set updated for the new package.

### Added
- MLX "not active" report-only warning: `cli._mlx_not_active_warning` nudges when Apple Silicon has MLX installed but it is not opted in (`SURYA_INFERENCE_BACKEND` != mlx) and the GPU is enabled — the GPU-enabled path the GPU-not-enabled warning does not cover (the disabled case stays owned by `_gpu_not_enabled_warning`). Warn-only, never blocks; mirrors the accelerator-reporting stance (report, don't switch the backend default). Motivated by the fleet sweep — MLX measured ~2.4–3× faster on the M6 16 GB Mac, parity on the M1 Pro 32 GB (docs/surya.md §7). The run path now computes the detection report once and feeds both warnings. 6 new tests (tests/test_gpu_warning.py — warn-when-not-opted-in; silent when opted-in / MLX absent / GPU disabled / non-macOS; main() stderr integration). Docs synced: docs/design.md §Accelerator state, docs/user-guide.md §Troubleshooting.
- Accelerator state reporting + GPU-warning extension (NPU/MLX): `hardware.py` gains cached best-effort `detect_npu()` (Linux: ACPI device ids for known NPUs — AMD XDNA "Ryzen AI" = `AMDI0050` — then `/dev/accelN` accel-subsystem char devices; macOS: the Apple Neural Engine has no cheap userspace probe → None) and `detect_mlx()` (`mlx_vlm` import check — surya's experimental MLX backend, opt-in via `SURYA_INFERENCE_BACKEND=mlx` + `SURYA_MLX_MODEL`, docs/surya.md §7; roadmap 36: no action). Both feed `detect_hardware()`, the benchmark `hw` fingerprint (`benchlog.fingerprint()`), and the `--info` table (new NPU/MLX lines). `_gpu_not_enabled_warning` now appends NPU/MLX state so the "CPU will be used for inference" claim covers every accelerator path — an installed MLX stack is a real GPU path on Apple Silicon even when the ggml backend lib is missing. The warning was previously undocumented: docs/user-guide.md §Troubleshooting gains the FAQ entry; README `--info` descriptions (×2), docs/design.md §Hardware auto-detection, and the docs/benchmarking.md §4 `hw`-field table updated. Report-only — the inference path and the auto-detection defaults are unchanged. 11 new tests (598 total).
- Layout-aware mode for scans (roadmap 35, opt-in `--layout`): new `pdfs_to_epub/layout.py` — the structure pass over OCR'd pages, the "OCR is ground truth, the model is structure" split. The item-35 evaluation (gate passed) found surya's own OCR output already carries the structure — block labels (PageHeader/PageFooter/SectionHeader/TableOfContents/ListGroup/Table/Caption) plus heading levels inside the block HTML (`<h1>`–`<h5>`, measured richer than Docling's flat H2 export) — so the surya-structure core is the primary source and needs zero new dependencies: page-header/footer + page-number boilerplate stripped (accuracy-outranks-speed), heading levels kept, ListGroup blocks rendered as Markdown list items (the base path's run-on `<ol>` text becomes per-item lines), tables/TOC/equations pass through for pandoc, image blocks follow the base embed rules. Optional **Docling refinement layer** behind the new `layout` extra (Docling MIT — the item-34 `structure`-extra pattern; absent from the lock and the contributor install line): Docling's standard PDF pipeline runs structure-only (`do_ocr=False` — surya is the text source of truth); its prov bboxes (PDF points, bottom-left origin) map onto surya's image-pixel bboxes (top-left origin at the OCR dpi) via `pts = px * 72/dpi` + y-flip, and a block takes a footnote/code/formula role when its centre lands inside a region (robust against OCR bbox jitter; the rest surya already labels). Predictions cache in the output directory (`.layout.json`, keyed by size+sha256 fingerprint — the item-38 identity pattern; atomic write) so a cached hit skips Docling entirely. Wiring mirrors item 37: `--layout` → RunConfig → process_pdf → StageContext/OcrStage → OCRBackend protocol → SuryaBackend → run_surya_single (layout kwarg throughout); best-effort everywhere (absent Docling, failed conversion, or failed annotation degrades to the surya-structure core, which never fails); the default path is untouched (no `layout` key without the flag); gui_bridge warns-and-ignores like the other CLI-only flags; GUI toggle deferred (like consensus). The pass records what it did in `quality.json` under `layout` (annotations flag, page count, per-category counters). Acceptance measured on the AMD-host corpus (saved surya results, all four samples): A-9050 strips exactly its 36 PageHeader/PageFooter blocks (5+31), keeps all 215 SectionHeader heading levels, renders all 74 ListGroups and 6 tables; EcoFlow/ONKYO/SN10HR1B likewise — no text loss (word deltas are tag-stripping + list line-splitting, not dropped content). 20 new tests (tests/test_layout.py — boilerplate/heading/list/table/caption/image rendering, role refinement via coordinate conversion, annotation cache + fingerprint invalidation, run_surya_single integration with quality.json `layout` record + flag-off base path unchanged, CLI + GUI-bridge wiring; hermetic via the injected `layout_fn` seam — Docling never required). Docs synced: README.md (usage table + `layout` extra note), docs/design.md §Per-PDF processing (layout paragraph), docs/settings.md + docs/user-guide.md (CLI-only flag lists), docs/testing.md (layout row). Roadmap: item 35 ticked + removed — section B now carries no open items.
- Born-digital structure extraction (roadmap 34): new `pdfs_to_epub/structure.py` — the item-18 fast path now contributes structure-aware Markdown instead of flat text. License-clean baseline (per the recorded decision): pypdfium2 textpage text objects grouped into spans/lines/blocks — headings by effective-size tiers (body size = character-weighted modal size; ≥body+10 H1, ≥body+5 H2, bold ≥body+2 or size ≥body+3 H3), line-start list markers (numbered/lettered/bulleted/bare-number — list interpretation wins at the weakest heading tier so bold body-size "3. Care …" stays a list item), best-effort column-aligned pipe tables (≥2 rows, ≥3 short cells, agreeing x-starts), paragraph joining by line proximity, and boilerplate as a first-class strip target (page-number regex + lines repeated across ≥2 pages, short or in the top/bottom band — the accuracy-outranks-speed constraint). Optional enhancement: [pymupdf4llm](https://pymupdf.readthedocs.io/pymupdf4llm/) (AGPL) behind try/except as the new `structure` extra — never required, absent from the lockfile and the contributor install line; when importable it produces per-page Markdown directly (one parse, one extraction per page, C-level parser messages silenced at fd level) and the baseline is skipped. Per-page flat-text fallback keeps the pre-item-34 contract; the whole path never raises. surya_worker's fast path calls `extract_structured` instead of `extract_text` (quality.json page_modes unchanged). Acceptance gate measured on the AMD-host corpus (baseline path): 92–100% text retention — the loss is exactly the stripped boilerplate — headings/lists/tables detected on all four samples; no fully-OCR'd book exists in any fleet corpus, so the OCR'd-layer degradation (uniform font layer must not fabricate headings) is pinned hermetically instead; ship: yes. 14 new tests (tests/test_structure.py — heading tiers, uniform-layer degradation, list markers, boilerplate strip, paragraph joining, table detection + single-row guard, enhancement stub + per-page fallback, flat fallback, run_surya_single integration; make_pdf extended with lines/x/y/WinAnsiEncoding support). Docs synced: docs/design.md §Born-digital fast path (execution bullet + acceptance measurement record), README.md (project structure + packaging note), docs/testing.md (layout row).
- Cross-engine consensus gate (roadmap 37, opt-in `--consensus`): new `pdfs_to_epub/consensus.py` — the second-engine review epubOCR proved necessary (engines fabricate whole pages at 0.95–0.99 confidence, invisible to a confidence floor). With the flag, OCR pages whose mean block confidence is below the floor (0.80) or whose text is degenerate by repetition/length tests (repeated line over half the lines, one word over 60% of a page-sized word set, or <10 non-whitespace chars) are re-transcribed with Tesseract (`tesseract <png> stdout`, argv list, 120 s timeout); disagreement (sequence-similarity ratio < 0.5) flags the page's blocks in `quality.json` under `consensus` for review (pages_selected/disagreements/untranscribed). The Markdown keeps the primary engine's text — the gate flags, it does not replace. Wiring: `--consensus` → RunConfig → process_pdf → StageContext/OcrStage → OCRBackend protocol → SuryaBackend → run_surya_single (consensus kwarg throughout); best-effort everywhere (absent tesseract binary or a failed pass never blocks a conversion); the default single-engine path is untouched (no `consensus` key without the flag; gui_bridge warns-and-ignores like the other CLI-only flags; GUI has no toggle — deferred). 16 new tests (tests/test_consensus.py: selection, degeneracy, comparison, flagging, quality.json merge, default path, pipeline + CLI wiring — hermetic via injected transcriber). Docs synced: README.md (usage table + feature table), docs/design.md §Quality report (consensus paragraph), docs/settings.md + docs/user-guide.md (CLI-only flag lists), docs/testing.md (layout row).
- Inbox watcher GUI companion (roadmap 40, drain-aligned per its Decision): the GUI surface for the item-38 watcher — a collapsible inbox pane (hidden by default, 📥 Inbox header toggle, mirroring the YAML-pane pattern) with a watched-folder picker (Choose… via the directory dialog), Refresh (one-shot rescan = arrival re-check; no resident watcher — the daemon on/off toggle stays deferred with item 38(a)), a queue-status line (ready/skipped counts), and failure actions on the existing Failed listing: **Quarantine Failed** moves each failed file still under the watched inbox to `<inbox>/quarantine` via the shared `inbox.quarantine_pdf` (fingerprint record + containment) and prunes queue + listing (the failure reason is now stored on the list item — `Qt.UserRole + 1` — so the record carries it); **Retry Failed** re-queues via the shared `_requeue_failed` path and starts the drain immediately. The scan reuses the item-38 machinery verbatim (`find_pdfs` + `apply_inbox_policy` — quarantine-folder exclusion, size-stability guard, re-drop policy) and the queue mirrors the inbox contents (replace — the watched folder is the source of truth); Convert drains through the existing `_start_conversion` path (source resolution, run lock, ConversionWorker — full reuse, no new worker code). Inbox folder/refresh buttons are disabled mid-run; `_on_finished` refreshes the status line and enables the actions (force semantics mirror `_refresh_failed_ui`). GUI-side quarantine is a user action; the CLI `--inbox` mode quarantines automatically (deliberate divergence, documented in design.md). Help text updated. Docs synced: docs/design.md §GUI-specific design (architecture line + inbox paragraph), docs/user-guide.md §Desktop GUI (inbox walkthrough), README.md GUI walkthrough mention, docs/testing.md (widget count 13 → 20 + coverage). 7 new widget tests (test_gui_widgets.py — hermetic, no OCR/pandoc).
- Inbox watcher mode (roadmap 38, drain-first): new `--inbox DIR` CLI mode — converts everything present in the watched folder in one run (no resident process, cron-friendly; `--inbox DIR` becomes the source verbatim, reusing the batch/resume/EPUB-jobs machinery). New `pdfs_to_epub/inbox.py` implements the decided policies: the partial-file guard (size stability across two polls — tool-agnostic, rclone's temp-then-rename delivery already satisfies it), quarantine of failed PDFs to `<DIR>/quarantine/<rel>` with a fingerprint record (`.quarantine.json`: size/mtime/sha256 + reason; atomic save; containment guard; a re-failed name supersedes), and the re-drop policy (a quarantined name converts again only if its content changed — identity is size+sha256, mtime recorded but not required; unchanged re-drops are removed with a note, the quarantined copy stands). `--inbox-wait SECONDS` adds a bounded watchdog-Observer arrival window before draining (polling fallback when watchdog is absent). `watchdog==7.1.1` joins the core dependencies (pyproject + requirements.in + lock — purely additive, no pin drift; the pin-set test updated, B34-marker pattern). `--json` summary carries a `quarantined` list (empty outside `--inbox`); misuse fails fast (exit 2). The watched folder is a new trust boundary (docs/security.md table row added). Docs synced: README §Usage (Inbox watcher flag group + example + project-structure module list), docs/design.md §CLI-specific design, docs/user-guide.md, docs/testing.md (layout table + stale script/GUI counts corrected). 15 new tests (test_inbox.py).
- AppImage exploration findings (roadmap 22, exploration-only — no implementation commitment): the findings (measured on the AMD host 2026-12-28; folded into the roadmap item-22 landed record) answer all five open questions with data — (1) resolve the OCR stack from the host (the reference env has no torch; surya is a 724 KB wrapper; the 13 GB model cache is runtime-downloaded either way; host GPU passthrough follows the Dockerfile precedent), (2) GUI-first with the CLI in the same bundle (near-zero marginal cost, matches the unified `--gui` design), (3) linuxdeploy + linuxdeployqt on an Ubuntu 22.04 baseline with a static appimagetool runtime (appimage-builder is coasting — v1.1.0 2026-07, maintainer search open), (4) ≤ 500 MB budget (PySide6 dominates at 673 MB uncompressed), (5) read-only mounts largely pre-solved (settings already `$HOME`-anchored; launchers SCRIPT_DIR-relative; remaining work: `$APPDIR` write-free verification + AppImage-aware env guidance). Recommendation: feasible — build it, scoped, re-estimate 5–6/10; the build-it decision stays with the maintainer.
- GUI pre-run ETA (roadmap 39): the ETA label next to Convert now shows an estimate for the queued files while idle — from the machine's own benchmark history when available (`eta.history_seconds_per_file`: benchlog rows' wall_seconds/pdfs, filtered to this machine's hostname, rolling window) and the hardware-tier default otherwise (`eta.tier_seconds_per_file`: fleet-measured 40 s/file macOS, 16 ≥20 GB VRAM, 18 12–20 GB, 30 else; `eta.pre_run_seconds` = rate × queue). Best-effort — no history is not an error, the lookup never raises into the UI, never blocks Convert; file-list changes refresh via `_refresh_convert_button` (idle-only, so the in-run rolling-average ETA is never clobbered). GUI help text + docs/user-guide.md step 3 + docs/design.md (ETA section + shared-helpers list) updated. Pinned by 3 pure-function tests (test_eta.py) + an offscreen widget test (test_gui_widgets.py).
- macOS GPU/VRAM probe (roadmap 32, cross-ref B27): Apple Silicon hardware fingerprints no longer report `gpu: unknown` / `vram_mb: 0`. `hardware.py` gains a cached `system_profiler SPDisplaysDataType` probe — `detect_gpu_vendor()` returns `apple` for Apple chips, `detect_gpu_vendor_and_name()` returns the chip name (e.g. "Apple M1 Pro"; verified live on the M1 Pro machine), and `detect_vram_mb()` reports unified memory (`sysctl hw.memsize`) as the VRAM approximation — so the auto-detection tiers size the GPU on macOS (M1 Pro 32 GB → 8 parallel / 192 DPI; 16 GB Macs → 6 parallel / 192 DPI). The core-count tiers (1/5/3) and the macOS RAM DPI branch survive as probe-failure fallbacks; Intel-Mac dGPUs and failed probes stay `unknown`/0. User-visible: the `--info`/`--check` VRAM line is labelled "(unified memory — approximation)" on macOS. docs/surya.md §5 (canonical home — documents the approximation + tier effect), docs/design.md §Hardware auto-detection (probe + tier table rows) updated. 8 new tests (3 GPU probe paths incl. Intel/ failure, 2 VRAM paths, tier flow, 2 report-line pins).
- `scripts/verify-fleet.sh` (roadmap 30): the remote-machine verification sweep codified — per ssh alias (the CUDA laptop, the M1 Pro machine, the Mac mini) it pulls `--ff-only` with machine-record conflict handling (stash/restore `environment.lock` / `benchmarks/history.jsonl`; the committed lock stays canonical), runs the gates (pytest offscreen, ruff/mypy where `.venv` has them, `--verify` informational — machine-record drift is expected on non-snapshot machines), CLI smoke, GUI smoke (offscreen live-probe + orphan check), one e2e conversion with JSON-summary + EPUB-existence checks, and scratch cleanup. The 2026-12-28 papercuts are baked in as requirements: explicit `git fetch --tags` (ff-only pulls don't reliably carry tags), `PATH="$HOME/.local/bin:$PATH"` first (non-interactive ssh misses it → false pandoc drift), machine-record stash/restore. `--verify` drift on the non-snapshot machines reports as INFO, never gates (the committed lock is an AMD-host snapshot — python/GPU drift is expected per docs/environment-locking.md §Machine records). docs/testing.md §Remote machine verification now names the script (manual steps kept as fallback); README §Project structure gains the missing `scripts/` entry; `test_setup_scripts.py` syntax-pins the new script. Verified live against the fleet — the sweep's first run caught a real defect in itself: macOS `mktemp -d` stages under `/var/folders/...`, which resolves under `/var` (a `SYSTEM_DIRS` entry, pipeline.py) so the CLI refuses the output directory; staging moved under `$HOME` (an M1 Pro / Mac mini finding, 2026-12-28).
- Setup-contract CI job (roadmap 29): a new `setup-contract` job builds a fresh venv, installs via the command documented in CONTRIBUTING.md — the extras are read from the docs at runtime with the same pattern the docs-sync test pins (`pip install -e '.[...]'`), never hardcoded — and runs the hermetic suite. The docs-sync test pins the install-command *text*; this job pins that the documented command actually produces a venv the suite runs in (the 2026-12-28 lesson: `.[dev]` alone failed collection — pytest-qt binding + bare pypdfium2 import). Catches extra renames, new optional-dependency imports, and docs drift end-to-end. docs/design.md §Linting & CI + docs/testing.md §The gate updated.
- CI multi-Python matrix (roadmap 28): the CI `test` job now runs the hermetic suite on a matrix — 3.10 (declared minimum, `requires-python >=3.10`), 3.12 (historical leg), 3.15 (newest stable, released 2026-10-09) — so stdlib removals fail CI instead of a later audit (the py3.12 `find_module`/`load_module` removal made the test_imports pypdfium2 blocker vacuously green). `fail-fast: false` so one leg's drift finding doesn't hide the others; the `epub-conformance` job stays single-version (its contract is the pinned toolchain, not the Python version). Dependency-compatibility check at cycle time (the 3.10 leg's precondition per the decision): [PyYAML](https://pyyaml.org) 6.0.5 ships cp310–cp315 wheels, pypdfium2 5.16.1 is py3-universal, PySide6/shiboken6 6.12.1 are cp310-abi3 (forward-compatible), mypy 2.x requires-python >=3.10 — the hashed lock installs on every leg, so all three legs land. docs/testing.md §The gate updated.
- Unified version reporting (roadmap 33): one canonical derivation — `cli._version()` — now backs every version surface, so they agree on every machine. Dev checkouts (`.git` beside the package) report `git describe --tags --always` — an editable install's dist metadata can be stale (observed: a 3.3.1 dist-info on a v3.5.0+11 checkout, while uninstalled checkouts reported git describe — the disagreement this item fixes); installed dists report `importlib.metadata`; each branch falls through to the other on failure, then to `"unknown"`. The `--setup` report gains a `version` key (JSON) and a leading human `Version:` line; `--check` now leads with a `pdfs-to-epub <version>` line. The CLI banner (`--version`) and benchlog rows (CLI `--benchmark`, `bench.py`, GUI worker) already shared `_version()` — unchanged shape, corrected derivation. Pinned by new tests: four `_version()` derivation-path tests (test_cli_integration.py), `--setup` JSON + human-report tests (test_new_features.py), `--check` version line (test_verify.py). Docs synced: docs/design.md §Requirements check (canonical-home restatement), README §Hardware summary line.

### Docs
- Fleet parallel/backend sweep validation + shared-GPU guidance (2026-12-28): the auto-detection parallel tiers are validated against real measurements — a fleet sweep (A-9050 pages 1-8 `--force-ocr`, parallel 1/2/4/6/8, warm, default backend) records the throughput-vs-parallel curve per machine (docs/surya.md §5.1): the CUDA laptop (RTX 5060 Ti 16 GB, tier 6) hits its measured optimum at 6 with an overshoot at 8 — a clean validation of the VRAM-tier model; the AMD desktop (RX 7900 XTX 24 GB, tier 8) is contention-noisy under the always-on local LLM; the Apple Silicon tiers are a rough approximation (the M1 Pro machine's optimum 4, the Mac mini monotonic to ≥8) but the deviations are shallow, so no tier change. The MLX axis confirms the machine-class split (the Mac mini's M6 ~2.4–3× faster with MLX, the M1 Pro machine at parity) and the cross-machine context shows M6+MLX landing in the dedicated-GPU-PC league (~25% behind the clean CUDA laptop, docs/surya.md §7). New shared-GPU guidance: docs/surya.md §4.1 resident-LLM VRAM budget (leave 6–8 GB free for surya on a 24 GB card; size the LLM's model+context+reserves to ≤ 16–18 GB) + a docs/user-guide.md §Troubleshooting entry; docs/benchmarking.md §8 records the AMD-host contention quirk. docs/testing.md verified-test table refreshed to 598 tests at `43a9f60`. docs/roadmap.md Windows entry records that the platform abstraction already exists (`platform.py` + `env.sh`) and the one concrete gap is the config dir (XDG vs `%APPDATA%`).
- Test-review rule added (docs/testing.md §Rules): double-check the tests themselves for bugs before trusting a green suite — verify each new/modified test would fail against the defect it claims to pin, traced against the implementation's real behaviour; prefer discriminating fixtures; when a fix reorders guards/branches, re-review every pin touching the reordered logic. Precedent: B40 (the B37 pin's Text block could not see the skipped-image divergence).
- Session lessons documented (2026-12-28 roadmap session): docs/git-workflow.md §After pushing — robust CI-run lookup (query by branch with a retry loop; `gh run list --commit <sha>` returns empty before the run registers and for any non-head commit — one push produces one run on the head commit); docs/testing.md — new rule: integration boundaries get an empirical check before commit (coordinate/unit conventions spot-checked against a known content match; the layout pass's bbox mapping shipped a units bug docs alone could not catch — scale applied after the y-flip subtraction), a second-run trap note for CLI wiring tests (separate output directories — the resume check skips a done PDF), and the `fake_backend` dict-recording helper row; docs/roadmap.md §Per-Item Cycle — post-landing review pass (focused defect review of the item's new code after landing, with the BUGS.md repro-first discipline; precedent: item 35's post-landing review found B36–B39 that a green suite + green acceptance had not surfaced); docs/session-start.md §Machine notes — the CUDA laptop's surya docker-vllm backend fails GPU discovery (CDI), real OCR uses `SURYA_INFERENCE_BACKEND=llamacpp`.
- MLX backend evaluation (roadmap 36, evaluation-first — outcome **no action**): docs/surya.md gains §7 with the measured result — surya 0.24.1's experimental MLX backend (`mlx-vlm==0.7.10`, `transformers<5.18`, community 8-bit checkpoint `kltng/surya-ocr-2.5-mlx-8bit`) measured on both fleet Macs at the same repo version (warm re-runs; keep-alive servers): **parity on the M1 Pro 32 GB** (32.11 vs 32.35 s/file) and **1.64× faster on the M6 16 GB Mac** (67.0 vs 109.6 wall across 4 files; 1.47–1.85× per file; even the cold MLX run beat warm llama.cpp). Quality tracks llama.cpp (sequence similarity 0.974–0.996 on the close files; the two diverging files differ in phrasing only — every key identifier extracted by both backends; upstream kltng M4 data corroborates: 2.7% vs 2.6% median page error). Decision: setup.sh does not provision MLX — the win is machine-class-conditional, the backend is experimental upstream, provisioning would only save the pip step (activation needs the documented env vars anyway), and ~39 packages on every Mac setup conflicts with the minimal-dependency rule; revisit triggers recorded. Opt-in recipe + the dedicated-HF-cache pitfall documented; the fleet Macs carry the packages (inert unless the env vars are set). The repo passes the environment through to surya_ocr — no code change.
- AGENTS.md + docs/design.md: standing push permission recorded (AGENTS.md §Boundaries + §Git workflow cross-reference) — roadmap/bug-fix branches (`roadmap/<N>-…`, `fix/B<N>-…`) and their `main` squash-merges may be pushed autonomously with CI watched green after every push; everything else stays local until asked. docs/design.md §Overview: **accuracy outranks speed** codified as a project-wide design principle (fidelity over throughput; boilerplate stripping first-class; structure over raw text), from the roadmap triage's maintainer constraint — one-line pointer in AGENTS.md §Design reference.
- BUGS.md + AGENTS.md: codified the **bug triage pass** (BUGS.md §Bug triage pass, pointer in AGENTS.md §Bug handling) — the bugs analogue of docs/roadmap.md §Triage pass: one bug per interactive prompt in severity order, re-validation (repro/code check — bugs go stale), severity confirmation, option vocabulary (fix now / keep open / defer priority / move severity / reclassify to roadmap-§E-§F / close as moot), related bugs may share a prompt, docs-only commits, actionable-file end state.
- BUGS.md: removed B33 — its fix commit (c331255) updated verify.py/tests/CHANGELOG but missed the tick-and-remove required by the lifecycle rule (removal = fixed, in the fix commit). Oversight corrected directly; the CHANGELOG fix entry was already present.
- docs/roadmap.md + AGENTS.md: codified the **triage pass** procedure (docs/roadmap.md §Triage pass, pointer in AGENTS.md §Roadmap discipline) — the interactive portfolio review used for the 2026-12-28 session: one item per prompt in file order, assessments verified against code/fleet, ranked option vocabulary (keep+decide-now / defer / narrow / merge / split / defer-priority / reject→Section A / remove), decisions recorded on the entry, implementation-order note updated in-pass, docs-only commits, actionable-file end state. Distinct from the per-item Decide step.
- docs/roadmap.md + AGENTS.md: codified the implementation-order rule — Section B's order note (difficulty order, recorded sequencing constraints respected) must be kept current on triage changes and item completion (canonical home: docs/roadmap.md §Implementation order; one-line pointer in AGENTS.md §Roadmap discipline per the one-canonical-home rule). It is a planning aid, not a commitment — one-item-at-a-time still governs work.
- docs/roadmap.md: implementation order recorded in Section B (2026-12-28 triage) — difficulty order 33 → 28 → 31 → 29 → 30 → 32 → 39 → 22 → 38 → 40 → 36 → 27 → 37 → 34 → 35, with recorded sequencing constraints respected (31 after 28; 40 after 38; 27 after 33; 28/29/31 as one CI block; 22 exploration-only; 36/35 evaluation-first).
- docs/roadmap.md: full triage of every open item (22, 27–40) — each now carries a recorded Decision (2026-12-28) line, making the file actionable: 22 narrowed to exploration-only (tag 8/10 → 3/10, findings doc first); 27–33, 37, 39 recorded as proceed-as-described (cycles start at Implement); 31/33 sequenced (31 after 28; 33 alongside 27); 34 decided — pypdfium2-spans baseline + optional pymupdf4llm behind try/except (AGPL confined to the optional extra), with the maintainer's accuracy constraint (accuracy outranks speed; boilerplate stripping is first-class; acceptance gate includes a fully-OCR'd book with a text layer); 35 decided — Docling-first evaluation with an explicit acceptance gate (boilerplate stripping on an OCR'd book, fidelity on manuals/datasheets, dependency weight), cycle starts at Evaluate; 36 recorded (Evaluate against the recorded llama.cpp/Metal baseline); 38(a) drain-first with the daemon split deferred, 38(b) watchdog + size-stability guard + changed-only re-drop, 40 drain-aligned scope built after 38. uv dev workflow excluded (convenience-only).
- docs/roadmap.md: items 34/35/38 amended with active-project candidates passing the genuine-improvement filter (2026-12-28) — watchdog named as item 38's presumptive detection backend (cross-platform inotify/FSEvents/kqueue; polling fallback), Docling OSS as item 35's first evaluation option (MIT; Granite Docling V2 Apache 2.0; quality/weight gates; may re-estimate 7/10 downward), pymupdf4llm/MinerU 4.5.x as item 34's candidate implementations with the AGPL license gate and pypdfium2 spans as the license-clean fallback. uv dev workflow evaluated and NOT recorded — convenience-only gain against docs-sync-pinned install surfaces.
- docs/roadmap.md: item 38 remote-delivery decision recorded — rclone sync delivers into the watched inbox and results sync back (optional system tool, never a Python dependency); constraints captured (one-way flow, rclone-config credentials per docs/security.md, sync-vs-quarantine re-drop interaction, atomic delivery simplifies the partial-file guard); HTTP web service rejected-for-now with a revisit trigger (item-36-pattern evaluation if folder delivery proves insufficient).
- docs/roadmap.md: MCP server recorded in Section A (out of scope by design) — evaluated 2026-12-28: shell-driven agents need no MCP, item 38 covers hands-free automation, and the `--json`/structured sidecars already provide the machine-readable surface; revisit only with a concrete chat-client need, via an item-36-style evaluation spike.
- docs/roadmap.md: sharpened item 38 (inbox watcher) — ranked decision points for the cycle (resident daemon vs one-shot drain mode; systemd user unit vs launchd WatchPaths; arrival detection, partial-file guard, re-drop policy), quarantine reuses the `.progress.json` machinery with a test-pinned report shape, and the watched folder is called out as a new docs/security.md trust boundary; GUI companion split out as new item 40 per the no-scope-creep rule.

## v3.5.0 — tagged v3.5.0 (main) (2026-12-28)

_Rationale: MINOR (v3.5.0) — new workflow surface (`scripts/check-latest-deps.py` dependency survey) plus B32/B33 fixes and the toolchain refresh; maintainer's call, 2026-12-28._

### Changed
- Dependency refresh to latest versions (2026-12-28): pypdfium2 5.16.0 → 5.16.1 (`requirements.in` + regenerated `requirements-lock.txt`); pandoc 3.11 → 3.15 installed to `~/.local/bin` and `environment.lock` re-snapshotted (`--verify` reports match; CI `epub-conformance` derives its pandoc pin from the lockfile — B26). Verified already at latest: PyYAML 6.0.5, PySide6 6.12.1, surya-ocr 0.24.1, epubcheck 5.4.0. Gate per docs/dependency-updates.md: full suite (471) + integration (4) green, sample round-trip → epubcheck clean, ruff/mypy/pip-audit green.
- docs/roadmap.md: added items 28–39 from the post-v3.4.0 review — 28 CI multi-Python matrix, 29 setup-contract CI job, 30 `verify-fleet.sh`, 31 coverage-floor ratchet, 32 macOS GPU/VRAM probe, 33 unified version reporting, 34 born-digital structure extraction, 35 layout-aware mode for scans, 36 MLX backend evaluation, 37 cross-engine consensus on low-confidence pages, 38 inbox watcher mode, 39 GUI pre-run ETA — plus a Section-A decision formalizing translation as out of scope (delegated to dedicated tools). Items 22 and 27 remain open.
- README "Comparison with similar tools" refreshed from online research (2026-12-28): facts verified against each project's README/docs + the [GitHub](https://github.com) API; fixed the self-contradictory "Dual output ✅ (EPUB only)" row; added born-digital path, quality-signal, metadata/cover/library, and license/maturity rows; corrected pdfs-to-epub's GPU row (Apple Metal was missing — verified on the fleet); pdf-craft updated to v2.0.0 / ~7.0k★ / DeepSeek-OCR-2+Unlimited+MiniCPM backends; pdf2epub3 corrected (folder batch exists, no resume; AGPL; HTML output); epubOCR documented accurately (no license file, pluggable engines, fleet fan-out); "Also notable" expanded (jfensign/pdf2epub, codicology, sahaf) plus the Markdown-first engines note.

### Fixed
- B32: strip U+FFFE/U+FFFF from markdown before the EPUB build — surya OCR output can carry U+FFFE/U+FFFF, which XML 1.0 forbids; `sanitize_markdown` (epub.py) and the control-char strip in `inject_metadata` (metadata.py) only removed C0 controls, so pandoc embedded them and epubcheck fatals the built EPUB (RSC-016). Found while running the dependency-update verification gate on the EcoFlow sample. Both sanitizers now strip them; pinned by new tests in test_epub.py/test_metadata.py.
- B33: `--snapshot` via the shim under-recorded the conda env — the shims exec the env python by absolute path without `conda activate`, so `CONDA_DEFAULT_ENV` was unset and `surya_ocr` off PATH; `probe_environment` recorded `conda_env: null` and a null surya path. It now derives both from `sys.executable` (env-name scan + sibling-of-interpreter lookup, no `resolve()` so symlinked homes don't churn the lockfile); pinned by a new test in test_verify.py. Found while re-snapshotting the lock after the pandoc bump.

### Added
- `scripts/check-latest-deps.py` — automated dependency survey (step 0 of the dependency-update flow): reads the current pins from `requirements.in` + `environment.lock`, queries PyPI/GitHub releases, and reports which dependencies have a newer upstream release (table or `--json`; exit 0 current / 1 newer / 2 probes failed). Stdlib-only, read-only; hermetic suite in `tests/test_check_latest_deps.py` (9 tests). docs/dependency-updates.md survey section now leads with the script.

### Docs
- docs/dependency-updates.md: lessons from the 2026-12-28 dependency refresh — new "Survey before you bump" section (PyPI/GitHub-release queries; distro packages can lag upstream), baseline-gate-first rule (B32 lesson: a pre-existing epubcheck failure looked like a pypdfium2 regression), round-trip example fixed to stage one PDF into a scratch dir (samples/ holds flat PDFs; the CLI takes a source directory), ssh PATH note (`~/.local/bin` missing from non-interactive shells → false pandoc drift), pip-tools prerequisite for pip-compile, and the `--snapshot` activation note (B33).

## v3.4.0 — tagged v3.4.0 (main) (2026-12-28)

### Fixed
- Test-venv setup docs were underspecified: `pip install -e '.[dev]'` leaves out PySide6 (GUI tests) and pypdfium2 (page-count probe), so a fresh venv following CONTRIBUTING/README failed collection (pytest-qt binding error + bare `import pypdfium2` in test_benchlog.py). Docs now specify `.[dev,gui,metadata]` (README packaging note + CONTRIBUTING local setup); `tests/test_benchlog.py` importorskips pypdfium2 in its real-PDF helper, so a dev-only venv skips the probe test instead of erroring the module. Found while verifying the remote installations (the CUDA laptop had no test venv at all — created and gated).
- GUI help text now lists benchmark-history (roadmap 26 drift — the B22 "full settings surface" contract); `tests/test_docs_sync.py` pins the term.

### Changed
- Release rationale — v3.4.0 MINOR: new user-visible capabilities since 3.3.1 (GUI benchmark history rows, GUI EPUB retry parity, CLI-args→GUI settings bridge, unified `--gui` launcher entry, born-digital fast path, benchmarking system) plus the 2026-12-28 test-suite audit, docs hardening, and fleet verification.
- Test-authoring lessons from the 2026-12-28 audit codified. docs/testing.md: five new rules — every assertion must be falsifiable (no tautologies: `x == y or always-true`, substring checks on always-present text), optional deps enter via `pytest.importorskip` never bare module-level imports, simulate missing modules with `ModuleNotFoundError` (pytest ≥9.1 importorskip's default catch; `exc_type=` on ≥8.2), subprocess-isolate module reloads (warm-cache reloads are no-ops), migrate test protocols when the stdlib removes an API (py3.12 `find_module`/`load_module` lesson); the hermetic note now covers host independence ($HOME config, cgroup//proc isolation, shapes-not-host-identities); new §Remote machine verification checklist (pull → gates → CLI/GUI smoke → e2e convert → cleanup — the sweep that found the `.[dev]` setup bug); 14 test files missing from the layout tables now listed. docs/environment-locking.md §Machine records vs. git pulls: the committed lock is canonical — restore before an ff-only pull, re-record uncommitted. Two new docs-sync pins: README/CONTRIBUTING must document an install command covering `dev+gui+metadata` (and pyproject must define those extras); docs/testing.md must name every `tests/test_*.py` and nothing stale.
- Test-suite audit pass (four read-only audit passes over the whole suite + own-files pass): suite 469 → 467. Removed 12 redundant/stale/vacuous tests — platform host-fact + two launcher duplicates + macOS pass-through duplicate (test_platform.py), tracker-timeout duplicate (test_orchestration.py), find_pdfs + epub_path_for duplicates (test_output_validation.py, both strictly covered in test_pipeline_paths.py), CLI skip duplicate (test_bug_fixes.py, covered by test_cli_integration.py), front-matter duplicate (test_epub.py, merged into the keeps-other-keys test), two load_resume_progress tests merged (test_refactor_helpers.py). Fixed weak assertions: vacuous `_render_block_image` images check (the helper does not mutate the dict), vacuous dry-run summary disjunction + hardcoded CPU (test_summary.py), vacuous viewer count assertions (now pin the full count line with ANSI stripped), `locate_conda_sh` delegation now asserts the exact path, ensure-env `--check` now pins the never-print-python-path claim its docstring made. Fixed the py≥3.12-broken pypdfium2 blocker in test_imports.py (`find_module`/`load_module` removed in 3.12 → `find_spec` protocol). Isolated test_static_assets in a subprocess (warm-session reload was a no-op). Promoted the two samples-dependent skips (test_cover.py, test_surya_parsing.py) to generated-PDF tests via `helpers.make_pdf` (moved out of test_born_digital.py per the 2+ files rule — real hand-written PDFs, no samples/ or pypdfium2 needed to build). Consolidated the triplicated `FakeProc` into helpers.py and the triplicated worker setup into `_worker_env` (test_gui_worker.py); test_cli_list_backends no longer reads the real home settings file.
- Coverage added: `env_nvidia_backend_fallback` + `env_all_env_python` hermetic tests (6, test_setup_scripts_isolated.py — the NVIDIA device-node check is pointed at fake paths so every branch runs without root/GPU; closes the R3-extraction gap); `ProgressStore` set/save/reason/merge tests (2, test_progress.py — docs/testing.md claimed coverage that did not exist). Docs synced: docs/testing.md (test counts, helper table + `make_pdf`, skip posture, integration "skipped by default" wording, ProgressStore home).

### Added
- GUI benchmark history rows (roadmap 26): completed GUI runs now record benchmark history — a new opt-in `benchmark` settings key (bool, default false; checkbox in the Settings dialog, objectName `benchmarkCheck`) makes `ConversionWorker` append one `benchlog` row when the run finishes successfully (per-file durations keyed by the CLI's rel-path convention, wall time, hardware fingerprint, failures list — the same row schema the CLI's `--benchmark` writes, via `benchlog.build_row`/`append_row` to the shared `resolve_history_path` location, so `--bench-report` trends cover both front ends). Best-effort: a benchmark failure never breaks the run (logged as a warning); cancelled runs append no row (mirrors the CLI's interrupt behaviour). Docs synced (settings.md key table, design.md key list + comparison table, user-guide.md settings dialog, benchmarking.md quirks). Tests: `tests/test_settings.py` (key validation + round-trip), `tests/test_gui_worker.py` (row appended when on, none by default, none on cancel), `tests/test_gui_widgets.py` (round-trip covers the new key; checkbox defaults off).
- GUI EPUB retry parity (roadmap 25): failed EPUB builds now get the CLI's bounded retry on the GUI too — `epub_jobs.retry_failed_epubs()` is the one owner for both front ends (extracted from the CLI's inline B7 loop: 3 attempts, 10s/20s/40s exponential backoff, `[EPUB-RETRY]`/`[EPUB-RETRY ✓]`/`[EPUB-RETRY ✗]` logging; an already-existing EPUB counts as a win). The CLI delegates to it (identical output, the dead `args.dry_run` guard inside the old loop dropped); `ConversionWorker`'s drain path calls it for failed builds — a retry that succeeds marks the file `done` (epub_done True), exhausted retries mark it `failed` (marker cleared); Cancel abandons remaining attempts (backoff waits and retry builds are cancel-aware, so Cancel never hangs on retries — B7). Docs synced (design.md ×3 + user-guide.md troubleshooting). Tests: `tests/test_epub_retry.py` (7 hermetic owner tests: first/later-attempt success, exhaustion, None-relaunch-as-win, cancel before/during backoff, multi-item ordering), `tests/test_gui_worker.py` (worker retry success + exhaustion), `tests/test_cli_integration.py` (CLI delegation end-to-end).
- BUGS.md B29–B31 + docs/roadmap.md items 25–27 — filed from the 2026-12-28 refactor-pass analysis. Bugs (all Low): B29 `keep_markdown` truthy parsing inconsistent between `settings.validate_settings` (`check_bool` truthy tokens; unparseable → False) and `settings.cli_settings_json` (falsy tokens; unparseable → True); B30 `gui/app.py` `_repopulate_failed` hardcodes `preserve_folders=True` against the worker's setting-driven layout (stale failures not dropped when `preserve_folders: false` + nested PDFs); B31 "already converted" md-existence rule inconsistent — `pipeline.process_pdf`/`run_pipeline` use `.exists()` while `resolve_resume` and the CLI count use `md_exists_nonempty` (zero-byte md → skip/rebuild instead of re-OCR). Roadmap: 25 GUI EPUB retry parity (4/10 — CLI's B7 backoff requeue is CLI-only), 26 GUI benchmark history rows (3/10 — `--benchmark` is CLI-only), 27 CLI conversion-loop orchestrator (5/10 — cohesion follow-up to the refactor pass).
- CLI-args → GUI settings bridge (roadmap 23): `pdfs-to-epub.sh --gui <cli args>` (and `launch-gui.sh <cli args>`) now bridge mappable CLI flags into `settings.yml` before the GUI launches — the GUI ignores argv entirely, so settings.yml is the only channel that reaches it. New `pdfs_to_epub/gui_bridge.py` mirrors the CLI flag surface and maps `--dpi`, `--parallel`, `--ocr-backend`/`--backend`, `--lang`, `--calibre`, `--strict-epub`, `--window` (→ running-hours keys), and an output-dir positional onto settings keys, merge-writing only the passed keys into the resolved settings.yml (fonts/theme and every other key preserved; the write is persistent — values also apply to later plain GUI launches). Unmappable CLI-only flags (`--pages`, `--force-ocr`, `--benchmark`, `--json`, `--watch`, `--cleanup`, …), unknown flags, invalid values, and the source-folder positional warn once and are ignored. `launch-gui.sh`: non-GUI flags/positionals are collected and fed to the bridge via the resolved env python (best-effort — the GUI launches regardless); unknown flags no longer reject the launch (exit 2) — they warn and go. The shim (`pdfs-to-epub.sh`) is untouched — item 21 stays pure delegation. Tests: `tests/test_gui_bridge.py` (mapping, merge-write preservation, one-shot warning, invalid-value skip, `--settings` selector, `main()` never-raise) + three shell-wiring tests in `tests/test_setup_scripts_isolated.py` (bridge-into-settings via launch-gui.sh, unknown-flag warn-and-launch, shim end-to-end). Docs: docs/settings.md §CLI-args → GUI bridge, docs/user-guide.md §Desktop GUI, docs/design.md (GUI layout + launcher table), README §GUI launcher.
- `docs/roadmap.md` — added item 24: probe_missing() env-availability detection (3/10 — the `conda_env` probe reads `CONDA_DEFAULT_ENV`, which the launchers never set, so `--check` reports the env missing on a healthy machine; found during roadmap-21 verification, recorded as an improvement per the BUGS.md boundary — behaviour matches the documented design, so no confirmed defect).
- Unified launcher entry point (roadmap 21): `pdfs-to-epub.sh --gui` launches the desktop GUI — the flag is accepted at any position, stripped, and the remaining args forwarded verbatim to `launch-gui.sh` (which owns all GUI flag semantics, env resolution, and exit codes); dispatch precedes the shim's env scan and resolves via SCRIPT_DIR (cwd-independent). All other launcher files untouched (`launch-gui.command`/`.bat`, `gui/`, `cli.py`, `platform.py`). Tests: three hermetic dispatch tests in `tests/test_setup_scripts_isolated.py` (delegation + verbatim forwarding from a different cwd, any-position stripping, dispatch-before-env-resolution with a missing env). Docs: README (quick start, §Usage GUI launcher, project structure), docs/design.md (CLI/GUI layout + launcher table), docs/conda-env-setup.md §Launcher behavior, docs/user-guide.md §Desktop GUI, AGENTS.md §Entry points.
- `docs/roadmap.md` — added items 21–23: 21 unified launcher entry point (`--gui` on `pdfs-to-epub.sh`, delegates to `launch-gui.sh`; 2/10 — arg handling: any-position, forwarded verbatim), 22 AppImage distribution (8/10 placeholder — exploration needed, not a confirmed shoe-in), 23 CLI-args→GUI settings bridge (4/10 — depends on 21; GUI ignores argv so settings.yml is the only channel; persistent merge-write accepted, one-shot GUI argv deferred).
- Benchmarking (roadmap 20): per-file timing + `--benchmark` + `--bench-report`. Every CLI run now carries per-file durations — the worker pool times each per-PDF orchestration, so `--json` gains `per_pdf[].seconds` (converted/failed) and the human summary prints per-line timings plus a "Per-file durations:" block. New `pdfs_to_epub/benchlog.py` — one shared history-row schema (ts, machine, version, backend, source/output, page spec + best-effort page count, pdfs, per-file durations, wall time, counts, failures, hardware fingerprint via hardware.py, `iteration`), with append/load, repo-root detection (pyproject adjacency), path resolution (explicit PATH > repo-root `benchmarks/history.jsonl` > `<output_dir>/history.jsonl`; chosen location logged to stderr) and pure report formatting. New CLI flags: `--benchmark [PATH]` appends one row per run (opportunistic; dry-runs/interrupts never recorded; `--benchmark` without a source is a usage error); `--bench-report [PATH]` prints the trend report (per-machine latest run, wall mean/min/max, s/page throughput) and exits (2 when no history file exists). `run_pipeline` now returns per-PDF `durations` + `failures` alongside the counts. `bench.py` stays the deliberate N-iteration harness — one row per iteration with the `iteration` field, same schema via `benchlog.build_row`. `benchmarks/history.jsonl` seeded from the verification runs — two real ONKYO sample runs on the AMD host (pages 1-2: default fast-path 2.5 s wall + forced-OCR 21.8 s wall), extended with the matching M1 Pro / Mac mini rows (6 rows total); the 3-machine timing table is recorded in docs/benchmarking.md §11. Docs: docs/benchmarking.md rewritten (canonical home — per-file timing, `--benchmark`, `--bench-report`, `bench.py`, row schema; ONKYO examples corrected to its current 2 pages), README §Usage (Benchmarking flag group + `--json` per-file seconds), docs/design.md (Benchmarking subsystem entry + accurate `--json` payload shape). Tests: tests/test_benchlog.py (hermetic — schema, append/load, path resolution, fingerprint, page counts, report formatting, CLI end-to-end `--benchmark`/`--json`/`--bench-report`, bench.py harness) + tests/test_pipeline_run.py updated for the new return keys.
- Born-digital fast path (roadmap 18): `pdfs_to_epub/textlayer.py` probes each PDF page with pypdfium2 (lazy import — optional `metadata` extra, no new dependency) and decides per page whether to use the embedded text layer or OCR (≥ `MIN_CHARS_PER_PAGE` 200 chars **and** ≤ `MAX_IMAGE_COVERAGE` 0.75 image coverage → text layer). Hybrid PDFs supported: text pages use the layer, image pages get OCR'd (`--page_range` restricted), merged Markdown in document order; pages whose text extraction fails/empty demote to OCR. `--force-ocr` CLI override (also on the shared OCR args: `pipeline.main`, `cli_main`, `surya_worker` CLI). Missing pypdfium2 / unreadable PDF → full OCR fallback; an all-text PDF skips OCR entirely. Chosen mode recorded per page in `quality.json` (`page_modes` + `mode_summary`). `force_ocr` kwarg threaded through `OCRBackend` protocol, `SuryaBackend.run`, and the pipeline (`run_pipeline`/`run_single_pdf`/`run_full_pipeline`/`process_pdf`, default off — GUI unchanged and gets the fast path automatically). Docs: README §Usage, docs/design.md §Born-digital fast path (+ contents + quality-report paragraph), docs/user-guide.md intro line.

### Changed
- Refactor pass (docs/refactoring-guide.md protocol — cohesion work, no observable behaviour change): seven extractions consolidating the CLI/GUI duplication remaining after the earlier helper work. (1) `cli.py`: one silenced printer — the module-level `_emit()` is now the only printer in `main()` (the identical nested `_print` removed). (2) `pdfs-to-epub-gui.py`: the backend-availability warning reuses the settings dict already loaded for theming (no second `load_settings()` disk read). (3) `progress.init_resume()`: one owner for the run-start resume sequence both front ends ran — prune stale failures, reconcile done-marks, load `epub_done`, corrupt flag; `cli.main()` and `ConversionWorker.run()` call it and keep their own warning formatting. (4) `gui/worker.py`: `_record_epub_state()` owns the EPUB-outcome state mutations the EPUB-REBUILD and converted branches shared (launched/skipped/failed → pending list / done+epub_done / failed); counters and signals stay with the callers. (5) `cli.py`: `_report_modes()` dispatcher — the eight early-exit report modes (--setup/--list-backends/--cleanup/--info/--bench-report/--check/--snapshot·verify·verify-restore/--watch) move out of `main()` verbatim; `main()` focuses on the conversion path. (6) bash: `scripts/lib/env.sh` gains `env_nvidia_backend_fallback()` and `env_all_env_python()` — the NVIDIA→llamacpp fallback and the all-backends conda-env scan were verbatim copies in `pdfs-to-epub.sh` and `launch-gui.sh` (three stanzas, one owner now; both scripts source the lib). (7) `pipeline.py`: `process_pdf()` composes the shared stage chain `(OcrStage, MetadataStage)` via `_make_ctx()` instead of re-implementing the OCR+metadata sequence inline (per-file paths can no longer drift from the stage-chain layouts); the now-unused `flat_md_path` import dropped. Tests: five hermetic `init_resume` tests (`tests/test_refactor_helpers.py`), one `_record_epub_state` test (`tests/test_gui_worker.py`); the full suite (450 tests) + [ruff](https://docs.astral.sh/ruff/) + mypy green at every step. Bugs found during the pass: B29–B31; improvement ideas: roadmap items 25–27 (both filed in the same session).
- Conda-env availability in `--check` (roadmap 24): `verify.probe_missing()` reported the conda env `missing` whenever `CONDA_DEFAULT_ENV` was unset — but the launchers exec the env python directly (no `conda activate`), so a healthy launcher-resolved env read as `[OPTIONAL] conda_env — missing` + exit 1. New `conda.find_env_python()` resolves the env via the launchers' conda-base scan (`envs/<env>/bin/python3`, home layouts then `conda info --base`); new `verify.conda_env_state()` classifies the env active (`CONDA_DEFAULT_ENV`) / available (resolves) / missing, and `probe_missing` reports `conda_env` missing only when neither holds. `--check` now prints `[INFO] conda_env — available (not active)` for a launcher-resolved env (informational — the exit code is driven solely by missing tools). `--verify`/`diff_environment` unchanged. Verified on the Mac mini (brew-cask conda → `_conda_base()` path) and the M1 Pro machine (home-layout conda → `_home_bases()` path): launcher/unset case → available-not-active + exit 0; active case → no false missing; full suite green on both. Tests: 9 hermetic tests in `tests/test_verify.py` (fake HOME with/without the env — `find_env_python`, `conda_env_state`, `probe_missing`, `--check` end-to-end). Docs: docs/setup-macos.md (`--check` expectations), docs/design.md §Requirements check.
- Session-start guide (2026-12-28): `docs/session-start.md` — prompt template for briefing a coding agent on a new task (task / machine / type / scope / done-when / push / verify-my-claims), three worked examples, session-mechanics machine gotchas (linked to the canonical docs, not restated), what-not-to-include, session hygiene. Committed rather than gitignored — project knowledge for every contributor and their agent. Pointers: `AGENTS.md` intro + README §Guides.
- OCR language handling (roadmap 19, verified — no behaviour change): `surya_ocr` has no language flag (confirmed via `--help` 2026-12-28); Surya 2.5 auto-detects 90+ languages (installed skill text). Full-sample verification — the English EcoFlow STREAM Microinverter manual (23 pages, `--force-ocr`, AMD RX 7900 XTX, 130 s): correct English recognition throughout, 0 low-confidence blocks of 222, spec tables intact; on the default path all 23 pages take the born-digital text layer (roadmap 18), so OCR — and hence language detection — is skipped entirely for born-digital PDFs. No real gap, so no per-PDF language override was added (only backends that accept a language flag would need one; the surya backend accepts none, and the pipeline never forwards `lang` to `backend.run` — it feeds the EPUB front matter only). `lang`-never-in-argv pinned in `tests/test_lang.py`; the OCR-subprocess fake moved to `tests/helpers.py` for reuse. Docs: docs/design.md §OCR backend abstraction (language-handling paragraph — canonical), docs/user-guide.md note (link), docs/roadmap.md item 19 removed (Section A decision recorded).

### Fixed
- B31 ("already converted" md-existence rule inconsistent): four sites counted any existing Markdown as converted — `pipeline.process_pdf`'s skip check, `pipeline.run_pipeline`'s pre-scan skip count and unconverted filter, and `pipeline.cli_main --list`'s `already_converted` count — while `progress.resolve_resume`/`reconcile_progress` and the CLI's own counts require non-empty (`md_exists_nonempty`). A zero-byte md (crash mid-write) was therefore skipped by `process_pdf`, and the CLI launched an EPUB-REBUILD from the empty markdown instead of re-OCRing. All four sites now use `md_exists_nonempty` — one rule everywhere: non-empty md = converted (docs/design.md resume semantics); a zero-byte md re-runs OCR. Docs synced in the same commit (design.md skip-rule statements + user-guide.md resume summary). Tests: `tests/test_ocr_backend.py` (zero-byte md re-OCRs via `process_pdf`), `tests/test_pipeline_run.py` (`run_pipeline` reprocesses it), `tests/test_pipeline_paths.py` (`cli_main --list` count). BUGS.md entry removed in the same commit.
- B30 (GUI `_repopulate_failed` hardcodes `preserve_folders=True`): the Failed-listing re-population validated stale failure records against the preserved layout regardless of the `preserve_folders` setting, while `ConversionWorker` places md/epub per the setting — with `preserve_folders: false` and a nested source PDF, a failure whose deliverables exist at the flat layout stayed listed at run start. The check now passes `bool(self.settings.get("preserve_folders", True))` to `deliverables_ok`, matching the worker's layout. Tests: `tests/test_gui_widgets.py` — stale failure dropped with flat-layout deliverables, kept without them. BUGS.md entry removed in the same commit.
- B29 (keep_markdown truthy parsing inconsistent between settings views): `settings.cli_settings_json` inlined a falsy-token rule (false/no/0/off → False, everything else → True) for `keep_markdown`, while `settings.validate_settings` coerces it through the canonical `check_bool` owner (truthy tokens true/yes/1/on; unparseable → False) — the two settings views disagreed on unparseable strings and non-bool truthy values. `cli_settings_json` now calls `_parse_bool` (the same owner as every other boolean key); the JSON view's unparseable-string result flips True→False to match validate_settings. Tests: `tests/test_settings.py` — both views pinned to the same rule across unparseable strings, falsy/truthy tokens, and the missing-key default. BUGS.md entry removed in the same commit.
- B28 (macOS bash 3.2 GUI launch abort): `launch-gui.sh`'s GUI execs used a bare `"${GUI_ARGS[@]}"` — bash < 4.4 under `set -u` treats an empty array as unbound, so any launch without `--` GUI args exited 1 with "unbound variable" under stock macOS bash (cron/LaunchAgent contexts included; the bare `./launch-gui.sh` launch was already affected before roadmap 23, and roadmap-23's CLI-args path makes the empty case common). Both exec sites now use the `${GUI_ARGS[@]+"${GUI_ARGS[@]}"}` empty-array-safe idiom already used for `BRIDGE_ARGS`/`FORWARD_ARGS`. Found during roadmap-23 verification on the M1 Pro machine (its shell tests pin a constrained PATH → /usr/bin/bash 3.2); BUGS.md entry recorded and removed in the same pass.
- B27 (macOS hardware probes returned unknown/0): `detect_cpu_model()` and `detect_ram_mb()` in `pdfs_to_epub/hardware.py` read `/proc/cpuinfo` and cgroup/`/proc/meminfo` — Linux-only — so macOS runs reported `unknown`/`0` in `--info`, the run summary, and benchmark `hw` fingerprints. Both probes are now platform-aware via `platform.detect_platform()`: macOS reads `sysctl machdep.cpu.brand_string` (CPU model) and `sysctl hw.memsize` (RAM, bytes → MB) through a new bounded `_sysctl()` helper (15 s timeout; degrades to `unknown`/`0` on failure); the Linux paths are unchanged. `platform.total_memory_mib()` now delegates on macOS too — its duplicated inline sysctl probe (unbounded) is gone; the probe lives in one place. Apple Silicon GPU reporting stays `unknown` (no sysctl key; outside the filed decision). Tests: hermetic sysctl/degradation/Linux-fallback tests in `tests/test_hardware.py`; macOS delegation tests in `tests/test_platform.py` updated. Docs: docs/design.md (hardware auto-detection + platform dispatch), docs/benchmarking.md §11 note. BUGS.md entry removed in the same commit.

### Docs
- Fleet table refresh (2026-12-28): verified-results + all-machine benchmark tables re-measured from the fleet (469 tests; the CUDA laptop added to the tables); benchmark rows merged — docs/testing.md, docs/benchmarking.md, benchmarks/history.jsonl.

## v3.3.1 — tagged v3.3.1 (main) (2026-12-28)

### Changed
- Release-readiness pass (2026-12-28): run before v3.3.1 per docs/releases.md §Release-readiness pass — docs audit (six-class checklist: names, numbers, structure claims, cross-doc consistency, dangling references, aspirational wording; one finding — a broken relative link in docs/releases.md — fixed in the same pass); bug sweep (0 open bugs; full suite 382 passed; integration 4 passed against real pandoc; B24/B25/B26 regression surfaces green); refactor/cohesion check (no new duplication; refactor-helper tests pass). Re-run after the fix: clean.
- Git-process formalisation (2026-12-28): "verify, don't assume" push rule — `docs/git-workflow.md` §After pushing (check the push's own exit status/rejection; verify the CI run via `gh` — `gh run watch --exit-status` / `gh run view --log-failed`; if red or failed, fix what is necessary, commit, push, re-check, iterate until green) + hard-gates bullet aligned ("agents never push" → push-when-asked + verify-and-fix-forward; agents never open PRs kept). `AGENTS.md` "Verify CI after pushing" rewritten as the explicit loop, pointing at the canonical home per §Docs maintenance.
- Docs-process formalisation (2026-12-28): session lessons written into the process docs. `AGENTS.md` §Docs maintenance — canonical-home rule (one canonical home per fact; summaries + links elsewhere; canonical home table for every doc surface), a six-class docs audit checklist (names, numbers, structure claims, cross-doc consistency, dangling references, aspirational wording — each verified against the code, never other docs), "doc drift is a bug" rule (→ BUGS.md §F), release-readiness pointer; git-workflow step 3 points at the checklist. `docs/releases.md` §Release-readiness pass — the iterative pre-release loop (docs audit → bug sweep → refactor pass → re-audit until clean), with the mechanical layer (guards + CI gate) noted as complementary; release flow gains an explicit prerequisite. `BUGS.md` — §F formalised as the home for doc-vs-code drift (entry format + same-commit fix rule); workflow gains the doc-drift bullet. `docs/roadmap.md` per-item cycle step 6 — canonical-home rule for the docs updates. `scripts/release.sh` — preflight plan prints a release-readiness reminder.
- Documentation pass (2026-12-28): concise, de-duplicated, code-verified docs. `README.md` rewritten — formal, optimistic tone; VRAM worker tiers corrected to the code (4–8→2, 8–12→4, 12–20→6, ≥20→8; the old "≥16 GB→8" was stale); `llama-server` reclassified optional (matches `_setup_report()`; needs it at OCR runtime — noted); conda env name fixed (`pdfs-to-epub`); project structure updated for the `gui/` package. `docs/design.md` — GUI section corrected to the `gui/` package structure (was described as a monolithic `pdfs-to-epub-gui.py`); CI facts include mypy; integration count corrected to 4; new subsystem entries (cover extraction, quality report, chapterization, calibre push, cleanup, `--watch`); CLI option table deduplicated against README (env-var mapping kept); internal restatements (output layout, precedence, settings dialog) collapsed to canonical sections + links. `docs/user-guide.md` — options table reduced to the common set with a README pointer; restated FAQ entries shortened; backend table env name + backend-seam wording aligned with code. `AGENTS.md` — "Dependency rules" → "Entry points"; Tests section trimmed (testing.md is canonical for test policy); project structure → README pointer; parallelism decision → design.md pointer. `docs/testing.md` — keep-policy made canonical there; dangling "kept anyway" reference removed; integration count fixed. `docs/conda-env-setup.md` + `docs/setup-macos.md` + `docs/user-guide.md` — launcher fallback behaviour corrected (sh launchers resolve + auto-create the `pdfs-to-epub` env; no `surya`-env fallback on Linux/macOS — it exists only in the Windows `.bat`; `.venv` is a `launch-gui.sh` last resort). `CONTRIBUTING.md` + `docs/git-workflow.md` — stale `stable:` commit prefix removed; dev-extra install; mypy added to the verify block. `docs/environment-locking.md` — "sub-commands" → "flags". `pdfs-to-epub-gui.py` — stale docstring fixed (no `lib/` dir; GUI is the `gui/` package).
- Security pass (2026-12-28): `docs/security.md` rewritten to match the code — trust-boundary map (source → sink → control), explicit type-validation rules (no pydantic dependency; explicit checks + mypy gate), accurate timeout inventory, accurate path-containment story; a per-change checklist added and wired into `AGENTS.md` ("every code change satisfies docs/security.md"). Audit-found fixes: `hardware.py` smi probes now carry `_PROBE_TIMEOUT_S = 15` (a hung probe previously stalled detection); `.gitignore` gains `.env*` (the docs claimed it; the entry did not exist). `tests/test_security.py` pins the mechanical rules (no `shell=True`, `yaml.safe_load` only, CI type + dependency-audit gates).
- Session-learning pass (2026-12-28): added `tests/test_docs_sync.py` — five mechanical drift guards pinning the drift classes found in the B16–B26 audit (README flags vs `cli.py`; design.md key list vs `settings.DEFAULTS`; launcher env names vs `constants.CONDA_ENV`; GUI help settings terms; CI toolchain vs `environment.lock`). AGENTS.md: verify-CI-after-push rule; docs-sync grep and verify-fixes-against-behaviour conventions. `docs/testing.md`: CI-only-surface note + "CI red but local green" troubleshooting (B26 diagnosis path). `docs/conda-env-setup.md`: `env_resolve_python` ordering troubleshooting.
- Release-process hardening (2026-12-28): `scripts/release.sh` — the gate now includes the integration suite (the pandoc → EPUB → epubcheck conformance surface that ships; skipped with a warning when pandoc is absent), and the release commit's `ci.yml` run is watched green **before** tagging (`release.yml` runs lint/type/tests but not epub-conformance, so a red CI could previously publish anyway — B26 lesson). `docs/releases.md` — automated flow vs manual fallback disambiguated; fix-forward path for failed steps documented; post-release `## Unreleased` consumption convention documented; semver criteria added (MINOR = user-visible capability, PATCH = fixes/docs/refactor/CI). `AGENTS.md` — release-commit prefix convention aligned with `release.sh` (`chore: release prep`; `stable:` is a v1.x relic).

## v3.3.0 — tagged v3.3.0 (main) (2026-12-28)

### Changed
- Git workflow — roadmap items and bug fixes each get their own working branch (`roadmap/<N>-<slug>` / `fix/B<N>-<slug>`), squash-merged into `main` when ready and deleted; other work unchanged (docs/git-workflow.md, AGENTS.md, BUGS.md, docs/roadmap.md, docs/releases.md).
- `AGENTS.md` — remote URL corrected to `https://github.com/vijinho/pdfs-to-epub.git` (HTTPS), matching the configured `origin` (was documented as SSH).
- `docs/roadmap.md` — Section B cleared per its lifecycle rule (removal = shipped): items 4–15 and 17 were implemented and verified (history in v3.0.0/v3.2.0 above); item 16 (memoized hardware probes) closed as moot — the probes are already `@cache`'d — and moved to Section A (out of scope) with its Decision line. Item 7 note: the fallback chain is tested as surya/unknown→exit-2/unavailable-warning; the `marker_single` backend does not exist in this codebase.
- `docs/roadmap.md` — added items 18–20 from the 2026-12-28 research pass: 18 born-digital text-layer fast path (5/10), 19 OCR language handling (4/10), 20 per-file timing + bench.py documented/tested (3/10).
- Code cohesion pass over the bug-fix-touched files (per docs/refactoring-guide.md, behaviour unchanged): `paths.epub_exists_nonempty` added and the inlined exists-and-non-empty checks replaced in `progress.py`/`gui/worker.py` (R1); `progress.deliverables_ok` made public and the GUI's failed-revalidation loop extracted into `gui/app.py::_repopulate_failed`, sharing the CLI's resume-time deliverable check (R2); duplicated comment removed from `_start_conversion` (R3); `launch-gui.bat` env-resolution blocks consolidated (R4).

### Fixed
- B15 — EPUB cover now embedded: pandoc 3.11's EPUB writer keys off `cover-image` metadata, not `cover`; the wrong key was silently ignored so every EPUB shipped cover-less despite the cover PNG being rendered beside the Markdown. Hermetic cmd-capture test (`test_epub.py`) + integration assertion on the built zip (`test_epub_integration.py`).
- B16 — `docs/design.md` settings key list corrected: `preserve_folders` now documented as `true` + honoured (was "false — legacy/ignored"); full key list audited against `settings.py` DEFAULTS/validate — `preserve_folders` was the only drift.
- B17 — `docs/refactoring-guide.md` refreshed to the current architecture: surya backend via the `ocr` registry, `gui/` package + thin GUI entry, current module list, updated invariants (`.progress.json` timestamps/epub_done, GUI public names), hardware-derived dpi/parallel note, project test commands, refactor-branch workflow.
- B18 — `ocr.py` module docstring corrected: dropped the false "legacy aliases" claim; `run` inputs now list `page_range`; the "add it to settings.py validation" step replaced with the reality that `_parse_backend` validates against `available_backends()` (registration suffices).
- B19 — legacy `surya` conda-env name drift fixed: `launch-gui.bat` now resolves `envs\pdfs-to-epub` first (legacy `envs\surya` kept as a guarded secondary fallback); `docs/conda-env-setup.md` and `docs/testing.md` aligned with `scripts/lib/env.sh` reality (macOS uses the `pdfs-to-epub` env; no legacy env fallback; `.venv` last-resort only in `launch-gui.sh`).
- B20 — README/user-guide flag documentation synced with `cli.py`: all missing flags documented (`--lang`, `--calibre`, `--setup`, `--info`, `--list-backends`, `--ocr-backend`, `--check`, `--cleanup`, `--cleanup-dry-run`, `--snapshot`, `--verify`, `--verify-restore`, `--lock`), README options table grouped (conversion / backends / environment / maintenance); the `--help` "debug info" claim corrected; tools pointer fixed (`--check`/`--setup`/`--info`); `--dpi` default corrected to auto-detected (96/192); the OCR-backend "settings-validation entry" step updated (validation is automatic via `available_backends()`); user-guide gained `--info`/`--check`/`--cleanup`/`--cleanup-dry-run` rows.
- B21 — `docs/benchmarking.md` §8 consistency: header now describes the actual run (4-PDF samples set, all pages); the contradictory "M1 is the slowest" note dropped (table data untouched); a pointer line records the pages 1-3 single-sample figures (CHANGELOG v3.1.0 §8).
- B22 — GUI help dialog (`gui/app.py` `_show_help()`) now lists the full settings surface (running hours, parallel workers, DPI, output folder, language, OCR backend, keep-markdown, preserve-folders, calibre push, strict-epub, fonts, theme, logs); the output-location line corrected to the `output`-subfolder default.
- B23 — CHANGELOG history gap recorded: the CI coverage floor was reduced 65→60 in 677a61f (2026-12-26, "ci: … set coverage gate to CI-measured floor") — sample/GPU-dependent tests are skipped on GitHub runners (`samples/` untracked), so the CI-measured floor (~61.6%) sits below the local ~67%; the gate was set just under the CI-measured floor and is to be raised deliberately once sample-independent tests close the gap (per the ci.yml comment).
- B24 — GUI help dialog EPUB placement line corrected: "EPUBs are saved next to the source PDF (or into an explicit output folder)" — matching `epub_path_for` (default: beside the source PDF; explicit output folder: inside it); the B22 edit had stated the output-folder default instead. README.md:191 verified correct (same rule) — unchanged.
- B25 — `docs/design.md` backend paragraph corrected: the `run` signature now includes `page_range` (matches the `OCRBackend` Protocol), and the "add-a-backend" step drops the obsolete "settings-validation entry" — validation is automatic via `_parse_backend`/`available_backends()` (consistent with the B18/B20 corrections).
- B26 — CI `epub-conformance` job now actually pins pandoc: the apt install (Ubuntu resolute ships 3.7.0.2, whose EPUB writer lacks `<meta name="cover">`/cover-image properties and falls `xml:lang` back to the runner locale) is replaced by the official release tarball at the `environment.lock` version (parsed with awk; bin dir on `$GITHUB_PATH`). The job's "pinned to environment.lock" comment is now true; every push since the B15 integration test landed had failed `test_cover_embedded_in_epub`. Verified locally by simulating the install (release tarball on PATH → integration suite 4/4).

### Docs
- docs/roadmap.md: maintainer decisions recorded on items 18–20 (confirmed-by-maintainer Decision lines) — item 18 implements as recorded (hybrid PDFs: text pages use the layer, image pages OCR'd); item 19 verify-then-decide on the Dutch sample; item 20 option 1 recorded (per-file durations + `--benchmark` + `--bench-report`, `bench.py` kept as the N-iteration harness), tag bumped 3/10 → 5/10 on material scope change.

## v3.2.0 — tagged v3.2.0 (main) (2026-12-28)

### Changed
- `save_settings()` omits auto-derived `parallel`/`dpi` keys when they equal the hardware-detected value — settings.yml never goes stale (roadmap 17).
- Hardware-derived OCR tuning: `auto_parallel` GPU tiers 8/6/4/2/1 (≥20 GB/≥12 GB/≥8 GB/≥4 GB/<4 GB) and macOS unified-memory tiers 1/5/3 (M1 ≤9c / M1 Pro 10c / M6 ≥11c; Linux CPU-only unchanged); `auto_dpi` is 192 for ≥16 GB VRAM or macOS ≥24 GB RAM, else 96; the settings/pipeline/surya_worker default dpi is now hardware-derived (`--dpi` stays an explicit override) and the GUI dpi dropdown carries 192. docs/surya.md gains the concurrency/DPI tier table; design.md key list (`dpi` auto-detected 96/192), settings.md, settings.yml example, and GUI help text synced.

### Fixed
- B12 — `IMAGE_DPI_HIGHRES` env var now honored in the CLI (previously documented but ignored).
- B14 — removed stale `DEFAULT_DPI` constant and `DEFAULTS["dpi"]` static value; `default_settings()` is the single auto-detection entry point.

## v3.1.0 — tagged v3.1.0 (main) (2026-12-28)

### Added
- `docs/benchmarking.md` §8: all-machine SN10HR1B Datasheet_EN.pdf test-run table (pages 1-3, window off, 2026-12-28) — AMD host 11.7 s, CUDA laptop 12.8 s, M1 machine 93.1 s, M1 Pro machine 19.7 s, Mac mini 27.8 s; hardware specs inline.
- CLI run-summary table for benchmarking: a copy/paste-ready results table printed at the end of a completed run (machine, sample, pages, converted/failed/epub failures, wall time, backend, GPU, backend lib), and a matching `summary` key inside the `--json` payload; wall time is captured at the start of the processing path and reported in seconds (`_run_summary()` / `_markdown_summary()`). Dry-run prints the table; the summary is omitted on interrupted (exit-130) runs. Pinned by tests/test_summary.py.
- `--info` hardware table + GPU-not-enabled warning: `--info` detects OS, architecture, CPU, RAM, GPU (vendor/name/VRAM) and whether the GPU backend lib is present — printed as the hardware-profiles table (or JSON with `--json`). New `hardware.py` probes (`detect_arch()`, `gpu_backend_lib()`/`gpu_enabled()`) with a depth-capped, vendor-matched ggml search (mirrors env.sh maxdepth 6) so a stray CUDA lib does not shadow the real ROCm/Metal backend. A stderr warning fires when a GPU is detected but unusable (missing vendor-matched ggml backend lib), noting that CPU will be used for inference. 22 new tests (tests/test_info.py + test_gpu_warning.py).
- Advisory GPU acceleration check in `setup.sh`: `env_check_gpu` reports the ggml backend lib in use (Metal/CUDA/ROCm/HIP) and warns with install hints when the backend is missing or absent. Advisory only — setup never hard-fails on GPU state.

### Changed
- `docs/testing.md`: verified test results refreshed to 2026-12-28 — full pytest suite + ONKYO sample conversion per machine (AMD host / CUDA laptop 368 passed; M1 / M1 Pro / Mac mini 367 passed, 1 skipped) — replacing the 2026-12-27 table.
- Canonical conda env name `pdfs-to-epub`: all source, launchers, docs, and test fixtures now use `pdfs-to-epub` as the env name (was `surya`); the OCR backend name `surya` is unchanged.

### Fixed
- macOS symlinked system roots: `_is_system` now resolves SYSTEM_DIRS per call so `/etc → /private/etc`-style macOS symlinks are refused correctly (was Linux-only), and `Path.resolve()` on the inbound path makes the workspace exception match `/private/usr/local/src` as well as `/usr/local/src`; Linux-assuming tests (host-fact/platform/setup-json) and bare-`python3` shelling now behave on any host.
- macOS setup + conda resolution: `setup.sh` detects darwin (brew pandoc hint, `launch-gui.command` next step, surya-env/.venv notes); `--check` no longer falls back to a broken `.venv` (dangling `bin/python` symlink); the launchers resolve the conda base via `conda info --base` (brew-cask [miniconda](https://docs.conda.io/en/latest/miniconda.html) installs to `/opt/homebrew/Caskroom/miniconda/base` — prefix scanning alone missed it and `--check` fell back to python3); bare `~/.conda` dirs (ToS tokens) that shadow real installs are ignored; the Metal ggml lib search covers `/opt/homebrew/Cellar`. Verified macOS setup 2026-12-27 on M1 Pro (README platform support); docs/setup-macos.md rewritten as the macOS-only delta.
- vllm/docker GPU fallback in both launchers: availability now checks for `nvidia-ctk` before treating docker [vllm](https://github.com/vllm-project/vllm) as usable, and falls back to llamacpp when docker has no NVIDIA runtime.

### Docs
- Inference-backend troubleshooting (docs/conda-env-setup.md): vllm/docker death, CPU-only ggml, stale llama-server, VRAM contention, lock files. GPU-acceleration section for the llamacpp backend. macOS docs: conda activation trap, first-run OCR cold start, CLI output layout, Mac mini setup, bare `~/.conda` shadowing fix + Metal GPU path. README recommends [Homebrew](https://brew.sh) on Macs and x86 PCs (compatibility, reproducibility). docs/testing.md gains per-machine hardware profiles + verified results table (352/352 Linux, 351+1 skip Macs, conversion times) and conda-env-setup/setup-macos gain troubleshooting entries (pytest-qt/offscreen, macOS /private system-root refusals, missing samples/, crop-tolerance).

## v3.0.0 — tagged v3.0.0 (main) (2026-12-27)

### Added
- Roadmap 4: `--check` probe-only mode wired into CLI + `launch-gui.sh --check` (verify tools, print missing, exit 1).
- Roadmap 5: `reconcile_progress()` — single pass reconciling md/epub existence into progress, reused by CLI and GUI resume paths.
- Roadmap 6: `--json` failures carry numeric `code` (0 success / 1 OCR / 2 EPUB / 3 skipped) alongside the human-readable message.
- Roadmap 7: `--backend`/`--ocr-backend` flag persists the chosen backend into `settings.yml` (single `ocr_backend` key; rest of file preserved); fallback-chain test for unknown/unavailable/available backends.
- Roadmap 8: per-source-tree cover-image cache in `pipeline.py` (`cover_for()`), reused by the GUI.
- Roadmap 9: `progress.prune_stale()` — stale-entry sweep at run start.
- Roadmap 10: CLI/GUI worker drain joins threads and flushes `.progress.json` on Ctrl-C drain.
- Roadmap 11: `settings.migrate_settings()` + `docs/settings.md` schema table.
- Roadmap 12: GUI split into `gui/` package (themes/fonts/worker/settings_panel/widgets/app); thin `pdfs-to-epub-gui.py` entry re-exports same public names.
- Roadmap 13: `cleanup.py` — `.tmp`/locks/stray-progress sweep with `--dry-run`.
- Roadmap 14: `bench.py` + `benchmarks/history.jsonl` — benchmark suite.
- Roadmap 15: static-asset test + `docker run --rm <img> --check` smoke path.
- `docs/security.md` — security audit rules (validation/escaping, secrets, file-system, deps, logging, subprocess, OCR content); referenced from AGENTS.md and README.md.
- `.progress.json` `epub_done` key — source of truth for EPUB build outcomes (key present = built, absent = legacy fallback); CLI and GUI record it, `resolve_resume` skips on it (absent = fall back to md+epub existence).
- `preserve_folders` setting (default True = preserved source-layout) wired through `paths.py`/`pipeline.py` (CLI + GUI): False = flat `<output>/<stem>/<stem>.md` layout. GUI "Preserve folder structure" checkbox; flat-layout GUI test.
- `epub_jobs.wait_with_progress()` — shared EPUB wait loop (on_done callback, `kill_on_cancel` for the GUI Cancel path); CLI and GUI both use it.
- `progress.resolve_resume()` — single resume-time deliverable-check owner (done_skip/rebuild) consumed by the CLI; `hardware.parallel_default()` — single hardware-derived worker-count entry point used by ocr/settings/pipeline; `epub_jobs.launch_epub_job()` — shared skip-on-exists EPUB spawn now used by the CLI (incl. retry path) and the GUI.
- CLI `--list-backends` (list registered backends + availability + default; `--json` for machines) and `--ocr-backend NAME` (override the backend for a single run) — re-added for scriptability; both are read-only/selection knobs, not registry changes.
- Unlimited OCR backend (`unlimited_ocr`): Baidu's `baidu/Unlimited-OCR` in the OCR stage — multi-page documents parsed in one `infer_multi` request (cross-page context), single pages via `infer`, per-page fallback when the model lacks `infer_multi`; GPU-only (torch + transformers, bf16), model cached per process, `UNLIMITED_OCR_MODEL` env var selects the model (e.g. `baidu/Unlimited-OCR-2`); serial inference (no `--parallel`). Registered in `ocr.py` defaults; shows up in the GUI backend dropdown and settings validation; 9 contract tests in tests/test_unlimited_ocr.py — added then removed in the same cycle (see Removed).
- Docker distribution: Dockerfile + compose file for headless CLI runs.
- Parallel OCR work queue bounded by `--parallel` — the CLI converts multiple PDFs concurrently.
- `--watch` live-progress TUI for CLI runs.
- CI epubcheck conformance job — validates the pandoc → EPUB → epubcheck surface in CI.
- CI coverage floor enforced at 65% (the same-day reduction to 60 is recorded under v3.3.0's B23).
- pytest-qt GUI widget tests: the real MainWindow/SettingsDialog driven offscreen via qtbot + QTest (objectName-tagged widgets).

### Changed
- PySide6 pin bumped 6.6.3.1 → 6.12.1 (6.6.3.1 stubs incompatible with mypy 2.x); `requirements-lock.txt` regenerated.
- GUI entry `pdfs-to-epub-gui.py` split into `gui/` package (internal refactor; entry file unchanged in behavior).
- mypy wired into the gates: mypy config in `pyproject.toml` (strict-ish defaults, GUI attr-defined off) and 38 pre-existing type errors fixed across progress/verify/conda/surya_worker/settings/epub/run_lock/viewer/cli (Path|None narrowing, shadowing, float/int) plus GUI annotation fixes; PySide6 enum access silenced via per-module override; the monolith override extended to the `gui/` package.
- Settings file renamed `settings.yaml` → `settings.yml` (user-visible filename change).

### Fixed
- `verify.py`: dict-extractor `_tool_version` shadowed by the path-based one — `probe_environment()` crashed (TypeError) and `--snapshot`/`--verify` broke; renamed to `_extract_version`.
- `cli.py`: `--json` output corrupted by `_wait_for_window` raw prints; `--window` pagination now silenced with `--json`.
- `pipeline.py`: `--pdf` single-file path dropped `ram_mb` from `auto_parallel` — low-RAM scaling was silently skipped; now passes `detect_ram_mb()`.
- `setup.sh`: pandoc now a hard requirement (fail fast with a clear message) instead of an advisory note that failed the Step-4 check anyway.
- `launch-gui.sh`: unknown flags rejected (exit 2) and at most one enforce flag allowed (was silently forwarding to the GUI / relying on last-wins MODE overwrite).
- `pdfs-to-epub.sh`: explicit error + exit 1 when ensure-env fails (was a silent exit under `set -e`).
- `scripts/release.sh`: guard for missing `.venv` tools (ruff/python) with a readable message.
- `.github/workflows/release.yml`: coverage floor aligned with CI (50 → 60).
- `tests/helpers.py`: `fake_backend.run` now records `page_range` in the call tuple; `tests/test_pages.py`: removed vacuous `assert True`.
- `epub_jobs.py`: timed-out EPUB jobs are now killed and reaped unconditionally (no `kill_on_timeout` flag) — no hung-job leak regardless of caller.
- Review-pass fixes (2026-12-26): GUI Settings dialog defaulted `running_hours_enabled` to True (contradicting the shared DEFAULTS and README) — now defaults False; already-built EPUBs were recorded as failures (phantom "EPUB build failed" records, miscounted conversions) — skipped builds now count as done; `run_full_pipeline` raised an uncaught `ValueError` from `md_file.relative_to()` for out-of-tree layouts — now falls back to the absolute path; unclosed `pypdfium2.PdfDocument` on success paths (cover/easyocr_worker/surya_worker/cli page-count) — closed; `EpubJobTracker.wait_all` reported -1 for a job that exited 0 after the deadline — now reports the real exit code; easyocr left an empty output dir on reader-init failure — the dir is created after init.

### Removed
- Dead `kill_on_timeout` parameter on `EpubJobTracker` (always kill+reap now); `tests/test_stubs.py` (23 vacuous skip-stubs).
- `easyocr` and `unlimited_ocr` OCR backends removed (BREAKING): both are below the quality bar for the product. The backend-registry seam (`register_backend` / `get_backend` / `available_backends` / settings validation) stays so future engines can still be added, but surya is now the only registered built-in; stale `--ocr-backend`/settings names fail fast with a clear error instead of silently running a low-quality backend. Docs swept (README, design.md, user-guide, conda-env-setup, benchmarking, testing; docs/amd-gpu-rocm.md removed).

### Docs
- New guides: docs/environment-locking.md (environment snapshot/verify workflow) and docs/dependency-updates.md (dependency-refresh workflow).

## v2.2.2 — tagged v2.2.2 (main) (2026-12-26)

### Added
- `scripts/release.sh` — one-command automated release: preflight (on main, no uncommitted tracked changes, non-empty `## Unreleased`, tag `v<next>` absent) → bump `pyproject.toml` → rename the CHANGELOG section → ruff+pytest gate → commit/tag/push → `gh run watch` (gh optional, best-effort; the tag push is the hard trigger) → PyPI HTTP-200 check → GitHub release object. `--dry-run` runs every preflight/computation and prints the plan without mutating. `docs/releases.md` documents the flow; release is now one command instead of 4 manual steps.

### Fixed
- `scripts/release.sh`: never prepend the Homebrew bin dir to PATH — `/home/linuxbrew/.linuxbrew/bin` shadows the system `python3` and broke the subprocess-based version test; `gh` is now invoked by absolute path. Gates now run on the clean tree before any mutation, so a failed gate no longer leaves `pyproject.toml`/`CHANGELOG.md` half-updated (the earlier run left both mutated).

## v2.2.1 — tagged v2.2.1 (main) (2026-12-26)

### Fixed
- Bare `pip install pdfs-to-epub` (no extras) crashed at import time: `cover.py`/`metadata.py` imported pypdfium2 at module top level while pypdfium2 is an optional extra (`metadata`); the console script's import chain (cli → cover) required it, so a clean install failed immediately. Both now lazy-import inside the function that renders/extracts. Regression test in `tests/test_imports.py`.

## v2.2.0 — tagged v2.2.0 (main) (2026-12-26)

### Added
- `--pages <range>` (1-indexed, inclusive, e.g. `1-50,83`) — restricts OCR to the given pages via surya_ocr's 0-indexed `--page_range`; validated against each PDF's page count; OCR results are re-mapped to original page numbers afterwards so images/quality report/Markdown stay correct. Threaded cli → pipeline → OCR-backend protocol → surya_worker (and easyocr_worker); new `tests/test_pages.py`; docs (design/user-guide/roadmap) updated.
- Release workflow (`.github/workflows/release.yml`): pushing a `v*` tag runs the full suite (ruff + coverage floor, headless Qt), checks tag == `pyproject.toml` version, builds wheel+sdist (`twine check`), and publishes to PyPI via trusted publishing (OIDC `id-token: write`, no stored token). `docs/releases.md` updated with the publish step, one-time trusted-publisher setup, and a manual fallback.

### Changed
- Refactor: the page re-mapping inside `surya_worker.run_surya_single` extracted into `_remap_page_numbers` with its own tests; README gains a `--pages` row.
- CI: restored the lockfile flow — `pip-audit -r requirements-lock.txt` before install, then `pip install -r requirements-lock.txt && pip install -e . --no-deps` (was `pip install -e ".[dev,metadata,gui]"`); stale gitignored SURYA-POST-UPGRADE.md dropped.
- `pyproject.toml`: SPDX license metadata (`license = "MIT"` + `license-files`), dropped the deprecated `License ::` classifier, `setuptools>=77` in build requires — wheel builds clean. `docs/roadmap.md` leaned down (round labels/empty sections dropped, format spec moved to AGENTS.md, Section A gains streaming-OCR/Windows/DRM as by-design, Section B reseeded with PyPI/Docker/`--pages`, implemented items removed).
- README: Internals + Design reference sections merged away (Guides carries the design.md link); llama-server step shows the llama.cpp build URL; CLI llama-server hint points at llama.cpp docs (SURYA-UPGRADE.md deleted). Windows contradiction fixed — unsupported per roadmap Section A (was "experimental, stubbed"); `llama-server` install line added; Guides links roadmap/BUGS/design/testing/user-guide; "What you get" trimmed to 5 differentiating points; "Running multiple instances" detail moved to docs/design.md; the Surya 2→2.5 one-liner dropped; quick-start note + tone asides trimmed. Comparison matrix gains five honest capability rows (EPUBCheck gate, watch/inbox mode, verification depth, excerpt/page-window, per-book report — ❌/⚠️ where alternatives score ✅) plus a Hardware requirements section (min/recommended GPU, VRAM tiers 8/4/2 workers, RAM floors, CPU cap, per-platform notes); the Translation ❌ is explained inline as a deliberate out-of-scope workload with the two-step pipeline.
- AGENTS.md/CONTRIBUTING.md: `gh` preferred over `git` for GitHub remote work; read-only `gh` rule (`gh pr view`/`issue view`/`run list`/`release list`; `gh pr create` the one write; agents don't open PRs); push-allowed rule (commits local by default; `gh`/`git push` when asked) with the `gh` path documented (`/home/linuxbrew/.linuxbrew/bin/gh`, not on PATH); "ready" definition; serial-PDF decision moved to Design reference. docs/ brought up to date: testing.md snapshot (293 passed, 23 skipped, ~66% coverage; platform 31 tests; easyocr/bug_fixes/script-test rows), design.md (CI = lockfile+pip-audit, integration marker populated, easyocr backend registered), user-guide.md (`--lang`/`--calibre`/`--setup`/`--verify` rows; OCR backend in GUI settings).

### Fixed (CI)
- `actions/checkout` failed on every push ("couldn't find remote ref <sha>") — the repo is a SHA-256 object-format repo but the runner's fresh `git init` defaults to SHA-1; CI now sets `init.defaultObjectFormat=sha256` before checkout (verified locally with a fresh sha256 init + depth-1 SHA fetch).
- Test collection failed with 26 `ModuleNotFoundError`s — CI installed only `[dev]` while tests import pypdfium2 (`metadata`) and PySide6 (`gui`); now installs `[dev,metadata,gui]`.
- PySide6 import crashed headless runners (libEGL/libQt6 loaded at module import); CI installs the Qt runtime libs (libegl1, libgl1, libxkbcommon0, libxcb-cursor0, libxcb-xinerama0, libxcb-render-util0, libfontconfig1, libdbus-1-3) and runs with `QT_QPA_PLATFORM=offscreen`.

## v2.1.0 — tagged v2.1.0 (main) (2026-12-26)

### Added
- PyPI publish (event, not a commit — recorded post-hoc; the entry was moved from `## Unreleased` into this section by a71cdeb): `pdfs-to-epub` 2.1.0 uploaded manually via twine (wheel + sdist, twine check PASSED).
- Per-output-dir run lock — new `pdfs_to_epub/run_lock.py`: a non-blocking flock on `<output_dir>/.run.lock` held for the whole run. Multiple CLI/GUI instances were racing on the same output folder (re-converting the same PDFs, double calibre-adding). CLI exits 1 with a clear message; GUI warns and aborts; `--dry-run` is not locked; different folders still run concurrently (cross-folder GPU/RAM contention documented as unguarded).
- `.progress.json` v2 timestamps: `created_at` on first pending, `finished_at` on done/failed, cleared on re-pending; `load_timestamps()` + `stale_done_keys()` helpers — CLI and GUI treat done-marked-without-`finished_at` as untracked (with a warning), including corrupt progress files.
- easyocr OCR backend — new `pdfs_to_epub/easyocr_worker.py` wired behind the OCR registry (`ocr_backend: easyocr`); surya remains the default. Optional dependency: `is_available()` is False and `run()` returns None when easyocr is not installed. `tests/test_easyocr.py` (8 tests: availability, missing-pdf, Reader init failure, happy path, low-confidence filter, progress callback) + launcher `.bat`/`.command` smoke test.
- Entry validation — new `pdfs_to_epub/validation.py`: the CLI validates `check_dpi`/`parallel`/`lang`/`resolve_existing_file` at entry.
- CI: GitHub Actions workflow — `ruff check .` + pytest with `--cov-fail-under=50` on push/PR.
- CLI: failed background EPUB jobs are requeued with exponential backoff (10s/20s/40s, max 3 attempts, `[EPUB-RETRY]` logging) instead of being left unbuilt (B7).
- GUI: compact settings editor pane (✎ YAML button; collapsible pane with Save/Reload; YAML validated before saving).
- Roadmap C1–C8 landed: C1 lang note (docs: `lang` feeds the EPUB language tag only — surya ignores it, easyocr passes it to its Reader; GUI warns at conversion start on surya + non-English); C2 cleanup deletes `results.json`/`quality.json` sidecars alongside the `.md`; C3 GUI worker emits `epub_outcome` per file with green/red list items; C4 surya missing-`image_bbox` warning once per run (not per page); C5 Re-queue/Add/Clear disabled while converting; C6 `--json` per_pdf entries carry an `epub` field (built/skipped/failed/pending); C8 launcher smoke test asserts per-platform command + file existence.

### Changed
- `run_full_pipeline` facade: `epub_error` surfaced in the result dict and `success` flips to False on EPUB failure (metadata injection failure stays tolerated, surfaced as `metadata_error`); contract test updated.
- Covers are namespaced per-stem (`cover-<stem>.png`) — same-stem sources never collide; user-guide notes the migration (stale `cover.png` ignored, manual cleanup).
- `make_epub` skip gate also requires a non-empty input `.md`; stale/zero-byte EPUBs count as non-done and are rebuilt.
- CLI `_per_pdf_with_epub`: explicit `epub-rebuilt` branch (same outcome mapping as converted files).
- GUI EPUB-REBUILD branch emits `file_started`/`file_done` (elapsed + idx) symmetrically with the re-run path; per-file ETA/bar now covers rebuild files.
- CLI window/display strings print exclusive-end semantics (`00:00–07:00`, not `00:00–06:59`).
- `_first_heading` regex anchored — orphaned/markup-leading lines (hoisted `<span id="page-N-M">`) are skipped, real headings only.
- `toc.py` chapterize uses a position dict instead of O(n²) `order.index`.
- bbox-scale fallback removed: missing `image_bbox` logs a warning and skips block-image render for that page (the `dpi/96.0` guess was unverified and wrong at non-96 DPI; surya always emits `image_bbox`).
- B1: GUI flat-mode layout namespaced by source-relative parent (`<output>/<rel>/<stem>/<stem>.md`, same as the CLI) — same-stem PDFs in different subfolders no longer collide; the `preserve_folders` checkbox and `_preserve_folders` no-op removed (layout always namespaced; settings key kept for backward compatibility).
- B2: CLI and GUI regenerate the EPUB when the Markdown exists but the EPUB is missing/stale, keeping OCR skipped; skip only when md AND non-empty EPUB exist.
- B3: cleanup deletes only md-owned `<stem>` folders and never rmdirs pre-existing empty parents.
- Docs discipline restored: tick+remove in the same commit — ticked items removed from BUGS.md/roadmap.md (done history lives in CHANGELOG.md); roadmap keeps Section A + the single pending item; `[toc]` only in long markdown files (~60+ lines).

### Fixed
- ruff: 13 pre-existing lint errors fixed (import sorting across `cli.py`/`pdfs-to-epub-gui.py`/`progress.py`/tests, `cover.py` E402, `cli.py` B007 unused loop var).
- Bug-audit pass: `cli.main()` exits 1 when any OCR/EPUB step failed (was always 0); `explicit_output` defaults to False so GUI/`__main__` callers get EPUBs next to the source PDF instead of silently in the output folder (`pipeline.__main__` default resolved as `<source>/output`, no more cwd default); `run_full_pipeline` propagates `metadata_error` (was swallowed, unlike `process_pdf`); `EpubJobTracker.wait_all()` returns insertion order, not poll order; pandoc retry classifier reads stdout+stderr (stdout-only errors no longer waste 15s of backoff); `inject_metadata` refreshes the `meta.json` sidecar even when front matter already exists; Calibre integration requires `calibredb` specifically (the `calibre` GUI launcher doesn't support `add` with a library path); `no_epubs` test helper returns rc=0 poll semantics.
- Bug-hunt round (CLI/library): Calibre push builds final outcomes from the post-retry `epub_status` map (rebuilt-via-retry EPUBs are pushed); dry-run per_pdf entries report `epub: "pending"` (were false-positive "built"); `--dry-run` no longer writes a `pending` status to `.progress.json`; `main()` resets `_stop_requested` at entry; nested-subfolder PDFs pass the source-relative output dir to the OCR backend (was writing flat `<output>/<stem>/` while metadata/EPUB used the nested path — empty EPUBs for subfolder sources); `_is_system()` no longer exempts any path with a `src` ancestor (workspace exception only under `~/src` or `/usr/local/src`); `run_single_pdf`/`run_full_pipeline` catch any stage exception (not just `_OcrFailed`) and return a failure result; EPUB parent mkdir failure handled; cover non-3-channel renders log a warning instead of silently returning None.
- Bug-hunt round (hardware/epub_jobs/surya/easyocr/toc/hardware/calibre/platform/progress/settings): `detect_vram_mb` falls through to rocm/amdsmi when nvidia-smi is present-but-broken (was returning 0); `detect_gpu_vendor_and_name()` reports `("nvidia", "NVIDIA GPU")` for nvcc-only/name-probe-failure boxes (was `("unknown","unknown")`, breaking GPU-drift detection); `auto_parallel()` uses ram_mb for CPU-only systems; timed-out EPUB jobs are killed and reaped (no zombies); surya_worker hoists `bytes(bitmap.buffer)` out of the row loop, tags-strip regex handles self-closing tags (`<br/>`, `<hr/>`), image embeds keyed by `(page, ordinal)` so same-reading_order blocks don't overwrite each other, timeout path no longer double-appends/drains stdout; missing-`image_bbox` warning once per run; easyocr_worker honors the `lang` parameter and passes a contiguous RGB view to readtext; toc no longer rewrites headings inside fenced code blocks; `calibre_available(library=...)` requires a real directory and honors the argument; platform windows `launcher_command()` returns `./launch-gui.bat` like every other platform; `ProgressStore.save()` merges into on-disk state under lock and only overwrites keys actually mutated (dirty set) — other writers' flips are no longer clobbered; `_atomic_save` logs failures at warning level; settings alias-normalizes verbatim `ocr_backend` overrides (`marker` → `surya`).
- Bug-hunt round (GUI): `_make_epub` reports launch success; `pending_done` only tracks launched jobs; failed EPUB builds no longer count as converted and set status `failed` (was silently marked `done`); the outcomes loop emits `failed` to the UI for EPUB build failures; Re-queue re-enables at run end via force flag; failed-list revalidation requires non-empty md+epub and re-checks existence on repopulate; `_start_conversion` catches any exception from output-dir resolution; normal-branch launch failure decrements converted, increments failed, emits epub_outcome/failed; ETA uses the cumulative done count (carried through the `file_done` signal) instead of the per-file index; the ETA label no-ops on a prefix the format fn never emits (fixed); GUI common-ancestor validation and symlink-safe folder add carried from the v2.0.0 pass.
- Regression tests for B1/B2/B3 in `tests/test_bug_fixes.py`; roadmap items 7–9 (landed) removed.

## v2.0.0 — tagged v2.0.0 (main) (2026-12-25)

The major release: the OCR engine switched from the marker_single dependency to a native Surya 2.5 backend (commit 26c7be6, a 76-file squash of the SURYA branch), plus the 2.0 breaking-CLI changes and a 22-bug fix pass (B1–B22, one commit each). 37 commits since v1.6.0; release state per the squash commit message: 276 passed, 23 skipped, ruff clean.

### Removed
- Marker backend — `pdfs_to_epub/marker.py` (369 lines) deleted; `MarkerBackend` → `SuryaBackend` (registered name `surya`, now the default; legacy `marker` aliased via `_ALIASES` in `ocr.py` + settings validation, so existing settings.yaml keep working). `run_marker_single` → `run_surya_single`; `marker_single_path`/`ensure_marker_single` aliases removed (replaced by `surya_ocr_path`/`ensure_surya_ocr`). The `marker-pdf` dependency was never in requirements/pyproject (it lived only in the conda env), so there was nothing to remove from the manifests.
- CLI `--output` flag (positional `output_dir` is the single source) and `--ocr-backend` flag (backend chosen via the `ocr_backend` settings key; the OCRBackend registry and `register_backend()` remain for future backends).
- CLI `--window economy7` — removed as redundant with `--window default` per the commit message; note the code at removal had economy7 = 00:00–07:59 (8h) vs default 00:00–06:59 (7h), so "both 00:00–06:59" (old entry) was inaccurate. `off`/`none` and `default` remain.
- Dead `detector_batch_size` threading through `run_surya_single`/`SuryaBackend.run`/`process_batch`, the `DETECTOR_BATCH_SIZE` env var, `--detector-batch-size`, and `auto_batch_size()` — Surya 2.5 has no detector batching.

### Added
- **Surya 2.5 native backend** — new `pdfs_to_epub/surya_worker.py` (508 lines). Before: `marker.py` shelled out to `marker_single` (marker-pdf stack) in the conda env `markerpdf` and took the Markdown marker produced. After: shells out to `surya_ocr` (Surya 2.5) with `--output_dir`, which lands `<output_dir>/<stem>/results.json`; the Markdown is generated in-process from results.json — blocks sorted by `reading_order`, text/headings cleaned via `_clean_block_html` (surya's own `surya.inference.parsers.clean_block_html` when importable, tag-strip fallback otherwise; inline tags filtered to `b`/`i`/`em`/`strong`/`sup`/`sub`, everything else stripped), tables/math passed through verbatim, skipped/error blocks dropped. Image blocks are cropped from page renders with pypdfium2 (no PIL/numpy) calibrated to the page's `image_bbox` and written as `images/p<page>_<order>.png`. The `ocr.py` backend interface is unchanged; `conda.py`/`verify.py` probe `surya_ocr`/`surya-ocr`.
- Conda env rename `markerpdf` → `surya` (verified in the diff: `conda.py` `CONDA_ENV`, `ensure_marker_env` → `ensure_surya_env`); the env must be recreated (`conda create -y -n surya python=3.12 && pip install surya-ocr pypdfium2`); launchers, docs, README, `environment.lock`, and settings updated.
- Post-upgrade improvements (recorded decisions 2026-12-25, in the squash): A1 table/math passthrough verified end-to-end (test added); A2 inline-formatting whitelist (parser + fallback); A3 reading-order regression tests (`tests/test_surya_parsing.py`); B1 chapter/TOC — `toc.py` chapterize keeps the N most frequent headings as chapters, demoting the rest to sub-headings, wired into `make_epub`; B2 quality report — per-block confidence aggregated to `<output>/<stem>/quality.json` (threshold 0.80, no CLI flag); B3 cover image — first page rendered via pypdfium2, EPUB cover via `cover` metadata, wired into EpubStage + CLI/GUI background jobs; C1 multi-language — `--lang` CLI flag + settings `lang` key → front-matter `lang:` (EPUB metadata) + GUI language field (surya_ocr has no language flag — backend-detected, documented no-op); C2 EPUB 3.3 accessibility verified — pandoc 3.11 emits schema:accessMode/accessibilityFeature/accessibilityHazard + DC metadata in the OPF (integration test added); C3 Calibre integration — `--calibre` flag + settings key; new `calibre.py` pushes finished EPUBs via calibredb/calibre CLI (no Calibre installed → graceful False); D4 Apple Silicon path documented in README (brew miniconda, llama.cpp Metal, brew pandoc/epubcheck, platform dispatch; docs-only, no `--platform` flag).
- Environment auto-setup: `launch-gui.sh` auto-detects and auto-fixes via new `scripts/ensure-env.sh` + shared `scripts/lib/env.sh` — creates the `surya` conda env (python 3.12) and ensures PyYAML/pypdfium2/PySide6 + surya_ocr/pandoc when missing; `--check` (report only) and `--no-install` (report + manual steps) flags. New `setup.sh` — plain-language one-time setup for non-programmers (tool checks, env creation, package install, verification) calling the same shared library; `pdfs-to-epub.sh` resolves the env through it instead of inline activation logic.
- `scripts/gui-smoke.sh` + GUI smoke test + setup-script tests (`tests/test_setup_scripts.py`, `tests/test_setup_scripts_isolated.py`).
- Shared orchestration layer: `window_hours.py` (`in_window`/`seconds_until_open`/`settings_bounds`), `epub_jobs.py` (`make_epub_job` + `EpubJobTracker` — ordered `wait_all()`, timeout→-1), `conda.ensure_surya_env()` — CLI and GUI delegate to them; PySide6 shell untouched. 24 hermetic tests.
- Progress writes are single locked+atomic (flock + tmp rename) (A6); launchers exec the env python explicitly (A10); GUI flat-mode md path routes through `md_path_for` (A1).

### Changed
- CLI defaults: `--parallel 0` = auto via `hardware.auto_parallel()`; `IMAGE_DPI_HIGHRES` replaces the old `SURYA_*_DPI` trio (B8 routed auto-detection through the hardware helpers).
- Refactor pass: shared test scaffolding in `tests/helpers.py` (`touch_pdf`/`layout`/`write_md`/`settings_file`/`fake_hw`/`no_conda`/`no_epubs`/`load_gui_module`+`qapp`) — tests import it instead of re-defining inline; shared `text_utils.clean_text()` in `metadata.py`+`epub.py` (was duplicated HTML/link-strip); settings `_parse_int`/`_parse_bool`/`_parse_str`/`_parse_backend` hoisted module-level (was nested per-function; `cli_settings_json` keeps its loose behavior); `cli._setup_report` reuses `hardware_json()`; shared `pipeline.common_ancestor()` for the GUI's source-root computation; docstrings on every previously-undocumented function (library + nested), with the rule added to AGENTS.md ("Every code block is documented").

### Fixed
- B1–B22 bug-fix pass (one commit each, all verified in `git log v1.6.0..v2.0.0`): B1 pipeline skip-check + unconverted filter use `md_path_for`; B2 `_make_ctx` md_file doubled path → `output/base/stem.md` matching the worker's write path; B3 `extract_pdf_meta` keeps all keys (creationdate/moddate parse-able; `front_matter_for` filters); B4 `run_surya_single` + CLI entry resolve the OCR binary via `surya_ocr_path()` (PATH → conda-env fallback); B5 `process_batch` chunk math uses `math.ceil` + bounds-check so no PDFs are dropped; B6+B7 GUI done-status is rc-aware after the EPUB wait, and cancel kills outstanding EPUB jobs instead of blocking on them; B9 `inject_metadata` builds front matter via `front_matter_for` (one date path), sidecar only on real write; B10 `_make_ctx` epub_file derived from `epub_path_for`; B11 conda `check_output` probes bounded (30–60s), expiry treated as conda-not-found; B12 `int()` guarded on `SURYA_INFERENCE_PARALLEL`/`DETECTOR_BATCH_SIZE` env vars; B13 GUI log path computed once and cached, not re-timestamped per line; B14 OCR subprocess timeout kills the process group and drains stdout; B16 pipeline log numerator = unconverted count; B17 `--verify-restore` reads the `--settings` file; B18 pandoc retry classifies retryable vs deterministic, dedupes stderr, skips empties; B19 cancelled runs delete the intermediary markdowns they created; B20 GUI flat-mode EPUB path mirrors the CLI layout (source-relative parent preserved); B21 ETA computed from the done-count carried through the `file_done` signal; B22 `launch-gui.bat` resolves the script dir via `%~dp0` + env python. B15 (documented gap): GUI cancel-between-files documented in design.md.
- Bug-fix pass across CLI/GUI/library (in the squash): converted branch records tracked EPUBs (Calibre push no longer skips converted EPUBs); skipped branch no longer launches a wasteful EPUB job/cover render; `save_settings` creates the config directory (saves no longer silently no-op); `cleanup.delete_intermediate_markdown` deletes only the `.md` files (never the whole `<stem>` folder — EPUBs/covers survive); `epub.make_epub` builds on a temp copy (sanitize + chapterize never rewrite the source `.md`); `run_pipeline` discovers PDFs recursively (`find_pdfs`, symlinks skipped) instead of top-level globs; the `mid_run_check` guard is live again (CLI/GUI set `pending` before OCR); surya_worker self-closing keep tags emit `<tag/>` (were unclosed); GUI common-ancestor output-dir validation (was `pdfs[0].parent`), symlink-safe folder add, orphaned EPUB jobs killed on exception/close; `EpubJobTracker.wait_all` is poll-based (shared 3h deadline, finished jobs return immediately) — tracker tests updated.
- Single-PDF source input keeps only that PDF as the target (was: converting the whole parent folder).
- Stale done-progress falls through to a re-run when the Markdown is missing.
- Image extraction calibrated to the page's `image_bbox` (was double-scaled by dpi/72 → badly cropped images); the crop window is padded ~2% (clamped) so slightly-short bboxes never clip the frame.
- GUI `_apply_fonts` walks the widget tree (was: only 4 widgets re-styled, so the configured sans font showed only on Convert + the drop area).
- ruff clean (import sort, parens, unused vars).

### Docs
- BUGS.md introduced and tracked in git as the durable bug tracker — the code review filed B1–B22 and ROADMAP A1–A14, DESIGN.md reconciled; REFACTORING.md dropped, BUGS/ROADMAP pattern unified.
- Markdown trimmed: design/README/AGENTS/BUGS/user-guide tightened; CHANGELOG v1.6.0 condensed to bullets; new `docs/testing.md` (suite layout, grouping, how to run; supersedes docs/TESTING.md); README/design/user-guide/testing rewritten for the Surya switch; screenshots refreshed; README positioning vs other tools; AGENTS.md push note (end-user owns push); launch-gui.bat experimental banner restored.
- File renames: CHANGES.md → CHANGELOG.md (`## Unreleased` rolled into v2.0.0); docs/DESIGN.md → design.md, docs/ROADMAP.md → roadmap.md, docs/USER-GUIDE.md → user-guide.md; new docs/releases.md and CODE_OF_CONDUCT.md.
- ROADMAP A1–A13 all landed — removed from docs/roadmap.md (A6/A10/A1 via commits; A2–A5/A7–A9/A11–A13 via the bug fixes); F1/F2 recorded out of scope.
- `.coverage` gitignored.

## v1.6.0 — tagged v1.6.0 (stable branch) (2026-12-24)

### Added
- Shared orchestration layer (D3): new `pdfs_to_epub/window_hours.py` (`in_window` midnight-wrap predicate, `seconds_until_open`, `settings_bounds`) and `pdfs_to_epub/epub_jobs.py` (`make_epub_job` — `Popen([sys.executable, "-m", "pdfs_to_epub.epub", md, "--output", epub]` + `--strict-epub` passthrough, DEVNULL; `EpubJobTracker` — ordered `wait_all()`, timeout → -1 with kill-on-timeout, rc-or--1) plus a `conda.ensure_marker_env()` facade (skip when already active / `marker_single` on PATH, else activate). CLI (`_wait_for_window`/`_make_epub_bg`/`_activate_conda`) and GUI `ConversionWorker` (`_make_epub`/`_wait_for_epub_jobs`/running-hours/`_ensure_marker_in_path`) both delegate; each keeps its own policy (CLI sleeps via `_interruptible_sleep` and kills timed-out jobs; GUI warns and aborts, leaves timed-out jobs alone); PySide6 shell untouched. 24 hermetic tests (`tests/test_orchestration.py`); suite 217 passed; Linux output unchanged.
- Platform abstraction shim (D1, 7/10): new `pdfs_to_epub/platform.py` — `detect_platform()` (sys.platform first, then `os.uname().sysname` for FreeBSD, else unknown), `locate_conda_sh()`/`activate_conda_cmd()` (delegates to conda.py), `locate_tool()`, `gpu_mib()`/`total_memory_mib()` (Linux delegates to hardware.py; macOS nvidia-smi/sysctl/system_profiler), `launcher_name()`/`launcher_command()` (.sh/.command/.bat). Windows/FreeBSD/unknown raise `UnsupportedPlatformError` — never silently mis-detected. Call sites (`cli.py --setup` report, `verify.py` restore hints) import from platform.py instead of reading `sys.platform`; verify maps macos→darwin, windows→win32 for the restore-hint key. Launchers consolidated: `launch-gui.command` (macOS, same bash flow) and `launch-gui.bat` (experimental banner) added; `launch-gui.sh` unchanged. Linux byte-identical; 29 hermetic tests (`tests/test_platform.py`); 193 passed.
- Composable pipeline stage chain (D8): `pipeline.py` composes OCR → metadata → EPUB as `OcrStage`/`MetadataStage`/`EpubStage` callable classes threading one `StageContext` (pdf_path, output_dir, backend, progress_cb, md/epub paths); `OCR_ONLY_CHAIN = (OcrStage,)` and `FULL_CHAIN = (OcrStage, MetadataStage, EpubStage)` — `run_single_pdf`/`run_full_pipeline` compose the chain instead of inline `pipeline=="ocr-only"` branching; `_OcrFailed` control flow; chain SELECTION only (run_pipeline dispatch untouched). Byte-identical signatures, result shapes, markdown layout, placement, EPUB-failure swallowing; 8 stage-chain tests.
- Environment lockfile + verify CLI (B4): committed `environment.lock` (YAML) pins the last known-good env — python, conda env, marker-pdf, pypdfium2, torch+CUDA, pandoc, epubcheck, GPU probe (vendor/name/vram); atomic writes. CLI flags: `--snapshot` records the live env; `--verify` diffs and exits 0 (match) / 1 (required drift) / 2 (optional-only drift); `--verify-restore` prints exact reinstall commands (pip pins, conda env, pandoc, epubcheck, GPU hints — never sudo) and refuses while a conversion is pending (settings output_dir + `.progress.json`); `--lock` overrides the lockfile path for hermetic tests. GPU probe is recorded-but-warn: vendor/name drift is optional-only, never required. 15 hermetic tests.
- GUI subfolder preservation (B1, opt-in): `preserve_folders` bool setting (default false) in defaults/validation; settings-dialog checkbox next to keep-markdown; `ConversionWorker` routes markdown placement, skip-exists check, OCR out-dir, and EPUB path through the preserved common-ancestor source-root layout, reusing `pipeline.md_path_for`/`epub_path_for`; flat layout unchanged when off. Tests: settings default/validation + folder-drag worker preservation + flat-path regression.
- Shared option-resolution facade + parsed settings (D10/D11, 5/10): `settings.py` gains `parse_settings()` (defaults ← settings.yaml ← CLI/GUI overrides; None skipped; unknown keys ignored; validated; `ocr_backend` preserved verbatim so `get_backend()` raises on unknown names → CLI exit 2) and `resolve_context()` (one facade returning a single context dict — settings, backend_name/backend, cores/ram_mb/vram_mb/gpu_name, parallel, dpi, detector_batch_size, keep_markdown, strict_epub, output_dir, explicit_output; lazy settings→ocr/pipeline imports). `cli.main()` is a thin consumer (flags/env → overrides → resolve_context; conda activation, backend-availability warning, `--setup`/`--version` unchanged); GUI `_start_conversion` routes output resolution through it (same E4 refusal → dialog); `pipeline.cli_main` unchanged; exports added to `__init__.py`. 11 tests (`tests/test_parse_settings_resolve_context.py`).
- Golden-EPUB CI gate (C2): `tests/fixtures/golden.md` + committed PNG (`tests/fixtures/assets/golden.png`); new CI step installs pandoc, downloads EPUBCheck v5.4.0 (sha256-verified `33350c61…`), builds the golden EPUB via `python -m pdfs_to_epub.epub`, then runs `epubcheck.jar` — non-zero exit fails the job. Integration-gated test `tests/test_epub_integration.py` (pytest-marked).
- Output-path validation (E4): `pipeline.resolve_output_dir()` — expanduser, symlink resolution on the deepest existing ancestor (`_resolve_real`), refusal of output inside absolute system directories (`_is_system`), containment checks (`_check_inside`) — shared by CLI and GUI; `find_pdfs` skips symlinked directories (logged); 156-line `tests/test_output_validation.py`.
- Dependency pinning + audit (E3): `requirements.in` compiled to `requirements-lock.txt` (pip-compile `--generate-hashes` — exact pins + sha256 for the runtime+dev closure); CI runs `pip-audit -r requirements-lock.txt` (pinned 2.10.1) before installing, then installs from the lockfile + `pip install -e . --no-deps`; `dev` extra gains `pip-audit>=2.0`.

### Changed
- Duplication consolidation: new `pdfs_to_epub/cleanup.py` (`delete_intermediate_markdown` — dedupe folders, rmdir empty parents) shared by CLI + GUI; `settings.py` gains a single `DEFAULTS` source (`default_settings()` builds from it); `marker.py` `marker_single_path()`/`ensure_marker_single()` delegate to `conda.find_env_bin()`/`ensure_marker_env()`; `cli.py` `_window_bounds()` delegates to `window_hours.settings_bounds()` and the already-converted count to `md_path_for()`; `ProgressStore` loads via free `load_progress()`/`load_failures()`; stale untracked `build/` and `pdfs_to_epub.egg-info/` removed.
- Test-suite audit + consolidation (behavior-neutral, test-only): latent correctness fixes — stage-chain `_fake_metadata` was injected via `list.append` (returns None), no-op `pytest.raises` in `test_verify.py`, dead `if False` in `test_cli_integration.py`; real sanitize/hardware-cgroup/version tests moved out of stub files (new `tests/test_epub.py`, `test_hardware.py` fixture); tautological restore-hint mapping test replaced with real `restore_commands(platform=…)` dispatch tests; 5 duplicated `hardware_json` monkeypatch blocks → one `ctx_env` fixture; 7 stub files merged into `tests/test_stubs.py`; 6 new `parse_pdf_date`/`front_matter_for` tests; style cleanup. 224 passed / 23 skipped.
- CI pipeline fixes: actions pinned via SHA256 repo — `checkout@v7` + `setup-python@v7` (node24 runtimes); Qt runtime libs (`libegl1 libgl1 libxkbcommon0 libdbus-1-3 libfontconfig1`) installed so PySide6 test collection works headless; unused `SCRIPT_DIR` removed from `pdfs-to-epub.sh`; `epub.py` passes a default `--metadata lang:en` to pandoc (front-matter `lang:` overrides). Stable verification run refreshed.
- Release process: `stable` branch merged into `main` (PR #1); the stable-branch workflow is dropped — releases are tagged on `main` from here on.

### Docs
- README project-structure block fixed — adds `platform`, `conda`, `verify`, `window_hours`, `epub_jobs`, `eta`, `ocr`, `json_utils`, `extract_pdf_meta`.
- AGENTS.md slimmed 217 → 149 lines; release/versioning detail (version choice, pyproject as source of truth, pre-release checklist, tag/rollback) moved to CONTRIBUTING.md → "Releases"; project-structure block fixed; prefix table kept in AGENTS.md.
- ROADMAP tidy-ups: completed items dropped (done history lives in CHANGES.md), ignored MCP item removed, re-triage decisions annotated; v1.5.0 items ticked and an AGENTS.md checkbox rule added.
- GUI screenshot refreshed.

## v1.5.0 — tagged v1.5.0 (stable branch) (2026-12-24)

### Added
- `--setup` flag: `pdfs-to-epub --setup` prints a per-tool environment report (`_setup_report` — platform, python version, hardware line from cached probes, and a ✓/✗ table for python3, marker_single, pandoc, epubcheck, conda, pypdfium2, torch with install hints) with exit codes 0 (all required present) / 1 (required missing) / 2 (optional missing); `--json` emits the same report machine-readably via `emit_json`.
- `pdfs_to_epub/conda.py`: shared conda discovery + activation helpers (`find_conda_sh` / `find_env_bin` / `activate_conda_env`; activation runs `bash -c "source <shlex.quoted conda_sh> && conda activate <shlex.quoted env> && echo $CONDA_PREFIX"`) — replaces the copy-pasted conda lookup in `cli.py` and the GUI's `_ensure_marker_in_path` (which scanned `~/miniconda3|anaconda3|miniforge3|mambaforge` by hand).

### Changed
- `pdfs_to_epub/progress.py` now exposes `ProgressStore` — one in-memory status+failures dict per output dir, one `save()` per status flip (was three read-modify-write cycles in `set_status`); the free functions remain as backwards-compatible one-shot wrappers; CLI and GUI use the store.
- CLI `--json` output now includes an `epub_failures` count and appends each failed EPUB (`{"pdf": <rel>, "error": "epub failed (exit <rc>)"`}) to the `failures` list (was: stderr-only count).
- CLI window pause is interruptible: `_wait_for_window` sleeps via `_interruptible_sleep` (short-interval loop honoring SIGINT/SIGTERM through a `_stop_requested` module global); interrupted runs print "Interrupted — exiting." and exit 130. Follow-up fix: the SIGTERM handler now actually sets the module global so SIGTERM exits (was signal-registered but ineffective); behavior pinned in `tests/test_new_features.py`.
- Silent `except Exception` sites now log at debug level with `exc_info` (hardware.py — 10 sites, json_utils.py, epub.py, marker.py, metadata.py, settings.py, cli.py setup probe).
- CI: `pytest-cov` added — `--cov=pdfs_to_epub --cov-fail-under=50` (50% floor; total 53% per CHANGES.md at the tag — not verifiable from the diff).

### Docs
- README Limitations notes the untrusted-input stance for OCR'd Markdown; the release checklist gained a clean-git-status step (per CHANGES.md at the tag).
- `tests/test_new_features.py` added (61 lines) pinning `--setup` report shape, `ProgressStore`, conda helpers, and interruptible-sleep behavior.

## v1.4.0 — tagged v1.4.0 (stable branch) (2026-12-24)

### Added
- OCR backend abstraction: new `pdfs_to_epub/ocr.py` — `OCRBackend` Protocol (`name`, `is_available()`, `run(pdf, output_dir, parallel, dpi, detector_batch_size, cpu_cores, keep_alive, progress_cb) → md path | None`), `_BACKENDS` registry, `register_backend`/`available_backends`/`get_backend` factory, `resolve_backend_name` (CLI flag > settings.yaml `ocr_backend` > default `"marker"`). `marker.py` gains `MarkerBackend` (env vars, command, progress parsing, output layout, timeout, conda-env lookup all owned there) wrapping `run_marker_single`, kept as a compatible alias; `pipeline.py` dispatches via `_backend(backend)` — no marker-specific imports outside the backend module. CLI gains `--ocr-backend` (backend-conditional conda activation + availability check; backend name in header/dry-run output; unknown name exits 2); GUI gains an OCR-backend dropdown in the settings dialog (worker passes the backend; `marker_single` path-prepend only for the marker backend); `settings.py` validates `ocr_backend` against registered names and `cli_settings_json` surfaces it; `__init__.py` exports the registry. `tests/test_ocr_backend.py` (147 lines: factory, dispatch via fake backend, CLI-flag precedence, settings round-trip).
- Roadmap batch: GUI background EPUB jobs — the worker tracks `_epub_procs`, spawns `sys.executable -m pdfs_to_epub.epub <md> --output <epub>` per PDF (+ `--strict-epub` when the setting is on), waits for them after the loop and logs `[EPUB ✓]`/`[EPUB ✗]`; GUI per-file progress — the marker progress callback feeds a `file_progress` signal driving the per-file bar; CLI `--strict-epub` flag + `strict_epub` setting (epubcheck ERROR/FATAL fails the build); new `pdfs_to_epub/eta.py` (pure rolling-average ETA math + formatting) with `tests/test_eta.py` — the GUI imports it instead of inline math; `pipeline.py` main switched to argparse (was hand-rolled argv parsing); `metadata.py` is the single source of PDF metadata and `extract_pdf_meta.py` a thin shim; dead `figures.json` sidecar dropped; GUI EPUB output path reuses `pipeline.epub_path_for`; new `docs/USER-GUIDE.md` (117 lines — batch conversion, GUI usage, troubleshooting FAQ); pandoc-backed golden test `tests/test_epub_integration.py` (integration-gated, `sanitize_markdown` → `make_epub`).
- Hardware detection honors cgroup limits: CPU cores and RAM read from the process cgroup — v2 `cpu.max`/`memory.max`, v1 `cpu.cfs_quota_us`/`cpu.cfs_period_us` + `memory.limit_in_bytes` — falling back to `os.cpu_count()`/`/proc/meminfo`; `PDFS_TO_EPUB_CGROUP_ROOT` overrides the cgroup root for testing; `tests/test_hardware_detect.py` extended.
- Linting + CI: `ruff` configured in pyproject.toml (`target-version = "py310"`, `line-length = 100`; select E,F,I,UP,B,RUF,FURB; ignore E501 + ambiguous-unicode RUF001–RUF003; per-file-ignores for tests) and `dev` extra gains `ruff>=0.6`; new `.github/workflows/ci.yml` runs ruff + `shellcheck *.sh` + pytest. All ruff findings fixed across 32 files.

### Changed
- Docs consolidation: `DESIGN.md` and `ROADMAP.md` moved under `docs/`; README, AGENTS.md, CONTRIBUTING.md, docs/USER-GUIDE.md, docs/DESIGN.md, docs/ROADMAP.md made more concise and unambiguous; a single CLI-vs-GUI matrix in docs/DESIGN.md; AGENTS.md gains a `docs/*.md` update rule and a BUGS.md/CHANGELOG.md bridge rule; ROADMAP items carry difficulty tags (x/10).
- AGENTS.md streamlined further (branch/prefix tables merged; structure/commands/GUI-headless/deps sections compacted; typo fixed).
- Docs sync: docs/DESIGN.md updated for pandoc retry, the title fallback chain, and epubcheck wording; AGENTS.md gains a pre-commit docs-check rule; CONTRIBUTING verify step gains ruff/pytest; completed ROADMAP items dropped; the OCR-abstraction plan (E1) recorded in ROADMAP; README stale status line fixed and README/DESIGN tightened.
- DESIGN.md rewritten as English pseudo-code; CLI design section refreshed to current behavior (settings-based window, recursive Markdown layout, dry-run, background EPUB jobs for already-converted files); AGENTS.md: design.md must stay pseudo-code, and CLI/GUI changes must update design.md in the same change.

### Fixed
- `front_matter_for` UnboundLocalError — the ruff pass surfaced a real bug: a local `date` shadowed `datetime.date`, so front-matter building crashed when the PDF metadata date was missing.
- Release commit: version bumped to 1.4.0 in pyproject.toml + README; tests pass at release.

## v1.3.0 — tagged v1.3.0 (stable branch) (2026-12-24)

### Added
- Crash-resume: a `.progress.json` in the output folder records each PDF's status (`pending`/`done`/`failed`, new `pdfs_to_epub/progress.py`); on resume, `done` PDFs are skipped entirely, `failed`/`pending` are retried, and PDFs with no recorded status fall back to the Markdown-existence check. Applies to both GUI and CLI.
- CLI `--json` flag: machine-readable summary on stdout (`total`/`converted`/`skipped`/`failed`/`window_count` + per-PDF status + failures list); human-readable output suppressed, warnings go to stderr. New shared `pdfs_to_epub/json_utils.py` (`load_json`/`save_json`/`emit_json`) used by `progress.py`, `pipeline.py`, and `cli.py`.
- GUI light/dark theme toggle: header button (`☀ Light` / `🌙 Dark`) flips between two themes built from a single color dict (THEMES + `build_qss()`) and persists `theme` to settings.yaml (default dark, validated); inline styles (info bar, drop zone, drop label, current-file label, log console) are registered as theme-aware widgets and re-applied on toggle.
- GUI font selector: variable-width sans (Sora) and fixed-width mono (Intel One Mono) families; TTFs (Regular/Bold) bundled in `assets/fonts/` under SIL OFL 1.1 (`OFL.txt` + README attribution) and loaded via `QFontDatabase.addApplicationFont` at startup so they work regardless of system availability; Settings dialog gains sans/mono combos (sorted families, resolved default first) with live preview; `font_sans`/`font_mono` validated and persisted; silent fallback to Sans/Monospace when a family is unavailable.
- `keep_markdown` setting replaces the GUI's end-of-run "Keep markdown files?" yes/no popup: Settings dialog checkbox (default on, validated bool); the GUI log reports keep/delete and `_apply_keep_markdown` acts on the stored setting; the CLI honors the same setting — intermediary Markdown created this run is deleted when it is off (only files created this run; never in dry-run); `cli_settings_json` exposes it.
- GUI ETA + failed-files listing with re-queue: the worker timestamps each file (`file_done` signal with elapsed); the GUI keeps the last 5 durations and shows a rolling-average ETA next to the overall bar (`ETA: ~N min (~Xs/file)`); files are color-coded muted/amber/green/red in the queue list. The worker captures `run_single_pdf` errors and emits `failed(path, reason)`; `progress.py` records a `failures` map (path → reason) in `.progress.json`; the GUI shows a "Failed (n)" list with reasons plus a "Re-queue Failed" button (selected, or all) that returns files to the queue for retry. Tests: `tests/test_progress.py` (failures map round-trip), `tests/test_gui_worker.py` (elapsed timing, failed signal, exception capture).
- Pytest suite: real tests for the pure-logic library modules — json_utils, progress, settings (validation/clamping/round-trip), hardware thresholds (`auto_parallel`/`auto_batch_size`), metadata injection (front matter, heading fallback, idempotence, sidecars), pipeline pure logic (`find_pdfs`, `md_path_for`/`epub_path_for`, `process_pdf` dry-run + already-converted), lazy package imports — plus explicit `pytest.skip` stubs with documented reasons for GPU/subprocess-bound functions (marker, epub, pipeline orchestration, cli, `extract_pdf_meta`, hardware machine probes). `pyproject.toml` gains `[tool.pytest.ini_options]` (`testpaths=["tests"]`); AGENTS.md gains a Tests rule (every library function needs at least a stub; suite green before commit); README Testing section.
- Main-program integration tests: `tests/test_cli_integration.py` (real `main()` — dry-run `--json` summary, converted/failed/skipped paths, progress-file bookkeeping, keep_markdown deletion; conda activation + EPUB spawn stubbed), `tests/test_gui_worker.py` (real `ConversionWorker` QThread — converted/skip/failed, signals, resume from `.progress.json`; `run_single_pdf` monkeypatched), `tests/test_pipeline_run.py` (real `run_pipeline` — total/converted/skipped/failed counting, all-skipped early return, no-PDFs path, ocr-only route). The `integration` pytest marker is registered (real OCR is not automation-friendly — manual verification + offscreen GUI smoke test documented).

### Changed
- CLI now honors `running_hours_enabled`/`start_hour`/`stop_hour` from settings.yaml (wrap-midnight aware) when `--window` is left at default; `cli_settings_json` exports the hours keys.
- EPUB: epubcheck errors are non-fatal once pandoc generates the EPUB — ERROR/FATAL/WARNING lines are logged as warnings and ignored, never surfaced as a build failure or `[EPUB ⚠]` message; markup in injected-metadata title/values and in `sanitize_markdown` front-matter titles is cleaned (RSC-005), with tests (`tests/test_metadata.py`, `tests/test_stub_epub.py`).

### Fixed
- `inject_metadata` omits empty `author`/`subject`/`creator` front-matter keys — an empty `dc:subject` made every OCR'd EPUB fail epubcheck RSC-005.
- `pipeline --pdf` now exits 1 when the per-PDF OCR fails (was always 0).
- `python3 -m pdfs_to_epub.metadata` no longer emits a RuntimeWarning — the `metadata` import is lazy in `__init__.py`.
- `make_epub` now calls `sanitize_markdown`: collapses empty-src images (`![alt]()`) into italic alt text (RSC-007), moves empty page-anchor spans out of headings into standalone HTML blocks (RSC-005), strips empty `subject`/`author`/`creator` front-matter keys. Verified: a real OCR'd manual rebuilt with 0 epubcheck errors; 6 new sanitize tests; 76 passed / 23 skipped.
- Installed package metadata was stale (1.2.0 vs pyproject 1.3.0) — reinstalled as editable; `--version` now reports 1.3.0 (environment action, per commit message).

### Docs
- CHANGES.md gains an Unreleased section (renamed to v1.3.0 at release); AGENTS.md git-workflow section rewritten.
- README synced with the current state; DESIGN.md synced with crash-resume, `--json`, keep_markdown, themes, and fonts.
- ROADMAP: MCP support sketch + maintenance/robustness suggestions added.

## v1.2.0 — tagged v1.2.0 (stable branch) (2026-12-23)

### Changed
- Package: `lib/` renamed to `pdfs_to_epub/` and the project made installable via a new `pyproject.toml` (name `pdfs-to-epub` v1.2.0, setuptools packages, `py.typed`, `[project.scripts] pdfs-to-epub = pdfs_to_epub.cli:main`) — `pip install .` works; GUI imports re-pointed from `lib.*` to `pdfs_to_epub.*`.
- New `pdfs_to_epub/cli.py` (327 lines): the console-script `main()` with argparse — conda activation, window-pausing, and background EPUB jobs moved from bash into Python; option precedence CLI > environment variable > settings.yaml > auto-detection. Version is read from package metadata (`importlib.metadata`), falling back to `git describe`, then a static fallback (`_version()`).
- `pdfs-to-epub.sh` slimmed to a thin Bash shim (~483 lines removed): conda activation + console-script invocation only.
- Settings: the default settings file is now `~/.config/pdfs-to-epub/settings.yaml` (`settings.py::_default_settings_file` prefers the user config dir, falls back to a repo-checkout `settings.yaml` for development); `--settings` help updated to match.
- Docs: README/AGENTS.md/DESIGN.md/CHANGES.md updated for the packaging change.

## v1.1.0 — tagged v1.1.0 (stable branch) (2026-12-23)

### Added
- Shared `lib/` package: `lib/pipeline.py` (`run_pipeline`/`run_single_pdf`/`run_full_pipeline`), `lib/marker.py` (marker_single OCR orchestration), `lib/epub.py` (pandoc wrapper + epubcheck), `lib/metadata.py` (extraction + front-matter injection), `lib/hardware.py` (GPU/CPU/RAM detection + auto-parallel/auto-batch), `lib/extract_pdf_meta.py` (standalone CLI helper), `lib/__init__.py` (exports). The GUI is refactored to delegate conversion logic to `lib.pipeline.run_single_pdf` with cached hardware detection (`_HW_CACHE`); CLI `inject_metadata` strips XML-invalid control characters (fixes epubcheck RSC-016); `make_epub` notes RSC-012 warnings are non-fatal.
- CLI orchestration moved from bash into `lib/pipeline.py` (shared with the GUI): `find_pdfs`, `md_path_for`, `epub_path_for`, `process_pdf`, `hardware_json`, `cli_main` (`--detect`/`--list`/`--pdf` modes); `pdfs-to-epub.sh` becomes a thin wrapper — conda activation, window-pausing (`wait_for_window`), and background EPUB jobs (`make_epub_bg`) only (~542 lines removed). Hardware detection delegated to `lib/hardware.py` with fixes: VRAM parsing (string/int bug), CPU-model parsing (tab before colon), GPU vendor detection (`amd-smi` vs `rocm-smi`). Generated sample output files gitignored.
- Settings de-duplicated into `lib/settings.py` (defaults, validation/normalization, load/save, CLI JSON view) and `lib/hardware.py` gains `lru_cache` process-lifetime caching; the GUI (~203 lines of duplicated logic) and `lib/pipeline.py` delegate to them; `lib/__init__.py` imports pipeline/epub lazily so `python3 -m lib.pipeline`/`lib.epub` no longer emit a RuntimeWarning.
- Shared `settings.yaml` between CLI and GUI: `pdfs-to-epub-gui-settings.yaml` renamed to `settings.yaml`; both read it for default values (parallel, DPI, detector batch size, output folder); CLI precedence: CLI option > environment variable > settings.yaml > auto-detection; `lib/pipeline.py` gains a `--settings` mode printing the defaults as JSON.
- CLI `--settings <path>` option: choose the settings.yaml file (default `<repo>/settings.yaml`); `lib/pipeline.py` gains `--settings-file` so the bash wrapper passes the path through; the DPI_EXPLICIT check is fixed so settings.yaml DPI applies when `--dpi` is not passed.
- CLI options `--dry-run` (print planned OCR/metadata/EPUB actions without converting or creating files), `--verbose` (resolved options, per-PDF paths, OCR env vars), `--version` (git describe, fallback v1.0.0; exits before conda activation).
- GUI pause/resume for the active job: the Convert button toggles between "▶ Convert" (idle, queue non-empty), "Processing…" (running; click pauses), and "▶ Resume" (paused; click resumes). Pause happens between files only; cancel still works during pause; the button reverts to "Convert" when the queue is ready and the job is not running.
- Title fallback chain: when the PDF has no title metadata, front-matter title falls back to the first heading in the OCR'd Markdown (usually the actual document title), then the filename stem, then "Untitled" (previously the main pipeline path always fell back to "Untitled" regardless of content).

### Changed
- Default processing window changed from `default` (00:00–06:59) to `off` (no pause) — conversion begins immediately unless `--window` is explicitly specified; `default` and `economy7` remain available via `--window`. Script header, `--help`, README options table, and DESIGN.md updated.
- EPUB: pandoc is retried up to 3 attempts with exponential backoff (5s, 10s) on transient failures (disk full, temporary resource exhaustion); deterministic failures (timeout, pandoc missing) are not retried; marker_single is deliberately not retried (1h timeout, mostly-deterministic failure modes make a retry expensive and unlikely to help).
- EPUB: epubcheck errors are surfaced in the message list — ERROR/FATAL lines are now matched from stderr against the actual output format (`ERROR(RSC-005): …`) and reported as `[EPUB ⚠] epubcheck error: …` (previously only `logger.warning`, stdout-only, so the GUI/CLI showed `[EPUB ✓]` despite errors); warnings remain debug-only.
- CLI background EPUB jobs are robust to signals: `pdfs-to-epub.sh` tracks job PIDs and waits on each individually, reporting failures instead of swallowing them with `wait || true`; a SIGINT/SIGTERM trap kills the background jobs and exits 130, so Ctrl-C neither orphans nor half-kills pandoc/epub processes.
- Dead `run_pipeline_parallel` removed (exported but never called, and serial in fact); the serial-by-design decision recorded (Surya parallelizes inference within a PDF; OCR is GPU-bound, so cross-PDF parallelism would oversubscribe the GPU).

### Fixed
- `lib/pipeline.py` imports `auto_parallel`/`auto_batch_size` at module level — the auto-parallel fallback in `cli_main`'s `--pdf` path raised NameError because only `detect_vram_mb`/`detect_cpu_cores` were imported.

### Docs
- Design docs consolidated: DESIGN-CLI.md + DESIGN-GUI.md merged into DESIGN.md; redundant DESIGN-COMMON.md removed; DESIGN.md restructured; README/AGENTS.md tightened; GUI screenshot updated.
- AGENTS.md: rewritten (git workflow, conventions, bug handling, headless GUI testing, naming/best practices, project structure); requires commented code and adds missing GUI docstrings; docstring usage examples (`>>>`) rule for `lib/` functions; new "Stalled / looping agents" rule (stop, describe what was tried, suggest fixes, prompt the user instead of retrying); GUI changes must be reflected in DESIGN.md in the same change.
- CHANGES.md notes the unreleased default-window change and the GUI pause/resume feature.

## v1.0.0 — tagged v1.0.0 (stable branch) (2026-12-22)

Baseline release: the tag marks the project stable at the state of this commit
(the tag commit itself only edits CHANGES.md/README; earlier v0.x/v1.0.1/v1.0.2
stable-branch history is handled separately). The tree at `adf7054` contains:

### Added
- `pdfs-to-epub.sh` — Bash CLI implementing the full PDF → Markdown → EPUB pipeline: conda activation of the `markerpdf` env (so `marker_single` is on PATH), tool requirements check (required: marker_single, pandoc, python3; optional: pypdfium2, epubcheck, conda, torch), processing-window pausing (`--window default` 00:00–06:59 or `economy7` 00:00–07:59; conversion pauses outside the window), tuning flags (`--parallel` → SURYA_INFERENCE_PARALLEL, `--dpi` → SURYA OCR/layout/detector DPI, `--detector-batch-size`, `--output`), then per PDF: marker_single OCR → Markdown (default: an `output` subfolder inside the source folder), PDF-metadata → YAML front-matter injection (PyPDFium2), pandoc → [EPUB3](https://www.w3.org/publishing/epub3/) (background per file), optional epubcheck validation. EPUBs land next to the source PDF by default.
- `pdfs-to-epub-gui.py` — PySide6 desktop GUI: drag & drop of PDFs/folders (`DroppableFrame`), a `ConversionWorker` QThread running the same per-PDF pipeline (marker_single with SURYA_INFERENCE_PARALLEL/SURYA_OCR_DPI/SURYA_DETECTOR_DPI/SURYA_LAYOUT_DPI env vars, pandoc EPUB3, optional epubcheck with `[EPUB ⚠]` warning surfacing), a SettingsDialog (parallel auto-derived from VRAM/cores/RAM, DPI, output folder — validated, persisted to `pdfs-to-epub-gui-settings.yaml`), log console, progress bar, and converted/skipped/failed counters.
- `launch-gui.sh` — launches the GUI with the `markerpdf` conda env (activates it if present; warns and continues if not, pointing at `conda activate markerpdf`).
- `lib/extract_pdf_meta.py` — standalone helper: PyPDFium2 metadata dictionary → YAML front matter.
- Docs: README.md, AGENTS.md, CONTRIBUTING.md, CHANGES.md (stable-version change log), and the design references DESIGN-CLI.md / DESIGN-COMMON.md / DESIGN-GUI.md.
- `LICENSE` — MIT. `.gitignore`/`.gitattributes` — repo hygiene. `docs/images/gui-screenshot.png` — GUI screenshot referenced by the README.

## Pre-release history — the stable-branch era (v0.1.0 – v1.0.2)

> **Provenance:** the 0.x and 1.0.1/1.0.2 releases were cut on a `stable`
> branch (the project's "known-good" snapshot) before `main` carried the
> release tags; that history was squashed into main's first commit
> (`787c945`, 2026-12-22), so the original commit SHAs are unrecoverable.
> This section is recovered from `CHANGES.md` as of that first commit (the
> file was removed once its content moved into CHANGELOG.md) — it is the
> only surviving record of the era. The v1.0.0 milestone is tagged on main
> (`adf7054`); see the v1.0.0 section above for the tagged release.

### v0.1.0 (2026-12-22) — initial commit

- `pdfs-to-epub.sh` — the main Bash script (PDF → Markdown → EPUB pipeline;
  OCR via `marker_single`, the marker 1.x + surya-ocr tool)
- `lib/extract_pdf_meta.py` — PDF metadata → YAML front matter helper
- `README.md` — user-facing documentation; `AGENTS.md` — coding-agent guidance
- `.gitignore` — ignores `output/` and `samples/*.pdf`

### v0.2.0 – v0.3.0 (2026-12-22) — git-workflow governance

- v0.2.0: "Git workflow" section added to `AGENTS.md` — checkpoint before
  every change, stable branch on successful verification, rollback via
  `stable`, no generated files committed
- v0.3.0: git rules and de facto standards added to `AGENTS.md` (branch
  strategy, commit-message conventions, one commit per logical step, atomic
  commits, no secrets, no generated files, `.gitignore` in sync, `git status`
  before every commit, no dirty working tree, no history rewriting); a full
  "Git workflow" section added to `README.md`

### v0.4.0 (2026-12-22) — verification over tests

- The test suite (`tests/run_tests.sh`) and all test references removed from
  `AGENTS.md`/`README.md`; "successful test" replaced with "successful
  verification" in the git workflow

### v0.5.0 (2026-12-22) — bug fix

- `vision_scan-rescan-queue.sh`: the awk regex did not match log lines with
  leading spaces, so the sort by JPEG count was broken

### v0.6.0 (2026-12-22) — license

- The MIT `LICENSE` file added (copyright 2026 Vijay Mahrra); the README
  License section updated to reference it

### v0.7.0 (2026-12-22) — changelog discipline

- `CHANGES.md` added — a structured file listing the changes between each
  stable version; an `AGENTS.md` rule to write to it when the stable branch
  is updated

### v1.0.0 (stable-branch `892bc60`, 2026-12-22) — GUI + design docs

- `pdfs-to-epub-gui.py` — PySide6 desktop GUI (drag & drop PDFs/folders,
  settings dialog, EPUB pipeline)
- `launch-gui.sh` — launches the GUI with the `markerpdf` conda env
- `DESIGN-CLI.md`, `DESIGN-COMMON.md`, `DESIGN-GUI.md` — design docs
- `README.md`, `AGENTS.md`, `pdfs-to-epub.sh`, `.gitignore` updated; unused
  `useful-scripts/` helpers removed (apply_opf, find_bad_scans, fix_dates,
  fix_yaml, vision_scan, vision_scan-rescan-queue)

### v1.0.1 (2026-12-22) — semantic versioning

- Versioning switched from incremental numbers to Semantic Versioning
  (`vMAJOR.MINOR.PATCH`); `CHANGES.md`, `AGENTS.md`, `README.md` and the
  `DESIGN-*.md` files updated accordingly
- (The source CHANGES.md contradicts itself on this release's commit: `b5747a2`
  in its own heading vs `55b9228` in the v1.0.2 section's cross-reference;
  both SHAs are unrecoverable — noted here for honesty.)

### v1.0.2 (2026-12-22) — contribution docs

- `CONTRIBUTING.md` added — generic contribution defaults (issues, workflow,
  style, code of conduct); standard `.gitattributes` added (LF line endings,
  binary types, linguist markers); `CHANGES.md` and `CONTRIBUTING.md` linked
  from `README.md` and `AGENTS.md`
