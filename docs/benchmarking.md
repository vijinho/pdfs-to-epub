# Benchmarking

[toc]

How to time the default backend (`surya`) on the command line: same input, same bounded work, same output discipline. The CLI has no built-in bench mode and no per-file timing — so the benchmark is a shell loop around the CLI `--json` output, timed with `time`. A fair run = same sample + same page range + fresh output folder + `--window off`.

What the comparison is for: which settings/workloads are worth using for a given sample (quality vs speed vs hardware). It is not a regression harness — treat numbers as a sanity check, not a benchmark suite.

## 1. Check what's available

```bash
./pdfs-to-epub.sh --list-backends
```

`surya` should report `available`. If not, fix the env first — a benchmark of an unavailable backend measures the availability check, not OCR. The launcher prefers the `pdfs-to-epub` conda env (`docs/conda-env-setup.md`) over the `.venv` — always invoke the launcher, not the console script directly.

## 2. Pick a bound workload

Full-PDF runs are slow and vary with model warmup. Bound the work to a fixed page range so the workload is capped:

```bash
./pdfs-to-epub.sh sample.pdf /tmp/bench/surya --pages 1-3 --json
```

- `--pages 1-3` (1-indexed, inclusive; also `1-3,7`) caps each run at a few OCR pages.
- Use a small sample (`samples/` PDFs are ~1–2.5 MB) and a fresh output folder (`/tmp/bench/surya`) — the CLI treats a PDF as tracked once it is done, so reusing an output folder would measure cache skips, not OCR.
- Keep the sample identical across runs — same PDF, same pages, same settings.

## 3. Time the run

The CLI emits counts and per-file outcomes in `--json` but **no durations**. Time it in the shell:

```bash
time ./pdfs-to-epub.sh samples/ONKYO_A-9030_datasheet_EN.pdf /tmp/bench/surya --pages 1-3 --json
```

- `time` (bash builtin) gives wall/user/sys for the whole invocation.
- Run it 2–3 times and take the best (first run includes model download / load; later runs are steady state).

## 4. Compare

| Metric | Where | Watch out |
|--------|-------|-----------|
| Wall time | `time` around the CLI invocation | First run includes model download/load — discard it. |
| Converted / skipped / failed | `--json` → `converted`, `skipped`, `failed` | A PDF that OCR's but fails EPUB still reports `converted`; check `epub_failures` + `failures[]` for the real outcome. |
| Per-file state | `--json` → `per_pdf[].status` | `failed` entries carry `{pdf, error}` in `failures[]` — read the error before judging a slow result. |

## 5. Fair-comparison checklist

- [ ] `surya` available (`--list-backends`).
- [ ] Same sample PDF and same `--pages`.
- [ ] Fresh output folder — no `.progress.json` reuse.
- [ ] `--window off` (or settings window disabled) so a window pause doesn't inflate the time.
- [ ] First run (model download / warmup) discarded; steady-state runs averaged.
- [ ] GPU free (`/opt/rocm/bin/amd-smi`); in-session GPU contention fails with `HIP out of memory`.
- [ ] Settings identical — same settings.yml, same `--lang`, same dpi.

## 6. Known quirks to not misread

- `surya` runs as a `surya_ocr` subprocess — on some boxes it has been seen to exit `-9` (SIGKILL); a failed run measured as "fast" is not a win.
- EPUB construction time is included in every run — it is constant per file type, but absolute numbers are not comparable across different sample PDFs.
- The GUI does not benchmark — all of this is CLI/shell.

## 7. Example full run

```bash
out=/tmp/bench/surya
rm -rf "$out"
time ./pdfs-to-epub.sh samples/ONKYO_A-9030_datasheet_EN.pdf \
  "$out" --pages 1-3 --window off --json
```

Then read the `--json` line: `converted`, `failed`, `failures[]`. Wall time from the `time` line.

## 8. Test run — SN10HR1B Datasheet_EN.pdf (all machines, 2026-12-28)

```bash
rm -rf /tmp/bench-sn10
time ./pdfs-to-epub.sh "samples/SN10HR1B Datasheet_EN.pdf" /tmp/bench-sn10 --pages 1-3 --window off --json
```

| Machine | OS | CPU | RAM | GPU | Backend | Wall time | converted/failed | EPUB |
|---------|----|-----|------|-----|-------------|-----------|------------------|------|
| ryzen | CachyOS Linux 7.4.0 | Ryzen 9 7900X (12C / 24T) | 62 GiB | Radeon RX 7900 XTX (24 GB) | surya (ROCm, libggml-hip) | 16.3 s | 1 / 0 | built |
| k12 | CachyOS Linux 7.4.0 | Ryzen 7 H 255 (8C / 16T) | 14 GiB | GeForce RTX 5060 Ti (16 GB) | surya (CUDA, libggml-cuda) | 11.8 s | 1 / 0 | built |
| m1 | macOS 27.2.1 | Apple M1 (8C) | 16 GiB | Apple M1 (7-core GPU) | surya (Metal, libggml-metal 1.3.0) | 103.2 s | 1 / 0 | built |
| m1pro | macOS 27.3.0 | Apple M1 Pro (10C) | 32 GiB | Apple M1 Pro (16-core GPU) | surya (Metal, libggml-metal) | 30.7 s | 1 / 0 | built |
| macmini | macOS 27.3.0 | Apple M6 (12C) | 16 GiB | Apple M6 (12-core GPU) | surya (Metal, libggml-metal) | 28.2 s | 1 / 0 | built |

Per-file outcome (all machines): `converted` (code 0), `failures[]` empty, `epub_failures` 0.
Backend: surya subprocess; Python 3.12.16 (Linux/macOS), 3.14.11 (k12).

Notes:
- Linux machines are faster than the Macs on this sample — the M1 is the slowest (103.2 s); the M1 Pro/M6 are back near Linux speed (30.7 s / 28.2 s). The M1's libggml-metal was upgraded 1.1.1 → 1.3.0 on 2026-12-28 (matching the other Macs); the speedup was marginal (107.3 → 103.2 s SN10; 150.6 → 134.7 s ONKYO), so the remaining gap is plausibly the fanless 8C/7-core GPU itself, not the Metal build.
- These runs are steady-state-adjacent: fresh output folders but models already warm on every machine; `settings.yml` was deleted and hardware auto-detection (GPU tiers) applied on every machine.
- Hardware details (GPU/backend/env) are the same as the testing.md table.
