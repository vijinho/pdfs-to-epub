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
- **One bug at a time.** Finish and commit before starting the next.
- **Exception:** Directly related bugs (same root cause, same file/pass) may share a pass, stated explicitly.
### Per-Bug Cycle
Understand → Decide → Fix → Check for new bugs → Test → Commit.

### User Interaction
Prompt early on ambiguous specs, missing repro steps, or permission needed.

### Completion
Fix committed; relevant tests pass; new bugs logged.

---

## A. Critical

(empty)

## B. High

- [x] B1 (4/10). `verify.py` double definition of `_tool_version` — second definition shadows the first, so `_pandoc_version`/`_epubcheck_version` call it with 2 args → TypeError. `probe_environment()` crashes; `--snapshot` fails (caught → exit 2), `--verify`/`--verify-restore` crash uncaught. Repro: `python -c "from pdfs_to_epub.verify import probe_environment; print(probe_environment())"`. Expected vs actual: dict / TypeError. Decision (2026-12-27): rename the dict-extractor to `_extract_version`.

## C. Medium

- [x] B2 (3/10). `cli.py` — `_wait_for_window` prints via raw `print()`, bypassing the `--json` silencing shim → stdout gets non-JSON noise with `--json --window`. Decision (2026-12-27): thread the `_print` shim through.
- [x] B3 (2/10). `setup.sh` vs `scripts/lib/env.sh` — pandoc treated as advisory NOTE in Step 1 but required by `env_missing` (Step 4 fails setup on pandoc-less machines). Decision (2026-12-27): make pandoc required; fail Step 1 fast with a clear message.
- [x] B4 (2/10). `.github/workflows/release.yml` coverage floor 50 vs CI's 60 — release gate weaker than CI. Decision (2026-12-27): align release.yml to 60.
- [x] B5 (3/10). `tests/helpers.py` — `fake_backend.run` swallows `page_range` kwarg, so page-range behavior is untestable through the fake. Decision (2026-12-27): record `page_range` in the recorded call.

## D. Low

- [x] B6 (2/10). `launch-gui.sh` silently forwards unknown flags to the GUI instead of rejecting (exit 2, like ensure-env.sh). Decision (2026-12-27): default case rejects unknown flags.
- [x] B7 (2/10). `launch-gui.sh` enforce-flag loop execs ensure-env with ALL enforce args in one go; `--check --no-install` relies on last-wins MODE overwrite. Decision (2026-12-27): validate at most one enforce flag.
- [x] B8 (1/10). `pdfs-to-epub.sh` — `ENV_PY="$(bash ensure-env.sh)"` under `set -e` exits silently on ensure-env failure. Decision (2026-12-27): explicit error message + exit 1.
- [x] B9 (1/10). `scripts/release.sh` assumes `.venv/bin/ruff`/`.venv/bin/python` exist — bare error on fresh checkout. Decision (2026-12-27): guard with a readable message.
- [x] B10 (2/10). `pipeline.py:746` — `auto_parallel(detect_vram_mb(), cpu_cores)` omits `ram_mb`, silently skipping low-RAM scaling on CPU-only boxes. Decision (2026-12-27): pass `detect_ram_mb()`.
- [x] B11 (1/10). `tests/test_pages.py:78` — vacuous `assert True` after a no-op `_remap_page_numbers`. Decision (2026-12-27): assert the payload is unchanged.

## E. Not bugs (by design / out of scope)

- `epub_jobs.py` `wait_all` with `kill_on_timeout=False` (GUI) leaves a timed-out job running — intentional (documented in the docstring): the GUI intentionally does not kill background EPUB builds. Reaping is best-effort.
- `cli.py` `live_window = window_count + len(_handle_jobs)` — `_handle_jobs` is appended-only, but it is drained only in the post-loop drain phase, so during the loop it equals exactly "dispatched but unhandled"; the window math uses it only for the printed count. Display-only; not a logic defect.
- `cli.py` EPUB-rebuild branch marks `key` done before the background EPUB job outcome is known — consistent with the converted path (which sets `done` at _handle time); `done` tracks OCR/metadata, EPUB generation is tracked separately. Design choice; changing would alter progress semantics (needs a spec decision).

## F. Documentation inconsistencies (docs vs code)

(empty)
