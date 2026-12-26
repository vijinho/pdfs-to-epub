# ROADMAP — possible future improvements

Last reviewed: 2026-12-26 — all items decided (build)

Work items with no confirmed defect — improvements and optimizations, ordered roughly by impact. None are committed or promised; suggestions to evaluate. Format spec, lifecycle rules and the BUGS.md boundary live in `AGENTS.md` → Roadmap discipline.

## A. Out of scope (by design)

Permanent design decisions — kept for context, not work items.

- Non-PDF inputs (e.g. DOCX, images) — the pipeline is PDF-only. Decision (2026-12-25): no action (by design).
- Non-EPUB3 output formats — EPUB3 is the only deliverable. Decision (2026-12-25): no action (by design).
- Real-time / streaming OCR — surya emits a single pass; batch-first is the design. Decision (2026-12-26): no action (by design).
- Windows — pipeline is POSIX-only; `platform.py` raises `UnsupportedPlatformError` deliberately. Decision (2026-12-26): no action (by design), revisit only with a real need.
- DRM / protected PDFs — not supported, no plan. Decision (2026-12-26): no action (by design).

## B. Improvements

- [ ] 1. (4/10) Docker / `docker-compose.yml` — `marker-pdf` + `pandoc` + `torch` is a painful manual install. DECIDED 2026-12-26 — build it.
- [ ] 2. (5/10) CI pipeline — GitHub Actions running ruff + pytest + the gui smoke test on push/PR (currently only the release gate runs ruff/pytest locally). DECIDED 2026-12-26 — build it.
- [ ] 3. (4/10) Parallel OCR via surya workers — surya is currently invoked serial per-PDF; a work queue across `parallel` would cut wall-clock for many-PDF batches. DECIDED 2026-12-26 — build it.
- [ ] 4. (3/10) Progress/logging viewer — live tail of the run's `progress.json`/log in a TUI or small web view (debugging long batches currently means reading files). DECIDED 2026-12-26 — build it.
- [ ] 5. (3/10) EPUB validation harness — `verify.py` exists; add a conformance suite (epubcheck) in CI so broken output fails early. DECIDED 2026-12-26 — build it.
- [ ] 6. (3/10) GUI polish — closeEvent kills EPUB jobs but not the OCR subprocess (cross-ref BUGS.md B2); unify launcher scripts (BUGS.md B8). DECIDED 2026-12-26 — build it.
- [ ] 7. (2/10) `requirements.in` ↔ `pyproject.toml` alignment — move dev tools to the dev extra only, drop duplicate pins (BUGS.md B7). DECIDED 2026-12-26 — build it.
- [ ] 8. (2/10) Coverage gate — enforce `--fail-under` in CI so the ~306-test suite can't silently degrade. DECIDED 2026-12-26 — build it.

