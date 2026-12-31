# macOS Setup Guide

macOS-specific notes for pdfs-to-epub, verified on the M1 Pro MacBook Pro and a fresh arm64 Mac mini (2026-12-27).

**[Homebrew](https://brew.sh) is the preferred package manager on every Mac** — `brew install` for `[pandoc](https://pandoc.org)`,
`[llama.cpp](https://github.com/ggml-org/llama.cpp)` (Metal build), `[epubcheck](https://github.com/w3c/epubcheck)`, and `brew install --cask [miniconda](https://docs.conda.io/en/latest/miniconda.html)` for [conda](https://docs.conda.io). Recommended
for the same reason on x86 PCs (Linux/Windows): one consistent, reproducible package set instead of
per-distro dependency divergence, and fresh machines reproducible from a single brew list.
Distro package managers remain supported where brew is impractical.

The shared environment recipe (conda env, `surya-ocr`, pandoc, packages) lives in
[conda-env-setup.md](conda-env-setup.md) — do not duplicate it here. This doc covers
only the deltas and traps that are macOS-specific.

## What is different on macOS

- **Conda env:** the working env is `~/miniconda3/envs/pdfs-to-epub` (python 3.12)
  via Miniconda. The launchers resolve it via `scripts/lib/env.sh` and create it
  (with the required packages) when missing — there is no `[surya](https://github.com/datalab-to/surya)`-env fallback on
  macOS; a working repo `.venv` is only a `launch-gui.sh` last resort.
- **GUI backend:** [PySide6](https://www.riverbankcomputing.com/software/pyside/) (not PyQt6/PySide2). The GUI is the `gui/` package
  (entry point `pdfs-to-epub-gui.py`).
- **OCR engine:** `surya_ocr` binary in the env (`envs/pdfs-to-epub/bin/surya_ocr`); the
  Python module `surya_ocr` is absent. The CLI/GUI invoke the binary.
- **pandoc:** via Homebrew (`/opt/homebrew/bin/pandoc`). **epubcheck** is optional —
  `--check` reports it missing (non-fatal).
- **`.venv/`:** broken on this Mac (dangling `bin/python` symlink) — do not use.
  `launch-gui.sh --check` skips a broken `.venv` rather than probing it.
- **`.venv`/`macOS` launcher:** use `./launch-gui.command` (execs `launch-gui.sh`).
- **Fresh-checkout verified (2026-12-27):** clone at `~/src/pdfs-to-epub`,
  `./launch-gui.sh --check` passes, real CLI conversion of an ONKYO sample completed
  (EPUB saved), and the user confirmed the GUI launches and works. `conda_env` now
  reads as available (not active) rather than missing (roadmap 24); `epubcheck` is
  present via brew on both verified Macs.
- **Energy tracking (item 43):** the power sampler (`pdfs_to_epub/power.py`)
  measures CPU+GPU package power via `powermetrics`, which needs sudo. A
  one-time scoped entry lets it run unattended:
  `echo "$(id -un) ALL=(ALL) NOPASSWD: /usr/bin/powermetrics" | sudo tee /etc/sudoers.d/powermetrics >/dev/null && sudo chmod 440 /etc/sudoers.d/powermetrics && sudo chown root:wheel /etc/sudoers.d/powermetrics`
  — the sampler then uses `sudo -n` (never prompts, so cron/inbox runs cannot
  hang on a password). Without it, benchmark rows record `source:
  "unavailable"` and the run proceeds normally (docs/user/benchmarking.md §13).
  The entry is scoped to the single binary — no blanket NOPASSWD.
- **CLI output argument is an output directory, not a file path.** `cli <pdf> <out>`
  organizes into `<out>/<doc-name>/<doc-name>.epub` + `.md`. Passing a `.epub` file
  path still creates a directory of that name. Confirmed identical on both Macs.
- **Shell activation trap (fixed 2026-12-27):** `conda init` writes the activation
  hook to `~/.bash_profile`, but interactive terminals read `~/.bashrc` — a fresh
  `conda init` leaves `conda activate` broken in interactive shells. The fix: keep
  the `conda shell.bash hook` block in `~/.bashrc` (`.bash_profile` stays a thin
  source of `.bashrc`). Verified: fresh interactive bash on the Mac activates the `pdfs-to-epub` env.
- **First-run OCR can fail cold.** The very first GUI conversion failed with
  `OCR failed (surya returned no result)`; the retry (warm) succeeded in 41s. If a
  first launch fails, just retry once — surya is cold-loading.
- **Mac mini (second Mac, fresh arm64) verified 2026-12-27:** Miniconda via
  `brew install --cask miniconda` → env at
  `/opt/homebrew/Caskroom/miniconda/base/envs/pdfs-to-epub` (NOT `~/miniconda3`). Accepting
  the two channel Terms of Service in `~/.condarc` (`channels: conda-forge, defaults`)
  is required before env creation works. `./setup.sh` green, `--check` clean, samples
  copied in (`samples/`, gitignored), CLI conversion + GUI conversion verified.
  Note the brew-cask layout is only reachable via `conda info --base` — the launchers
  resolve it that way (see `launch-gui.sh`). 2026-12-27 fix: a bare `~/.conda` dir
  (created by the channel ToS-accept flow, holding only `tos/` + `aau_token`, no
  `conda.sh`/`envs/`) used to shadow the real install in `conda.py`'s home scan,
  producing "conda not found" even though `conda info --base` worked.
  `_home_bases()` now only returns dirs containing `etc/profile.d/conda.sh` or `envs/`.
- **GPU:** OCR runs on the Apple GPU via Metal. surya_ocr (llamacpp backend) spawns
  llama-server with -ngl 99; the Homebrew llama.cpp/ggml builds are Metal-enabled.
  Observed ~30 tok/s (M1 machine) and ~71-77 tok/s (M1 Pro machine, 4 slots). Verified 2026-12-27 on the
  M1 Pro, Mac mini, and the fresh M1 MacBook Air. There is no Neural Engine path in this
  stack (llama.cpp/Metal and [MLX](https://github.com/ml-explore/mlx) both target the GPU, not the ANE).
- **`requirements-minimal.txt` (untracked, Mac-local):** the minimal pin set used to
  seed the pdfs-to-epub env (PySide6, [pypdfium2](https://pypdfium2.readthedocs.io), [opencv](https://opencv.org), etc.). Needed for fresh installs.
  The corrupt `requirements.txt` that used to sit beside it (bogus
  `tesseract-same-as-python3` line + an embedded paste) was removed on 2026-12-28 —
  do not recreate it.

## Steps

1. `git pull` (or clone) in `~/src/pdfs-to-epub`.
2. `./launch-gui.sh --check` → `conda_env` reads as available (not active), not
   missing (roadmap 24); any further missing item is optional (e.g. `epubcheck` on a
   checkout without it).
3. GUI: `./launch-gui.command` (or `./launch-gui.sh`).
4. Headless:

   ```bash
   PYTHONPATH="$PWD" ~/miniconda3/envs/pdfs-to-epub/bin/python3 -m pdfs_to_epub.cli <pdf> <output_dir>
   ```

5. `./setup.sh` on macOS: pandoc hint says `brew install pandoc`; next-step prints
   `./launch-gui.command`.

## Troubleshooting

- `GUI not launching` / `Environment check failed` → `./launch-gui.sh --check`;
  ensure the pdfs-to-epub env's python imports `yaml, pypdfium2, PySide6` (path via
  `conda info --base` + `envs/pdfs-to-epub/bin/python3`).
- `conda activate` fails with `Run 'conda init' before 'conda activate'` → the hook
  is in `~/.bash_profile` but your terminal reads `~/.bashrc`; move the hook block
  to `~/.bashrc` (see Shell activation trap above).
- `surya_ocr` not found → `conda info --base`, then check `envs/pdfs-to-epub/bin/surya_ocr`
  (or it's on PATH).
- First conversion `OCR failed (surya returned no result)` → cold surya load; retry once.
- `conda not found — surya_ocr may be unavailable` despite `conda` on PATH → a stale bare `~/.conda` (ToS/token dir) shadowed the real conda install in `conda.py`'s home scan. Fixed by `_home_bases()` ignoring home dirs with no `conda.sh`/`envs/`. If it still occurs, verify `conda info --base` and point `conda.py` at that base.
- EPUB failure / missing pandoc → `command -v pandoc`; `brew install pandoc`.
- epubcheck missing → optional; ignore.
- GUI tests fail with `fixture 'qtbot' not found` → `pip install pytest-qt` in the pdfs-to-epub env; run with `QT_QPA_PLATFORM=offscreen`.
- macOS system-path refusals misbehave → macOS resolves `/etc` → `/private/etc`; `pipeline._is_system()` now resolves system roots and inbound paths per call (`e3f2e26`, `9ac66bd`). Pull.
