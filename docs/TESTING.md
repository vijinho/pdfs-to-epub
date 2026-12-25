# Testing

How the test suite is laid out, how to run it, and what the gate is.

## Run it

```bash
# full suite (needs the markerpdf env's python — see README.md "Requirements")
.venv/bin/python -m pytest tests/

# with the coverage gate (CI: 50% floor — currently ~67%)
.venv/bin/python -m pytest tests/ -q --cov=pdfs_to_epub --cov-report=term --cov-fail-under=50

# single file / single test
.venv/bin/python -m pytest tests/test_progress.py
.venv/bin/python -m pytest tests/test_metadata.py::test_front_matter_for_date

# the opt-in integration test (real pandoc + fixture) — skipped by default
.venv/bin/python -m pytest tests/test_epub_integration.py -m integration
```

There is no pytest config beyond `testpaths = ["tests"]` and one marker
(`integration`, registered in `pyproject.toml`). The suite is hermetic by
default: nothing in a plain `pytest tests/` run touches the GPU, conda env,
`marker_single`, or the network.

## The gate

- **CI:** `ruff check .` then `pytest tests/` (with the coverage floor).
- **Before any commit**: `ruff check .` + the full suite (all files, not just the
  touched one). `tests/` failing is never a merge.
- **`integration` is intentionally opt-in** — `pytest -m integration` runs only the
  real-subprocess golden test; it needs pandoc + a real fixture. Real OCR is never
  automated.

## Shared test scaffolding (`tests/helpers.py`)

Repeated test-side boilerplate lives in `tests/helpers.py` — import it with
`from helpers import ...` (pytest prepends `tests/` to `sys.path`):

| Helper | Use |
|---|---|
| `touch_pdf(path)` | write a placeholder PDF at `path` (creates parents) |
| `layout(tmp_path, names)` | `src/` + `out/` under `tmp_path` with one placeholder PDF per name → `(src, out, [pdfs])` |
| `write_md(out, stem, text)` | write `<out>/<stem>/<stem>.md` (the OCR write shape) and return it |
| `settings_file(tmp_path, content)` | write `tmp_path/settings.yaml` → path |
| `fake_hw(**overrides)` | the full `hardware_json()` dict the end-to-end tests inject |
| `fake_backend(record)` | OCR-backend fake that writes the Markdown and records the call |
| `no_conda(monkeypatch)` / `no_epubs(monkeypatch)` | silence CLI conda activation / background EPUB spawn |
| `no_gui_epubs(gui, monkeypatch)` | silence pandoc spawning in the GUI worker |
| `load_gui_module()` + `qapp()` | offscreen `pdfs-to-epub-gui.py` loader + singleton QApplication |

Tests import these instead of re-defining them inline; a helper missing from
`tests/helpers.py` that is used in 2+ test files belongs there.

## How the tests are grouped

`tests/` is organized by *what kind of thing is under test*, not by module.
Three layers + one skip-stub file:

**1. Real pure-logic tests** — no subprocess, no GPU, no filesystem side effects
outside `tmp_path`. Fast and unconditional.

| File | Covers |
|------|--------|
| `test_eta.py` | `eta.py` — `eta_seconds` / `rolling_avg` / `format_eta` |
| `test_json_utils.py` | `json_utils.py` — `load_json` / `save_json` / `emit_json` |
| `test_settings.py` | `settings.py` — validation / load / save / `--json` |
| `test_new_features.py` | `ProgressStore`, `--setup` report, conda facade |
| `test_metadata.py` | `metadata.py` — front-matter injection, heading fallback, date path |
| `test_hardware.py` | `hardware.py` auto-detect thresholds (probes monkeypatched) |
| `test_ocr_backend.py` | `ocr.py` registry / backend factory (no GPU) |
| `test_orchestration.py` | shared layer: `window_hours`, `epub_jobs`, `conda` facade |
| `test_output_validation.py` | output-dir resolution, `find_pdfs` symlink-skip, containment |
| `test_parse_settings_resolve_context.py` | `parse_settings` + `resolve_context` |
| `test_pipeline_paths.py` | `md_path_for` / `epub_path_for` path math |
| `test_platform.py` | `platform.py` dispatch (30 tests, monkeypatched OS calls) |
| `test_progress.py` | `progress.py` status round-trips + locked atomic writes |
| `test_stage_chain.py` | pipeline stage chain composition + result shapes |
| `test_verify.py` | `verify.py` snapshot/restore facade (probes monkeypatched) |
| `test_init.py` | package `__init__` lazy-import surface |

**2. End-to-end tests** — `run_single_pdf` / `run_full_pipeline` / `process_pdf` /
`cli.main()` / `ConversionWorker` with the OCR subprocess monkeypatched out; real
filesystem, real progress file. `tmp_path` everywhere.

| File | Covers |
|------|--------|
| `test_cli_integration.py` | CLI `main()` — dry-run JSON, converted/failed/skipped, keep-markdown, progress bookkeeping |
| `test_gui_worker.py` | GUI `ConversionWorker` — skip/done/failed loop, signals, resume |
| `test_pipeline_run.py` | `pipeline.run_pipeline` — counting, early-skip |

**3. Integration-gated golden test** — real subprocess, opt-in:
`test_epub_integration.py` (2 tests, `@pytest.mark.integration`, needs pandoc).

**4. Skip-stubs** — `test_stubs.py`: 23 tests that document *why* the GPU/conda/
subprocess-bound code paths are not unit-testable. Each stub is `pytest.skip("<reason>")`
(never a bare pass) and names the reason. These are counted as skipped, not passed.

## Rules (AGENTS.md "Tests")

- Every function in the `pdfs_to_epub/` library modules has a test — a real test,
  or a stub (`pytest.skip("<reason>")`), unless it genuinely cannot be tested.
- Everything that CAN be tested gets a real test; stubs are for the GPU/conda/
  subprocess/machine-dependent paths (marker, epub subprocess, pipeline
  orchestration, CLI main, hardware probes, extract_pdf_meta).
- When a stub becomes possible, promote it to a real test in the same change.
- Do not commit a `tests/` change that leaves the suite red.

Real OCR is never automated. Verify conversions manually with
`--dry-run --json` plus a small sample run; real OCR needs the markerpdf env + a GPU.
