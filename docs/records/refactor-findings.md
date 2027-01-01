# Refactor pass — findings table

## v3.11.0 release-readiness pass (2026-12-31) — COMPLETE

Scope: the surfaces touched after the completed cohesion pass (`4badb55`,
2026-12-29) — the repair wave (items 71–80), roadmap items 63–70, and the
B48–B85 fix waves (post-cohesion diff: 75 files, +7680). Read-only scan of
that diff across `pdfs_to_epub/`, `gui/`, and scripts. Protocol:
[../agents/refactoring-guide.md](../agents/refactoring-guide.md) — behaviour-preserving, one
refactoring per step on `refactor/release-pass`, gates between each
(`.venv/bin/python -m pytest tests/` + `ruff check .` + `mypy .`),
squash-merge into `main` when done. Tests are never edited for the refactor;
confirmed defects go to `BUGS.md`.

B86 (EPUB repair write drops the file's permission bits) surfaced during the
scan and is a bug, not a refactor finding — recorded in `BUGS.md` and fixed
on its own branch first (`5ba07cd`).

### A. Repeated code blocks

| ID | Files | Duplicated logic | Shared home / fix | Status |
|----|-------|------------------|-------------------|--------|
| A20 | `repair.py:577`, `repair.py:745`, `epub.py:901` | zip-entry read `with ZipFile … [(zi, zf.read(zi.filename)) for zi in zf.infolist()]` ×3; error policies differ (repair: BadZipFile+OSError → unreadable record; epub: BadZipFile → 0) | done (step 3): `epub.read_zip_entries(path)` owner — epub.py owns the EPUB zip mechanics (`run_epubcheck` home; repair.py already imports from it); each site keeps its own try/except, so the error policies are unchanged | done (step 3) |
| A21 | `repair.py:_write_repaired_zip`, `epub.py:_ensure_mathml_props` | zip-entry rewrite loop ×2 — same `ZipInfo` reconstruction preserving order, `compress_type`, `external_attr` (the mathml site established the convention; `_write_repaired_zip` copied it) | done (step 4): `epub.write_zip_entries(tmp, entries)` beside the A20 owner; each site keeps its own tmp naming, atomic replace, and cleanup — the mathml site builds the payload-swapped list before the call, the repair write keeps its mkstemp + mode preservation (B86) | done (step 4) |
| A22 | `repair.py:_write_text_atomically` | atomic text write bypasses `json_utils.atomic_replace` — the A1-family owner exists and is ignored by this new site | done (step 1): the site routes the tmp write + rename through `atomic_replace`, keeping its mkstemp naming, mode preservation, and finally-cleanup. Enabling fix: the owner's rename unified from `Path.replace` to `os.replace` — the crash-safety tests patch `os.replace` on the module singleton, and Python ≤ 3.12 resolves `Path.replace` through an import-time-bound accessor that ignores the patch (verified on 3.10); the direct call keeps the seam live on every supported version. `_write_repaired_zip` does **not** fit — zip serialization is not a payload write (evaluated, no action) | done (step 1) |
| A23 | `repair.py` heading blocks (`run_fix_markdown` / `run_fix_epub`) | `verb` line + base Summary line ×2 | evaluated — **no action**: the tails diverge immediately (triage/queue vs restored/rebuild/epubcheck) and the changed tuple is inherently mode-specific (B85 territory); a shared renderer over-parameterises (columns, status precedence, tail terms) — false friend, the D4/A15 verdict | evaluated |
| A24 | `progress.rel_key`, `gui/worker._rel_key` | similar-shape source-relative key derivation | evaluated — **no action**: different key spaces with deliberate fallbacks (resume key: absolute path, no resolve; benchmark key: file name, resolved) — benign divergence, no shared block — false friend | evaluated |
| A25 | `cli.py` `--fix-markdown` / `--fix-epub` blocks | identical 15-line early-exit flow ×2 (target resolution, ValueError → EXIT_ERROR, run, JSON emit, exit_code_for); differ only in the runner and the rebuild kwarg | done (step 6): `_run_repair_mode` adapter in `cli.py` — the D3 precedent (shared flow, caller keeps its seam and mode-specific kwargs); the per-mode comments stay at the call sites | done (step 6) |
| A26 | `repair.py` `run_fix_markdown` / `run_fix_epub` | triage-count block ×2 — the fixed-shape five-class key set restated (the machine-readable surface the quality-flag workflow consumes) | done (step 5): `_triage_counts(records)` owner beside the TRIAGE constants — both runners call it, so the key set stays in sync across the machine-readable surface | done (step 5) |

### B. Constants defined in more than one place

| Constant | Occurrences | Fix |
|----------|-------------|-----|
| `EXIT_CLEAN`/`EXIT_FINDINGS`/`EXIT_ERROR` | `corpus_verify.py:56-58` + `repair.py:121-123` (repair's docstring cites the corpus_verify convention) | done (step 2): → `constants.py`; both modules import the names — the module attributes the tests reference (`cv.EXIT_*`, `rp.EXIT_*`) survive the import, no test edits; corpus_verify drops the unused `EXIT_ERROR` import, repair re-exports it for the CLI (`# noqa: F401`, the pipeline.py convention). The `exit_code_for` bodies genuinely differ (repair adds unreadable/residual/restored/rebuild_failed terms) — they stay site-side | done (step 2) |

### C. Dead-code candidates

None — every new helper on the wave surfaces has production call sites
(verified per function: `rel_key`, `map_get`, the page-count cache trio, the
structural-doctor helpers, `record_file_row`, `order_pdfs`, `exit_code_for`,
`_md_triage`, `_epub_triage`, `_prepare_backup`, `_cached_cover`).

### D. CLI↔GUI cohesion

The wave is CLI-only; the worker/run_state changes are clean seams (bench
callback + serialisation lock, heartbeat thread). No duplication.

### Execution order

Owner-exists-and-is-ignored first, then constant consolidation, then family
extractions, then the CLI set (the completed pass's ordering rule):

1. ~~**A22** — route `_write_text_atomically` through `atomic_replace`.~~ done (step 1; owner rename unified to `os.replace` for the test seam). Next: **B** — `EXIT_*` triplet → `constants.py`.
2. ~~**B** — `EXIT_*` triplet → `constants.py`.~~ done (step 2). Next: **A20** — `read_zip_entries` owner + 3 sites.
3. ~~**A20** — `read_zip_entries` owner + 3 sites.~~ done (step 3). Next: **A21** — `write_zip_entries` owner + 2 sites.
4. ~~**A21** — `write_zip_entries` owner + 2 sites.~~ done (step 4). Next: **A26** — `_triage_counts` owner + 2 runners.
5. ~~**A26** — `_triage_counts` owner + 2 runners.~~ done (step 5). Next: **A25** — CLI repair-block adapter.
6. ~~**A25** — CLI repair-block adapter.~~ done (step 6). **All steps complete** — the pass awaits the release-readiness re-audit cycle (docs/dev/releases.md step 4).

### Re-audit cycle 3 refactor scan (2026-12-31)

Scope: the B87–B90 fix code — `epub.py` (balance gate, fragment-href skip,
mathml except), `repair.py` (`_failed_record`, both runner guards,
`exit_code_for`), `cli.py` (`_run_repair_mode` catch). Protocol unchanged.
`_failed_record` is already a shared owner (B89 introduced it deduplicated —
no finding); the B/A23/A24 verdicts carry over untouched.

| ID | Files | Duplicated logic | Shared home / fix | Status |
|----|-------|------------------|-------------------|--------|
| R1 | `epub.py` `_balance_block_tags` | fence state machine ×2 — the B87 balance-gate loop and the per-line loop each track the code-fence toggle (B46 rule) inline | done: `_iter_fence_lines(text)` owner beside the balancer — yields `(line, in_fence)` for every line; the closing marker yields False (the fence ended at it; a marker line carries no tracked tags, so both consumers treat it as an ordinary line with identical results). `_fence_spans` keeps its own loop — span output is a different mechanism (evaluated, no action) | done |
| R2 | `repair.py` `run_fix_markdown` / `run_fix_epub` | per-file guard try/except ×2 (B89) | evaluated — **no action**: different per-file functions, different record modes (markdown vs the epub shape), and the `no_source` counter interaction makes the tails diverge — false friend, the A23 verdict | evaluated |
| R3 | `repair.py` both runners | base Summary-line construction ×2 | evaluated — **no action**: the A23 verdict stands — the tails diverge immediately (triage/queue vs restored/rebuild/epubcheck); the `failed` bucket joins both identically without unifying them | evaluated |

### Re-audit cycle 4 refactor scan (2026-12-31)

Scope: everything landed since v3.10.2 — the B94–B96 fix code (`epub.py`
mathml write-phase guard, `repair.py` state slot + `_failed_record` backup
kwarg + rebuild raise-restore wrapper), the new test files
(`tests/test_release.py`, `tests/test_fleet_sync.py`), the CI workflow
action bump, and `scripts/release.sh`. Protocol unchanged.

| ID | Files | Duplicated logic | Shared home / fix | Status |
|----|-------|------------------|-------------------|--------|
| R1 | `tests/test_fleet_sync.py` / `tests/test_release.py` | `_git`/`_git_config` fixture helpers ×2 (verbatim) | done: both import them from tests/helpers.py — the sanctioned test-reuse home; same names, same bodies, call sites unchanged | done |
| R2 | `repair.py` `repair_markdown_file` / `repair_epub_file` / `rebuild_epub_file` | B95 state-slot observation block ×3 (`state["backup"] = record["backup"]` after `_prepare_backup`) | done: `_observe_backup(state, record)` owner beside `_failed_record`; the three call sites collapse to one call — behaviour-preserving | done |

---

## Completed cohesion pass (2026-12-29 → 2026-12-30; PR #9 / `4badb55`)

Status: **complete** (24 steps). One refactoring per step on
`refactor/cohesion-pass`, gates between each (`.venv/bin/python -m pytest tests/`
+ `ruff check .` + `mypy .`), squash-merge into `main` when done (protocol:
[../agents/refactoring-guide.md](../agents/refactoring-guide.md)). No behavior change; tests are
never edited for the refactor; confirmed defects go to `BUGS.md`.

Sources: three read-only scans — (1) repeated-blocks/dead-code scan across
`pdfs_to_epub/`, `gui/`, shell scripts; (2) CLI↔GUI duplication scan; (3) module
cohesion inventory. The test-bug audit (908 tests) is a separate workstream on
its own branch — its findings live in `BUGS.md`, not here.

## A. Repeated code blocks

| ID | Files | Duplicated logic | Shared home / fix | Status |
|----|-------|------------------|-------------------|--------|
| A1 | `json_utils.py:32`, `layout.py:334`, `inbox.py:118`, `settings.py:430`, `verify.py:158` | Atomic tmp+rename writes, 5 implementations (JSON + YAML flavours) | done (step 5): `json_utils.atomic_replace` owns the tmp+rename+cleanup mechanics; all five sites route through it, each keeping its own tmp-naming convention, payload format, mkdir, and error policy (the family's differences are legitimate — the mechanics are the shared part). No `save_yaml`: payload formatting stays at the sites | done (step 5) |
| A2 | `benchlog.py:196/204`, `book_quality.py:158`, `pattern_review.py:288/195`, `lm_correction.py:582`, `corpus_verify.py:305` + 4 read loops | JSONL append/read loops; `record_decision` ≈ `_append_line` in the same file | done (step 6): `json_utils.append_jsonl` + `load_jsonl` own the mechanics; the five append sites route through them; `record_decision` delegates to `_append_line` (message parameter keeps each report's log text); `benchlog.load_rows` + the pattern_review readers delegate to `load_jsonl`. Deviations: lm_correction's queue read stays inline — `summary["queued"]` counts RAW lines (site semantics the dict filter would change); corpus_verify's bulk write is a whole-report `write_text`, not an append (left as-is) | done (step 6) |
| A3 | `calibre.py:105`, `consensus.py:218`, `corpus_verify.py:238`, `epub.py:650/700`, `epub_jobs.py:322` | B43 `subprocess.run` decode/timeout pattern, 5 files | done (step 7): `subprocess_utils.run_text(cmd, timeout)` owns the B43 contract; calibre/consensus/epub(pandoc)/epub_jobs route through it, each keeping its own timeout. The two epubcheck sites were absorbed by `run_epubcheck` (step 3/A4) and deliberately keep their own injectable seam instead of routing through run_text | done (step 7) |
| A4 | `epub.py:696-714`, `corpus_verify.py:226-252` | epubcheck invocation + `\b(ERROR\|FATAL)\b` scan; timeout 60 named in one file, literal in the other | done (step 3): `run_epubcheck` owner in `epub.py` with an injectable `run` seam — the corpus audit passes its own `subprocess.run`, keeping its test-patchable module reference (no test edits); `EPUBCHECK_TIMEOUT` → `constants.py`; corpus_verify's now-unused `shutil` import dropped | done (step 3) |
| A5 | `paths.py:97/106` (byte-identical bodies), `epub_jobs.py:46`, `run_state.py:185-186` | exists-and-non-empty check inlined instead of calling `paths.epub_exists_nonempty` | done (step 4): private `_exists_nonempty` owner in `paths.py`, both public names are thin wrappers; `epub_jobs.launch_epub_job` + `run_state` skipped-branch call `epub_exists_nonempty` | done (step 4) |
| A6 | owner `progress.py:305-338` (`resolve_resume`); copies `gui/worker.py:220-228/234/240` | GUI re-implements the done-skip/EPUB-rebuild conditions verbatim (3 copies incl. dry-run mirror) although the owner's docstring claims CLI+GUI share it | condition-level sharing done (step 2): `fresh_deliverables` + `epub_rebuild_due` in `progress.py`, used by `resolve_resume` + the worker's 4 sites. Full `resolve_resume` adoption rejected on behavior grounds: the worker's path policy has a lone-pdf flat fallback the owner doesn't model (`md_path_for` raises outside the source dir), and the worker's skip rule deliberately omits the done-status gate (worker.py:217-219) | done (step 2) |
| A7 | `cli.py:54-59` (`WINDOWS`), `gui_bridge.py:31-39` (`WINDOW_SETTINGS`) | Window map facts restated; changing `cli.WINDOWS` won't move the GUI | done (step 8): `window_hours.WINDOWS` is the single owner; `cli` re-exports it (module attribute kept — the test import is unchanged) and `gui_bridge` derives `WINDOW_SETTINGS` from it (end hour → stop_hour; end 24 → disabled-only write, start/stop untouched) | done (step 8) |
| A8 | `metadata.py:264`, `epub.py:287/301`, `lm_correction.py:106-110`, `epub_text.py:81-88` | Four front-matter (`---\n…---\n`) detection/split variants, subtly different regexes | done (step 9): `text_utils.FRONT_MATTER_RE` (grouped — the epub sanitiser's `_clean_fm` keeps its header/body/footer indices) + `split_front_matter` + `has_front_matter`; epub.py both sites, lm_correction, epub_text route through the owner; metadata keeps its loose startswith check via `has_front_matter` (deliberately looser — a truncated hand-edited header still counts as present). Edge normalised: an empty `---\n---\n` block now matches at the regex sites (it is a block; production front matter always has keys) | done (step 9) |
| A9 | `metadata.py:283-295`, `extract_pdf_meta.py:17-29` | Identical CLI preamble (usage/expanduser/is_file/exit 2) | `metadata.py` owns a `parse_pdf_arg` helper; `extract_pdf_meta` delegates | done (step 16) |
| A10 | `setup.sh:61-81` vs `scripts/lib/env.sh:121-160` | setup.sh re-implements env_auto_fix inline + hardcodes the env name instead of `$CONDA_ENV` | done (step 10): `env.sh` gains `env_setup` (documents the explicit-setup contract, delegates to `env_auto_fix`); setup.sh steps 2+3 collapse into one `env_setup` call — the hardcoded names die, the CONDA_PREFIX fallback comes with the owner, steps renumber (verify → Step 3, GPU → Step 3b) | done (step 10) |
| A11 | `surya_worker.py:411`, `benchlog.py:228` | Two pypdfium2 page-count open idioms | shared `pdf_page_count(pdf) -> int \| None` (low priority — semantics differ) | done (step 19: `pdfinfo.pdf_page_count` owner; a third site — the CLI --pages validation — also routes through it) |
| A12 | `paths.py:150`, `epub.py:759` | Default "EPUB beside source" stem-joining rule twice | route `epub.py`'s fallback through `paths` (minor) | done (step 18: `paths.sibling_epub` owner) |
| A13 | `pattern_review.py:185/188` vs `paths.py:151-153` (`flat_md_path`) | Inline `<output>/<stem>/<stem>.md` construction instead of the shared helper | `find_markdown` calls `flat_md_path` | done (step 17) |
| A14 | owner `window_hours.py:45-52`; copies `gui/app.py:811-816`, `settings.py:140-141`, `settings_panel.py:43/51` | Running-hours defaults (0/8) restated on four surfaces; GUI re-derives `settings_bounds` | done (step 11): `settings_bounds` is the bounds owner and reads its missing-key fallbacks from `settings.DEFAULTS` (the schema home — annotated `dict[str, Any]`); `gui/app.py` calls `settings_bounds` instead of re-deriving; `settings_panel.py` display defaults read `DEFAULTS`. Robustness normalisation: bounds values are int-coerced (a None-valued key no longer reaches `in_window`) | done (step 11) |
| A15 | `cli.py:75-76` (`.git` marker), `benchlog.py:154-165` (walk for `pyproject.toml`), `settings.py:51` (third site, found during evaluation) | Two repo-root/checkout-detection algorithms that can disagree | one owner (extend `find_repo_root`; `_version` already moved to `version.py` — align its probe) | evaluated (step 20, no action — false friend; see §E) |
| A16 | `cli.py:459-477`, `epub_jobs.py:187-197` | Cancellable sleep — SIGINT-flag vs `threading.Event` | evaluated (step 15, with D4): no shared primitive emerged — the two sleep mechanisms serve different contexts and `_backoff_wait` already owns the shared backoff wait; no action | evaluated (step 15) |
| A17 | `epub.py:641-669`, `epub_jobs.py:183-280`, `lm_correction.py:74-325` | Retry/backoff loop shape ×3, genuinely different policies | optional generic `retry_with_backoff`; do not force | optional |
| A18 | `hardware.py:43-411` (8 blocks) | Eight near-identical probe `check_output` blocks in one file | private `_probe(argv) -> str \| None` reusing `_PROBE_TIMEOUT_S` | done (step 21) |
| A19 | `gui_bridge.py:119-133` | Three identical try/except override blocks | loop over `((dest, checker), …)` (minor) | done (step 22) |

## B. Constants defined in more than one place

| Constant | Occurrences | Fix |
|----------|-------------|-----|
| Conda env name `pdfs-to-epub` | `constants.py:3` (canonical) + `constants.py:4` (same literal, second definition); unpinned duplicate: `setup.sh:67/69` (see A10) | done (steps 8+10): `ALL_BACKENDS_ENV` dropped (step 8); setup.sh routes through `env_setup`/`env_auto_fix` and the hardcoded names die with the inline block (step 10). The `env.sh` shell default (`CONDA_ENV:-pdfs-to-epub`) stays — shell cannot import constants.py | done (steps 8+10) |
| epubcheck timeout 60 | `corpus_verify.py:59` (named) vs `epub.py:706` (literal) | done (step 3): → `constants.py` |
| Pandoc retry 3×/5 s | `epub.py:641-642` inline locals vs named-constant style elsewhere | → `constants.py` (aligns with `PANDOC_TIMEOUT_S` home) |
| Running-hours defaults 0/8 | four surfaces (see A14) | done (step 11): via `settings_bounds` + `settings.DEFAULTS` single source | done (step 11) |
| `WINDOWS` map | `cli.py` vs `gui_bridge.py` (see A7) | done (step 8): single owner `window_hours.WINDOWS`; GUI derives | done (step 8) |

## C. Dead-code candidates

- **`ProgressStore` (`progress.py:224-283`)** — no production constructor; only `tests/test_progress.py:132/152`. Its own docstring calls the free functions "backwards-compatible wrappers". Removed (step 23): the class and its two tests are gone; keep-rules verified first — all four fail (no production path reaches the class, so no credible regression; the free-function tests retain the real contracts); docs/dev/testing.md inventory updated.
- **`pipeline.main()` (`pipeline.py:452`, 73 lines)** — earlier scan confirmed no callers/tests/docs (`cli_main` at L733 is the real `__main__` entry). Removed (step 24) after re-verification: no production/test/doc callers, `__main__` calls `cli_main`, every helper `main` used is shared (add_ocr_args/check_*/default_dpi/resolve_output_dir/run_pipeline), and OCR_ONLY_CHAIN survives via run_pipeline + its tests. The module docstring now documents `cli_main`'s surface; full conversion runs through the `pdfs-to-epub` console script.
- **`extract_pdf_meta.main()`** — never imported; documented standalone entry (README/CONTRIBUTING). Keep, but fold its preamble into A9.
- **`viewer.main()`** — documented entry, reachable via `-m`. Keep (noted only).

## D. CLI↔GUI duplication (cohesion inventory)

- **D1** GUI worker re-implements `resolve_resume` — done (step 2, condition-level sharing; see A6 for why full adoption is rejected).
- **D2** EPUB-launch logic triplicated: `cli._make_epub_bg` + `worker._make_epub` + `worker._relaunch` — done (step 14, worker-side): one `_launch_epub` worker adapter owns mkdir + strict-epub read + the `launch_epub_job` hand-off for both worker sites; the CLI adapter stays thin (different seam contract — no mkdir, status discarded). Deviation: a cross-module single wrapper would over-parameterise (return shapes, tracking, error policies differ legitimately); `launch_epub_job` remains the one launch owner and the test-patchable module attribute.
- **D3** Benchmark-row collector duplicated between CLI and GUI worker — done (step 13): `benchlog.record_history_row` owns the shared flow (resolve path + build row + append); the CLI tail and the worker's `_append_benchmark_row` route through it. Callers keep their gates, page-range semantics (CLI explicit-path/pages_raw; GUI "all"), and error policies (CLI propagates, GUI logs-and-continues).
- **D4** Interrupt primitives unfied — evaluated (step 15), **no action**: the two models are structurally different and each is the right primitive for its context — the CLI is signal-driven single-process (`_stop_requested` flag + `_interruptible_sleep` install/restore, used only for the window pause; KeyboardInterrupt elsewhere), the GUI worker is cross-thread (`threading.Event` set from the Qt UI thread, plumbed between files, into retry, and into kill_on_cancel). `_backoff_wait` already owns the shared backoff-wait mechanics with both variants (Event.wait for the GUI, plain sleep for the CLI). A unifying primitive would either over-parameterise or change behaviour: moving the CLI's signal registration to run-start extends the handler lifetime beyond the window pause, turning Ctrl-C-during-conversion from KeyboardInterrupt into a flag the loop never checks outside the pause. No duplicated block exists to extract. **Partially superseded (B106, 2027-01-01):** the CLI now installs SIGINT/SIGTERM handlers for the whole run (`cli._install_run_handlers`) and the loop checks the stop flag at every blocking point — stop-aware dispatch + bounded drain — so the objection's premise (a flag the loop never checks outside the pause) no longer holds; the GUI side is unchanged (Event-based, already cross-thread).
- **D5** `gui/app.py:826-834` discards `resolve_context`, keeps only `output_dir`, then re-derives the rest — done (step 12): the worker takes a `context` keyword; the production path (app.py) passes the resolve_context output wholesale (backend_name / backend / cores come from the context); hermetic/test callers keep the derive-as-before fallback. `backend_name` normalises a falsy ocr_backend to "surya" (the owner's rule).
- **D6** CLI ignores `paths.epub_exists_nonempty` — done (step 4; both inline sites now call the owner).
- **D7** GUI re-implements window-bounds reading (= A14) — done (step 11): `gui/app.py` calls `settings_bounds`.

## E. Completed steps

- **Step 1 — `_version` extraction (2026-12-29):** canonical owner moved to
  `pdfs_to_epub/version.py`; `cli._version()` delegates, passing cli's own
  repo-root and `subprocess.check_output` seams so the version tests' existing
  patches (`cli.__file__`, `cli.subprocess`) drive the derivation unchanged —
  no test edits. `gui/worker.py` and `bench.py` import `version()` directly
  instead of the whole CLI module. Gates green (908 tests, ruff, mypy). design.md
  §Implementation-notes synced.
- **Step 2 — resume-condition predicates (2026-12-30):** `progress.fresh_deliverables`
  + `progress.epub_rebuild_due` now own the done-skip/EPUB-rebuild conditions;
  `resolve_resume` composes them and the GUI worker's four inline copies (two
  dry-run mirror, two real loop) call the shared predicates. Pure logic
  extraction — paths, existence checks, and every emitted line unchanged. Gates
  green. Findings A6/D1 synced; full `resolve_resume` adoption rejected on
  behavior grounds (see A6 row).
- **Step 3 — epubcheck owner (2026-12-30):** `epub.run_epubcheck` owns the
  invocation + ERROR/FATAL classification (B43 hardening included);
  `EPUBCHECK_TIMEOUT` moves to `constants.py` (build-time literal + audit
  constant unified). `corpus_verify._check_epubcheck` delegates, passing its
  own `subprocess.run` as the injectable seam so its test-patchable module
  reference is unchanged — no test edits; the now-unused `shutil` import drops.
  Gates green. Findings A4 + B synced.
- **Step 4 — exists-non-empty consolidation (2026-12-30):** private
  `_exists_nonempty` in `paths.py` owns the check; `md_exists_nonempty` /
  `epub_exists_nonempty` are thin wrappers (their byte-identical bodies gone).
  `epub_jobs.launch_epub_job` and the `run_state` skipped branch call
  `epub_exists_nonempty` instead of inlining the stat check. Gates green.
  Findings A5/D6 synced.
- **Step 5 — atomic-write family (2026-12-30):** `json_utils.atomic_replace`
  owns the tmp+rename+cleanup mechanics; `save_json`, `layout._save_cache`,
  `inbox.save_record`, `settings._write_raw`, `verify.write_lock` route
  through it — each site keeps its tmp-naming convention, payload format,
  mkdir, and error policy (the family's differences are legitimate; the
  mechanics are the shared part). `verify.write_lock`'s locale-default
  encoding normalises to UTF-8 (lock content is ASCII either way). Gates
  green. Findings A1 synced.
- **Step 6 — JSONL family (2026-12-30):** `json_utils.append_jsonl` +
  `load_jsonl` own the append/read mechanics; the five append sites
  (benchlog, reprocessing queue, correction report, pattern-review report,
  pattern-decision report) route through them; `record_decision` delegates to
  `_append_line` (message parameter keeps each report's log text);
  `benchlog.load_rows` + the pattern_review readers delegate to `load_jsonl`.
  Deviations recorded: lm_correction's queue read stays inline (`queued`
  counts raw lines); corpus_verify's bulk write is not an append. Gates green.
  Findings A2 synced.
- **Step 7 — B43 subprocess wrapper (2026-12-30):** `subprocess_utils.run_text`
  owns the B43 decode contract (captured output, text mode, invalid-byte
  replacement, explicit timeout); calibre, consensus, epub (pandoc) and
  epub_jobs route through it, each keeping its own timeout; error policies
  unchanged (the helper lets subprocess.run's exceptions propagate). The two
  epubcheck sites keep `run_epubcheck`'s injectable seam (step 3) by design.
  Module-attribute test patches intercept the call unchanged. Gates green.
  Findings A3 synced.
- **Step 8 — WINDOWS single owner + env-name merge (2026-12-30):**
  `window_hours.WINDOWS` is the single owner of the window map; `cli`
  re-exports it (the module attribute the test imports is unchanged) and
  `gui_bridge` derives `WINDOW_SETTINGS` from it — end hour becomes
  stop_hour, end 24 writes only `running_hours_enabled: False` (start/stop
  untouched, same as before). `ALL_BACKENDS_ENV` (same literal as
  `CONDA_ENV`, no test/doc references) is dropped; `conda.find_env_bin`
  compares against `CONDA_ENV` — behaviour unchanged. Gates green. Findings
  A7 + B (conda env name, WINDOWS) synced; setup.sh unpinned duplicate
  pending A10.
- **Step 9 — front-matter single owner (2026-12-30):** `text_utils.FRONT_MATTER_RE`
  (grouped line-based pattern — the epub sanitiser's `_clean_fm` keeps its
  header/body/footer group indices) plus `split_front_matter` and
  `has_front_matter` own the block shape; epub.py (both sites), lm_correction
  and epub_text route through the owner. metadata keeps its loose startswith
  existence check via `has_front_matter` (deliberately looser — a truncated
  hand-edited header still counts as present, so hand edits are never
  clobbered). Edge normalised: an empty `---\n---\n` block now matches at the
  regex sites (production front matter always has keys). Gates green. Findings
  A8 synced.
- **Step 10 — setup.sh → env.sh (2026-12-30):** `env.sh` gains `env_setup`
  (explicit-setup contract, delegates to `env_auto_fix`); setup.sh steps 2+3
  collapse into one `env_setup` call — the hardcoded env names die with the
  inline block, the CONDA_PREFIX fallback and error handling come with the
  shared owner, verify/GPU steps renumber to 3/3b, and the file header
  comment matches. `bash -n` + 38 setup tests + full gates green. Findings
  A10 + B (conda env name — now fully done) synced.
- **Step 11 — GUI window-bounds + defaults single source (2026-12-30):**
  `settings_bounds` is the bounds owner and reads its missing-key fallbacks
  from `settings.DEFAULTS` (the schema home, annotated `dict[str, Any]` for
  honest mypy typing); `gui/app.py` calls `settings_bounds` instead of
  re-deriving the window check; `settings_panel.py` display defaults read
  `DEFAULTS`. Robustness normalisation: bounds values are int-coerced (a
  None-valued key no longer reaches `in_window`). Gates green. Findings
  D7/A14 + B (running-hours defaults) synced.
- **Step 12 — worker uses the resolved context wholesale (2026-12-30):**
  `ConversionWorker` takes an optional `context` keyword; the production path
  (`gui/app.py`) passes the `resolve_context` output, so backend_name/backend/
  cores come from the context instead of being re-derived in the worker.
  Hermetic/test callers keep the derive-as-before fallback (three positional
  args unchanged — no test edits). `backend_name` normalises a falsy
  ocr_backend to "surya" (the owner's rule). Gates green. Findings D5 synced.
- **Step 13 — benchmark-row collector (2026-12-30):** `benchlog.record_history_row`
  owns the shared flow (resolve history path + build row + append); the CLI's
  --benchmark tail and the GUI worker's `_append_benchmark_row` route through
  it. Callers keep their gates, page-range semantics (CLI explicit-path and
  pages_raw; GUI "all"), and error policies (CLI propagates, GUI logs and
  continues). Module-attribute test patches intercept unchanged. Gates green.
  Findings D3 synced.
- **Step 14 — EPUB-launch consolidation (2026-12-30, worker-side):** one
  `_launch_epub` worker adapter owns mkdir + strict-epub read + the
  `launch_epub_job` hand-off for `_make_epub` and the retry `_relaunch`
  closure; the CLI adapter stays thin (different seam contract). `launch_epub_job`
  remains the one launch owner and the test-patchable module attribute (the
  retry test's fake signature is unchanged — no test edits). A cross-module
  single wrapper was rejected as over-parameterised: return shapes, tracking,
  and error policies differ legitimately. Gates green. Findings D2 synced.
- **Step 15 — interrupt-primitive evaluation (2026-12-30, docs-only, no code
  change):** D4 evaluated as a false friend — the CLI's signal-driven flag
  (window pause only; KeyboardInterrupt elsewhere) and the GUI worker's
  cross-thread Event (plumbed between files, retry, kill_on_cancel) are
  structurally different and each is the right primitive for its context;
  `_backoff_wait` already owns the shared backoff wait with both variants.
  Unifying would over-parameterise or change behaviour (signal-handler
  lifetime). A16 stands with it — no shared primitive emerged. Findings
  D4 + A16 synced; the GUI cohesion set (D2–D7) is complete.
- **Step 16 — metadata CLI preamble (2026-12-30):** `metadata.parse_pdf_arg`
  owns the shared one-PDF-path preamble (usage/expanduser/is_file/exit 2);
  `python -m pdfs_to_epub.metadata` and `extract_pdf_meta.py` both delegate,
  keeping their own usage text. New focused tests pin the helper (success +
  expanduser, missing arg, non-file); both entry points smoke-tested live.
  Gates green: 911 tests, ruff, mypy. Findings A9 synced.
- **Step 17 — flat-md-path owner (2026-12-30):** `pattern_review.find_markdown`
  builds its flat candidate via the shared `paths.flat_md_path` owner instead of
  inlining the `<output>/<stem>/<stem>.md` construction. Nested-fallback search
  and the literal-stem comparison are unchanged. Gates green: 911 tests, ruff,
  mypy. Findings A13 synced.
- **Step 18 — sibling-EPUB rule (2026-12-30):** `paths.sibling_epub` owns the
  shared "EPUB beside the source" rule; `paths.epub_path_for`'s default branch
  and the `epub.py` CLI's --output fallback route through it (behaviour
  identical: same folder, same stem, .epub). New focused test pins the rule.
  Gates green: 912 tests, ruff, mypy. Findings A12 synced.
- **Step 19 — page-count probe (2026-12-30):** `pdfinfo.pdf_page_count` owns the
  shared "open one PDF, read its page count" probe (None when the library is
  absent or the document fails — never raises). `surya_worker._pdf_page_count`
  delegates; `benchlog.page_count_for` keeps its availability gate (empty-list
  behaviour preserved exactly) and routes per-document probing through the owner;
  the CLI's --pages range validation — a third site found during implementation —
  routes through it too (None ends the check, as the old whole-loop except did).
  design.md shared-helpers list extended (steps 13-19 additions). New focused test
  pins the probe. Gates green: 913 tests, ruff, mypy. Findings A11 synced.
- **Step 20 — repo-detection evaluation (2026-12-30, docs-only, no code
  change):** A15 evaluated as a false friend. Three sites answer two different
  questions with deliberately different markers: `version.version` asks "is this
  module from a checkout?" (`.git` at a fixed relative position — it drives
  `git describe`), `settings._default_settings_file` asks the same for the
  settings.yml dev fallback (`pyproject.toml`, fixed position — third site, not in
  the original finding), and `benchlog.find_repo_root` asks "where is the nearest
  repo root above X?" (walk, `pyproject.toml`). No shared code block exists (the
  markers differ: `.git` vs `pyproject.toml`; fixed position vs walk). The
  disagreement cases are benign and do not interact: a zip extraction leaves
  version degrading gracefully (git fails -> dist -> unknown) while settings still
  falls back to the repo file; an installed dist inside a repo-local venv reports
  the dist metadata (correct about the code running) while history lands in the
  repo's benchmarks/ (fine on a dev machine). Unification options all fail the
  pass's rules: (a) version adopting the pyproject walk breaks the version-test
  fixtures (they create only `.git` — no test edits allowed); (b) an OR-marker
  owner removes no shared block (adds a signal) and changes version's edge-case
  behaviour (a repo-local-venv install would report the surrounding repo's git
  describe instead of the dist metadata); (c) marker parameterisation over-
  parameterises a two-line check. No action — same conclusion as D4/A16: each
  primitive is the right one for its context.
- **Step 21 — hardware probes (2026-12-30):** `hardware._probe(argv)` owns the
  shared bounded-probe mechanics (check_output + DEVNULL + _PROBE_TIMEOUT_S,
  stripped stdout or None on failure; empty success stays "" so callers keep
  deciding what empty means). All eight probe blocks route through it: _sysctl,
  _macos_gpu_chip, the three detect_vram_mb GPU probes, and the three
  detect_gpu_vendor_and_name name probes. Per-site parsing, fall-through order,
  and the outer-except degradation path are unchanged; the test seam
  (hardware.subprocess.check_output patches) intercepts unchanged. New focused
  test pins the primitive. Gates green: 914 tests, ruff, mypy. Findings A18 synced.
- **Step 22 — bridge validators (2026-12-30):** the three identical
  dpi/parallel/lang try/except override blocks in `gui_bridge.map_cli_args`
  collapse into one loop over `((key, checker), ...)` — same order, same
  ignored-message shape, same skip-own-key semantics. Existing bridge tests
  pin the behaviour unchanged. Gates green: 914 tests, ruff, mypy.
  Findings A19 synced; the A-item set is complete.
- **Step 23 — ProgressStore removal (2026-12-30):** the dead `ProgressStore`
  class (progress.py) and its two tests are removed. Keep-rules verified first:
  all four fail — no production constructor exists (`set_status` is an independent
  one-shot implementation), so no credible regression reaches the class; the
  retained free-function tests cover the real status/failures contracts. The
  docs/dev/testing.md inventory line loses its `ProgressStore` mention. Suite 914 →
  912. Gates green: 912 tests, ruff, mypy.
- **Step 24 — pipeline.main removal (2026-12-30):** the dead full-conversion
  `main` entry (pipeline.py) is removed after re-verification: no production,
  test, or doc callers; the `__main__` block calls `cli_main`; every helper it
  used is shared elsewhere; OCR_ONLY_CHAIN survives via run_pipeline + its
  tests. The module docstring documents `cli_main`'s surface instead (full
  conversion runs through the `pdfs-to-epub` console script). Suite unchanged
  (912). Gates green: 912 tests, ruff, mypy. Findings C synced — **the cohesion
  pass is complete**; PR #9 is ready to squash-merge.

## F. Execution order (remaining)

1. ~~**A6/D1** — GUI calls `progress.resolve_resume`~~ done (step 2, condition-level sharing). Next: **A4** — epubcheck owner + timeout constant.
2. ~~**A4** — epubcheck owner + timeout constant~~ done (step 3). Next: **A5/D6** — exists-non-empty consolidation.
3. ~~**A5/D6** — exists-non-empty consolidation~~ done (step 4). Next: **A1** — atomic-write family.
4. ~~**A1** — atomic-write family~~ done (step 5: `atomic_replace` mechanics owner; payload/error policies stay caller-side). Next: **A2** — JSONL family; collapse `record_decision`/`_append_line`.
5. ~~**A2** — JSONL family~~ done (step 6: `append_jsonl`/`load_jsonl` in `json_utils`; two documented deviations). Next: **A3** — B43 subprocess wrapper.
6. ~~**A3** — B43 subprocess wrapper~~ done (step 7: `subprocess_utils.run_text`). Next: **A7/B** — `WINDOWS` single owner; `constants.py` duplicate env name.
7. ~~**A7/B** — `WINDOWS` single owner; `constants.py` duplicate env name~~ done (step 8: `window_hours.WINDOWS` owner, GUI derives; `ALL_BACKENDS_ENV` merged into `CONDA_ENV`). Next: **A8** — front-matter single owner.
8. ~~**A8** — front-matter single owner~~ done (step 9: `text_utils.FRONT_MATTER_RE` + `split_front_matter`/`has_front_matter`; metadata keeps its loose check). Next: **A10** — setup.sh → env.sh.
9. ~~**A10** — setup.sh → env.sh~~ done (step 10: `env_setup` owner; setup.sh steps 2+3 collapse, hardcoded names die). Next: **D2/D3/D4/D5/D7** — the GUI cohesion set.
10. ~~**D7** — GUI window-bounds reading~~ done (step 11: `gui/app.py` calls `settings_bounds`; defaults single-sourced into `settings.DEFAULTS`). Remaining: **D2/D3/D4/D5** — EPUB-launch owner, benchmark-row collector, interrupt primitive, `resolve_context` use.
11. ~~**D5** — GUI uses `resolve_context` wholesale~~ done (step 12). ~~**D3** — benchmark-row collector~~ done (step 13). ~~**D2** — EPUB-launch~~ done (step 14, worker-side). ~~**D4** — interrupt primitive~~ evaluated (step 15, no action — false friend; A16 with it). The GUI cohesion set is complete.
12. ~~**A9** — metadata CLI preamble~~ done (step 16). ~~**A13** — flat-md-path owner~~ done (step 17). ~~**A12** — sibling-EPUB rule~~ done (step 18). ~~**A11** — page-count probe~~ done (step 19). ~~**A15** — repo detection~~ evaluated (step 20, no action — false friend). ~~**A18** — hardware probes~~ done (step 21). ~~**A19** — bridge validators~~ done (step 22). The minor-consolidation set (A-items) is complete.
13. ~~**C** — dead-code removals~~ done (steps 23–24: ProgressStore, pipeline.main — keep-rules/callers re-verified first). **The cohesion pass is complete.**

Ordering rule: owner-exists-and-is-ignored first (A6/A5), then constant
consolidation, then family extractions, then the GUI cohesion set; dead-code
removals last (they need keep-rule verification, not just a grep).
