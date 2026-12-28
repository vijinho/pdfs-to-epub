# ROADMAP — possible future improvements

Last reviewed: 2026-12-28 — shipped items removed; items 18–20 added (research pass)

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

## B. Improvements

- [ ] 18. (5/10) Born-digital fast path — use the PDF's embedded text layer instead of OCR when a page already has good text: per-page extraction via pypdfium2 (lazy import — it is the optional `metadata` extra; fall back to OCR when absent), a per-page char-count/image-coverage threshold to decide text-layer vs OCR, a `--force-ocr` override, and the chosen mode recorded per page in `quality.json`. Motivation: digital-native PDFs currently pay full OCR cost, and their clean text has zero OCR errors. Decision (2026-12-28): confirmed by maintainer — implement as recorded: per-page decision (hybrid PDFs supported: text pages use the layer, image pages get OCR'd), `--force-ocr` override, mode recorded per page in `quality.json`; no new dependency.
- [ ] 19. (4/10) OCR language handling — `surya_ocr` CLI has no language flag (verified 2026-12-28 via `--help`; Surya 2.5 auto-detects 90+ languages), and `lang` today feeds only the EPUB metadata. Verify auto-detection quality on the Dutch sample (`samples/EcoFlow STREAM Microinverter_*.pdf`), document the actual behaviour in user-guide/design, and add a per-PDF language override only for backends that accept one. Decision (2026-12-28): confirmed by maintainer — verify-then-decide: run the Dutch sample through OCR and evaluate auto-detection quality; document the actual behaviour in user-guide/design regardless of the outcome; add a per-PDF language override only if the sample shows a real gap.
- [ ] 20. (5/10) Benchmarking: per-file timing + `--benchmark` + `--bench-report` — add per-PDF durations to `--json` and the human summary (`docs/benchmarking.md` notes `--json` emits counts but no durations today); add a CLI `--benchmark [PATH]` that appends one JSON line per run (timestamp, version, hardware fingerprint via hardware.py, backend, source tree, PDF/page counts, per-file durations, wall time, failures) — path resolution: explicit PATH > repo-root `benchmarks/history.jsonl` (pyproject-adjacency detection) > `<output_dir>/history.jsonl`, chosen location logged; add `--bench-report [PATH]` — pure formatting over the JSONL (per-machine latest, mean/min/max, s/page throughput); keep `bench.py` as the deliberate N-iteration harness reusing the same row schema (one line per iteration + `iteration` field); document all three in `docs/benchmarking.md` (which currently claims no bench mode exists); hermetic tests for append + report; seed `history.jsonl` (currently empty) from a sample run. Decision (2026-12-28): confirmed by maintainer — option 1: `--benchmark` opportunistic collection + `bench.py` repeated runs + `--bench-report` trends; tag bumped (3/10) → (5/10) on material scope change.

