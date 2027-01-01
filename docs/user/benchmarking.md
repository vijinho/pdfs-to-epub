# Benchmarking

[toc]

How to time the default backend (`[surya](https://github.com/datalab-to/surya)`) on the command line: same input, same bounded work, same output discipline. The CLI records timing itself — every run carries per-file durations (`--json` → `per_pdf[].seconds`, plus a human-readable per-file list), `--benchmark` appends history rows (one per completed file plus one for the whole run), and `--bench-report` trends the history. `bench.py` is the deliberate N-iteration harness reusing the same row schema. A fair run = same sample + same page range + fresh output folder + `--window off`.

What the comparison is for: which settings/workloads are worth using for a given sample (quality vs speed vs hardware). It is not a regression harness — treat numbers as a sanity check, not a benchmark suite.

**A/B and sweep runs are manual tests — never automated in CI.** The automated suite (the hermetic pytest run and its CI jobs) proves the code works; a benchmark measures the machine, and only a human invokes one. A long A/B run — the roadmap-119 `--jobs` spike (three full multi-book conversions, ~50 min of wall time on a contended GPU machine) — is executed by hand when a decision needs fresh evidence, and its rows land in `benchmarks/history.jsonl` via `--benchmark`. No CI job waits on a benchmark; future bench modes (roadmap 141's jobs sweep) inherit the same manual-trigger rule.

## 1. Check what's available

```bash
./pdfs-to-epub.sh --list-backends
```

`surya` should report `available`. If not, fix the env first — a benchmark of an unavailable backend measures the availability check, not OCR. The launcher prefers the `pdfs-to-epub` [conda](https://docs.conda.io) env (`docs/user/conda-env-setup.md`) over the `.venv` — always invoke the launcher, not the console script directly.

## 2. Pick a bound workload

Full-PDF runs are slow and vary with model warmup. Bound the work to a fixed page range so the workload is capped:

```bash
./pdfs-to-epub.sh sample.pdf /tmp/bench/surya --pages 1-3 --json
```

- `--pages 1-3` (1-indexed, inclusive; also `1-3,7`) caps each run at a few OCR pages.
- Use a small sample (`samples/` PDFs are ~1–2.5 MB) and a fresh output folder (`/tmp/bench/surya`) — the CLI treats a PDF as tracked once it is done, so reusing an output folder would measure cache skips, not OCR.
- Keep the sample identical across runs — same PDF, same pages, same settings.

## 3. Record the run — per-file timing + `--benchmark`

Per-file timing ships with every run — no `time` wrapper needed:

```bash
./pdfs-to-epub.sh samples/ONKYO_A-9030_datasheet_EN.pdf /tmp/bench/surya \
  --pages 1-2 --window off --benchmark
```

- The human summary prints a duration on each `[CONVERT]`/`[WARN]` line and a **Per-file durations:** block at the end (only files this run processed — resume-skips and dry-runs carry no timing). `--json` carries the same as `per_pdf[].seconds`, alongside the existing `summary.wall_seconds`.
- `--benchmark` appends benchmark history rows and logs the chosen location to stderr (so a `--json` stdout stays clean): **one per-file row as each file completes** (roadmap 63 — `scope: "file"`, the file's duration, a best-effort page count, no power section; the OCR worker writes the row at completion — roadmap 69 — so per-file timing survives an abnormal termination, power cut/SIGKILL/OOM, not just a clean exit) **and one for the whole run at the end** (`scope: "run"`, unchanged shape). Multi-day runs therefore carry per-file timing from the first book onward, and any termination loses only the in-flight file. Pass an explicit PATH to choose the file: `--benchmark /tmp/bench/history.jsonl`; an explicit directory gets `history.jsonl` appended.
- Path resolution without an explicit PATH: the repo-root `benchmarks/history.jsonl` when running from a checkout (pyproject-adjacency detection), otherwise `<output_dir>/history.jsonl`.
- **Run id (roadmap 126):** every CLI invocation gets one run id stamped onto each row it writes (the `run_id` key), and the run is delimited in the log with `[RUN-START] <id>` at the start and `[RUN-END] <id> converted X/Y failed Z` at the end (interrupted runs get no delimiter and no rows — same policy). The history accumulates across runs/restarts while `.progress.json` carries only the current resume state, so filter rows by the run id to scope "this run" instead of "ever": `jq -c 'select(.run_id == "<id>")' history.jsonl` (the id is in the `[RUN-START]`/`[RUN-END]` log lines). Rows predating the key read `run_id: null` — no backfill. The GUI stamps one id per GUI run (with the `benchmark` setting on); `bench.py` stamps one per harness invocation (its `iteration` field still distinguishes iterations).
- Dry runs are never recorded (nothing measured); interrupted runs are not recorded either.
- Run it 2–3 times and take the best (first run includes model download/load; later runs are steady state).

The shell `time` wrapper still works for one-off wall-clock checks:

```bash
time ./pdfs-to-epub.sh samples/ONKYO_A-9030_datasheet_EN.pdf /tmp/bench/surya --pages 1-2 --json
```

## 4. Trend the history — `--bench-report`

```bash
./pdfs-to-epub.sh --bench-report                          # auto-resolved location
./pdfs-to-epub.sh --bench-report /tmp/bench/history.jsonl # explicit file
```

Pure formatting over the JSONL (no re-running, no file writes): per machine — the latest run's identity and outcome (backend, source, pages, wall time, converted/failed), the wall-time mean/min/max across that machine's run rows, the mean s/page throughput over rows with a known page count, and — over rows that measured power (item 43) — the mean energy in Wh and pages/kWh. Per-file rows (roadmap 63, `scope: "file"`) aggregate separately: a count, the mean s/page over rows with a known page count, and the total recorded duration — they never enter the run-row statistics. Rows predating the scope key read as run rows. Exit 2 when no history file exists at the resolved location; an empty history prints a message and exits 0.

**Row schema** (written by both `--benchmark` and `bench.py` — one shape, `pdfs_to_epub/benchlog.py`):

| Field | Meaning |
|-------|---------|
| `ts` | UTC timestamp (second precision) |
| `machine` | hostname — the report groups on this |
| `version` | package version at run time |
| `backend` | OCR backend name used |
| `source` / `output` | source tree and output dir |
| `pages` | requested page spec (`all` or the raw range string) |
| `page_count` | best-effort total targeted pages (None when [pypdfium2](https://pypdfium2.readthedocs.io) is unavailable) |
| `pdfs` | number of PDFs in the source tree |
| `durations` | per-file wall-clock seconds keyed by relative PDF path |
| `wall_seconds` | whole-run wall time |
| `total`/`converted`/`skipped`/`failed` | run counts |
| `failures` | `[{pdf, error}]` from the run |
| `hw` | hardware fingerprint via `hardware.py` (os, cores, cpu, ram_mb, vram_mb, gpu, gpu_vendor, npu, [mlx](https://github.com/ml-explore/mlx) — the last two report-only accelerator state; docs/dev/design.md §Hardware auto-detection) |
| `iteration` | 1-based iteration number — `bench.py` only; None for single CLI runs |
| `power` | item 43 — CPU+GPU package-power measurements and derived energy: `{cpu_w, gpu_w, total_w, seconds, source, energy_wh, pages_per_kwh}`; None when the run measured no power (unmeasured or no readable probe). `seconds` is the net measurement window (window sleeps subtracted); `pages_per_kwh` only when `page_count` is known. §13 covers the methodology. |
| `scope` | roadmap 63 — `"run"` (one row per run — the run-end row and every `bench.py` iteration) or `"file"` (one incremental row per completed file: `pdfs`/`total` = 1, the file's duration, no power). Rows predating the key read as `"run"`. |
| `run_id` | roadmap 126 — one id per CLI invocation (uuid hex), stamped onto every row that invocation writes; filter by it to scope "this run" (§3; the id also rides in the log's `[RUN-START]`/`[RUN-END]` delimiters). `null` when the caller doesn't stamp one — rows predating the key (no backfill). The GUI stamps one per GUI run; `bench.py` one per harness invocation. |
| `jobs` | roadmap 137 — the run's cross-PDF thread-pool bound: the resolved `--jobs` flag / `jobs` settings key the run used (roadmap 118). Stamped on the run-end row by the CLI and the GUI worker; `null` when the caller doesn't stamp one (the `bench.py` harness doesn't use the jobs pool) — rows predating the key (no backfill). Distinguishes jobs variants inside the history (the roadmap-119 spike recorded them by hand; the roadmap-141 sweep keys off this). |

## 5. Repeat runs — `bench.py`

`bench.py` is the deliberate N-iteration harness: it runs the pipeline N times over a fixture tree (wiping the output between iterations unless `--no-repeat-clean`) and appends one row per iteration with the same schema plus the `iteration` field:

```bash
python3 bench.py --source samples --runs 3 --output /tmp/bench-out
```

Rows land in the repo-root `benchmarks/history.jsonl` (same file `--benchmark` auto-resolves to in a checkout). Use it when you want repeated runs of the identical workload; use `--benchmark` for opportunistic collection alongside real conversions.

**Jobs sweep — `--jobs-sweep` (roadmap 141):** sweeps the cross-PDF jobs bound over a fixed source (e.g. `1,2,4`) — one CLI pass per variant with an isolated settings file (the `jobs` key only — no leftover values, the roadmap-119 spike lesson) and a per-variant output dir (`<output>/jobs-<N>`), the CLI seam writing the bench rows: each variant's run-end row carries that variant's `jobs` value (roadmap 137) and run id (roadmap 126), so variants are filterable inside the shared history:

```bash
python3 bench.py --source samples --jobs-sweep 1,2,4 --output /tmp/bench-out
```

Manual/opt-in trigger — never automated in CI (A/B bench runs are manual tests; the rule at the top of this file governs). A failing variant is reported and the sweep continues (non-zero exit if any variant failed). `--jobs-sweep` replaces `--runs` — pass one or the other. Re-measurement after the roadmap-119 spike (~6 h, contention-dominated) is cheap once the contention clears.

## 6. Compare

| Metric | Where | Watch out |
|--------|-------|-----------|
| Wall time | `summary.wall_seconds` (`--json`), the run's own timing, or `time` around the invocation | First run includes model download/load — discard it. |
| Per-file time | `per_pdf[].seconds` (`--json`), the human summary's Per-file durations block | Converted/failed only — resume-skips carry no timing. |
| Converted / skipped / failed | `--json` → `converted`, `skipped`, `failed` | A PDF that OCR's but fails EPUB still reports `converted`; check `epub_failures` + `failures[]` for the real outcome. |
| Per-file state | `--json` → `per_pdf[].status` | `failed` entries carry `{pdf, error}` in `failures[]` — read the error before judging a slow result. |
| Trends | `--bench-report` | Groups by hostname — runs from different machines never mix. |

## 7. Fair-comparison checklist

- [ ] `surya` available (`--list-backends`).
- [ ] Same sample PDF and same `--pages`.
- [ ] Fresh output folder — no `.progress.json` reuse.
- [ ] `--window off` (or settings window disabled) so a window pause doesn't inflate the time.
- [ ] First run (model download / warmup) discarded; steady-state runs averaged. A machine rejoining after a power-cycle or long offline period gets a throwaway warm-up pass first — the cold first run carries the model-load / filesystem-cache penalty (the M1 machine, 2026-12-28: 145.9 s cold vs 119.4 s warm, ~26 s; the warm figure is the recorded one).
- [ ] GPU free (`/opt/rocm/bin/amd-smi`); in-session GPU contention fails with `HIP out of memory`.
- [ ] Settings identical — same settings.yml, same `--lang`, same dpi.

## 8. Known quirks to not misread

- `surya` runs as a `surya_ocr` subprocess — on some boxes it has been seen to exit `-9` (SIGKILL); a failed run measured as "fast" is not a win.
- EPUB construction time is included in every run — it is constant per file type, but absolute numbers are not comparable across different sample PDFs.
- The GUI benchmarks via the `benchmark` settings key (checkbox in the Settings dialog, default off): a completed GUI run appends one history row to the same `benchmarks/history.jsonl` the CLI writes — trend reports (`--bench-report`) cover both front ends. Cancelled GUI runs append no row (mirroring the CLI's interrupt behaviour); a benchmark failure never breaks the run.
- `--benchmark` timing covers the whole per-PDF orchestration (OCR + metadata); EPUB jobs run in the background and are only reflected in wall time and `epub_failures`.
- **The AMD host's GPU is shared with an always-on local LLM.** A preloaded Qwen4-35B server (`systemd-inhibit`) plus a surya keep-alive `llama-server` occupy the RX 7900 XTX; VRAM sits ~99% allocated and the GPU ~93% busy in normal operation. Numbers recorded on the AMD host are therefore **under contention** — representative of its real shared-GPU usage, not free-GPU throughput. For a free-GPU reference use the CUDA laptop / M1 Pro machine / Mac mini (clean). Shared-GPU concurrency guidance: docs/user/surya.md §4.1.

## 9. Example full run

```bash
out=/tmp/bench/surya
rm -rf "$out"
./pdfs-to-epub.sh samples/ONKYO_A-9030_datasheet_EN.pdf \
  "$out" --pages 1-2 --window off --benchmark --json
```

Then read the `--json` line: `per_pdf[].seconds`, `converted`, `failed`, `failures[]`. The history row appended to `benchmarks/history.jsonl` carries the same data plus the hardware fingerprint; summarise with `--bench-report`.

## 10. Test run — 4-PDF samples set, all pages (all machines, 2026-12-28)

```bash
rm -rf /tmp/bench-sn10
time ./pdfs-to-epub.sh "samples/SN10HR1B Datasheet_EN.pdf" /tmp/bench-sn10 --pages 1-3 --window off --json
```

> The pages 1-3 single-sample figures for this command (AMD host 11.7 s, CUDA laptop 12.8 s, M1 machine 93.1 s, M1 Pro machine 19.7 s, Mac mini 27.8 s) live in CHANGELOG v3.1.0 §8; the table below is the 4-PDF all-pages run.

| Machine | Sample | Pages | Converted | Failed | EPUB failures | Wall time | Backend | GPU | Backend lib |
|---|---|---|---|---|---|---|---|---|---|
| AMD desktop | 4 PDF(s) in samples | all | 4 | 0 | 0 | 105.6 s | surya | AMD Radeon RX 7900 XTX | /usr/lib/ggml/libggml-hip.so |
| CUDA laptop | 4 PDF(s) in samples | all | 4 | 0 | 0 | 120.9 s | surya | NVIDIA GeForce RTX 5060 Ti | /usr/lib/ggml/libggml-cuda.so |
| M1 Pro laptop | 4 PDF(s) in samples | all | 4 | 0 | 0 | 256.8 s | surya | unknown | /opt/homebrew/Cellar/ggml/1.3.0/libexec/libggml-metal.so |
| Mac mini | 4 PDF(s) in samples | all | 4 | 0 | 0 | 412.5 s | surya | unknown | /opt/homebrew/Cellar/ggml/1.3.0/libexec/libggml-metal.so |
(the M1 Air 16 GB was aborted - seemed to have hanged!)

Notes:
- Linux machines are faster than the Macs on this run;
- These runs are steady-state-adjacent: fresh output folders but models already warm on every machine; `settings.yml` was deleted and hardware auto-detection (GPU tiers) applied on every machine.
- Hardware details (GPU/backend/env) are the same as the [../dev/testing.md](../dev/testing.md) table.

## 11. All-machine timing — ONKYO pages 1-2, default vs forced OCR (2026-12-28)

Recorded while verifying the item-20 benchmarking feature and refreshed the same
day after the test-suite audit (the CUDA laptop added to the fleet). The runs used
`--benchmark`; their rows live in `benchmarks/history.jsonl` (the location
`--benchmark` auto-resolves to in a checkout) — 14 rows across the four machines
(the table below is the 2026-12-28 post-audit refresh; the earlier rows stay in
the history as the original item-20 verification). The two M1 rows were added
2026-12-28 when the machine rejoined the fleet after a power-cycle — its
`--benchmark` rows live in the machine's local history record (the machine-record file,
not the committed history).

Sample: `samples/ONKYO_A-9030_datasheet_EN.pdf` (2 pages), `--pages 1-2`, `--window off`, fresh output folder per run, no other load during a run. **Default** is the born-digital fast path (item 18) — the embedded text layer serves both pages, so no OCR runs; **`--force-ocr`** is the run that measures real OCR. Per-file = the measured per-PDF orchestration (item 20); wall includes startup + EPUB construction. Backend lib from the run's `--json` payload (the ggml library path the OCR stack loaded).

| Machine | Run | Per-file | Wall | Converted | Backend | GPU | Backend lib |
|---|---|---|---|---|---|---|---|
| AMD desktop | default (fast path) | 0.02 s | 2.4 s | 1/1 | surya | AMD Radeon RX 7900 XTX | /usr/lib/ggml/libggml-hip.so |
| AMD desktop | `--force-ocr` | 17.07 s | 19.4 s | 1/1 | surya | AMD Radeon RX 7900 XTX | /usr/lib/ggml/libggml-hip.so |
| CUDA laptop | default (fast path) | 0.02 s | 2.7 s | 1/1 | surya | NVIDIA GeForce RTX 5060 Ti | /usr/lib/ggml/libggml-cuda.so |
| CUDA laptop | `--force-ocr` | 15.75 s | 18.4 s | 1/1 | surya | NVIDIA GeForce RTX 5060 Ti | /usr/lib/ggml/libggml-cuda.so |
| M1 laptop | default (fast path) | 0.1 s | 3.1 s | 1/1 | surya | Apple M1 | /opt/homebrew/Cellar/ggml/1.3.0/libexec/libggml-metal.so |
| M1 laptop | `--force-ocr` | 119.4 s | 123.3 s | 1/1 | surya | Apple M1 | /opt/homebrew/Cellar/ggml/1.3.0/libexec/libggml-metal.so |
| M1 Pro laptop | default (fast path) | 0.02 s | 2.7 s | 1/1 | surya | unknown | /opt/homebrew/Cellar/ggml/1.3.0/libexec/libggml-metal.so |
| M1 Pro laptop | `--force-ocr` | 37.81 s | 40.6 s | 1/1 | surya | unknown | /opt/homebrew/Cellar/ggml/1.3.0/libexec/libggml-metal.so |
| Mac mini | default (fast path) | 0.01 s | 2.0 s | 1/1 | surya | unknown | /opt/homebrew/Cellar/ggml/1.3.0/libexec/libggml-metal.so |
| Mac mini | `--force-ocr` | 41.52 s | 43.5 s | 1/1 | surya | unknown | /opt/homebrew/Cellar/ggml/1.3.0/libexec/libggml-metal.so |

Notes:
- The Linux machines OCR a 2-page sample in ~16-17 s per file (the AMD host 17.1 s,
  the CUDA laptop 15.8 s); the M1 Pro and M6 Macs (Metal) take ~38-42 s — the
  ordering matches the §10 all-pages table. The fanless M1 Air (16 GB, base
  GPU) measures 119.4 s (3.2× the M1 Pro): thermally and memory-bound on
  sustained OCR — its cold first run measured 145.9 s (~26 s model/warmup
  penalty; the warm run is the recorded figure, per §12's warm rule).
  Fast-path runs are ~2-3.1 s wall on every machine (startup + EPUB only, no
  OCR).
- The M1 Pro / Mac mini rows' `hw` fingerprints show `gpu: unknown` / `vram_mb: 0`
  — the macOS GPU probe gap (B27 fixed the cpu/ram probes via sysctl; GPU
  name/vram remained unknown until item 32's probe landed). Rows recorded
  before those fixes keep their pre-fix values; the M1 re-verification rows
  report `Apple M1` + a 16384 MB unified-memory VRAM approximation (item 32).
- Version stamps: the eight 2026-12-28 rows carry `3.3.1` (installed package
  metadata); the two M1 re-verification rows carry the checkout's
  git-describe version (`v3.7.0-2-g690a7c0`). Earlier history rows carry
  `3.0.0` (stale `.venv` dist metadata, refreshed mid-session) or a
  git-describe fallback.

## 12. Fleet parallel/backend sweep — auto-detection validation (2026-12-28)

Workload: one `Manual_A-9050_30_En.pdf` (pages 1-8, `--force-ocr`, `--window off`,
fresh output folder, no `settings.yml`), warm (inference servers stay alive between
runs), per-file seconds. Validates the auto-detection parallel tiers
(docs/user/surya.md §5.1) and the MLX backend axis (docs/user/surya.md §7).

**Default backend ([llama.cpp](https://github.com/ggml-org/llama.cpp)) — throughput vs parallel (per-file seconds):**

| Machine (auto tier) | p1 | p2 | p4 | p6 | p8 |
|---|---|---|---|---|---|
| CUDA laptop — RTX 5060 Ti 16 GB (6) | 34.8 | 27.1 | 20.3 | **14.0** | 15.1 |
| AMD desktop — RX 7900 XTX 24 GB (8) | 77.0 | 71.4 | 57.8 | 93.1 | **41.0** |
| M1 Pro laptop — M1 Pro 32 GB (8) | 109.5 | 79.6 | **41.8** | 43.1 | 44.0 |
| Mac mini — M6 16 GB (6) | 93.6 | 83.8 | 65.1 | 54.1 | **41.5** |

The CUDA laptop validates the VRAM-tier model (tier 6 = measured optimum, overshoot at 8).
The AMD desktop is under contention (always-on local LLM, §8) — its parallel=6 spike is LLM
activity, not a hardware limit. The Apple Silicon tiers are a rough approximation
(the M1 Pro machine's optimum 4, the Mac mini monotonic to ≥8); deviations are shallow, no tier change.

**MLX backend (Apple Silicon opt-in) — per-file seconds:**

| Machine | p2 | p4 | p6 | p8 |
|---|---|---|---|---|
| **Mac mini — M6 16 GB, MLX** | 36.0 | 22.8 | 18.0 | **17.5** |
| M1 Pro laptop — M1 Pro 32 GB, MLX | 76.8 | 54.6 | 50.2 | 49.4 |

MLX is ~2.4–3× faster than llama.cpp on the M6 16 GB Mac and at parity/slower on
the M1 Pro 32 GB (docs/user/surya.md §7). **The M6 + MLX combination (17.5 s/file) lands
in the dedicated-GPU-PC league** — within ~25% of the clean CUDA laptop's RTX 5060 Ti (14.0),
and faster than the contended AMD desktop's RX 7900 XTX (41.0), on half the memory (the
workload peaks at 4.3–4.8 GB).

## 13. Energy and cost — pages per kWh (2026-12-28)

Electricity is billed per kWh, and Apple Silicon's popularity is partly its
power draw — so benchmark rows measure energy (item 43), not just time. The
`--benchmark` run wraps conversion in `pdfs_to_epub/power.py`'s `PowerSampler`:
CPU+GPU **package** power, sampled per second, integrated over the net
measurement window (window sleeps subtracted — the energy figure reflects
conversion work, not idle pause time). Rows carry `power.{cpu_w, gpu_w,
total_w, seconds, energy_wh, pages_per_kwh}`; the run summary prints an
energy line; `--bench-report` averages it (§4).

**Probe availability (best-effort, never blocks a run):**

| Platform | CPU power | GPU power | sudo needed |
|---|---|---|---|
| Linux | RAPL energy counter (`/sys/class/powercap`) | `nvidia-smi power.draw` / AMD hwmon `power1_average` (µW/mW unit rule) | no |
| macOS | `powermetrics --samplers cpu_power,gpu_power` | same | yes — scoped sudoers entry, docs/user/setup-macos.md; without it rows record `source: "unavailable"` |

**Realistic archive workload.** The comparison set (§10–12) uses 2–8-page
datasheets/manuals; the energy figures below use a genuine archive item —
*Science and Invention*, August 1920 (archive.org, `science-and-invention-1920-08`,
116 pages, 300-dpi colour scan, public domain; obtain per
docs/user/conda-env-setup.md §Troubleshooting — `ia`/`curl` commands there) — the
kind of old magazine scan that fills a real archive. 25 pages evenly spread
across the issue
(`--pages 3,7,12,16,21,25,30,34,39,43,48,52,57,61,66,70,75,79,84,88,93,97,102,106,111`),
`--force-ocr` (the power-relevant path; the scan carries a text layer, so the
default fast path would skip OCR), `--window off`, fresh output folder,
`--benchmark` to an explicit path. One run per machine, 2026-12-28.

**Fleet results — 25-page spread, `--force-ocr`:**

| Machine | Per-file | Wall | CPU W | GPU W | Total W | Energy Wh | pages/kWh |
|---|---|---|---|---|---|---|---|
| AMD desktop | 219.9 | 222.9 | 75.67 | 244.38 | 320.1 | 19.82 | 1261.6 |
| CUDA laptop | 149.4 | 152.8 | 18.1 | 95.53 | 113.6 | 4.82 | 5183.5 |
| M1 laptop | 2494.1 | 2500.6 | 0.24 | 5.66 | 5.9 | 4.1 | 6100.7 |
| M1 Pro laptop | 269.8 | 275.3 | 1.51 | 10.29 | 11.8 | 0.9 | 27691.4 |
| Mac mini | 355.2 | 359.8 | 2.08 | 4.67 | 6.8 | 0.67 | 37067.9 |

**Cost and the window option (Economy 7).** Energy cost = `energy_wh / 1000 ×
tariff`. UK Economy 7 (and similar overnight tariffs) run at roughly 1/3 of
the day rate — the window option (`--window` / running hours) schedules
conversion into exactly those hours (docs/user/user-guide.md §Control the conversion), so an
unattended overnight run converts at the cheap tariff. The sampler excludes
the window pause from the energy figure, so the Wh number stays the
conversion cost regardless of how long the pause was.

**Caveats.**
- CPU+GPU **package** power only — fans, disks, and VRM losses are not
  measured (a roughly fixed ~10–20% undercount, consistent across machines,
  so comparisons hold). No wall-meter figures are claimed anywhere.
- macOS reports CPU+GPU power; the Neural Engine (ANE) is excluded — it is
  ~0 W on the GPU-backed OCR path.
- Fast-path (born-digital) runs are CPU/pandoc-bound and draw little — the
  energy figures here are the OCR path, where power actually matters.
- The M1 cold-start rule (§7 checklist) applies: the recorded run is warm
  (the M1 machine, recorded 2026-12-29). Its first attempt on the same subset took
  3237.4 s wall with power unrecorded; the warm run took 2500.6 s —
  consistent with the §7 cold-start effect on the fanless M1 Air.


## 14. Then vs now — the original marker_single script vs v3.8.0 (2026-12-29)

The project began (2026-12-22, commit `787c945`) as a monolithic Bash script
driving `marker_single` ([marker](https://github.com/datalab-to/marker) 1.x + surya-ocr) serially at DPI 96 in the
`markerpdf` conda env. This section records the measured gap — same machine
(the AMD host), same input, same day. One-off history, not a maintained feature.

**Workload:** a 4-page slice (pages 3–6) of *Science and Invention* 1920-08
(the §13 archive item — pure scan carrying the archive.org OCR layer), both
sides forced re-OCR (now: `--force-ocr`; then: the script's
`--strip_existing_ocr`). Full pipeline on both sides (metadata injection +
[Pandoc](https://pandoc.org) EPUB). Slice: `qpdf <pdf> --pages <pdf> 3-6 -- slice.pdf`.

**Reproduce the then-side:** `git worktree add /tmp/first-version 787c945`;
recreate the engine — `conda create -n markerpdf -y python=3.12 && conda run
-n markerpdf pip install marker-pdf==1.10.2 six pypdfium2`. 1.10.2 is the
last 1.x: the script's `--strip_existing_ocr`/`--output_dir` flags and the
SURYA_* env-var design belong to that era (2.x drops them); `six` is an
unpinned transitive dependency 1.10.2 needs at import. Then run the
worktree's `pdfs-to-epub.sh --window off <src-dir> <out-dir>`. Marker runs
on CPU here (PyPI torch is CUDA-only; no NVIDIA GPU on this machine) — the
honest "then" state for this box. The recorded run is warm (models cached).

**Results (AMD host, 2026-12-29):**

| Side | Engine | 4-page slice wall | per-page |
|---|---|---|---|
| then — v1.0.2 (2026-12-22) | marker 1.10.2 + surya-ocr 0.17.1, CPU | 796.5 s | 199.1 s |
| now — v3.8.0 | surya 2.5 VLM served by llama-server, GPU (ROCm/ggml-hip) | 37.0 s | 9.3 s |

**Reading: ~21.5× faster** (796.5 s → 37.0 s wall) on identical input. The gap
is engine + acceleration, not cleverness: marker 1.x runs a multi-model
pipeline (detection → recognition → table models) serially on CPU here — PyPI
torch is CUDA-only and this machine has no NVIDIA GPU, so the honest "then"
state for this box is CPU inference — while surya 2.5 is a single VLM resident
on the GPU ([ROCm](https://rocm.docs.amd.com)), with the born-digital fast path and layout mode layered on
top. The recorded now-side run is solo (§7 checklist): an earlier run overlapped
the marker warm-up on CPU and measured 113.5 s — 3× inflated; the 37.0 s figure
is the clean one.

**Energy** is measured on the now side only (the original script predates the
item-43 sampler): 3.53 Wh for the same 4 pages (CPU 79.9 W + GPU 263.4 W avg,
~1133 pages/kWh). The then side has no measurement — a pure-CPU marker run
would draw roughly 90–120 W of CPU package (estimate, unmeasured), i.e. ~20–27
Wh, roughly 6–7× the now side's energy for the same pages.

**Quality on the same page** is comparable roughness — both engines struggle
with century-old print: marker's column flow read slightly cleaner on this
page ("A Direct Route to BIGGER / MONEY DOWN"), surya picked up the masthead
title ("Science and Invention for August, 1920") but garbled the headline
("A Direct Route toBICER PAY"). The 21.5× arrives without a quality collapse,
but on dense antique scans neither output is clean — the fast path and
`--layout`/`--consensus` remain the quality tools for real archives.

## 15. Real-world example — estimating a large library (2026-12-29)

§13's pages/kWh answers "how efficient is this machine"; this worked example
answers the question a large-library user actually asks — "my library is N
files / M pages: how long, and how much energy?" — by calibrating on real
files and scaling. Method first, then the numbers, then the lessons.

**Scenario.** A personal [Calibre](https://calibre-ebook.com) library: 5,465 PDFs, ≈660k pages, ≈61.5 GB.
A 50-file sample: median 38 pages, mean 120.7, max 564 (heavy tail); 46/50
files carry a text layer, ≈86% of pages.

**Method (reproducible — reuse it for other libraries).**
1. *Calibrate on real files, default path.* Run 8 library files through the
   default hybrid path with `--benchmark` (483 pages, 769.3 s, 1.98 Wh on the
   Mac mini's M6). The run's `quality.json` page-mode histogram shows what the
   hybrid path actually does on real books: 395 pages text, 88 OCR-demoted
   (18.2%). One file with a garbage text layer (76 pages, every page demoted)
   consumed 86% of the run's wall time — demotion tails, not the fast path,
   dominate real libraries. Healthy files ran ≈0.23 s/page; the pathological
   file ≈8.7 s/page.
2. *Calibrate the OCR backends.* `--force-ocr --pages 1-8` on 4 library files:
   llama.cpp 84.1 s vs MLX 54.8 s for the same 32 pages — MLX 1.53× faster and
   23% less energy (0.20 vs 0.26 Wh) despite higher average power (13.4 vs
   11.3 W). It finishes sooner, so it costs less.
3. *Scale, then cross-scale machines.* Library time = pages × measured rate;
   other machines' OCR time scaled by §13's same-content ratios (the AMD host 1.6×
   faster than the Mac mini, the CUDA laptop 2.4×, the M1 Pro machine 1.3×,
   the M1 machine 7.0× slower); energy from
   §13 pages/kWh applied to the estimated OCR-page count (~119k pages).

**Result — the full library (≈660k pages). The Mac mini MLX row is the measured
anchor from the live job below (0.87 s/page overall, accuracy-first flags);
the pre-validation content-based estimate (4–9 days / ≈2.7 kWh) brackets it.
Every other row is an estimate (marked `*`): the measured anchor scaled by
§13's same-content OCR ratios for time, and §13 pages/kWh applied to the
~119k OCR-page estimate for energy:**

| Machine (backend) | Time | Energy |
|---|---|---|
| Mac mini M6 + MLX — measured | ≈6.7 days | ≈2.1 kWh |
| Mac mini M6, llama.cpp | ≈10 days\* | ≈3.2–3.5 kWh\* |
| CUDA laptop (RTX 5060 Ti, CUDA) | ≈3 days\* | ≈23–24 kWh\* |
| AMD desktop (ROCm) | ≈4.2 days\* | ≈94–100 kWh\* |
| M1 Pro laptop (Metal) | ≈5.1 days\* | ≈4.3–4.6 kWh\* |
| M1 laptop (Metal) | ≈47 days (~1.5 months)\* | ≈19.5–21 kWh\* |

**The soft spot in the estimated rows.** The §13 ratios come from archive-scan
OCR; a real library also runs the born-digital fast path (CPU/pandoc-bound,
roughly 40% of the early live sample's pages), which does not scale with GPU
speed — so the GPU machines' times may sit toward the upper end of these
estimates. The measured Mac mini anchor already includes its own fast-path
share. Order-of-magnitude planning, not promises.

Cost follows §13's formula (`energy_wh / 1000 × tariff`): the Mac mini MLX run
is pocket change even at day rates; the AMD host run costs tens of pounds at day
rates, or roughly a third of that on an Economy 7 overnight window (`--window`).

**Real-world validation (2026-12-29 overnight, live job).** The Mac mini MLX
row was validated against the first 38 files of the live 5,465-file conversion
(v3.10.1, `--layout --consensus --strict-epub` — the accuracy-first
combination): 7,244 pages processed at a measured **0.87 s/page** overall rate
→ full-library projection ≈ **6.7 days**, and a time-based energy check at the
measured 12.6–14.1 W sustained inference power (20–26 W spikes during
rasterization/warm-up) gives ≈ **2.1 kWh** — consistent with the content-based
2.7 kWh and inside the 4–9 day range. The early sample ran scan-heavy (58.7%
of its pages OCR-demoted vs the 18.2% calibration blend), so the library-wide
rate may come in faster; the tail was confirmed live (a 2,740-page transcript
collection; a glyph-heavy dense scan ≈60 min; 639 pp ≈ 19 min).

**Lessons (the part worth keeping).**
- **Content beats hardware.** The same Mac mini OCR'd real books at 2.63 s/page
  vs 14.2 s/page on the §13 1920 archive scan — 5.4× faster on cleaner
  content. Estimate a library from the library's own files, never from
  datasheets or archive scans.
- **The tail dominates.** One file in eight with a garbage text layer took 86%
  of the calibration run's time. A library's OCR share — not its page count —
  sets the wall time.
- **Energy decides the machine; time rarely should.** The Mac mini finishes in
  roughly the same wall time as the NVIDIA/AMD boxes for ~3% of the energy
  (≈2.1 kWh vs ≈95–100 kWh). Speed costs power; the Macs don't.
- **Measure, don't extrapolate.** Every number above came from `--benchmark`
  runs on real files; the §13 ratios only scaled between machines. Re-run the
  calibration after any stack change — rates are version- and hardware-specific.
- **Extrapolate by pages, not files.** A file-count projection from the first
  38 live files (mean 190.6 pp — the sort-order head ran 58% heavier than the
  library's 120.7 pp mean) predicted ~13.5 days; page-based scaling (library
  pages × measured s/page) gave 6.7 days. Early samples over-weight whatever
  the sort order hands you first.

**Caveats.** n=8 calibration files (one pathological); the 660k-page figure
extrapolates a 50-file sample with a heavy tail (±30% on the mean moves the
total proportionally); estimates are for the v3.9.0-era stack on the recorded
hardware. Treat the table as an order-of-magnitude plan, not a promise.

## 16. Fleet split — the CUDA-laptop farm-out (decisions 2026-12-29)

The live Mac mini job (§15) converts 5,465 books on the MLX backend. The CUDA laptop
(CachyOS, RTX 5060 Ti 16 GB CUDA, Ryzen 7 16 threads, 14 GB RAM) joins the
fleet for this job. Maintainer decisions recorded 2026-12-29:

- **Role:** conversion split **plus** QA — the CUDA laptop converts a disjoint subset and
  hosts the quality tasks (roadmap 46/47/48: agreement cross-checks, OCRQA
  scoring, LM post-correction) on its GPU.
- **Source access — solved:** the CUDA laptop mounts the Mac mini's rclone shares;
  `/mnt/net/Calibre-Library` is a `fuse.rclone` rw mount whose Mac mini side is
  a symlink to the **live** library volume on the external SSD — no staging copy.
  Verified against the live source (same folders/counts).
- **Repo:** `git pull --ff-only` to the released code + `~/fleet/scripts/verify-fleet.sh`
  sweep (fleet pattern, docs/dev/testing.md §Remote machine verification).
- **Env:** conda env `pdfs-to-epub` mirroring the Mac mini
  (docs/user/conda-env-setup.md) — CUDA inference path; GPU must be free for the
  surya model (§Known limits).
- **Validation before trust:** 3–5 book bake-off, same books on the CUDA laptop
  (CUDA) and the Mac mini (MLX), incl. at least one worst-case scan — compare word-form ratio,
  readability, and timing. Same surya model, different inference backend;
  accuracy is measured, not assumed.
- **Split mechanics:** disjoint **author-folder** subsets staged as symlink
  trees under the CUDA laptop's mount — the CLI recurses the staged tree unchanged; each
  machine keeps its own output dir + `.progress.json`; disjoint by construction
  (author folders never split), so the final merge is collision-free. The
  `--files-from` CLI option for arbitrary partitions is roadmap item 54.
- **Split size:** the CUDA laptop takes the **OCR-heavy subset** (scans classified
  from the provenance data — invisible-text/char-count/coverage signals); the
  Mac mini keeps born-digital text-layer books on its fast path. The CUDA laptop's
  CUDA speed class pays off exactly where the Mac mini's OCR share dominates
  (§15 tail).
- **Output:** the CUDA laptop writes to its **local data disk** (`/mnt/CachyData`, 51 GiB
  free; its root disk is 91% full — avoid), then periodically copies completed
  EPUB folders over a new rclone share into a **staging folder** on the Mac mini
  (never the live output directory directly — the Mac mini job writes there);
  final merge at the end.
- **Status:** decisions recorded; rates pending measurement — the CUDA laptop's real
  per-book rate and the mount read speed on large books will be measured during
  the bake-off and folded into §15/§13 on completion.

## 17. Item-46 pilot — layer vs full-OCR agreement (a dense scan, 2026-12-29)

Side-by-side quality analysis validating the "trust the text layer vs re-OCR"
decision on a real scan — a dense-scan pilot (228 pp; an [OCRmyPDF](https://ocrmypdf.readthedocs.io) 17.1 / [Tesseract](https://github.com/tesseract-ocr/tesseract)
5.5.3 **invisible** overlay). Version A = the existing layer via the structure
baseline (item-50 gap reconstruction — the "improved EPUB" text, i.e. what the
fast path *would* emit if it trusted the layer); version B = fresh surya full
OCR (the CUDA laptop, llamacpp backend). This is the quality/trust axis; the §16
bake-off is the timing/backend axis.

**Document-level agreement (distinct-word sets):**
- A: 57,708 words / 8,811 distinct / 225 pp extracted; B: 57,611 words /
  8,626 distinct.
- A-words found in B **96.9%**, B-words found in A **99.0%**, **Jaccard 95.9%**
  — a *good* layer by the docsapi/pdf-text-quality bar (~100% good, ~93% poor).

**Artifact rates (audit signals):** A short 23.5% / joined 0.2% / 0 U+FFFD;
B short 23.4% / joined 0.2% / 0 U+FFFD — **comparable**. Item 50 brings the
layer's cleanliness down to fresh-OCR level overall (the ~23% short rate is
genuine function words, present in both).

**Aligned page samples (distinctive-phrase search; the surya [markdown](https://daringfireball.net/projects/markdown/) is not
page-paginated):**
- p81: A ≈ B, both *"…or so kilotons that (by report) actually resulted. So it
  ca 't be that he feared it as a superweapon."* — the shared **"ca 't"** is a
  systematic misread of the curly apostrophe by *both* engines, not a
  layer-vs-OCR difference (a fidelity-restoration edit: "ca 't" → "can't").
- p6: A = B, both *"Tr i c ke ry i s th e w ay o f w a r."* — the letter-spacing
  is the **book's own typography** (a decorative Sun Tzu quote), faithfully
  reproduced by both; item 50 correctly leaves it (collapsing it is editorial,
  not an OCR fix).

**Derived rules — when to switch to full OCR (feed roadmap 45/46):**
- **Trust the layer** when agreement with a fresh-OCR sample ≥ ~95% Jaccard
  AND artifact rates comparable AND no U+FFFD damage. The pilot book qualifies
  (95.9%) — an invisible layer is *not* by itself a reason to distrust it.
- **Switch to full OCR** when agreement < ~90%, or U+FFFD > 2% (encoding
  damage), or artifact rates much worse than the sample, or layer coverage
  < ~90% of the book.
- **Item 44 refinement:** blanket demotion of invisible layers is a sound
  default, but an agreement gate (46) can confirm good invisible layers and
  save the OCR cost — provenance is not destiny.
- **Light editing** (fidelity restoration) fixes residual systematic artifacts
  (curly-apostrophe misreads) that both engines produce — not an OCR choice.

**Limitation / next step:** document-level agreement, not per-page; per-page
word-agreement / box-IoU needs surya run per page — fold into item 46's
implementation, using these thresholds as the starting calibration.

**Calibration set — old books are the stress cases (maintainer, 2026-12-29):**
books 100+ years old are prime side-by-side candidates — dense old-style
typography, faded ink, and inconsistent historic print quality stress both the
existing layer and fresh OCR, so they are where the trust/re-OCR boundary is
most likely to be crossed. The item-46 calibration set must include old books
alongside modern scans (and the §17 pilot case) so the thresholds are
set on the hard tail, not just the easy middle. Measured on the live library
(2026-12-29, `dc:date` scan of 5,801 dated OPFs): **985 books pre-1926
(100+ years), 479 pre-1900** — a substantial stress-test pool; the
calibration set draws from it.

## 18. The M1 Pro machine's role — QA / editor host, not a converter (decision 2026-12-29)

The M1 Pro machine (M1 Pro 32 GB, macOS 27.3.1) is measured as the **slowest
converter** in the fleet (§12): llama.cpp 41.8 s/file (p4) vs the Mac mini's MLX
17.5 s/file (p8) and the CUDA laptop's CUDA 14.0 s/file (p6) — and on the M1 Pro
machine the MLX backend (49.4 s/file) is *slower* than llama.cpp, the reverse of
the Mac mini's MLX win. So it does **not** join the conversion split.
Maintainer decision 2026-12-29: the M1 Pro machine is the
**interactive QA / editor host** —

- **Per-book editorial / readability review** against the readability standard
  (docs/agents/editor.md) — the human side of the light-editing workflow.
- **Verification cross-checks** — layer-vs-OCR agreement spot-checks, hand-read
  samples for the item-46/48 threshold calibration, and audit of auto-shipped
  books (the feedback loop in docs/agents/editor.md §Light-editing workflow).
- **Review-queue host** for roadmap 56 (batched pattern review) with the
  side-by-side source view; it auto-mounts the Mac mini library at
  its local mount point (macfuse/rclone), so it can open both the source
  PDF and the converted EPUB without staging.

The M1 Pro machine is pulled to the released code and passes `~/fleet/scripts/verify-fleet.sh` (0 failures;
non-gated drift noted: active conda env `base` though the `pdfs-to-epub` env
exists). It stays interactive — no long conversion job is scheduled on it.

## 19. Tail-offload bake-off — AMD HIP (2026-12-30)

Feasibility bake-off for the tail-offload idea (two-computer migration plan,
desktop-only): near the production endgame `--order size` (roadmap 68) puts the
huge books last, so the tail is dominated by a few huge books — can the AMD host's RX
7900 XTX take them via mechanism (A) (parallel subset: `--files-from`, local
output, copy-back merge)? §16's open question — whether the CUDA laptop's llamacpp-CUDA
result carries over to AMD — is what this answered.

**Setup.** Book: a chronology-critique volume (4,591 pp) — a tail-class
title; the window was pages 1300–1500 (201 pages) of a real huge book. Backend:
`SURYA_INFERENCE_BACKEND=llamacpp` + `/usr/lib/ggml/libggml-hip.so` — the HIP
library is AMD's CUDA-equivalent, so the CUDA-laptop recipe's *mechanism* (llamacpp +
vendor ggml shared library) carries over while the vendor library differs. The
assistant was served by llama-server on CPU/mmap during the window (IQ3_XXS
36 GB, `-ngl 0`, 64k ctx, port 8081) — the amd-engine Vulkan server stopped for
the window, restored after it. Power: CPU+GPU package (`rapl+amd`).

**Result — 201 pages in 57.8 s ≈ 0.29 s/page (per-file duration; 62.0 s wall);
EPUB clean, 0 failures.** Energy 3.37 Wh (CPU 83.57 W + GPU 112.07 W avg ≈
195.6 W over 62.0 s) → 59,655 pages/kWh for the window. The row is in
`benchmarks/history.jsonl` (an AMD-host machine record, pages "1300-1500", version
`v3.10.2-90-gae20e62`).

**What it proves.**
- **Mechanism (A) is feasible today.** The HIP backend runs a tail-class window
  on the 7900 XTX at ~0.29 s/page — vs the CUDA-laptop huge-book bake-off's ~2.9 s/page
  (§16-era, RTX 5060 Ti CUDA) and the Mac mini live anchor of 0.87 s/page overall
  (§15). Different content mixes in all three (this window is pure OCR tail; the
  Mac mini anchor includes the born-digital fast path; the CUDA-laptop bake-off was other
  huge books) — treat the spread as an order-of-magnitude feasibility signal, not
  a throughput claim. n=1 window, one book class.
- **The speed/power trade holds (§15).** ~196 W measured against the Mac mini's
  ~27 W under load — roughly 7× the power for a faster page. Caveat: the CPU
  figure includes the assistant server resident on CPU/mmap during the window;
  the real offload hosts the assistant on the M1 Pro machine (migration plan), so
  the AMD host's OCR-only draw would sit below the measured window.
- **Mechanism (B)** (full tail switchover) stays gated by roadmap 64
  (path-portable resume state) — unchanged by this result.

**Status.** Validated — no action until the tail approaches or the user
green-lights the offload (the migration plan is plan-only). Remaining
prerequisites for a real (A) run: disjoint assignment against the Mac mini's
queue, `preserve_folders: true` on the AMD host, and the copy-back merge pattern.
