# macOS Setup Guide

macOS-specific notes for pdfs-to-epub, verified on the M1 Pro MacBook Pro (2026-12-27).

The shared environment recipe (conda env, `surya-ocr`, pandoc, packages) lives in
[conda-env-setup.md](conda-env-setup.md) — do not duplicate it here. This doc covers
only the deltas and traps that are macOS-specific.

## What is different on macOS

- **Conda env:** the working env is `~/miniconda3/envs/surya` (python 3.12) via Miniconda,
  NOT the legacy `pdfs-to-epub` env nor a repo `.venv`. The launchers prefer an
  `pdfs-to-epub` env when it exists and fall back to `surya`; on this machine only
  `surya` exists, so the fallback is the path taken.
- **GUI backend:** PySide6 (not PyQt6/PySide2). GUI is `pdfs-to-epub-gui.py`.
- **OCR engine:** `surya_ocr` binary in the env (`envs/surya/bin/surya_ocr`); the
  Python module `surya_ocr` is absent. The CLI/GUI invoke the binary.
- **pandoc:** via Homebrew (`/opt/homebrew/bin/pandoc`). **epubcheck** is optional —
  `--check` reports it missing (non-fatal).
- **`.venv/`:** broken on this Mac (dangling `bin/python` symlink) — do not use.
  `launch-gui.sh --check` skips a broken `.venv` rather than probing it.
- **`.venv`/`macOS` launcher:** use `./launch-gui.command` (execs `launch-gui.sh`).
- **Fresh-checkout verified (2026-12-27):** clone at `~/src/pdfs-to-epub`,
  `./launch-gui.sh --check` passes (only optional missing: legacy `conda_env` name +
  `epubcheck`), real CLI conversion of an ONKYO sample completed (EPUB saved), and
  the user confirmed the GUI launches and works. Pre-existing checkout preserved at
  `~/src/pdfs-to-epub.bak`.
- **`requirements-minimal.txt` (untracked, Mac-local):** the minimal pin set used to
  seed the surya env (PySide6, pypdfium2, opencv, etc.). Needed for fresh installs.
  `requirements.txt` on the same Mac is corrupt (bogus `tesseract-same-as-python3`
  line + an embedded paste) — do not use it.

## Steps

1. `git pull` (or clone) in `~/src/pdfs-to-epub`.
2. `./launch-gui.sh --check` → expect only the two optional missing items.
3. GUI: `./launch-gui.command` (or `./launch-gui.sh`).
4. Headless:

   ```bash
   PYTHONPATH="$PWD" ~/miniconda3/envs/surya/bin/python3 -m pdfs_to_epub.cli <pdf> <output_dir>
   ```

5. `./setup.sh` on macOS: pandoc hint says `brew install pandoc`; next-step prints
   `./launch-gui.command`.

## Troubleshooting

- `GUI not launching` / `Environment check failed` → `./launch-gui.sh --check`;
  ensure `~/miniconda3/envs/surya/bin/python3` imports `yaml, pypdfium2, PySide6`.
- `surya_ocr` not found → `ls ~/miniconda3/envs/surya/bin/surya_ocr` (or it's on PATH).
- EPUB failure / missing pandoc → `command -v pandoc`; `brew install pandoc`.
- epubcheck missing → optional; ignore.
