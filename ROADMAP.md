# ROADMAP.md — possible future improvements

Ideas for improving the project further, ordered roughly by impact. None of these are committed or promised; they are suggestions to evaluate.

Each section has an alphabetical abbreviation, and each suggestion within that section is numbered in order with a checkbox — tick the box when the change is actually made. The improvements would be referred to as A1 and B2 for example.

[toc]

## B. Features

- [ ] 1. GUI: drag & drop folders with subfolder preservation. The GUI flattens subfolders; an option to preserve them (like the CLI) would close the gap.
- [ ] 2. MCP (Model Context Protocol) support. Expose the pipeline as a small MCP server so agentic clients (this project included) can drive it natively instead of shelling out. Sketch the scope in sub-items:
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

## E. Architecture

- [ ] 1. OCR backend abstraction — marker/Surya is hard-wired in `marker.py`, `pipeline.py`, `cli.py`, the GUI, `__init__.py`, and the shims. Make the backend swappable (e.g. a future non-Surya engine) via a new `ocr.py` backend interface.
  - Steps: (a) `ocr.py`: `OCRBackend` interface + registry + `get_backend(name)` factory, `resolve_backend_name(settings, cli_flag)`. (b) `marker.py` becomes the `MarkerBackend` implementation (env vars, command, progress parsing, output layout, timeout, conda-env lookup); `run_marker_single` kept as a thin alias. (c) `pipeline.py` calls the factory; no marker-specific imports. (d) `settings.py`: `ocr_backend` key (default `marker`, validated). (e) CLI: `--ocr-backend` flag (default None → settings → `marker`); activation/checks backend-conditional. (f) GUI: backend via settings + dropdown in the settings dialog. (g) hermetic tests: factory, unknown name, settings round-trip, dispatch via monkeypatched fake backend. (h) docs: DESIGN.md/README/USER-GUIDE/CHANGES + ROADMAP tick.

## F. Out of scope (by design)

- [ ] 1. Non-PDF inputs (e.g. DOCX, images) — the pipeline is PDF-only.
- [ ] 2. Non-EPUB3 output formats — EPUB3 is the only deliverable.
