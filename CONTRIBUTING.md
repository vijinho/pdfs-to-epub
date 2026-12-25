# Contributing

Basic workflow for getting a change accepted.

## Local setup

Requires Python 3.10+.

```bash
python -m venv .venv
.venv/bin/pip install -e .
.venv/bin/pip install pytest ruff
```

Run the hermetic test suite (no GPU, no conda env needed):

```bash
.venv/bin/python -m pytest tests/
```

Full test layout: [docs/testing.md](docs/testing.md).

## Reporting issues

Open an issue before starting large changes so the approach can be agreed. Include: what you did, what you expected, what happened, plus `./pdfs-to-epub.sh --help` output or the GUI log if relevant.

## Workflow

1. Fork and branch from `main`.
2. Make small, atomic commits (one logical step each). Never `git add -A` — stage only the files you changed.
3. Use the commit prefixes in `AGENTS.md` (`checkpoint:`, `stable:`, `fix:`, `feat:`, `docs:`, `chore:`): `checkpoint:` marks a safe point before a change; `stable:` marks a verified, released state; everything else is conventional (`fix:`/`feat:`/`docs:`/`chore:`).
4. Verify before submitting:

   ```bash
   ruff check .
   pytest tests/
   bash -n pdfs-to-epub.sh
   python3 -m py_compile pdfs-to-epub-gui.py pdfs_to_epub/extract_pdf_meta.py
   ```

   plus a successful conversion run (`[EPUB ✓]`).
5. Open a PR against `main`; keep generated files (`output/`, `samples/*.pdf`) out of commits.

## Review expectation

A maintainer will respond within a few working days. If a PR sits silent for longer, nudge the thread once.

## Style

- Keep changes minimal and focused; don't reformat unrelated code.
- No secrets, tokens, or personal paths in commits.
- Update `README.md`, `CHANGELOG.md`, `docs/design.md` when behavior changes.

## Code of conduct

See [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).

## Releases

Maintainer-facing release process (versioning strategy, pre-release checklist, tagging) lives in [docs/releases.md](docs/releases.md).
