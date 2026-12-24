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

## Code of conduct

Be respectful and constructive; resolve disagreements in the issue/PR thread, not in person.
