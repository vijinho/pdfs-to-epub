# ROADMAP.md — possible future improvements

Ideas for improving the project further, ordered roughly by impact. None of these are committed or promised; they are suggestions to evaluate.

Each section has an alphabetical abbreviation, and each suggestion within that section is numbered in order with a checkbox — tick the box when the change is actually made. The improvements would be referred to as A1 and B2 for example.

[toc]

## A. Testing & quality

- [x] 1. Extract the ETA/time-remaining math (rolling average over the last 5 durations) into a pure, unit-tested function — today it is only smoke-tested.
- [x] 2. Add a real pandoc-backed test for `sanitize_markdown` → `make_epub` (golden small PDF/MD fixture, gated by the `integration` marker since it needs pandoc); the current stub stays for CI.
- [x] 3. Linting/formatting. Add `ruff` (or `flake8` + `black`) for Python and `shellcheck` for the bash scripts, and enforce them in CI.

## B. Features

- [x] 1. GUI: background EPUB jobs (mirror the CLI's `_make_epub_bg`) instead of generating each EPUB inline in the worker thread — long EPUBs currently stall the pipeline.
- [x] 2. GUI: per-file progress. The GUI shows overall progress; a per-file progress indicator (and a "failed files" list) would help long batches.
- [ ] 3. GUI: drag & drop folders with subfolder preservation. The GUI flattens subfolders; an option to preserve them (like the CLI) would close the gap.
- [ ] 4. MCP (Model Context Protocol) support. Expose the pipeline as a small MCP server so agentic clients (this project included) can drive it natively instead of shelling out. Sketch the scope in sub-items:
  - Scope: experimental, opt-in — keep the CLI and GUI as the primary frontends; the server is a thin integration layer that reuses `process_pdf`/`load_progress`/`pipeline --json`, never a second pipeline.
  - Entry point: `pdfs-to-epub-mcp` console script, stdio JSON-RPC (or the official MCP SDK), launched as a subprocess by the client.
  - Tools: `list_pdfs(source_dir)`, `dry_run(source_dir, output_dir?)`, `convert(source_dir, output_dir?)`, `status(output_dir)` (progress.json: done/pending/failed counts), `failures(output_dir)` (reasons map), `resume(source_dir, output_dir?)` (failed-but-retryable re-queue).
  - Output: same JSON shapes already produced by `--json` / `pipeline --list` — no new data model.
  - Dependency: keep core `pdfs_to_epub` light (PyYAML stays the only hard dep; MCP SDK behind an optional `mcp` extra or a separate subpackage, mirroring the existing `gui`/`metadata`/`dev` extras in pyproject).
  - Tests: hermetic JSON-RPC harness — no GPU, no pandoc, monkeypatch the pipeline; verify tool parity with CLI `--json` output.
  - Non-goals: no MCP-driven GUI, no streaming OCR progress (CLI/GUI retain the live ETA UX), no multi-PDF parallel orchestration inside MCP.

## C. Robustness

- [ ] 1. Surface background-EPUB failures in the CLI's `--json` output (`failures` list currently only covers OCR failures; EPUB exit codes are counted in stderr but never reported).
- [ ] 2. Run epubcheck in CI on a golden sample EPUB so RSC-005/RSC-007 regressions (empty dc:subject, broken image refs) are caught automatically.
- [x] 3. Fail the CLI/GUI loudly when epubcheck errors are reported (opt-in `--strict-epub`), instead of silently tolerating them.
- [x] 4. Make `pipeline --pdf` exit non-zero when the per-PDF OCR fails, so automation can detect failures.
- [x] 5. Reinstall/refresh the package metadata (or stamp version from pyproject at build time) so `--version` matches the declared version.

## D. Documentation & UX

- [x] 1. User guide. A `docs/USER-GUIDE.md` with step-by-step examples (batch conversion, GUI usage, troubleshooting) would help non-technical users.
- [x] 2. FAQ / troubleshooting. Common issues (conda not found, marker_single missing, epubcheck warnings) with fixes.

## E. Maintenance

- [x] 1. Remove/merge the duplicated metadata extractor: `extract_pdf_meta.py` (standalone script that prints YAML) and `metadata.py:extract_pdf_meta` (library) duplicate the same logic with different date/title handling. Single-source it — keep one implementation, make the other a thin shim or drop it.
- [x] 2. GUI EPUB output path is duplicated inline (`pdf.parent / stem / stem.epub`) while `pipeline.py:epub_path_for` already encodes the rule (explicit output → output folder; else next to source). Reuse the helper; today the GUI always writes EPUBs next to the source PDF even when an output folder is configured, diverging from the CLI.
- [x] 3. pipeline.py: `run_pipeline`/`main()` use hand-rolled argv parsing and duplicate `process_pdf`/`md_path_for` logic (plus a `global pipeline`). Consolidate on argparse like `cli.py` (or retire the `python -m pdfs_to_epub.pipeline --source/--output` entry).
- [x] 4. inject_metadata writes two sidecar files every run — `meta.json` (fine) and `figures.json` (always `"[]"`, never read). Drop the dead figures.json (or fill it with actual page/figure metadata).
- [x] 5. Hardware detection ignores cgroup CPU/memory limits — `os.cpu_count()` and `/proc/meminfo` report the host, not the container quota. Read cgroup limits (cpu.max / memory.max) when present.

## F. Out of scope (by design)

- [ ] 1. Non-PDF inputs (e.g. DOCX, images) — the pipeline is PDF-only.
- [ ] 2. Non-EPUB3 output formats — EPUB3 is the only deliverable.
