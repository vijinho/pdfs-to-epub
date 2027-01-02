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

## C. Medium

- [x] B111 (2/10). Docker-runtime servers defer every run against their stale sentinel — `server_health_check`'s B105 stale-sentinel escape requires an INT dead pid (`pid is not None and not _pid_alive(pid)`), but the docker runtime never records a host pid (the sentinel carries `pid: null` — the container's pid lives in its own namespace), so a stale docker sentinel that fails the probe twice falls through to DEFER and the cold-start spawn that would overwrite the record never fires. Every OCR run on a docker-runtime host after the server exits between runs defers its first book(s) (live observation: a highcap pass on the docker-runtime host deferred pre-dispatch, "pid unknown"). Repro: sentinel `{"port": N, "pid": null, "runtime": "docker"}` + /health unreachable twice → deferred. Expected vs actual: a pid-null docker sentinel reads as a cold start (the spawn overwrites the record); it deferred instead. Decision (2027-01-02): fix — treat a pid-null sentinel as a cold start when `runtime == "docker"` (scoped to the runtime that never records a host pid; a pid-null record on any other runtime keeps the defer — conservative boundary; the external-URL gate stays — no local spawn to fall back to). Hermetic pins: pid-null + docker → cold start; pid-null non-docker → defer; the dead-int-pid and live-pid behaviours keep their B105 pins. Host-side workaround applied on the affected server (sentinel deleted → cold start → fresh container). Landed in the fix commit — the CHANGELOG fix line is the durable record.

## D. Low

- [ ] B112 (2/10). GPU vendor silently "unknown" on driver-present/no-CLI boxes — `hardware.detect_gpu_vendor`'s last-resort driver-file fallback (`pdfs_to_epub/hardware.py` ~360) reads `/proc/driver/nvidia/gpu` and returns its raw content (the device line, e.g. "NVIDIA GeForce RTX 5060 Ti"), not the vendor string "nvidia" — so every downstream `vendor == "nvidia"` comparison fails (`gpu_enabled`, the ggml backend-lib priority, the benchmark fingerprint) and the GPU is silently treated as absent on a machine with the NVIDIA kernel driver loaded but no nvidia-smi/nvcc on PATH. Repro: no CLI tools + `/proc/driver/nvidia/gpu` present → `detect_gpu_vendor()` returns the device line instead of "nvidia". Expected vs actual: the fallback returns the vendor string "nvidia" (the model name stays unprobeable without the CLI — `detect_gpu_vendor_and_name` already reports "NVIDIA GPU" for exactly this vendor-known/no-tool case). Decision (2027-01-02): fix — the fallback returns "nvidia" on driver presence, mirroring env.sh's `/proc/driver/nvidia/version` presence check (`scripts/lib/env.sh` lines 52/244 precedent); pin the fallback in tests.

- [x] B110 (1/10). Inbox observation-window tests are timing-fragile — tests/test_inbox.py's two arrival tests each delivered a single PDF drop at +0.3 s inside a 1.5 s window; the watchdog path's `observer.start()` establishes the inotify watch asynchronously, so under CI load the drop can land before the watch exists and its single event is lost — `seen` read 0 on the py3.12 CI leg of run 53226715830 (the test passes locally 3/3). The polling fallback test shared the single-drop shape (a thread delayed past the deadline reads 0 too). Repro: CI run 53226715830 test (py3.12) — test_observe_arrivals_watchdog_counts_arrivals `assert 0 >= 1`. Expected vs actual: each test observes at least one arrival deterministically; a single drop under load occasionally misses the watch/window. Decision (2027-01-02): fix — both helpers repeat the drop five times through the window (every 0.25 s, last drop ~1.25 s) so any watch establishment or poll cycle catches one; the assertion stays `seen >= 1` (the contract is unchanged, only the test shape is hardened; same file/root cause — shared pass). Landed in the fix commit — the CHANGELOG fix line is the durable record.

- [x] B109 (2/10). Heartbeat `queued` double-counts drain-side skips — `_Heartbeat._emit_line` subtracts `st.skipped` alongside `len(st._handle_jobs)`, but `st.skipped` conflates two families: the dispatch-side inline done-skip (run_state.py ~800 — not dispatched, never enters `_handle_jobs`, needs the subtraction) AND the `handle()`-side skips (the existence-only statuses — failed/retries-exhausted books whose Markdown survives, ~389-400, plus the dry-run already-converted branch — both dispatched, already subtracted once via `len(_handle_jobs)`). The second family is therefore subtracted twice: a heartbeat firing during/after the drain (B106 stop-drain, a long EPUB wait) reads `queued` low by the drain-side skip count. Repro: a resumed run where a failed book's md survived (dispatched → process_pdf "skipped" → handle() epub_ok_skip) observed via a mid-drain heartbeat — `queued` under-reads by one per such book. Expected vs actual: `queued` subtracts each family exactly once at every beat; it double-subtracts the drain-side family during/after the drain only (mid-run exact — handle() hasn't fired; full drain clamps to 0 — masked). Decision (2027-01-02): fix — the queued formula subtracts a dedicated dispatch-side counter (`st.dispatch_skipped`, incremented at the inline done-skip site) instead of `st.skipped`; `st.skipped` stays the total for the summary/completed formula, and the drain-side skips remain counted exactly once via `len(_handle_jobs)`. Each family counts exactly once at every beat. (Superseding the drafted decision's drain-side-counter + derived subtraction with a direct dispatch-side counter — cleaner and robust against future handle() branches.) Observability-only (no gating consumer); landed on its own `fix/B109-…` branch — the CHANGELOG fix line is the durable record.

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

