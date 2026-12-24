# ROADMAP.md — possible future improvements

Ideas for improving the project further, ordered roughly by impact. None of these are committed or promised; they are suggestions to evaluate.

Each section has an alphabetical abbreviation, and each suggestion within that section is numbered in order with a checkbox — tick the box when the change is actually made. The improvements would be referred to as A1 and B2 for example.

[toc]

## A. Testing & quality

- [ ] 1. Linting/formatting. Add `ruff` (or `flake8` + `black`) for Python and `shellcheck` for the bash scripts, and enforce them in CI.

## B. Features

- [ ] 1. GUI: per-file progress. The GUI shows overall progress; a per-file progress indicator (and a "failed files" list) would help long batches.
- [ ] 2. GUI: drag & drop folders with subfolder preservation. The GUI flattens subfolders; an option to preserve them (like the CLI) would close the gap.

## C. Robustness

- [ ] 1. Run epubcheck in CI on a golden sample EPUB so RSC-005/RSC-007 regressions (empty dc:subject, broken image refs) are caught automatically.
- [ ] 2. Fail the CLI/GUI loudly when epubcheck errors are reported (opt-in `--strict-epub`), instead of silently tolerating them.
- [x] 3. Make `pipeline --pdf` exit non-zero when the per-PDF OCR fails, so automation can detect failures.
- [x] 4. Reinstall/refresh the package metadata (or stamp version from pyproject at build time) so `--version` matches the declared version.

## D. Documentation & UX

- [ ] 1. User guide. A `docs/USER-GUIDE.md` with step-by-step examples (batch conversion, GUI usage, troubleshooting) would help non-technical users.
- [ ] 2. FAQ / troubleshooting. Common issues (conda not found, marker_single missing, epubcheck warnings) with fixes.

## E. Maintenance

## F. Out of scope (by design)

- [ ] 1. Non-PDF inputs (e.g. DOCX, images) — the pipeline is PDF-only.
- [ ] 2. Non-EPUB3 output formats — EPUB3 is the only deliverable.
