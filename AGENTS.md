# AGENTS.md — pdfs-to-epub

Guidance for coding agents working on this project. Read this before making
changes.

**Author:** Vijay Mahrra — [https://github.com/vijinho](https://github.com/vijinho) — vijay@yoyo.org

## Git workflow

1. **Before every change:** `git add <files you changed> && git commit -m "checkpoint: before <change>"` — never `git add -A`, which sweeps in untracked sample artifacts.
2. **After successful verification:** commit on `main` with an appropriate prefix (`feat:`, `fix:`, `docs:`, `chore:`).
3. **Docs check before committing** — verify `DESIGN.md`, `README.md`, `docs/USER-GUIDE.md`, `CONTRIBUTING.md`, and `ROADMAP.md` match the change (behavior, commands, options, paths, defaults). Update any stale doc in the same commit; a commit that leaves docs stale is not complete.
4. **Update `CHANGES.md`** — add entries to the `## Unreleased` section as you work.
5. **Choose the version** (see below) and bump `pyproject.toml`'s `version` in the same commit — `pyproject.toml` is the single source of truth; `CHANGES.md` and the git tag are derived from it.
6. **At release time:** rename the `## Unreleased` section in `CHANGES.md` to `## vX.Y.Z — tagged vX.Y.Z (stable branch) (YYYY-MM-DD)`, commit, then checkout `stable`, merge `main`, tag `vX.Y.Z`, and checkout `main`.
7. **Rollback** if broken: `git checkout stable`.

### Choosing the version

- **MAJOR** — breaking changes (incompatible CLI/GUI/pipeline behavior)
- **MINOR** — new features, backward compatible
- **PATCH** — bug fixes, backward compatible

If unsure, treat it as MINOR (new feature) rather than PATCH.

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

- Parallel processing. `--parallel` is the inference-worker count inside marker_single (Surya), not cross-PDF parallelism. PDFs are processed serially by design: OCR is GPU-bound and Surya already parallelizes within a PDF, so running multiple PDFs concurrently would oversubscribe the GPU. Do not add a cross-PDF `--parallel` flag; if cross-PDF parallelism is ever needed, add a separate `--jobs` flag.

- Comments document **why**, not **what**.
- **Every working block of code committed must be commented.** Each function/block should carry a docstring or comment explaining what it does and why; a commit with uncommented logic is not complete.
- Do not add dependencies beyond what's needed.
- The `sleep` in `wait_for_window` is intentional — do not remove it.
- `CONDA_DEFAULT_ENV` is read-only (detect the active env).

## Tests

- `ruff check .` must pass (config in `pyproject.toml`) — enforced by CI.

- `pytest tests/` must be green before a commit touches `pdfs_to_epub/`
  (run with the markerpdf env's python, e.g.
  `/home/vijay/miniconda3/envs/markerpdf/bin/python -m pytest tests/`).
- **Every function in the `pdfs_to_epub/` library modules must have a test
  in `tests/`** — a real test, or a stub, unless it is not possible.
- **Stubs** are allowed only for functions that genuinely cannot be tested
  without the GPU/conda/subprocess stack (e.g. `marker.py` OCR orchestration,
  `epub.py` pandoc invocation, `pipeline.py` orchestration, `cli.py` main,
  machine-dependent `hardware.py` probes, `extract_pdf_meta.py`). A stub is
  `pytest.skip("<reason>")` — never a bare `pass`. A stub must name the
  reason in the skip message.
- **Everything else gets a real test** — settings validation, JSON helpers,
  progress round-trips, hardware threshold logic, metadata injection,
  path computation, dry-run/skip orchestration.
- The main programs themselves (`cli.main()`, `ConversionWorker`, `run_pipeline`)
  are tested end-to-end with the OCR subprocess monkeypatched out — keep those
  tests hermetic (patch `process_pdf` / `run_single_pdf` / `run_full_pipeline` /
  `_make_epub_bg` / `_activate_conda`, real filesystem, real progress file).
- Real OCR is NOT automated (needs markerpdf env + GPU); verify manually.
  The `integration` pytest marker is registered but intentionally empty.
- When a stub becomes possible (e.g. a new machine-independent helper),
  promote it to a real test in the same change.
- Do not commit a `tests/` change that leaves the suite red.

## Stalled / looping agents (repeating condition)

When an agent cannot complete the last prompt because of a repeating condition — the same error recurring, an infinite loop, a command failing the same way on every attempt — it must not silently retry or loop indefinitely. Instead:

1. **Stop the failing action** — do not re-run the same command a third time without a new hypothesis.
2. **Describe in multiple steps exactly what was being tried** — the exact command/action, the exact error or output, and how many times it was attempted.
3. **Suggest how the issue might be fixed** — concrete, actionable options (e.g. "check X," "change Y," "the tool is broken, fall back to Z").
4. **Present the solution and prompt the user** — ask the user to choose one of: **cancel/undo the last prompt**, **attempt the suggested fix**, or **do nothing further**. Do not proceed past this point without the user's answer.

## Bug handling (BUGS.md)

- `BUGS.md` is local-only (gitignored). Bugs are tracked one entry per bug, unique number (B1, B2, ...), grouped by severity (Critical / High / Medium / Low) and by file.
- When you find a bug: add it to BUGS.md with the file, symptom, and root cause. Do not fix silently — record it first.
- When you fix a bug: tick the checkbox (`- [x]`) and update the entry with what was done. Leave unfixed bugs unchecked.
- Non-fatal issues (e.g. epubcheck warnings) go under "Not bugs" or as an unchecked Medium entry — do not mark them fixed.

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
- Use `find -print0 | sort -z` for filenames with spaces.

## Python best practices

- Shebang: `#!/usr/bin/env python3`.
- Docstring at the top of every script.
- Imports: stdlib → third-party → local.
- `if __name__ == '__main__': main()`.
- Type hints on function signatures, and docstring examples. `pdfs_to_epub/` functions are mostly typed but lack docstring examples; when adding or touching a `pdfs_to_epub/` function, include a short usage example in the docstring (e.g. `>>> load_settings()`).
- `try/except` around optional imports (e.g., `pypdfium2`).
- Never print raw tracebacks to the user.
- Use `pathlib` when possible.

## Design reference

See [`DESIGN.md`](DESIGN.md) for the unified design reference covering the implementation. It is written in plain English pseudo-code, not a programming language — read it as prose, not as code.

**Rule:** any change to the CLI (`pdfs_to_epub/cli.py`, `pdfs-to-epub.sh`, `pdfs_to_epub/pipeline.py`) or the GUI (`pdfs-to-epub-gui.py`, `launch-gui.sh`) must be reflected in `DESIGN.md` in the same change — update the relevant architecture, entry sequence, worker loop, CLI loop, option table, window-pause behavior, settings, and error-handling as needed. A change that leaves `DESIGN.md` stale is not complete.

**Rule:** `DESIGN.md` is English pseudo-code, not real code — no language-specific syntax (no `def`, `try/except`, `=` assignments, `None`, `+=`, or import-style statements). It documents the design, not the implementation. Keep it readable as prose.

## Project overview

`pdfs-to-epub` converts PDFs to Markdown + EPUB books: conda activation → hardware detection → OCR → metadata injection → EPUB generation → summary.

## Project structure

```
pdfs-to-epub.sh           # Thin Bash shim — conda activation + console script call
pdfs-to-epub-gui.py       # Desktop GUI (PySide6)
launch-gui.sh             # Bash wrapper for GUI
pdfs_to_epub/             # Installable package (pip install .)
  __init__.py             # Package exports
  pipeline.py             # Main pipeline orchestration
  marker.py               # OCR orchestration (marker_single wrapper)
  epub.py                 # EPUB generation (Pandoc wrapper)
  metadata.py             # Metadata extraction + YAML front matter injection
  hardware.py             # Hardware detection (GPU/CPU/RAM)
  extract_pdf_meta.py     # Standalone CLI helper: PDF metadata → YAML front matter
  settings.py             # Shared settings.yaml handling
  progress.py             # Per-run crash-resume tracking (.progress.json)
  json_utils.py           # Shared JSON helpers (load_json / save_json / emit_json)
  cli.py                  # Console script entry point (pdfs-to-epub)
pyproject.toml            # Package metadata + console script
samples/
  *.pdf                   # Sample documents
output/                   # Markdown + images
settings.yaml             # Shared settings (CLI + GUI), gitignored (dev fallback)
DESIGN.md                 # Shared design (plain-English pseudo-code)
README.md                 # User docs
CONTRIBUTING.md           # Contribution guidelines
LICENSE                   # MIT
.gitignore                # Ignores output/, samples/*.pdf, samples/output/, settings.yaml, BUGS.md, REFACTORING.md, *.log
```

## Commands

| Command | Description |
|---------|-------------|
| `pdfs-to-epub <source_dir> [output_dir]` | Run CLI (console script) |
| `./pdfs-to-epub.sh <source_dir> [output_dir]` | Run CLI (repo checkout) |
| `pdfs-to-epub --window economy7 <source_dir>` | Use economy7 window |
| `pdfs-to-epub --help` | Show help |
| `bash -n pdfs-to-epub.sh` | Syntax check |
| `pdfs-to-epub samples/ <output>` | Full verification |
| `./launch-gui.sh` | Run GUI |
| `QT_QPA_PLATFORM=offscreen ./launch-gui.sh` | GUI smoke test |

## Testing the GUI headless

The GUI is a PySide6 desktop app; it cannot be visually verified in a
headless environment. Test it this way instead:

```bash
QT_QPA_PLATFORM=offscreen python3 - <<'PY'
import importlib.util
spec = importlib.util.spec_from_file_location("gui", "pdfs-to-epub-gui.py")
g = importlib.util.module_from_spec(spec)
spec.loader.exec_module(g)
from PySide6.QtWidgets import QApplication
app = QApplication([])
w = g.MainWindow()
w.show()
print("GUI_INSTANTIATED_OK")
print("settings:", g.load_settings())
print("cpu:", g.detect_cpu_cores(), "ram_mb:", g.detect_ram_mb(), "vram:", g.detect_vram_mb())
PY
```

- `QT_QPA_PLATFORM=offscreen` is required — without it, Qt aborts with no
  display.
- `pdfs-to-epub-gui.py` has a hyphen, so import it via `importlib.util`,
  not `import pdfs-to-epub-gui`.
- Also run `python3 -m py_compile pdfs-to-epub-gui.py` first — a syntax
  error (e.g. a stray `break`) kills the GUI at startup.
- Settings round-trip: `g.load_settings()` -> `g.save_settings(s)` ->
  `g.load_settings()` must return identical values.
- Do not claim the GUI "looks right" from a headless test — only that it
  constructs and its logic works.

## Dependency rules

- CLI (`pdfs_to_epub/cli.py`, console script `pdfs-to-epub`): conda activation, window-pausing, and background EPUB jobs. All pipeline orchestration lives in `pdfs_to_epub/pipeline.py` (shared with the GUI). Calls `hardware_json()` / `settings_json()` / `find_pdfs()` / `process_pdf()` directly and `python3 -m pdfs_to_epub.epub` for background EPUB jobs. `pdfs-to-epub.sh` is a thin Bash shim.
- GUI (`pdfs-to-epub-gui.py`): imports `pdfs_to_epub.pipeline`, `pdfs_to_epub.hardware`, `pdfs_to_epub.metadata`, `pdfs_to_epub.epub`; uses `settings.yaml` (gitignored).
- CLI: reads the same `settings.yaml` for default values (parallel, DPI, detector batch size, output folder); precedence is CLI option > env var > `settings.yaml` > auto-detection. `--settings <path>` selects the settings file (default: `~/.config/pdfs-to-epub/settings.yaml`, repo checkout as dev fallback).

