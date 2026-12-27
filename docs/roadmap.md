# ROADMAP — possible future improvements

Last reviewed: 2026-12-27 — post bug-hunt pass

Work items with no confirmed defect — improvements and optimizations, ordered roughly by impact. None are committed or promised; suggestions to evaluate.

## Entry Format

- `- [ ] N. (R/10) <title> — <detail / motivation>.`
- R = difficulty 1 (easy) .. 10 (hard), estimated at add time — never re-estimate mid-flight.
- N is a global sequential number (1, 2, 3, …) shared across all sections.

## Lifecycle

- **Open:** `- [ ]`
- **Done:** tick the box (`- [x]`) and remove the item in the same commit — removal = shipped. Closed items live in `CHANGELOG.md` (`feat: ...` or `perf: ...` entries).
- **Rejected / out of scope:** move to section A with a Decision line. Do not delete.
- **Escalated to a bug:** if working on a roadmap item uncovers a confirmed defect, file it in `BUGS.md` with a B-number and cross-reference it here. The roadmap item stays open (or is closed if the fix was the whole point).

## Workflow

### Scope & Ground Rules
- **One item at a time.** Do not start work on a second roadmap item until the current one is fully implemented, tested, and committed.
- **No scope creep.** A roadmap item covers exactly what its title and detail describe. If the work expands, split it into a new item.
- **No bug-fixing in disguise.** If the "improvement" is actually a confirmed defect, file it in `BUGS.md` instead.

### Per-Item Cycle
Work through each item in this exact order:

1. **Understand** — Read the item. Confirm the motivation is still valid and the approach is feasible. If blocked, stop and ask the user.
2. **Decide** — Propose ranked options to the user, ask for a choice, record the decision in the entry (append `Decision (YYYY-MM-DD): <chosen approach>.`).
3. **Implement** — Make the change. Keep it focused; do not refactor unrelated code in the same edit.
4. **Check for new issues** — Review the changed code for side effects, regressions, or newly introduced bugs. If you find one, file it in `BUGS.md` (do not fix it here unless it's a direct regression of this item's change).
5. **Test** — Run the relevant test suite. Confirm the improvement works and no existing tests fail.
6. **Commit** — Only after steps 1–5 are complete, commit with a conventional message (e.g., `feat(docker): add docker-compose.yml for one-command setup`).

### User Interaction
- **Prompt early.** The moment you hit a decision point that requires user input (ambiguous scope, multiple valid approaches, missing context, permission to proceed), **stop and ask immediately** with a numbered list of concrete options.
- Do not guess, do not proceed silently, and do not batch multiple questions together. One decision point per prompt.

### Completion
A roadmap item is **done** when:
- The implementation is committed.
- All relevant tests pass.
- Any newly discovered bugs are filed in `BUGS.md`.

## Separation from `BUGS.md`

| | `BUGS.md` | `ROADMAP.md` (this file) |
|---|---|---|
| Contains | Confirmed defects | Improvements with no confirmed defect |
| Numbering | B1, B2, … (global) | 1, 2, 3, … (global) |
| Severity sections | Yes (A–E) | No — ordered by impact |
| When to file | A reproducible defect exists | An improvement is desired but nothing is broken |

A roadmap item that fixes an existing bug cross-references the B-number and never re-lists the defect.

---

## A. Out of scope (by design)

Permanent design decisions — kept for context, not work items.

- Non-PDF inputs (e.g. DOCX, images) — the pipeline is PDF-only. Decision (2026-12-25): no action (by design).
- Non-EPUB3 output formats — EPUB3 is the only deliverable. Decision (2026-12-25): no action (by design).
- Real-time / streaming OCR — surya emits a single pass; batch-first is the design. Decision (2026-12-26): no action (by design).
- Windows — pipeline is POSIX-only; `platform.py` raises `UnsupportedPlatformError` deliberately. Decision (2026-12-26): no action (by design), revisit only with a real need.
- DRM / protected PDFs — not supported, no plan. Decision (2026-12-26): no action (by design).

## B. Improvements

- [ ] 1. (4/10) CLI/GUI folder-structure preservation — `find_pdfs`/`md_path_for` in `pdfs_to_epub/pipeline.py` flatten source subfolders into one output tree. Mirror CLI behavior in the GUI (add a "Preserve folder structure" toggle beside the existing output-dir row) and add a CLI/GUI test with mixed subfolder PDFs.
- [ ] 2. (3/10) Unify EPUB timing across GUI and CLI — `EpubJobTracker.wait_all` timeouts are display-only in the GUI; `surya_worker.py` and `cli.py` each drive progress bars with slightly different polling cadence. Extract a shared `wait_with_progress` helper into `epub_jobs.py`.
- [ ] 3. (5/10) `--window` quota enforcement — the window pause currently only sleeps outside the window; nothing caps files-per-window. Decide: enforce a per-window cap in `cli.py` (`window_count` already tracked) or document the design in `docs/user-guide.md`.
- [ ] 4. (3/10) `verify.py` probe-only hardening — after the `_tool_version` rename, add a `--check` dry-run mode that reports missing tools without writing `--snapshot` files; wire it into `launch-gui.sh --check` (currently only verifies the conda env).
- [ ] 5. (6/10) `.progress.json` hardening — stale `done` marks whose deliverable is gone are caught in the loop but only downgraded to "untracked" via a second re-scan. Replace with a single `reconcile_progress(progress, source, output)` pass in `progress.py` and reuse it from both the CLI loop and the GUI resume path.
- [ ] 6. (4/10) Structured JSON output for failures — `cli.py` currently emits `failures` only in the human report; add a `--json` failures array + per-PDF status codes so automation can retry failed files without re-reading Markdown.
- [ ] 7. (5/10) OCR-stage GPU pass-through — `surya_worker.py` + `ocr.py` already resolve `backend_unavailable_warning`; make the CLI honor a `--backend` flag that persists into settings.yml (currently only `auto_parallel_for`) and test the fallback chain (surya → marker_single → surya) once in one place.
- [ ] 8. (4/10) EPUB cover-image path caching — `cover_image()` in `cli.py` is re-resolved per PDF; cache per source tree in `pipeline.py` and reuse in the GUI worker.
- [ ] 9. (3/10) `.progress.json` compaction — append-only JSONL-ish growth is fine today but nothing prunes `failed` entries on successful re-run; add a `prune_stale` step at the start of each run.
- [ ] 10. (7/10) Resume after Ctrl-C — `_stop_requested` breaks the loop but in-flight dispatched workers are not joined before exit; make the drain always join workers and flush `.progress.json` so a crash-resume is exact.
- [ ] 11. (6/10) GUI settings migration — `settings.py` reads `settings.yml` directly; add a `migrate_settings()` and a `docs/settings.md` schema table so the next schema bump is mechanical.
- [ ] 12. (5/10) `pdfs-to-epub-gui.py` decomposition — 1,659-line monolith; split into `gui/` package (app, worker, widgets, settings panel, log console) with the same public entry.
- [ ] 13. (4/10) Orphan temp-file cleanup — `cleanup.py` removes intermediate Markdown files; extend it to sweep `.tmp` files, lock files and stray `.progress.json` copies older than 24h (with a `--dry-run`).
- [ ] 14. (8/10) Benchmark suite — `docs/benchmarking.md` exists; add a `bench.py` that runs a fixture tree through the pipeline N times and appends JSON rows to a `benchmarks/history.jsonl` for trend tracking (CPU/GPU/VRAM columns already collected by `hardware.py`).
- [ ] 15. (6/10) Docker reproducibility — `Dockerfile` copies only `pdfs_to_epub/`; add the package's own static-asset test and a `docker run --rm <img> --check` path so CI can smoke-test the image without pulling Surya/torch.

