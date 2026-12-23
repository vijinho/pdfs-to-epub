# AGENTS.md — pdfs-to-epub

Guidance for coding agents working on this project. Read this before making
changes.

**Author:** Vijay Mahrra — [https://github.com/vijinho](https://github.com/vijinho) — vijay@yoyo.org

## Design reference

See [`DESIGN.md`](DESIGN.md) for the unified design reference covering both
implementations. For CLI-specific details (option parsing, window mapping),
see [`DESIGN-CLI.md`](DESIGN-CLI.md). For GUI-specific details (UI layout,
settings dialog, drag & drop, dark theme), see [`DESIGN-GUI.md`](DESIGN-GUI.md).

## Project overview

`pdfs-to-epub` converts PDFs to Markdown + EPUB books. It is a Bash script orchestrating: conda activation → hardware detection → OCR → metadata injection → EPUB generation → summary.

## Commands

| Command | Description |
|---------|-------------|
| `./pdfs-to-epub.sh <source_dir> [output_dir]` | Run CLI |
| `./pdfs-to-epub.sh --window economy7 <source_dir>` | Use economy7 window |
| `./pdfs-to-epub.sh --help` | Show help |
| `bash -n pdfs-to-epub.sh` | Syntax check |
| `./pdfs-to-epub.sh samples/ <output>` | Full verification |
| `./launch-gui.sh` | Run GUI |
| `QT_QPA_PLATFORM=offscreen ./launch-gui.sh` | GUI smoke test |

## Naming conventions

- **Shell scripts / Python functions:** `snake_case` — `inject_metadata`, `make_epub`, `extract_pdf_meta`.
- **Shell locals:** `lower_case` — `md_file`, `pdf`, `out_dir`.
- **Python locals:** `snake_case` — `pdf`, `md_file`, `epub_file`.
- **Constants / env vars:** `UPPER_SNAKE_CASE` — `SURYA_INFERENCE_PARALLEL`.

## Bash best practices

- `set -euo pipefail` at the top.
- Quote all variables: `"$var"`.
- Use `$(...)` for command substitution.
- Use `local` for function-local variables.
- Capture exit codes explicitly (`|| pandoc_status=$?`) before `set -euo pipefail` clobbers it.
- Use `10#` prefix for `date` arithmetic (`10#$H` avoids octal parsing of `08`).
- Use `[[ ... ]]` for tests.
- Use `find -print0 \| sort -z` for filenames with spaces.

## Python best practices

- Shebang: `#!/usr/bin/env python3`.
- Docstring at the top of every script.
- Imports: stdlib → third-party → local.
- `if __name__ == '__main__': main()`.
- Type hints on function signatures.
- `try/except` around optional imports (e.g., `pypdfium2`).
- Never print raw tracebacks to the user.
- Use `pathlib` when possible.

## Project structure

```
pdfs-to-epub.sh           # Main script (Bash)
pdfs-to-epub-gui.py      # Desktop GUI (PySide6)
launch-gui.sh            # Bash wrapper for GUI
lib/
  extract_pdf_meta.py    # Metadata helper
samples/
  *.pdf                  # Sample documents
output/                  # Markdown + images
pdfs-to-epub-gui-settings.yaml  # Persisted GUI settings
DESIGN-COMMON.md         # Shared design
DESIGN-CLI.md            # CLI design
DESIGN-GUI.md            # GUI design
README.md                # User docs
CONTRIBUTING.md          # Contribution guidelines
LICENSE                  # MIT
.gitignore               # Ignores output/, samples/, *.log
```

## Dependency rules

- The main scripts depend **only** on `lib/extract_pdf_meta.py`.
- The GUI uses `pdfs-to-epub-gui-settings.yaml` (do not commit it).

## Git workflow

1. **Before every change:** `git add -A && git commit -m "checkpoint: before <change>"`
2. **After successful verification:** commit to `stable`, then checkout `main`.
3. **Update `CHANGES.md`** — add a new section for the new stable version.
4. **Rollback** if broken: `git checkout stable`.

### Branch strategy

| Branch | Purpose |
|--------|---------|
| `main` | Working branch — all changes go here |
| `stable` | Known-good snapshot — only after full verification |
| `feature` | Optional isolated PR branch |

### Commit message prefixes

| Prefix | Use case |
|--------|----------|
| `checkpoint:` | Before a multi-step change |
| `stable:` | Verified release on `stable` branch |
| `fix:` | Bug fix |
| `feat:` | New feature |
| `docs:` | Documentation only |
| `chore:` | Maintenance (gitignore, structure) |

## Conventions

- Comments document **why**, not **what**.
- Do not add dependencies beyond what's needed.
- The `sleep` in `wait_for_window` is intentional — do not remove it.
- `CONDA_DEFAULT_ENV` is read-only; use it to detect the active environment.
