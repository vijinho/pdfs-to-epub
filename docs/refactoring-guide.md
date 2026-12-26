You are a senior Python engineer refactoring the pdfs-to-epub project.

## Context
The project has two entry points — a Bash CLI (pdfs-to-epub.sh) and a PySide6 GUI
(pdfs-to-epub-gui.py) — that share the same pipeline: OCR (marker_single/Surya)
→ metadata injection (PyPDFium2) → EPUB3 via Pandoc. The shared logic lives in
the `pdfs_to_epub/` package (pipeline, cli, marker/epub, ocr, platform modules).

## Objective
Identify and eliminate duplicated logic between the CLI and GUI paths, extract
shared helpers into the appropriate `pdfs_to_epub/` submodules, and improve
module cohesion. Do NOT change observable behavior.

## Invariants (must remain unchanged)
- CLI output format (human-readable and --json modes)
- GUI behavior: progress bars, log console, settings persistence, crash-resume
- .progress.json schema and resume semantics
- EPUB/Markdown output byte-for-byte (same Pandoc invocation, same front matter)
- Public function signatures in pdfs_to_epub/pipeline.py and pdfs_to_epub/cli.py
- settings.yml schema

## Allowed changes
- Extract duplicated logic (e.g., progress tracking, hardware detection,
  output-path resolution, front-matter injection) into shared helpers
  in pdfs_to_epub/
- Move logic out of the Bash script into the Python package where it
  currently duplicates Python code
- Rename internal (non-public) functions/variables for clarity
- Flatten deep nesting with guard clauses
- Add type hints where missing
- Consolidate repeated constants (DPI defaults, file extensions, etc.)

## Do NOT
- Add new external dependencies
- Change the CLI or GUI user-facing behavior
- Modify tests/ to make a refactor pass
- Reformat unrelated code
- Fix bugs (report them separately)

## Process
1. First, produce a **findings table**: for each duplication or cohesion issue,
   list the files involved, what is duplicated, and where the shared helper
   should live.
2. Then apply **one refactoring per turn**. After each:
   - Run `python -m pytest -q` (or the project's test command)
   - Run `ruff check .` and `mypy pdfs_to_epub/` (or equivalent)
   - If anything fails, revert and explain.
3. Do not stop after each step and wait for my approval before continuing.

## Report format (after each step)
- Files changed
- What was extracted/moved/renamed
- Validation commands run and their results
- Any assumption made
- Anything you could not verify   
