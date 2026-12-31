# Contributing

[toc]

Basic workflow for getting a change accepted.

## Local setup

Requires Python 3.10+.

```bash
python -m venv .venv
# dev tools + the runtime deps the suite exercises: PySide6 (GUI tests) and
# pypdfium2 (page-count/cover probes). `.[dev]` alone leaves those out.
.venv/bin/pip install -e '.[dev,gui,metadata]'
```

Run the hermetic test suite (no GPU, no [conda](https://docs.conda.io) env needed):

```bash
.venv/bin/python -m pytest tests/
```

Full test layout: [docs/dev/testing.md](docs/dev/testing.md).

## Reporting issues

Open an issue before starting large changes so the approach can be agreed. Include: what you did, what you expected, what happened, plus `./pdfs-to-epub.sh --help` output or the GUI log if relevant.

## Workflow

1. Fork and branch from `main` (branch strategy + naming: [docs/dev/git-workflow.md](docs/dev/git-workflow.md)).
2. New/modified code blocks are fully commented and tested before commit: every new/modified function, class, and module-level block carries a docstring or comment (why, not what), and a real test pins its behavior (or a named `pytest.skip` stub). A commit adding or changing logic without test/comment/stub is not complete.
3. Make small, atomic commits (one logical step each). Never `git add -A` — stage only the files you changed, including any new files created by the change; a new file is never left untracked for the next commit.
4. Use the commit prefixes in `AGENTS.md` (`checkpoint:`, `fix:`, `feat:`, `docs:`, `chore:`): `checkpoint:` marks a safe point before a change; everything else is conventional (`fix:`/`feat:`/`docs:`/`chore:`); releases use `chore: release prep for vX.Y.Z` (docs/dev/releases.md).
5. Verify before submitting:

   ```bash
   [ruff](https://docs.astral.sh/ruff/) check .
   [mypy](https://mypy-lang.org/) .
   [pytest](https://docs.pytest.org/) tests/
   bash -n pdfs-to-epub.sh
   python3 -m py_compile pdfs-to-epub-gui.py pdfs_to_epub/extract_pdf_meta.py
   ```

   `pytest tests/` includes the pytest-qt GUI widget tests ([marker](https://github.com/datalab-to/marker) `gui`), which
   run offscreen and need no display or GPU.

   plus a successful conversion run (`[EPUB ✓]`).

   Then a deliberate self-review of the staged diff before committing — code (edge/error paths, concurrency, caller side effects) and tests (assertions pin the intended behaviour; no wrong-reason passes) — per the full rule in [docs/dev/git-workflow.md](docs/dev/git-workflow.md) §Reminder of the hard gates.
6. Open a PR against `main` via `gh pr create` — `gh` is the supported path for anything GitHub-side: read-only inspection via `gh pr view` / `gh issue view` / `gh run list` / `gh release list`, PR creation as the one write. Agents do **not** open PRs — they leave the tree committed and the human owner opens the PR. Keep generated files (`output/`, `samples/*.pdf`) out of commits.

## Review expectation

A maintainer will respond within a few working days. If a PR sits silent for longer, nudge the thread once.

## Style

- Keep changes minimal and focused; don't reformat unrelated code.
- No secrets, tokens, or personal paths in commits.
- Update `README.md`, `CHANGELOG.md`, `docs/dev/design.md` when behavior changes.

## Code of conduct

See [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).

## Releases

Maintainer-facing release process (versioning strategy, pre-release checklist, tagging) lives in [docs/dev/releases.md](docs/dev/releases.md).
