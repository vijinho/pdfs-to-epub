# Surya OCR 2.5 — VRAM & GPU Usage Guidance

## Overview

This paper covers practical guidance for running Surya OCR 2.5 on shared-GPU desktop workstations and Apple Silicon machines, with a focus on VRAM budgeting, concurrency tuning, and coexistence with other AI/LLM services.

---

## 1. Understanding VRAM vs GPU Usage

Two numbers people watch — VRAM and GPU % — measure different things:

- **VRAM** is a static ceiling. Surya ships vLLM with `VLLM_GPU_MEMORY_UTILIZATION=0.85` by default, reserving 85% of the card as a KV-cache pool at startup regardless of actual need. The model's bf16 weights are only ~1.4–1.5 GB.
- **GPU % (compute)** spikes during the **prefill phase** (reading the full page image) where the GPU is pegged at 100% for a short burst, then idles during token-by-token decode.

Surya 2.5 writes ~1,514 output tokens per page vs ~3,917 for Surya 2, so its KV cache and activations stay smaller. Peak VRAM: **4.3 GB (Q8)** or **4.8 GB (bf16)** vs ~5.9 GB for Surya 2.

**Key takeaway:** Low average VRAM and spiky compute coexist. They are unrelated metrics.

---

## 2. Minimum Free VRAM for Optimal Running

| Precision | Peak VRAM | Recommended free headroom |
|-----------|-----------|--------------------------|
| Q8 | ~4.3 GB | 5–6 GB |
| bf16 | ~4.8 GB | 5–6 GB |

On a shared 24 GB card (e.g. RX 7900 XTX) running other LLM services:

```bash
# Override the default 0.85 reservation
--gpu-memory-utilization 0.25
```

This caps vLLM at ~6 GB, leaving ~18 GB for other workloads. On vLLM 0.34+ the extensible KV cache sizes itself from actually-free memory after warmup, so the flag can be omitted.

---

## 3. Does More VRAM = Faster?

**No, for single-request OCR.** A benchmark confirmed that at `gpu_memory_utilization` 0.6 vs 0.75, outputs are byte-identical and per-page latency is the same. Extra KV cache only matters for **concurrency** (how many pages run in parallel). The GPU compute (prefill + decode) is identical regardless of cache headroom.

**6 GB is plenty for single-page-at-a-time work.**

---

## 4. Concurrency Guidance by Machine

### 4.1 Desktop: RX 7900 XTX 24 GB (shared with LLMs)

```bash
# vLLM server
--max-num-seqs 8
--max-num-batched-tokens 8192
--gpu-memory-utilization 0.25

# Client
SURYA_INFERENCE_PARALLEL=8
```

If running GPU-heavy desktop tasks (video editing, 3D, gaming) concurrently:

```bash
--max-num-seqs 4
SURYA_INFERENCE_PARALLEL=4
```

Light desktop use (browsing, office work) barely touches the GPU and won't matter.

---

### 4.2 Mini PC: 16 GB RAM + RTX 5060 Ti 16 GB

```bash
# vLLM (Docker)
--gpu-memory-utilization 0.30
--max-num-seqs 6
--max-num-batched-tokens 8192
--max-model-len 24576

# Client
SURYA_INFERENCE_PARALLEL=6
```

Keep the Docker container lean; don't run heavy LLMs in parallel (only 16 GB system RAM total).

---

### 4.3 Mac Mini M6 16 GB (unified memory)

GPU can access ~66% of unified memory by default (`iogpu.wired_limit_mb`), so ~10.6 GB available.

```bash
# llama-server
--parallel 3
--ctx-size 24576
--threads 8

# Client
SURYA_INFERENCE_PARALLEL=3

# Optional: MLX 8-bit for slightly lower memory
SURYA_INFERENCE_BACKEND=mlx
SURYA_MLX_MODEL=kltng/surya-ocr-2.5-mlx-8bit
```

---

### 4.4 MacBook Air M1 16 GB (fanless)

~10.6 GB GPU-accessible. **Thermally constrained** — sustained load throttles after ~30–60 s.

```bash
# llama-server
--parallel 1
--ctx-size 24576
--threads 4

# Client
SURYA_INFERENCE_PARALLEL=1
IMAGE_DPI_HIGHRES=96
```

Single-page-at-a-time is the sweet spot. Insert a small delay between pages in batch runs.

---

### 4.5 MacBook Pro M1 Pro 32 GB

~21 GB GPU-accessible. Active cooling, most headroom.

```bash
# llama-server
--parallel 5
--ctx-size 24576
--threads 8

# Client
SURYA_INFERENCE_PARALLEL=5
```

Can bump to 8 parallel if the machine is idle otherwise.

---

## 5. Quick Reference Table

| Machine | Backend | GPU-accessible mem | Parallel | DPI | Notes |
|---------|---------|-------------------|----------|-----|-------|
| RX 7900 XTX 24 GB | vLLM (Docker) | 24 GB VRAM | 4–8 | 192 | Cap `--gpu-memory-utilization 0.25` |
| Mini PC (RTX 5060 Ti 16 GB) | vLLM (Docker) | 16 GB VRAM | 4–6 | 192 | `--gpu-memory-utilization 0.30` |
| Mac Mini M6 16 GB | llama.cpp / MLX | ~10.6 GB | 2–4 | 96–128 | Fits comfortably |
| MacBook Air M1 16 GB | llama.cpp (Metal) | ~10.6 GB | 1–2 | 96 | Fanless — thermal throttle risk |
| MacBook Pro M1 Pro 32 GB | llama.cpp (Metal) | ~21 GB | 4–6 | 192 | Closest to desktop experience |

**Auto-detection on Apple Silicon (roadmap 32):** the GPU name comes from
`system_profiler SPDisplaysDataType` (vendor `apple`, e.g. "Apple M1 Pro") and
**unified memory is reported as the VRAM approximation** — there is no discrete
VRAM on Apple Silicon; the GPU-addressable pool is shared with the CPU
(§1). Auto-detected tiers therefore size the GPU from that number (the VRAM
rows above apply: M1 Pro 32 GB → 8 parallel / 192 DPI; 16 GB Macs → 6
parallel / 192 DPI), and the `--info`/`--check` report labels the VRAM line
"(unified memory — approximation)". The core-count tiers (1 / 5 / 3) remain
as the probe-failure fallback. The table above is manual guidance compiled
before the probe existed — auto-detection supersedes it when no explicit
setting is given; set `SURYA_INFERENCE_PARALLEL` / DPI to pin a value.

---

## 6. General Rules

1. **Halve the parallel number** if running other GPU-accelerated apps concurrently.
2. **On Macs** there is no "free VRAM" concept — it's one unified pool and the OS will start swapping if exceeded.
3. **Drop DPI from 192 to 96** to cut per-page memory and GPU compute if you need to fit more other workloads.
4. **Start high, step down** if other GPU tasks stutter. You won't lose much total throughput — the bottleneck is GPU compute during prefill, not the number of pages queued.
5. **6 GB is the floor** for comfortable Surya 2.5 operation regardless of machine.

---

*Compiled December 2026. Based on Surya OCR 2.5 with vLLM (NVIDIA) and llama.cpp/MLX (Apple Silicon) backends.*   
