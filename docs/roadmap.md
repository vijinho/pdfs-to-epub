# ROADMAP — possible future improvements

Last reviewed: 2026-12-28 — items 21–23 added (21: unified `--gui` launcher entry point; 22: AppImage distribution — exploration needed, not a confirmed shoe-in; 23: CLI-args→GUI settings bridge — depends on 21)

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
- **One item at a time.** Do not start work on a second roadmap item until the current one is fully implemented, tested, and merged.
- **No scope creep.** A roadmap item covers exactly what its title and detail describe. If the work expands, split it into a new item.
- **No bug-fixing in disguise.** If the "improvement" is actually a confirmed defect, file it in `BUGS.md` instead.

### Per-Item Cycle
Work through each item in this exact order:

1. **Understand** — Read the item. Confirm the motivation is still valid and the approach is feasible. If blocked, stop and ask the user.
2. **Decide** — Propose ranked options to the user, ask for a choice, record the decision in the entry (append `Decision (YYYY-MM-DD): <chosen approach>.`).
3. **Implement** — Create the working branch `roadmap/<N>-<slug>` off `main` and make the change there. Keep it focused; do not refactor unrelated code in the same edit.
4. **Check for new issues** — Review the changed code for side effects, regressions, or newly introduced bugs. If you find one, file it in `BUGS.md` (do not fix it here unless it's a direct regression of this item's change).
5. **Test** — Run the relevant test suite on the branch. Confirm the improvement works and no existing tests fail.
6. **Land** — Only after steps 1–5 are complete: squash-merge the branch into `main` with a conventional commit message (e.g., `feat(docker): add docker-compose.yml for one-command setup`), then delete the branch. The CHANGELOG entry, docs updates, and ticking/removing the roadmap item happen on the branch and land inside the squash commit. Docs updates follow the canonical-home rule (AGENTS.md §Docs maintenance): update the doc that owns the changed fact; every other mention is a summary + link.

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
- Memoized hardware probes — `detect_vram_mb()`/`detect_cpu_cores()`/`detect_ram_mb()` are already `@cache`'d; nothing left to memoize. Decision (2026-12-28): no action (by design) — former roadmap item 16, closed as moot.
- OCR language handling — the surya backend has no language flag (Surya 2.5 auto-detects 90+ languages); `lang` feeds the EPUB front matter only. Verified end-to-end on the English EcoFlow STREAM sample (2026-12-28): correct English throughout, no gap. Decision (2026-12-28): no action (by design) — former roadmap item 19; add a per-PDF language override only if a future backend accepts a language flag.

## B. Improvements

- [ ] 21. (2/10) Unified launcher entry point — add a `--gui` flag to `pdfs-to-epub.sh`: detected at the top of the script, the shim execs `"${SCRIPT_DIR}/launch-gui.sh"` with the remaining args forwarded (SCRIPT_DIR-relative, cwd-independent; `launch-gui.sh` keeps all GUI flag semantics, env resolution, and exit codes). One CLI entry point for both CLI and GUI. All other launcher files stay intact (`launch-gui.command`/`.bat`, `gui/`, `cli.py`, `platform.py`); the duplicated NVIDIA/env-scan stanzas between the two sh scripts stay as-is (dedupe into `scripts/lib/` = separate future item). Motivation: a single documented entry point reduces surface confusion; the dispatch block stays small and self-contained so a future AppImage bundle (item 22) can reuse or bypass it cleanly. Decision (2026-12-28): option 1 — delegate to `launch-gui.sh` (exec, remaining args forwarded); option 2 (inline GUI logic + dedupe) and option 3 (Python-level `--gui` in `cli.py`) rejected for this item. Arg handling: option 1 — `--gui` accepted at any position, stripped, remaining args forwarded verbatim to `launch-gui.sh` (its existing flag rules apply: enforce flags, `--` forwarding, unknown flag → exit 2).
- [ ] 22. (8/10) AppImage distribution — exploration needed, not a confirmed shoe-in — ship a self-contained AppImage so the project runs without a repo checkout or conda setup. GUI-first target (the Dockerfile precedent: CLI in a container, GUI on the host — an AppImage would cover the GUI surface; the unified `--gui` launcher from item 21 would give the bundle a stable entry point). Open questions for the exploration pass: bundle the surya + GPU stack vs resolve it from the host (the Dockerfile chose host GPU passthrough — bundling torch/surya is large); GUI-only vs CLI-in-bundle; packaging tooling (`linuxdeploy` vs `appimage-builder`); size budget; read-only-mount behaviour (launchers must stay SCRIPT_DIR-relative — item 21's tests pin cwd-independence). Difficulty tag is a placeholder (8/10 — GPU/conda stack territory); re-estimate when the exploration starts. Decision line recorded when the item's cycle begins.
- [ ] 23. (4/10) CLI-args→GUI settings bridge — depends on item 21's `--gui` dispatch: when the GUI is launched via `pdfs-to-epub.sh --gui <cli args>`, a Python helper in `pdfs_to_epub/` maps the mappable CLI flags (--dpi, --parallel, --ocr-backend, --lang, output dir → `output_dir`, --calibre, --strict-epub, --window → running-hours keys) and merge-writes them into the resolved settings.yml (only the passed keys; fonts/theme preserved) before the GUI launches; unmappable CLI-only flags (--pages, --force-ocr, --benchmark, --json, --watch, --cleanup, …) warn once and are ignored. The write is persistent — values also apply to later plain GUI launches; documented in docs/settings.md + docs/user-guide.md. Motivation (verified 2026-12-28): the GUI ignores argv entirely (no argparse / `sys.argv` reads in `pdfs-to-epub-gui.py` or `gui/`), so settings.yml is the only channel that reaches the GUI. Decision (2026-12-28): option 1 — split from item 21 (21 stays pure delegation, ships first); Python helper + merge-write into the resolved settings.yml (persistent write accepted and documented); one-shot override via GUI argv parsing deferred (would touch `gui/` files).

