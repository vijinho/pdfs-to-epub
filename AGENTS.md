# AGENTS.md — pdfs-to-epub

Guidance for coding agents working on this project. Read this before making
changes.

**Author:** Vijay Mahrra — [https://github.com/vijinho](https://github.com/vijinho) — vijay@yoyo.org

## Design references

- `DESIGN-COMMON.md` — shared pipeline design (hardware detection, conda
  activation, requirements check, per-PDF processing, metadata injection, EPUB
  generation, environment variables, output layout, error handling,
  dependencies). Read this first.
- `DESIGN-CLI.md` — design reference for the bash CLI (`pdfs-to-epub.sh`).
- `DESIGN-GUI.md` — design reference for the PySide6 desktop GUI
  (`pdfs-to-epub-gui.py` + `launch-gui.sh`).

When working on the bash script, refer to `DESIGN-CLI.md`. When working on the
GUI, refer to `DESIGN-GUI.md`. Both implement the same pipeline; the GUI adds
desktop-specific elements (drag & drop, file selectors, settings dialog,
progress bars, log console, dark theme). The shared parts live in
`DESIGN-COMMON.md` — do not duplicate them in the per-implementation documents.

## Project overview

`pdfs-to-epub` converts PDFs to Markdown + EPUB books. It is a Bash script
(`pdfs-to-epub.sh`) that orchestrates a multi-stage pipeline:

1. Conda activation (`markerpdf` env)
2. Hardware detection (CPU/RAM/GPU)
3. Requirements check
4. OCR (`marker_single` / Surya)
5. Metadata injection (`extract_pdf_meta.py`)
6. EPUB generation (Pandoc, background)
7. Summary

## Commands

- Run (CLI): `./pdfs-to-epub.sh <source_dir> [output_dir]`
- Run with options: `./pdfs-to-epub.sh --window economy7 <source_dir> [output_dir]`
- Help: `./pdfs-to-epub.sh --help` (or no arguments)
- Syntax check: `bash -n pdfs-to-epub.sh`
- Full verification: `./pdfs-to-epub.sh samples/ <output>` (processes every PDF in `samples/`) and confirm `[EPUB ✓]`
- Run (GUI): `./launch-gui.sh` (or `./pdfs-to-epub-gui.py`)
- GUI smoke test: `QT_QPA_PLATFORM=offscreen ./launch-gui.sh` (launches, then quits)
- Conda env: `conda activate markerpdf` (the scripts auto-activate it)

## Languages and tooling

| Language | Files | Role |
|----------|-------|------|
| Bash | `pdfs-to-epub.sh`, `launch-gui.sh` | Orchestration, CLI, pipeline |
| Python 3 | `lib/extract_pdf_meta.py` | Metadata helper (YAML front matter) |

The project is **not** a package — it is a collection of standalone scripts
run from the repo root. Do not add `setup.py`/`pyproject.toml` unless asked.

## Naming conventions

- **Shell scripts**: kebab-case with `.sh` extension —
  `pdfs-to-epub.sh`, `launch-gui.sh`.
- **Python scripts**: snake_case with `.py` extension —
  `extract_pdf_meta.py`.
- **Python module/function names**: snake_case (`inject_metadata`,
  `make_epub`).
- **Bash functions**: snake_case (`inject_metadata`, `make_epub`,
  `wait_for_window`, `detect_hardware`).
- **Constants / environment variables**: UPPER_SNAKE_CASE —
  `CONDA_ENV`, `WINDOW_END_HOUR`, `SURYA_INFERENCE_PARALLEL`.
- **Bash locals**: lower_case — `md_file`, `epub_file`, `out_dir`.
- **Python locals/params**: snake_case — `md_file`, `epub_file`, `pdf`.
- **Booleans**: script-level flags are UPPER_SNAKE_CASE — `EXPLICIT_OUTPUT`;
  function-local booleans are lower_case with an `_ok`/`_flag` suffix —
  `marker_ok`, `pandoc_ok`.

## Bash best practices (this project)

- Always start with `set -euo pipefail` (strict mode).
- Quote every variable expansion: `"$var"`, never `$var` unquoted.
- Use `$(...)` (not backticks) for command substitution.
- Use `local` for function-local variables.
- Use `mktemp` for temp files and `trap 'rm -f "$tmp"' RETURN` to clean up.
- Capture command exit codes explicitly (`|| pandoc_status=$?`) instead of
  relying on `$?` after a `local` assignment (which clobbers it).
- Use `10#` prefix for arithmetic on values from `date +%H`/`+%M`/`+%S`
  (leading zeros like `08` are parsed as octal and fail).
- Use `[[ ... ]]` (not `[ ... ]`) for tests.
- Use `&>/dev/null` or `>/dev/null 2>&1` for silenced output.
- Prefer `find -print0 | sort -z` over `find | sort` for filenames with spaces.
- Keep functions small and single-purpose; document args and behavior in a
  comment block above each function.
- Use `--` handling and `break` on the first positional argument for option
  parsing.
- Do not rely on `$?` after a `local` assignment — capture the status first.

## Python best practices (this project)

- Shebang: `#!/usr/bin/env python3`.
- Docstring at the top of every script: what it does, usage, args.
- Imports: stdlib first, then third-party (`pypdfium2`, `yaml`), then local.
- `if __name__ == '__main__': main()` guard.
- `main()` function, not top-level code.
- Type hints on function signatures (`def extract_meta(pdf_path: Path) -> dict:`).
- Handle errors explicitly: `try/except` around optional imports
  (e.g. `pypdfium2`) with a graceful fallback.
- Never print raw tracebacks to the user; fall back to sensible defaults.
- Use `pathlib` or `os.path` consistently (this project uses both; prefer
  `pathlib` for new code).
- Escape strings when embedding them in YAML (`q()` helper pattern).
- Keep scripts single-purpose; do not import each other.

## Project structure

```
pdfs-to-epub.sh      Main script (Bash)
pdfs-to-epub-gui.py  Desktop GUI (PySide6) — re-implements DESIGN-CLI.md
launch-gui.sh        Bash wrapper to launch the GUI
lib/
  extract_pdf_meta.py  Metadata helper (Python) — called by the main scripts
samples/
  *.pdf  Sample documents (any PDF in this folder is processed)
output/              Default output folder (Markdown + images) — gitignored
pdfs-to-epub-gui-settings.yaml  Persisted GUI settings (gitignored)
DESIGN-COMMON.md     Shared pipeline design (both implementations)
DESIGN-CLI.md      Design reference for the bash CLI
DESIGN-GUI.md        Design reference for the PySide6 GUI
README.md            User-facing documentation
AGENTS.md            This file
.gitignore           Ignores output/
```

## Dependency rules

- `pdfs-to-epub.sh` and `pdfs-to-epub-gui.py` may only depend on
  `lib/extract_pdf_meta.py`. Nothing else in the repo is a dependency of the
  main scripts. The GUI also reads/writes `pdfs-to-epub-gui-settings.yaml`
  (persisted settings) — do not commit that file.
- There are no standalone utility scripts — the only Python helper is
  `lib/extract_pdf_meta.py`, which is the sole dependency of the main scripts.
- Do not move `lib/extract_pdf_meta.py` out of `lib/` — the main script
  resolves it via `$SCRIPT_DIR/lib/extract_pdf_meta.py`.

## Git workflow

The project is tracked in a git repository (branch `main`). Follow this
workflow for every change:

1. **Before every change** — commit the current state so it can be rolled
   back:
   ```bash
   git add -A
   git commit -m "checkpoint: before <what you are about to change>"
   ```
   This gives a clean rollback point at the start of each step, which is
   essential for multi-step work in a context window (or in opencode) where
   a failure mid-task should not lose the working state.

2. **After a successful verification** — commit to the `stable` branch, which is
   updated on each successful verification:
   ```bash
   git checkout stable
   git add -A
   git commit -m "stable: <what was verified>"
   git checkout main
   ```
   `stable` is the "known-good" snapshot. Only update it when the full
   verification passes (`bash -n` + full run producing `[EPUB ✓]`).

   **Also update `CHANGES.md`** — add a new section listing the changes
   between the previous stable version and this one (see the
   "CHANGES.md" section below).

3. **Rollback** — if a change breaks something, roll back to the last
   checkpoint or `stable`:
   ```bash
   git checkout stable
   ```

4. **Do not commit** generated files (`output/`, `samples/*.pdf`) — they are
   gitignored.

### Branch strategy

- `main` — the working branch. All changes happen here.
- `stable` — the "known-good" snapshot. Updated only on a successful full
  verification. Never commit directly to `stable` except via the
  successful-verification step above.
- Do not force-push `stable` (`git push --force`). It is a rollback point.

### Commit message conventions

Use a lowercase prefix so the history is scannable:

- `checkpoint:` — a rollback point before a change
- `stable:` — a successful-verification snapshot on the `stable` branch
- `fix:` — a bug fix
- `feat:` — a new feature
- `docs:` — documentation only
- `chore:` — maintenance (e.g. gitignore, structure)

Example: `fix: correct octal arithmetic in wait_for_window`

### De facto standards

- **One commit per logical step** — do not batch unrelated changes into a
  single commit.
- **Commits are atomic** — each commit should leave the project in a
  working state.
- **Never commit secrets** — no API keys, tokens, or credentials in the
  repo.
- **Never commit generated files** — `output/`, `samples/*.pdf`, and any
  `*.log` files are gitignored.
- **Keep `.gitignore` in sync** — if a new generated file type appears, add
  it to `.gitignore` before committing.
- **Do not commit `.git/`** — it is the repository itself.
- **Use `git status` before every commit** — verify what is staged.
- **Do not commit with a dirty working tree** — commit before starting a
  change, and commit after a successful verification.
- **Do not rewrite history** — no `git rebase`, `git reset --hard`, or
  `git commit --amend` on commits that may have been pushed.

## Versioning

The project uses [Semantic Versioning](https://semver.org/) (`vMAJOR.MINOR.PATCH`)
for stable releases:

- **MAJOR** — breaking changes (incompatible CLI/GUI/pipeline behavior)
- **MINOR** — new features, backward compatible
- **PATCH** — bug fixes, backward compatible

Each stable version is a commit on the `stable` branch, tagged `vMAJOR.MINOR.PATCH`.

## CHANGES.md

[CHANGES.md](CHANGES.md) lists the changes between each stable version. It is structured
with one section per stable version (newest first), each listing the changes
since the previous stable version.

When the `stable` branch is updated:

1. Add a new section to `CHANGES.md` for the new stable version, listing the
   changes since the previous stable version.
2. Tag the new stable commit with `vMAJOR.MINOR.PATCH`.
3. Commit `CHANGES.md` together with the stable commit.

Example:

```
## v1.1.0 — <hash> (<date>)

**Changes since v1.0.0 (<hash>):**

- <change 1>
- <change 2>
```

## Conventions for this project

- Comments document **why**, not what (the code shows what).
- Do not add dependencies beyond what the project already uses.
- The `sleep` in `wait_for_window` is enabled — conversion pauses outside the
  processing window. Do not comment it out.
