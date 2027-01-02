# Testing

[toc]

How the test suite is laid out, how to run it, and what the gate is.

## Run it

```bash
# full suite (uses the project .venv — a test-only venv, NOT the pdfs-to-epub env; see README.md "Installation")
.venv/bin/python -m pytest tests/

# parallel (roadmap 115) — the CI test job runs -n auto (pytest-xdist, a dev
# extra). Every xdist worker gets its own QApplication and inherits the
# offscreen pin from tests/conftest.py (roadmap 111); pytest-cov aggregates
# worker coverage. Serial fallback for debugging: drop -n (or pass -n 0).
.venv/bin/python -m pytest tests/ -n auto

# with the coverage gate (CI floor: 90%)
.venv/bin/python -m pytest tests/ -q --cov=pdfs_to_epub --cov-report=term --cov-fail-under=90

# single file / single test
.venv/bin/python -m pytest tests/test_progress.py
.venv/bin/python -m pytest tests/test_metadata.py::test_inject_metadata_writes_front_matter

# the integration-gated golden test (real pandoc + fixture) — runs by default,
# skips when pandoc is absent
.venv/bin/python -m pytest tests/test_epub_integration.py -m integration

# just the pytest-qt GUI widget tests (marker gui)
.venv/bin/python -m pytest tests/test_gui_widgets.py
.venv/bin/python -m pytest -m gui
```

There is no [pytest](https://docs.pytest.org/) config beyond `testpaths = ["tests"]` and two markers
(`integration` and `gui`, registered in `pyproject.toml`). `gui` marks the
pytest-qt widget tests (`tests/test_gui_widgets.py`), which run offscreen under the
bundled `QT_QPA_PLATFORM=offscreen` and need no display or GPU. The suite is hermetic by
default: nothing in a plain `pytest tests/` run touches the GPU, [conda](https://docs.conda.io) env,
`surya_ocr`, or the network. Hermetic also means host-independent — tests never
read the real `$HOME` settings, isolate cgroup//proc probes, and pin shapes
rather than host identities (the 2026-12-28 audit found one test reading the
real home settings, one leaking the cgroup root into the macOS RAM tests, and
one hardcoding a machine name).

## The gate

- **CI:** `[ruff](https://docs.astral.sh/ruff/) check .` then `pytest tests/ -n auto` (with the
  coverage floor; pytest-xdist parallel workers — roadmap 115; every worker gets
  its own QApplication and the offscreen conftest pin keeps GUI legs headless).
  The `test` job runs the hermetic suite on a Python matrix — 3.10 (declared minimum,
  `requires-python >=3.10`), 3.12, 3.15 (newest stable) — so stdlib removals fail
  CI instead of a later audit (roadmap 28; the py3.12 `find_module`/`load_module`
  lesson). Dependency compatibility for every leg is re-checked when the matrix
  changes (PyYAML/pypdfium2/PySide6 wheels cover 3.10–3.15 as of 2026-12-28).
- **Before any commit**: `ruff check .` + the full suite (all files, not just the
  touched one). `tests/` failing is never a merge.
- **Suite runtime is part of the gate** — and it is checked mechanically:
  `tests/conftest.py` carries the runtime-budget guard (roadmap 143 — the B107
  lesson: a leaked GUI timer took the suite ~4 min → ~35 min and nothing
  mechanical caught it). A `pytest_runtest_logreport` hook accumulates
  per-test durations (every phase) and `pytest_sessionfinish` fails the
  session when the total exceeds `SUITE_BUDGET_SECONDS` (currently 180 s —
  3× the recorded ~1-min baseline; the constant updates when the suite
  changes materially), printing the ten slowest tests so the cause is
  visible immediately. Subset runs (-k / -m) stay under the budget by
  construction — the guard is for the full suite. A several-fold slowdown of
  the whole suite is a defect, not a cost — suite-wide test-infrastructure
  bugs get urgency per AGENTS.md §Bug handling (precedent B107).
- **`integration` is intentionally opt-in** — `pytest -m integration` runs only the
  real-subprocess golden test; it needs [pandoc](https://pandoc.org) + a real fixture. Real OCR is never
  automated.
- **CI-only surface:** the `epub-conformance` job runs `pytest -m integration`
  against the toolchain pinned in `environment.lock` — toolchain drift fails only
  in CI, never locally. `tests/test_docs_sync.py` pins the workflow's toolchain to
  the lockfile (B26 guard).
- **`setup-contract` job (roadmap 29) — MANUAL-ONLY (decision 2027-01-01):**
  lives in `.github/workflows/setup-contract.yml`, triggered by
  `workflow_dispatch` only — it never runs on a push/PR (moved out of ci.yml
  so every automatic run stays fast; the job was the 35–45 min pole). Run it
  by hand (`gh workflow run setup-contract.yml` or the Actions tab) after
  setup-surface changes (CONTRIBUTING.md, pyproject.toml, launchers,
  environment.lock) or periodically. It builds a fresh venv, installs via the
  command documented in CONTRIBUTING.md (the extras are read from the docs at
  runtime — never hardcoded — the pattern matches the docs-sync pin), and runs
  the hermetic suite. The venv install reuses a pip cache (roadmap 142 — keyed
  on `pyproject.toml`; install-only saving, pinned by
  `test_setup_contract_caches_pip`). It pins that the documented setup actually works: the
  docs-sync test pins the install-command *text*, this job pins that the command
  produces a venv the suite runs in (the `.[dev]`-alone collection failure
  lesson).
- **CI red but local green?** Compare toolchains first: CI jobs must install the
  `environment.lock` versions (pandoc/epubcheck) — `apt-get install pandoc` drifts
  (B26: Ubuntu shipped 3.7.0.2 vs locked 3.11 → cover-assertion failure and
  `xml:lang="C"` OPF-092 errors). Diagnose with `gh run view <id> --log-failed`,
  then diff the install step's versions against `environment.lock`. Fix forward —
  derive the version from the lockfile inside the job (the B26 pattern).

## Hardware profiles (all machines, 2026-12-28)

Five machines, one repo — the suite runs identically everywhere; times below are
machine-local wall time for the full `pytest -q` run (GUI tests included,
`QT_QPA_PLATFORM=offscreen`) plus one ONKYO sample conversion.

| Machine | OS | CPU | RAM | GPU | OCR backend | Env |
|---------|----|-----|------|-----|-------------|------|
| AMD desktop | CachyOS Linux 7.4.0 | Ryzen 9 7900X (12C) | 62 GiB | Radeon RX 7900 XTX (24 GB) | llamacpp / [ROCm](https://rocm.docs.amd.com) 10.2 (libggml-hip) | `~/miniconda3/envs/pdfs-to-epub` (py 3.12) |
| CUDA laptop | CachyOS Linux 7.4.0 | Ryzen 7 H 255 (8C) | 14 GiB | GeForce RTX 5060 Ti (16 GB) | llamacpp / CUDA (libggml-cuda) | `~/miniconda3/envs/pdfs-to-epub` (py 3.14) |
| M1 laptop | macOS 27.3.1 (MacBook Air 10,1) | Apple M1 (8C) | 16 GiB | Apple M1 (7-core GPU) | llamacpp / Metal | `~/miniconda3/envs/pdfs-to-epub` (py 3.12) |
| M1 Pro laptop | macOS 27.3.0 (MacBook Pro 18,1) | Apple M1 Pro (10C) | 32 GiB | Apple M1 Pro (16-core GPU) | llamacpp / Metal | `~/miniconda3/envs/pdfs-to-epub` (py 3.12) |
| Mac mini | macOS 27.3.0 (Mac mini 18,5) | Apple M6 (12C) | 16 GiB | Apple M6 (12-core GPU) | llamacpp / Metal | `/opt/homebrew/Caskroom/miniconda/base/envs/pdfs-to-epub` (py 3.12) |

Notes:
- **The CUDA laptop and the AMD host share one `/etc/machine-id`** — the CUDA laptop's install was cloned
  from the AMD host, so the machine-id does NOT distinguish the two Linux
  hosts (verified 2026-12-30: identical `8dcf020e…` on both, hardware per the
  table above). Identify fleet machines by hostname/hardware, never by
  machine-id — an identity check keyed on machine-id conflates the two.
- Linux machines run `pdfs_to_epub` via a `pdfs-to-epub` conda env named for the
  project; Macs use the same `pdfs-to-epub` env (see the Env column above).
- Mac mini's brew-cask conda layout is only reachable via `conda info --base`
  (see `docs/user/setup-macos.md`).
- `samples/` is gitignored and local-only — fresh checkouts need the ONKYO
  sample copied in, and the recommended larger archive sample (*Science and
  Invention* 1920-08, the §13 workload — `ia`/`curl` commands) is documented
  in the same place (see `docs/user/conda-env-setup.md` troubleshooting).

## Verified test results (2026-12-28, re-verified with all five machines)

Full suite (`.venv/bin/python -m pytest tests/ -q`) + one
`ONKYO_A-9030_datasheet_EN.pdf` conversion per machine (2 pages, `--pages 1-2`,
`--window off`; no `settings.yml` on any machine, so hardware auto-detection
applies; wall time from CLI `--json`). Suite state: 630 tests at `690a7c0`
(the suite grew with the completion-hook tests — item 41 — and the GUI
dry-run tests — item 42). This table is a dated snapshot anchored to that
sha — it is refreshed when a re-verification run happens, not continuously
(do not churn it on unrelated commits). The conversion here is the born-digital
fast path (no `--force-ocr`), so it is CPU/pandoc-bound and does not contend
with the GPU parallel sweep measured in `docs/user/benchmarking.md`.

| Machine | pytest | Tests | Conversion | Conversion time |
|---------|--------|-------|------------|-----------------|
| AMD desktop | 20.8 s | 630 passed | ✅ 1 EPUB | 2.4 s |
| CUDA laptop | 22.2 s | 630 passed | ✅ 1 EPUB | 2.6 s |
| M1 laptop | 28.6 s | 630 passed | ✅ 1 EPUB | 3.5 s |
| M1 Pro laptop | 25.8 s | 630 passed | ✅ 1 EPUB | 3.1 s |
| Mac mini | 20.7 s | 630 passed | ✅ 1 EPUB | 2.2 s |

(all five machines verified — the M1 Air rejoined the fleet on 2026-12-28
after a power-cycle.) The suite skips
nothing on any of these machines: the samples-dependent skips (cover,
surya-parsing) were promoted to generated-PDF tests (`helpers.make_pdf`), and
the integration test runs wherever pandoc is installed. GUI tests are included
(`pytest-qt` installed in every env; offscreen). The Linux-vs-macOS deltas were
fixed in `096e9b7` / `e3f2e26` / `9ac66bd` — see troubleshooting below.

OCR-backend note: the conversion column above is the born-digital fast path (the
embedded text layer serves both pages, so no OCR runs) — it is backend-independent,
and the [MLX](https://github.com/ml-explore/mlx) backend does not affect it. For OCR throughput, the Mac mini's M6 with the
MLX backend measured ~2.4× faster than [llama.cpp](https://github.com/ggml-org/llama.cpp) (17.5 vs 41.5 s/file on the A-9050
pages 1-8 `--force-ocr` workload); the M1 Pro machine is at parity with MLX. See
docs/user/benchmarking.md §12 and docs/user/surya.md §7.

## Remote machine verification

**Codified as `verify-fleet.sh` (roadmap 30)** — the sweep below as a script,
run after every release. It lives outside the repo (`~/fleet/scripts/` — the
script bakes in ssh aliases and per-host paths, setup-specific, roadmap 99):

```bash
~/fleet/scripts/verify-fleet.sh              # every fleet alias
~/fleet/scripts/verify-fleet.sh <alias> <alias>    # a subset
```

The `FLEET` list in the script and the alias list below are the same fact in
two places — when the fleet changes (a machine joins or leaves), update both
in the same change (the M1 machine rejoined 2026-12-28: script + this section updated
together).

Per ssh alias (one per fleet host; checkouts at `~/src/pdfs-to-epub`)
the script runs, in order:

1. **Pull** `--ff-only`, with machine-record conflict handling — stash/restore
   `environment.lock` / `benchmarks/history.jsonl` (the committed lock is the
   canonical snapshot; docs/dev/maintenance.md §Machine records).
2. **Gates** — pytest offscreen; ruff/mypy where `.venv` has them; `--verify`
   informational (machine-record drift is expected on non-snapshot machines).
3. **CLI smoke** — `--version`, `--check`, `--list-backends`.
4. **GUI smoke** — `--check` plus an offscreen live-probe with orphan check.
5. **End-to-end conversion** — one sample PDF with `--pages 1-2 --json`; checks
   rc, converted/failed/epub_failures, and EPUB existence.
6. **Cleanup** — remove the scratch dir.

It exits 0 only if every step on every machine passed. The manual steps below
remain the fallback for a machine the script cannot reach:

1. `git pull --ff-only` — if `environment.lock` shows locally modified, the
   committed file is the canonical snapshot: `git checkout -- environment.lock`
   before pulling, then re-record on the machine if its own facts matter
   (docs/dev/maintenance.md §Machine records).
2. Gates: `pytest tests/ -q` (plus `ruff`/`[mypy](https://mypy-lang.org/)` where `.venv` has them).
3. CLI smoke: `./pdfs-to-epub.sh --version`, `--check`, `--list-backends`.
4. GUI smoke: `./launch-gui.sh --check`; start the GUI, confirm it stays alive,
   kill it, confirm no orphan.
5. End-to-end: one sample PDF with `--pages 1-2 --json` — check rc,
   converted/failed/epub_failures, and that the EPUB exists.
6. Remove the /tmp artifacts.

The 2026-12-28 sweep found the session's only real bug this way: the documented
`pip install -e '.[dev]'` produced a venv that could not run the suite (fixed
in `f849590` — docs now specify `.[dev,gui,metadata]`, pinned by
`test_docs_sync.py`).

## Shared test scaffolding (`tests/helpers.py`)

Repeated test-side boilerplate lives in `tests/helpers.py` — import it with
`from helpers import ...` (pytest inserts the first parent directory without an `__init__.py` — here `tests/`, which has none — into `sys.path`):

| Helper | Use |
|---|---|
| `touch_pdf(path)` | write a placeholder PDF at `path` (creates parents) |
| `make_pdf(pages)` | build a minimal valid PDF (real text layers / image XObjects, hand-written bytes) → bytes |
| `layout(tmp_path, names)` | `src/` + `out/` under `tmp_path` with one placeholder PDF per name → `(src, out, [pdfs])` |
| `write_md(out, stem, text)` | write `<out>/<stem>/<stem>.md` (the OCR write shape) and return it |
| `settings_file(tmp_path, content)` | write `tmp_path/settings.yml` → path |
| `fake_hw(**overrides)` | the full `hardware_json()` dict the end-to-end tests inject |
| `fake_backend(record)` | OCR-backend fake that writes the [Markdown](https://daringfireball.net/projects/markdown/) and records the call — `.calls` holds one **dict per call keyed by argument name** (`calls[0]["force_ocr"]`, `calls[0]["pdf_path"]`, …): never index positionally, so appending a backend kwarg never shifts existing assertions |
| `no_conda(monkeypatch)` / `no_epubs(monkeypatch)` | silence CLI conda activation / background EPUB spawn |
| `no_gui_epubs(gui, monkeypatch)` | silence pandoc spawning in the GUI worker |
| `load_gui_module()` + `qapp()` | offscreen `pdfs-to-epub-gui.py` loader + singleton QApplication |

Tests import these instead of re-defining them inline; a helper missing from
`tests/helpers.py` that is used in 2+ test files belongs there.

**Second-run trap:** tests that call `cli.main()` (or `process_pdf`) twice to
compare a flag against its default must use **separate output directories** —
the resume check skips an already-done PDF in the same output dir, so the
second run never reaches the code under test (the consensus/born-digital
wiring tests pin this pattern).

## How the tests are grouped

`tests/` is organized by *what kind of thing is under test*, not by module.
Three layers of tests:

**1. Real pure-logic tests** — no subprocess, no GPU, no filesystem side effects
outside `tmp_path`. Fast and unconditional.

| File | Covers |
|------|--------|
| `test_eta.py` | `eta.py` — `eta_seconds` / `rolling_avg` / `format_eta` |
| `test_json_utils.py` | `json_utils.py` — `load_json` / `save_json` / `emit_json` |
| `test_settings.py` | `settings.py` — validation / load / save / `--json`; roadmap 96 — the cap keys (`max_hours` non-negative float with the default fallback, `min_pages`/`max_pages` non-negative ints or None, `max_size` "auto"/int or None); roadmap 159 — the copy-back keys (closed resolver/layout choices with the unset fallback, stripped-string roots, save/load round-trip) |
| `test_new_features.py` | `--setup` report, conda facade, interruptible sleep |
| `test_metadata.py` | `metadata.py` — front-matter injection, heading fallback, date path |
| `test_lang.py` | `--lang` flag / settings key flows into front-matter lang |
| `test_hardware.py` | `hardware.py` auto-detect thresholds (probes monkeypatched) |
| `test_ocr_backend.py` | `ocr.py` registry / backend factory (no GPU) |
| `test_orchestration.py` | shared layer: `window_hours`, `epub_jobs`, `conda` facade |
| `test_output_validation.py` | output-dir resolution, `find_pdfs` symlink-skip, containment |
| `test_parse_settings_resolve_context.py` | `parse_settings` + `resolve_context` |
| `test_pdfium.py` | `pdfium.py` — the B116 PDFium serialization lock: exclusive across threads (mechanism), re-entrant (the nested sessions — cover/consensus rasterise through their own session's document — fail instead of hang), `rasterize_page` serialized on direct calls, and per-site crash-shape pins (eight concurrent site+probe runs against a recording fake pypdfium2 — no two PDFium intervals may overlap; the overlap assertion is regression-sensitive) |
| `test_pipeline_paths.py` | `md_path_for` / `epub_path_for` path math |
| `test_pipeline_stages.py` | `pipeline.py` stage/orchestrator failure seams (roadmap 149 — hermetic; faked OCR backend): run_pipeline handled-failure counting + auto-detect, run_full_pipeline deferral / un-creatable output dir / metadata-error surfacing, process_pdf failed/deferred/metadata paths, run_single_pdf ServerUnhealthy propagation, `_backend` default resolution, resolve_output_dir containment guard, cover_for resolve fallback, cli_main help/list-refusal branches, `__main__` entry via runpy |
| `test_platform.py` | `platform.py` dispatch (25 tests, monkeypatched OS calls) |
| `test_progress.py` | `progress.py` status round-trips + locked atomic writes; roadmap 89 — abandon_caps section (record/load, validation, normalization); roadmap 98 — `deferred` in VALID_STATUSES (round-trip retained on load); roadmap 124 — `converted` in VALID_STATUSES (round-trip + `converted_at` stamp coexisting with the drain's `done`/`finished_at`), converted is a rebuild done-candidate but never a done-skip (`resolve_resume`/`epub_rebuild_due`/`resume_existence`) |
| `test_liveness.py` | Liveness / throughput telemetry (roadmap 132) — verdict scenarios on a fake clock (healthy progressing · stalled book reads frozen · slow-but-moving never false-frozen · recovery after a stall · no-data startup · a book anchored at dispatch without chunks reads frozen past the window · a completed/failed book's anchor clears), the rate-window undecidability (fewer than two events), the emitter contract (one record per interval to the status file AND the emit seam, `[LIVENESS]` prefix on both, ts + verdict fields, best-effort — a raising tracker never kills the emitter) |
| `test_stage_chain.py` | pipeline stage chain composition + result shapes |
| `test_verify.py` | `verify.py` snapshot/restore facade (probes monkeypatched) |
| `test_check_latest_deps.py` | `scripts/check-latest-deps.py` — dependency survey tool (http monkeypatched) |
| `test_init.py` | package `__init__` lazy-import surface |
| `test_epub.py` | `epub.py` `sanitize_markdown` (pure file transform) |
| `test_epub_build.py` | `epub.py` pandoc build seam + CLI entry (roadmap 149 — hermetic; `run_text` patched at the module/shared-subprocess_utils seams per namespace semantics): deterministic-vs-transient retry classification + linear backoff, timeout/missing-pandoc/generic-error failure shapes, strict-epub epubcheck gate (bad lines fail / warn-only / raising probe tolerated), `__main__` block via runpy (validation exit 2, success exit 0 with --output/--cover, failure exit 1) |
| `test_archive_paths.py` | `archive_paths.py` `resolve_in_archive` — shared archive-relative resolution (roadmap 113): exact/suffix match, fragment+query strip, percent-decode, empty→None |
| `test_repair_markdown.py` | `repair.py` markdown repair mode (roadmap 71/72 — hermetic; markdown fixtures, roadmap-75 atomic writes; CLI wiring + GUI-bridge ignore) |
| `test_repair_epub.py` | `repair.py` EPUB repair mode (roadmap 72 + 75/77/78 — hermetic; zip fixtures, monkeypatched epubcheck probe; guards, structural doctor, corpus-scale performance; CLI wiring + GUI-bridge ignore) |
| `test_repair_rebuild.py` | `repair.py` `--fix-epub --rebuild` mode (roadmap 74 — hermetic; monkeypatched make_epub seam; CLI wiring) |
| `test_repair_undo.py` | `repair.py` undo mode (roadmap 103 — hermetic; backup sniffing, walk-restore, dry-run, CLI wiring, bridge ignore) |
| `test_repair_triage.py` | `repair.py` triage verdicts + reprocessing queue (roadmap 73/80 — hermetic) |
| `test_retry_policy.py` | Cross-resume retry cap (roadmap 88) — tier boundaries (<250 pp: 3 · 251–500: 2 · 501–1000: 1 · 1001+: 0; unmeasured → smallest-book cap), fixed-override resolution + clamp, terminal-failure recorder (counter increment, cap exhaustion → `retries-exhausted`, reason/timestamp persistence, fixed cap skips the page-count probe), manager-kill consumes nothing; hermetic via monkeypatched page-count probe + real tmp progress files |
| `test_calibre.py` | `calibre.py` push — no-CLI path returns False, never raises |
| `test_cleanup.py` | `cleanup.py` `delete_intermediate_markdown` (EPUBs survive) |
| `test_copyback.py` | `copyback.py` remote-EPUB copy-back (roadmap 128) — `norm_stem`/`parse_mappings`/`resolve_path_key` (relative keys, legacy absolute keys, prefix-boundary safety), `stage_remote` (argv shape for both the ssh `HOST:REMOTE_DIR` and bare local directory forms — roadmap 151 — + exclusions + mkdir + bad specs incl. the missing-local-directory boundary error, rsync monkeypatched), `load_matches` (matcher `--json` contract — status/candidate filtering, whitespace-normalised keys, non-list payload), `copy_book` (overlay + stem rename), `verify_copies` (roadmap 153 — byte-for-byte post-copy check: clean copy, content/size/missing-destination mismatches, renamed + subdir placement), `run_copy_back` under both resolvers (foldered/flat layouts, skip semantics incl. the legacy absolute fallback, epub-only, unresolved branches, dry-run, idempotent re-run, marker preservation, verify-failure + bounded-retry-failure stays unmerged + the re-run recovery path, roadmap-157 retry heals a transient copy failure) + the CLI surface (end-to-end merge, `--json` contract, every validation conflict incl. the settings-keys error wording, the stage path, the GUI-bridge ignore, roadmap 159 settings defaults — the roots/resolver/layout come from the settings keys and the CLI flags win); hermetic via tmp trees + a generated matcher executable |
| `test_copyback_integration.py` | Copy-back staging with real rsync (roadmap 151 — opt-in `-m integration`; rsync is the only real dependency, no GPU/conda) — a bare local directory spec stages the tree end-to-end through the CLI (`--copy-back-stage` → `--copy-back-staging` → merge): the `*.lock`/`.checkpoint` exclusions travel nowhere, the tree's contents stage, and the done book merges into the production tree with its library-relative progress key. Pins the real rsync surface (argv list, trailing-slash normalisation, exclusions) the hermetic tests cannot (they monkeypatch the subprocess seam) |
| `test_cover.py` | `cover.py` cover image extraction |
| `test_surya_checkpoint.py` | Mid-book checkpointing (roadmap 97) — `_save_checkpoint`/`_load_checkpoint` round-trip + manifest shape, validation (stale page count discards + removes the folder, undecidable keeps, corrupt fragments drop individually, absent checkpoint empty); integration: chunked dispatch (25-page chunks, boundary pages carry through, checkpoint consumed on completion), resume from a seeded checkpoint (only remaining pages dispatched, seeded + fresh content), abandon-then-continue (WallTimeAbandoned mid-book keeps the checkpointed pages, the resume continues), stale-count discard on resume, fully-checkpointed book needs no dispatch, small books keep the single-dispatch shape with no checkpoint folder; roadmap 132 — the liveness event sequences (anchor at dispatch, one response event per completed chunk with cumulative counts — chunked + single-dispatch shapes, anchor clear on completion/abandonment/zero-dispatch, raising tracker never kills the book); hermetic via injected page plan + a per-chunk results fake |
| `test_surya_subprocess.py` | `surya_worker.py` OCR process seams (roadmap 149 — hermetic; fake procs script stdout/exit codes/slice timeouts/health verdicts): `_run_ocr_subprocess` success drain + tracker clear, deadline timeout kills the group and raises (slice expiries alone never time out), health verdict defers with ServerUnhealthy, unstartable (FileNotFoundError/OSError) returns None, reader-thread failure tolerated; `kill_current_ocr`/`_kill_ocr_group` killpg-with-plain-kill-fallback semantics; `surya_ocr_path` lookup order (PATH → conda env bin → None); `ensure_surya_ocr` delegation; `_save_checkpoint` manifest-write failure (fragments survive); `run_surya_single` failure shapes (unhealthy-server deferral, None OCR result, missing/corrupt results.json, empty Markdown, md write failure) + page-mode recording + quality-write and progress-cb tolerances; `SuryaBackend` availability/run delegation; `_auto_parallel` delegation; `process_batch` sequential collect; `__main__` CLI block via runpy (success exit 0, failure exit 1, validation exit 2) |
| `test_surya_parsing.py` | `surya_worker.py` reading-order + markdown parsing helpers |
| `test_quality_report.py` | `surya_worker.py` `quality_report` aggregation |
| `test_toc.py` | `toc.py` `chapterize` heading demotion |
| `test_bug_fixes.py` | B1/B2/B3 audit fixes — cleanup parents, stale .progress.json, quarantine |

**2. End-to-end tests** — `run_single_pdf` / `run_full_pipeline` / `process_pdf` /
`cli.main()` / `ConversionWorker` with the OCR subprocess monkeypatched out; real
filesystem, real progress file. `tmp_path` everywhere.

| File | Covers |
|------|--------|
| `test_agreement.py` | Sampled agreement cross-check (roadmap 46) — word_jaccard (identical 1.0 / disjoint 0.0 / both letter-less None / case+punctuation normalisation / partial-overlap fraction), sample_pages spread with endpoints + no duplicates + k=1 single page, AgreementRule protocol conformance + rescue of an agreeing invisible layer at the trust bar + text layers never rescued + demote below the re-OCR bar + FLAG band boundary + per-page score recording + empty pages / all-transcribes-failing / no-pdf-path undecidable paths + default seam routes through tesseract_transcribe at the configured DPI, THRESHOLDS single-sourcing of the agreement constants, run_surya_single integration (invisible layer rescued to text skips OCR + quality.json agreement_scores; demoted layer routes to OCR; FAIL aggregate queues reprocessing with reason agreement-fail); hermetic via injected transcribe seam + monkeypatched rule class |
| `test_book_quality.py` | Book-level quality gate (roadmap 47) — book metrics (case/punctuation/digit normalisation, distinct-form counting, undecidable guard, artifact fields single-sourced from text_quality.page_metrics), BookQualityRule protocol conformance + pass/flag at BOOK_FORM_RATIO_MIN + undecidable inputs (empty/no-vocab/few-forms) + finding detail, append_reprocess_queue JSONL + failure not fatal, run_surya_single integration (low-quality OCR output flags and queues; clean book passes without queue); hermetic via make_pdf + injected vocabulary |
| `test_lm_correction.py` | Quality-gated LM post-correction (roadmap 48) — chunk_markdown (paragraph-atomic packing under the cap, text preservation, empty input), change_ratio/cer (identical zero, repair low, rewrite high, empty edges), verify_correction (rewrite-cap + structural non-regression — dropped inline tags, dropped pipe rows, lost front matter — + word-form non-regression + empty-output rejection, undecidable-ratio pass-through), correct_markdown/correct_book (prompt shape, failed/empty-chunk fallback, front matter + HTML table protection verbatim with surrounding layout preserved, verified vs rejected end-to-end), run_lm_correction queue consumer (dedupe by source, archaic-era skip of book-quality flags with agreement-fail corrected regardless, missing-markdown + already-corrected skips with crash-recovery retry when the backup is identical to the Markdown, original backup + in-place corrected write, EPUB rebuild call + failure recording, Calibre push of rebuilt EPUBs — success/False/raising recorded never fatal (roadmap 61), report JSONL, malformed lines, empty queue no-op), per-chunk progress lines with ETA gating through emit (roadmap 59), transient-failure chunk retry with backoff (roadmap 60), MLX adapter (availability probe, make_mlx_generate None without the backend, process-level model cache + chat-template rendering + PDFS_EPUB_LM_MODEL override via a fake mlx_lm), remote backend (roadmap 67 — make_lm_generate selects remote_generate under PDFS_EPUB_LM_BASE_URL and falls back to MLX without it, the chat-completion payload + model/auth/timeout pins + the empty-base-URL guard via a fake urlopen, backend failure keeps the original through the retry budget), THRESHOLDS single-sourcing; hermetic via injected generate seam + fake mlx_lm module + fake urlopen |
| `test_cli_integration.py` | CLI `main()` — dry-run JSON, converted/failed/skipped, keep-markdown, progress bookkeeping; roadmap 89 — `--max-hours` invalid-value exit 2, wiring into the per-PDF call (default 3), resume deferral (code 5), abandoned-result reporting without failure; roadmap 96 — the `max_hours` settings key feeds the CLI when the flag is absent, and the explicit flag wins over the key |
| `test_consensus.py` | Cross-engine consensus gate (roadmap 37) — confidence-floor/degeneracy selection, [Tesseract](https://github.com/tesseract-ocr/tesseract) comparison + block flagging, quality.json merge, default path untouched, pipeline/CLI wiring; hermetic via injected transcriber |
| `test_pattern_review.py` | Batched pattern review queue (roadmap 56) — extract_edits (space-repair instances + context, no-op/empty edges), classify_edit (every operation name), confidence_for tiers, group_patterns (identical-pair grouping + reasoning + count-descending order), make_batches (batch sizing + hard-case flagging), find_markdown (flat/nested/glob-hostile/missing), record_decision (JSONL append + swallow), run_pattern_review (corrected books reviewed, missing skipped, malformed lines, no report), apply_accepted (accepted patterns applied to rejected books + backup + spot-check, no-decisions no-op), CLI wiring (--pattern-review / --pattern-apply exit codes + --json purity) + GUI-bridge ignore; hermetic via fixture diff pairs |
| `test_corpus_verify.py` | Corpus verifier (roadmap 58) — clean-EPUB baseline + epubcheck-unavailable recording + ERROR/FATAL-line findings (warnings ignored), U+FFFD/literal-emphasis/page-span-leak/malformed-tag/missing-image findings with contrasts, corrupt-zip + directory-named-EPUB never-raise paths, date-match finding + matching-clean + undecidable-no-finding, audit_corpus summary + JSONL + missing-dir ValueError, exit_code_for, CLI `--corpus-verify` exit codes (0/1/2) + `--json` summary, GUI-bridge CLI-only ignore; hermetic via zipfile fixtures + monkeypatched epubcheck probe |
| `test_epub_text.py` | EPUB paragraphisation heuristics (roadmap 52) — wrapped-line joining, paragraph boundaries at sentence end, line-end hyphen repair (lowercase joins / uppercase keeps the compound), drop-cap rejoin ("I" exempt), page-break merge after a clause, whitespace collapse, front-matter/code-fence/structural pass-through, make_epub scratch-copy wiring; hermetic, no pandoc |
| `test_gui_worker.py` | GUI `ConversionWorker` — skip/done/failed loop, signals, resume + LM post-correction stage (roadmap 62): absent-backend warning, stage run with Calibre gating, dry-run skip; roadmap 89 — abandoned-book resume deferral (+ dry-run mirror), WallTimeAbandoned recorded as an abandonment (skipped, never failed; no retry event); roadmap 98 — ServerUnhealthy recorded as a deferral (skipped, never failed; `[DEFERRED]` logged); roadmap 96 — `max_hours` settings key threads into the abandon deferral + `run_single_pdf` + the abandonment record, page-band/size-cap settings apply the CLI's discovery filters to the picked list; empty run records `no_work_reason` naming the filters that emptied the list (the status bar surfaces it), a non-empty run leaves it empty; GUI `RepairWorker` (roadmap 84) — the markdown mode end-to-end through the real repair runner (emit seam streams the table into the log signal, summary + backup land), the plain_markdown threading (roadmap 147 — hand-written emphasis stays raw through the GUI seam, the default pass escapes the same content — the contrast pins the keyword), the usage-error empty summary (never a raise), the EPUB mode's modifier dispatch (rebuild/jobs/epubcheck/backup_ext/dry_run reach the runner unchanged), undo mode end-to-end through the real runner (roadmap 103 — the backup restores onto its original and is removed, the summary lands) |
| `test_helper_failure_modes.py` | Shared-fake failure modes (B48/B49/B50) — fake_backend `available=False` reaches the unavailable-backend warning (control: available returns None), raising `run` fails `run_single_pdf` (control: default succeeds), fake_ocr_writing_results `rc=1` makes `run_surya_single` return None with results.json still written, no_epubs `rc=1` records a CLI EPUB failure (epub_failures 1, rc 1), no_gui_epubs `rc=1` marks the worker's file failed after retry exhaustion; hermetic via the shared helpers + FakeProc |
| `test_inbox.py` | Inbox watcher mode (roadmap 38) — size-stability guard, quarantine record + containment, re-drop policy, report shape, observation window ([watchdog](https://pypi.org/project/watchdog/) + polling fallback); CLI `--inbox` end-to-end (quarantine on failure, unchanged re-drop skip, validation exits, `--json` quarantined field) |
| `test_layout.py` | Layout-aware structure pass over OCR'd pages (roadmap 35) — boilerplate stripping, heading-level preservation, list rendering, table/TOC pass-through, image parity, footnote/code role refinement via bbox coordinate conversion, annotation cache with fingerprint invalidation, run_surya_single integration (quality.json `layout` record + flag-off base path unchanged), CLI/GUI-bridge flag wiring; hermetic via injected `layout_fn` ([Docling](https://github.com/docling-project/docling) never required) |
| `test_ocr_preprocess.py` | OCR-path preprocessing (roadmap 53) — bitmap→gray/gray→BGR conversion, Otsu threshold (bimodal + single-class) + binarise, Sauvola adaptive thresholding under an illumination gradient, deskew angle estimation (sign recovery + blank-page guard) + needs_deskew gate, TSV mean confidence + noise-line drop (malformed rows skipped, all-noise empty), tesseract_transcribe integration (low-confidence Otsu retries with Sauvola and keeps the better result; high-confidence single pass; noise lines dropped; subprocess failure and missing binary degrade to None); hermetic via monkeypatched tesseract + make_pdf |
| `test_ocr_timeout.py` | Page-count-scaled OCR timeout (B45/B99) — ocr_timeout_seconds floor/per-page arithmetic (boundary 240 pages; 314/530/679/682/777/1088-page calibrations incl. the observed slow-MLX dense-scan plans), run_surya_single dispatches a 400-page plan in 25-page chunks with the chunk-scaled timeout + per-chunk `--page_range` (roadmap 97), unprobeable PDF degrades to the 1 h floor; hermetic via injected page plan + fake OCR subprocess |
| `test_pipeline_run.py` | `pipeline.run_pipeline` — counting, early-skip, abandoned (roadmap 89), deferred (roadmap 98) |
| `test_quality_rules.py` | Quality-rules harness (roadmap 55) — Finding shape, QualityRule protocol conformance, evaluate ordering + raising-rule skip + empty rules, merge_findings rules key + empty untouched, threshold registry completeness + single-sourced values |
| `test_run_state.py` | Extracted CLI conversion-loop orchestrator (roadmap 27) — converted/failed/dry-run/early-EPUB-rebuild/done-skip branches, window interrupt + drain, counters + progress bookkeeping; roadmap 89 — abandoned-result recording (status + cap, no retry event), resume deferral/re-attempt (cap raised · disabled · force bypass), heartbeat counts abandoned as completed; roadmap 98 — deferred-result recording (status + counter + `[DEFERRED]`, no retry event) and resume re-attempt for free; roadmap 132 — liveness tracker wiring (installed during the run, cleared in the finally, status file + `[LIVENESS]` emit seam) + the `liveness_interval` <= 0 disable hatch; roadmap 124 — the live `converted` status write at worker completion (recorded before the drain's `done`), no live write for failed results, and the write is best-effort (a raising status write never kills the worker or the run); roadmap 125 — the heartbeat counts the live-converted books alongside the drain count (direct `_emit_line` pin: `total_converted + len(live_converted)`, each book counted exactly once across the flip), the worker tracks the live path at the write seam BEFORE `set_status`, tracking survives a raising write, and `handle()`'s flip discards the live entry; hermetic via injected callables (the 124 tests add a recording seam on `set_status` — the filesystem stays real) |
| `test_server_health.py` | Surya server health guard (roadmap 98) — `server_health` units (backend resolution env/auto, sentinel read, URL resolution incl. `SURYA_INFERENCE_URL`, `/health` probe, token-progress JSON + Prometheus forms + absent-counter None, one-shot check retry + cold start + stale-sentinel cold start (dead pid B105; pid-null docker runtime B111) + external-URL/live-pid/pid-null-non-docker defers, monitor failure streak + token-wedge verdict) + deferral propagation (`ServerUnhealthy` → deferred status dict, no retry event, resume for free, batch deferred count); hermetic via monkeypatched urlopen/sentinel/clock/env |
| `test_structure.py` | Structure-aware born-digital extraction (roadmap 34) — heading tiers, list markers, boilerplate stripping (page numbers + repeated headers/footers), paragraph joining, table detection, [pymupdf4llm](https://pymupdf.readthedocs.io/pymupdf4llm/) enhancement + page-mismatch fallback, flat-text fallback, run_surya_single integration; column/margin reading order (roadmap 51) — `_column_bands` two-band detection + single-column/thin-side/vertical-disjoint/sub-floor-gutter None paths, `_assemble_lines` margin-not-interleaved (body first, notes after, no mixed lines; single-column contrast interleaves), table-page guard (cells stay per row), spanning head reads first + left-before-right columns; two-column and margin-note PDF integration via make_pdf's explicit x/y lines; hand-written PDFs via make_pdf's lines |
| `test_text_quality.py` | Text-layer quality gate (roadmap 45) — page metrics (U+FFFD ratio, dictionary hit rate decidable/undecidable/no-vocab, short/long token shares, alphabetic ratio), verdict gates (garbled + lexical implausibility demote; suspect U+FFFD + artifacts flag; clean passes), TextLayerRule protocol conformance + per-page score recording + book-level Finding + empty pages, bundled vocabulary load + missing-file fallback, run_surya_single integration (damaged layer demoted to OCR + quality.json rules/text_scores; clean layer passes and skips OCR); hermetic via make_pdf + injected vocabulary |
| `test_walltime_policy.py` | Per-book wall-time cap (roadmap 89 — `--max-hours`) — walltime_policy units (DEFAULT_MAX_HOURS 3, make_deadline 0 disables, abandon_retry_due truth table, WallTimeAbandoned type), progress abandon storage (record_abandonment round-trip, abandon_caps section survives other writers + numeric-only validation, legacy-key normalization, no retry event — manager-kill semantics), surya enforcement (effective timeout = min(per-call, remaining wall time); wall-bound timeout raises WallTimeAbandoned, per-call timeout stays a normal failure, spent cap raises before the call), pipeline abandonment (process_pdf status "abandoned", run_single_pdf re-raise, run_full_pipeline abandoned flag); hermetic via fake_backend run_error + fake OCR subprocess |

**3. GUI widget tests (pytest-qt, the `gui` marker)** — `test_gui_widgets.py` (73
tests). Drives the real `MainWindow`/`SettingsDialog` offscreen via the
`qtbot` fixture and `QTest` clicks; widgets are located by `objectName`. The
offscreen platform is pinned process-wide at `tests/conftest.py` module
level (canonical home — roadmap 111; conftest is imported before every test
module, before any fixture runs, because pytest-qt's session fixture creates
the app from the ambient environment, which would otherwise pick wayland/xcb
where `QTest.keyClick` is not delivered to window-scoped shortcuts; B81
class — found on the roadmap 84 pass). Covers:

- construction and objectName findability; the Help button's far-right header
  placement and the Help dialog's rich-text About panel (project link, MIT
  license, author, usage summary);
- empty-list Convert disabled; add/clear list state; dry-run checkbox defaults unchecked (roadmap 42); theme toggle; log toggle;
- the log console's automatic scrollbar + stick-to-bottom autoscroll; the
  settings.yml editor's monospace font (construction + `_apply_fonts`); the
  Convert hover affordance (running → "Pause" under the pointer, reverts on
  leave, click pauses); the Cancel button's red background while a run is in
  flight and its revert at run end, and the yellow "Stopping…" indication
  after Cancel is clicked (status bar explains the current file finishes
  first; label + theme styling revert at run end); the empty-run reason on the
  status bar (the worker's `no_work_reason` surfaces as "Done — 0 of N PDF(s)
  matched — …" instead of the bare zero counts);
- the 2026-12-31 interaction batch: Remove/Clear confirmations (decline keeps
  the queue, accept acts), the mid-run close confirmation (decline keeps window
  + run alive, accept proceeds), the list auto-scroll to the active file, the
  queue-entry display (name + size, full path in tooltip + item data) with the
  cached page-count annotation, the Open Output button (disabled until an output
  folder exists, then opens it via QDesktopServices), the keyboard shortcuts
  (Ctrl+Return start/pause/resume, Escape cancel — window-scoped; focus grabbed
  so the delivery is faithful on xcb as well as offscreen), the ETA basis
  tooltip, and the window geometry persistence (QSettings round-trip; the
  offscreen platform drops x, so x is pinned loosely across platforms). An
  autouse fixture auto-answers `QMessageBox.question` so pytest-qt's
  teardown-close of a mid-run window never blocks offscreen;
- settings dialog running-hours/save-logs toggles; on-complete field round-trip (roadmap 41); cap controls round-trip (roadmap 96 — wall-time spinbox, min/max-pages spinboxes, Off/Auto/Fixed size combo + MB spinbox, 0/Off → the disabled settings values); out-of-range cap values preserved on dialog open (B104); values round-trip; the 🔄 Defaults label pin + the Defaults button refilling every field from `default_settings()` (fonts compared against the resolved default families, since DEFAULTS carry "" = auto-resolve);
- repopulate-failed honours `preserve_folders` (B30); empty-list warning;
- the pre-run ETA label (roadmap 39 — estimate on file-list change, reset on clear);
- the inbox watcher pane (roadmap 40 — hidden-by-default toggle, folder-choose
  scan populating the queue with the quarantine folder excluded, partial-file
  skip, dialog-driven folder pick, Quarantine Failed moving + fingerprint
  record + queue pruning, Retry Failed re-queue + drain start, action-button
  gating) and the inbox auto-scan timer (roadmap 107 — the timer runs only
  while the checkbox is checked, the pane visible, and an inbox folder set,
  and every state change re-gates it; a timer-driven tick rescans between
  runs and skips while a run/repair is in flight; B107 — closing the window
  stops the timer, pinned by `test_close_stops_inbox_auto_scan_timer`: a
  parented QTimer outlives the window close, and the leaked window's ticks
  ran during every later test's pytest-qt event processing, saturating the
  loop with each tick's synchronous stability-poll sleep);
- the repair surface (roadmap 84 — the 🔧 Repair button opens the
  RepairDialog: defaults + the mode selector disabling the EPUB-only
  modifiers under Markdown mode and the plain-Markdown modifier outside it
  (roadmap 147 — enabled under Markdown mode only) + the backup mapping
  mirroring the CLI's --backup rule; the button hands the dialog to
  `_start_repair` with the path prefilled from the resolved output folder;
  `_start_repair` launches
  the worker with the dialog's choices, disables Convert/Repair, opens the
  log console, and the finished verdict re-enables the controls with the
  status bar carrying the triage verdict — findings vs clean + the queued
  count; an empty summary reports failure; empty/nonexistent paths warn and
  launch nothing).

Skips nothing; never starts OCR or pandoc.

**4. Integration-gated golden test** — real subprocess, selected by
`pytest -m integration` (they also run in a default suite when pandoc is
present): `test_epub_integration.py` (8 tests, `@pytest.mark.integration`,
needs pandoc):

- sanitize→epub golden;
- golden-fixture [epubcheck](https://github.com/w3c/epubcheck);
- cover embedded in EPUB;
- EPUB 3.3 accessibility metadata;
- legacy-emphasis renders as `<strong>`/`<em>` (the B46 escape preserves real emphasis — the magazine lesson);
- `<b>**…**</b>` index entries stay literal (the magazine ch213 guard);
- heading math passes the strict gate (mathml property declared post-build — B82);
- repair-EPUB pandoc output clean (B87/B88).

**Script tests** — `test_setup_scripts.py` (11) +
`test_setup_scripts_isolated.py` (26) exercise `setup.sh` / `launch-gui.sh` /
`pdfs-to-epub.sh` / `scripts/ensure-env.sh` / `scripts/lib/env.sh` via
subprocess (never creates envs, never installs). The isolated file also drives
`env_nvidia_backend_fallback` and `env_all_env_python` hermetically (device-
node check pointed at fake paths). The fleet scripts' own test suite lives
outside the repo in `~/fleet/tests/` (roadmap 99).

**Other focused tests:**

| Test file | Covers |
|---|---|
| `test_benchlog.py` | benchmark row schema + `bench.py` wiring |
| `test_born_digital.py` | born-digital text-layer fast path |
| `test_cli_help.py` | CLI help surface (AGENTS.md §Conventions "CLI help surface") — every long flag carries a unique single-dash short alias; the gui_bridge mirror carries the identical mapping; both parsers register options in hyphen-insensitive alphabetical order; help strings carry no internal references (roadmap items, B-numbers) |
| `test_cli_list_backends.py` | `--list-backends` inventory |
| `test_conftest_budget.py` | suite-runtime budget guard (roadmap 143 — B107 lesson) — `check_duration_budget` fed with synthetic reports (no timing dependency); the conftest hook accumulates per-test durations and the session-end check fails an over-budget run printing the ten slowest tests |
| `test_epub_jobs.py` | `epub_jobs.py` tracker + job seams (roadmap 149 — hermetic; fake procs script exit codes): EpubJobTracker `kill_all` outcome contract (exited keeps rc / live killed reports -1 / poll failure -1 / entries consumed), `_kill_proc` best-effort tolerances, `_wait_one_job` cancel + timeout seams, `_backoff_wait`'s cancel-aware wait, `wait_all` timeout + stop reaping, `make_epub_job` argv shape (--strict-epub / --cover only when requested / existing), `run_completion_hook`'s warn-only OSError branch |
| `test_epub_retry.py` | `retry_failed_epubs` bounded retry + backoff + cancel |
| `test_gpu_warning.py` | GPU-detected-but-disabled warning |
| `test_gui_bridge.py` | CLI-args → settings.yml bridge; roadmap 96 — the cap flags map onto their settings keys (`--max-hours` → `max_hours`, `--min-pages`/`--max-pages` → `min_pages`/`max_pages`, `--max-size` → `max_size`) with warn-and-skip on invalid values |
| `test_imports.py` | CLI imports on a bare install — no optional extras |
| `test_info.py` | `--info` hardware report — table + JSON carry the probed values (every cached hardware probe patched to known values; `@cache` cleared around each test; B53/B54) |
| `test_on_complete.py` | post-conversion completion hook — item 41: shared runner + settings key + CLI wiring |
| `test_pages.py` | `--pages` range parsing |
| `test_power.py` | power sampler platform backends + µW/mW unit rules — item 43 |
| `test_refactor_helpers.py` | refactor-helper public surface |
| `test_repo_hygiene.py` | repo-hygiene pin (AGENTS.md §Repo hygiene) — tracked files carry no personal-setup tokens outside the sanctioned files |
| `test_release.py` | `scripts/release.sh` — release automation (roadmap 83): preflight checks (on main, clean tracked tree — untracked pass, non-empty Unreleased, tag absent), semver bump arithmetic, dry-run no-mutation, full-run version bump + Unreleased rename + commit + tag push; stubbed gh/curl + fixture git repo with a bare origin; the 6582418 SIGPIPE regression pin on a >64 KB section |
| `test_security.py` | docs/dev/security.md mechanical rules |
| `test_settings_warning.py` | report-only settings.yml nudges — stale `parallel` pin + unknown keys (roadmap 114) |
| `test_calibre_warning.py` | calibre startup nudge — enabled + unusable target warns once before work (roadmap 110) |
| `test_skills.py` | Agent Skills frontmatter pin (roadmap 101) — every `skills/<name>/SKILL.md` matches the spec (agentskills.io/specification): the name grammar + directory-name match, description length, body under 500 lines |
| `test_static_assets.py` | GUI/docker static assets exist |
| `test_summary.py` | run-summary format |
| `test_viewer.py` | progress TUI |
`tests/test_docs_sync.py` pins that every `tests/test_*.py` file is named in
this section and that every name listed exists.

Current snapshot: see `pytest tests/` for the current counts (CI floor 90%; see `.github/workflows/ci.yml`). Drift expected; the floor, not this number, is the contract.

## Rules (AGENTS.md "Tests")

- Every function in the `pdfs_to_epub/` library modules has a real test, unless it genuinely cannot be tested.
- Nothing is skipped vacuously: a GPU/conda/subprocess/machine-dependent path either gets a real monkeypatched test (preferred — see test_hardware.py, test_verify.py) or is covered by the integration-gated golden test.
- Skip-stubs (`pytest.skip`) are only for paths that cannot run hermetically; a skip must name the reason and the reason must still be true today.
- Do not commit a `tests/` change that leaves the suite red.
- Every assertion must be able to fail. Tautologies pass silently — avoid
  `x == y or <always-true>` disjunctions, substring checks against
  always-present text, and loose count checks like `"2" in out and "1" in out`
  (the 2026-12-28 audit found three such tests).
- **Every documented form of a user-supplied value has a pinned test.** When
  help text documents multiple accepted forms of one value (e.g.
  `--copy-back-stage HOST:REMOTE_DIR|PATH` — home-relative and absolute),
  each form gets its own test: an untested form is where normalisation bugs
  hide (B117 lesson — the absolute form was documented but untested, so
  `strip('/')` mangling its leading slash survived until a production run
  found it; the fix's test pins both forms).
- Optional dependencies ([pypdfium2](https://pypdfium2.readthedocs.io), [PySide6](https://www.riverbankcomputing.com/software/pyside/), [surya](https://github.com/datalab-to/surya)) enter via
  `pytest.importorskip` inside the test or helper — never a bare module-level
  import, which fails collection for the whole file when the extra is absent.
- When simulating a missing module, raise `ModuleNotFoundError`, not a bare
  `ImportError`: pytest ≥9.1 `importorskip` catches `ModuleNotFoundError` by
  default (pytest ≥8.2 also accepts `exc_type=ImportError` to catch all import
  failures).
- Tests that re-import or reload a module must isolate it in a subprocess — an
  in-process reload against a warm `sys.modules`/importlib cache is a no-op.
- Keep the suite green on the newest Python in use: when the stdlib removes an
  API (`find_module`/`load_module` gone in 3.12), migrate the test's protocol in
  the same change — a green suite on a newer Python can hide a dead code path.
- **Integration boundaries get an empirical check before commit.** When code
  converts between two systems' conventions (coordinate origins, unit spaces,
  another engine's output), do not trust either side's docs alone — spot-check
  the conversion against a known content match (the same block/table/row
  detected by both systems) and verify it numerically before landing, and
  derive defaults (e.g. the OCR dpi) from real geometry rather than assuming
  them. The layout pass's bbox mapping (surya image-pixels top-left ↔ Docling
  points bottom-left) shipped a units bug docs alone could not catch — scale
  applied after the y-flip subtraction; a content-matched spot-check on the
  A-9050 sample proved the correct form, and a picture-region coverage check
  (0.86–0.92 across the corpus) became the acceptance evidence.
- **Double-check the tests themselves for bugs before trusting a green suite.**
  A passing test is not proof the code is right — verify each new/modified test
  would actually fail against the defect it claims to pin, traced against the
  implementation's real behaviour rather than the test's own assumptions. Prefer
  discriminating fixtures over minimal ones, and when a fix reorders guards or
  branches, re-review every pin touching the reordered logic against the
  original behaviour. Precedent (B40): the B37 fix's pin used a Text block, so
  it could not see that the hoisted guard also dropped skipped **image** blocks
  (surya marks image blocks "skipped" by design — skipped as OCR targets, not
  dropped; 127 in the corpus) — a regression a green suite carried until the
  tests themselves were reviewed against the base path.

Real OCR is never automated. Verify conversions manually with
`--dry-run --json` plus a small sample run; real OCR needs the pdfs-to-epub env + a GPU.

## Rules for keeping tests

Canonical policy for this section lives here; AGENTS.md §Tests summarises it for
agents. A test may be deleted, merged, or simplified only when all of the following are true:

1. **It protects a specific observable behavior, invariant, or contract.**
2. **There is a concrete, credible regression its assertions would catch.**
3. **Its expected values are justified independently of the implementation.**
4. **It adds value beyond retained tests.**

Failing any condition → fix the assertion or delete the test.

Stubs (`pytest.skip("<reason>")`) are not exempt: they must still name a
concrete, credible reason (missing GPU, conda env, pandoc, display), not just
"not tested". When a stub's condition becomes meetable, promote it to a real
test in the same change rather than leaving it skipped.

## GUI Testing for Humans

The automated suite covers the non-GUI logic (pure functions, `ConversionWorker`
signals/progress bookkeeping, CLI) and the widget-tree wiring (pytest-qt, marker
`gui`). What remains **not** automated — windows, dialogs, drag & drop visuals,
real conversion end-to-end, and the real GPU OCR path — needs a human with a
display and the pdfs-to-epub env. Launch the GUI with:

```bash
./launch-gui.sh            # Linux
# or:
.venv/bin/python pdfs-to-epub-gui.py
```

Prerequisites: pandoc and the pdfs-to-epub conda env on PATH (see README.md
"Requirements"). Note this is distinct from the test-only `.venv` used above.
A real OCR run needs a GPU; the rest of this checklist does not.

For each item, every step is a clickable checkbox — tick one as you take it — and
"Expected Result" describes what the user should see in the interface. Note: `- [ ]`
checkboxes render as interactive checkboxes in [GitHub](https://github.com) issues/PRs, not in Markdown files
rendered in the repo; copy this checklist into an issue/PR body if you want live ticking. Nothing here should crash the window — if
any step causes a traceback or a silent freeze, that is a bug.

### Startup & hardware bar

- [ ] **GUI launches and shows hardware info.**
**Steps to take:**
- [ ] Launch the GUI (launch-gui.sh).
- [ ] Inspect the bar under the title row.
**Expected Result:** window opens with title "PDFs → EPUB Converter"; the bar reads
  e.g. "CPU: N cores | RAM: N MB | GPU: <name> (<N> MB VRAM)". On a machine with no
  GPU it reads "GPU: no GPU (0 MB VRAM)". The log console (hidden) is
  initialized; the status bar reads "Idle".

### File queue

- [ ] **Drag & drop files and folders.**
**Steps to take:**
- [ ] Drag a single .pdf onto the drop zone.
- [ ] Drag a folder containing PDFs onto the drop zone (multi-level).
**Expected Result:** each PDF appears in the file list (absolute path), deduplicated
  (dropping the same file twice shows it once); folders are expanded recursively.
  Non-PDF files / empty folders add nothing. Drop zone restyles to the drag hover
  look while a drag is in progress.

- [ ] **Add PDFs / Add Folder buttons.**
**Steps to take:**
- [ ] Click "📄 Add PDFs…" and select several PDFs.
- [ ] Click "📁 Add Folder…" and select a folder.
**Expected Result:** selected PDFs appear in the list in the same order as the
  file dialog returns them; folders recurse like drag & drop.

- [ ] **Remove / Clear / keyboard delete.**
**Steps to take:**
- [ ] Select one or more list entries (Ctrl/Shift-click) and click "- Remove".
- [ ] Select entries and press Delete or Backspace.
- [ ] Click "🗑 Clear List".
**Expected Result:** Remove/Backspace remove only the selected entries and the
  status bar shows "Removed N file(s)". Clear List empties the list, resets both
  progress bars to 0, resets "No file selected" / "ETA: —", clears the Failed list,
  and the status bar returns to "Idle". "Convert" is disabled when the list is
  empty.

- [ ] **Convert button state.**
**Steps to take:**
- [ ] leave the list empty, add one PDF, remove it again.
**Expected Result:** "▶ Convert" is disabled with an empty list and enabled once
  at least one PDF is queued.

### Settings dialog (⚙ Settings)

- [ ] **Dialog opens and reflects current settings.**
**Steps to take:**
- [ ] click ⚙ Settings.
**Expected Result:** modal dialog opens titled "Settings" showing the saved values:
  running-hours checkbox+combos, parallel workers (1–64), OCR backend, language,
  DPI (50–1200), output folder, save-logs checkbox, keep-markdown,
  sans/mono font combos with live previews, log-file row
  (only visible when Save logs is checked).

- [ ] **Running hours toggle.**
**Steps to take:**
- [ ] Uncheck "Run During Set Hours?", then re-check it. Cancel.
**Expected Result:** unchecking hides Start/Stop Hour combos; re-checking shows
  them again.

- [ ] **Save logs toggle.**
**Steps to take:**
- [ ] toggle "Save logs to a file" on and off.
**Expected Result:** checking reveals the "Log file" row (text field + Browse…);
  unchecking hides it.

- [ ] **Browse buttons.**
**Steps to take:**
- [ ] click Browse… next to Output folder; click Browse… next to Log file.
**Expected Result:** native folder picker opens for output; native save-file picker
  opens for log file; the picks populate the text fields. Cancelling leaves the
  field unchanged.

- [ ] **Font preview.**
**Steps to take:**
- [ ] change Sans font and Mono font combos.
**Expected Result:** the preview labels ("PDF → EPUB Converter 0123456789") update
  to the chosen families live.

- [ ] **Defaults button.**
**Steps to take:**
- [ ] change some values, then click "🔄 Defaults"; inspect the form; click Cancel.
**Expected Result:** every field refills with the default settings (parallel/DPI
  machine-derived; page band off); clicking Cancel discards — the next open shows
  the pre-Defaults values again. OK applies the defaults.

- [ ] **Dialog accept/cancel.**
**Steps to take:**
- [ ] change some values, click Cancel; then change again and click OK.
**Expected Result:** Cancel discards all edits (window reopens with old values on
  next open); OK applies them — fonts, theme/appearance of any widget using fonts,
  and conversion behavior reflect the new settings. Settings persist across a
  restart.

### Conversion

- [ ] **Start conversion.**
**Steps to take:**
- [ ] queue 2+ PDFs, click "▶ Convert".
**Expected Result:** Convert button becomes "Processing…", Cancel becomes enabled
  and carries a red background, status bar reads "Converting…", overall progress bar
  fills ("Overall: %p% (v / m)"), per-file bar + current-file label track the active
  PDF, ETA label shows a time or "ETA: —" once done. Log view (if shown) logs each
  stage.

- [ ] **Convert hover affordance.**
**Steps to take:**
- [ ] during a conversion (not paused), hover the Convert button without clicking,
    then move the pointer away.
**Expected Result:** the button label flips to "Pause" under the pointer and back
  to "Processing…" on leave; clicking still pauses (no click needed for the label).

- [ ] **Empty-list guard.**
**Steps to take:**
- [ ] click "▶ Convert" with an empty list.
**Expected Result:** warning dialog "Add at least one PDF first.", nothing starts.

- [ ] **Running-hours guard.**
**Steps to take:**
- [ ] enable Running hours in Settings; set a window that does NOT include the
   current hour; click Convert.
**Expected Result:** warning dialog naming the allowed window and current hour;
  no conversion starts. (Disable the toggle or place the window around now to
  proceed.)

- [ ] **Pause / resume.**
**Steps to take:**
- [ ] during a conversion, click the Convert button (becomes "▶ Resume"), wait
   a moment, click again.
**Expected Result:** button text flips Processing… ↔ Resume, status bar flips
  "Converting…" ↔ "Paused", conversion halts at the next file boundary and resumes.

- [ ] **Cancel.**
**Steps to take:**
- [ ] during a conversion, click "Cancel".
**Expected Result:** the button flips to a yellow "Stopping…" and the status bar
  reads "Cancelling — the current file finishes first" (the current file always
  completes first); at the next file boundary the status bar shows "Cancelled —
  N converted, M skipped, K failed", Cancel is disabled and back to the theme
  styling (label "Cancel", no longer yellow), and Convert is back to
  "▶ Convert".

- [ ] **Per-file outcome.**
**Steps to take:**
- [ ] convert several PDFs, at least one of which will fail (e.g. a corrupt or
   non-PDF file renamed .pdf).
**Expected Result:** a successful PDF turns green in the file list;
  a failed one is recorded in the "Failed" group (shows reason) with a red-ish
  entry; "⚠️ Re-queue Failed" becomes enabled.

- [ ] **Re-queue failed.**
**Steps to take:**
- [ ] after a failure, select a failed entry and click "⚠️ Re-queue Failed".
**Expected Result:** the entry moves back into the main file list (muted color),
  removed from the Failed list, and Re-queue Failed is disabled once empty.
  Re-queuing is also possible by simply clicking Convert again after failures
  (failed items from the progress file are surfaced automatically).

- [ ] **Done state.**
**Steps to take:**
- [ ] let a full conversion finish.
**Expected Result:** status bar shows "Done — N converted, M skipped, K failed",
  overall bar reaches 100%, ETA shows "ETA: —", per-file bar shows last file end
  state, Convert button re-enables as "▶ Convert".

### Output & cleanup

- [ ] **EPUBs land in the output folder.**
**Steps to take:**
- [ ] run a conversion; inspect the output folder (default
   `<source>/output`, or the Settings output folder).
**Expected Result:** one subfolder per converted PDF containing the EPUB
  (and intermediate Markdown if kept). Metadata/lang front matter present in the
  EPUB's metadata (open the EPUB in a reader and check title/author).

- [ ] **Keep intermediary markdown.**
**Steps to take:**
- [ ] (keep) Settings → keep_markdown on; convert; check the output folder.
- [ ] (delete) Settings → keep_markdown off; convert.
**Expected Result:** keeping on → each output subfolder contains `<stem>.md`;
  off → `<stem>.md` files (and their folders, if empty) are deleted after the run
  (log line "Deleted N intermediary markdown folder(s)"). EPUB is never deleted.

- [ ] **Log file output.**
**Steps to take:**
- [ ] Settings → Save logs on; set Log file to a path (e.g. `notes.log`);
   convert. Then also test with the field left empty.
**Expected Result:** the file is created/appended with timestamped lines
  ("[HH:MM:SS] message") matching the on-screen log. The file name gets a
  timestamp suffix (`notes.log` → `notes-<YYYY-MM-DD-HHMMSS>.log`); with the field
  empty the default is `<first PDF folder>/pdfs-to-epub-<ts>.log`. With Save logs
  off, no file appears.

### Appearance, logs, help

- [ ] **Theme toggle.**
**Steps to take:**
- [ ] click the ☀/🌙 button in the header.
**Expected Result:** whole window re-themes (header, bars, list, buttons, log,
  dialogs, drop zone) and the button flips to the opposite icon; preference
  persists across restart.

- [ ] **Fonts.**
**Steps to take:**
- [ ] set a Sans font and a Mono font in Settings; restart the GUI.
**Expected Result:** all Sans-family text (title, buttons, labels) uses the Sans
  font; the log view, the settings.yml editor, and the previews use the Mono font.

- [ ] **Show/Hide Log.**
**Steps to take:**
- [ ] click "📜 Show Log", then "📜 Hide Log".
**Expected Result:** log console appears/disappears with the window resizing to
  accommodate it; button text flips between "📜 Show Log" and "📜 Hide Log". Log lines
  remain readable and the view auto-scrolls to the newest line.

- [ ] **Help.**
**Steps to take:**
- [ ] click "?" (the far-right header button).
**Expected Result:** "Help" dialog appears — app name + version, a clickable
  project page link, MIT license, author line, and the short usage summary —
  and no unexpected missing-app error.

- [ ] **Resume across restart.**
**Steps to take:**
- [ ] convert a batch, kill the window mid-run (or just close after a failure),
   reopen the GUI, re-add the same PDFs, Convert.
**Expected Result:** progress file (`.progress.json` in the output folder) is
  reloaded; already-"done" files are skipped, failed files surface in the Failed
  group and are retried.