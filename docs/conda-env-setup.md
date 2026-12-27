# Conda env setup — `pdfs-to-epub`

This guide sets up a self-contained conda env called `pdfs-to-epub` with the
default OCR backend (`surya`) working in one environment. It exists so you
don't need a separate `.venv` and a separate `surya` conda env — one env holds it.

> The project launchers (`launch-gui.sh`, `pdfs-to-epub.sh`) prefer this env when it exists — it is resolved by scanning the usual conda bases and used for the default backend (surya included). The `.venv` / `surya`-env fallbacks remain as a last resort.

## macOS

On macOS the `surya` env is the working env (`~/miniconda3/envs/surya`, python 3.12, PySide6 GUI) — the `pdfs-to-epub` env does not exist and the `.venv` is broken (dangling symlink). The launchers fall back to `surya` automatically. macOS-specific layout, traps and verification: [setup-macos.md](setup-macos.md).

## 1. Create the env

```bash
conda create -y -n pdfs-to-epub python=3.12
```

## 2. Backend deps

```bash
conda run -n pdfs-to-epub pip install surya-ocr pypdfium2 PySide6 PyYAML
```

## 3. Verify availability

```bash
conda run -n pdfs-to-epub python -c "
import sys; sys.path.insert(0, '.')
from pdfs_to_epub.ocr import get_backend
print('surya', get_backend('surya').is_available())
"
```

Expect `True`. Also check the surya CLI resolves:

```bash
conda run -n pdfs-to-epub surya_ocr --help >/dev/null && echo surya_ocr ok
```

(`surya_ocr` is the CLI from `surya-ocr`; its import name is `surya`, not `surya_ocr`.)

## 4a. Shell activation (interactive shells)

`conda init` writes the activation hook to `~/.bash_profile`, but interactive
terminals read `~/.bashrc` — a fresh `conda init` leaves `conda activate` broken in
interactive shells. Keep the hook block in `~/.bashrc` (`.bash_profile` may source
`.bashrc`). Verified on macOS (brew-cask miniconda): interactive bash activates `surya`.

## 4. Run

```bash
conda activate pdfs-to-epub
pdfs-to-epub /path/to/pdfs
```

or explicitly:

```bash
conda run -n pdfs-to-epub python -m pdfs_to_epub.cli /path/to/pdfs
```

## Known limits / gotchas

- GPU must be free: real inference needs several GB VRAM of llama.cpp (ROCm build); torch is not installed in this env — surya runs through llama-server, not via torch. Another process holding most of the card → `HIP out of memory ... 0 bytes free`. Check `/opt/rocm/bin/amd-smi`. Availability checks pass but runs fail.
- Surya's `-9` SIGKILL (a llama-server context/slot issue) is a known separate problem — this env does not fix it.

## Launcher behavior

Both launchers check for `pdfs-to-epub/bin/python3` in the usual conda bases (`$HOME/miniconda3`, `anaconda3`, `miniforge3`, `mambaforge`, `.conda`) before falling back to the legacy `surya` conda env via `ensure-env.sh`. If the env exists it is used for every run, no config or activation needed.
