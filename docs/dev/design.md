# DESIGN — pdfs-to-epub pipeline

[toc]

**Author:** Vijay Mahrra — [https://github.com/vijinho](https://github.com/vijinho) — vijay@yoyo.org

The project consists of two implementations of the same pipeline:
- **CLI** (`pdfs-to-epub` console script, `pdfs_to_epub/cli.py`) — a Python entry point: [conda](https://docs.conda.io) activation, window-pausing, and background EPUB jobs. All pipeline orchestration lives in `pdfs_to_epub/pipeline.py` (shared with the GUI). `pdfs-to-epub.sh` is a thin Bash shim that activates the conda env and calls the console script (or `python3 -m pdfs_to_epub.cli` as a fallback); `pdfs-to-epub.sh --gui` is the unified GUI entry point — it delegates to `launch-gui.sh` (the flag may appear anywhere; remaining args are forwarded verbatim; dispatch precedes the shim's env scan, because `launch-gui.sh` resolves the env itself).
- **GUI** (`gui/` [PySide6](https://www.riverbankcomputing.com/software/pyside/) package; entry `pdfs-to-epub-gui.py` + `launch-gui.{sh,command,bat}`) — a desktop application. The package owns the widgets (`app.py`, `widgets.py`, `settings_panel.py`), the conversion thread (`worker.py`), themes (`themes.py`) and fonts (`fonts.py`); `pdfs-to-epub-gui.py` is a thin entry that imports the public names and launches the QApplication. The GUI ignores argv: CLI arguments passed via `pdfs-to-epub.sh --gui` / `launch-gui.sh` are merged into `settings.yml` by `pdfs_to_epub/gui_bridge.py` before the GUI launches (roadmap 23).

This document is written in plain English pseudo-code (no programming language).
Read the **Overview** first; the **Re-implementation guide** is the contract; the **Appendix** carries the full detail.

> **How to use this document** — Two rules govern every section:
> 1. **Human-readability first.** Plain words, short sentences, one concrete fact per line, tables for facts, code blocks for flows. No unexplained jargon, no dangling references.
> 2. **Re-implementability.** The document contains enough information — every option, default, threshold, timeout, file format, and failure mode — to rebuild the pipeline in any language without asking a human. Where behavior differs between the CLI and GUI, both are called out explicitly. The canonical user-facing flag reference is README.md §Usage; this document pins the defaults, thresholds, and failure modes.

---

## Contents

- [Overview](#overview)
- [Running multiple instances](#running-multiple-instances)
- [Re-implementation guide](#re-implementation-guide)
- [Appendix](#appendix--detailed-design)
  - [Versioning](#versioning) · [Linting & CI](#linting--ci) · [Hardware auto-detection](#hardware-auto-detection) · [OCR backend abstraction](#ocr-backend-abstraction) · [Born-digital fast path](#born-digital-fast-path) · [Platform dispatch](#platform-dispatch) · [Conda / surya_ocr detection](#conda--surya_ocr-detection) · [Requirements check](#requirements-check) · [Source and output resolution](#source-and-output-resolution) · [Per-PDF processing](#per-pdf-processing) · [Error handling](#error-handling) · [Output layout](#output-layout) · [Copy-back](#copy-back) · [CLI-specific design](#cli-specific-design-pdfs_to_epubcli-py) · [GUI-specific design](#gui-specific-design-gui-package) · [Implementation notes](#implementation-notes) · [Testing](#testing)

---

## Overview

**Goal:** Convert PDFs into [Markdown](https://daringfireball.net/projects/markdown/) + [EPUB3](https://www.w3.org/publishing/epub3/) books, fully automated.

**External tools:** `surya_ocr` ([Surya](https://github.com/datalab-to/surya) 2.5) → PDF → Markdown (OCR, via [llama.cpp](https://github.com/ggml-org/llama.cpp) + [ROCm](https://rocm.docs.amd.com)); `[pandoc](https://pandoc.org)` → Markdown → EPUB3; `[pypdfium2](https://pypdfium2.readthedocs.io)` → PDF metadata; `[epubcheck](https://github.com/w3c/epubcheck)` (optional) → EPUB validation; `conda` (optional) → env activation; `llama-server` (required by the surya backend at run time) → Surya 2.5 VLM.

**Key constraint:** EPUB is the only deliverable shown to the user; Markdown is intermediate.

**Design principle (2026-12-28): accuracy outranks speed.** When a trade-off arises between conversion fidelity and throughput, fidelity wins — e.g. boilerplate stripping (headers, footers, page numbers, running titles) on OCR'd and text-layered books is a first-class requirement, not an optimisation; structure beats raw text. Recorded from the roadmap triage (items 34/35 carry the acceptance gates); applies project-wide.

**The pipeline, in plain words:**

```
Start
  → read the CLI arguments (or launch the GUI)
  → activate the conda environment (if not already in the env)
  → detect hardware → fill in defaults
  → requirements check (yes/no per dependency)
  → resolve source + output folder
  → for each PDF, in sorted order:
      if non-empty, intact Markdown exists: skip OCR (CLI still rebuilds the EPUB; GUI skips entirely)
      else: OCR → Markdown → inject metadata → build EPUB
  → print summary
```

**Run-level shape (CLI): two-phase.** The per-PDF loop above is the book-level pipeline; at run level the CLI converts every book's Markdown first and launches every EPUB build at the drain — after all OCR completes. A long run's EPUB files therefore appear only at its end (mid-run the `converted` counter advances while `EPUBs built` sits at 0 — not a stall). The GUI instead hands off each book's EPUB build the moment its Markdown is final, overlapping the remaining books' OCR (roadmap 136). The CLI can opt into the same shape with `--epub-inline` (roadmap 150 — a worker-side bounded handoff ported from the GUI's; the default stays two-phase, accuracy-first). Canonical mechanism + counter semantics: §CLI-specific design — "Two-phase execution".

Both front ends process PDFs **in a bounded cross-PDF thread pool**: the CLI is semaphore-bound by `--jobs` (default 1, serial); the GUI by the `jobs` settings key (default 1, serial — roadmap 118; the settings panel exposes it as "Parallel books", which disables during a repair run — repair mode keeps its own knob and markdown repair stays serial under any value, roadmap 139). Both preserve dispatch order and drain results serially — the GUI worker mirrors `run_conversion`'s dispatch/drain shape, with one addition: each OCR worker hands its final Markdown to a bounded EPUB launch path the moment it is final (roadmap 136 — a producer/consumer handoff gated by the fixed `EPUB_BUILD_CONCURRENCY` semaphore; the CPU pandoc build overlaps the remaining books' OCR, restoring the pre-118 overlap the two-phase shape had lost; the drain keeps every counter, signal, and progress write on the QThread and falls back to a drain-time launch only when the handoff recorded no outcome). **PDFium serialization (B116):** PDFium — the C library pypdfium2 wraps — is not thread-safe: every pypdfium2 session in the process (the born-digital probe, the cover render, the consensus-gate render, the block-image extractor, and the metadata/page-count/page-height/structure probes) runs under one module-level re-entrant lock (`pdfs_to_epub/pdfium.py`), because concurrent worker threads inside PDFium — an in-flight probe racing an inline handoff's cover rasterisation — ended in a native heap abort (~20 s later; lazy libmalloc detection; faulthandler-pinned). The serialized surface is small (probes and renders — OCR itself is a subprocess), so cross-PDF parallelism costs almost nothing in wall time. The product of the two knobs (jobs × parallel) is the real GPU pressure — the count of concurrent OCR streams — and `hardware.oversubscription_warning` surfaces a soft notice at run start when it exceeds twice the `auto_parallel` tier budget (`hardware.ocr_stream_budget`; calibrated on the roadmap-119 A/B: jobs=2 stayed comfortable, jobs=4 stretched per-book durations) — surfaced, never clamped; the run proceeds regardless (roadmap 140). At the same seam, `benchlog.jobs_recommendation` surfaces a per-machine `jobs` recommendation when this machine's own benchmark history has measured at least two `jobs` variants on one corpus size and the current value is not the fastest (rows filtered to the exact hostname, wall times averaged over iterations within the most-frequent corpus — ties break to the smaller corpus; guidance, never a clamp, and the serial default stays regardless of the recommendation; roadmap 148). The window cap (`_wait_for_window`) reads a live count (`window_count` + already-dispatched jobs) so it blocks mid-dispatch.

**CLI vs GUI at a glance:**

| Aspect | CLI | GUI |
|--------|-----|-----|
| Output layout | See [Output layout](#output-layout) | See [Output layout](#output-layout) |
| EPUB job | Background process | Background process (worker thread) |
| Window pause | `wait_for_window` sleeps until the window next opens | Warning dialog (no sleep) |
| Crash-resume | `.progress.json` per output folder | Same file, same rule |
| Settings | Shared `settings.yml` (CLI reads for defaults; GUI edits + persists) | `settings.yml` |
| PDF discovery | Directory scan (recursive, sorted) | Drag & drop / folder selection |
| Error handling | `|| true` tolerant; failures logged | Signals emitted; failures logged |
| Intermediate files | `keep_markdown: false` deletes this run's Markdown | Same (checkbox, default keep ✅) |
| Benchmark history | `-b, --benchmark` flag appends history rows — one per completed file during the run and one for the whole run at the end (opt-in; roadmap 63) | `benchmark` settings key appends a row on completion (checkbox, default off) |
| File list / pause-resume | N/A | List widget (extended selection); Convert button toggles pause/resume (between files) |
| JSON output | `-J, --json` → machine-readable summary | N/A |

---

## Running multiple instances

Runs are guarded per output folder, not per machine (`pdfs_to_epub/run_lock.py`, a non-blocking flock on `<output_dir>/.run.lock` held for the whole run):

- **One active run per `<output_dir>`** — the second instance (CLI or GUI) fails fast with `Error: output folder is locked by another instance` (CLI exit 1, GUI aborts with a warning). `--dry-run` is not locked. Different output folders run concurrently (GUI + CLI, CLI + CLI) without conflict.
- **Run identity (roadmap 131)** — while held, `.run.lock` carries a one-line JSON record `{"pid", "started_at"}` (UTC): the holder's pid, so a watchdog identifies the primary CLI instead of pgrep-guessing among transient subprocess pids, and the pid doubles as a graceful-stop handle. `main()`'s `finally` releases on every return, so a clean exit REMOVES the file; a killed run leaves a stale record — check liveness with `kill -0 <pid>` before acting — a live pid means the run is still draining or the signal has not landed yet: follow the stop protocol (INT → bounded drain → TERM). Read it with `pdfs_to_epub.run_lock.read_run_identity(output_dir)` (None when absent, empty, or malformed — a legacy/empty lock reads as "no identifiable run").
- **Progress bookkeeping** (`.progress.json`) is already atomic and flocked, so resume/skip logic stays consistent across instances.
- **Not guarded:** cross-folder resource contention. Two instances on different folders each load the OCR models, doubling RAM/GPU; same-machine runs may OOM or thrash. [Calibre](https://calibre-ebook.com) adds are not deduplicated across instances.

---

## Re-implementation guide

Rebuilding this project in another language? The full contract — pipeline
contract, facade contract, owned files, external tool contracts, exit codes,
CLI options — lives in [docs/dev/reimplementation.md](reimplementation.md)
(split out 2026-12-29, docs refactor). The settings key list is mirrored
below (canonical: docs/user/settings.md — update both in the same commit).

**Full key list for `settings.yml`:** `running_hours_enabled` (bool, false), `start_hour`/`stop_hour` (0–23, 0/8), `parallel` (1–64, auto), `jobs` (1–64, 1 — cross-PDF parallelism: how many books the queue converts concurrently; the counterpart of the CLI `--jobs` flag — roadmap 118; the GUI worker dispatches through the semaphore-bound pool and the CLI-without-flag reads the key), `dpi` (50–1200, auto-detected 96/192), `output_dir` (string, empty = default), `allow_mount_output` (bool, false — accepts an explicitly named output under `/mnt`; the system-path check refuses any `/mnt` output by default, and the opt-in accepts a named mount/NAS output — the resolved path must stay inside `/mnt`, other system directories and the default `<source>/output` branch unchanged; the counterpart of the CLI `--allow-mount-output` flag — roadmap 133), `save_logs` (bool, false), `log_file` (string, empty), `keep_markdown` (bool, true), `lang` (string, "en" — feeds the EPUB front-matter/language tag only; a curated `metadata.opf` `dc:language` outranks the default for library books (B83); the surya backend has no language flag and ignores it for OCR), `calibre` (bool, false), `on_complete` (string, empty = disabled — user script path run after each EPUB build completes; receives the EPUB/Markdown/source paths as arguments, argv-list no shell, warn-only; item 41), `strict_epub` (bool, false), `preserve_folders` (bool, true — preserve source-relative layout in the output tree; false = flat `<output>/<stem>/<stem>.{md,epub}`), `benchmark` (bool, false — GUI: append one benchmark history row when the run completes; the CLI's `--benchmark` flag additionally records per-file rows during the run — roadmap 63 — the GUI does not), `ocr_backend` (string, "surya"), `max_hours` (number ≥ 0, 3.0 — per-book wall-time cap in hours; 0 disables it; the counterpart of the CLI `--max-hours` flag — roadmap 89/96; the GUI worker and the CLI-without-flag read it), `min_pages`/`max_pages` (int ≥ 0, empty = no bound — the discovery page-count band; the counterparts of `--min-pages`/`--max-pages` — roadmap 90/96), `max_size` ("auto" or int ≥ 0 MB, empty = no cap — the discovery file-size skip; the counterpart of `--max-size` — roadmap 91/96), `health_load_window_seconds` (number ≥ 0, 300.0 — the in-book health monitor's post-spawn load window in seconds; the B113 tolerance window — health failures inside it are tolerated while the sentinel is young (a cold start's model load); 0 disables the tolerance (the pre-B113 strict behaviour); applied at resolve_context — both frontends read it — roadmap 152), `copy_back_output` (string, empty = unset — the production EPUB root `--copy-back` merges into; the counterpart of the CLI `--copy-back-output` flag — roadmap 159; the CLI flag wins), `copy_back_library` (string, empty = unset — the library root copy-back merges into, merge keys are library-relative against it; the counterpart of `--copy-back-library` — roadmap 159), `copy_back_resolver` (path|match, empty = unset — the path default; how a done key maps to a library entry; the counterpart of `--copy-back-resolver` — roadmap 159), `copy_back_layout` (flat|foldered, empty = unset — the foldered default; the staged tree's layout; the counterpart of `--copy-back-layout` — roadmap 159), `theme` ("dark"/"light"), `font_sans`/`font_mono` (string, empty = default).

---

## Appendix — detailed design

### Decisions & bug refs

| Code | Meaning |
|------|---------|
| D1 | Platform abstraction (`pdfs_to_epub/platform.py`) |
| D3 | Shared orchestration layer (`window_hours.py`, `epub_jobs.py`, `conda.ensure_surya_env()`) |
| B15 | GUI cancel-between-files semantics (no mid-file abort) |

### Versioning

Semantic Versioning (`vMAJOR.MINOR.PATCH`); releases tagged on `main`; changes tracked in `CHANGELOG.md`. Full release process (script, gates, rollback): [docs/dev/releases.md](releases.md).

### Linting & CI

`[ruff](https://docs.astral.sh/ruff/)` (config in `pyproject.toml`) enforces style/imports/bug-pattern rules. The CI `test` job: `pip-audit -r requirements-lock.txt`, installs from the lockfile (`pip install -r requirements-lock.txt && pip install -e . --no-deps` + `.[dev]`), then ruff, [mypy](https://mypy-lang.org/), and [pytest](https://docs.pytest.org/) with a coverage floor. [mypy](https://mypy-lang.org/) checks the `pdfs_to_epub/` modules under its strict flag set (roadmap 117 — an explicit per-module override in `pyproject.toml`; the `strict = true` bundle inside an override leaks to every module, so the flags are listed explicitly); the GUI package stays lenient (PySide6 runtime-shorthand enums) and `ignore_missing_imports` stays global for third-party stubs. The `epub-conformance` job runs `pytest -m integration` against the toolchain pinned in `environment.lock` (pandoc/epubcheck versions derived from the lockfile — B26: apt drift broke this once). The `setup-contract` job (roadmap 29) builds a fresh venv, installs via the command documented in CONTRIBUTING.md — the extras are read from the docs at runtime, never hardcoded — and runs the hermetic suite: docs drift fails the job instead of a later audit (the `.[dev]`-alone collection failure lesson). The install reuses a pip cache keyed on `pyproject.toml` (roadmap 142 — install-only saving; the suite runs in full). Release gating (release.sh) additionally runs the integration suite and watches CI green before tagging.

### Hardware auto-detection

Detected via: CPU cores and RAM (Linux: cgroup v2 `cpu.max` / `memory.max` or v1 `cpu.cfs_quota_us` / `memory.limit_in_bytes` when the process is inside a constrained cgroup, falling back to host core count and `/proc/meminfo`; macOS: `sysctl hw.memsize`; CPU model: `/proc/cpuinfo` on Linux, `sysctl machdep.cpu.brand_string` on macOS — B27), GPU memory (NVIDIA/AMD monitoring tools; Apple Silicon: `system_profiler SPDisplaysDataType` for the chip name — vendor `apple`, e.g. "Apple M1 Pro" — and unified memory reported as the VRAM approximation, roadmap 32; documented in docs/user/surya.md §5).

**Accelerator state (NPU / [MLX](https://github.com/ml-explore/mlx) — report-only):** `hardware.detect_npu()` (Linux: ACPI device ids for known NPUs — AMD XDNA "Ryzen AI" = `AMDI0050` — then `/dev/accelN` char devices in the Linux accel subsystem; macOS: the Apple Neural Engine has no cheap userspace probe → None) and `hardware.detect_mlx()` (import check for `mlx_vlm` — surya's experimental MLX backend, opt-in via `SURYA_INFERENCE_BACKEND=mlx` + `SURYA_MLX_MODEL`; docs/user/surya.md §7) feed `detect_hardware()`, the benchmark `hw` fingerprint (`benchlog.fingerprint()`), and the `--info` table (NPU/MLX lines). Neither is on the inference path today — the NPU probe is reserved for a future backend; MLX is machine-class-conditional (docs/user/surya.md §7), which is why it reports rather than switches the backend default. The GPU-not-enabled warning (`cli._gpu_not_enabled_warning`) appends their state so the "CPU will be used for inference" claim covers every accelerator path — an installed MLX stack is a real GPU path on Apple Silicon even when the ggml backend lib is missing. A second report-only warning (`cli._mlx_not_active_warning`) closes the GPU-*enabled* gap: on Apple Silicon with MLX installed but not opted in (`SURYA_INFERENCE_BACKEND` != mlx) it nudges toward the opt-in (warn, never blocks; the disabled case stays owned by the GPU-not-enabled warning). A third report-only warning (`cli._stale_parallel_warning`, fed by
`settings.explicit_parallel()`) nudges when settings.yml pins `parallel` at most
half the hardware-suggested value — the pin is deliberate intent (auto-derived
values are stripped on save, `_strip_auto_derived`), but it can go stale after a
hardware change; a CLI `--parallel` or `SURYA_INFERENCE_PARALLEL` override on the
same run silences it (warn-only, never blocks). User-facing: docs/user/troubleshooting.md
documents the warnings. A fourth report-only warning (`cli._unknown_keys_warning`,
fed by `settings.unknown_keys()`) names the settings.yml keys the schema doesn't
recognize — they are dropped on load (`validate_settings`) and erased on the next
save, so a typo'd key would otherwise do nothing silently (roadmap 114; warn-only,
never blocks). Internal keys (`settings.INTERNAL_KEYS` — the stamp-only
`_version`) are recognized, never named (roadmap 134 — every migrated file
carries the stamp, so naming it was churn on every run); `save_settings`
carries internal keys over from the existing file, so the stamp survives the
GUI's write path (`migrate_settings` owns stamping).

**Auto-detected defaults** (only when not set by the CLI/env var):

| Parameter | Threshold | Value |
|-----------|-----------|-------|
| `SURYA_INFERENCE_PARALLEL` | ≥ 20 GB VRAM | 8 |
| | ≥ 12 GB VRAM | 6 |
| | ≥ 8 GB VRAM | 4 |
| | ≥ 4 GB VRAM | 2 |
| | < 4 GB VRAM | 1 |
| | no VRAM probe, macOS (fallback — Apple Silicon reports unified memory as VRAM, so this row is probe-failure only) | 1 (≤ 9 cores) / 5 (10 cores) / 3 (≥ 11 cores) |
| | no GPU, other CPU-only | the smaller of (CPU cores, 4), RAM-scaled (< 2 GB → 1, < 8 GB → 2) |
| `IMAGE_DPI_HIGHRES` | ≥ 16 GB VRAM (Apple Silicon unified memory counts as VRAM), or macOS fallback with ≥ 24 GB RAM | 192 |
| | otherwise | 96 |
| `OMP_NUM_THREADS` / `MKL_NUM_THREADS` / `OPENBLAS_NUM_THREADS` | — | all cores |

Explicit CLI options, settings, and existing environment variables take precedence.

**Rule:** `cli.py` defaults `--parallel` to 0 = auto; it never overrides the table above with fixed numbers. `hardware.auto_parallel()` / `hardware_json()` (`--detect`, verify report) return and report the same values; the live conversion path (`pipeline.py` `run_pipeline`, standalone `surya_worker.py` main()) routes auto-defaults through the same helpers. Machine-specific tuning per GPU class: [docs/user/surya.md](../user/surya.md).

### OCR backend abstraction

The pipeline never calls `surya_ocr` (or any other OCR engine) directly.
It resolves an `OCRBackend` from the factory in `pdfs_to_epub/ocr.py` and calls
`backend.run(...)`. Resolution order: `settings.yml` `ocr_backend` key > `surya` (default). Unknown names fail fast
with a clear error (exit 2).

`ocr.py` exposes the interface (`is_available()`, `run(pdf, output_dir, *,
parallel, dpi, cpu_cores, keep_alive, progress_cb, lang, page_range, force_ocr)`),
a registry (`register_backend` / `get_backend` / `available_backends`), and the
named factory. Built-in backend: `surya` (`surya_worker.py`, `SuryaBackend`) — owns
the `SURYA_INFERENCE_*`/`IMAGE_DPI_HIGHRES` env vars (values are parsed with `int()` guarded — an unparsable value warns and falls back to auto instead of crashing), the `surya_ocr` command, results.json parsing, Markdown generation, the `<out>/<stem>/<stem>.md` layout, a bounded timeout (on expiry the process group is killed via `killpg` and stdout is drained before `wait`), and the
conda-env lookup. Adding a new engine = one new backend class +
one `register_backend` call — settings validation is automatic (`_parse_backend`
checks `available_backends()`), so pipeline/CLI/GUI code stays unchanged.

**Language handling (roadmap 19, verified 2026-12-28):** `lang` rides the
`OCRBackend.run` interface, but the surya backend never forwards it to
`surya_ocr` — the CLI has no language flag, and Surya 2.5 auto-detects the
document language (90+ languages). The pipeline does not even pass `lang` to
`backend.run`: it flows from CLI/GUI settings into `StageContext.lang` and
thence to `metadata.inject_metadata` — the EPUB front matter only. Verified on
the English EcoFlow STREAM sample (`samples/EcoFlow STREAM Microinverter_*.pdf`,
23 pages): forced OCR (`--force-ocr`) produced correct English throughout
(0 low-confidence blocks of 222; spec tables intact), and on the default path
all 23 pages take the text layer (§Born-digital fast path) — OCR, and hence
language detection, is skipped entirely for born-digital PDFs. No per-PDF
language override was warranted; add one only for a backend that accepts a
language flag (the surya backend accepts none).

### Born-digital fast path

Digital-native PDFs carry an embedded text layer; OCRing them pays full
inference cost for text that is already exact. Before OCR, the surya backend
(`surya_worker.run_surya_single`, via `pdfs_to_epub/textlayer.py`) decides
**per page** — hybrid PDFs are supported:

- **Probe** (`textlayer.probe_pages`): each page is measured with pypdfium2
  (lazy import — the optional `metadata` extra) for extracted character count,
  image coverage (sum of image-object bounds areas / page area), and a
  text-invisibility flag — the share of sampled characters whose text object
  renders invisibly (PDF render mode 3). An invisible text layer is the
  signature of an OCR overlay stamped over a scan (born-digital text paints;
  render mode 0 fill / 1 stroke), so it is the provenance signal that keeps a
  machine-generated layer from masquerading as born-digital (roadmap 44 / B44).
- **Threshold** (`textlayer.classify_page`): a page uses the text layer only
  when its text layer is visible (not an invisible OCR overlay), it has at
  least `MIN_CHARS_PER_PAGE` (200) characters, **and** image coverage is at or
  below `MAX_IMAGE_COVERAGE` (0.75); everything else goes to OCR. An invisible
  text layer is demoted to OCR regardless of character count. A page
  classified as text whose extraction then fails or comes back empty is demoted
  to OCR.
- **Execution**: text-layer pages contribute structure-aware Markdown —
  headings, lists, and best-effort tables derived from pypdfium2 text-object
  spans (font family/weight, effective size, bounds). Implementation
  (`pdfs_to_epub/structure.py`, roadmap 34):
  - **Boilerplate stripping** — page-number and repeated-header/footer
    lines are removed. Hardened in roadmap 49: decorated folios ("— 53 —",
    "[69]") have their decoration stripped before the page-number match, and
    repetition is keyed on a normalised fingerprint (digit runs masked,
    letter-spaced tokens collapsed) so varying running headers and
    letter-spaced headers are caught. Masked-only matches require the line's
    own top/bottom band, so mid-page content whose digits carry meaning
    survives; a heading-sized first line is preserved as the chapter's title
    ([Guiprep](https://github.com/DistributedProofreaders/guiprep)).
  - **Gap-driven line joining** (roadmap 50) — a space goes between
    consecutive text-object spans only where the horizontal gap exceeds the
    line's adaptive threshold. Glyph-level OCR layers (median stripped span
    length ≤ 2) find the threshold per line by gap clustering; word-level
    layers join above a fixed minimum (TeX tight justification at 0.147 em
    stays spaced); deep overlaps are stacked duplicate copies and are spaced;
    typographically tracked headers re-join. This replaced the flat
    `" ".join`, which re-spaced every glyph of a glyph-level layer
    (letter-spacing artefacts).
  - **Column-first reading order** (roadmap 51) — margin notes and multi-column
    pages stop interleaving. The page's x-projection (span intervals merged,
    wide spans excluded so a running header cannot hide the split) is checked
    for a gutter at/above the column floor (`max(COLUMN_GUTTER_MIN_EM × body,
    COLUMN_GUTTER_MIN_PT)`); a candidate gutter passes the MDPI adjacency test
    (both sides carry ≥ `COLUMN_MIN_SIDE_SPANS` spans, their vertical bands
    overlap by ≥ `COLUMN_SIDE_OVERLAP_MIN` of the smaller, combined width
    ≥ `COLUMN_WIDTH_SHARE_MIN` of the page) and splits the page into column
    bands (recursing, ≤ `COLUMN_MAX_DEPTH`). The bands are read column-first
    (EB-387: head → left band → … → spanning tail/foot — a full-width span
    above the band content is the head, below is the tail; the shared
    grouping helper assembles each band). Calibration 2026-12-29 on the two
    audited failures: Spanish Constitution p23 (body column + right margin
    notes, 11 pt gutter = 1.47 em of body — the notes now group after the
    body instead of scattering into it) and Hardware Maintenance Manual TOC
    p3 (two 226 pt columns, 29 pt gutter = 3.2 em — entries no longer merge
    across columns). Table pages keep the single-pass grouping — column-first
    would split aligned rows apart (the existing table groups make that
    call). Verified: 4/6 samples byte-identical, the 2 differing samples are
    genuine multi-zone pages the old code interleaved (cover + TOC, feature
    bullets + spec callouts); 10 new tests in `tests/test_structure.py`.
    All thresholds register in `THRESHOLDS`.
  - **Optional enhancement** — [pymupdf4llm](https://pymupdf.readthedocs.io/pymupdf4llm/) (AGPL, optional `structure`
    extra, never required) produces the Markdown directly when installed and
    skips the baseline; the extra is absent from the lockfile and the
    contributor install line.
  - **Fallback** — pages the structured path misses fall back to the flat
    text layer (`textlayer.extract_text`), so the worst case equals the
    pre-item-34 behaviour.
  - **OCR scope** — OCR runs only on the remaining pages (`surya_ocr
    --page_range` restricted to them, intersected with any caller
    page-range restriction).
  - **Output** — the merged Markdown is written in document order — same
    `<out>/<stem>/<stem>.md` layout, same quality report.
- **Override**: `--force-ocr` (CLI) skips the decision and OCRs every page.
- **Fallbacks**: pypdfium2 absent, an unreadable PDF, or a failed probe all
  mean full OCR — the fast path only ever removes work, never adds it. An
  all-text PDF needs no OCR run at all (surya_ocr is never invoked).
- **Recording**: the chosen mode per page rides in `quality.json` —
  `page_modes` (`[{page, mode}]`, mode `"text"` or `"ocr"`) and `mode_summary`
  (`{"text": n, "ocr": m}`); see the Quality report below.

The GUI gets the fast path automatically (same backend, `force_ocr` defaults
off); the override flag is CLI-only.

**Structure-extraction acceptance measurement (roadmap 34, 2026-12-28).** The
gate required heading/table fidelity and residual stray fragments on real
samples including a fully-OCR'd book. Measured on the AMD host's corpus (all four
samples are born-digital; **no fully-OCR'd book exists in any fleet corpus** —
the OCR'd-layer degradation is pinned hermetically instead:
`tests/test_structure.py::test_uniform_layer_fabricates_no_headings` proves a
uniform-font text layer fabricates no headings). Baseline path (what ships by
default), text-layer pages only: EcoFlow STREAM manual (23 p) — 92% of flat
characters retained, H1×4/H2×11, 12 bare-number list items, 3 table rows;
A-9050 amplifier manual (29 p) — 96%, H1×3/H2×43/H3×24, 147 list items, 3
table rows; ONKYO A-9030 datasheet (2 p) — 96%, H1×1/H2×1, 6 list items;
SN10HR1B datasheet (2 p) — 100%, H1×1/H2×2. Retention loss is exactly the
stripped boilerplate (page numbers, repeated footers) — the intended trade.
Residual single-word lines (stray-fragment proxy): 0–13 per document, mostly
legitimate single-word section labels ("Contents", "Caution") plus a few
wrapped-line fragments — no regression against flat text (which carries the
same fragments unstructured). The optional pymupdf4llm enhancement was verified
with the real extra installed (all pages produced on both manuals). Ship:
**yes** — the structured path improves coherence (headings/lists/boilerplate
stripped) at 92–100% text retention; [MinerU](https://github.com/opendatalab/MinerU) stays a future comparison point.
Pinned by `tests/test_structure.py` (39 tests — heading tiers, list markers,
boilerplate, paragraph joining, tables, enhancement + fallback contract,
run_surya_single integration; column/margin reading order (roadmap 51);
hand-written PDFs via make_pdf's lines).

### Platform dispatch

All OS-specific behavior routes through `pdfs_to_epub/platform.py` (D1):

- `detect_platform()` — sys.platform first (`linux`/`darwin`/`win32`), then
  `os.uname().sysname` for FreeBSD (`sys.platform == "freebsd"` is not
  guaranteed). Returns `linux` / `macos` / `windows` / `freebsd` / `unknown`.
- `locate_conda_sh()` / `activate_conda_cmd()` — conda.sh discovery + the bash
  activation command spec (Linux/macOS; delegates to `conda.py`).
- `locate_tool(name)` — PATH lookup (Linux/macOS; Windows/FreeBSD raise
  `UnsupportedPlatformError`).
- `gpu_mib()` / `total_memory_mib()` — Linux delegates to `hardware.py`
  probes (nvidia-smi/rocm-smi/amdsmi, /proc); `total_memory_mib()` delegates on
  macOS too (`hardware.detect_ram_mb` → `sysctl hw.memsize`, B27); `gpu_mib()`
  macOS uses nvidia-smi / system_profiler. Windows/FreeBSD stubs raise.
- `launcher_name()` / `launcher_command()` — per-platform `launch-gui`
  invocation (`.sh` Linux/FreeBSD, `.command` macOS, `.bat` Windows).

Call sites (`cli.py` report, `verify.py` restore hints) import from
platform.py; they never read `sys.platform` directly. Linux behavior is
byte-identical to the pre-shim code. Non-Linux backends are experimental.

### Conda / surya_ocr detection

If `surya_ocr` is not found in the PATH:

1. Search for the conda activation script in the usual conda install folders (`~/miniconda3`, `~/anaconda3`, `~/miniforge3`, `~/mambaforge`, `~/.conda/etc/profile.d/`).
2. Fallback: derive the path from `conda info --base`.
Both `conda info --base` probes and the bash activation attempt are bounded with timeouts (see Implementation notes) — a hung conda is treated as conda-not-found, never as a hang.
3. Source the activation script, then activate the `pdfs-to-epub` environment.
4. If activation fails or `surya_ocr` is still missing, warn and continue.

The **CLI** activates in a subprocess and prepends the env's `bin` to PATH (conda activation cannot persist across processes). The **GUI** resolves `surya_ocr`'s absolute path via a PATH lookup or a scan of the conda env paths. The launchers (`launch-gui.sh`, `pdfs-to-epub.sh`) resolve the same env via `scripts/lib/env.sh` and create + populate it when missing (see [docs/user/conda-env-setup.md](../user/conda-env-setup.md) §Launcher behavior).

### Requirements check

`--setup` / `--check` print `yes`/`no` (or ok/missing) for each dependency and do not abort. Classification as implemented in `cli.py` `_setup_report()`:

| Required | Optional |
|----------|----------|
| `surya_ocr` | `pypdfium2` (metadata + covers) |
| `pandoc` | `epubcheck` (validation) |
| `python3` | `conda` (env activation) |
| — | `llama-server` (VLM for Surya 2.5) |

`llama-server` is classified optional (the environment check passes without it), but the surya backend needs it at run time — OCR fails without it. The report also includes the hardware summary (cores/RAM/GPU/VRAM, best-effort).

Both reports also carry the project's own version via `cli._version()` — the one canonical derivation (roadmap 33): the body lives in `version()` in `pdfs_to_epub/version.py` (moved out of cli.py in the cohesion pass — `cli._version()` delegates to it, passing cli's own repo-root and subprocess seams so its unit tests' patches keep working unchanged; the GUI worker and bench.py import `version()` directly instead of the whole CLI module), shared with the CLI banner (`--version`) and the benchlog rows (CLI `--benchmark`, `bench.py`, GUI worker): a dev checkout (`.git` beside the package) reports `git describe --tags --always`, because an editable install's dist metadata can be stale (observed: a 3.3.1 dist-info on a v3.5.0+11 checkout); an installed dist reports `importlib.metadata`; each branch falls through to the other on failure, then to `"unknown"`. `--check` leads with a `pdfs-to-epub <version>` line; `--setup` includes the version as its first human line and a `version` key in the JSON report.

The `--check` conda-env probe (`verify.probe_missing`) classifies the env by availability, not just activity: the launchers exec the env python directly (no `conda activate`), so `CONDA_DEFAULT_ENV` is unset even on a healthy machine — the env is then reported `[INFO] conda_env — available (not active)` instead of `missing` (roadmap 24). `--setup` and `--verify` are unaffected.

### Source and output resolution

| Source type | Behavior |
|---|---|
| Single PDF file | Uses its parent folder |
| Directory | Recursive scan for `*.pdf` |
| Explicit output folder | Markdown/EPUB → `<output>/...` (see [Output layout](#output-layout)) |
| No output folder | Markdown → `<source>/output/...`; EPUB → next to source PDF (see [Output layout](#output-layout)) |

Output resolution refuses system paths (`pipeline.resolve_output_dir` /
`_is_system`): `/` outright, anything under `/mnt` (external storage), and
the `SYSTEM_DIRS` tree — with a workspace exception for `src` ancestors
(`~/src`, `/usr/local/src` mark a workspace tree, not a system path). The
`allow_mount_output` settings key (counterpart: the CLI `--allow-mount-output`
flag — standard precedence) opts an explicitly named output under `/mnt` out
of the refusal: the resolved path must still sit inside `/mnt` (a symlink
inside the mount that escapes to a system directory is still refused), and
the default `<source>/output` branch keeps its unconditional refusal — the
opt-in covers named outputs only (roadmap 133).

### Per-PDF processing

For each PDF (sorted by path):

```
compute base = the filename without its extension
compute rel_path = the PDF's path relative to the source folder
compute output_dir = <output_dir or <source>/output>
compute md_file = output_dir / <rel> / base / base.md   # <rel> = source subfolder, empty when flat
compute epub_file = <folder of the PDF> / base.epub
  (or: output_dir / <rel> / base / base.epub if an explicit output folder is given)

# CLI / GUI layouts are identical — see [Output layout](#output-layout)

if non-empty, intact Markdown file exists and EPUB missing/failed:
  # OCR skipped — re-run just the EPUB stage (CLI and GUI)
elif non-empty, intact Markdown file exists:
  skip count += 1
  # integrity (roadmap 123): the Markdown must decode as UTF-8 and the EPUB
  # zip must open with a readable OPF — a truncated deliverable reads as
  # missing (progress.resume_existence); see the resume logic below.
else:
  run OCR (surya_ocr) on the PDF — per-page born-digital decision first
  (see [Born-digital fast path](#born-digital-fast-path)), output to the output folder
  if Markdown file exists:
    converted count += 1
    inject PDF metadata into the Markdown
    build the EPUB
  else:
    log a warning
```

**Metadata injection** (`pdfs_to_epub/metadata.py`):
- Reads the PDF's metadata via the PDF library. In Calibre libraries, the `metadata.opf` beside the PDF (standard OPF XML — stdlib parsing, no new dependency) outranks the PDF's embedded dict for `title`, `author`, `date`, and `language`: `read_calibre_opf` takes `dc:title`, `dc:creator` (multiple creators join with ", "; `dc:contributor` carries the calibre backer role, not people), the curated `dc:date` truncated to ISO, and `dc:language` (B83 — the book's own library metadata feeds the EPUB language tag). Best-effort — absent/unparseable OPF or non-Calibre folders fall back to the PDF-only chain unchanged. The merge happens in `inject_metadata_for` (the pipeline path — it has the PDF path; `inject_metadata` only sees the Markdown, whose parent is the output folder) and again in `front_matter_for` (the standalone path).
- Constructs a YAML front matter (serialized with `yaml.safe_dump` — injection-safe): `title`, `author`, `subject`, `creator`, `date`, `lang`.
- Prepends the YAML to the Markdown file if it is not already present.
- Title falls back: OPF/PDF metadata title → first Markdown heading → filename stem → "Untitled".
- Date: curated OPF date → any date already merged into the metadata dict → CreationDate/ModDate when parseable → today. `extract_pdf_meta` keeps every key lowercased (incl. creationdate/moddate) so the date path is live; `front_matter_for`/`inject_metadata` filter author/subject/creator and skip empty fields. `inject_metadata` writes the `meta.json` sidecar only when it actually prepends front matter.
- Lang (B83): an explicitly supplied lang (anything other than the corpus default "en") outranks auto-detection per the precedence chain (CLI > env > settings > auto-detect); otherwise the curated OPF `dc:language` is the source (read through the merged dict, so it also arrives via `inject_metadata_for`'s OPF merge when the Markdown sits beside no OPF); absent → "en". Normalized through `clean_lang`. The tag is always written into the front matter, so pandoc never falls back to the host locale — measured: LANG unset → `xml:lang="en-US"` (valid), `LANG=C` → `xml:lang="C"` (invalid RFC 5646, OPF-092 ERROR under epubcheck 5.4.0 strict).
- Era-aware gate bypass (roadmap 57): `publication_year` reads the curated OPF date (wins) with the PDF embedded date as a best-effort fallback proxy (a scan's CreationDate is the scan date, so it can only under-detect); `is_archaic_era` returns True when the year is strictly below `ARCHAIC_CUTOFF_YEAR` (1826 — the measured cliff, docs/agents/editor.md §Archaic English). `surya_worker` computes it once per book and passes `archaic` into the quality-rule payloads, suppressing the era-sensitive gates (the dictionary-hit demotion and the book word-form flag) for pre-1826 books; the cutoff registers in `THRESHOLDS`. Best-effort — no/undecidable date means the standard gates apply; detection never raises.

**Cover extraction** (`pdfs_to_epub/cover.py`, B3): renders the first page of the source PDF to `cover-<stem>.png` next to the Markdown, via pypdfium2 with a hand-written PNG writer (no PIL/numpy dependency; scanline filter 0 + zlib, BGR→RGB swap). Default DPI: `constants.COVER_DPI`. Never raises — any failure returns `None` and the EPUB proceeds without a cover. The cover is embedded through pandoc `cover-image` metadata (EPUB3).

**Quality report** (`surya_worker.quality_report`, B2): aggregates per-block OCR confidence from results.json into `quality.json` written next to the Markdown (threshold 0.80): total blocks, low-confidence count, and the low-confidence block list (page + bbox + reading order + label + confidence). Feeds QA reporting — flags bad scans for re-scanning. The born-digital fast path additionally records the per-page source in the same file (`page_modes` + `mode_summary` — see [Born-digital fast path](#born-digital-fast-path)).

**Quality-rules harness** (`pdfs_to_epub/quality_rules.py`, roadmap 55): the shared shape of the quality chain — roadmap 45 (per-page score), 46 (agreement cross-check), 47 (book-level OCRQA + reprocessing gate) and 48 (LM post-correction) all compute a signal → compare a threshold → record in quality.json → demote/flag, and become thin rules on this harness instead of four parallel mechanisms. Roadmap 57 (era-aware gate bypass) is not a separate rule — it adjusts the 45/47 gates for pre-1826 books via an `archaic` payload flag, single-sourced from `metadata.ARCHAIC_CUTOFF_YEAR` (registered in `THRESHOLDS`). `Finding` (name, score, verdict, detail); `QualityRule` protocol (`check(payload) -> Finding | None`, best-effort — returning None or raising never fails the conversion); `evaluate` (collects findings in rule order, a raising rule is logged and skipped); `merge_findings` (appends findings to the `rules` list alongside `page_modes`/`mode_summary`/`consensus`/`layout` — multiple rules contribute in run order). `THRESHOLDS` is the consolidated threshold registry — the single documented home for the chain's thresholds; existing constants stay single-sourced in their owning modules (textlayer's provenance gate, structure's join/boilerplate constants, the consensus confidence floor) and are referenced, never copied; new thresholds from 45/46/47 register here when they land. Pinned by `tests/test_quality_rules.py` (hermetic).

**Text-layer quality gate** (`pdfs_to_epub/text_quality.py`, roadmap 45 — the first rule on the harness): before a born-digital text layer is trusted, each text page is scored with cheap intrinsic checks (community: codeandproof/docslurp) — U+FFFD/encoding-damage ratio, dictionary hit rate on 4+ char words against the bundled top-10k English frequency list (`data/english_10k.txt`, ~70 KB), spacing/joining artifact rates (short- and long-token shares), and character density (alphabetic ratio). `TextLayerRule` runs in `surya_worker` right after text-layer extraction: a page with U+FFFD above 10% (garbled) or a dictionary hit rate below 0.6 on a decidable page (≥ 20 4+ char words) is demoted to OCR — both signals make the page unreadable, and re-OCR is the fidelity-preserving fallback; 2–10% U+FFFD and artifact/density deviations are recorded as flags, never demoted (the artifact thresholds are starting points, calibrated when item 47 lands). Per-page scores record in `quality.json` under `text_scores`; the book-level finding (pass fraction, worst verdict, demoted/flagged page lists) rides in `rules`. All thresholds register in `THRESHOLDS`. Measured margin: the calibration-scan layer hits 0.64–0.82 dictionary rate across 15 pages — all pass; damaged layers fall well below 0.6. A missing vocabulary file degrades to no dictionary gate (the other metrics still score). Era-aware (roadmap 57): a book published before the archaic-vocabulary cliff (`metadata.ARCHAIC_CUTOFF_YEAR`, 1826) under-scores against the modern reference, so `surya_worker` passes an `archaic` payload flag into the rule — the dictionary-hit gate is suppressed for such books (the U+FFFD encoding-damage gate is era-independent and still demotes). Pinned by `tests/test_text_quality.py` (hermetic).

**Sampled agreement cross-check** (`pdfs_to_epub/agreement.py`, roadmap 46 — the trust decision for text layers): the render-mode provenance label (item 44) cannot separate a good layer from a poor one — the docsapi measurement behind this item found good layers hold 100% of words while poor ones average 93.4% (worst page 67.8%), yet the label is identical across both. `AgreementRule` re-OCRs a sample of pages and compares: K=8 pages spread evenly across the layer-carrying pages (text-mode and item-44 invisible), each rendered at low DPI (150) and transcribed through the consensus Tesseract machinery (`consensus.tesseract_transcribe`), scored as distinct-word-set Jaccard against the existing layer (letter-only word forms — `text_quality.WORD_FORM_RE`, the shared normalisation unit lifted from book_quality). Per-page scores record in `quality.json` under `agreement_scores`; the book-level finding (mean agreement) rides in `rules`. **Provenance is not destiny** (item-44 refinement): an invisible layer at/above the 0.95 trust bar is rescued to text mode, skipping its OCR cost; below the 0.90 re-OCR bar the page is demoted to OCR; 0.90–0.95 flags for review. A book-level mean below 0.90 (FAIL) joins the run's reprocessing queue (reason `agreement-fail`). Thresholds calibrated 2026-12-29 by the dense-scan layer-vs-OCR pilot (benchmarking.md §17): a good invisible layer measured 95.9% distinct-word-set Jaccard against fresh surya OCR with comparable artifact rates — the trust bar sits at 0.95, the re-OCR bar at 0.90. All thresholds register in `THRESHOLDS`. Best-effort: an undecidable book (no layer pages, every transcribe failing, absent Tesseract binary) yields no finding and the item-44/45 decisions stand. Pinned by `tests/test_agreement.py` (injected transcribe seam — hermetic).

**Book-level quality gate** (`pdfs_to_epub/book_quality.py`, roadmap 47 — the QA gate answering "is this run's output acceptable?"): the finished Markdown is scored Impresso-style (OCRQA) — the proportion of DISTINCT word forms found in the reference vocabulary after normalising case/punctuation/digits (distinct forms so function words don't dominate a damaged text's fragment explosion), plus item 45's artifact metrics as diagnostics. The British Library study's lesson drives the design: character accuracy misleads; word and significant-word accuracy matter. `BookQualityRule` runs on the harness after the Markdown is written: score = the word-form ratio, PASS at/above 0.5, FLAG below — books below the threshold flag in quality.json (`rules`) and join the run's reprocessing queue (`<output_dir>/.reprocess.jsonl`), which item 48 (LM correction) and full-OCR reprocessing consume; flags are advisory (they never auto-re-run the conversion). Vocabulary (the roadmap 47 decision point, decided at Implement): the bundled top-10k English frequency list — single-sourced with item 45's gate, deterministic across the fleet, no new dependency; non-English books score low against the English reference and flag (advisory only). Threshold calibrated 2026-12-29: healthy text-layer books measure 0.67–0.68 distinct-form ratio against the reference (a dense scan, a word-level-layer book); a 40%-corrupted variant drops to 0.245; 0.5 sits safely between. Books with fewer than 100 distinct forms are undecidable (no finding). Era-aware (roadmap 57): for an archaic book (pre-1826 publication date, `metadata.is_archaic_era`) the word-form ratio is advisory — it records but never flags (verdict forced PASS, detail notes the era), because archaic vocabulary under-scores against the modern reference. Pinned by `tests/test_book_quality.py` (hermetic).

**Corpus verifier** (`pdfs_to_epub/corpus_verify.py`, roadmap 58 — read-only post-run QA audit over converted EPUBs): the quality chain scores the conversion as it runs (items 45/46/47) and strict-epub validates at build time — neither audits the finished deliverable after the fact. `verify_epub` re-audits each EPUB with the magazine-refresh verify pattern (history.md Ch 8): epubcheck strict (ERROR/FATAL lines become findings; an absent binary records "unavailable" and skips), the title-page date vs the curated date (full ISO dates on the first spine document against the OPF `dc:date` — the magazine's failure mode was a title page carrying the add date instead of the issue's own; undecidable when either side is dateless), literal `*...*` emphasis residue left as plain text, the artifact scan (U+FFFD replacement characters, page-span anchors leaked into headings, unclosed/malformed tags via a strict XML parse of each content document), and image references that must resolve to files inside the archive. `audit_corpus` walks a directory's `*.epub` files, writes one record per book to `.corpus-verify.jsonl` (hidden, beside the audit root — the `.progress.json` convention), and returns the summary; `verify_epub` never raises (a corrupt zip is a finding). CLI: `--corpus-verify [DIR]` is an early-exit report mode — DIR defaults to the output dir, else the source dir, else the working directory (mirroring `epub_path_for`'s placement rules) — exit 0 clean / 1 findings / 2 usage error (bad directory, no EPUBs found) for triage; `--json` emits the summary. CLI-only — the GUI bridge reports it ignored. Findings are advisory (triage input), never gates; the audit writes nothing to the audited tree except the JSONL. Pinned by `tests/test_corpus_verify.py` (hermetic — zipfile fixtures, epubcheck probe monkeypatched).

**LM post-correction** (`pdfs_to_epub/lm_correction.py`, roadmap 48 — opt-in via `--lm-correct`): the reprocessing queue's designed consumer — flagged books get a small local LM repair pass, never polish. After the conversion loop and the EPUB stage, the queue (`.reprocess.jsonl` — items 46/47 flags, plus the repair-mode triage's needs-reconversion records, reason `repair-triage`, roadmap 80) is deduplicated by source and each book's Markdown is corrected chunk-by-chunk (paragraphs atomic, `LM_CHUNK_MAX_CHARS` 4000 chars) through an injected `generate` callable under the fidelity-restoration prompt (repair fused words, broken spacing, garbled fragments; never change the author's words; preserve Markdown structure and archaic spelling as printed). Archaic-era book-quality and repair-triage flags (items 57 + 86 — the word-form ratio is advisory pre-1826, so there is no damage to repair; the repair-mode triage rescore uses the same word-form metric, so a pre-1826 book can queue a spurious needs-reconversion verdict) are skipped — the repair-triage era resolves through the original source (`_repair_triage_archaic`: the source PDF beside the EPUB or the layout-inverted PDF from the Markdown, `is_archaic_era` — the curated OPF wins; otherwise the EPUB's OPF `dc:date` via `epub.epub_year`, the read-only OPF location with the shared year extractor); undecidable → the standard path, never raises; agreement-fail flags are era-independent and still corrected. Queue-record keying accommodation (roadmap 80): repair-triage records are keyed by the repaired file the repair pass saw (the Markdown or EPUB path), not the source PDF — `_resolve_queued_markdown` resolves an `.md` source directly and an `.epub` source through the layout derivation with the explicit-output sibling convention (the EPUB beside its Markdown) as fallback; `_resolve_rebuild_target` rebuilds an `.epub`-keyed record in place (the record's source IS the repaired EPUB) and an `.md`-keyed record by the layout convention (explicit output — beside the Markdown; default — beside the source PDF, inverted through the source-relative relative path); an undecidable target is a recorded verdict (missing-markdown / a skipped rebuild — the corrected Markdown stands), never a raise; standard PDF-keyed records keep their exact prior behaviour. Verification is objective and reuses the existing gates: the token-level change ratio must stay at or below `LM_CHANGE_MAX_RATIO` (0.30 — above it the LM rewrote rather than repaired; flagged books measure word-form ratios 0.22–0.38 on the live queue, so legitimate repairs move many tokens and the cap sits above that band), the book's word-form ratio must not drop (`book_metrics` single-sourced; undecidable ratios skip the check), and the structure must not drop: the front matter block, the opening-tag counts of the structural/inline tags (table/tr/td/b/i/em/strong), and the pipe-table row count are counted explicitly — the change ratio cannot see a two-tag loss (the 2026-12-29 Mac mini validation measured 98 → 96 `<i>` with the prose fidelity intact, plus a dropped YAML front matter and a reflowed single-line HTML table, both of which lost at EPUB build time). The front matter block and every `<table>` block are additionally protected deterministically: split off before chunking, corrected around, reattached byte-identical — only the prose between them is corrected. Verified books: the original Markdown is preserved beside it (`<stem>.lm-original.md` — the review/diff pair roadmap 56's pattern review consumes), the corrected text written in place, and the EPUB rebuilt through the same path conventions (`epub_path_for`, cached cover via `cover_for`) — and, when the run's Calibre setting is on, pushed back into the library through `calibre.push_to_library` (roadmap 61: the C3 push precedes the correction stage, so a detached pass would otherwise leave a stale library copy; best-effort — a failed or raising push is recorded in the report, never fatal). Rejected books keep their untouched Markdown and stay flagged for human review (the tiered workflow in editor.md §Light-editing). One record per book appends to `.lm-correction.jsonl` (the queue's sibling convention); an already-corrected book (backup present and differing from the Markdown) is not re-corrected — idempotent re-runs; a backup identical to the Markdown means the previous pass died between the backup write and the in-place write, so it is retried instead of skipped forever. The backend is optional and machine-conditional, with two interchangeable implementations behind the same `generate` seam (roadmap 67): the local MLX adapter (`mlx_lm`, `LM_MODEL_DEFAULT` Qwen3-4B-Instruct 8-bit, overridable via `PDFS_EPUB_LM_MODEL`, process-level model cache, greedy generation bounded by `LM_MAX_NEW_TOKENS`) loads once per process, and a remote OpenAI-compatible backend (`remote_generate`, selected by `PDFS_EPUB_LM_BASE_URL` — any compute host can use any LLM host: llama.cpp, vLLM, an Ollama OpenAI shim) posts one chat-completion request per chunk (the prompt as a system message, the model name from `PDFS_EPUB_LM_MODEL`, bounded by `LM_MAX_NEW_TOKENS`, a per-request `LM_REMOTE_TIMEOUT_SECONDS` cap, and `PDFS_EPUB_LM_API_KEY` adds the Bearer auth header when set). `make_lm_generate` is the dispatcher both the CLI and the GUI worker call: remote when `PDFS_EPUB_LM_BASE_URL` is set, else the MLX adapter when `mlx_lm` is installed, else None — no backend means a warning and an untouched queue, never a failure. The retry budget and the fidelity gates are unchanged; the backends are interchangeable behind the same `Callable[[str], str]`. A failed/empty chunk keeps that chunk's original text (one bad chunk never loses the book); a transient backend failure gets one retry after a short backoff (`LM_CHUNK_RETRY_BACKOFF_SECONDS`, roadmap 60 — Metal OOM under OCR contention is a real failure mode on the 16 GB production Mac mini, and a blip silently left one chunk uncorrected while the book still verified whole), persistent failure falls back to the original unchanged. Progress observability (roadmap 59): while a book is being corrected, the pass reports per-chunk progress through the same emit seam — chunk n/m of the current book, elapsed time, the rolling chunks/min rate, and a pass-level ETA once at least one book has finished (every terminal verdict counts toward the pace) — pure observability, verification/writes/summary unchanged, so the multi-day production pass is readable from its log. The CLI flag is bridge-ignored; the GUI has a native transient checkbox (roadmap 62 — the worker runs the same stage after the EPUB jobs, the backend warning surfaces as it does on the CLI). Pinned by `tests/test_lm_correction.py` (hermetic — injected generate seam, fake `mlx_lm` module, fake `urlopen` for the remote backend).

**Pattern review queue** (`pdfs_to_epub/pattern_review.py`, roadmap 56 — opt-in via `--pattern-review`): the tooling half of the light-editing workflow (editor.md §Light-editing) — human attention spent on patterns, not instances. `run_pattern_review` walks the correction report (`.lm-correction.jsonl`), diffs each corrected book's `.lm-original.md` against its corrected Markdown into edit instances (each with the original text's locating context), groups identical before/after pairs into patterns (operation classification — space/punctuation/case/word repair — with a frequency-based confidence tier and a one-line reasoning; the pre-trust proxy until the LM emits true per-edit confidence), and appends one pattern record per line to `.pattern-review.jsonl`. `make_batches` splits patterns into ~12-per-prompt review batches with the low-confidence ones flagged hard (the anti-rubber-stamping guard); `record_decision` appends the human's answer to `.pattern-decisions.jsonl`; `apply_accepted` applies accepted patterns in place to the books the LM did not repair (rejected verdicts — untouched Markdown by design; the pre-application text preserved as `<stem>.lm-original.md` when absent, with a spot-check re-read). Markdown resolution is stem-literal (flat layout first, then nested — book titles carry glob-hostile characters). CLI `--pattern-review [DIR]`: early-exit queue-build mode, DIR resolution mirroring `--corpus-verify`; the review prompts themselves are the editor.md workflow (agent-driven), so decision recording is a library function. Application carries a CLI surface
(roadmap 102): `--pattern-apply [DIR]` runs `apply_accepted` with the same root
resolution as `--pattern-review` (explicit DIR > output dir > source dir >
cwd, shared `_early_exit_root` helper), the same exit-code mapping (2 on a
non-directory root), and the same `--json` contract (human-readable emit
silenced under --json so stdout stays pure JSON); it exits before conversion
work. CLI-only — the bridge reports it ignored. Partial scope (2026-12-29): the evidence packet is diff + context only — the source-image crop needs a page mapping the Markdown does not carry (page anchors are generated at EPUB build time; a text-layer page search is the follow-up), and the LM's true per-edit confidence is not yet emitted. CLI-only — the GUI bridge reports it ignored. Pinned by `tests/test_pattern_review.py` (hermetic — fixture diff pairs).

**Markdown repair mode** (`pdfs_to_epub/repair.py`, roadmap 71 — opt-in via `--fix-markdown [PATH]`): the pipeline repairs Markdown before pandoc builds the EPUB and validates at build time — neither repairs an already-written artifact after the fact. This on-demand mode closes that gap. PATH resolves to a single `.md` file or a folder walked for `*.md` (a bare flag uses the working directory — no output/source fallback chain, unlike `--corpus-verify`: the repair target is the user's own markdown tree, not the conversion output layout), and each file is repaired in place through the same engine the EPUB build uses — `epub.compute_markdown_repairs` (see the Markup sanitisation entry). Backup default-on: `<stem>.bak` written before the repair (`shutil.copy2` — exact original bytes; the backup write precedes the repair write); the repair write itself is atomic (roadmap 75 — tmp in the target directory + `os.replace`, permission bits preserved; a crash mid-write never leaves a half-written file); a per-file failure (a write-path `OSError`; the `ValueError` arm covers repair/triage edge cases — the md read replaces undecodable bytes, so no decode error arises here) records status `failed` (triage undecidable) and the batch continues — one bad file never kills the run, and `failed` counts as findings (B89); the failed record reports the backup state computed before the failing write (B95); cancel seam (roadmap 104) — the runner accepts a `cancel` event (`threading.Event`), checked between files: when set, the pass stops before the next file and the summary reports what ran (`cancelled: True` — a fixed-shape summary key); a `KeyboardInterrupt` (Ctrl-C) is caught at the same boundary and yields the same partial summary (the B83 break-to-report convention, repair side); `exit_code_for` is unchanged. Progress seam (roadmap 108) — the runner accepts a `progress(index, total, path)` callback fired at each file's START (1-based index); the GUI surfaces it as per-file/overall feedback (the repair surface entry); None is silent (the CLI path). `--backup[=EXT]` overrides the extension (replaces the `.md` suffix — `--backup=orig` → `book.orig`), `--no-backup` disables it; an existing backup wins — a later run never overwrites the true original (the record notes "kept"). `--dry-run` computes the repairs and prints a file | repairs-by-category | status table without writing anything — the STATUS column shows "backup-kept" when an existing backup is preserved (regardless of the repair outcome; the REPAIRS column carries the counts), otherwise would-change/clean (recorded decision 2026-12-30). Repairability triage (roadmap 73) — each repaired file is rescored through the existing quality scoring (`book_quality.book_metrics` word-form ratio against the bundled vocabulary — single-sourced with the pipeline's own gate, no new computation): healthy at/above `BOOK_FORM_RATIO_MIN` → `repaired`, improved but still below the bar → `partial`, not improved → `needs-reconversion` (the lexical damage markup repair cannot fix — the quality-flag workflow re-converts instead of re-repairing), too little evidence to judge (a short book's form set, a missing vocabulary, an unreadable file) → `undecidable` — recorded per file in the `triage` field, counted in the summary's fixed-shape `triage` map, and shown in the table's TRIAGE column (advisory: never gates the repair or the exit codes). Reprocessing queue (roadmap 80) — every `needs-reconversion` verdict appends one `{source, stem, reason: "repair-triage"}` record to `<root>/.reprocess.jsonl` beside the repair root (a single-file PATH queues beside the file's own directory) — the queue shape items 46/47 write and item 48's consumer reads; `source` is the repaired file the pass saw, and `lm_correction.run_lm_correction` accommodates that keying (best-effort resolution — an undecidable target is a recorded verdict, never a raise). Best-effort — an unwritable queue is logged, never fatal; the consumer dedupes by source, so repeated passes are safe; dry runs never queue. The summary gains a fixed-shape `queued` count and the summary line a queued segment; `exit_code_for` is unchanged (the verdict stays advisory). Exit 0 clean / 1 findings / 2 usage error (missing path, non-`.md` file, empty directory, an IO failure on the target path — the `--corpus-verify` convention; B89); `--json` emits the summary. The three repair modes are mutually exclusive — passing two of `--fix-markdown` and `--fix-epub` and `--undo` exits 2 before any mode dispatch (B92 extended by roadmap 103; the check also closes the `--rebuild`-with-`--fix-markdown` silent-ignore case). Caveat: the repairs are designed for OCR-derived Markdown feeding pandoc — not a general-purpose formatter. Hand-written Markdown below the legacy-emphasis gate gets its asterisks/underscores escaped — deliberate, a feature not a bug at this time (the default `.bak` backup preserves the original). `--plain-markdown` (roadmap 135 — a modifier on `--fix-markdown` only, long-form-only; without `--fix-markdown` a usage error, exit 2; the GUI repair dialog carries a mode-gated checkbox for it — roadmap 147) skips the emphasis-escape pass entirely for hand-written trees: every asterisk/underscore run stays raw regardless of the gate, every other pass is unaffected, and the OCR default path is unchanged. The GUI bridge reports launch-time flags ignored, but the mode has a native in-window surface (roadmap 84 — the 🔧 Repair dialog runs the same runner through the GUI worker). Pinned by `tests/test_repair_markdown.py` and `tests/test_repair_triage.py` (hermetic — test_repair.py split per roadmap 116).

**EPUB repair mode** (`pdfs_to_epub/repair.py`, roadmap 72 — opt-in via `--fix-epub [PATH]`): the post-hoc counterpart of the Markdown repair mode — repairs an already-built EPUB in place. PATH resolves to a single `.epub` file or a folder walked for `*.epub` (same target semantics as `--fix-markdown` — no output/source fallback chain). Each archive is unzipped; every `*.xhtml` content document goes through `epub.compute_xhtml_repairs` — the XHTML-level subset of the markdown repair vocabulary (`XHTML_REPAIR_CATEGORIES`: U+FFFE/FFFF strip, bare `<br>` → `<br />`, malformed `<img>` normalisation, unclosed block-tag balancing, crossed inline-tag repair; the pandoc-specific passes — emphasis escaping and front-matter cleaning — stay out because a built EPUB carries no Markdown syntax, and the `<math>` repair targets raw OCR wrappers while pandoc/`_ensure_mathml_props` already namespace a build's MathML). Non-xhtml entries (mimetype, container, OPF, NCX, CSS, media) pass through byte-identical. The archive is re-zipped atomically (tmp + `os.replace`) preserving EPUB ordering — entry order, per-entry `compress_type`, and `external_attr` (the `_ensure_mathml_props` convention: mimetype first, stored uncompressed). Backup semantics as item 71 (default-on `.bak`, `--backup[=EXT]`, `--no-backup`, existing backup wins, "backup-kept" STATUS display). epubcheck runs before/after through the shared `epub.run_epubcheck` owner — ERROR/FATAL counts per file, before → after; an absent binary records None, a failed run is recorded, never fatal; a clean file reports after == before (nothing rewritten); the worse-than-before guard (roadmap 75) — when the after-repair count EXCEEDS the pre-repair count (both decidable), the repair is undone: the original zip entries held in memory are re-zipped back (the exact pre-run state for every backup state, including `--no-backup` and a stale "kept" backup this repair must not undo past), the record is flagged `status: "restored"` and its after count re-aligned to the before count (the restored file IS the before state); improved/equal repairs stay, undecidable probes (either count None) never fire the guard, and the guard applies to the real run only (dry runs report the counts for judgment) — the summary gains a `restored` count, the STATUS column shows `restored` (outranking the backup-kept display rule), and `exit_code_for` treats it as findings; repairability triage (roadmap 73) — each repaired file's epubcheck residual is compared against its pre-repair baseline: cleared → `repaired`, improved → `partial`, not improved (including a guard-restored record, whose after count is re-aligned to the before) → `needs-reconversion`, undecidable probe → `undecidable` — recorded per file in the `triage` field, counted in the summary's fixed-shape `triage` map, and shown in the table's TRIAGE column (advisory: it never gates the repair or the exit codes); reprocessing queue (roadmap 80) — every `needs-reconversion` verdict appends one `{source, stem, reason: "repair-triage"}` record to `<root>/.reprocess.jsonl` beside the repair root (a single-file PATH queues beside the file's own directory; dry runs never queue) — the queue shape items 46/47 write and item 48's consumer reads (`source` is the repaired file the pass saw; `lm_correction.run_lm_correction` accommodates that keying, best-effort); the summary gains a fixed-shape `queued` count and the summary line a queued segment; `exit_code_for` unchanged; structural pass (roadmap 78) — the in-place path reconciles the package structure over the whole archive after the per-document repairs: `epub.compute_structural_repairs` (pure, ElementTree-based; `_resolve_in_archive` mirrors corpus_verify's `_resolve_in_zip`) runs container.xml → OPF manifest↔spine → EPUB3 nav — both XML documents are parsed entity-safe (`_entity_safe_xml`: known HTML5 named entities become numeric character references before `ET.fromstring`, so calibre-era EPUBs carrying `&nbsp;` etc. still reconcile; the XML predefined five and unknown names pass through untouched, so an unknown entity or real damage keeps the undecidable skip — B91) — `_locate_opf` (a dangling rootfile full-path is repointed to the sole `.opf` entry; a missing container is written from the sole `.opf` after the mimetype — both only when exactly one `.opf` exists, otherwise the container is left untouched and nothing is reconciled), `_reconcile_opf` (xhtml-family manifest items whose href does not resolve inside the archive are dropped with their itemrefs — `manifest_dangling`; every spine itemref whose idref resolves to no manifest item after the reconciliation is dropped — `spine_dangling`; non-xhtml items — images, CSS, fonts, the nav — are never dropped on their own; an unparseable OPF is left untouched), `_repair_nav` (an anchor inside any `<nav>` whose href does not resolve relative to the nav document's own directory loses its enclosing `<li>` — `nav_dangling`; a fragment-only href (`#…`) is a same-document reference and always resolves — B88, every pandoc `--toc` EPUB carries `#toc` in its landmarks — and an empty href is likewise a reference to the current document (HTML5), never dangling — B97; the declaration/DOCTYPE prolog is preserved verbatim across the ET round-trip, only damaged files are rewritten); every finding is an actual repair, so the pass rewrites only damaged files (a healthy archive comes back byte-identical) and is idempotent; `STRUCTURAL_REPAIR_CATEGORIES` joins `XHTML_REPAIR_CATEGORIES` in the record's findings (fixed shape across both repair and rebuild records), feeds `findings_total`/the exit code, and renders in the REPAIRS column; the rebuild path (roadmap 74) does not run it — pandoc re-derives the structure from the source Markdown; the `documents` count and the triage are unchanged (epubcheck-based); `--dry-run` validates the repaired copy from a temp file and deletes it (the EPUB itself is never written). A per-file failure (a write-path `OSError`, a non-UTF-8 source killing the rebuild's strict read) records status `failed` (triage undecidable) and the batch continues — one bad file never kills the run, and `failed` counts as findings (B89); the failed record reports the backup state computed before the failing write (B95); cancel seam (roadmap 104) — the runner accepts a `cancel` event (`threading.Event`), checked between files in both the serial path and the pool path: when set, the pass stops dispatching further files and the summary reports what ran (`cancelled: True` — a fixed-shape summary key); the staged submit keeps the dispatch order (the determinism `map()` gave) and the pool exit waits for the in-flight work — the current files finish first; a `KeyboardInterrupt` (Ctrl-C) is caught at the same boundary and yields the same partial summary. Progress seam (roadmap 108) — the runner accepts a `progress(index, total, path)` callback fired at each file's DISPATCH in both the serial path and the pool path (dispatch order = target order, deterministic); under `jobs > 1` the completed count at a file's dispatch is the lower bound — the in-flight files have not finished (best-effort feedback; the final value at pass end is exact); the GUI surfaces it as per-file/overall feedback (the repair surface entry). An `OSError` on the target path itself maps to the usage exit code with an `Error:` message (B89). Exit 0 clean / 1 findings — including a nonzero residual epubcheck count after the repair (the triage signal "this EPUB still isn't clean") — / 2 usage error; `--json` emits the summary. Every pass is idempotent, so re-runs are stable. Mutually exclusive with `--fix-markdown` and `--undo` — passing two modes exits 2 (see the Markdown repair mode entry). The GUI bridge reports launch-time flags ignored, but the modes have a native in-window surface (roadmap 84 — the 🔧 Repair dialog runs the same runners through the GUI worker). Rebuild mode (roadmap 74 — `--rebuild`, an opt-in modifier on `--fix-epub`; `--rebuild` without `--fix-epub` is a usage error, exit 2; the GUI surface exposes it as a checkbox — roadmap 84): instead of patching the archive in place, each EPUB whose source `<stem>.md` exists beside it (`epub_file.with_suffix(".md")` — the output-layout placement; the fleet workflow runs `--fix-markdown` on the tree first) is re-derived through `epub.make_epub` with `force=True` — the freshness skip is bypassed so an explicit rebuild always re-derives — and `use_resource_path=True` (the pipeline conventions; toc_depth/split_level/strict_epub defaults). The cover embedded is the cached `cover-<stem>.png` beside the Markdown (the `cover.cover_image` convention — the pipeline renders it next to the Markdown) when present (`_cached_cover`); otherwise the original archive's own cover is extracted from its OPF (roadmap 87 — `epub.extract_cover`: the EPUB3 `cover-image` property or the EPUB2 cover meta, located read-only through the container rootfile with a sole-`.opf` fallback, the href resolved through `_resolve_in_archive`, the extension sniffed from magic bytes; `_rebuild_cover` writes it beside the Markdown under its real extension so later rebuilds re-use it — `_cached_cover` now checks `.png`/`.jpg`/`.jpeg` — and a dry run rides a temp file the caller removes) — and the book is built cover-less only when the archive carries no cover (the roadmap 74 contract; the repair context has no source PDF to re-render from). The original zip entries are held in memory and restored when the build fails (`make_epub` returns False — status `rebuild-failed`, the after count re-aligned to the before; a build that raises restores the same way and re-raises into the runner's per-file failure record — B96; a failed rebuild never leaves the book broken, missing, or partial) or when the worse-than-before guard undoes a regressed rebuild (status `restored` — roadmap 75 reuse). `rebuild_epub_file` records the same shape as `repair_epub_file` (findings all zero — no in-place repairs; documents 0); statuses `would-rebuild`/`rebuilt`/`rebuild-failed`/`restored`/`unreadable`. Triage (roadmap 73): a clean baseline (before 0) stays `clean`; an undecidable probe is `undecidable`; otherwise the standard epubcheck mapping. EPUBs with no source Markdown fall back to `repair_epub_file` (today's in-place patching) and are counted in the summary's fixed-shape `no_source` key; the summary also gains fixed-shape `rebuilt` and `rebuild_failed` counts (zeros when `--rebuild` is absent), `exit_code_for` treats `rebuild_failed` as findings, and the summary line gains a `rebuild:` segment. `make_epub` gains the `force` keyword (default False — every existing call site unchanged). Corpus-scale performance (roadmap 77 — `--jobs` + `--no-epubcheck`): the EPUB repair path is the expensive one — epubcheck spawns a JVM per probe (~1–3 s each) and epubcheck 5.4.0 validates exactly one file per invocation (no CLI-level batch surface — verified 2026-12-31: a second file argument is rejected "Unrecognized argument", a directory needs `--mode`), so a 5,000-book pass pays the probe cost per file; the item's batch-in-one-invocation mechanism is impossible against the tool. Two mechanisms bound it: `--jobs N` runs the per-file work on a thread pool (`run_fix_epub(jobs=N)` — default 1, serial, today's behaviour; the rebuild dispatch — does the source Markdown exist? — resolves once on the calling thread, so the workers never race on the `.md` check and `no_source` is fixed before dispatch; the staged submit + ordered result collection (roadmap 104) preserve target order, so the records and the table are deterministic regardless of N; each worker carries the same B89 per-file failure guard; the probes are subprocess waits that release the GIL, so the pool parallelises them; `--fix-markdown` has no probes and stays serial under any `--jobs`); `--no-epubcheck` (short `-Z`, a modifier on `--fix-epub` only — without `--fix-epub` a usage error, exit 2; the GUI surface exposes it as a checkbox — roadmap 84) skips every probe the mode triggers: the before/after counts record None (the record shape is identical to an absent binary), a changed file's triage is undecidable, the worse-than-before guard never fires (no evidence — it needs both counts decidable), `epubcheck_residual` is 0, and under `--rebuild` the skip passes through `make_epub` — the new `epubcheck` keyword (default True — every existing call site unchanged) threads into `_pandoc_build`, suppressing the build-time probe too, so a rebuild under the skip pays only the pandoc build. With `epubcheck=False` the `strict_epub` gate has no evidence to enforce and the build passes (the skip is the user's explicit choice, never a silent failure). The summary shape is unchanged (no new keys); findings still drive the exit code. Pinned by `tests/test_repair_epub.py`, `tests/test_repair_rebuild.py`, and `tests/test_repair_triage.py` (hermetic — fake `make_epub` seam, zip fixtures, monkeypatched epubcheck probe, barrier-based concurrency pins) and `tests/test_epub.py` (the `make_epub` probe skip + the strict-gate interaction).

**Repair undo mode** (`pdfs_to_epub/repair.py`, roadmap 103 — opt-in via `--undo [PATH]`): undoes completed repair passes — walk-restore, stateless. PATH resolves to a folder walked for backups (a bare flag uses the working directory — the repair-mode target semantics, no output/source fallback chain); every `*.<ext>` backup under the tree (`--backup[=EXT]` selects the extension, default `.bak`) is restored in sorted order: the runner sniffs each backup's first four bytes (`_backup_original` — the `PK\x03\x04` zip magic means the backup was written from an `.epub`, so it restores the `.epub` sibling; anything else, including an empty backup, means `.md`), `shutil.copy2`s the exact original bytes onto the original path, then removes the backup — the pass is undone and the tree returns to its pre-pass state. True-original-wins makes this an exact undo of every completed pass: backups exist only for repaired files and a later pass never overwrites a backup, so the true original is always what the backup carries. Recorded limitation: backups carry no pass identity, so a per-pass partial undo is impossible (the sidecar alternative was rejected — no new state). `--dry-run` reports would-restore without touching. A per-file failure (the copy raises — a failing filesystem) records status `failed` and the batch continues — one bad file never kills the run (B89); a failed restore keeps the backup (a spent backup is removed only after a successful copy). Missing directory / no backups found are usage errors (the CLI maps them to exit 2). Cancel seam (roadmap 104) — the runner accepts a `cancel` event (`threading.Event`), checked between backups: when set, the pass stops and the summary reports what ran (`cancelled: True` — a fixed-shape summary key); a `KeyboardInterrupt` (Ctrl-C) is caught at the same boundary and yields the same partial summary. Progress seam (roadmap 108) — the runner accepts a `progress(index, total, path)` callback fired at each backup's restore start (1-based index, sorted order); the GUI surfaces it as per-file/overall feedback (the repair surface entry). The summary is a fixed shape — `{dry_run, files, restored, would_restore, failed, cancelled, records}` — and the CLI's exit mapping is the undo's own (0 clean / 1 failed restores / 2 usage error), NOT `exit_code_for` (its findings/restored terms carry repair triage semantics, not undo success); `--json` emits the summary. No short alias — the single-character space is exhausted. The GUI bridge reports `--undo` ignored (CLI-only flag); the GUI repair dialog carries the mode natively (roadmap 84 surface — the RepairWorker runs the same runner through its log seam). Pinned by `tests/test_repair_undo.py` (hermetic — sniff helper, both branches, dry-run, custom extension, nested trees, per-file failure continuation, CLI wiring, bridge ignore) and `tests/test_gui_worker.py` (the undo mode end-to-end through the worker).

**Cross-engine consensus** (`pdfs_to_epub/consensus.py`, roadmap 37 — opt-in via `--consensus`): catches what the confidence floor alone cannot see — an engine fabricating a whole page at high confidence (epubOCR measured fabrication at 0.95–0.99). With the flag, OCR pages whose mean block confidence is below the floor (0.80) or whose text is degenerate by repetition/length tests (one line repeated over half the lines, one word over 60% of a page-sized word set, or fewer than 10 non-whitespace characters) get re-transcribed with [Tesseract](https://github.com/tesseract-ocr/tesseract); when the two engines disagree (sequence-similarity ratio below 0.5), the page's blocks are flagged in `quality.json` under `consensus` for human review (pages selected, disagreements with the flagged blocks, untranscribed pages). The Markdown keeps the primary engine's text — the gate flags, it does not replace. The Tesseract pass is preprocessed (roadmap 53 — `pdfs_to_epub/ocr_preprocess.py`, pure Python: no PIL/numpy assumed, pypdfium2 bitmaps consumed directly): the page is grayscaled and binarised (Otsu) and run with TSV output; when the mean word confidence is below `RETRY_CONF_FLOOR` (90) the page retries with Sauvola adaptive thresholding and the better result is kept; lines whose mean word confidence is below `NOISE_LINE_MIN_CONF` (40) are dropped as noise (stamps, show-through, page edges); the estimated skew angle triggers `--deskew` above `DESKEW_MIN_ANGLE_DEG` (0.3). Thresholds register in `THRESHOLDS`; pinned by `tests/test_ocr_preprocess.py` + `tests/test_consensus.py` (monkeypatched tesseract — hermetic). The Tesseract temp path is handed over symlink-resolved (B82): Leptonica rewrites `/tmp`-prefixed paths on macOS (tesseract#4333), so a temp dir under a symlinked `/tmp` fails every call — `Path.resolve` strips the component (the fleet bash startup also moves `TMPDIR` to `$HOME/tmp`). Best-effort: an absent `tesseract` binary or a failed pass never blocks a conversion; the default single-engine path is untouched (no `consensus` key without the flag).

**Layout-aware mode for scans** (`pdfs_to_epub/layout.py`, roadmap 35 — opt-in via `--layout`): OCR'd pages render from the OCR engine's own block structure instead of flat text — the "OCR is ground truth, the model is structure" split. The 2026-12-28 evaluation (roadmap item 35) found surya's OCR output already carries the structure (block labels PageHeader/PageFooter/SectionHeader/TableOfContents/ListGroup/Table/Caption plus heading levels inside the block HTML `<h1>`–`<h5>` — richer than the evaluated [Docling](https://github.com/docling-project/docling) standard pipeline, whose flat export emits no header/footer labels), so the surya-structure core needs zero new dependencies: page-header/footer and page-number boilerplate is stripped, heading levels are kept, ListGroup blocks render as Markdown list items, tables/TOC/equations pass through for pandoc. An optional **Docling refinement layer** (the `layout` extra, Docling is MIT — same optional-extra pattern as item 34's `structure` extra) adds footnote/code/formula roles via region detection: Docling's standard PDF pipeline runs with `do_ocr=False` (structure only), its prov bboxes (PDF points, bottom-left origin) map onto surya's image-pixel bboxes (top-left origin at the OCR dpi) via `pts = px * 72/dpi` with a y-flip, and a block takes a role when its centre lands inside a region (robust against OCR bbox jitter). Predictions cache in the output directory (`.layout.json`, keyed by the document fingerprint — size + sha256, the item-38 identity pattern) so a cached hit skips Docling entirely. Born-digital pages are untouched — item 34's structure path covers them. The pass records what it did in `quality.json` under `layout` (annotations flag, page count, per-category counters). Best-effort throughout: an absent Docling, a failed conversion, or a failed annotation layer degrades to the surya-structure core, which never fails; the default path without the flag is untouched. Pinned by `tests/test_layout.py` (injected `layout_fn` — hermetic, model-free).

**Chapterization** (`pdfs_to_epub/toc.py`, B1): OCR emits every section header as a top-level `#` heading, which would split the spine at every heading. Before pandoc, `epub.py::_sanitize_and_chapterize` keeps the N most frequent unique heading texts as chapter-level `#` headings and demotes the rest to `##`, so the TOC reflects real chapters. The heuristic presumes heading text repeats — OCR repeats section headers across pages and the TOC, so the frequent texts are the real chapters. Where every heading is unique (structured Markdown), promotion falls back to first-occurrence order regardless of the original level and subsections are promoted too: observed on the magazine refresh (2026-12-29), marker-era Markdown over-promoted to 13 chapters against the natural 9 — that refresh's build path skips chapterize.

**Paragraphisation** (`pdfs_to_epub/epub_text.py`, roadmap 52): the source `.md` keeps its line structure (one visual line per source line) for LLM consumption; at EPUB build time `make_epub` applies `paragraphize` to its scratch copy, so the EPUB reads as real paragraphs while the `.md` stays faithful. Heuristics (fidelity only — re-flow the author's words, never change them): wrapped lines join into paragraphs; a paragraph boundary opens at sentence punctuation + a capital start; line-end hyphens are repaired (lowercase start → hyphenation break, joined without the hyphen; otherwise the compound is intact and the hyphen is kept — never auto-join all); drop caps rejoin ("T" + "he" → "The", the pronoun "I" exempt); paragraphs split by a page break after `,` `;` `:` merge when the next content starts lowercase; repeated whitespace collapses. Front matter, code fences, and structural lines (headings, lists, tables, images, HTML) pass through verbatim. Corpus-validated on surya OCR output (234 lines joined, structure intact, character count preserved). Pinned by `tests/test_epub_text.py`.

**EPUB generation** (pandoc):
- Options: read Markdown as GitHub-flavored Markdown, write EPUB3, with a table of contents (depth 2) and one chapter per top-level heading (after chapterization).
- Optional `epubcheck` validation: findings are logged as warnings (`epubcheck: <line>`), never fatal; with `--strict-epub`, ERROR/FATAL lines make the job fail and are surfaced as `[EPUB ✗]`.
- Post-build structural pass (B82): after pandoc and before validation, every manifest item whose document contains `<math` gains `properties="mathml"` — heading math emits MathML into nav.xhtml and pandoc marks only the chapter items (OPF-014 under strict; the same gap the 2022 calibre export left on the archived collection). Skipped without a zip rewrite when no document carries math; best-effort on both phases — a bad zip or an IO failure on either the read or write path degrades silently and the pass returns 0 (B90/B94) — epubcheck reports the build result. Tag-only surgery; author text untouched.
- Nav measured fact (2026-12-30, corrected same day): pandoc 3.15 ships `EPUB/toc.ncx` carrying `<meta name="dtb:uid">`, and the repo's builds keep it equal to the OPF `dc:identifier` verbatim (one shared urn:uuid — verified on the production build and a local 3.15 build; an earlier note claiming the element was absent was wrong). The uid mismatch the 2022 calibre export left on the archived collection (that repair's ncx-uid fix) therefore cannot occur in repo builds; the NCX exists only for legacy readers, with nav.xhtml the authoritative spine.
- Transient failures (disk full, temporary resource exhaustion) are retried with a bounded exponential backoff (see Implementation notes); deterministic failures (pandoc missing, invalid input, usage error) are not retried. Each attempt's stdout/stderr is deduplicated and empty lines are skipped.
- Errors are logged but do not abort the entire pipeline.
- `--strict-epub` (CLI flag / `strict_epub` setting) makes epubcheck ERROR/FATAL lines fail the EPUB job instead.

**Markup sanitisation** (`pdfs_to_epub/epub.py::compute_markdown_repairs` / `::sanitize_markdown`, B46; roadmap 71 refactor): the repair engine is the pure function `compute_markdown_repairs(text, *, plain_markdown=False) -> (repaired text, findings)` — no file I/O — and `sanitize_markdown(md_file)` is its in-place wrapper; the wrapper now returns per-category findings (the `REPAIR_CATEGORIES` contract — every key always present, zero when the pass found nothing) so the on-demand repair mode (`--fix-markdown`) shares one code path between `--dry-run` and the real run, and the pipeline ignores the return value. Before pandoc, the scratch copy is repaired for markup that breaks XML parsing or epubcheck validation — OCR Markdown carries raw HTML from the VLM, and dense scans carry four defect classes. Fidelity only: words never change. (1) `<math>` tags — LaTeX-only content converts to `$...$` (pandoc renders it as MathML); pure MathML is namespaced; mixed content unwraps so table/superscript children don't break the math element. (2) All literal `*` and underscore runs escape — pandoc opens emphasis on them and the span crosses raw `<i>`/`<sup>`/`<b>` tags, emitting crossed tags (RSC-016 FATAL → RSC-012 nav cascade); the pipeline's surya generators emit `<b>`/`<em>` tags, never Markdown emphasis, and a protected pair inside `<b>` parses as `<strong>` and still crosses (ch213). The escape never re-escapes an already-escaped asterisk (`\*` stays `\*` — the `(?<!\\)` guard, roadmap 71), so repeated repairs are idempotent: the pipeline sanitises a fresh scratch copy per build and never sees the guard fire, and `--fix-markdown` re-runs stay stable. Gated by legacy-emphasis detection (the magazine lesson, 2026-12-29): calibre- and marker-era Markdown carry REAL emphasis (`**FREDERIC J. HASKIN**`, `*Illustrated from photographs taken by*`) that the escape destroys — a body with ≥ `LEGACY_EMPHASIS_MIN_PAIRS` (3) balanced `*word*`/`**word**` pairs and no `<b|i>**…**` index entries (ch213 guard wins over the count — conservative) keeps its asterisks/underscores raw, so pandoc's gfm reader parses emphasis natively (CommonMark flanking rules resolve the footnote/emphasis collisions a regex pre-pass mispairs). Front matter is excluded (YAML values are taken raw, so escapes would show literally). The escape also applies to hand-written Markdown below the gate (a CMS page with one or two `**bold**` pairs gets its asterisks escaped) — deliberate, a feature not a bug at this time (the corpus is OCR-derived; the user-facing note lives in user-guide.md and README.md). Roadmap 135 landed the opt-out: the `plain_markdown` keyword (default False — the pipeline path is unchanged) skips the escape pass entirely, gate check included; the CLI's `--plain-markdown` (a modifier on `--fix-markdown` only, long-form-only — without `--fix-markdown` a usage error, exit 2; the GUI repair dialog carries a mode-gated checkbox for it — roadmap 147) rides through `run_fix_markdown`/`repair_markdown_file`, so a hand-written tree keeps every asterisk/underscore run raw. (3) Malformed OCR `<img>` tags normalise per-tag — well-formed src-less become alt italics, src is kept, garbage attribute names repaired. (4) Raw block/formatting tags unclosed at end of line are balanced — missing closes appended, orphan closes stripped (OCR table garbage split across lines); code fences untouched; a document-wide balance gate (B87) skips the pass entirely when every tracked non-void tag's raw opens equal its raw closes outside fences, so well-formed multi-line markup (pandoc tables, navs) comes back byte-identical; the tag scan is quote-aware (B98) — a `>` inside a quoted attribute value does not end the match, so a well-formed self-closing tag (`<span title="a>b"/>`) is never misread as an unclosed open, and unbalanced-quote garbage falls back to the first-`>` misparse (conservative). (5) Bare `<br>` normalises to `<br />` — XHTML void elements require the slash (epubcheck RSC-005/016); 973 occurrences corpus-wide in the magazine refresh, mostly table cells; pandoc passes raw `<br>` through unchanged (the magazine fix 5). (6) Crossed/unclosed `<em>`/`<strong>`/`<b>`/`<i>` are repaired by a whole-text stack walk after the per-line pass — a crossing's closings are reordered (the buried opener's inner tag closes first), orphan closers dropped, unclosed openers closed in reverse order; content and code fences untouched (the magazine fix 6). Pinned by `tests/test_epub.py`; validated on the library's densest book (strict build 258 findings → 0) and on the magazine corpus (96/96) + the 1913 Panama Canal calibre output (2026-12-29). The structural passes are extracted as shared helpers — `_strip_fffe_ffff`, `_normalize_img_tags`, `_balance_block_tags` (one owner per pass) — and `epub.compute_xhtml_repairs` applies the structural subset to built-EPUB content documents (roadmap 72, the EPUB repair mode entry) while the pandoc-syntax passes stay markdown-only.

**Calibre push** (`pdfs_to_epub/calibre.py`, C3): when the `calibre` setting / `--calibre` flag is on, the finished EPUB is pushed into a Calibre library via `calibredb add` (the CLI, not an API). Fire-and-forget: missing CLI/library or a non-zero exit logs a warning and returns False — never raises, never fails an otherwise-successful conversion. Runs as the final stage from the CLI layer. Early validation (roadmap 110): with the flag/setting on, the CLI (`cli._calibre_warning`, one stderr line before any work) and the GUI (`MainWindow._check_calibre` at startup) warn when calibredb is missing or the library folder is absent — the run still starts; the push stays fire-and-forget.

**Intermediate Markdown cleanup** (`pdfs_to_epub/cleanup.py`): when `keep_markdown` is false, the Markdown created *this run* is deleted at the end of the run (on success and on cancel). Files already converted are never touched; only `.md` files are removed — never a blanket folder sweep — so EPUBs/covers in the same `<stem>` folder survive. The EPUB build runs on a temp copy of the Markdown, so a failed or killed build never rewrites the source `.md`.

### Error handling

| Error | Behavior |
|-------|----------|
| OCR backend failure | Tolerated (logged), counted as failed |
| OCR backend timeout | Logged, counted as failed |
| `pandoc` failure | Logged as `[EPUB ✗]`, not fatal |
| `epubcheck` warnings | Logged as warnings, not fatal (`[EPUB ✗]` only with `--strict-epub` + ERROR/FATAL) |
| Metadata injection failure | Logged as `[WARN]`, not fatal |
| Calibre push failure | Logged as a warning, not fatal (fire-and-forget) |
| Cancelled during run | Worker emits `finished`, conversion stops |
| No PDFs added | Warning dialog, no conversion started |
| Conversion already running | Convert button toggles pause/resume (between files) |

### Output layout

Canonical layout reference — both CLI and GUI namespace output by source-relative subfolders (`preserve_folders: true`, the default; `false` = flat `<output>/<stem>/<stem>.{md,epub}`).

CLI (preserves source subfolders):

```
<source_dir>/book.pdf
<source_dir>/subdir/book2.pdf

# explicit output
<output_dir>/subdir/book/book.md
<output_dir>/subdir/book/book.epub
<output_dir>/subdir/book/images/p1_3.png

# default
<source_dir>/book.epub           (next to source PDF)
<source_dir>/output/book/book.md (intermediate)
```

GUI (always namespaced by source parent): `<output_dir>/<rel>/<base>/<base>.md` — `<rel>` is the source-relative subfolder, mirroring the CLI. EPUB next to source PDF (explicit output: `<output_dir>/<rel>/<base>/<base>.epub`).

Cover images: `cover-<stem>.png` next to the Markdown (namespaced per PDF); a stale `cover.png` left by a pre-rename run is ignored and never reused.

Reprocessing queue: `<output_dir>/.reprocess.jsonl` — one JSON line per book flagged by the book-level quality gate (roadmap 47): source path, stem, word-form ratio, distinct-form count. The repair-mode triage also appends to it (roadmap 80 — reason `repair-triage`, keyed by the repaired Markdown/EPUB path beside the repair root; `run_lm_correction` accommodates that keying, best-effort). Appended best-effort (a queue failure never fails the run); consumed by item 48 (LM correction — `lm_correction.run_lm_correction`, the `--lm-correct` post-conversion pass) and full-OCR reprocessing (`--reconvert`, roadmap 85 — `paths.filter_pdfs_by_queue` bridges the queue to the convert list, every reason triggers; roadmap 95 — `--reconvert-reason` narrows the pass to a requested evidence class via `paths.filter_pdfs_by_reconvert_reason`, the queue's book-quality/agreement-fail reasons being the quality-flagged class while repair-triage stays on the every-reason consumer).

Clean restart (`--fresh` / `--no-resume`, roadmap 122): a whole-run flag — it sets the run's force flag (the same `RunConfig.force` `--reconvert` carries), so the done-skip and the EPUB-rebuild shortcut are both bypassed: every discovered book full re-runs and its deliverables overwrite in place, and a startup line announces the bypass. Unlike `--reconvert`, no queue restriction applies (every book, not just queued sources); the two flags contradict and exit 2 together. The GUI keeps automatic resume — `--fresh` is CLI-only (the bridge ignores it with a warning).

### Copy-back

Fleet workers convert on their local disks (faster, safer); their finished
books return to the production box's library tree through the `--copy-back`
early-exit mode (`pdfs_to_epub/copyback.py` — the shared module; the CLI is
the thin call site, roadmap 128 — it generalises the three ad-hoc ~/ scripts:
a flat-overlay split copy-back, a foldered-overlay share-band copy-back, and
a matcher-driven publisher-wave copy-back).

**The flow, in plain words:**

```
start
  → resolve the merge roots: the output root, library root, resolver and
      layout come from the CLI flags or their copy_back settings keys
      (copy_back_output / copy_back_library / copy_back_resolver /
      copy_back_layout; CLI > settings — roadmap 159; the source/stage
      stay arguments — per-run, per-host values)
  → (optional) rsync the output tree into a local staging dir
      (--copy-back-stage HOST:REMOTE_DIR or a bare local directory path →
       --copy-back-staging; argv list, 1 h timeout; *.lock and .checkpoint
       excluded)
  → read the staged tree's .progress.json — the done keys are the merge input
      (a missing file means the remote run has not written its resume state
       yet: every count is zero, not an error)
  → for each done key, in sorted order:
      resolve the key to a library entry (the resolver — see below)
      if the production tree already marks it done: skip
      if its staged output dir is missing: unresolved (re-run after staging)
      overlay the output dir into the production tree (idempotent, in place)
      verify the copy byte-for-byte — size + streamed sha256 of every
      artifact, mirroring the overlay's placement (renames + subdirs;
      roadmap 153). A mismatch triggers one bounded in-run re-copy and
      re-verify (roadmap 157 — transient mount failures usually clear on a
      second pass); a second failure keeps the book UNMERGED (no done mark —
      the resume must not honour a copy the flaky mount corrupted), reports
      the mismatched files, and counts verify_failed; the re-run is the fix
      path (the overlay overwrites in place)
      record the merge key
  → merge the done marks under the progress lock: re-read, set each key
    "done" + a created_at marker (an existing marker is kept), atomic write
    (tmp + replace, fsync)
  → report merged / skipped / epub-only / unresolved counts (plus verify
    failed when non-zero); exit 0 (unresolved and verify-failed books are
    reported, not errors)
```

**Resolvers (the pluggable surface — the variation the mined scripts showed):**

- **path** (default): a path overlay. Source-relative progress keys (the
  roadmap-64 canonical form the current CLI writes) resolve library-relative
  — no mapping needed. Legacy absolute keys resolve through
  `--copy-back-map PREFIX=LOCAL_PREFIX` (repeatable; a component-based prefix
  test, so `/mnt/net/Calibre-Library` never matches `…-LibraryX`); an
  unmapped absolute key is unresolved.
- **match**: an external matcher executable (`--copy-back-matcher`) run with
  `--json`; rows `{stem, status, candidates[{path, score}]}` with status
  matched/probable and a best candidate resolve a book to its library folder
  (keyed by whitespace-normalised stems on both sides). The library folder
  must hold exactly one PDF — the converted `.epub`/`.md` rename to that PDF's
  stem so the file names match what the production CLI would produce; an
  EPUB-only library entry (no source PDF — the CLI never converts it, so
  there is no PDF stem to key by) skips as `epub-only`; anything else
  (no match, missing folder, multi-PDF folder, absolute key) is unresolved.

**Layout:** `--copy-back-layout flat|foldered` (path resolver only; default
foldered) — foldered mirrors the library's relative layout (`<rel_parent>/
<stem>`, what `preserve_folders: true` produces on both sides — a direct
directory overlay; foldered resolution requires the mapped path under the
library), flat keys off the stem alone (`<stem>`). The match resolver is
always foldered at the library path (its own contract).

**Merge semantics:** the merge key is library-relative against
`--copy-back-library` (roadmap 64 canonical form); a mapped path outside the
library keeps the legacy absolute form (tolerated on read via `map_get`,
never required — the skip check reads relative-first with the absolute
fallback, so a legacy absolute done key still skips). The merge runs under
the same flock the running CLI holds (`progress._locked_progress`), so it
never interleaves with a per-event CLI rewrite; the write is atomic + fsync
(the roadmap-121 durability discipline). Re-running is idempotent — already-
done books skip — which stays the race insurance for any writer that does
not take the lock. No `epub_done` entry is written (the mined scripts'
semantics: the done mark alone is the resume skip).

**Validation/exit codes:** structural conflicts (source vs stage, required
roots, resolver requirements, bad mappings) exit 2 before any work; the mode
is mutually exclusive with the repair/undo modes (the B92 conflict check);
`--copy-back-*` flags without `--copy-back` exit 2 (no silent-ignore trap);
`--dry-run` reports the plan and writes nothing; `--json` keeps stdout pure
(the human lines are suppressed). The GUI never launches a merge — every
`--copy-back*` dest is a CLI-only flag the bridge reports once and ignores.

### CLI-specific design (`pdfs_to_epub/cli.py`)

The CLI is a Python console script (`pdfs-to-epub`). It owns only:
- **conda activation** (delegates to `conda.ensure_surya_env()`)
- **window-pausing** (`_wait_for_window` — uses `window_hours.in_window()` / `seconds_until_open()`, then sleeps via `_interruptible_sleep`)
- **background EPUB jobs** (`_make_epub_bg` → `epub_jobs.launch_epub_job()`, `EpubJobTracker` waits them at the end)

The window math, the job spawn/tracker, and the activation facade are shared
modules (CLI and GUI both delegate — orchestration-only extraction, D3):
`window_hours.py`, `epub_jobs.py`, `conda.py`. The GUI shell stays PySide6
(QThread signals, pause/resume, progress file, failed listing) and calls the
same shared helpers.

The CLI conversion loop itself lives in `pdfs_to_epub/run_state.py` (roadmap
27): `RunConfig` (immutable run configuration) + `RunState` (mutable counters,
collectors, and the `dispatch`/`handle` steps) + `run_conversion()` (the main
loop and drain). The extraction is behaviour-preserving — the same jobs
semaphore, window wait with the live window count, resume checks, and
stop-aware drain (unconditional without a stop request; bounded under one —
B106) — and it is the loop's test seam: `run_conversion`
takes its external dependencies (`process_pdf`, `make_epub_bg`,
`wait_for_window`, `is_stopped`) as injected callables, so tests drive the
loop hermetically with fakes (no monkeypatching); `cli.main()` passes the real
ones and reads the results back off the state object. A progress heartbeat
(roadmap 65) runs alongside the loop — a timer thread emitting one
`[HEARTBEAT]` line per `HEARTBEAT_INTERVAL_SECONDS` (600 s;
`heartbeat_interval` <= 0 disables) through the emit seam, stopped in the
run's finally — reporting converted/in-flight/queued/EPUBs-built/failures +
ETA (the converted counter includes the live-converted books the workers
track in memory — roadmap 125; under `--jobs` > 1 the completed count comes
from the live completion feed — every book counts the moment its worker
finishes, roadmap 145, because the join-all-then-drain-all template fires
`handle()` only at the end and a pure-OCR run otherwise reads "converted 0/N
… ETA —" throughout), because done marks land at drain only and
the loop blocks on the jobs semaphore while huge books convert, so healthy
multi-day runs otherwise read as stalls. The chunk-boundary progress hook (roadmap 100) is wired to the
same emit seam for the run and cleared in the same finally: every completed
OCR chunk of a chunked book emits one `[HEARTBEAT] in flight: <book> — N/M
pages OCR'd` line through it, so a long book stays judgeable from the log
alone without worker probing mid-book (the progress-file mtime stalls while
the OCR server bursts on huge books). A liveness-telemetry thread
(roadmap 132) runs alongside both with the same lifecycle (`liveness_interval`
<= 0 disables) — the worker-fed liveness record that makes the huge-book
rule's trigger machine-readable; full mechanism in **Liveness / throughput
telemetry** below. Pinned by `tests/test_run_state.py`
(orchestrator) plus the unchanged `tests/test_cli_integration.py`
(end-to-end through `main()`).

Everything else — PDF discovery, skip logic, OCR, metadata injection, EPUB path
computation, hardware auto-detection, summary — lives in `pdfs_to_epub/pipeline.py`
(shared with the GUI). `pdfs-to-epub.sh` is a thin Bash shim: conda activation + console script call (or `python3 -m pdfs_to_epub.cli` as fallback); `--gui` delegates to `launch-gui.sh` (unified entry point — see the CLI/GUI layout above).

**Window mapping:**

| Window name | Processing window |
|-------------|-------------------|
| `default` | 00:00 – 06:59 |
| `off` / `none` | no pause (00:00–23:59) |

If the current time is outside the window, the script sleeps until the window next opens, then resumes. Two window sources:

- **Named windows** (`--window`, default `off`): `default` (00:00–07:00), `off`/`none` (no pause). A named window always starts at midnight, so "outside" means the current hour ≥ the window's end hour and the sleep is until midnight.
- **Settings window** (`--window off` with `running_hours_enabled` in `settings.yml`): the window comes from `start_hour`/`stop_hour` (wraps midnight, e.g. 22–06). Inside-window check is `start <= hour < stop` (or the wrap); outside, the sleep is until the window next opens — not necessarily midnight.

The window is time-based, not quota-based — it caps runtime hours, not files per window. The inside/outside predicate and the wait-until-open math live in `pdfs_to_epub/window_hours.py` (`in_window()`, `seconds_until_open()`, `settings_bounds()`) — shared by CLI and GUI. The GUI does not sleep: it shows a warning dialog when outside the window.

**Main processing loop:**

```
load .progress.json (key = source-relative PDF path — portable across hosts)
  init_resume (run start): legacy absolute keys are normalized to the relative
  form (locked, saved only on change); done marks whose deliverables are gone are dropped
  in one pass — treated as untracked, a WARNING count is emitted
resolve source (a single PDF file resolves to its parent folder) and output folder
compute hardware defaults + settings defaults (precedence: see Re-implementation guide)
for each PDF (sorted, recursive):
  wait_for_window(remaining)              # sleep until the window next opens if outside it
  resolve_resume (progress.resolve_resume — the single owner shared by CLI and GUI;
  the epub_done marker (v3) records the EPUB outcome: False = recorded failure,
  never skip; None = pre-v3 writer, fall back to the existence check):
    # Roadmap 123 — integrity demotion: both existence checks run through
    # progress.resume_existence (the shared owner used by resolve_resume and
    # the GUI worker's inline resume check). For the done-candidate statuses
    # ("done" and untracked), a non-empty-but-truncated deliverable reads as
    # missing: the Markdown must decode as UTF-8 (paths.md_intact — a cut
    # mid-multibyte fails) and the EPUB zip must open with a readable OPF
    # (paths.epub_intact — container.xml full-path, falling back to any
    # *.opf entry; a truncated zip loses its central directory → BadZipFile).
    # A truncated Markdown re-converts; a truncated EPUB rebuilds from the
    # Markdown. Other statuses keep the existence-only contract (123 covers
    # done-skips). process_pdf's already_converted check carries the same md
    # integrity test, so layer 2 never re-skips what the demotion caught.
    # Measured resume-time cost: ~0.4 ms per book on real deliverables.
    # force (--reconvert, or --fresh/--no-resume — the clean restart, roadmap
    # 122) bypasses both shortcuts below: every book full re-runs and its
    # deliverables overwrite in place. --fresh takes every discovered book
    # (no queue restriction); the two contradict and exit 2 together.
    done_skip — status "done" AND Markdown + EPUB both present AND not a recorded
                EPUB failure -> skipped count += 1; next PDF
    rebuild — Markdown present AND (EPUB missing OR recorded EPUB failure) AND
              status "done"/untracked -> [EPUB-REBUILD]: OCR skipped, EPUB stage
              only; background job launched immediately on the same tracker;
              counted as converted; status set "done"
    otherwise — full re-run:
      # Phase 1 — dispatched worker (process_pdf): OCR + metadata injection,
      # no EPUB stage; the result is queued for the drain
      run OCR (surya_ocr) into the output folder — chunked dispatch with
      per-page checkpoints (roadmap 97): a killed book resumes from its
      furthest completed page, never from page 1; each completed chunk
      emits one [HEARTBEAT] in-flight line through the progress hook
      (roadmap 100), so long books stay judgeable from the log alone
      inject PDF metadata into the Markdown
      if non-empty Markdown file exists:
        # drain — handle(), once per dispatched book (see
        # "Two-phase execution" below)
        converted count += 1
        set status "done" in .progress.json
        build the EPUB (background job — launched for converted files only; already-converted files are skipped end-to-end)
  on failure: record the failure event through the retry-cap owner
    (roadmap 88) — status "failed", or "retries-exhausted" once the
    counter exceeds the cap; the reason is recorded either way
  on abandonment: the wall-time cap bound (roadmap 89) raises
    WallTimeAbandoned — record the abandonment through the wall-time owner
    (progress.record_abandonment) — status "abandoned" + the cap in the
    abandon_caps section; NO retry event (the manager-kill semantics);
    counted abandoned (never failed); the deferred-on-resume rule owns
    the retry (walltime_policy.abandon_retry_due)
  on deferral: the inference server is unhealthy at dispatch or wedges
    mid-attempt (roadmap 98) — server_health raises ServerUnhealthy —
    status "deferred"; NO retry event (the outage is not the book's
    fault); counted deferred (never failed); the book resumes for free
    (any non-done status is retried on resume — no cap check)
  (--dry-run: print the planned actions per PDF, no OCR/EPUB, and exit without side effects)
after the loop:
  wait for background EPUB jobs (tolerating failures; one shared deadline across all jobs — poll-based, a finished job returns immediately; a stop request aborts the wait — the remainder is killed+reaped, the kill_all semantics); failed builds are re-queued via the shared bounded retry (epub_jobs.retry_failed_epubs — 1 retry, 10s backoff; roadmap 92 cooldown) unless a stop request is in flight (a stopped run records no retry event; the EPUB rebuilds at resume)
  if keep_markdown is false: delete intermediary Markdown created this run
  (both on success AND on cancel — the created-markdowns list is carried through cancel)
  print summary (or --json: emit JSON summary to stdout, human output suppressed; warnings stay on stderr)
```

**Two-phase execution — why the CLI's EPUBs lag its Markdown** (`run_conversion`): the CLI splits each book's work between the dispatch loop — the phase the CLI banners `=== Phase 1: Converting PDFs to Markdown (OCR) ===` (no "Phase 2" banner follows) — and the drain. Phase 1 runs the resume checks and dispatches one OCR worker per book: `process_pdf` composes OcrStage + MetadataStage (Markdown + front matter) with **no EpubStage**, and queues the result (`_handle_jobs`). Every EPUB build for a freshly converted book launches at the drain: after the loop, `handle()` runs once per queued result — done mark, counters, the `[CONVERT]` line, and the background EPUB job (`make_epub_bg`). The drain is stop-aware (B106): a stop request — the run-wide SIGINT/SIGTERM handler's flag (the CLI installs explicit handlers for the whole run via `_install_run_handlers`, overriding the SIG_IGN a background launch inherits from a non-job-control shell; `main()`'s finally restores them) — breaks the dispatch loop into the drain at any blocking point (the semaphore wait returns stop-aware, `dispatch` False) and bounds the drain join (`RunConfig.interrupt_drain_grace`, default `INTERRUPT_DRAIN_GRACE_SECONDS` = 300 s): a worker still running at the deadline is abandoned — no result, `handle()` skipped (no retry event), an `[INTERRUPTED]` line, the book stays "pending" and resumes from its checkpoint (the manager-kill semantics) — so a stopped run exits on its own instead of waiting out a huge book. Without a stop request the drain is unconditional: a raw KeyboardInterrupt during the loop breaks into it rather than out of the run (B83 backstop), and `.progress.json` is flushed in a `finally` either way — crash-resume must be exact: every OCR'd book gets its done mark and EPUB exactly once, and a mid-run kill loses only the in-flight book (accuracy outranks speed — the standing principle, §Overview).

Observable consequence: the heartbeat's `converted` counter advances through the OCR phase — the drain count (`handle()` + the in-loop EPUB-REBUILD branch) PLUS the live-converted books the workers track in memory (roadmap 125 — the item-124 signal: a book counted live is moved into the drain count exactly once at its flip, never double-counted) — so it no longer sits at 0 mid-run. Under `--jobs` > 1 (roadmap 145) the counter and the ETA come from the live completion feed instead: `RunState.live_completed` (a set the worker adds to at completion, any outcome, after the semaphore release) plus the dispatch-side skip counters — every book counts the moment its worker finishes, because the join-all-then-drain-all template fires `handle()` only at the end, so a pure-OCR parallel run otherwise reads "converted 0/N … ETA —" throughout (the roadmap-138 live observation). `handle()`'s skipped branches discard the key when they flip the book into `skipped`, so every book counts exactly once (the live-converted flip precedent); jobs = 1 keeps the drain-driven formula unchanged. `EPUBs built` still advances only through `handle()` (plus the in-loop EPUB-REBUILD branch), so it legitimately sits at 0 through the OCR phase of a long run — not a stall (the startup "Already converted" count is a Markdown-existence count, not an EPUB count).

**Opt-in inline handoff — `--epub-inline`** (roadmap 150): the CLI can reproduce the GUI's roadmap-136 shape. With the flag on (`RunConfig.epub_inline`), the OCR worker's finally hands the book's final Markdown to a bounded launch path — the `EPUB_BUILD_CONCURRENCY` (2) semaphore whose canonical home is `pdfs_to_epub.epub_jobs` (shared with `gui/worker.py`) — launching the EPUB through the same `make_epub_bg` seam the drain uses. The outcome dict (`RunState._inline_epub`: "launched" | "skipped" | "drain") is written by the worker and read by the drain after the join (the happens-before edge — the GUI's contract). The drain still processes every result in dispatch order — done mark, counters, the `[CONVERT]` line, and `tracked_epubs` unchanged — relaunching only when the outcome is not "launched"/"skipped": the drain-time fallback preserves exactly-once for a handoff failure, a stop request observed at the bounded acquire (the worker re-checks the stop probe after acquiring and records "drain"), and the flag being off. A slot frees at each LAUNCH (the spawn returns immediately; the build runs as a background subprocess), so the wait never outlives a cancel by a book's time. Metadata injection is not part of the handoff — the CLI's `process_pdf` owns it (the GUI's handoff injects because its worker path does not). The default stays two-phase (accuracy-first — the GPU pipeline runs uninterrupted). The GUI always hands off (its own path); the flag is CLI-only (gui_bridge `CLI_ONLY_FLAGS` — it warns once and is ignored there).

Two boundaries:

1. A resume book with Markdown present and its EPUB missing or recorded-failed takes the EPUB-REBUILD branch instead — its EPUB job launches immediately in the loop, no re-OCR; this is how the md-only backlog of an earlier run killed before its drain self-heals.
2. Both front ends shared the deferral under roadmap 118: the GUI worker dispatched OCR through the semaphore-bound pool (`jobs` settings key) and launched each converted book's EPUB job at the drain — mirroring `run_conversion`; the former GUI serial overlap (EPUB build under the next book's OCR) was gone, and both front ends keep the in-loop EPUB-REBUILD branch of boundary 1. **Superseded for the GUI by roadmap 136:** the GUI worker now hands each book's final Markdown to a bounded EPUB launch path the moment it is final (`EPUB_BUILD_CONCURRENCY` semaphore; `gui/worker.py` `_epub_handoff`), so the CPU pandoc build overlaps the remaining books' OCR — the CLI keeps the drain-time deferral by default (commit 77247f1; §Overview); `--epub-inline` opts it into the same shape (roadmap 150 — the paragraph above).

**Background EPUB jobs** (both CLI and GUI): each PDF that converted launches the EPUB build via `sys.executable -m pdfs_to_epub.epub <md> --output <epub>` as a subprocess (with `--strict-epub` when the strict setting/flag is on) via the shared `epub_jobs.launch_epub_job()` spawn (which skips the launch when the EPUB already exists non-empty). A resume-time EPUB-REBUILD (Markdown present, EPUB missing or recorded failed, status done/untracked) launches its job immediately inside the loop instead of after a fresh conversion — the same tracker, the same post-loop wait.

The worker waits for the jobs after the loop via `epub_jobs.EpubJobTracker.wait_all()` (tolerating failures; one shared deadline across the whole batch — poll-based, so a finished job returns immediately without waiting on a hung sibling; the CLI kills timed-out jobs; the GUI falls back to `kill_all()` on cancel, killing outstanding jobs immediately instead of blocking on them) and logs each `[EPUB ✓]` / `[EPUB ✗]`.

Failed builds are then re-queued through `epub_jobs.retry_failed_epubs()` — the one owner shared by both front ends (item 25; the former CLI-only B7 loop): bounded retry (1 retry, 10s backoff — roadmap 92; see the in-run retry cooldown entry below), `[EPUB-RETRY]` / `[EPUB-RETRY ✓]` / `[EPUB-RETRY ✗]` log lines, and an EPUB that already exists counts as a win; the GUI's Cancel abandons the remaining attempts (backoff waits and retry builds are cancel-aware, so a Cancel never hangs on retries — B7). A file whose EPUB still fails after the retries is recorded `failed` with its `epub_done` marker cleared.

**In-run EPUB retry cooldown** (roadmap 92): a persistently failing EPUB build used to consume up to 4 in-run builds before the run gave up — the initial build + item 25's 3 bounded retries, each a synchronous wait in the drain phase — re-consuming queue slots and server time on a flaky book. The cooldown defers it after 2 consecutive in-run failures (the initial build failure + the single retry failure): `epub_jobs.EPUB_RETRY_ATTEMPTS` 3 → 1 (10s backoff). The deferred book is not re-dispatched in the same run — it re-attempts at the next resume (the EPUB-REBUILD branch / item 88's cross-resume retry), and the surviving failure still records through `retry_policy.record_failure`, so the item-88 counter is untouched (one terminal failure event either way) and the two caps compose. The OCR stage dispatches once per run (no in-run retry — a failed book already defers to the next resume), so the cooldown applies to the EPUB retry loop only. Both front ends share the owner (`epub_jobs.retry_failed_epubs` — the CLI and GUI worker call sites both use the default). Pinned by tests in tests/test_epub_retry.py.

**Cross-resume retry cap** (roadmap 88): a terminal failure event for a book — an OCR failure/timeout at extraction, or an EPUB build still failing after the in-run bounded retry (item 25) — is recorded through the single owner `retry_policy.record_failure()`, which increments the per-key counter in `.progress.json` (the `retry_attempts` section — carried by every writer, like the item-70 cache) via `progress.record_retry_failure()`; when the counter exceeds the cap the status becomes `retries-exhausted` — the book is excluded from every resume (reported per-file with status code 4, counted in the summary's `retries_exhausted`, bypassed by `--reconvert`/force like the done mark). The cap comes from `--retries {auto,N}` (CLI-only — gui_bridge CLI_ONLY_FLAGS, the item-68/70/85 precedent): `auto` (default) resolves the size tiers <250 pp → 3 retries · 251–500 → 2 · 501–1000 → 1 · 1001+ → 0 through the item-70 page-count cache; an unmeasurable book gets the smallest-book cap 3 (a failed probe may be transient — `page_counts_for` caches no misses — and an unmeasurable file fails fast anyway); `N` is a fixed override (0 = no retries — the probe is skipped entirely). Counter semantics (the user's refinement): only terminal failure events count — a book interrupted mid-run by the fleet manager (SIGTERM/SIGINT restart, migration, shutdown) or a hard crash records nothing and resumes for free. In-run retries are untouched by the cap (pandoc's 3 attempts, LM chunk retries; item 25's EPUB-build retry is now the item-92 cooldown — 1 retry, deferred after 2 consecutive in-run failures — and records through this counter unchanged, so the two mechanisms compose). Pinned by tests/test_retry_policy.py + tests/test_progress.py + tests/test_run_state.py + tests/test_cli_integration.py.

**Per-book wall-time cap** (roadmap 89): a single book's extraction can block the serial queue for hours — the B99 budget caps one `surya_ocr` call, not the whole book, and the frozen-worker rule is monitoring judgment, not an automatic ceiling. `walltime_policy.py` owns the whole-book ceiling: `--max-hours N` (the CLI flag; the `max_hours` settings key — roadmap 96 — is its persistent counterpart: the GUI worker and the CLI-without-flag read the key, the flag overrides per run). The default of 3 hours is always-on, applying to every run including the GUI; `0` disables the cap. The deadline is measured from the worker start (the `process_pdf`/`run_single_pdf` entry), so a queued book is never penalised for waiting. Enforcement threads the deadline through the OCR path (StageContext → `OCRBackend.run` → `run_surya_single` → `_run_ocr_subprocess`): the effective subprocess timeout is the tighter of the per-call (B45/B99) budget and the remaining wall time — one owner enforces the cap exactly under `--jobs > 1` with no cross-thread kill race. A wall-bound timeout (or a cap already spent before the call) raises `WallTimeAbandoned`; a per-call timeout stays a normal failure that consumes a retry (roadmap 88). Abandonment semantics (the manager-kill convention — cross-references roadmap 88): an abandoned book records NO terminal failure event — the item-88 counter stays unchanged and the book resumes for free. It is marked `abandoned` in `.progress.json` through `progress.record_abandonment()`, with the cap that abandoned it recorded in the `abandon_caps` section (carried by every writer, like the item-70 cache and the item-88 counter). On every resume the book is deferred (never blocks the queue) unless the current cap is strictly higher — `walltime_policy.abandon_retry_due()` owns the comparison: raising `--max-hours` converts it, `0` re-attempts, `--reconvert`/force bypasses like the done mark; a missing recorded cap (anomalous) re-attempts — bounded by the current cap anyway, and re-abandoning records one (self-heal). Both front ends count abandons as skipped (never failed): the CLI reports `abandoned` (this run) + `abandoned_deferred` (resume skips) in the summary and JSON, the per-file code is 5, and the heartbeat counts an abandoned book as completed (it consumed its cap and moved on); the GUI counts it as skipped and logs `[ABANDONED]`. The public batch API `run_pipeline` takes the same `max_hours` parameter (default the always-on cap) and counts abandonments in its `abandoned` result key — never `failed` (bench.py consumes the shape via `.get()`; the row schema is unchanged). Pinned by tests/test_walltime_policy.py + tests/test_progress.py + tests/test_run_state.py + tests/test_cli_integration.py + tests/test_gui_worker.py. An abandoned book re-attempted (cap raised/disabled, `--reconvert`) continues from its mid-book checkpoint rather than restarting from page 1 (roadmap 97 — the next entry).

**Mid-book checkpointing** (roadmap 97): a book killed mid-attempt (wall-time cap, manager kill, server wedge) used to lose all of its in-book progress — Markdown is written at completion only, so every resume restarted from page 1. `run_surya_single` now dispatches the OCR in chunks of `CHECKPOINT_CHUNK_PAGES` (25) pages and each completed chunk persists its per-page results as checkpoint fragments under `<mdc_dir>/.checkpoint/` (one JSON fragment per page + a `manifest.json` carrying the page-count validation key). The fragments hold the raw per-page results — the work unit every downstream pass reads (images, layout, consensus, quality) — so the assembly after the OCR loop is unchanged. Resume validates the manifest's page count against the source PDF (`_pdf_page_count`): a mismatch (a different PDF under the same stem, or a re-paginated source) discards the checkpoint and removes the folder (full redo); an undecidable count (None — unprobeable) keeps it (never-a-hard-gate — a failed probe may be transient); individual corrupt or missing fragments re-OCR only their own page. The resume dispatches only the pages without fragments (`[p for p in planned if p not in ck_pages]`), merging checkpointed + fresh results before the unchanged assembly; the checkpoint is consumed (deleted) when the book completes. Chunking applies only above the chunk size — books at or below 25 pages keep today's single-dispatch shape (no checkpoint folder; a `--page_range` flag is passed only when the run has an explicit page set or the chunk is a strict subset of the full-book dispatch). The wall-time check re-runs before every chunk — `WallTimeAbandoned`/`ServerUnhealthy` propagate as today and the attempt's checkpointed pages survive: the wall-time cap turns the redo into a continuation (an abandoned book still defers until the cap is raised — item 89 semantics unchanged — and its re-attempt continues from the furthest completed page; a manager kill consumes no retry — item 88 — and resumes for free from the checkpoint). Per-chunk B45 timeout: `ocr_timeout_seconds(chunk size)` — the floor binds at 25 pages; the wall-time cap binds across chunks. The server-health probe runs once before the first chunk and one `ServerMonitor` spans the attempt's chunks (roadmap 98 semantics unchanged). Chunk-boundary progress (roadmap 100): each completed chunk of a chunked book emits one `[HEARTBEAT] in flight: <book> — N/M pages OCR'd` line through the installed `surya_worker.set_progress_hook()` emitter — installed by `run_conversion` around the run (the CLI's emit seam; cleared in its finally), so no other caller (the GUI worker, the stage-chain entry points) emits anything — and best-effort (a raising emitter never kills the book). The done count seeds from the checkpointed pages in scope, so a resumed book reports its resumed position, not a zero-based count; a single-dispatch book (at or below the chunk size, an undecided plan, or fully checkpointed) has no boundary to report. The chunk-size design rationale (decision 2027-01-01): 25 is the right default and is not a resource lever — the OCR server does the work (peak memory = model weights + the `SURYA_INFERENCE_PARALLEL` worker count, independent of the request's page range), the client's merged-results dict grows to the whole book regardless of chunk size, and the B45 timeout's 1-hour floor dominates any chunk ≤ 240 pages; a different size would matter only for resilience tuning on an unstable machine (less verified work lost per kill) — consistent with the roadmap-119 precedent (measured, then keep the default). Pinned by tests/test_surya_checkpoint.py (unit: the owner round-trip + validation rules; integration: chunked dispatch + consumption, resume from a seeded checkpoint, abandon-then-continue, stale-count discard, fully-checkpointed no-dispatch, small-book shape, the chunk-boundary emission + the resumed-position count) + tests/test_run_state.py (the hook wiring + clearing).

**Liveness / throughput telemetry** (roadmap 132): the huge-book rule's trigger (frozen worker + idle server >45 min) previously needed manual server-CPU sampling (~20 s per judgment; single GPU samples read as noise). `liveness.py` derives the same signal from the worker's own events alone — the server is never polled for internals. `LivenessTracker` receives three event kinds through `surya_worker.set_liveness_tracker()` (installed by `run_conversion` around the run and cleared in its finally — the same lifecycle as the roadmap-100 hook): an in-flight anchor at the OCR dispatch point (`note_book_start` — after the roadmap-98 health check, so a deferred book never anchors), one response event per completed chunk (`note_chunk` — every book shape, single-dispatch included, unlike the hook which fires only above the chunk size), and the anchor's clear when the attempt ends (`note_book_done` — the chunk loop's try/finally covers every exit path: success, failure returns, wall-time abandonment, zero-dispatch). A timer thread (`LivenessEmitter`, period `LIVENESS_STATUS_INTERVAL_S` 60 s; `liveness_interval` <= 0 disables) emits one JSON record per interval through the emit seam (a `[LIVENESS]` line) AND appends the same line to `<output>/.liveness.jsonl` (the watchdog surface). Record fields: `book`, `pages_done`/`pages_total`, `in_flight_min`, `last_response_age_min`, `pages_per_min` (rolling over the 30-min rate window; None with fewer than two events — undecidable), `server_busy` (a response inside the 10-min busy window), `frozen`, `ts`, and `verdict` (no-data / frozen / idle / progressing). The frozen predicate is the huge-book rule's trigger: a book in flight past the 45-min window with no chunk response inside it — a book wedged BEFORE its first chunk boundary fires too (the anchor's age stands in for the absent age term), and a completed or failed book never reads frozen (its anchor is cleared; the next book anchors fresh at its dispatch). The rate field can still read >0 from pre-stall events (the rate window is shorter than the frozen window) — it is the record's throughput field, not the predicate (the predicate is age-based). Non-overlap with roadmap 98: that guard judges SERVER health (/health streak, token wedge → defer the book); this judges WORKER progress (activity/throughput) — the record is a trigger, not a verdict: the watchdog still checks the server per the huge-book rule (docs/user/large-library-guide.md §7) before acting. Both backends validated live before landing (the spike, 2027-01-01): vllm (records matched the heartbeat chunk counts; `server_busy` matched GPU samples; frozen fired on a ~7-min subprocess stall and recovered), and mlx (`server_busy` derived from response recency although GPU/ANE work is invisible to CPU time; slow-but-moving under contention never read frozen). Pinned by tests/test_liveness.py (verdict scenarios on a fake clock — healthy/stall/slow-but-moving/recovery/no-data/anchor semantics — plus the emitter contract) + tests/test_surya_checkpoint.py (the worker event sequences: chunked, single-dispatch, abandonment, zero-dispatch, raising tracker) + tests/test_run_state.py (the wiring, clearing, status file, and the <= 0 disable hatch).

**Inference-server health guard** (roadmap 98): the surya inference server is user-managed and never blind-killed (docs/user/large-library-guide.md §7), but it can die or hang mid-run — the CLI surfaces opaque per-book "OCR failed" failures and burns wall time on a doomed attempt. `server_health.py` (stdlib only — no new dependency) guards the server, never the book: before the chunk loop of an OCR attempt that has a dispatch (inside the `need_ocr` branch, after the per-book deadline is computed at worker start; B100 — gated on `dispatch_chunks` being non-empty, so a fully-checkpointed book needing zero OCR is never deferred by a dead server; the wall-time cap likewise does not gate the zero-dispatch case — both caps bind attempts, not books that need none) `server_health_check()` probes `/health` twice with a short pause between attempts — a dead/hung server raises `ServerUnhealthy` with a clear report (sentinel pid state) instead of failing the book; a cold start (no keep-alive sentinel) is healthy — surya spawns one on demand and the first book absorbs the model-load cost. A stale sentinel reads as a cold start too: a dead sentinel pid (B105 — the keep-alive server exited, e.g. idle shutdown) or a pid-null docker sentinel (B111 — the docker runtime never records a host pid, so the pid-based liveness check cannot run there; the container exited between runs) — with no external URL pinned the next dispatch's spawn overwrites the stale record; a live pid (hung/wedged), a pid-null record on a non-docker runtime, or a pinned external URL keeps the defer. During a book, `ServerMonitor.check()` runs on a fixed interval from `_run_ocr_subprocess`'s bounded slice-wait loop (the same loop enforces the per-call/wall deadline): health failures inside the post-spawn load window are tolerated first (B113 — a cold start spawns the server on the first dispatch and `/health` stays down for the length of the model load; the sentinel is rewritten at spawn time, so while the sentinel is younger than the effective load window (`LOAD_WINDOW_SECONDS`, 300 s — the `health_load_window_seconds` settings key overrides it per machine, roadmap 152; 0 disables the tolerance) a health failure neither counts toward the streak nor condemns — the streak resets, a fresh spawn being a fresh server; the tolerance keys off the sentinel's age, deterministic and runtime-agnostic with no GPU-memory heuristic, and a pinned external URL is never tolerated (no local spawn there)), so a slow load never condemns the server mid-load; otherwise a `/health` failure streak (3 consecutive ≈ 3 min) or a token counter frozen across the wedge window (10 min — the fleet wedge rule's "zero token progress"; mlx servers expose `summary.generated_tokens_total`, llama.cpp/vllm servers expose `tokens_predicted_total` with `--metrics` — a server started without `--metrics` has no metrics endpoint, so there the health probe alone is the guard) condemns the server, kills the OCR process group, and raises `ServerUnhealthy` (a genuinely dead server's sentinel ages out of the window, so condemnation is delayed by at most the window, never skipped). Server discovery mirrors surya's own lifecycle (surya/inference/backends/spawn.py): `SURYA_INFERENCE_URL` (external server) wins, else the keep-alive sentinel `~/.cache/datalab/surya/<backend>_server.json` port on `SURYA_INFERENCE_HOST`; the backend mirrors surya's selection (`SURYA_INFERENCE_BACKEND` env, else auto — vllm on NVIDIA, else llamacpp — via the repo's own `hardware.detect_gpu_vendor()`). Deferral semantics (the manager-kill convention — cross-references roadmap 88/89): a deferred book records NO terminal failure event — the item-88 counter stays unchanged — and is marked `deferred` in `.progress.json`; any non-done status is retried on resume, so the book resumes for free (no cap check — the outage is not the book's fault; `--reconvert` force bypasses like the done mark). The guard NEVER kills the server — the restart follows the huge-book rule (the fleet watch decides, roadmap 94), not automation (the recorded decision (a): probe + defer, not auto-restart). Both front ends count deferrals as skipped (never failed): the CLI reports `deferred` in the summary and JSON (per-file code 6, `[DEFERRED]` lines), the heartbeat counts a deferred book as completed (it moved on without an attempt), the GUI counts it as skipped and logs `[DEFERRED]`, and `run_pipeline` counts it in its `deferred` result key — never `failed`. Pinned by tests/test_server_health.py + tests/test_surya_checkpoint.py (the B100 unhealthy-server gate — a fully-checkpointed book completes from fragments regardless of the server verdict) + tests/test_run_state.py + tests/test_progress.py + tests/test_pipeline_run.py + tests/test_cli_integration.py + tests/test_gui_worker.py.

**Command-line interface:**

```
pdfs-to-epub [options] <source_dir> [output_dir]
```

The full option reference (every flag, default, and example) is README.md §Usage — canonical. CLI-specific facts only:

| Option | Environment variable |
|--------|---------------------|
| `-p, --parallel <n>` | `SURYA_INFERENCE_PARALLEL` |
| `-d, --dpi <n>` | `IMAGE_DPI_HIGHRES` |

`--parallel` defaults to 0 = auto (the hardware table above); `--jobs` bounds the cross-PDF thread pool (default 1, serial) — the `jobs` settings key is its persistent counterpart (roadmap 118): the CLI without the flag reads the key, and the GUI settings panel exposes the same knob ("Parallel books"). A/B on a GPU-shared machine (roadmap 119 — 6 books ~277 pp: jobs=1 1281.3 s / jobs=2 988.7 s / jobs=4 768.3 s, 5/6 converted) confirms the win is CPU/GPU stage overlap, not OCR throughput — per-file durations stretch under parallelism (GPU-bound), so the serial default stays (accuracy-outranks-speed); `--jobs 2` is the documented tuning for multi-book runs (rows in benchmarks/history.jsonl).

**Option parsing rules:**
- Both `--opt value` and `--opt=value` are accepted.
- `--` separates options from positional arguments.
- Unknown options → exit code 2.
- No arguments → print help, exit 0.

**--pages implementation:** parsed by `validation.parse_pages_range` (1-indexed, inclusive, deduped, sorted), converted to surya_ocr's 0-indexed `--page_range` (`validation.pages_to_surya_string`), validated against the page count of each PDF the run will actually process before conversion — done-skip books are excluded through the shared `resolve_resume` owner (the conversion loop's own check), and `--reconvert` (force) bypasses the done mark so those books validate like any other (B93); results pages are re-mapped to original page numbers after OCR so images/quality/markdown stay correct.

**--files-from implementation** (roadmap 54): discovery is always a full recursive walk (`paths.find_pdfs` → `os.walk`); `paths.filter_pdfs_by_file_list` then narrows the discovered list to a newline-separated list of source paths (absolute, or relative to the working directory; blank lines ignored). The filter refines the discovery *result* — it does not short-circuit the walk, so even a short list pays a full tree scan first; on a large or network-mounted source that startup scan is slow and silent (observed on a fleet worker reading a networked Calibre library). Each listed path is resolved and matched against the discovered PDFs by resolved path — symlinks and `..` segments compare consistently; matched PDFs keep discovery order and unlisted PDFs are excluded. Best-effort: an unreadable/missing list file warns and converts everything discovered (the filter refines discovery for fleet splits, never a hard gate). Resume state (`.progress.json`) is keyed by source + relative path and is unaffected. CLI-only — the GUI bridge reports it ignored (the GUI picks its source folder in the app).

**--reconvert implementation** (roadmap 85): the reprocessing queue's designed full-OCR consumer — the quality chain flags a book (items 46/47) or a repair pass queues a needs-reconversion verdict (item 80), and `--reconvert` re-converts exactly those sources. The queue beside the output root (`.reprocess.jsonl`) bridges to the convert list through `paths.filter_pdfs_by_queue`: every record's `source` is resolved to a source PDF via `paths.queue_source_pdf` — standard records are keyed by the source PDF (returned as-is), repair-triage records by the repaired file (a same-stem `.pdf` sibling resolves the default layout, otherwise the roadmap 80 layout inversion inverts the key to `<source>/<rel_parent>/<stem>.pdf`); every reason triggers (`--reconvert-reason` — roadmap 95 — adds the repeatable evidence-based selector; see the reconvert-reasons entry below), malformed lines and undecidable records are logged and skipped, and a missing/unreadable queue warns and converts everything discovered (the `--files-from` never-a-hard-gate convention). The matching core is shared with `--files-from` (`paths._filter_resolved` — resolved-path comparison, discovery order preserved), so the two bridges cannot drift. The run then bypasses the resume guards for the queued sources: `RunConfig.force` (the CLI passes `args.reconvert`) turns off the done-skip and the EPUB-only rebuild branch in `run_conversion` (a queued source re-OCRs fully), `process_pdf(force=True)` skips the already-converted check (the Markdown overwrites in place — the item-47 design: fix the book, not accumulate sidecars), and the EPUB jobs relaunch with force (`launch_epub_job`/`_make_epub_bg` gain the `force` bypass of the exists-skip; the build's mtime freshness check still guards — the rewritten Markdown makes the old EPUB stale, so the rebuild fires). The queue itself is not consumed (append-only evidence; repeated `--reconvert` runs are stable). Applied after `--files-from` so the two discovery refiners intersect; resume state (`.progress.json`) is keyed by source + relative path and is unaffected — the done marks are rewritten by the re-run. CLI-only — the GUI bridge reports it ignored. Pinned by tests in tests/test_pipeline_paths.py (queue bridge + source resolution + force seam), tests/test_run_state.py (done-mark + rebuild-branch bypass), tests/test_epub_retry.py (exists-skip bypass), tests/test_cli_integration.py (e2e reconvert).

**Reconvert reasons** (roadmap 95): `--reconvert-reason REASON` (repeatable, CLI-only — gui_bridge CLI_ONLY_FLAGS += reconvert_reason, the item-68/70/85 precedent; requires `--reconvert`, a usage error exit 2 otherwise) replaces the item-85 queue restriction with an evidence-based selector: `paths.filter_pdfs_by_reconvert_reason` keeps only the PDFs whose recorded evidence matches a requested reason (OR across the requested reasons; `--files-from` still intersects upstream; force bypasses exactly as with plain `--reconvert`). The classification is `paths.classify_reconvert_reasons` — a pure function over the evidence the failure stages already record (no new state): the `.progress.json` statuses carry the exclusive stage classes (abandoned — item 89; retries-exhausted — item 88; failed), the EPUB/OCR split of `failed` comes from the recorded reason string — both stages record through the same retry-cap owner (`retry_policy.record_failure`), but the EPUB stage writes the fixed `epub failed (exit N)` format (cli.py's EPUB-outcome writer; a legacy explicit `epub_done=False` also marks it — the current writer pops the marker on failure, so absence alone proves nothing) — and the queue's quality reasons (book-quality/agreement-fail — items 46/47) add the orthogonal quality-flagged class (repair-triage — item 80 — is a repair verdict, not a quality flag; plain `--reconvert` is its every-reason consumer). The queue reading is shared with the item-85 bridge (`paths._read_queue_reasons` — record shape + source resolution single-sourced). Missing evidence simply matches nothing — the filter selects, it never repairs (never-a-hard-gate). Pinned by tests in tests/test_pipeline_paths.py (classification + filter selection), tests/test_cli_integration.py (e2e selection + both usage errors), tests/test_gui_bridge.py (CLI-only ignore).

**Page-count band** (roadmap 90): `--min-pages N` / `--max-pages N` restrict a run to PDFs within the inclusive page-count band (AND-combined; a missing bound disables that side; negative values are a usage error). The filter is `paths.filter_pdfs_by_page_count` — a pure function over the counts dict; counts resolve through the item-70 owner `progress.page_counts_for` (cache-first `.progress.json` `page_counts` section, probe-and-persist misses via `pdfinfo.pdf_page_count`), so a resume never re-probes and `--order pages` shares one measurement. Applied in cli.main after the single-file/`--files-from`/`--reconvert` restrictions (the same discovery-refinement position — the band intersects them) and before ordering; resume state is unchanged (the band steers discovery only). Undecidable counts (unprobeable PDFs, `None`) ride through with one warning — the never-a-hard-gate convention (item 54 precedent; a failed probe may be transient). Roadmap 96: the bounds also come from the `min_pages`/`max_pages` settings keys — the GUI worker applies the same pure filter over its picked list (the GUI surface landed), and the CLI flag wins over the key when given. **Run-end deferred-band report (roadmap 129):** the CLI records the books the band skips (path + the measured page count + the cap that skipped them) and lists them at run end — `[BAND-DEFERRED]` log lines plus a `deferred-band.txt` report beside the output root (run id + UTC timestamp header, tab-separated records; overwritten per run; `_emit` keeps a `--json` stdout clean). Report only: no auto-relaunch of the follow-up high-cap pass. Pinned by tests in tests/test_pipeline_paths.py (band semantics + undecidable ride-through) and tests/test_cli_integration.py (e2e band filter + report).

**File-size cap** (roadmap 91): `--max-size {auto,N}` skips PDFs whose `st_size` exceeds the ceiling at discovery — the exclude counterpart of `--order size` (item 68) and the discovery lever beside the runtime levers (item 89's wall-time cap, item 88's retry cap): a book too large to finish inside one run's wall-time cap still consumes a slot on every resume; the cap skips it instead. `auto` resolves the ceiling from hardware (`hardware.max_size_default_mb` → `auto_max_size_mb` — the memory-proportional formula, maintainer decision 2026-12-31: ceiling = K × (memory basis in GB) × tier, where the basis is GPU VRAM when detected else system RAM (the `auto_parallel` basis rule) and the tier is the `auto_parallel` worker count — a machine-class proxy the product deliberately double-counts memory class for; K = `MAX_SIZE_MB_PER_GB_TIER` (10 MB per GB per tier, fleet-anchored: the CUDA laptop processes ~400 pp/h on dense scans — 5500 pp in ~13.5 h on the pre-cap CLI — so a 3 h cap completes ~1200 pp ≈ 0.6–1.2 GB of dense scan; K = 10 lands the 16 GB / tier-6 fleet machines at ~960 MB and the 24 GB / tier-8 desktop at ~1.9 GB; no detectable memory → `MAX_SIZE_FALLBACK_MB` (512, conservative); the refinement path records measured fleet anchors — the largest book completing within the cap — as they accumulate and re-calibrates K if they drift). `N` is a fixed whole-MB ceiling (parsed to bytes at filter time; 0 = no filter; negative/unparseable = usage error exit 2 — the `--retries` precedent). The filter is `paths.filter_pdfs_by_size` — a pure function, inclusive upper bound, discovery order preserved; unreadable sizes ride through with one warning — the never-a-hard-gate convention (item 54/90 precedent). Applied in cli.main after the single-file/`--files-from`/`--reconvert` restrictions and the page-count band (the discovery refiners intersect — AND) and before ordering; resume state unchanged (the cap steers discovery only). Default: absent — no filter; fleet launchers opt in with `--max-size auto` (user decision 2026-12-31, option (a) — all three host launchers opt in; applied host-side ~13:47 UTC, inert until the next restart). Roadmap 96: the cap also comes from the `max_size` settings key (`"auto"` or a whole-MB int; the GUI worker applies the same pure filter over its picked list — the GUI surface landed), and the CLI flag wins over the key when given. The over-cap books join the same run-end deferred-band report as the page band (roadmap 129 — `[BAND-DEFERRED]` log lines + `deferred-band.txt`; their page counts resolve through the item-70 owner cache-first for the record, undecidable counts report as none). Pinned by tests in tests/test_hardware.py (formula + fallback + entry point), tests/test_pipeline_paths.py (cap semantics + unreadable ride-through), tests/test_cli_integration.py (e2e cap filter + report), tests/test_gui_bridge.py (flag → key mapping).

**--order implementation** (roadmap 68): `paths.order_pdfs` reorders the discovered PDFs after the single-file and `--files-from` restrictions. `alpha` (default) is the path sort `find_pdfs` returns — unchanged behaviour. `size` sorts by file size ascending (smallest first), ties broken by path, unreadable sizes last: huge books land at the end of the run, so a restart interrupts a small book instead of a 900-page one (Markdown writes at completion only — the mid-book checkpoint (roadmap 97) lets a lost book continue from its furthest completed page, but smallest-first ordering still minimises the per-interrupt redo). `pages` (roadmap 70) sorts by page count ascending (fewest first), ties broken by path, `None`/missing counts last — the same unreadable-last convention. Counts are resolved by `progress.page_counts_for` before ordering: the `.progress.json` `page_counts` cache (source-relative keys — portable across hosts, roadmap 64 convention; `_read_all` carries the section so every writer preserves it, `_normalize_legacy_keys` normalises it too) serves prior measurements — **roadmap 127 invalidation:** each entry carries the measured file's size + mtime (`st_mtime_ns`); an entry is a hit only when both still match, so a changed file re-probes once and upgrades, and over a slow mount (rclone) the stat check replaces the whole-file re-probe that made resume scans take minutes. Legacy int entries (pre-127 — no metadata to verify) re-probe once and upgrade (accuracy outranks speed); a stat that fails trusts the entry — verification is best-effort, a flaky mount never forces a full re-probe. Only misses/stale entries are probed through the shared `pdfinfo.pdf_page_count` owner (never raises — pypdfium2 optional) and persisted back with the metadata (a failed probe is not cached — retried next run). The pre-pass is one-time (~30–60 s over a full library; negligible with `--files-from`). Caveat: page count alone over-ranks cheap born-digital transcripts (the fast path mutes the misordering) — a planning aid (band selection, ETA, resource risk), not a magic ordering; smallest-first remains the restart-friendly default (item 68 rationale). Pure function of the source files — resume state (`.progress.json`) is keyed by source path and unaffected; ordering steers dispatch only. CLI-only — the GUI bridge reports it ignored (the GUI converts in discovery order).

**--watch** (`pdfs_to_epub/viewer.py`): live-tails `.progress.json` in the given output directory (positional arg) as a minimal ANSI TUI — counts, per-file status, recent failures, files in flight. Plain refresh loop, no curses dependency; Ctrl-C exits. Read-only; never modifies the progress file.

**--inbox / --inbox-wait** (`pdfs_to_epub/inbox.py`, roadmap 38): inbox watcher mode — drain-first. `--inbox DIR` makes DIR the source (the batch loop consumes it verbatim: source resolution, default output, resume, EPUB jobs all reuse the existing machinery) and converts everything present in one run — no resident process, cron-friendly (decision (a)). `--inbox-wait N` observes for up to N seconds before draining, collecting arrivals through the [watchdog](https://pypi.org/project/watchdog/) Observer (inotify/FSEvents/kqueue — decision (b); a polling fallback runs when watchdog is absent); the drain then converts everything present, arrivals during the window included. Policies (decision (b)): **partial-file guard** — size stability across two polls (tool-agnostic; rclone's write-temp-then-rename delivery already satisfies it; still-changing files are skipped and the next run picks them up). **Quarantine** — failed PDFs move to `<DIR>/quarantine/<rel>` with a fingerprint record (`.quarantine.json`: size/mtime/sha256 + reason; atomic temp+rename save; containment guard — the destination stays inside the quarantine folder; a re-failed name supersedes the older copy). **Re-drop** — a quarantined name converts again only when its content changed (identity is size+sha256; mtime is recorded but not required — a copy resets mtime while preserving content); an unchanged re-drop is removed from the inbox (the quarantined copy stands) with a note. The `--json` summary carries a `quarantined` list (empty outside `--inbox` mode). Misuse fails fast (exit 2): a non-directory inbox, a conflicting positional source, `--inbox-wait` without `--inbox`. The watched folder is a trust boundary (docs/dev/security.md §Trust boundaries): filenames never reach a shell, quarantine destinations are contained, and delivery is rclone-optional (remote delivery syncs into the watched inbox and results back — one-way flow, separate paths; the rclone config carries credentials and is never read/printed/committed).

**Benchmarking** (`pdfs_to_epub/benchlog.py` + CLI `--benchmark` / `--bench-report` + `bench.py`): per-file durations ride along with every CLI run — the worker pool times each per-PDF orchestration, so `per_pdf[].seconds` appears in `--json` (converted/failed) and the human summary prints a per-file list. `--benchmark [PATH]` opportunistically appends JSONL history rows — one per completed file during the run (`scope: "file"` — roadmap 63: the file's duration, best-effort page count, no power section; roadmap 69 — the OCR worker writes the row in its `finally` at completion, after the semaphore release and lock-serialised for `--jobs` > 1, so per-file timing survives abnormal termination (power cut/SIGKILL/OOM) that skips the drain; `handle()` records no row — the drain keeps the done marks/counters) and one for the whole run (`scope: "run"`; ts, machine, version, hardware fingerprint via `hardware.py`, backend, source/output, page spec + best-effort page count, per-file durations, wall time, counts, failures; `iteration` field for bench.py); path resolution: explicit PATH > repo-root `benchmarks/history.jsonl` (pyproject-adjacency detection) > `<output_dir>/history.jsonl`, chosen location logged to stderr; dry-runs and interrupted runs are never recorded. **Run id (roadmap 126):** one uuid per CLI invocation — every row the invocation writes carries it (`run_id` key; the GUI worker and `bench.py` stamp one per run/harness invocation), and the CLI delimits the run in the log (`[RUN-START]`/`[RUN-END]` lines carrying the same id) — the history accumulates across runs/restarts while `.progress.json` is the current resume state, so monitoring/reporting filters by run id to scope "this run" vs "ever"; rows predating the key read as None (no backfill). **Jobs value (roadmap 137):** the run-end row carries the run's resolved cross-PDF thread-pool bound (`--jobs` flag / `jobs` settings key, roadmap 118) — the CLI stamps `settings["jobs"]` (resolved: flag > key > 1), the GUI worker stamps its own resolved bound; per-file rows and `bench.py` rows carry the key as None (no backfill) — jobs variants become distinguishable inside the history (the roadmap-119 spike recorded them by hand; the roadmap-141 sweep keys off this). `--bench-report [PATH]` is pure formatting over the history (per-machine latest run + per-file aggregates, wall mean/min/max, s/page throughput, and — over rows that measured power — mean energy Wh + pages/kWh). **Energy (item 43):** `--benchmark` runs wrap conversion in `power.PowerSampler` — CPU+GPU package power (Linux: RAPL energy-counter deltas + nvidia-smi/AMD hwmon reads, no sudo; macOS: per-second `sudo -n powermetrics` calls that never prompt — rows record `source: "unavailable"` without the scoped sudoers entry, docs/user/setup-macos.md). The row gains a `power` section (cpu_w/gpu_w/total_w/seconds/energy_wh/pages_per_kwh — `seconds` is the net window, window sleeps subtracted via `add_inactive` at the CLI's wait_for_window wrapper; the GUI worker mirrors the CLI window). The run summary prints an energy line when measured. Canonical how-to: docs/user/benchmarking.md §13. `bench.py` remains the deliberate N-iteration harness (one row per iteration, shared schema via `benchlog.build_row`); its `--jobs-sweep` mode (roadmap 141) rides the CLI seam — one pass per jobs variant with an isolated settings file (jobs key only — the 119 spike's leftover-values lesson) and a per-variant output dir, so each variant's run-end row carries that variant's `jobs` + run id (manual trigger only, never CI). `run_pipeline` returns per-PDF `durations` + `failures` alongside the counts (and the roadmap-89 `abandoned` count — an abandonment is never a failure). Canonical how-to: [docs/user/benchmarking.md](../user/benchmarking.md).

### GUI-specific design (`gui/` package)

**Entry points:**

| Script / module | Role |
|--------|------|
| `launch-gui.sh` / `.command` / `.bat` | Resolve the `pdfs-to-epub` conda env (`scripts/lib/env.sh`; a working `.venv` is a `launch-gui.sh` last resort) and exec the GUI's python; `.bat` resolves the script dir via `%~dp0` so it works from any cwd and tries the legacy `surya` env second. Also reachable as `pdfs-to-epub.sh --gui` (the shim delegates here). `launch-gui.sh` additionally bridges CLI arguments into `settings.yml` via `pdfs_to_epub/gui_bridge.py` before the GUI exec — the GUI ignores argv, so mappable CLI flags (--dpi, --parallel, --ocr-backend, --lang, --calibre, --strict-epub, --window, --max-hours, --min-pages, --max-pages, --max-size (roadmap 96), --on-complete (item 41), output dir) are merge-written into settings; unmappable ones warn once and are ignored (roadmap 23) |
| `pdfs-to-epub-gui.py` | Thin entry — imports the public names from the `gui/` package and launches the QApplication |
| `gui/` package | The implementation: `app.py` (MainWindow), `worker.py` (ConversionWorker + RepairWorker QThreads), `repair_dialog.py` (RepairDialog — the repair surface), `themes.py` (THEMES + `build_qss`), `fonts.py`, `settings_panel.py`, `widgets.py` |

**Architecture:**

```
App starts → MainWindow (gui/app.py):
  header (title, theme toggle, Settings, YAML, Inbox, Help — Help sits at the far
    right and opens a compact About panel: name + version, project page link,
    MIT license, author, short usage summary; the feature/settings detail lives
    in the user guide, not the dialog)
  settings.yml editor pane (hidden by default; ✎ Config header toggle — edit the
    file, Save validates the YAML and reloads it into the running settings)
  hardware info bar (QApplication.setFont; explicit-font widgets swap family only — title 20pt bold, drop label 13pt bold, Convert 12pt bold)
  drop zone (drag & drop, folders scanned recursively)
  file list (extended selection; color-coded: muted=queued, amber=active, green=done,
    red=failed; entries show name + human-readable size with the full path in the
    tooltip, and cached page counts append " · N pp" from the item-70 progress
    cache; the list auto-scrolls to the active file when a run reaches it)
  controls (📄 Add PDFs, 📁 Add Folder, - Remove, 🗑 Clear, Dry run, LM post-correction, ▶ Convert/Pause/Resume — hovering it while running reveals "Pause", Cancel (themed cancel icon, red background while a run is in flight), ⚠️ Re-queue Failed, Open Output, 🔧 Repair…, 📜 Show Log, 💾 Save Log)
  inbox watcher pane (hidden by default; 📥 Inbox header toggle — roadmap 40:
    folder picker + 🔄 Refresh + queue status + 🦠 Quarantine/🔁 Retry Failed actions)
  overall progress bar + ETA (rolling avg of last 5 durations × remaining;
  "ETA: —" with no timing yet; roadmap 138 — under jobs > 1 the ETA comes
  from aggregate throughput, completed/elapsed from the run's launch time,
  because books finish in bursts and per-file wall times include waiting on
  peer books; roadmap 145 — the completed count comes from the worker's
  live completion feed (`completion_tick` at every completion), so the ETA
  advances through the run instead of at the drain; roadmap 146 — under
  jobs > 1 the same live feed also drives the overall bar (the drain-driven
  emissions take the max, so neither surface regresses); jobs = 1 keeps the
  rolling-average path and the drain-driven bar)
  current-file label + per-file progress bar
  Failed listing (one entry per failed file + reason; Re-queue Failed resets to pending)
  log console (hideable; right-click context menu leads with Copy all —
    roadmap 105)
  → ConversionWorker (gui/worker.py, background thread):
      signal emissions (log, per-file progress, status)
      OCR dispatches through the semaphore-bound pool (`jobs` settings key —
      default 1 serial; roadmap 118), results drained in dispatch order;
      converted books' EPUB jobs launch worker-side the moment the Markdown
      is final — a bounded producer/consumer handoff (roadmap 136: the
      CPU pandoc build overlaps the remaining books' OCR; the bound is the
      fixed `EPUB_BUILD_CONCURRENCY` semaphore, small and fixed) — the drain
      still processes every result in dispatch order and keeps all
      counters/signals/progress writes on the QThread, falling back to a
      drain-time launch only when the handoff recorded no outcome;
      live completion feed (roadmap 145): every completion — a worker's
      finally (any outcome) or a dispatch-side resume skip — bumps one
      shared counter and emits `completion_tick(count)`; the app advances
      the jobs > 1 ETA label and overall bar from it during the run
      (roadmap 146 — the bar takes the max with the drain-driven value, and
      `_on_progress` takes the max with the live count, so neither surface
      regresses; the drain-driven signals keep their dispatch-order
      semantics);
      completes → waits for background EPUB jobs → summary line;
      intermediate Markdown deleted unless keep_markdown is set
```

**Interaction guards, shortcuts, and window state (2026-12-31):** destructive
actions confirm before acting — Remove and Clear List ask when the list is
non-empty (the queue persists across restarts via QSettings — roadmap 106 —
but an in-session removal/clear is not undoable),
and closing the window mid-run asks before cancelling the in-flight conversion
(declining keeps both the window and the run alive). Keyboard shortcuts:
Ctrl+Return mirrors the Convert button (start/pause/resume); Escape cancels
while a run is in flight (no-op when idle) — both window-scoped. The Open
Output button opens the run's output folder in the system file manager
(QDesktopServices), enabled once an output folder exists. The ETA label carries
a tooltip explaining where its estimate comes from. The window's size and
position persist across launches via QSettings ("pdfs-to-epub"/"gui") — UI
state, deliberately not a settings.yml key. The queued PDF paths persist the
same way (roadmap 106): every queue mutation re-persists them, closeEvent
syncs, and the next launch restores through the existing dedup — paths that
no longer exist on disk are dropped at restore (a missing file cannot
convert). Queue entries carry the file name +
human-readable size (the full path travels in the tooltip and item data — the
display text is never the internal key), with cached page counts appended
" · N pp" from the item-70 progress cache; the list auto-scrolls to the active
file when a run reaches it.

**Inbox watcher pane (roadmap 40, drain-aligned):** the GUI surface for the item-38
watcher — a collapsible pane (hidden by default, 📥 Inbox header toggle, same pattern
as the Config pane). Choosing a folder (`_set_inbox_folder`) or pressing 🔄 Refresh runs a
**one-shot scan** (`_scan_inbox`): `find_pdfs` + the shared `apply_inbox_policy` (the
same item-38 machinery the CLI `--inbox` mode runs — quarantine-folder exclusion,
size-stability guard, re-drop policy), then the queue mirrors the inbox contents
(replace — the watched folder is the source of truth) and the status line reports
ready/skipped counts. Convert drains whatever the scan queued through the existing
`_start_conversion` path (source resolution, run lock, ConversionWorker — full reuse,
no new worker code). Failures land in the existing Failed listing; the pane's two
actions operate on it: **🦠 Quarantine Failed** moves each failed file still under the
watched inbox to `<inbox>/quarantine` via the shared `quarantine_pdf` (fingerprint
record) and prunes queue + listing; **🔁 Retry Failed** re-queues (shared `_requeue_failed`
semantics) and starts the drain immediately. GUI-side quarantine is a user action —
the CLI `--inbox` mode quarantines automatically after the run (deliberate divergence:
the GUI surfaces the decision, the CLI automates it). No resident watcher: each scan
is a one-shot snapshot; the daemon on/off toggle stays deferred with item 38(a).
The optional **Auto-scan** checkbox (roadmap 107) arms a `QTimer` that re-runs
`_scan_inbox` every `INBOX_AUTO_SCAN_SECS` (10 s) while the checkbox is checked, the
pane is visible, and an inbox folder is set (`_update_inbox_timer` gates all three;
the tick additionally skips while a run/repair is in flight — `_auto_scan_tick`).
The scan machinery is unchanged (apply_inbox_policy's size-stability guard skips
partial files until they settle); the checkbox is session-only UI state, and the
timer is a GUI-side convenience — not a resident process, so item 38(a)'s daemon
toggle stays deferred.

**Dry-run mode (roadmap 42):** a transient "Dry run" checkbox next to Convert
(NOT a settings.yml key — a per-run action like rsync `-n`; a persisted toggle
invites the "why did nothing convert?" footgun) passes `dry_run=True` to
ConversionWorker, which mirrors its own three resume branches as plan lines
(already-done → `would skip`; md-present-EPUB-missing → `would rebuild EPUB
only`; otherwise the OCR → metadata → EPUB plan) and converts nothing: no
progress-status writes from the run (the stale-failure prune at resume start
matches CLI parity), no EPUB jobs, no benchmark row (CLI `--dry-run` parity),
no completion hook (no build completes). The summary labels "would convert /
would skip". The plan mirrors the GUI's resume semantics, not the CLI's
run_state wording — the two front ends differ on already-converted files.

**LM post-correction stage (roadmap 62):** a transient "LM post-correction"
checkbox next to Dry run (same per-run precedent — NOT a settings.yml key)
passes `lm_correct=True` to ConversionWorker, which runs the item-48 stage
after the EPUB jobs settle and the benchmark row, mirroring the CLI's
ordering: `make_lm_generate` (roadmap 67 — a remote OpenAI-compatible
endpoint via `PDFS_EPUB_LM_BASE_URL` or the local mlx-lm adapter) → no
backend available logs the same warning as the CLI and leaves the queue
untouched; otherwise `run_lm_correction` consumes the reprocessing queue
with the GUI log as the emit seam, the Calibre push gated on the `calibre`
setting (roadmap 61's convention).
Dry runs and cancels skip the stage. The CLI flag `--lm-correct` remains
bridge-ignored (the GUI surface is the checkbox — item 42's precedent).

**Repair surface (roadmap 84):** the **🔧 Repair…** button opens a
RepairDialog (gui/repair_dialog.py) — the GUI counterpart of the CLI repair
modes — and the pass runs through a RepairWorker (gui/worker.py), the same
runners the CLI calls (`repair.run_fix_markdown` / `run_fix_epub` /
`run_undo`) with the worker's log signal as the emit seam, so the per-file table and summary
stream into the GUI log exactly as they print on the CLI. The dialog carries
the full option surface: a path field + Browse (prefilled with the resolved
output folder when the queue resolves one — the repair target is usually the
conversion output), a Markdown/EPUB/Undo mode selector (the CLI's
`--fix-markdown` / `--fix-epub` / `--undo` — roadmap 103: Undo restores a
completed pass's backups and removes them; it carries the backup-extension
and dry-run options only), a Markdown-mode modifier (plain-Markdown repair
— the CLI's `--plain-markdown`, roadmap 147: the emphasis-escape pass is
skipped so hand-written emphasis stays raw; disabled under the EPUB and Undo
modes where the CLI ignores it, default off), the EPUB-only modifiers
(rebuild from source Markdown, skip the epubcheck probes, per-file
parallelism — the CLI's `--rebuild` / `--no-epubcheck` / `--jobs`, disabled
under the Markdown and Undo modes where the CLI ignores them), backup options (the
`--backup` / `--no-backup` pair — the extension mapping mirrors
`cli._backup_ext`), and a dry-run checkbox (the CLI's `--dry-run`).
Transient per the item-42/62 precedent — NOT a settings.yml key: a fresh
dialog with defaults each open, values read once at worker construction.
The app validates the path before launching (empty or nonexistent → a
warning, nothing started — the GUI never guesses a cwd target the way the
CLI's bare flag does); the single-worker state machine keeps a repair and a
conversion from overlapping (a repair may touch the tree the converter
writes into — Convert/Repair disable while either runs, queue edits route
through the same guard). The worker never raises: a usage error (ValueError
— bad path, wrong file type, nothing found) or an IO failure (OSError) is
logged and reported as an empty summary (the CLI's usage-exit mapping); the
finished verdict re-enables the controls and the status bar carries the
triage verdict single-sourced through `repair.exit_code_for` — findings vs
clean, plus the reprocessing-queue count when needs-reconversion records
were queued. The pass is cancellable between files (roadmap 104): the
Cancel button and Esc reach the worker during a repair
(`RepairWorker.cancel` sets the event the runners check between files —
the current file finishes first), the close confirmation offers
cancel-then-close, and a cancelled pass reports what ran in the status bar
without a verdict. The CLI's Ctrl-C arrives as a `KeyboardInterrupt`
caught at the same between-files boundary — the partial summary still
reports the processed files (the B83 break-to-report convention, repair
side). Progress seam (roadmap 108): the runners fire a
`progress(index, total, path)` callback at each file's start, surfaced as
`RepairWorker.file_started` / `overall_progress` — the app wires them to
the per-file label/bar (the shared `_on_file_started` handler; its
queue-item colour/scroll steps no-op for files outside the queue) and the
overall bar (its maximum set on the first callback — the repair total is
unknown at launch, unlike a conversion run); at file i's start, i - 1
files are complete, the same observable sequence the conversion run
produces. Launch-time repair flags still warn-and-ignore through the GUI
bridge — the surface is in-window, not an argv channel. Pinned by
`tests/test_gui_widgets.py` (dialog defaults + mode toggle, button opens the
dialog with the prefilled output path, launch/finish verdicts, path
validation) and `tests/test_gui_worker.py` (the markdown mode end-to-end on
a fixture tree, the usage-error empty summary, the EPUB mode's modifier
dispatch).

**Entry sequence:**

```
load settings → apply settings to the UI
build MainWindow with the configured theme (dark default) and configured fonts
  (sans = Sora, mono = Intel One Mono; both bundled OFL 1.1)
the app idles in the main event loop; conversion starts when "Convert" is pressed
  validate that PDFs were added
  resolve the output folder (or use the default from the first PDF's folder)
  start the conversion worker (PDF list, settings, dry-run flag)
  wait for the worker to finish (user can pause/resume between files via the Convert button)
  summary → intermediate Markdown deleted (unless `keep_markdown` is true in settings, default true)
```

**Conversion worker (per-PDF):**

```
for each PDF (indexed):
  while paused:                       # pause is between files only
    if cancelled: break
    wait 0.1 s                        # re-check cancel/pause periodically
  if cancelled: break
  emit file_started(filename, index+1)
  compute md_file / epub_file per the shared layout (see Output layout)

  if non-empty Markdown file exists:
    skipped count += 1   # the GUI skips entirely — no EPUB rebuild (the CLI rebuilds)
  else:
    t0 = current time
    try:
      result = run OCR (surya_ocr) on the PDF
        (progress callback emits file_progress(filename, 1.0) once the
         results.json parse + Markdown write complete — Surya 2.5 has no
         per-page stdout stream)
    on failure:
      result = none; reason = the error message
    elapsed = current time - t0
    if result is not none:
      converted count += 1
      inject PDF metadata
      build the EPUB  # shared epub_jobs.launch_epub_job() (python3 -m pdfs_to_epub.epub),
                      # waited for after the loop via EpubJobTracker, like the CLI
      # status "done" is NOT set yet — it is set after the loop, rc-aware
    else:
      failed count += 1
      reason = reason or "OCR failed (no result)"
      set status "failed" + record reason
    emit file_done(filename, success, elapsed, done_count)
    emit failed(filename, reason)  # only on failure
  emit overall_progress(index+1, total)
wait for the background EPUB jobs (tolerating failures; kill_all() when cancelled); failed builds are re-queued via the shared bounded retry (epub_jobs.retry_failed_epubs — 1 retry, 10s backoff — roadmap 92; cancel abandons the remaining attempts)
set status "done" rc-aware ("done" only when the EPUB job exits 0 — or a retry succeeds; else "failed")
track intermediary Markdown cleanup (runs on success AND cancel; respects keep_markdown)
emit finished(converted, skipped, failed)
```

**Pause/Resume:**
- The Convert button is a single toggle: idle → "▶ Convert" (enabled only when the queue is non-empty); running → "Processing…" (click pauses); paused → "▶ Resume" (click resumes); finished → back to "▶ Convert".
- Hover affordance (2026-12-31): the Convert button is a `HoverButton` (`gui/app.py`) — hovering it while a conversion runs (not paused) reveals "Pause" under the pointer; leaving restores the state-correct label ("Processing…" / "▶ Resume" / "▶ Convert"). The click behaviour is unchanged.
- Pause is between files only: the current file runs to completion, then the worker waits (re-checking cancel every 0.1 s) until resumed. Cancel still works during pause.
- Cancel takes effect between files only (B15): Cancel never aborts mid-file OCR. The worker blocks in `run_single_pdf` for the duration of the current file; the cancel flag is only checked between files, and on cancel the worker kills outstanding EPUB jobs immediately (`EpubJobTracker.kill_all()`) rather than waiting. The Cancel button carries a red background while a conversion is in flight and reverts to the theme styling when the run ends or is cancelled (`_set_cancel_running` owns the label + styling). Clicking Cancel flips the button to a yellow "Stopping…" state and the status bar reports "Cancelling — the current file finishes first", so the wait for the current file is visible; the revert happens at run end.
- The worker holds a `_pause` event; the UI sets/clears it via `pause()` / `resume()`.
- Empty-run reason (2026-12-31): when the GUI worker's discovery filters (the
  page-count band / the file-size cap — roadmap 96) empty the picked list, the
  worker records which filters ran (`no_work_reason`) and `_on_finished`
  surfaces it in the status bar — "Done — 0 of N PDF(s) matched — page-count
  band (>= X and <= Y pages)" — instead of the bare zero counts (the log
  console is hidden by default, so the reason would otherwise be invisible).

**Progress tracking / ETA / failures:**
- The worker records per-file elapsed seconds and emits `file_done(path, ok, elapsed, done_count)` — the done-count is carried through the signal so the ETA is computed from the live count, not the stale overall-bar value. The GUI keeps the last 5 durations and computes remaining time as `avg × remaining` via `pdfs_to_epub/eta.py` (`eta_seconds` / `format_eta`, unit-tested), shown in the ETA label next to the overall bar. With no completed file yet the label shows "ETA: —". Roadmap 138: under `jobs` > 1 the ETA comes from aggregate throughput instead — `eta.throughput_eta(completed, elapsed, remaining)` measures completed/elapsed from the run's launch time (`_run_start`/`_run_jobs` captured at launch and not re-based by mid-run settings changes, since the worker reads `jobs` once at dispatch) — because books finish in bursts and each per-file wall time includes waiting on peer books, so the rolling average over-estimates the tail; jobs = 1 keeps the rolling-average path unchanged. Roadmap 145: under jobs > 1 the `completed` input is the worker's live completion count, not the drain-driven one — every completion (worker `finally`, any outcome, or a dispatch-side resume skip) bumps a shared counter and emits `completion_tick(count)`; `_on_completion_tick` stores it and refreshes the label mid-run, and `_update_eta` takes the max with any drain-driven argument so interleaved emissions stay monotonic. Roadmap 146: the same live feed drives the overall bar under jobs > 1 — `_on_completion_tick` advances it (`max` with the current value), and `_on_progress` (the drain-driven setter) takes the `max` with the live count instead of an unconditional set, so neither the ETA nor the bar regresses when the drain catches up; `file_done` and dispatch order stay drain-driven, and jobs = 1 ignores the live feed entirely (drain-driven bar, rolling-average ETA).
- **Pre-run ETA (roadmap 39):** while idle, the same label shows an estimate for the queued files — `eta.pre_run_seconds(n, rate)` with the machine's own benchmark history when available (`eta.history_seconds_per_file` over `benchlog` rows: wall_seconds/pdfs, filtered to this machine's hostname, rolling window) and the hardware-tier default otherwise (`eta.tier_seconds_per_file`: fleet-measured 40 s/file macOS, 16 ≥20 GB VRAM, 18 12–20 GB, 30 else). Best-effort: no history is not an error, the lookup never raises into the UI, and it never blocks Convert; file-list changes refresh it via `_refresh_convert_button`, and the in-run ETA takes over during a run.
- Per-file progress: `run_surya_single` emits `file_progress(path, 1.0)` once `results.json` parses and the Markdown is written (surya_ocr has no per-page stdout stream; the GUI bar jumps to 100% at OCR completion).
- Per-file items in the queue list are color-coded (queued muted, active amber, done green, failed red).
- Failed files are shown in a separate Failed listing with their reason; "⚠️ Re-queue Failed" resets their status to `pending` in `.progress.json` and returns them to the queue (the worker retries pending/failed files).

**JSON output (`--json`, CLI only):**
- The CLI's `--json` flag emits a single machine-readable summary to stdout: `{"summary": {machine, date, sample, pages, wall_seconds, backend, gpu, …}, "total", "converted", "skipped", "failed", "epub_failures", "window_count", "per_pdf": [{"pdf", "status", "epub", "code", "seconds" (converted/failed — per-file wall time)}], "failures": [{"pdf", "error", "code"}]}`.
- Human-readable output is suppressed when `--json` is set; warnings and conda activation messages go to stderr, keeping stdout clean for `[jq](https://jqlang.org)`.
- **Line-buffered stdout (roadmap 130):** `cli.main()` reconfigures stdout to line-buffered at start-up (guarded — a replaced stdout may lack `reconfigure`). Python block-buffers a pipe, so piping the log (`pdfs-to-epub … | tee run.log`) left it empty until multi-KB chunks accumulated; line buffering makes piped logs stream live. Behaviour on a terminal is identical (stdout is already line-buffered there) — this retires the fleet-launcher `PYTHONUNBUFFERED=1` workaround. Pinned by tests/test_cli_integration.py (the reconfigure call via a recording double).
- Shared JSON helpers live in `pdfs_to_epub/json_utils.py` (`load_json` / `save_json` / `emit_json`), used by `progress.py`, `pipeline.py`, and the CLI. Benchmark history rows live in `pdfs_to_epub/benchlog.py` (see the Benchmarking entry above).

**Crash-resume (`.progress.json`) — canonical resume logic:**
- A `.progress.json` file in the output folder records each PDF's status: `pending` / `converted` (roadmap 124 — the LIVE mid-run signal: the book's OCR finished, written by the CLI's dispatch worker at completion; monitoring-only, the drain's `done` still lands at run end and the resume-skip stays keyed off `done` + deliverables; a crash between the two resumes at the rebuild branch, EPUB-only) / `done` / `failed` / `retries-exhausted` (roadmap 88 — written only by the CLI's retry-cap owner) / `abandoned` (roadmap 89 — written only by the wall-time owner, `progress.record_abandonment`) / `deferred` (roadmap 98 — written only by the server-health guard's deferral record, `run_state.handle()` / the GUI worker's deferred branch).
- Failures also record a short reason string in a `failures` map (key = the same source-relative PDF path); setting any other status clears the reason. Keys whose status is invalid are ignored on load.
- Key = source-relative PDF path (relative under the run's source root; a PDF outside the root keeps its absolute path as a degraded key). This is what makes resume portable across hosts — a done mark written under one source root matches the same file discovered under a different root (roadmap 64; gates the Mac mini→AMD host migration). Legacy files written before roadmap 64 carry absolute keys: reads fall back to the absolute form (`map_get` — relative first, absolute fallback), and `init_resume` rewrites absolute keys under the source to the relative form once at run start (locked, saved only on change, relative form wins in a mixed file). The file is loaded at the start of a run and updated after each PDF.
- All writes are single load-modify-save under an exclusive `flock` on `.progress.lock`, committed as a tmp-file + atomic rename (see Implementation notes) — no partial or torn `.progress.json` on crash, no lost middle updates across concurrent CLI/GUI writers. The status write and the `epub_done` marker additionally fsync the data before the rename and the directory after it (roadmap 121) — a crash cannot roll the done mark back and force a costly re-OCR.
- The GUI pre-populates its Failed listing from the `failures` map at the start of each run, so stale failures from previous runs are visible (and re-queueable) immediately.
- Resume logic (GUI and CLI): PDFs marked `done` are skipped entirely; PDFs marked `converted` (roadmap 124 — a crash between the live write and the drain) take the rebuild branch: EPUB-only rebuild from the existing Markdown, never a full re-OCR; PDFs marked `failed` or `pending` are retried; PDFs with no status fall back to the Markdown check — non-empty Markdown means the PDF is treated as done and marked `done` (a zero-byte Markdown from a crash mid-write is re-OCRed, never skipped). The CLI additionally skips PDFs marked `retries-exhausted` entirely (roadmap 88 — the cross-resume retry cap is spent; `--reconvert` bypasses the mark like the done mark; the counter increments only on terminal failure events, so a manager kill or hard crash consumes none and the book resumes for free) and defers PDFs marked `abandoned` (roadmap 89 — abandoned at the recorded cap; re-attempted only when the current `--max-hours` is strictly higher, or disabled with `0`; `--reconvert` bypasses; a missing recorded cap re-attempts — self-heal) and re-attempts PDFs marked `deferred` for free (roadmap 98 — the server was unhealthy at dispatch; no cap check, no retry event consumed — any non-done status is retried). The GUI applies the same abandonment deferral against the `max_hours` cap (the settings key — roadmap 96; the default is the always-on cap). An abandoned or killed book re-attempted on resume continues from its mid-book checkpoint (roadmap 97 — the furthest completed page, page-count-validated) rather than restarting from page 1. (the retry-cap surface stays deferred: the item-68/70/85 precedent — the GUI worker retries an exhausted book and its failure paths write `failed` without touching the counter).
- GUI: status is set to `done` after the EPUB jobs are waited for — rc-aware (`done` only when the job exits 0; a failed EPUB build marks `failed` with reason "EPUB build failed"). CLI: status is set to `done` after OCR + metadata (EPUB job launched in background); a surviving EPUB failure clears the `epub_done` marker and records the event through the retry-cap owner (roadmap 88 — status `failed`, or `retries-exhausted` at the cap, with the reason and the counter).
- The progress file is per output folder, not per run — a fresh run in the same output folder resumes from the same file. The resume mark is NOT content-addressed: an unchanged book re-pointed at a different output folder (or after an output-folder cleanup) is re-OCRed by design — a content-hash-keyed OCR cache was evaluated and recorded no-action (roadmap 120; revisit trigger: re-pointing becomes routine).

**Key difference from the CLI:** the GUI adds pause/resume, its own progress signals, and the Failed listing; both spawn background EPUB jobs and wait for them at the end.

**Settings dialog:**

| Field | Type | Default |
|-------|------|---------|
| Run during set hours | checkbox | ❌ |
| Start hour | dropdown (00–23) | 00 |
| Stop hour | dropdown (00–23) | 08 |
| Parallel workers | number spinner (1–64) | auto (hardware-derived) |
| Max hours per book | number spinner (0 = disabled) | 3 |
| Min pages (0 = off) | number spinner | unset (off) |
| Max pages (0 = off) | number spinner | unset (off) |
| Skip PDFs larger than | combo (Off / Auto (hardware) / Fixed) + MB spinner | Off |
| OCR backend | dropdown | surya |
| Language | text field | en |
| DPI | dropdown (50, 64, 96, 128, 150, 192, 200, 300, 400, 500, 600, 1200) | auto-detected (96/192) |
| Output folder | text field + Browse… button | empty |
| Save logs | checkbox | ❌ |
| Log file | text field + Browse… button | default `<first-pdf-folder>/pdfs-to-epub-<YYYY-MM-DD-HHMMSS>.log`; a custom path gets the timestamp inserted before its extension |
| Keep intermediary markdown | checkbox | ✅ |
| Preserve folder structure | checkbox | ✅ |
| Append benchmark history row | checkbox | ❌ |
| On-complete script | text field + Browse… button | empty (disabled) |
| Sans font | combo (system + bundled) + preview label | `Sora` |
| Mono font | combo (system + bundled) + preview label | `Intel One Mono` |

Settings persist to `settings.yml` on save and on close; the schema and precedence are in the Re-implementation guide + [docs/user/settings.md](../user/settings.md). The GUI shows a warning dialog (no sleep) when outside the configured window. A **🔄 Defaults** button (left of the OK/Cancel row) refills every field from `settings.default_settings()` — the CLI's no-file defaults, with the machine-derived parallel/DPI; it only refills the form (OK applies, Cancel discards) and leaves the theme untouched (header toggle).

**Drag & drop / file selection:**
- **Drop zone:** accepts `.pdf` files and folders. Folders are recursively scanned.
- **📄 Add PDFs…:** multi-select file dialog.
- **📁 Add Folder…:** folder picker + recursive scan.
- **Duplicate handling:** resolved paths are checked against existing entries.
- **Delete key:** removes the selected file(s) from the list.

**Fonts (sans / mono)** (`gui/fonts.py`): two configurable families — variable-width sans (UI)
and fixed-width mono (log console + settings.yml editor).
- Bundled OFL 1.1 fonts ship in `assets/fonts/`: Sora + Intel One Mono (regular +
  bold) with `OFL.txt`; loaded at startup via `QFontDatabase.addApplicationFont`,
  so they work regardless of system availability.
- Defaults: `font_sans = Sora`, `font_mono = Intel One Mono`. Unavailable family
  → silent fallback to platform `Sans` / `Monospace`.
- Settings dialog: combo per family (system + bundled, sorted, default first) with
  a live preview label (`PDF → EPUB Converter 0123456789`); saving applies
  immediately + persists.
- Applied: `QApplication.setFont(QFont(sans, 10))` at startup; explicit-font widgets
  keep size/weight and only swap family (title 20pt bold, drop label 13pt bold,
  Convert 12pt bold); log console and the settings.yml editor swap to mono (9pt —
  YAML reads column-aligned).

**Themes (dark / light)** (`gui/themes.py`): custom stylesheet on the whole window; `dark` (default) and `light`.
- Built from a single color dict (`THEMES` in `gui/themes.py`); `build_qss(theme)` renders the app-level stylesheet.
- Inline styles (info bar, drop zone, drop label, current-file label, log console) are theme-aware widgets, re-applied on change.
- Header toggle (`☀ Light` / `🌙 Dark`) flips immediately + persists `theme` to `settings.yml`.
- Dark: `#2b2b2b` bg/`#e8e8e8` text; progress bar green fill; selected items dark green. Light: `#f3f3f3` bg/`#1e1e1e` text; white inputs; selected `#cde6cd`; log console `#fafafa`.

**Log handling:** "Save logs to a file" (checkbox) + "Log file" (text + Browse).
Timestamped name — `<source>/pdfs-to-epub-<YYYY-MM-DD-HHMMSS>.log` — timestamp
appended before the extension; each log line appended. The log console updates
live via signals from the worker; the file is written asynchronously so the UI thread
never blocks on it.

### Implementation notes

Function names, timeouts and retry schedules kept out of the main sections (they drift); this appendix is the source of truth and is kept in sync with the code:

- **Locking / atomic writes:** `_locked_progress` / `_atomic_save` (`progress.py`) — exclusive `flock` on `.progress.lock`, tmp-file + rename. `json_utils.atomic_replace` owns the rename mechanics for the family, with an opt-in `fsync` (roadmap 121) plus the `fsync_file` / `fsync_dir` helpers for binary sites. Crash-durable commit points (fsync the data before the rename, fsync the directory after): the done-mark writers (`progress.set_status` / `set_epub_done`), the surya checkpoint manifest, the EPUB mathml rewrite (`epub._ensure_mathml_props` — B94's best-effort wrap unchanged), and the repair deliverable writes (`repair._write_text_atomically` / `_write_repaired_zip`). The rest of the progress-write family (page counts, failures, retries, bulk saves) stays off — cheap rewrites need no per-write durability.
- **Timeouts:** conda `conda info --base` probes and activation attempt bounded (30 s / 60 s); OCR backend subprocess bounded by a page-count-scaled cap — `max(1 h, 15 s/page)` (`surya_worker.ocr_timeout_seconds`, B45: the fixed 1 h cap killed large dense scans — the library's densest book (682 pages), exceeded it on the Mac mini's MLX backend; B99: the 10 s/page rate was too tight for the slower M1 Pro machine — three dense scans exceeded it, the rate is now 15 s/page; the page count comes from the fast-path plan or the PDF itself, degrading to the 1 h floor when unprobeable; `killpg` + drain before `wait`) — plus the Tesseract consensus transcribe cap (`consensus._CONSENSUS_TIMEOUT`); background EPUB jobs share one 3 h deadline (`EpubJobTracker.wait_all()`); hardware smi probes bounded (`_PROBE_TIMEOUT_S` = 15 s — a hung probe falls through to the next probe / CPU-only result). Rule (docs/dev/security.md): every external tool call carries an explicit timeout.
- **Retry schedule:** pandoc transient failures — 3 attempts, backoff 5 s then 10 s (doubled per retry; the third attempt is terminal — 20 s is never slept); deterministic failures (pandoc missing, invalid input, usage error) are never retried.
- **Cross-resume retry cap (roadmap 88):** `retry_policy.RETRY_TIERS` — <250 pp: 3 · 251–500: 2 · 501–1000: 1 · 1001+: 0 retries; unmeasured (probe None) → the smallest-book cap 3. `resolve_cap()` resolves the `--retries` setting (a fixed `N` skips the page-count probe; `auto` resolves the tier through the item-70 cache); `record_failure()` is the single terminal-failure-event owner for both stages — `progress.record_retry_failure()` increments the `retry_attempts` counter and flips the status to `retries-exhausted` when the counter exceeds the cap (one lock acquisition — the event is atomic); manager kills and hard crashes record nothing (free resume).
- **Per-book wall-time cap (roadmap 89):** `walltime_policy.DEFAULT_MAX_HOURS` (3.0, always-on — the `max_hours` settings key is its persistent counterpart, roadmap 96; the CLI-without-flag and the GUI worker read the key, the CLI flag overrides per run) · `make_deadline()` (0 disables; measured from the worker start) · `abandon_retry_due()` (only a strictly higher or disabled cap re-attempts an abandoned book) · `WallTimeAbandoned` (the abandonment exception — distinct from a per-call timeout, which is a normal failure). Enforcement: the deadline rides the StageContext into the OCR backend; the subprocess timeout is `min(per-call budget, remaining wall time)` — one owner, exact under `--jobs > 1`. `progress.record_abandonment()` / `load_abandon_caps()` own the `abandon_caps` section (status + cap + reason + terminal stamp, one lock — no retry-counter touch).
- **Mid-book checkpointing (roadmap 97):** `surya_worker.CHECKPOINT_CHUNK_PAGES` (25) / `CHECKPOINT_DIR_NAME` (`.checkpoint`) · `_load_checkpoint()` / `_save_checkpoint()` — the fragment owner under `<mdc_dir>/.checkpoint/` (per-page JSON fragments + a manifest carrying the page-count validation key; stale count discards + removes the folder, undecidable keeps it, corrupt fragments drop individually; the manifest is the atomic commit point). `run_surya_single` dispatches the OCR in chunks and resumes from the furthest completed page; the checkpoint is consumed when the book completes. `surya_worker.set_progress_hook()` (roadmap 100 — the chunk-boundary progress emitter; `run_conversion` installs the run's emit seam and clears it in the finally — no other caller emits).
- **Liveness / throughput telemetry (roadmap 132):** `liveness.LivenessTracker` — worker-fed state: `note_book_start` anchors the in-flight time at the OCR dispatch point (after the roadmap-98 health check — a deferred book never anchors), `note_chunk` records one response per completed chunk (every book shape, single-dispatch included), `note_book_done` clears the anchor when the attempt ends (the chunk loop's try/finally — every exit path) · `surya_worker.set_liveness_tracker()` the seam (installed/cleared by `run_conversion`, same lifecycle as the roadmap-100 hook) · `liveness.LivenessEmitter` — timer thread: one JSON record per `LIVENESS_STATUS_INTERVAL_S` (60 s) through the emit seam AND `<output>/.liveness.jsonl` (`liveness_interval` <= 0 disables) · windows `LIVENESS_BUSY_MIN` (10) / `LIVENESS_FROZEN_MIN` (45) / `LIVENESS_RATE_WINDOW_MIN` (30) · verdicts no-data / progressing / idle / frozen — frozen is the huge-book rule's trigger (a book in flight past the window with no chunk response inside it; a book wedged before its first chunk boundary fires too) — a trigger, not a verdict: the watchdog still checks the server per docs/user/large-library-guide.md §7. Non-overlap with roadmap 98: that guard judges SERVER health (→ defer the book); this judges WORKER progress.
- **Inference-server health guard (roadmap 98):** `server_health.server_health_check()` (pre-dispatch `/health` probe, one retry after a pause — a dead/hung server raises `ServerUnhealthy`; a cold start is healthy) · `server_health.ServerMonitor.check()` (in-book periodic check from the subprocess slice-wait loop — a 3-failure `/health` streak or a token counter frozen across the wedge window condemns the server, with health failures inside the post-spawn load window tolerated first (B113 — a young sentinel means the model may still be loading; the window is the `health_load_window_seconds` settings key — roadmap 152 — default 300 s, 0 disables); the verdict kills the OCR process group, never the server itself) · `server_health.ServerUnhealthy` (the deferral exception — distinct from `WallTimeAbandoned` and a per-call timeout) · `resolve_server_url()` / `resolve_backend()` (mirror surya's spawn lifecycle: `SURYA_INFERENCE_URL` wins, else the keep-alive sentinel's port on `SURYA_INFERENCE_HOST`; backend via `SURYA_INFERENCE_BACKEND` env, else auto — vllm on NVIDIA, else llamacpp — through `hardware.detect_gpu_vendor()`). The guard never kills the server — the restart follows the huge-book rule (the fleet watch decides, roadmap 94). A deferred book records status `deferred` and no retry event — it resumes for free (the outage is not the book's fault).
- **Shared helpers:** `md_path_for` / `epub_path_for` (layout), `eta_seconds` / `format_eta` / `pre_run_seconds` / `history_seconds_per_file` / `tier_seconds_per_file` (ETA — in-run + pre-run), `window_hours.in_window()` / `seconds_until_open()` / `settings_bounds()`, `epub_jobs.launch_epub_job()` / `EpubJobTracker`, `pipeline.find_pdfs` / `common_ancestor`, `progress.init_resume()` (run-start resume sequence: prune + reconcile + epub_done, shared by CLI and GUI) / `progress.resolve_resume()`, `json_utils.load_json` / `save_json` / `emit_json`, `surya_worker.run_surya_single`, `paths._check_inside` (output containment), `paths.flat_md_path` / `paths.sibling_epub` (path rules), `metadata.parse_pdf_arg` (metadata CLI preamble), `benchlog.record_history_row` (benchmark-row collection), `pdfinfo.pdf_page_count` (document page-count probe), `retry_policy.resolve_cap()` / `record_failure()` (roadmap 88 — the retry-cap owner shared by both failure stages), `progress.record_retry_failure()` / `load_retry_attempts()` (the per-key terminal-failure counter writer/reader), `walltime_policy.make_deadline()` / `abandon_retry_due()` (roadmap 89 — the wall-time cap policy owner), `progress.record_abandonment()` / `load_abandon_caps()` (the abandonment writer/reader — the `abandon_caps` section), `paths.filter_pdfs_by_page_count()` (roadmap 90 — the page-count band filter; counts resolved by the item-70 owner `progress.page_counts_for`), `paths.filter_pdfs_by_size()` (roadmap 91 — the file-size cap filter) + `hardware.auto_max_size_mb()` / `max_size_default_mb()` (roadmap 91 — the memory-proportional ceiling owner).

### Testing

`pytest tests/` is green before any `pdfs_to_epub/` change commits. No automated
test of real OCR (needs the pdfs-to-epub env + GPU); the `integration` marker
selects the real-pandoc tests (they also run in a default suite when pandoc is
present, and skip when it is absent), populated by `test_epub_integration.py`
(8 tests — sanitize→epub golden, golden-fixture epubcheck, cover embedded in
EPUB, EPUB 3.3 accessibility metadata, legacy-emphasis rendering, in-`<b>`
literal preservation, heading math strict build (B82), repair-EPUB pandoc
output clean (B87/B88)).
GUI widget tests (`tests/test_gui_widgets.py`, marker `gui`, pytest-qt) drive the
real MainWindow/SettingsDialog offscreen via `qtbot` + `QTest`; widgets are found by
`objectName` tagged in `gui/app.py`. Suite layout, grouping, coverage gate and
rules: [docs/dev/testing.md](testing.md).
