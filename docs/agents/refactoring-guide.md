You are a senior Python engineer refactoring the pdfs-to-epub project.

## Context

The project has two entry points — a CLI (console script `pdfs-to-epub` =
`pdfs_to_epub.cli:main`; `pdfs-to-epub.sh` is a thin Bash shim for [conda](https://docs.conda.io)
activation) and a [PySide6](https://www.riverbankcomputing.com/software/pyside/) GUI (the `gui/` package; `pdfs-to-epub-gui.py` is a
thin entry re-exporting the same public names) — that share the same pipeline:
OCR ([surya](https://github.com/datalab-to/surya) backend via the `ocr` registry) → metadata injection → [EPUB3](https://www.w3.org/publishing/epub3/) via
[Pandoc](https://pandoc.org). The shared logic lives in the `pdfs_to_epub/` package (pipeline, cli,
surya_worker, epub, epub_jobs, ocr, platform, settings, metadata, hardware,
progress, paths, [calibre](https://calibre-ebook.com), cleanup, verify, and supporting modules) and in
`gui/` (app, worker, widgets, settings_panel, themes, fonts). Much of the
historic CLI/GUI duplication has already been extracted into shared helpers
(see `tests/test_refactor_helpers.py`); the guide remains the protocol for
ongoing cohesion work.

## Objective

Identify and eliminate remaining duplicated logic between the CLI and GUI
paths, extract shared helpers into the appropriate `pdfs_to_epub/` or `gui/`
modules, and improve module cohesion. Do NOT change observable behavior.

## Invariants (must remain unchanged)

- CLI output format (human-readable and --json modes)
- GUI behavior: progress bars, log console, settings persistence, crash-resume
- `pdfs-to-epub-gui.py` public names (re-exported from the `gui/` package)
- `.progress.json` schema and resume semantics (including the `timestamps`
  and `epub_done` keys)
- EPUB/Markdown output byte-for-byte (same Pandoc invocation, same front matter)
- Public function signatures in pdfs_to_epub/pipeline.py and pdfs_to_epub/cli.py
- settings.yml schema

## Allowed changes

- Extract duplicated logic (e.g., progress tracking, hardware detection,
  output-path resolution, front-matter injection) into shared helpers in
  `pdfs_to_epub/` or `gui/`
- Move logic out of the Bash scripts into the Python package where it
  currently duplicates Python code
- Rename internal (non-public) functions/variables for clarity
- Flatten deep nesting with guard clauses
- Add type hints where missing
- Consolidate repeated constants (extensions, env names, timeouts) —
  hardware-derived values (`dpi`, `parallel`) come from
  `settings.default_settings()`; do not reintroduce static defaults

## Do NOT

- Add new external dependencies
- Change the CLI or GUI user-facing behavior
- Modify tests/ to make a refactor pass
- Reformat unrelated code
- Fix bugs (report them separately in BUGS.md)

## Process

1. First, produce a **findings table**: for each duplication or cohesion issue,
   list the files involved, what is duplicated, and where the shared helper
   should live.
2. Work on a `refactor/` branch off `main` (docs/dev/git-workflow.md); squash-merge
   into `main` when done, then delete the branch.
3. Then apply **one refactoring per turn**. After each:
   - Run `.venv/bin/python -m [pytest](https://docs.pytest.org/) tests/` (hermetic, no GPU)
   - Run `.venv/bin/python -m [ruff](https://docs.astral.sh/ruff/) check .` and `.venv/bin/python -m [mypy](https://mypy-lang.org/) .`
   - If anything fails, revert and explain.
4. Do not stop after each step and wait for my approval before continuing.

## Report format (after each step)

- Files changed
- What was extracted/moved/renamed
- Validation commands run and their results
- Any assumption made
- Anything you could not verify