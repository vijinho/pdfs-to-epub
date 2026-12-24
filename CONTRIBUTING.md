# Contributing

Basic workflow for getting a change accepted.

**Author:** Vijay Mahrra — [https://github.com/vijinho](https://github.com/vijinho) — vijay@yoyo.org

## Reporting issues

Open an issue before starting large changes so the approach can be agreed. Include: what you did, what you expected, what happened, plus `./pdfs-to-epub.sh --help` output or the GUI log if relevant.

## Workflow

1. Fork and branch from `main`.
2. Make small, atomic commits (one logical step each).
3. Use the commit prefixes in `AGENTS.md` (`checkpoint:`, `stable:`, `fix:`, `feat:`, `docs:`, `chore:`).
4. Verify before submitting: `ruff check .`, `pytest tests/`, `bash -n pdfs-to-epub.sh`, `python3 -m py_compile pdfs-to-epub-gui.py pdfs_to_epub/extract_pdf_meta.py`, and a successful conversion run (`[EPUB ✓]`).
5. Open a PR against `main`; keep generated files (`output/`, `samples/*.pdf`) out of commits.

## Style

- Keep changes minimal and focused; don't reformat unrelated code.
- No secrets, tokens, or personal paths in commits.
- Update `README.md`, `CHANGES.md`, `docs/DESIGN.md` when behavior changes.

## Releases

Branch strategy: `main` (working) · `stable` (known-good snapshot; updated only after full verification) · `feature` (optional isolated PR branch).

Choosing the version:

- **MAJOR** — breaking changes (incompatible CLI/GUI/pipeline behavior)
- **MINOR** — new features, backward compatible
- **PATCH** — bug fixes, backward compatible

If unsure, treat it as MINOR (new feature) rather than PATCH.

`pyproject.toml` is the single source of truth for the version; `CHANGES.md` and the git tag are derived from it.

**Pre-release checklist (D7):**

1. Verify clean `git status` (no stale tracked artifacts) and full test suite (`pytest tests/`).
2. Bump `pyproject.toml`'s `version` in the same commit as the release changes.
3. Rename `## Unreleased` in `CHANGES.md` to `## vX.Y.Z — tagged vX.Y.Z (stable branch) (YYYY-MM-DD)`; commit.
4. Checkout `stable`, merge `main`, tag `vX.Y.Z`, checkout `main`.
5. Rollback if broken: `git checkout stable`.

## Code of conduct

Be respectful and constructive; resolve disagreements in the issue/PR thread, not in person.
