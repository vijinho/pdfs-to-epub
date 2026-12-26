# AMD GPU / ROCm setup (for novice users)

This guide walks through wiring the `unlimited_ocr` backend onto an AMD GPU
(RX 7000/7900 series, ROCm) on a Linux box. It covers everything that took
real trial and error on an RX 7900 XTX: ROCm system setup, a venv-only torch,
the model weights, and the gotchas that actually bite.

> This is the **venv-based** unlimited_ocr path (the launchers' fallback). For all three backends in one `pdfs-to-epub` conda env, see [conda-env-setup.md](conda-env-setup.md).

## 1. Prerequisites

- An AMD GPU with a Linux kernel driver that supports it (RX 6700 XT / 7700 XT /
  7900 XTX are the reference sweet spot, ≥8 GB VRAM).
- ROCm installed system-wide (`/opt/rocm`). Check:

  ```bash
  /opt/rocm/bin/amd-smi
  ```

  You should see one device row with `GPU 0`, a VRAM figure (e.g.
  `23918/24560 MB`), and its BDF. If this fails, install the ROCm repo for your
  distro first — nothing else in this guide works without it.
- `python3` (the project venv is created with 3.12+). No conda env is needed
  for the `unlimited_ocr` backend — it uses the project `.venv`.

## 2. Create the venv

```bash
python3 -m venv .venv
.venv/bin/pip install --upgrade pip
```

## 3. Install ROCm torch (NOT the default PyPI wheel)

The default `pip install torch` gives you a CUDA build — it will import, but
`torch.cuda.is_available()` returns `False` and the OCR backend reports
unavailable. Install the ROCm build instead, matching the major version of the
ROCm installed on your box (7.0 for ROCm 7.x):

```bash
# triton-rocm is a torch dependency; the rocm index hosts it. Install it first.
.venv/bin/pip install triton-rocm --index-url https://download.pytorch.org/whl/rocm7.0

.venv/bin/pip install torch torchvision --index-url https://download.pytorch.org/whl/rocm7.0
```

Notes from the trial-and-error run:

- `torch` and `torchvision` versions must match (e.g. torch 2.10.0+rocm7.0 ↔
  torchvision 0.25.0+rocm7.0). pip does not always catch this — verify after
  install, not at import time.
- The ROCm index only ships wheels for specific torch/ROCm combos. If
  `--index-url .../rocm7.0` says "No matching distribution found", your ROCm
  generation doesn't have a matching index — check
  `https://download.pytorch.org/whl/` for the real index name, or downgrade/
  upgrade the ROCm install to one that has wheels.
- `--dry-run`/`pip index versions torch --index-url <index>` is the fast way to
  check what's available before downloading 4-5 GB.

## 4. Verify torch sees the GPU

```bash
.venv/bin/python -c "import torch; print(torch.__version__, torch.version.hip, torch.cuda.is_available(), torch.cuda.get_device_name(0))"
```

Expected: something like `2.10.0+rocm7.0 7.0.51831 True AMD Radeon RX 7900 XTX`.
A warning line such as `/opt/amdgpu/share/libdrm/amdgpu.ids: No such file or
directory` is benign — ignore it.

If `is_available()` is `False`, stop here — no amount of later installs will
fix it. Recheck the ROCm install (`amd-smi`) and the wheel/index pairing from
step 3.

## 5. Install the OCR backend deps

```bash
.venv/bin/pip install "transformers==4.52.1" "tokenizers==0.21.4" "huggingface-hub==0.36.0" \
  addict==2.4.0 einops==0.8.2 easydict==1.13 matplotlib
```

- `transformers` is pinned to the version the Unlimited-OCR README was tested
  with (`==4.52.1`); newer versions may break the `trust_remote_code` custom
  modeling file.
- `matplotlib` is easy to miss: the model's remote code imports it (a missing
  matplotlib surfaces as "Failed to load ... This modeling file requires the
  following packages that were not found: matplotlib" — the model loads, then
  refuses). It is NOT in `requirements.in` by design; install it explicitly.
- `addict`/`einops`/`easydict` are imported by the remote code.
- The model weights (~6 GB, `baidu/Unlimited-OCR` or `baidu/Unlimited-OCR-2`)
  download from Hugging Face on first `run()`. If the `hf-xet` backend stalls
  the download (progress sticks at a few hundred MB and the process sleeps
  with tiny RSS), retry with plain HTTP:

  ```bash
  HF_HUB_DISABLE_XET=1 .venv/bin/python -m ...
  ```

## 6. Enable the backend

Settings file (`settings.yml`), or `--ocr-backend unlimited_ocr`:

```yaml
ocr_backend: unlimited_ocr
```

To target Unlimited-OCR 2 instead of the default (v1), point the backend at it:

```bash
export UNLIMITED_OCR_MODEL=baidu/Unlimited-OCR-2
```

## 7. Verify the backend

```bash
.venv/bin/python -c "from pdfs_to_epub.ocr import get_backend; print(get_backend('unlimited_ocr').is_available())"
```

Expected: `True`. Then the real smoke test (needs the GPU to be free — see
§8):

```bash
.venv/bin/python -c "
from pathlib import Path
from pdfs_to_epub.ocr import get_backend
b = get_backend('unlimited_ocr')
md = b.run(Path('samples/<one-page-or-small>.pdf'), Path('/tmp/unl_smoke'),
           parallel=1, dpi=150, page_range=[1])
print('result:', md)
"
```

A handful of pages in one request is the right first test — do NOT start with
a full book. A single page exercises the whole path (render → load → infer →
markdown write) in under a minute once the model is cached.

## 8. Known gotchas (all hit during setup)

| Symptom | Cause | Fix |
|---|---|---|
| `HIP out of memory ... 0 bytes free ... N GiB allocated by PyTorch` | Another process holds most of the GPU (check with `/opt/rocm/bin/amd-smi`) | Stop the GPU-hog (e.g. a local model server), or close the harness/agent that holds the GPU. The OCR needs ~6+ GB free; a 24 GB card with a 20 GB resident engine leaves ~2.5 GB — not enough. |
| Process sleeps with tiny RSS, model download stalls, `.incomplete` file grows slowly | `hf-xet` downloader stalled | Retry with `HF_HUB_DISABLE_XET=1` (plain HTTP). |
| `Failed to load ... matplotlib` | Model remote code needs matplotlib | `pip install matplotlib` (see §5). |
| `is_available()` is `False` | Default PyPI torch (CUDA) in the venv | ROCm torch from §3 — default PyPI torch never reports `is_available()` True on an AMD box. |
| `triton-rocm` not found by torch | Installing torch from the local wheel with default PyPI as the index | Install `triton-rocm` from the ROCm index first, then torch with `--index-url .../rocmX.Y`. |
| Model weights not cached after copy | `HF_HUB_DISABLE_XET=1` needed | The xet stall is intermittent; plain HTTP resumes from the `.incomplete` file. |
