# Surya OCR 2.5 — VRAM & GPU Usage Guidance

## Overview

This paper covers practical guidance for running [Surya](https://github.com/datalab-to/surya) OCR 2.5 on shared-GPU desktop workstations and Apple Silicon machines, with a focus on VRAM budgeting, concurrency tuning, and coexistence with other AI/LLM services.

**Server resilience (roadmap 98).** The CLI guards the inference server: it probes `/health` once per OCR attempt that has a dispatch (a fully-checkpointed book needing zero OCR is never probed) and periodically during a book (`pdfs_to_epub/server_health.py` — stdlib only). mlx servers expose a token counter (`/metrics` JSON, `summary.generated_tokens_total`) whose freeze across the wedge window is detected as zero token progress; llama.cpp/vllm servers expose `tokens_predicted_total` only when started with `--metrics` (absent → the health probe alone is the guard). A dead/hung/wedged server defers the affected book with a clear report instead of failing it — the guard never kills the server; restart it per the fleet rules (the huge-book rule — docs/user/large-library-guide.md §7). A sentinel whose server has exited — a dead pid, or a docker-runtime container (the runtime never records a host pid) — reads as a cold start instead: the next run spawns a fresh server and overwrites the stale record.

---

## 1. Understanding VRAM vs GPU Usage

Two numbers people watch — VRAM and GPU % — measure different things:

- **VRAM** is a static ceiling. Surya ships [vLLM](https://github.com/vllm-project/vllm) with `VLLM_GPU_MEMORY_UTILIZATION=0.85` by default, reserving 85% of the card as a KV-cache pool at startup regardless of actual need. The model's bf16 weights are only ~1.4–1.5 GB.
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

**Resident-LLM VRAM budget ([llama.cpp](https://github.com/ggml-org/llama.cpp) / amd-engine).** When a local LLM server is
*already loaded* on the card — the common always-on-assistant case — it competes
with surya for the same VRAM, and OCR slows down. Budget rule for a 24 GB card:

- Surya 2.5 peaks at **4.3 GB (Q8) / 4.8 GB (bf16)** and wants **5–6 GB free**
  headroom (§2). Reserve **6–8 GB free** → the LLM's *weights + KV cache + fixed
  reserves* must stay **≤ 16–18 GB**.
- **Quantise the weights** to fit that budget (IQ3/Q3 for a large MoE; not
  fp16/bf16 weights on a 24 GB card).
- **KV cache grows linearly with `--ctx`** — halving the context roughly halves
  the KV cache. A 262k context at Q8 is several GB; drop to 64–128k unless a long
  context is actually needed.
- **Trim the fixed reserves** (`--prefix-cache-mb`, `--vision-reserve`) to what you
  use — these are reserved regardless of need.
- **Verify before converting:** `rocm-smi --showmeminfo vram` must show **≥ 6 GB
  free**; otherwise reduce ctx/reserves or the model, or accept slower contended
  OCR.

Worked example (the AMD host): a 35B MoE at IQ3_XXS with `--ctx 262144 --kv q8`
plus `--prefix-cache-mb 6144`, `--vision-reserve 2560` and `--preload` fills ~99%
of the 24 GB card (< 1 GB free), so OCR runs under contention
(docs/user/benchmarking.md §8). Dropping the context to 128k and the prefix cache to
~2 GB frees several GB and restores surya headroom. The same budget logic applies
to any shared-GPU desktop; the numbers scale with the card's total VRAM.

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

**Backend note (2026-12-28, measured):** the docker-vllm path currently fails on
this machine — `docker run` aborts with `failed to discover GPU vendor from CDI:
no known GPU vendor found` (the NVIDIA CDI/container-toolkit GPU discovery is
broken in this docker setup). Working alternative: `SURYA_INFERENCE_BACKEND=llamacpp`
(surya 0.24.1 spawns the llama.cpp server on CUDA — measured 3 pages of
SN10HR1B in 8.5 s, `libggml-cuda.so`, full conversion + EPUB green). Use the
llamacpp backend until the docker GPU discovery is fixed; re-test the vllm path
then.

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
| Mac Mini M6 16 GB | llama.cpp / [MLX](https://github.com/ml-explore/mlx) | ~10.6 GB | 2–4 | 96–128 | Fits comfortably |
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

### 5.1 Measured parallel curves — fleet sweep (2026-12-28)

Real-world validation of the auto-detection tiers above. Workload: one
`Manual_A-9050_30_En.pdf` (pages 1-8, `--force-ocr`) per parallel value per
machine, warm (inference servers stay alive between runs), fresh output folder,
no `settings.yml` (so auto-detection applies). Per-file seconds (lower is
better); default backend (llama.cpp) unless noted:

| Machine (auto tier) | p1 | p2 | p4 | p6 | p8 | Measured optimum |
|---|---|---|---|---|---|---|
| CUDA laptop — RTX 5060 Ti 16 GB (6) | 34.8 | 27.1 | 20.3 | **14.0** | 15.1 | **6 — matches tier** |
| AMD desktop — RX 7900 XTX 24 GB (8) | 77.0 | 71.4 | 57.8 | 93.1 | **41.0** | 8 (contention-noisy) |
| M1 Pro laptop — M1 Pro 32 GB (8) | 109.5 | 79.6 | **41.8** | 43.1 | 44.0 | 4 (tier 8 within ~5%) |
| Mac mini — M6 16 GB (6) | 93.6 | 83.8 | 65.1 | 54.1 | **41.5** | ≥ 8 (monotonic) |

Findings:

- **The CUDA laptop validates the VRAM-tier model** — the 16 GB tier (6) is the measured
  optimum, with an overshoot at 8. Clean, uncontended run; this is the reference.
- **The AMD host is contention-noisy** — the card is shared with an always-on local LLM
  (§4.1 resident-LLM budget; docs/user/benchmarking.md §8), so the parallel=6 spike
  (93.1 s) is LLM activity, not a hardware limit. The tier (8, VRAM-based) stands
  and the best point is p8; under contention ~6 is the more robust operating
  point. Do not read these as free-GPU numbers.
- **Apple Silicon tiers are a rough approximation** — measured optima: M1 Pro
  32 GB → 4 (tier 8 is within ~5% of optimal, a shallow penalty) and M6 16 GB →
  monotonic to ≥ 8 (no overshoot). The unified-memory tier model does not track
  the discrete-VRAM optimum one-to-one, but the deviations are shallow on this
  workload, so **no tier change is warranted** (accuracy outranks speed;
  single-machine, single-workload data).
- **MLX changes the Mac picture** — on the Mac mini the MLX backend is ~2.4–3× faster
  than llama.cpp at equal parallel and also monotonic (§7); the M1 Pro machine is at parity.
  Read the Mac tier guidance together with the MLX option.

Conclusion: the VRAM-tier auto-detection is validated on the clean discrete-GPU
machine (the CUDA laptop). The Mac tiers are retained as documented; the measured optima
above are recorded so future tuning has data.

---

## 6. General Rules

1. **Halve the parallel number** if running other GPU-accelerated apps concurrently.
2. **On Macs** there is no "free VRAM" concept — it's one unified pool and the OS will start swapping if exceeded.
3. **Drop DPI from 192 to 96** to cut per-page memory and GPU compute if you need to fit more other workloads.
4. **Start high, step down** if other GPU tasks stutter. You won't lose much total throughput — the bottleneck is GPU compute during prefill, not the number of pages queued.
5. **6 GB is the floor** for comfortable Surya 2.5 operation regardless of machine.
6. **Chunk size is not a resource knob.** The OCR checkpoint chunk size (`CHECKPOINT_CHUNK_PAGES` = 25, a hardcoded constant — no settings key, flag, or env var) does not cut peak memory: the server's memory is dominated by model weights plus the parallel-worker count, the client accumulates every page's results into a whole-book dict regardless of chunk size, and the 1-hour timeout floor dominates any chunk ≤ 240 pages. The real tuning knobs on a resource-limited machine are `ocr_backend`, `parallel`, `--jobs`, `--max-hours`, and model quantization. Chunking exists for durability/observability (mid-book checkpointing), and 25 is the right default — decision 2027-01-01.

---

## 7. MLX backend evaluation (Apple Silicon — 2026-12-28)

Roadmap 36 measured surya's experimental MLX backend (opt-in via
`SURYA_INFERENCE_BACKEND=mlx`) against the default llama.cpp/Metal stack on
both fleet Macs, same repo version (main @ 4f8cd68), `--force-ocr --pages 1-2
--benchmark`, warm re-runs (the inference servers stay alive between runs via
keep-alive, so the reported numbers exclude model-load time). The recorded
2026-12-28 baselines (v3.3.1, pre-tier-update) were the M1 Pro machine 37.8 s/file and
the Mac mini 41.5 s/file; the current-main llama.cpp re-measurements below supersede
them for comparison purposes.

**Setup measured:** surya-ocr 0.24.1 (fleet version), `mlx-vlm==0.7.10`,
`transformers 5.17.0` (the `<5.18` constraint — 5.18+ misparses Surya's
tokenizer), and the community 8-bit checkpoint `kltng/surya-ocr-2.5-mlx-8bit`
(793 MB, repaired conversion per its model card). Install set is fully
additive on both machines (no surya dependency conflicts).

**Throughput (warm, per-file seconds unless noted):**

| Machine | Files | llama.cpp | MLX 8-bit | MLX speedup |
|---------|-------|-----------|-----------|-------------|
| MacBook Pro M1 Pro 32 GB (M1 Pro laptop, 8-parallel / 192 DPI tier) | 1 (ONKYO) | 32.35 | 32.11 | **parity** (1.01×) |
| Mac Mini M6 16 GB (Mac mini, 6-parallel / 192 DPI tier) | 4 | 109.6 (wall) | 67.0 (wall) | **1.64×** (1.47–1.85× per file) |

Cold-start note: the first-ever MLX run on the M1 Pro machine took 44.34 s (the ~12 s
one-time model load included); on the Mac mini even the cold MLX run (83.0 wall)
beat the warm llama.cpp run (109.6).

**Fleet-sweep confirmation (2026-12-28, independent workload — A-9050 pages
1-8 `--force-ocr`, parallel axis; §5.1):** the same machine-class split
reproduces. **Mac mini (M6 16 GB): MLX ~2.4–3× faster** than llama.cpp at every
parallel and monotonic (p8 17.5 vs 41.5 s/file). **M1 Pro laptop (M1 Pro 32 GB): no
speedup** — parity at p2 (76.8 vs 79.6) and slower at p4–p8 (p4 54.6 vs 41.8),
so llama.cpp stays the faster default there. The recorded no-action decision
below stands.

**Cross-machine context (same fleet sweep — best per-file seconds at each
machine's optimum parallel):**

| Machine + backend | Best s/file |
|---|---|
| Mac mini M6 16 GB + **MLX** | **17.5** (p8) |
| CUDA laptop RTX 5060 Ti 16 GB + llama.cpp (clean) | 14.0 (p6) |
| AMD desktop RX 7900 XTX 24 GB + llama.cpp (contended) | 41.0 (p8) |
| Mac mini M6 16 GB + llama.cpp | 41.5 (p8) |
| M1 Pro laptop M1 Pro 32 GB + llama.cpp | 41.8 (p4) |
| M1 Pro laptop M1 Pro 32 GB + MLX | 49.4 (p8) |

- **M6 + MLX lands in the dedicated-GPU-PC league:** ~2.4× faster than either
  Mac on llama.cpp, and within ~25% of the clean CUDA laptop's RTX 5060 Ti (17.5 vs 14.0).
  The AMD desktop's RX 7900 XTX at 41.0 is under contention (§4.1 resident-LLM budget;
  docs/user/benchmarking.md §8) — uncontended it is comparable to the CUDA laptop's, so M6 +
  MLX is comparable to both GPU PCs, on half the memory (16 GB; the workload
  peaks at 4.3–4.8 GB, so the M1 Pro's extra 32 GB buys no OCR speed here).
- **On the same backend the chips are close:** M6 vs M1 Pro on llama.cpp are tied
  at their optima (41.5 vs 41.8) — the M6's edge is entirely the MLX path (2.4×
  on the M6, parity/slower on the M1 Pro).

**Quality:** MLX output tracks llama.cpp closely — sequence similarity 0.976
(ONKYO, M1 Pro machine, reproducible across runs), 0.974 (ONKYO, Mac mini), 0.996
(EcoFlow manual), with two harder files diverging in phrasing (0.64–0.67)
while still extracting every key identifier checked (model numbers A-9050,
SN10HR1B/HR1B present in both backends' output; similar output lengths).
Upstream data corroborates parity: the kltng model card's M4 test reports
2.7% median page error (MLX 8-bit) vs 2.6% (GGUF/llama.cpp).

**Decision (2026-12-28): no action — setup.sh does not provision MLX.**
Rationale: the win is machine-class-conditional (1.64× on the 16 GB Mac,
parity on 32 GB); the backend is explicitly experimental upstream; and
provisioning would only save the pip step — activation needs the env vars
below regardless, which are documented here. Adding ~39 packages to every Mac
setup for an opt-in accelerator conflicts with the project's minimal-dependency
rule. Revisit triggers: upstream stabilises the backend, an official 4-bit MLX
checkpoint appears, or the maintainer opts in.

**Opt-in recipe** (the fleet Macs already carry the packages from this
evaluation — inert unless the env vars are set):

```bash
# one-time (fleet Macs already done)
python -m pip install mlx-vlm==0.7.10 "transformers<5.18"

# per-run opt-in — a dedicated HF cache is required: mlx_vlm.server lists
# every model in its cache and may serve the wrong one regardless of
# SURYA_MLX_MODEL (the kltng card's warning); keep ~/.cache/hf-mlx alone.
export SURYA_INFERENCE_BACKEND=mlx
export SURYA_MLX_MODEL=kltng/surya-ocr-2.5-mlx-8bit
export HF_HUB_CACHE="$HOME/.cache/hf-mlx"   # downloads the checkpoint on first use
```

The repo passes the whole environment through to `surya_ocr` (no code change
needed); `env_nvidia_backend_fallback` respects an explicit
`SURYA_INFERENCE_BACKEND`, so the opt-in survives the launcher shims.

**MLX text-LM backend — quality-gated LM post-correction (roadmap 48,
`--lm-correct`):** a sibling MLX stack on the same machines — the optional
correction backend (`lm_correction.py`; the mechanism is canonical in
design.md §LM post-correction, the flag in README). Install is additive in
the pdfs-to-epub env (measured on the Mac mini 2026-12-29 — `mlx-lm 0.32.2`,
pulls `protobuf`):

```bash
python -m pip install mlx-lm
# default model: mlx-community/Qwen3-4B-Instruct-2507-8bit (Apache-2.0),
# downloaded on first use into the HF cache; override per host:
export PDFS_EPUB_LM_MODEL="mlx-community/Qwen3-4B-Instruct-2507-8bit"
```

**Remote correction backend (roadmap 67):** the correction pass needs no
local MLX model — set `PDFS_EPUB_LM_BASE_URL` to an OpenAI-compatible
endpoint (llama.cpp, vLLM, an Ollama OpenAI shim) and correction runs against
that host instead, so any compute machine can use any LLM host
(`PDFS_EPUB_LM_MODEL` selects the remote model name, `PDFS_EPUB_LM_API_KEY`
adds the Bearer auth header). The remote backend takes precedence when the
env is set; otherwise the MLX adapter above is used, and with neither the
pass warns and skips. The retry budget and the fidelity gates are unchanged
across both backends.

**Memory coexistence (16 GB machines, measured on the Mac mini 2026-12-29):** the
surya MLX OCR server and ONE Qwen3 4B 8-bit LM coexist without trouble (the
correction pass ran concurrently with the live OCR run); a second 4B copy
OOMs (Metal command-buffer out-of-memory) — never load two correction models
at once, and run the correction pass as its own process beside the CLI
(GPU-sharing is intended). The Qwen3 checkpoint lands in the same HF cache;
the surya server keeps serving its explicit `--model`, so the extra cache
entry is inert for it. With no `mlx-lm` installed the pass warns and skips —
the queue stays untouched, never a failure.

**Measured pass timing (Mac mini, 2026-12-29 validation):** a 189 KB book
(~47 chunks) took ~28 min under GPU contention with the live OCR run —
~36 s/chunk. The production queue (~13 flagged books, ~20 MB of Markdown ≈
~5,000 chunks) projects to roughly two days at the same contended pace
(a 1–3-day band); the live log's per-chunk progress lines (roadmap 59 —
chunk n/m, elapsed, rolling rate, ETA) are the honest unit before quoting
an estimate, and contention from a concurrent OCR run is the dominant
variable.

---

*Compiled December 2026. Based on Surya OCR 2.5 with vLLM (NVIDIA) and llama.cpp/MLX (Apple Silicon) backends.*   
