# Troubleshooting & FAQ

Symptom-driven help: find your symptom, apply the fix. Deep dives live in the
topic docs (linked) — this page is the quick reference. Setup problems:
[conda-env-setup.md](conda-env-setup.md) · [setup-macos.md](setup-macos.md).

If nothing here helps, open an issue with `pdfs-to-epub --info` output and the
run log (GUI: `<first-pdf-folder>/pdfs-to-epub-<timestamp>.log` by default).

## Installation & environment

**"surya_ocr not found / OCR will likely fail"** — activate the [conda](https://docs.conda.io) env
(`conda activate pdfs-to-epub`) or install `surya-ocr`. The CLI activates the
env automatically when it can find it; if activation fails it warns and
continues. Details: [conda-env-setup.md](conda-env-setup.md).

**GUI not launching / "Environment check failed"** — run
`./launch-gui.sh --check`; the launcher resolves or creates the
`pdfs-to-epub` conda env itself. macOS checks:
[setup-macos.md](setup-macos.md) §Troubleshooting.

**`conda activate` fails: "Run 'conda init' before 'conda activate'"** — the
hook is in `~/.bash_profile` but your shell reads `~/.bashrc`; move the hook
block ([setup-macos.md](setup-macos.md) §Shell activation trap).

**EPUB builds fail / [pandoc](https://pandoc.org) missing** — `command -v pandoc`, then install it
(`brew install pandoc` / `sudo pacman -S pandoc` / `sudo apt install pandoc`, per platform). Failed builds are tolerated:
the pipeline continues and reports the failure; transient pandoc failures are retried up to 3 attempts
inside the build, and the EPUB job is re-queued once with a 10 s backoff.

**Fresh checkout has no `samples/`** — `samples/` is gitignored and local-only.
Copy a PDF in before a real conversion (tests don't need it).

## Conversion & OCR

**"GPU … detected but not enabled for this project"** — the CLI found a GPU but
the matching [llama.cpp](https://github.com/ggml-org/llama.cpp) ggml backend library (ROCm/CUDA/Metal) is missing, so
inference falls back to CPU (warn, never blocks). Check the ggml backend lib
and GPU drivers; `--info` prints the full detection table. On Apple Silicon an
installed [MLX](https://github.com/ml-explore/mlx) stack is an opt-in GPU path even when the ggml lib is missing
([surya.md](surya.md) §7).

**"NOTE: MLX is installed but not active"** — on Apple Silicon the MLX backend
is opt-in; the note means the run is using the default llama.cpp/Metal stack.
It measured ~2.4× faster on the M6 16 GB Mac (parity on the M1 Pro 32 GB) —
opt in with `SURYA_INFERENCE_BACKEND=mlx` + `SURYA_MLX_MODEL`
([surya.md](surya.md) §7). Warn-only, never blocks.

**"WARNING: SURYA_INFERENCE_BACKEND=mlx is set but SURYA_MLX_MODEL is not"** —
the MLX opt-in is half-complete: [surya](https://github.com/datalab-to/surya)'s MLX backend refuses to start without
the model variable, so every file fails with a raw `SpawnError` traceback
(warn-only, never blocks). Complete the opt-in per the [surya.md](surya.md) §7
recipe: `export SURYA_MLX_MODEL=kltng/surya-ocr-2.5-mlx-8bit` and
`export HF_HUB_CACHE="$HOME/.cache/hf-mlx"` — the isolated cache is required
(`mlx_vlm.server` lists every model in its cache and may serve the wrong one
regardless of `SURYA_MLX_MODEL`).

**First conversion fails: "OCR failed (surya returned no result)"** — cold
surya model load; retry once (the first run includes model download/load).

**Conversion feels like it's hanging** — a shared `llama-server` (from
`--keep_server` or a previous run) holds the GPU and every new call queues onto
it. Kill it and re-run; run one conversion at a time through the same server.
Details: [conda-env-setup.md](conda-env-setup.md) §Troubleshooting.

**GPU memory full / model won't load** — another process holds most of the card
(check `nvidia-smi` / `rocm-smi`). The surya 2.5 model's measured peak is
~4.3 GB (Q8) / ~4.8 GB (bf16) — leave 5–6 GB free (surya.md §2). Availability
checks (`--check`) pass regardless — they don't verify VRAM. Details: [conda-env-setup.md](conda-env-setup.md) §Troubleshooting.

**"tesseract exit 1 on every page" (macOS)** — Leptonica inside tesseract
rewrites any path starting with `/tmp` on macOS (`/tmp` is a symlink to
`/private/tmp` there), so every consensus TSV call fails with "image file not
found" when the temp dir sits under `/tmp` — the `--consensus` gate silently
stops working while books still convert on the primary engine. Fixed by handing
tesseract a symlink-resolved temp path (`consensus.py`, B82); the fleet bash
startup also sets `TEMP`/`TMPDIR` to `$HOME/tmp`. On an unpatched checkout:
`git pull` and restart the run, or `export TMPDIR=$HOME/tmp`. Linux is
unaffected (`/tmp` is a real directory).

## Runs, progress & resume

**Crashed mid-run — resume?** Just re-run the same command. `.progress.json`
in the output folder records `done`/`failed`/`pending` per PDF; `done` PDFs are
skipped, `failed`/`pending` are retried. For a forced clean restart — redo every
book from scratch, ignoring all done-marks — pass `--fresh` (alias
`--no-resume`): every discovered book reconverts and its deliverables overwrite
in place. Cannot combine with `--reconvert`, which is queue-restricted.

**A failed file stays "failed" forever** — re-queue it: GUI "⚠️ Re-queue Failed";
CLI — delete the entry from `.progress.json` or re-run (failed files retry
automatically).

**Books marked "deferred"** — the inference server was unhealthy at dispatch
(roadmap 98): the book is NOT failed — no retry is consumed and it re-attempts
for free on the next run (the CLI prints `[DEFERRED]` lines and counts them in
the summary; the GUI counts them as skipped). Repeated deferrals mean the
server itself is dead/hung/wedged — restart it per the huge-book rule; the
CLI guard probes the server (`/health` + token progress) but never kills it.

**"Outside processing window"** — the CLI sleeps until the window next opens
(named windows → midnight; settings windows → next window open). The GUI only
warns — adjust running-hours in the GUI settings or pass `--window`.

**A killed run leaves `.run.lock` / `.progress.lock`** — read `.run.lock`
first: it carries the run's identity (`{"pid", "started_at"}`). `kill -0 <pid>`
succeeding means the run is still alive — current builds handle SIGINT/SIGTERM
explicitly for the whole run (a stop request drains at any blocking point,
B106); on older builds some launch contexts inherit SIGINT as ignored —
escalate to `kill -TERM <pid>`. A failing
`kill -0` means the process is gone and the file is a stale record — the flock
is already released, so a rerun works and the file is overwritten by the next
run. Remove `.progress.lock` only if a rerun still says "already running".

**The log went silent for an hour+ mid-run — is it stalled?** Not necessarily.
A huge book keeps the log silent while it converts, and fresh-conversion done
marks land at drain only — so a quiet log, an all-pending progress file, and 0
EPUBs can all be healthy mid-run. Judge by worker activity instead: the CLI's
OCR child and the inference server's CPU (on a split backend the client can sit
near-idle while it waits on the server — the server's CPU is the processing
evidence). Long runs also emit a `[HEARTBEAT]` line every 10 minutes; identical
counters across consecutive beats are the stall signal. Details:
[large-library-guide.md](large-library-guide.md) §Monitoring.

## EPUB & output

**No EPUB produced / `[EPUB ✗]`** — check pandoc (`pandoc --version`). The
build is tolerated: the pipeline continues and reports the failure; retries once
with backoff (`[EPUB-RETRY]`, 10s — roadmap 92; a persistently failing build
defers to the next resume). With `--strict-epub`
the job fails loudly when [epubcheck](https://github.com/w3c/epubcheck) reports ERROR/FATAL.

**epubcheck warnings** — optional and non-fatal: findings are logged as
warnings, never raised as failures, unless `--strict-epub` is set.

**[Markdown](https://daringfireball.net/projects/markdown/) deleted after a run** — intermediary Markdown is deleted when
`keep_markdown` is false. Already-converted files are never touched and only
`.md` files are removed — EPUBs/covers in the same `<stem>` folder survive.
Set `keep_markdown: true` to keep them.

**GUI output vs CLI subfolders** — identical: both namespace output by
source-relative subfolders, and the EPUB policy matches. Details:
[../dev/design.md](../dev/design.md) §Output layout.

## Performance

**OCR is slow on a shared-GPU desktop** — an always-on local LLM shares the
card's VRAM, so OCR runs under contention. On a 24 GB card leave **6–8 GB free**
for surya (peak 4.3–4.8 GB): keep the LLM's model + context + reserves
≤ 16–18 GB, and check `rocm-smi --showmeminfo vram` shows ≥ 6 GB free before
converting. Per-machine budget: [surya.md](surya.md) §4.1.

**VRAM too small, or the GPU better spent elsewhere** — don't fight over VRAM:
keep the big LLM on the CPU (llama-server, CPU/mmap) and run the OCR through
the vendor ggml backend — `SURYA_INFERENCE_BACKEND=llamacpp` with
`libggml-cuda.so` (NVIDIA) or `libggml-hip.so` (AMD). The split is validated on
an RX 7900 XTX: ~0.29 s/page on tail-class titles, EPUB clean — the CUDA laptop's CUDA
recipe's mechanism carries over to AMD. Measured numbers:
[benchmarking.md](benchmarking.md) §19. On Apple Silicon the MLX backend is the
per-machine choice instead — opt-in via `SURYA_INFERENCE_BACKEND=mlx` +
`SURYA_MLX_MODEL`; measured findings per Mac: [surya.md](surya.md) §7.

**Slower than expected — a stale `parallel` pin in settings.yml** — an explicit
`parallel` override wins over auto-detection, so a pin set on an old machine can
silently hold back a hardware upgrade. The CLI prints
`NOTE: settings.yml pins parallel=N but the detected hardware suggests M` —
remove the `parallel` key (or pass `--parallel`) to track hardware automatically.
Auto-derived values are never written to the file unless you override them.

**A settings key seems ignored — an unrecognized key in settings.yml** — a
typo'd key does nothing: unknown keys are dropped on load and erased on the
next save. The CLI prints `NOTE: settings.yml carries unrecognized key(s): …`
at startup — fix the typo or remove the key ([settings.md](settings.md)).

Throughput tuning and measured curves: [surya.md](surya.md) ·
[benchmarking.md](benchmarking.md).

## Common questions

**Where are the settings?** `~/.config/pdfs-to-epub/settings.yml`, shared by
the GUI and CLI. Precedence: CLI option > env var > `settings.yml` >
auto-detection ([settings.md](settings.md)).

**Where do my EPUBs go?** By default next to the source PDF; with an explicit
output folder, inside it (subfolders preserved). Details:
[../dev/design.md](../dev/design.md) §Output layout.

**Can I run the GUI and CLI at once?** One active run per output folder (a
second instance fails fast; dry-run unaffected); different folders may run
concurrently. Details: [../dev/design.md](../dev/design.md) §Running multiple instances.

**Which pages get OCR'd?** Pages with a good embedded text layer skip OCR
(born-digital fast path); `--force-ocr` OCRs every page. Details:
[../dev/design.md](../dev/design.md) §Born-digital fast path.

**How do I watch a run?** `pdfs-to-epub --watch <output_dir>` (live TUI) or the
GUI progress pane + log file. Details: [user-guide.md](user-guide.md).

**How do I get machine-readable results?** `--json` prints a JSON summary to
stdout (stdout stays clean for `[jq](https://jqlang.org)`). Details: [benchmarking.md](benchmarking.md).

**Is Windows supported?** Not yet — the pipeline is POSIX-only; the GUI
launcher prints an experimental banner ([README.md](../../README.md) §Platform
support).
