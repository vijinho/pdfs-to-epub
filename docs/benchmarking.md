# Benchmarking OCR backends

[toc]

How to compare `surya`, `easyocr` and `unlimited_ocr` on the command line: same input, same bounded work, same output discipline. The CLI has no built-in bench mode and no per-file timing — so the benchmark is a shell loop around the CLI `--json` output, timed with `time`. A fair run = same sample + same page range + fresh output folder per backend + `--window off`.

What the comparison is for: which backend is worth using for a given workload (quality vs speed vs hardware). It is not a regression harness — treat numbers as a sanity check, not a benchmark suite.

## 1. Check what's available

```bash
./pdfs-to-epub.sh --list-backends
```

All three should report `available`. If one is missing, fix the env first — a benchmark of an unavailable backend measures the availability check, not OCR. The launcher prefers the all-backends conda env (`docs/conda-env-setup.md`) over the `.venv` and legacy paths — and the bare `pdfs-to-epub` console script is only as good as the python install that runs it (on this machine: system python, surya only). Always invoke the launcher, not the console script directly.

## 2. Pick a bound workload

Full-PDF runs are slow and vary with model warmup. Bound the work to a fixed page range so every backend does the same amount:

```bash
./pdfs-to-epub.sh sample.pdf /tmp/bench/easyocr --ocr-backend easyocr --pages 1-3 --json
```

- `--pages 1-3` (1-indexed, inclusive; also `1-3,7`) caps each run at a few OCR pages.
- Use a small sample (`samples/` PDFs are ~1–2.5 MB) and a fresh output folder per backend (`/tmp/bench/<backend>`) — the CLI treats a PDF as tracked once it is done, so reusing an output folder would measure cache skips, not OCR.
- Keep the sample identical across backends. Same PDF, same pages, same settings — only the backend differs.

## 3. Time each run

The CLI emits counts and per-file outcomes in `--json` but **no durations**. Time it in the shell:

```bash
time ./pdfs-to-epub.sh samples/ONKYO_A-9030_datasheet_EN.pdf /tmp/bench/easyocr --ocr-backend easyocr --pages 1-3 --json
```

- `time` (bash builtin) gives wall/user/sys for the whole invocation — the number to compare across backends.
- Run it 2–3 times per backend and take the best (first run includes model download / load; later runs are the steady state).
- For machine-readable timing: wrap with `date +%s` before/after and subtract, or `time` into a log. No hyperfine needed for a hand-check; it is not a pytest gate.

## 4. Compare

| Metric | Where | Watch out |
|--------|-------|-----------|
| Wall time | `time` around the CLI invocation | Single run includes first-run model download for `unlimited_ocr` (~6 GB, see `docs/conda-env-setup.md`). Discard the first run. |
| Converted / skipped / failed | `--json` → `converted`, `skipped`, `failed` | A backend that OCR's but fails EPUB still reports `converted`; check `epub_failures` + `failures[]` for the real outcome. |
| Per-file state | `--json` → `per_pdf[].status` (`converted` / `skipped` / `failed` / `epub-rebuilt`) | `failed` entries carry `{pdf, error}` in `failures[]` — read the error before judging a slow result. |

Minimum viable comparison table (record in your notes or a commit you don't push):

| Backend | Pages | Wall | Converted | Failed | Notes |
|---------|-------|------|-----------|--------|-------|
| surya (default) | 1–3 | | | | |
| easyocr | 1–3 | | | | |
| unlimited_ocr | 1–3 | | | | GPU required |

## 5. Fair-comparison checklist

- [ ] Backend actually available (`--list-backends`).
- [ ] Same sample PDF and same `--pages` for every backend.
- [ ] Fresh output folder per backend — no `.progress.json` reuse.
- [ ] `--window off` (or settings window disabled) so a window pause doesn't inflate the time.
- [ ] First run (model download / warmup) discarded; steady-state runs averaged.
- [ ] GPU free for the GPU backends (`/opt/rocm/bin/amd-smi`); in-session GPU contention fails with `HIP out of memory`.
- [ ] Settings identical except `--ocr-backend` — same settings.yml, same `--lang`, same dpi.

## 6. Known quirks to not misread

- `unlimited_ocr` ignores `--parallel`/`--jobs` (one cached model, serial inference) and `--lang` is ignored by it too. Measuring with `--jobs 4` is meaningless — it stays serial.
- `surya` runs as a `surya_ocr` subprocess and is the default; on some boxes it has been seen to exit `-9` (SIGKILL) — a failed run measured as "fast" is not a win.
- `easyocr` is CPU/serial (`--jobs` has no cross-file parallel benefit for it beyond the thread pool).
- EPUB construction time is included in every run — it is constant per file type, so it cancels out when comparing backends, but it means absolute numbers are not comparable across different sample PDFs.
- The GUI does not benchmark — all of this is CLI/shell.

## 7. Example full run

```bash
for backend in surya easyocr unlimited_ocr; do
  out=/tmp/bench/$backend
  rm -rf "$out"
  echo "=== $backend ==="
  time ./pdfs-to-epub.sh samples/ONKYO_A-9030_datasheet_EN.pdf \
    "$out" --ocr-backend "$backend" --pages 1-3 --window off --json
done
```

Then read each `--json` line: `converted`, `failed`, `failures[]`. Wall time from the `time` lines.
