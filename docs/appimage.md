# AppImage distribution — exploration findings (roadmap 22)

[toc]

Exploration-only item: the deliverable is this findings document, not an
implementation commitment. Measured on ryzen (2026-12-28) against the live
fleet; tooling state checked the same day.

## The question

Ship a self-contained AppImage so the project runs without a repo checkout
or conda setup. GUI-first target (the Dockerfile precedent: CLI in a
container, GUI on the host — an AppImage would cover the GUI surface; the
unified `--gui` launcher gives the bundle a stable entry point). Five open
questions, answered below with data; a recommendation closes the item.

## Measured facts

| Fact | Value | Source |
|------|-------|--------|
| Reference conda env total | 1.1 GB | `du -sh ~/miniconda3/envs/pdfs-to-epub` |
| PySide6 (largest component) | 673 MB | same |
| surya-ocr Python package | 724 KB (thin wrapper) | site-packages |
| torch in reference env | **absent** (surya 0.24.1 runs without it) | `pip list` |
| Model weights (HF cache) | 13 GB — runtime downloads, never bundled | `~/.cache/huggingface` |
| Dockerfile precedent | host GPU passthrough; pip surya-ocr + torch; CLI-only container, GUI stays on host | Dockerfile header |
| Settings path | already `$HOME`-anchored (`~/.config/pdfs-to-epub/settings.yml` wins; repo file is a dev fallback) | `settings._default_settings_file` |
| Launchers | SCRIPT_DIR-relative (cwd-independence pinned by `test_setup_scripts_isolated.py`) | tests |
| Tooling state | appimage-builder v1.1.0 (2026-07-10), healthy-but-coasting, **seeking a maintainer** (issue #381); linuxdeploy = smaller-bundle route with Qt plugin support | GitHub, 2026-12-28 |

## Answers

### 1. Bundle the surya + GPU stack vs resolve it from the host

**Resolve from the host.** The bundle-size assumption ("torch/surya is
large") no longer holds: the reference env has no torch at all, and surya's
Python surface is 724 KB — the heavy parts are the model weights (13 GB HF
cache, runtime downloads either way) and the llama.cpp backend binaries.
Bundling the GPU stack would freeze driver/ABI choices into the image, the
exact collision the 2026-07 KDAB case study hit (bundle the UI toolkit,
leave libGL*/libEGL*/libgbm/libdrm to the host). The Dockerfile already
chose host GPU passthrough; the AppImage should follow it: ship GUI + CLI +
Python + PySide6, resolve the OCR stack from the host (conda env when
present; `ensure-env.sh`/`setup.sh` logic already reports what is missing —
inside a bundle it becomes a guided first-run step, never a silent failure).

### 2. GUI-only vs CLI-in-bundle

**GUI-first, CLI in the same bundle.** Once the Python payload is bundled,
the CLI is one extra desktop entry + executable entry — near-zero marginal
cost — and it matches the unified `--gui` entry-point design (one bundle,
two surfaces). The Docker container stays the headless/CI surface; the
AppImage does not replace it.

### 3. Packaging tooling: linuxdeploy vs appimage-builder

**linuxdeploy (+ linuxdeployqt for the PySide6 plugins).** appimage-builder
is functional but coasting (v1.1.0 July 2026, maintainer search open since
July 2025) and bundles "almost everything including glibc" (+30 MB floor,
frozen libssl class). linuxdeploy is the smaller-bundle route, handles Qt6
plugin deployment, and the known PySide6 recipe requirements are already
documented (xcb deps; `LD_LIBRARY_PATH` for shiboken6/PySide6/Qt lib;
glibc ≥ 2.28). Build baseline: **Ubuntu 22.04** (glibc 2.35 floor) with a
static `appimagetool` runtime (no host `libfuse2` dependency — the mounting
failure mode on modern distros).

### 4. Size budget

PySide6 673 MB uncompressed → ~250–350 MB compressed in the squashfs, plus
the Python runtime (~50 MB) and the small core deps (pypdfium2, PyYAML).
**Budget: ≤ 500 MB** for GUI + CLI bundled with the OCR stack host-resolved.
Over budget ⇒ the bundle is wrong, not the budget (next lever: drop the CLI
entry, which saves almost nothing — the payload dominates).

### 5. Read-only-mount behaviour

Largely pre-solved: settings already prefer `~/.config/pdfs-to-epub/`; the
conda env, HF cache, and outputs all live outside `$APPDIR`; launchers are
SCRIPT_DIR-relative (the mount itself is SCRIPT_DIR — cwd-independence is
pinned by tests). Remaining work for a build: verify nothing writes inside
`$APPDIR` (the benchmark-history resolver falls back to cwd — acceptable,
but the fallback chain must be pinned under the bundle layout), and the
`ensure-env` guided path needs an AppImage-aware message (no "run setup.sh
in the repo" inside a bundle).

## Recommendation

**Feasible — build it, scoped as:** GUI + CLI bundle (PySide6 + Python +
core deps), OCR stack host-resolved with a guided first-run step,
linuxdeploy + linuxdeployqt on an Ubuntu 22.04 baseline with a static
appimagetool runtime, ≤ 500 MB budget, `$APPDIR` write-free (settings/env/
cache/outputs already outside). The implementation is no longer the
exploration: it touches settings/paths anchoring verification, the launcher
guidance, a new packaging pipeline, and fleet verification — a re-estimate
of **5–6/10** applies if the maintainer chooses to build. If the maintainer
chooses not to build, this document is the complete record and the item
closes.