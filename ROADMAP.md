# ROADMAP.md — possible future improvements

Ideas for improving the project further, ordered roughly by impact. None of these are committed or promised; they are suggestions to evaluate.

Each section is numbered, and each suggestion is numbered in order with a checkbox — tick the box when the change is actually made.

## 1. Testing & quality

- [ ] 1. Add a test suite. There are no tests today (only the headless GUI smoke test in AGENTS.md). Add `pytest` unit tests for `lib/hardware.py` (auto-parallel / auto-batch thresholds), `lib/metadata.py` (front-matter injection, control-character stripping), `lib/epub.py` (pandoc command building), and `lib/pipeline.py` (skip/converted/failed counting). Then wire `pytest` into CI.
- [ ] 2. Add CI. A GitHub Actions workflow running `bash -n pdfs-to-epub.sh`, `python3 -m py_compile` on all Python files, `pytest`, and a headless GUI smoke test on every push/PR.
- [ ] 3. Linting/formatting. Add `ruff` (or `flake8` + `black`) for Python and `shellcheck` for the bash scripts, and enforce them in CI.

## 2. Packaging & distribution

- [ ] 4. Installable package. Add a `pyproject.toml` so `lib/` can be installed   (`pip install .`) and the CLI can be invoked as a console script   (`pdfs-to-epub`) instead of a bare bash script.
- [ ] 5. Release automation. Tag releases from the `stable` branch automatically (e.g. via a GitHub Action on tag push) and generate release notes from `CHANGES.md`.

## 3. Features

- [ ] 9. Resume / incremental runs. Skip-if-converted exists, but there is no per-PDF status file or progress checkpoint. A `.progress`/`.state` file per run would let a long batch resume after a crash.
- [ ] 11. GUI: per-file progress. The GUI shows overall progress; a per-file progress indicator (and a "failed files" list) would help long batches.
- [ ] 12. GUI: drag & drop folders with subfolder preservation. The GUI flattens subfolders; an option to preserve them (like the CLI) would close the gap.

## 4. Robustness

- [ ] 16. Better error reporting. Failures are logged but not summarized in a machine-readable form; emit a JSON summary (`--json`) for scripting.

## 5. Documentation & UX

- [ ] 20. User guide. A `docs/USER-GUIDE.md` with step-by-step examples (batch conversion, GUI usage, troubleshooting) would help non-technical users.
- [ ] 21. FAQ / troubleshooting. Common issues (conda not found, marker_single missing, epubcheck warnings) with fixes.

## 6. Maintenance


## 7. Out of scope (by design)

- [ ] 25. Non-PDF inputs (e.g. DOCX, images) — the pipeline is PDF-only.
- [ ] 26. Non-EPUB3 output formats — EPUB3 is the only deliverable.
- [ ] 27. GUI on non-Linux platforms — the dark theme and conda detection are  Linux-specific.
