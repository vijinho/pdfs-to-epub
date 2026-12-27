# Conda env setup — `pdfs-to-epub`

This guide sets up a self-contained conda env called `pdfs-to-epub` with the
default OCR backend (`surya`) working in one environment. It exists so you
don't need a separate `.venv` and a separate `surya` conda env — one env holds it.

> The project launchers (`launch-gui.sh`, `pdfs-to-epub.sh`) prefer this env when it exists — it is resolved by scanning the usual conda bases and used for the default backend (surya included). The `.venv` / `surya`-env fallbacks remain as a last resort.

## 1. Create the env

```bash
conda create -y -n pdfs-to-epub python=3.12
```

## 2. ROCm torch (NOT default PyPI)

Default `pip install torch` gives a CUDA build that never reports `cuda.is_available()=True` on AMD. Install triton first, then torch/torchvision, both from the ROCm index matching your ROCm (7.0 here):

```bash
conda run -n pdfs-to-epub pip install triton-rocm --index-url https://download.pytorch.org/whl/rocm7.0
conda run -n pdfs-to-epub pip install torch torchvision --index-url https://download.pytorch.org/whl/rocm7.0
```

Verify (expect `True` and the GPU name):

```bash
conda run -n pdfs-to-epub python -c "import torch; print(torch.__version__, torch.cuda.is_available(), torch.cuda.get_device_name(0))"
```

Notes:

- `torch`/`torchvision` versions must match (torch 2.10.0+rocm7.0 ↔ torchvision 0.25.0+rocm7.0).
- If `--index-url .../rocm7.0` says "No matching distribution", your ROCm generation has no matching index — check `https://download.pytorch.org/whl/` for the right one, or downgrade/upgrade ROCm.
- Downloads are 4–5 GB; if pip stalls at ~4.4/4.8 GB with `OSError: [Errno 28] No space left on device`, your `TMPDIR` is on a small tmpfs (e.g. `/tmp`) — set `TMPDIR` to a directory on a big filesystem (e.g. `/home/<you>/tmp`) and retry.

## 3. Backend deps

```bash
conda run -n pdfs-to-epub pip install surya-ocr pypdfium2 PySide6 PyYAML
```

## 4. Verify availability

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

## 5. Run

```bash
conda activate pdfs-to-epub
pdfs-to-epub /path/to/pdfs
```

or explicitly:

```bash
conda run -n pdfs-to-epub python -m pdfs_to_epub.cli /path/to/pdfs
```

## Known limits / gotchas

- GPU must be free: real inference needs several GB VRAM. Another process holding most of the card → `HIP out of memory ... 0 bytes free`. Check `/opt/rocm/bin/amd-smi`. Availability checks pass but runs fail.
- Surya's `-9` SIGKILL (a llama-server context/slot issue) is a known separate problem — this env does not fix it.

## Launcher behavior

Both launchers check for `pdfs-to-epub/bin/python3` in the usual conda bases (`$HOME/miniconda3`, `anaconda3`, `miniforge3`, `mambaforge`, `.conda`) before falling back to the legacy `surya` conda env via `ensure-env.sh`. If the env exists it is used for every run, no config or activation needed.
