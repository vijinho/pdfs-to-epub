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

### User Interaction
Prompt early on ambiguous specs, missing repro steps, or permission needed.

### Completion
Fix committed; relevant tests pass; new bugs logged.

---

## A. Critical

(empty)

## B. High

(empty)

## C. Medium

(empty)

## D. Low

- [ ] B27 (2/10). macOS hardware probes return unknown/0 — `detect_cpu_model()` reads `/proc/cpuinfo` and `detect_ram_mb()` reads cgroup/`/proc/meminfo`, both Linux-only, so on macOS they return `"unknown"`/`0` (GPU likewise unknown on Apple Silicon). Repro: on m1pro, `.venv/bin/python -c "from pdfs_to_epub.hardware import detect_cpu_model, detect_ram_mb; print(detect_cpu_model(), detect_ram_mb())"` → `unknown 0`. Expected vs actual: a CPU model name and total RAM on macOS vs `unknown`/`0`. Surfaces in `--info`, the run summary, and the item-20 benchmark `hw` fingerprint (ryzen rows are complete; m1pro rows show the gap). Decision (2026-12-28): filed during roadmap-20 verification on m1pro; low impact — `auto_parallel()` has a macOS core-count tier that needs no RAM, and the gap is display/fingerprint-only; fix = sysctl-based probes (`machdep.cpu.brand_string`, `hw.memsize`) — pending on its own `fix/B27-…` branch.

## E. Not bugs (by design / out of scope)

- `cli.py` `live_window = window_count + len(_handle_jobs)` — `_handle_jobs` is appended-only, but it is drained only in the post-loop drain phase, so during the loop it equals exactly "dispatched but unhandled"; the window math uses it only for the printed count. Display-only; not a logic defect.
- `cli.py` EPUB-rebuild branch marks `key` done before the background EPUB job outcome is known — now tracked separately via the `epub_done` key in `.progress.json` (true = built, absent = legacy fallback); `done` still tracks OCR/metadata. Decision (2026-12-27): kept as-is; the `epub_done` key is the new source of truth for EPUB outcomes.

## F. Documentation inconsistencies (docs vs code)

Home for doc-vs-code drift: each entry names the stale surface (file:line) and the code fact it contradicts. Fixed by updating the doc — in the same commit as the finding when trivial, otherwise via its own `fix/` branch. Audit checklist: AGENTS.md §Docs maintenance. Verified against the code, never against other docs.

(empty)

