# AGENTS.md — pdfs-to-epub

Guidance for coding agents working on this project. Read this before making
changes.

**Author:** Vijay Mahrra — [https://github.com/vijinho](https://github.com/vijinho) — vijay@yoyo.org

## Git workflow

1. **Before every change:** `git add <files you changed> && git commit -m "checkpoint: before <change>"` — never `git add -A` (sweeps in untracked artifacts).
2. **After successful verification:** commit on `main` (`feat:`, `fix:`, `docs:`, `chore:`).
3. **Docs check before committing** — verify every `docs/*.md` and top-level doc (`README.md`, `CONTRIBUTING.md`) matches the change (see `Design reference` → docs rule); update any stale doc in the same commit.
4. **Update `CHANGES.md`** — add entries to `## Unreleased` as you work.
5. **Choose the version** and bump `pyproject.toml`'s `version` in the same commit — `pyproject.toml` is the single source of truth; `CHANGES.md` and the git tag are derived from it.
6. **Pre-release checklist (D7):** verify clean `git status` (no stale tracked artifacts), run the full test suite, then rename `## Unreleased` in `CHANGES.md` to `## vX.Y.Z — tagged vX.Y.Z (stable branch) (YYYY-MM-DD)`, commit, checkout `stable`, merge `main`, tag `vX.Y.Z`, checkout `main`.
7. **Rollback** if broken: `git checkout stable`.

### Choosing the version

- **MAJOR** — breaking changes (incompatible CLI/GUI/pipeline behavior)
- **MINOR** — new features, backward compatible
- **PATCH** — bug fixes, backward compatible

If unsure, treat it as MINOR (new feature) rather than PATCH.

### Branch strategy & commit prefixes

Branches: `main` (working) · `stable` (known-good snapshot, updated only after full verification) · `feature` (optional isolated PR branch).

Prefixes: `checkpoint:` before a multi-step change · `stable:` verified release · `fix:` bug fix · `feat:` new feature · `docs:` documentation only · `chore:` maintenance.

## Platform support

`pdfs_to_epub/platform.py` is the single dispatch point for OS-specific behavior
(detect_platform / locate_conda_sh / locate_tool / gpu_mib / total_memory_mib /
launcher_name / launcher_command). Linux is fully tested; macOS is experimental
(sysctl/system_profiler/nvidia-smi, `.command` launcher); Windows/FreeBSD are
stubs that raise `UnsupportedPlatformError`. Call sites never touch `sys.platform`
directly — import from `pdfs_to_epub.platform`. Keep non-Linux behavior raising,
not silently mis-detecting.

## Roadmap difficulty estimates

Every item in `docs/ROADMAP.md` must carry a difficulty tag `(x/10)` immediately after
the item number — `- [ ] 3. (5/10) <title>`. 10 is most difficult.

- Estimate at add time and update on material scope change; calibrate by blast radius: 1 module + test → 1–3; module + integration points + tests → 4–6; multi-module restructure or cross-platform surface → 7–8; GPU/conda stack or external protocol → 8–10.
- Out-of-scope items (section F) are tagged too — informational only.

## Ticking ROADMAP checkboxes

When a commit addresses a `docs/ROADMAP.md` item, tick its box (`- [x]`) in the **same
commit**, noting any partial scope in the checkbox line (e.g. "CLI report only; --fix
pending"). Do not leave an implemented item unchecked, and do not tick an item only
partially done without flagging the gap in the box line.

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
- The main programs (`cli.main()`, `ConversionWorker`, `run_pipeline`) are tested end-to-end with the OCR subprocess monkeypatched out (`process_pdf` / `run_single_pdf` / `run_full_pipeline` / `_make_epub_bg` / `_activate_conda`), real filesystem, real progress file.
- Real OCR is NOT automated (needs markerpdf env + GPU); verify manually.
  The `integration` pytest marker is registered but intentionally empty.
- When a stub becomes possible (e.g. a new machine-independent helper),
  promote it to a real test in the same change.
- Do not commit a `tests/` change that leaves the suite red.

## Stalled / looping agents (repeating condition)

When an agent cannot complete the last prompt because of a repeating condition — the same error recurring, an infinite loop, a command failing the same way on every attempt — it must not silently retry or loop indefinitely. Instead:

1. **Stop** the failing action — no same-command retry without a new hypothesis.
2. **Describe exactly what was tried** — command, error, attempt count.
3. **Suggest concrete fixes** — check X / change Y / tool broken → fall back.
4. **Prompt the user** — cancel/undo · attempt the fix · do nothing further; do not proceed without the answer.

## Bug handling (BUGS.md)

- `BUGS.md` is local-only (gitignored). Do not commit it — `.gitignore` covers it, and `git add BUGS.md` stays inert. `git add -f BUGS.md` is the deliberate, reviewable escape hatch for sharing a bug list with other contributors; never use it by accident.
- The durable record is `CHANGES.md` (bug fix entries) — the local BUGS.md entry is working state, not a release document.
- Bugs are tracked one entry per bug, unique number (B1, B2, ...), grouped by severity (Critical / High / Medium / Low) and by file.
- When you find a bug: add it to BUGS.md with the file, symptom, and root cause. Do not fix silently — record it first.
- When you fix a bug: tick the checkbox (`- [x]`), update the entry with what was done, and add the matching `fix: ...` line under `## Unreleased` (see Git workflow → step 4). Leave unfixed bugs unchecked.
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
- Type hints on signatures; docstring usage examples (`>>> load_settings()`) for functions in `pdfs_to_epub/`.
- `try/except` around optional imports (e.g., `pypdfium2`).
- Never print raw tracebacks to the user.
- Use `pathlib` when possible.

## Design reference

See [`docs/DESIGN.md`](docs/DESIGN.md) — the unified design reference, written in plain English pseudo-code (no language syntax: `def`, `try/except`, `=`, `None`, `+=`, import-style statements). Read it as prose, not code.

**Rule:** any change to the CLI (`pdfs_to_epub/cli.py`, `pdfs-to-epub.sh`, `pdfs_to_epub/pipeline.py`) or the GUI (`pdfs-to-epub-gui.py`, `launch-gui.sh`) must be reflected in `docs/DESIGN.md` in the same change — update the relevant architecture, entry sequence, worker loop, CLI loop, option table, window-pause behavior, settings, and error-handling as needed. A change that leaves `docs/DESIGN.md` stale is not complete.

**Rule:** any change to user-visible behavior (commands, options, flags, paths, defaults, output layout, window behavior, settings) must update the matching `docs/*.md` in the same commit:
- user-facing behavior (CLI/GUI usage, FAQ, log formats) → `docs/USER-GUIDE.md`
- design/architecture (pipeline stages, data flow, settings model) → `docs/DESIGN.md`
- roadmap items (new/changed plans, checkboxes, difficulty tags) → `docs/ROADMAP.md`

Docs-only changes (typos, links, rewording) update the docs directly; behavior changes never leave the docs stale. A commit that changes behavior but leaves `docs/*.md` stale is not complete.

## Project overview

`pdfs-to-epub` converts PDFs to Markdown + EPUB books: conda activation → hardware detection → OCR → metadata injection → EPUB generation → summary.

## Project structure

```
pdfs-to-epub.sh           # Thin Bash shim — conda activation + console script call
pdfs-to-epub-gui.py       # Desktop GUI (PySide6)
launch-gui.sh             # Bash wrapper for GUI
pdfs_to_epub/             # Installable package (pip install .)
  pipeline.py             # Main orchestration (shared by CLI and GUI)
  marker.py / epub.py     # OCR (marker_single) / EPUB (pandoc) backends
  metadata.py / hardware.py / settings.py / progress.py / json_utils.py / cli.py
  extract_pdf_meta.py     # Standalone CLI helper: PDF metadata → YAML front matter
pyproject.toml             # Package metadata + console script
docs/                     # USER-GUIDE.md, DESIGN.md, ROADMAP.md, images/
samples/                  # Sample PDFs (gitignored)
output/                   # Markdown + images (gitignored)
settings.yaml             # Shared settings (CLI + GUI), gitignored (dev fallback)
README.md                 # User docs
CONTRIBUTING.md           # Contribution guidelines
LICENSE                   # MIT
```

(gitignore ignores output/, samples/*.pdf/epub, samples/output/, settings.yaml,
BUGS.md, REFACTORING.md, __pycache__/, build/, *.egg-info/, dist/.)

## Commands

| Command | Description |
|---------|-------------|
| `bash -n pdfs-to-epub.sh` | Syntax check before committing a shell change |
| `pdfs-to-epub samples/ output/` | Full verification run (needs OCR env) |
| `QT_QPA_PLATFORM=offscreen ./launch-gui.sh` | GUI headless smoke test |

Run/usage details live in README.md; GUI details in docs/USER-GUIDE.md.

## Testing the GUI headless

The GUI (PySide6) cannot be visually verified headless — verify construction + logic instead:

```bash
QT_QPA_PLATFORM=offscreen python3 - <<'PY'
import importlib.util
spec = importlib.util.spec_from_file_location("gui", "pdfs-to-epub-gui.py")
g = importlib.util.module_from_spec(spec)
spec.loader.exec_module(g)
from PySide6.QtWidgets import QApplication
app = QApplication([])
w = g.MainWindow(); w.show()
print("GUI_INSTANTIATED_OK")
print("settings:", g.load_settings())
PY
```

- `QT_QPA_PLATFORM=offscreen` is required — without it, Qt aborts. Import via `importlib.util` (the hyphen in the filename prevents `import`); `python3 -m py_compile pdfs-to-epub-gui.py` first — a syntax error kills the GUI at startup.
- Settings round-trip: load → save → load must return identical values.
- Don't claim the GUI "looks right" headless — only that it constructs and its logic works.

## Dependency rules

- CLI (`pdfs_to_epub/cli.py`, console script `pdfs-to-epub`): conda activation, window-pausing, background EPUB jobs. Everything else (discovery, skip logic, OCR, metadata, EPUB paths, summary) lives in `pipeline.py` (shared with the GUI). `pdfs-to-epub.sh` is a thin Bash shim.
- GUI (`pdfs-to-epub-gui.py`): imports pipeline/hardware/metadata/epub; uses `settings.yaml`.
- Both read the same `settings.yaml` for defaults; precedence: CLI option > env var > `settings.yaml` > auto-detection. `--settings <path>` selects the file (default `~/.config/pdfs-to-epub/settings.yaml`, repo checkout as dev fallback).

