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
- **Each bug gets its own working branch** — `fix/B<N>-<slug>` off `main`; squash-merged into `main` when ready, then deleted (docs/dev/git-workflow.md).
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

- [ ] B113 (3/10). In-book health monitor condemns the server during the cold-start model-load window — `server_health.ServerMonitor.check()` has no post-spawn load tolerance: on a cold start the backend spawns the server on the first dispatch (the sentinel is rewritten at spawn time), but `/health` stays down for the length of the model load (2–5 min on the docker runtime) while the 3-failure streak (≈3 min) condemns mid-load — books dispatched during the window fail/defer even though the container is alive and loading. B111 closed the stale-sentinel gap in the PRE-dispatch probe, not this race: the probe passes on a cold start, then the in-book monitor trips on the load. Repro: cold start on the docker-runtime fleet host (container killed + stale sentinel), launch a band → mass fail/defer during the load window (live runs 48545de4 and 944d614a, 2027-01-02: converted 0/25, failed 3, deferred 1; every warm-server relaunch converted cleanly). Expected vs actual: the monitor tolerates health failures through the post-spawn load window — books dispatched during a cold start survive; actual: the streak condemns the server ~3 min into a 2–5 min load. Decision (2027-01-02): fix — sentinel-age load-window tolerance (option 2 of the conversion session's proposal, refined): the sentinel is written at spawn time, so `ServerMonitor.check()` tolerates health failures (no streak increment; the streak resets) while the sentinel is younger than LOAD_WINDOW_SECONDS (300 s), gated on the sentinel-derived URL (an external server has no local spawn). Deterministic and runtime-agnostic — no docker-specific GPU-memory heuristic; a genuinely dead server's sentinel ages out and the normal streak applies (condemnation delayed by at most the window). Option 1 (pre-warm gate before dispatch) rejected: the spawn happens on demand inside surya at dispatch time, so a pre-dispatch gate has nothing to probe until the first dispatch (chicken-and-egg); the tolerance fits the existing architecture. Cross-ref: B105, B111.

## C. Medium

(empty)

## D. Low

(empty)

## E. Not bugs (by design / out of scope)

- `run_state.py` (moved out of `cli.py`) `live_window = state.window_count + len(state._handle_jobs)` — `_handle_jobs` is appended-only, but it is drained only in the post-loop drain phase, so during the loop it equals exactly "dispatched but unhandled"; the window math uses it only for the printed count. Display-only; not a logic defect.
- `cli.py` EPUB-rebuild branch marks `key` done before the background EPUB job outcome is known — now tracked separately via the `epub_done` key in `.progress.json` (true = built, absent = legacy fallback); `done` still tracks OCR/metadata. Decision (2026-12-27): kept as-is; the `epub_done` key is the new source of truth for EPUB outcomes.
- `gui/worker.py` `_record_epub_state` writes absolute progress keys in the "skipped"/"failed" branches (gui/worker.py:669) while every other worker write uses `rel_key` (roadmap 64 hygiene). Traced benign: `fresh_deliverables(True, True, None)` returns True, so the "skipped" branch is reachable only via a race, and the launch-failure branch leaves the portable rel "pending" intact — `map_get` reads the correct state on both hosts; the absolute entry is redundant clutter, not a functional failure. Decision (2026-12-31): not a bug — kept as-is; normalise both branches (test update required) only if strict roadmap-64 hygiene is ever wanted.
- `_balance_block_tags` B87 gate's global-count criterion skips symmetric damage — a document whose stray opens and closes cancel (`<p>a` / `</p>` / `</p>` / `<p>b` → opens == closes) skips the per-line pass; the criterion is documented (raw opens == raw closes outside fences) and the asymmetric B46/ch078 pins still fire — the edge of the intended trade-off, not a hidden defect. Decision (2026-12-31): not a bug — kept as-is; refine only if the symmetric case shows up in the corpus. Cross-ref: B87.
- `_run_repair_mode`'s widened `(ValueError, OSError)` catch includes `BrokenPipeError` (OSError subclass) from `print` — `--fix-markdown | head` raises mid-table → `Error: [Errno 32] Broken pipe`, exit 2. Pre-B89 this was a raw traceback (exit 1); the current behaviour is cleaner, though "usage error" is a slight misnomer for a closed pipe. Decision (2026-12-31): not a bug — kept as-is. Cross-ref: B89.
- Module-level OCR state (`surya_worker._current_proc`, `_bbox_warned`) is not safe under `--jobs > 1` — concurrent books overwrite/clear one handle (a finishing book sets `None` clearing another's in-flight proc; `_bbox_warned.clear()` at book start drops other books' dedup entries, warnings may repeat). The only mid-run consumer is `kill_current_ocr`, called solely by the serial GUI worker; the CLI never mid-run-kills — under `--jobs > 1` the global is written concurrently but never read (latent race, not live). Found in the v3.12.0 readiness sweep. Decision (2026-12-31): not a bug — latent; add a comment or a per-thread handle if the GUI ever parallelises.
- `gui/worker.py` does not defensively coerce `max_size` before `cap_mb > 0` (unlike the max_hours coercion, whose comment is "coerce defensively so a raw dict cannot break the cap math") — `load_settings → validate_settings → check_max_size` guarantees `"auto"` or int ≥ 0, so only a hand-built dict (tests/fakes) could raise `TypeError`; `max_size: 0` itself behaves correctly (no filter, matching the CLI). Found in the v3.12.0 readiness sweep. Decision (2026-12-31): not a bug — kept as-is; coerce only if the defensive rationale is meant to apply project-wide.
- Stem-keyed intermediate directory (`surya_worker`: `mdc_dir = flat_md_path(output_dir, stem).parent`, regardless of `preserve_folders`) — two same-stem PDFs in different source subfolders under `--jobs > 1` share `<output>/<stem>/`: pre-existing for `results.json` (the read-after-chunk race predates this release); roadmap 97 extends it to fragments + manifest, where the first writer's `page_count` wins (a second book with a different page count gets its checkpoint discarded on resume — conservative full redo) and fragments are page-number-validated only (a resume can read the other book's pages under matching numbers). Final md/epub paths do not collide (rel.parent differs). Rare shape (same stem + >25 pages + `--jobs > 1`). Found in the v3.12.0 readiness sweep. Decision (2026-12-31): not a bug — pre-existing root cause, rare shape, conservative default; revisit if same-stem concurrent books become common.

## F. Documentation inconsistencies (docs vs code)

Home for doc-vs-code drift: each entry names the stale surface (file:line) and the code fact it contradicts. Fixed by updating the doc — in the same commit as the finding when trivial, otherwise via its own `fix/` branch. Audit checklist: AGENTS.md §Docs maintenance. Verified against the code, never against other docs.

- `repair.py:442` + the per-file guard (~505–520) + `docs/dev/design.md:405` — the Markdown repair mode's B89 docstring/comment/doc say the per-file guard handles "a decode error", but the md read uses `errors="replace"` (repair.py:442), so a UnicodeDecodeError cannot arise on that path; the strict-read trigger lives only in the epub rebuild path (`make_epub`, epub.py). Fixed directly in the recording commit — all three surfaces reworded (the `ValueError` arm stays: it guards repair/triage edge cases). Cross-ref: B89.

