# Contributing

Thanks for your interest in contributing to pdfs-to-epub! This document
describes the basic workflow for getting a change accepted.

**Author:** Vijay Mahrra — [https://github.com/vijinho](https://github.com/vijinho) — vijay@yoyo.org

## Reporting issues

- Open an issue before starting large changes so the approach can be agreed.
- Include: what you did, what you expected, what happened, and the output of
  `./pdfs-to-epub.sh --help` (or the GUI log) if relevant.

## Development workflow

1. Fork the repository and create a branch from `main`.
2. Make your change in small, atomic commits (one logical step per commit).
3. Use the commit message conventions in `AGENTS.md` (`checkpoint:`, `stable:`,
   `fix:`, `feat:`, `docs:`, `chore:`).
4. Verify before submitting: `ruff check .`, `pytest tests/`,
   `bash -n pdfs-to-epub.sh`,
   `python3 -m py_compile pdfs-to-epub-gui.py pdfs_to_epub/extract_pdf_meta.py`, and a
   successful conversion run (`[EPUB ✓]`).
5. Open a pull request against `main`. Keep the working tree clean — no
   generated files (`output/`, `samples/*.pdf`) in the commit.

## Style

- Keep changes minimal and focused; do not reformat unrelated code.
- No secrets, tokens, or personal paths in commits.
- Update documentation (`README.md`, `CHANGES.md`, `DESIGN.md`) when behavior
  changes.

## Code of conduct

Be respectful and constructive. Disagreements should be resolved in the
issue/PR thread, not in person.
