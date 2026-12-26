# ROADMAP — possible future improvements

Last reviewed: 2026-12-26

Work items with no confirmed defect — improvements and optimizations, ordered roughly by impact. None are committed or promised; suggestions to evaluate. Format spec, lifecycle rules and the BUGS.md boundary live in `AGENTS.md` → Roadmap discipline.

## A. Out of scope (by design)

Permanent design decisions — kept for context, not work items.

- Non-PDF inputs (e.g. DOCX, images) — the pipeline is PDF-only. Decision (2026-12-25): no action (by design).
- Non-EPUB3 output formats — EPUB3 is the only deliverable. Decision (2026-12-25): no action (by design).
- Real-time / streaming OCR — surya emits a single pass; batch-first is the design. Decision (2026-12-26): no action (by design).
- Windows — pipeline is POSIX-only; `platform.py` raises `UnsupportedPlatformError` deliberately. Decision (2026-12-26): no action (by design), revisit only with a real need.
- DRM / protected PDFs — not supported, no plan. Decision (2026-12-26): no action (by design).

## B. Improvements

- [ ] 1. (4/10) Docker / `docker-compose.yml` — `marker-pdf` + `pandoc` + `torch` is a painful manual install.
- [ ] 2. (3/10) `--pages 1-50` range option — pairs with the existing resume/checkpoint system.

