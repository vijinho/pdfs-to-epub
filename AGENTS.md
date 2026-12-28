# AGENTS.md — pdfs-to-epub

[toc]

Guidance for coding agents working on this project. Read this before making
changes.

**Author:** Vijay Mahrra — [https://github.com/vijinho](https://github.com/vijinho) — vijay@yoyo.org

## Boundaries

- Push only when asked — commits stay local by default. "Ready" = tests green + docs updated in the same commit + CHANGELOG entry added.
- Never add dependencies beyond what's needed; no new packages/services without asking.
- Never remove the `sleep` in `wait_for_window` — it prevents a busy-loop that would spin the CPU/GPU during the pause window.
- Never touch `sys.platform` in call sites — import from `pdfs_to_epub.platform`.
- Never read, print, or commit secrets, `.env*`, credentials, or tokens.

## Security

Follow [docs/security.md](docs/security.md) during any audit, review, or code change. It covers input validation/escaping, secrets handling, file-system safety, dependency hygiene, logging, subprocess safety, and OCR-content handling. Do not bypass it; fix the root cause instead.

## Git workflow

**Pushing:** commits stay local until the user asks. When asked, push to `origin` (`main`) — the remote is `https://github.com/vijinho/pdfs-to-epub.git` (HTTPS); use `git push` for the branch (or `gh` for GitHub-side inspection and PRs). See Boundaries.

**Remote work with GitHub: use `gh`.** if brew is installed, `gh` maybe at `/home/linuxbrew/.linuxbrew/bin/gh` (not on PATH) — prepend it to PATH or use the full path. Inspect via `gh pr view` / `gh issue view` / `gh run list` / `gh release list`; pushes (`git push`) and GitHub writes (`gh pr create`, etc.) are permitted when the user asks. When the user asks to push, run `git push` (or the `gh` write) after the commit and report the result.

**Verify CI after pushing.** `gh run list --repo vijinho/pdfs-to-epub --limit 3` (or `gh run watch <id> --exit-status`) — a red run is fixed forward immediately; never leave `main` red across sessions. Local gates (ruff + pytest) do not cover CI-only jobs: the `epub-conformance` job runs `pytest -m integration` against the toolchain pinned in `environment.lock`, so toolchain drift surfaces only in CI (B26 lesson: apt pandoc 3.7.0.2 vs locked 3.11 sat red for a day before anyone looked).

1. **Before every change:** `git add <files you changed> && git commit -m "checkpoint: before <change>"` — never `git add -A` (sweeps in untracked artifacts). New files are staged by name in the checkpoint commit — never leave a new file untracked for the next commit.
2. **After successful verification:** roadmap items and bug fixes commit on their working branch (`roadmap/<N>-<slug>` / `fix/B<N>-<slug>`) and land via squash-merge into `main` — one complete commit per item/bug. Everything else commits on `main` (`fix:`, `feat:`, `docs:`, `chore:`; reserve `checkpoint:` for pre-change checkpoints). Release commits use `chore: release prep for vX.Y.Z`, created by `scripts/release.sh` (the `stable:` prefix is a v1.x-era relic of the manual flow — do not reuse it).
3. **Docs check before committing** — verify every `docs/*.md` and top-level doc (`README.md`, `CONTRIBUTING.md`) matches the change (see `Design reference` → docs rule); update stale docs in the same commit.
4. **Update `CHANGELOG.md`** — add entries to `## Unreleased` as you work.
5. Branches: `main` (working + released — tags are created here) · **every roadmap item and bug fix gets its own working branch** (`roadmap/<N>-<slug>` / `fix/B<N>-<slug>`), squash-merged into `main` and deleted when ready · optional `feat/`/`refactor/`/`chore/`/`docs/` branches for other isolated work; trivial fixes and ad-hoc chores go straight to `main`. Full branch strategy, naming, and the agent-session protocol: [docs/git-workflow.md](docs/git-workflow.md). Release process — version bump, pre-release checklist, tag/rollback — lives in [docs/releases.md](docs/releases.md).

## Platform support

`pdfs_to_epub/platform.py` is the single dispatch point (detect_platform / locate_conda_sh / locate_tool / gpu_mib / total_memory_mib / launcher_name / launcher_command). Linux is fully tested; macOS experimental; Windows/FreeBSD raise `UnsupportedPlatformError`. Call sites never touch `sys.platform` — import from `pdfs_to_epub.platform` (see Boundaries). Detail: README.md → "Platform support".

## Roadmap discipline

Format spec for `docs/roadmap.md`:

- The file is lean: no format spec, no lifecycle rules — those live here. Sections: `A. Out of scope (by design)` (permanent decisions, no numbers) and `B. Improvements` (numbered, checkboxed, `(N/10)` tag each). No round labels; empty sections are deleted and recreated when content arrives.
- Item format: `- [ ] 3. (5/10) <title> — <detail>. Decision (YYYY-MM-DD): <chosen fix>.` Out-of-scope entries: `- <title> — <detail>. Decision (YYYY-MM-DD): no action (by design).`
- Workflow: propose options with a rank, ask the user, record the Decision line.
- Separation from `BUGS.md`: roadmap.md = improvements with no confirmed defect (theme sections); BUGS.md = confirmed defects (severity sections, B-numbers). A roadmap item that fixes an existing bug cross-references the B-number and never re-lists the defect; an item that is really a confirmed defect belongs in BUGS.md.
- Done history lives in `CHANGELOG.md` — never duplicate a done item in the roadmap.

Every item in `docs/roadmap.md` carries a difficulty tag `(x/10)` after the number — `- [ ] 3. (5/10) <title>`, 10 = hardest. Estimate at add time, update on material scope change (1 module + test → 1–3; module + integration points → 4–6; multi-module restructure → 7–8; GPU/conda stack or external protocol → 8–10). Out-of-scope items (Section A) carry no tags — informational.

When a commit addresses a roadmap item, **tick its box (`- [x]`) and remove the item from `docs/roadmap.md` in the same commit** — the done history lives in `CHANGELOG.md` (e.g. `fix: ...` entries). Note partial scope in the commit/CHANGELOG entry instead of the roadmap (e.g. "CLI report only; --fix pending"). Do not leave an implemented item unchecked; do not tick an item only partially done without flagging the gap in the box line.

## Conventions

- **Repeated code blocks live in a shared library.** Never copy-paste the same logic into two files. Production reuse → a module in `pdfs_to_epub/` (e.g. `text_utils.py`, `epub_jobs.py`, `hardware.py`); test reuse → `tests/helpers.py` (shared fixtures: `touch_pdf`, `layout`, `write_md`, `settings_file`, `fake_hw`, `no_conda`/`no_epubs`/`no_gui_epubs`, `load_gui_module()` + `qapp()`). If two files reach for the same block, that block is a candidate for the library in the same commit.
- **Every function and class carries a docstring** — top-level and nested; one line is fine; says *what* and, where the *why* isn't obvious, *why*. No empty docstrings. `ruff` does not check this; it is a review rule.
- **New/modified code blocks are fully commented and tested before commit.** Every new or modified block (function, class, module-level statement, shell stanza) carries a docstring/comment explaining why where the why is non-obvious, and has a real test that pins its behavior (or a named stub). A commit that adds or changes logic without a corresponding test, comment, or stub is not complete — no exceptions for "small" changes. Existing functions touched must stay docstring-complete; a modified function that loses its docstring is regressed code.
- **Docs-sync grep on user-visible changes.** When adding or renaming anything user-visible (a CLI flag, settings key, conda env name, GUI help text), grep every surface in the same change — `grep -rn '<old-name>' docs/ README.md gui/ pdfs_to_epub/ launch-gui.* *.sh scripts/` — and update every hit. `tests/test_docs_sync.py` mechanically pins the main surfaces (README flags vs `cli.py`, design.md key list vs `DEFAULTS`, launcher env names vs `constants.CONDA_ENV`, GUI help terms, CI toolchain vs `environment.lock`) — drift fails the suite instead of waiting for a later audit (B16/B19/B20/B22 lessons).
- **Verify a fix against behaviour, not against other docs.** A doc fix that restates how the code behaves must be checked against the code itself (read the implementation or run it) — neighbouring docs can be stale too (B24 lesson: a "fix" asserted output-folder placement, but `epub_path_for` puts the EPUB beside the source PDF by default).
- **Every code change satisfies `docs/security.md`.** Its per-change checklist (trust-boundary validation at the boundary, argv-list subprocesses with explicit timeouts, contained output paths, no secrets, pinned dependencies, gates green, docs synced) is mandatory for every commit — the audit rules at the end of that file apply to review and to any audit pass. `tests/test_security.py` pins the mechanical rules (no `shell=True`, `yaml.safe_load` only, CI type + dependency-audit gates).
- `CONDA_DEFAULT_ENV` is read-only (detect the active env).

## Tests

Full layout, commands, grouping, coverage gate and keep/remove rules:
[docs/testing.md](docs/testing.md). The parts that matter here:

- **Run it** (`## Run it`) — `.venv/bin/python -m pytest tests/` (hermetic; no GPU).
  `pytest -m integration` is opt-in (real pandoc + fixture).
- **The gate** (`## The gate`) — pre-commit bar: `ruff check .` + full suite. CI: same +
  coverage floor (~69% actual / 60% floor). Suite red = never commit.
- **How the tests are grouped** (`## How the tests are grouped`) — pure-logic →
  end-to-end → integration. Reuse helpers from `tests/helpers.py`
  (`touch_pdf`, `layout`, `write_md`, `settings_file`, `fake_hw`, `fake_backend`,
  `no_conda`/`no_epubs`/`no_gui_epubs`, `load_gui_module()` + `qapp()`).
- **Rules for keeping tests** (`## Rules for keeping tests`) — a test stays only if it
  (1) pins an observable contract, (2) would catch a named regression, (3) has expected
  values justified independently of the implementation, (4) adds distinct value.
  Fails any → fix the assertion or delete the test. Stubs: never bare `pass`; name a
  concrete, credible reason; promote it to a real test when it becomes possible.
- **GUI widget tests** (`tests/test_gui_widgets.py`, marker `gui`) — pytest-qt: real
  MainWindow/SettingsDialog offscreen, objectName-findable widgets, QTest input
  simulation. Covers wiring/state/layout invariants (button enablement, theme
  toggle, dialog toggles) — not the conversion pipeline (that stays with
  `test_gui_worker.py`) nor real OCR.
- **GUI Testing for Humans** (`## GUI Testing for Humans`) — the remaining manual
  checklist (drag & drop visuals, running-hours gate, real conversion, log output).
  Not machine-testable end-to-end; it is the verification path for GUI features.

Hard rules (same as docs/testing.md):
- Every function in `pdfs_to_epub/` has a real test; a named stub (`pytest.skip("<reason>")`) is only for GPU/conda/subprocess/machine-dependent paths that cannot be exercised hermetically.
- `cli.main()`, `ConversionWorker`, `run_pipeline` are tested end-to-end with the OCR
  subprocess monkeypatched out (real filesystem, real progress file).
- Real OCR is never automated — verify manually with `--dry-run --json` + a sample run.
- Removing a test: apply the four keeping conditions before deleting; never delete a
  failing/kept test merely because it's redundant.

## Stalled / looping agents

When blocked by a repeating condition (same error recurring, infinite loop, same command failing the same way every attempt), do not silently retry. Instead:

1. **Stop** the failing action — no same-command retry without a new hypothesis.
2. **Describe exactly what was tried** — command, error, attempt count.
3. **Suggest concrete fixes** — check X / change Y / tool broken → fall back.
4. **Prompt the user** — cancel/undo · attempt the fix · do nothing further; do not proceed without the answer.

## Bug handling (BUGS.md)

- `BUGS.md` is tracked in git — commit it normally. The durable record of fixed bugs is `CHANGELOG.md` (bug-fix entries) — never duplicate a fix in both.
- Bugs are tracked one entry per bug (B1, B2, ...), unique number, grouped by severity (Critical/High/Medium/Low). Each item carries a checkbox (`- [ ]` open / `- [x]` fixed-in-tree), a `(N/10)` difficulty tag, `Repro:` / `Expected vs actual:` one-liners, and a `Decision (YYYY-MM-DD): ...` line. Same checkbox discipline as `docs/roadmap.md`.
- When you find a bug: record it in BUGS.md (file, symptom, root cause) first — do not fix silently. When you fix it: tick the box, remove the item in the same commit, add the matching `fix: ...` line under `## Unreleased` in `CHANGELOG.md`.
- Non-fatal issues (e.g. epubcheck warnings) go under "Not bugs" or as a Medium entry — do not mark them fixed.
- Boundary with `docs/roadmap.md`: BUGS.md = confirmed defects (severity sections, B-numbers). roadmap.md = improvements with no confirmed defect (theme sections). A roadmap item that fixes an existing bug cross-references the B-number and never re-lists the defect. An item that is really a confirmed defect belongs in BUGS.md, not roadmap.md.

## Naming conventions

- Shell scripts / Python functions: `snake_case` — `inject_metadata`, `make_epub`, `extract_pdf_meta`.
- Shell locals: `snake_case` — `md_file`, `pdf`, `out_dir`. Python locals: `snake_case` — `pdf`, `md_file`, `epub_file`.
- Constants / env vars: `UPPER_SNAKE_CASE` — `SURYA_INFERENCE_PARALLEL`.

## Bash best practices

- `set -euo pipefail`; quote all variables; `$(...)`; `local` function-locals.
- Capture exit codes explicitly (`|| pandoc_status=$?`) before `set -euo pipefail` clobbers it.
- `10#` prefix for `date` arithmetic (`10#$H` avoids octal parsing of `08`); `[[ ... ]]` for tests; `find -print0 | sort -z` for filenames with spaces.

## Python best practices

- `#!/usr/bin/env python3` shebang; imports stdlib → third-party → local; `if __name__ == '__main__': main()`.
- Type hints on signatures; docstring usage examples (`>>> load_settings()`) for functions in `pdfs_to_epub/`.
- `try/except` around optional imports (e.g. `pypdfium2`); never print raw tracebacks; `pathlib` over `os.path`.

## Design reference

See [docs/design.md](docs/design.md) — the unified design reference, plain-English pseudo-code (no programming language syntax). Read it as prose, not code.

**Rule:** any change to the CLI (`cli.py`, `pdfs-to-epub.sh`, `pipeline.py`) or the GUI (`pdfs-to-epub-gui.py`, `launch-gui.sh`) must be reflected in `docs/design.md` in the same change. A change that leaves design.md stale is not complete.

**Rule:** any change to user-visible behavior (commands, options, flags, paths, defaults, output layout, window behavior, settings) must update the matching `docs/*.md` in the same commit — user-facing → `docs/user-guide.md`; design/architecture → `docs/design.md`; roadmap items → `docs/roadmap.md`. Docs-only changes don't need a behavior commit. A commit that changes behavior but leaves docs stale is not complete.

**Design decision — cross-PDF parallelism (CLI):** `cli.py` dispatches PDFs to a semaphored thread pool bounded by `--jobs` (default 1, serial); each worker still honours `--parallel` as the inference-worker count via `SURYA_INFERENCE_PARALLEL` (default: auto-detected). The GUI remains serial (one PDF at a time). The window cap reads a live count (`window_count` + already-dispatched jobs) so it blocks mid-dispatch.

## Project structure

```
pdfs-to-epub.sh / pdfs-to-epub-gui.py / launch-gui.{sh,command,bat}   entry points
pdfs_to_epub/   surya_worker/epub (backends), pipeline.py (shared orchestration);
                settings · metadata · hardware · platform · progress · conda · verify · eta ·
                json_utils · cleanup · extract_pdf_meta are library modules
tests/          pytest suite; docs/ user-guide.md · design.md · testing.md · roadmap.md · BUGS.md
```

## Commands

| Command | Description |
|---------|-------------|
| `bash -n pdfs-to-epub.sh` | Syntax check before committing a shell change |
| `pdfs-to-epub samples/ output/` | Full verification run (needs OCR env) |

Run/usage details live in README.md; GUI details in docs/user-guide.md.

## Testing the GUI headless

pytest-qt widget tests (`tests/test_gui_widgets.py`, marker `gui`) drive the real
widget tree (MainWindow/SettingsDialog) via `qtbot` + `QTest` — widgets are found by
`objectName` (tagged in `pdfs-to-epub-gui.py`). Heavy parts (OCR/pandoc) are not
started. Run the full suite with plain `.venv/bin/python -m pytest tests/` (the file
runs under the default `offscreen` platform), or just the GUI tests:
`.venv/bin/python -m pytest tests/test_gui_widgets.py`.

- Settings round-trip: load → save → load must return identical values.
- Don't claim the GUI "looks right" headless — only that it constructs and its logic works.

## Dependency rules

- CLI (`cli.py`, console script `pdfs-to-epub`): conda activation (`conda.ensure_surya_env`), window-pausing (`window_hours`), background EPUB jobs (`epub_jobs`). Everything else lives in `pipeline.py` (shared with the GUI). `pdfs-to-epub.sh` is a thin Bash shim.
- GUI (`pdfs-to-epub-gui.py`): imports pipeline/hardware/metadata/epub; uses `settings.yml`.
- Both read the same `settings.yml` for defaults; precedence: CLI option > env var > `settings.yml` > auto-detection. `--settings <path>` selects the file (default `~/.config/pdfs-to-epub/settings.yml`, repo checkout as dev fallback).   

