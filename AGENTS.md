# AGENTS.md — pdfs-to-epub

Guidance for coding agents working on this project. Read this before making
changes.

**Author:** Vijay Mahrra — [https://github.com/vijinho](https://github.com/vijinho) — vijay@yoyo.org

## Git workflow

**Pushing is the end-user's job.** Agent shells have no push credentials (SSH `Permission denied`, no network to the remote) — commits stay local. Never attempt a push from the agent; leave the working tree committed and tell the user the commit is ready to push.


1. **Before every change:** `git add <files you changed> && git commit -m "checkpoint: before <change>"` — never `git add -A` (sweeps in untracked artifacts).
2. **After successful verification:** commit on `main` (`fix:`, `feat:`, `docs:`, `chore:` — see prefixes below; reserve `checkpoint:` for pre-change checkpoints and `stable:` for verified releases tagged on `main`).
3. **Docs check before committing** — verify every `docs/*.md` and top-level doc (`README.md`, `CONTRIBUTING.md`) matches the change (see `Design reference` → docs rule); update stale docs in the same commit.
4. **Update `CHANGES.md`** — add entries to `## Unreleased` as you work.
5. Branches: `main` (working + released — tags are created here) · `feature` (optional). Release process — version bump, pre-release checklist, tag/rollback — lives in [CONTRIBUTING.md](CONTRIBUTING.md) → "Releases".

## Platform support

`pdfs_to_epub/platform.py` is the single dispatch point (detect_platform / locate_conda_sh / locate_tool / gpu_mib / total_memory_mib / launcher_name / launcher_command). Linux is fully tested; macOS experimental; Windows/FreeBSD raise `UnsupportedPlatformError`. Call sites never touch `sys.platform` — import from `pdfs_to_epub.platform`. Detail: README.md → "Platform support".

## Roadmap discipline

Every item in `docs/ROADMAP.md` carries a difficulty tag `(x/10)` after the number — `- [ ] 3. (5/10) <title>`, 10 = hardest. Estimate at add time, update on material scope change (1 module + test → 1–3; module + integration points → 4–6; multi-module restructure → 7–8; GPU/conda stack or external protocol → 8–10). Out-of-scope items (F) are tagged too — informational.

When a commit addresses a roadmap item, **tick its box (`- [x]`) and remove the item from `docs/ROADMAP.md` in the same commit** — the done history lives in `CHANGES.md` (e.g. `fix: ...` entries). Note partial scope in the commit/CHANGES entry instead of the roadmap (e.g. "CLI report only; --fix pending"). Do not leave an implemented item unchecked; do not tick an item only partially done without flagging the gap in the box line.

## Conventions

- **Parallel processing.** `--parallel` is the inference-worker count inside marker_single (Surya), not cross-PDF parallelism — PDFs are processed serially by design (OCR is GPU-bound). Never add a cross-PDF `--parallel`; if needed, add a separate `--jobs` flag.
- **Comments** document why, not what. Every working block of code committed must carry a docstring or comment; otherwise the commit is not complete.
- Do not add dependencies beyond what's needed.
- The `sleep` in `wait_for_window` is intentional — do not remove it.
- `CONDA_DEFAULT_ENV` is read-only (detect the active env).

## Tests

- `ruff check .` must pass (config in `pyproject.toml`) — enforced by CI.
- `pytest tests/` must be green before a commit touches `pdfs_to_epub/` (run with the markerpdf env's python, e.g. `/home/vijay/miniconda3/envs/markerpdf/bin/python -m pytest tests/`).
- **Every function in the `pdfs_to_epub/` library modules must have a test in `tests/`** — a real test, or a stub, unless it is not possible.
- **Stubs** are allowed only for functions that genuinely cannot be tested without the GPU/conda/subprocess stack (`marker.py` OCR orchestration, `epub.py` pandoc invocation, `pipeline.py` orchestration, `cli.py` main, machine-dependent `hardware.py` probes, `extract_pdf_meta.py`). A stub is `pytest.skip("<reason>")` — never a bare `pass` — and names the reason.
- **Everything else gets a real test** — settings validation, JSON helpers, progress round-trips, hardware threshold logic, metadata injection, path computation, dry-run/skip orchestration.
- The main programs (`cli.main()`, `ConversionWorker`, `run_pipeline`) are tested end-to-end with the OCR subprocess monkeypatched out (`process_pdf` / `run_single_pdf` / `run_full_pipeline` / `_make_epub_bg` / `_activate_conda`), real filesystem, real progress file.
- Real OCR is NOT automated (needs the markerpdf env + GPU); verify manually. The `integration` marker is registered but intentionally empty.
- When a stub becomes possible, promote it to a real test in the same change.
- Do not commit a `tests/` change that leaves the suite red.

## Stalled / looping agents

When blocked by a repeating condition (same error recurring, infinite loop, same command failing the same way every attempt), do not silently retry. Instead:

1. **Stop** the failing action — no same-command retry without a new hypothesis.
2. **Describe exactly what was tried** — command, error, attempt count.
3. **Suggest concrete fixes** — check X / change Y / tool broken → fall back.
4. **Prompt the user** — cancel/undo · attempt the fix · do nothing further; do not proceed without the answer.

## Bug handling (BUGS.md)

- `BUGS.md` is tracked in git — commit it normally. The durable record of fixed bugs is `CHANGES.md` (bug-fix entries) — never duplicate a fix in both.
- Bugs are tracked one entry per bug (B1, B2, ...), unique number, grouped by severity (Critical/High/Medium/Low). Each item carries a `(N/10)` difficulty tag and a `Decision (YYYY-MM-DD): ...` line.
- When you find a bug: record it in BUGS.md (file, symptom, root cause) first — do not fix silently. When you fix it: tick the checkbox and remove the item in the same commit, add the matching `fix: ...` line under `## Unreleased` in `CHANGES.md`. Leave unfixed bugs unchecked.
- Non-fatal issues (e.g. epubcheck warnings) go under "Not bugs" or as an unchecked Medium entry — do not mark them fixed.
- Boundary with `docs/ROADMAP.md`: BUGS.md = confirmed defects (severity sections, B-numbers). ROADMAP.md = improvements with no confirmed defect (theme sections). A roadmap item that fixes an existing bug cross-references the B-number and never re-lists the defect. An item that is really a confirmed defect belongs in BUGS.md, not ROADMAP.md.

## Naming conventions

- Shell scripts / Python functions: `snake_case` — `inject_metadata`, `make_epub`, `extract_pdf_meta`.
- Shell locals: `lower_case` — `md_file`, `pdf`, `out_dir`. Python locals: `snake_case` — `pdf`, `md_file`, `epub_file`.
- Constants / env vars: `UPPER_SNAKE_CASE` — `SURYA_INFERENCE_PARALLEL`.

## Bash best practices

- `set -euo pipefail`; quote all variables; `$(...)`; `local` function-locals.
- Capture exit codes explicitly (`|| pandoc_status=$?`) before `set -euo pipefail` clobbers it.
- `10#` prefix for `date` arithmetic (`10#$H` avoids octal parsing of `08`); `[[ ... ]]` for tests; `find -print0 | sort -z` for filenames with spaces.

## Python best practices

- `#!/usr/bin/env python3` shebang; docstring at the top of every script; imports stdlib → third-party → local; `if __name__ == '__main__': main()`.
- Type hints on signatures; docstring usage examples (`>>> load_settings()`) for functions in `pdfs_to_epub/`.
- `try/except` around optional imports (e.g. `pypdfium2`); never print raw tracebacks; `pathlib` over `os.path`.

## Design reference

See [docs/DESIGN.md](docs/DESIGN.md) — the unified design reference, plain-English pseudo-code (no programming language syntax). Read it as prose, not code.

**Rule:** any change to the CLI (`cli.py`, `pdfs-to-epub.sh`, `pipeline.py`) or the GUI (`pdfs-to-epub-gui.py`, `launch-gui.sh`) must be reflected in `docs/DESIGN.md` in the same change. A change that leaves DESIGN.md stale is not complete.

**Rule:** any change to user-visible behavior (commands, options, flags, paths, defaults, output layout, window behavior, settings) must update the matching `docs/*.md` in the same commit — user-facing → `docs/USER-GUIDE.md`; design/architecture → `docs/DESIGN.md`; roadmap items → `docs/ROADMAP.md`. Docs-only changes don't need a behavior commit. A commit that changes behavior but leaves docs stale is not complete.

## Project structure

```
pdfs-to-epub.sh        # Thin Bash shim — conda activation + console script
pdfs-to-epub-gui.py    # Desktop GUI (PySide6) — thin frontend over pdfs_to_epub/
launch-gui.sh          # Bash wrapper for the GUI
pdfs_to_epub/          # Installable package (pip install .)
  pipeline.py          # Orchestration shared by CLI + GUI (run_pipeline / run_single_pdf / run_full_pipeline / process_pdf)
  cli.py               # CLI main — conda activation, window-pausing, background EPUB jobs
  marker.py / epub.py  # OCR (marker_single) / EPUB (pandoc) backends
  window_hours.py      # Window math: in_window / seconds_until_open / settings_bounds
  epub_jobs.py         # Shared spawn + tracker: make_epub_job / EpubJobTracker
  conda.py             # Marker-env activation (activate_conda_env / ensure_marker_env)
  settings.py / progress.py / json_utils.py / eta.py / verify.py
  platform.py          # OS dispatch (detect_platform / locate_* / gpu_mib / launcher_*)
  hardware.py / metadata.py / ocr.py
  extract_pdf_meta.py  # Standalone CLI helper: PDF metadata → YAML front matter
pyproject.toml         # Package metadata + console script
docs/                  # USER-GUIDE.md, DESIGN.md, ROADMAP.md, images/
tests/                 # pytest suite (tests/test_*.py)
README.md / CONTRIBUTING.md / AGENTS.md / CHANGES.md / BUGS.md
```
(gitignore ignores output/, samples/*.pdf/epub, samples/output/, settings.yaml, __pycache__/, build/, *.egg-info/, dist/.)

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

- CLI (`cli.py`, console script `pdfs-to-epub`): conda activation (`conda.ensure_marker_env`), window-pausing (`window_hours`), background EPUB jobs (`epub_jobs`). Everything else lives in `pipeline.py` (shared with the GUI). `pdfs-to-epub.sh` is a thin Bash shim.
- GUI (`pdfs-to-epub-gui.py`): imports pipeline/hardware/metadata/epub; uses `settings.yaml`.
- Both read the same `settings.yaml` for defaults; precedence: CLI option > env var > `settings.yaml` > auto-detection. `--settings <path>` selects the file (default `~/.config/pdfs-to-epub/settings.yaml`, repo checkout as dev fallback).
