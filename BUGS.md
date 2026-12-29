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
> B48–B50 share one pass (same file, same root cause: success-only fakes).
> The refactor protocol forbids editing tests *for the refactor* — this
> backlog is the separate test-quality workstream.

- [ ] B48 (2/10). Shared backend fake is success-only — `tests/helpers.py:267` `fake_backend.is_available()` always True, `run()` always writes the md; unavailable/failure branches unreachable in every e2e test. Repro: make the backend unavailable — e2e tests still pass. Expected vs actual: expected the unavailable branch exercised; actual the fake never fails. Decision (2026-12-30): add opt-in failure modes (`available=False`, raising `run`) + one test per branch.
- [ ] B49 (2/10). OCR-results fake is success-only — `tests/helpers.py:307` `fake_ocr_writing_results` always returns `("ok\n", 0)`; non-zero rc / missing results.json invisible. Repro: return rc 1 — callers still see success. Expected vs actual: expected a failing rc visible; actual the fake pins success. Decision (2026-12-30): parameterise rc + payload; assert on a failing rc.
- [ ] B50 (2/10). EPUB-job fakes all succeed — `tests/helpers.py:350/369` `no_epubs`/`no_gui_epubs` fake jobs at rc 0; the "EPUB failed" branch unreachable. Repro: fail a job — the suite reports the same. Expected vs actual: expected the failed-job branch reachable; actual every fake rc 0. Decision (2026-12-30): allow `rc=1`; add a failed-job test.
- [ ] B51 (1/10). QMessageBox.warning assignment leaks across the session — `tests/test_gui_widgets.py:169` assigns a plain lambda to the shared PySide6 class, never restored. Repro: run the widget test, then any test using `QMessageBox.warning` — sees the leaked lambda. Expected vs actual: expected the real method restored; actual the mutation persists session-wide. Decision (2026-12-30): `monkeypatch.setattr(module.QMessageBox, "warning", ...)`.
- [ ] B52 (1/10). Silent return hides an unrun test — `tests/test_new_features.py:14` `if result is None: return` skips the whole body; always passes without conda. Repro: run without conda.sh — reports pass. Expected vs actual: expected a visible skip; actual a silent green pass. Decision (2026-12-30): `pytest.skip("no conda.sh")`.
- [ ] B53 (2/10). Presence-only asserts on the info report — `tests/test_info.py:9` asserts label strings only; an all-`None` report passes; pollutes 12 `@cache` probes. Repro: return all None — still passes. Expected vs actual: expected concrete values under patched probes; actual label presence only. Decision (2026-12-30): monkeypatch the hardware probes, assert values, clear the `@cache` probes in a fixture.
- [ ] B54 (2/10). Key-presence-only asserts — `tests/test_info.py:23` asserts key presence, never a single value. Repro: same as B53 — passes with no real values. Expected vs actual: expected field values asserted; actual presence only. Decision (2026-12-30): assert concrete field values under patched probes.
- [ ] B55 (1/10). Arg-blind auto_parallel fake — `tests/test_refactor_helpers.py:55` fake ignores its arguments; wrong vram/cores/ram undetected. Repro: pass wrong hardware values — assertion passes. Expected vs actual: expected the exact call asserted; actual the fake discards args. Decision (2026-12-30): record args in the fake; assert the exact call.
- [ ] B56 (1/10). Dead conjunct makes the assertion unfalsifiable — `tests/test_structure.py:662` `and n in t` is False for all 12 pairs, so `any(...)` is constant False. Repro: read the comprehension — the conjunct short-circuits every pair. Expected vs actual: expected the fusion pinned; actual the disjunct never fires. Decision (2026-12-30): drop the dead conjunct; assert the fusion directly (line 664 stays the real pin).

## C. Medium

- [ ] B57 (1/10). Only test in the suite with zero assertions — `tests/test_pattern_review.py:137` never asserts; the "logs" half unverified. Repro: read the test — no assert. Expected vs actual: expected the logging pinned; actual nothing asserted. Decision (2026-12-30): add a caplog assertion (cf. `test_book_quality.py:182`).
- [ ] B58 (1/10). Power test docstring/body mismatch — `tests/test_power.py:96` mW card added but the µW card still wins; the `raw / 1e3` branch never runs. Repro: run the test — mW card unreachable. Expected vs actual: expected the mW conversion branch exercised; actual the µW cap wins. Decision (2026-12-30): make the mW card the highest cap.
- [ ] B59 (1/10). Self-derived expectation restates the dispatch — `tests/test_verify.py:153` builds `expected` from `detect_platform()` with an `if expected:` guard. Repro: read — expected mirrors the code under test. Expected vs actual: expected an independent expectation; actual the test restates the dispatch. Decision (2026-12-30): build `expected` from a fixed platform list.
- [ ] B60 (1/10). 4-way membership covers every status — `tests/test_bug_fixes.py:64` `in ("built","failed","skipped","pending")` accepts any outcome. Repro: any status passes. Expected vs actual: expected the exact status; actual any of four. Decision (2026-12-30): assert the exact expected status.
- [ ] B61 (1/10). Trivial disjunct — `tests/test_gui_widgets.py:32` `isEnabled() is False or text()=="▶ Convert"`: the second disjunct always true. Repro: read — the disjunct never fails. Expected vs actual: expected the disabled state pinned; actual one always-true side. Decision (2026-12-30): assert `isEnabled() is False` alone.
- [ ] B62 (1/10). Asserts on the mock, not the effect — `tests/test_gui_worker.py:572` checks the `_append_benchmark_row` call, not its result. Repro: mock called, no file written — test passes. Expected vs actual: expected the effect asserted; actual the call recorded. Decision (2026-12-30): assert `not hist.exists()` (cf. `:415`).
- [ ] B63 (1/10). Docstring claims a drain the test never checks — `tests/test_run_state.py:226` no progress `done`/`make_calls` assertion. Repro: read — drain effect unasserted. Expected vs actual: expected the drain pinned; actual side effects unchecked. Decision (2026-12-30): assert the drain effect.
- [ ] B64 (1/10). Inverted guard leaves the expected state unchecked — `tests/test_book_quality.py:240` `if queue_path.exists():` skips the assertion when the queue is absent (the expected state). Repro: queue absent — no assertion runs. Expected vs actual: expected absence asserted unconditionally; actual only the present branch checks. Decision (2026-12-30): assert absence unconditionally.
- [ ] B65 (1/10). 2-value rc window + guard — `tests/test_setup_scripts.py:39/48/70/76` `rc in (0,1)` accepts either outcome; `if rc==1:` skips the MISSING check (`:57-64`). Repro: either rc passes; MISSING branch conditional. Expected vs actual: expected the exact rc per stubbed host; actual a 2-value window. Decision (2026-12-30): assert the exact rc per stubbed host.
- [ ] B66 (1/10). Trivial disjuncts across five files — `test_setup_scripts.py:49`, `test_setup_scripts_isolated.py:317`, `test_orchestration.py:95`, `test_pattern_review.py:173`, `test_epub_integration.py:69`: one side always satisfiable (`"manual"`, `wait is None`, `>=1`). Repro: read — one disjunct never fails. Expected vs actual: expected both branches pinned; actual one always true. Decision (2026-12-30): split into two assertions, one per branch.
- [ ] B67 (2/10). Wall-clock flake in power tests — `tests/test_power.py:154/186/216/238/267` real sleeps + `approx(abs=3.0)`; `:267` mutates the private `s._t0`. Repro: run under load — timing asserts flake. Expected vs actual: expected a frozen/injected clock; actual real sleeps. Decision (2026-12-30): freeze/inject the clock; assert via the public API.
- [ ] B68 (1/10). Poll-count coupling via sleep side effects — `test_gui_widgets.py:247`, `test_inbox.py:34/119/127`: a `time.sleep` callback mutates the fixture between polls. Repro: read — stability driven by sleep timing. Expected vs actual: expected count-driven stability; actual sleep side effects. Decision (2026-12-30): drive stability by count, not sleep side effects.
- [ ] B69 (2/10). Env-dependent repo-root probe — `tests/test_benchlog.py:119` `find_repo_root(tmp_path/"elsewhere") is None` walks past `tmp_path` into the real tree. Repro: run inside a checkout — the walk finds a real ancestor. Expected vs actual: expected a sealed tree; actual the ancestor scan escapes tmp_path. Decision (2026-12-30): stub the ancestor scan or chdir into a sealed tree.
- [ ] B70 (1/10). Tautology — `tests/test_new_features.py:38` expected rc recomputed from the same `report["tools"]`. Repro: read — the expectation mirrors the source. Expected vs actual: expected a hard-coded rc; actual recomputed from the same data. Decision (2026-12-30): hard-code the expected rc per fixture.
- [ ] B71 (1/10). Unchecked second rc + missing no_conda — `tests/test_ocr_backend.py:189` assigns a second rc, never asserts; no `no_conda`. Repro: read — the second rc is dead. Expected vs actual: expected both rcs asserted under no_conda; actual one unchecked. Decision (2026-12-30): assert it; add `no_conda(monkeypatch)`.
- [ ] B72 (1/10). Substring match too broad — `tests/test_toc.py:15` `"## Common" in out` also matches `"## Common2"`. Repro: emit `## Common2` — passes. Expected vs actual: expected the exact heading; actual a prefix match. Decision (2026-12-30): match on line equality.
- [ ] B73 (2/10). cover_for cache untested — `pipeline.py:849` / `cover_for()` has no test; a stale `(pdf, out_dir)` entry undetected. Repro: grep the tests — none call it. Expected vs actual: expected the cache invalidated and re-resolved; actual no coverage. Decision (2026-12-30): add a test that invalidates the cover and re-resolves. (Production-function coverage gap.)
- [ ] B74 (1/10). Module state leaked between tests — `tests/test_lm_correction.py:669-670/707-708` `_MLX_STATE` mutated directly, never restored; `mlx_generate` short-circuits on it. Repro: run in sequence — later tests see the mutated state. Expected vs actual: expected save/restore; actual direct mutation. Decision (2026-12-30): save/restore in a fixture.
- [ ] B75 (1/10). Wide tolerance window — `tests/test_ocr_preprocess.py:141` `abs(abs(est)-1.72) <= 1.0` accepts `(0.72, 2.72)`. Repro: est 0.72 — passes. Expected vs actual: expected the measured tolerance; actual ±1.0. Decision (2026-12-30): tighten to the measured tolerance.


## D. Low

- [ ] B76 (1/10). Substring matches in docs-sync — `tests/test_docs_sync.py:35/47` `--v` satisfied by `--verbose`; same for settings keys. Repro: a flag sharing the prefix passes. Expected vs actual: expected whole tokens; actual substring. Decision (2026-12-30): match whole tokens.
- [ ] B77 (1/10). Over-broad stdlib patch — `tests/test_corpus_verify.py:88` patches stdlib `shutil.which` for all libraries in-test. Repro: read — the patch leaks beyond the module under test. Expected vs actual: expected `cv.shutil` patched only; actual the stdlib module. Decision (2026-12-30): patch the `cv.shutil` reference only.
- [ ] B78 (1/10). Presence-only date assert — `tests/test_metadata.py:48` `assert "date:" in text` never checks the value. Repro: any date passes. Expected vs actual: expected the value asserted; actual presence. Decision (2026-12-30): assert `date.today().isoformat()` (cf. `:152`).
- [ ] B79 (1/10). Floor instead of equality — `tests/test_corpus_verify.py:248` `findings_total >= 2` passes on inflation. Repro: three findings — passes. Expected vs actual: expected exactly the audited findings; actual a floor. Decision (2026-12-30): assert `== 2`.
- [ ] B80 (1/10). Weak version check — `tests/test_check_latest_deps.py:165` `re.match(r"^\d", v)` only. Repro: any digit-leading string passes. Expected vs actual: expected exact pinned versions; actual a digit check. Decision (2026-12-30): assert exact pinned versions.
- [ ] B81 (1/10). QApplication singleton leak — `tests/helpers.py:402` `qapp()` `_APP` + `setdefault("QT_QPA_PLATFORM")` never unset. Repro: run gui tests then others — the env stays set. Expected vs actual: expected env restored in teardown; actual persistent. Decision (2026-12-30): restore env in teardown.

## E. Not bugs (by design / out of scope)

- `cli.py` `live_window = window_count + len(_handle_jobs)` — `_handle_jobs` is appended-only, but it is drained only in the post-loop drain phase, so during the loop it equals exactly "dispatched but unhandled"; the window math uses it only for the printed count. Display-only; not a logic defect.
- `cli.py` EPUB-rebuild branch marks `key` done before the background EPUB job outcome is known — now tracked separately via the `epub_done` key in `.progress.json` (true = built, absent = legacy fallback); `done` still tracks OCR/metadata. Decision (2026-12-27): kept as-is; the `epub_done` key is the new source of truth for EPUB outcomes.

## F. Documentation inconsistencies (docs vs code)

Home for doc-vs-code drift: each entry names the stale surface (file:line) and the code fact it contradicts. Fixed by updating the doc — in the same commit as the finding when trivial, otherwise via its own `fix/` branch. Audit checklist: AGENTS.md §Docs maintenance. Verified against the code, never against other docs.

(empty)

