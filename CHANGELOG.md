# CHANGELOG.md — Changes between releases

[toc]

**Author:** Vijay Mahrra — [https://github.com/vijinho](https://github.com/vijinho) — vijay@yoyo.org

This file lists the changes between each release of the project.
Each release is a commit on `main` and is tagged with a semantic version
(`vMAJOR.MINOR.PATCH`). When `main` is tagged, a new section is added
here and a tag is created.

Versioning follows [Semantic Versioning](https://semver.org/):

- **MAJOR** — breaking changes (incompatible CLI/GUI/pipeline behavior)
- **MINOR** — new features, backward compatible
- **PATCH** — bug fixes, backward compatible

> **Pre-release note:** `0.x.y` versions are **unstable** per SemVer —
> the public API and CLI may change between minor versions without notice.
> Treat them as development builds.

## Unreleased

### Docs
- Workflow lessons recorded (2026-12-28 session): releases.md §Post-release
  convention gains the README comparison-matrix cell bump as a named step;
  §Release-readiness bug sweep gains the "fresh review of the code itself"
  clause (landing-time reviews and a green suite don't substitute for it);
  benchmarking.md §7 checklist gains the rejoin warm-up rule (m1 cold
  145.9 s vs warm 119.4 s); testing.md — fleet-list coupling rule
  (§Remote machine verification) + verified-results snapshot semantics.

## v3.8.0 — tagged v3.8.0 (main) (2026-12-28)

### Added
- GUI dry-run surface (roadmap 42): a transient "Dry run" checkbox next to
  Convert runs the queued files as a plan-only pass — the log shows what
  would happen per file, mirroring the GUI's own three resume branches
  (already-done → `would skip`; md-present-EPUB-missing → `would rebuild
  EPUB only`; otherwise the OCR → metadata → EPUB plan). Nothing is
  converted: no progress-status writes from the run (the resume-start
  prune matches CLI parity), no EPUB jobs, no benchmark row (CLI `--dry-run`
  parity), no completion hook. Transient state — not a settings.yml key (a
  per-run action like rsync `-n`). `_on_finished` labels "would convert /
  would skip". 5 new tests (4 worker dry-run tests + a widget test; the
  docs-sync help-terms pin extended). Docs synced: user-guide §Desktop GUI,
  design.md §GUI-specific design (architecture line + dry-run paragraph +
  entry sequence), README GUI walkthrough, GUI help text.

### Docs
- verify-fleet.sh: m1 joins the fleet sweep (the machine rejoined the fleet
  2026-12-28 after a power-cycle; its test venv exists per CONTRIBUTING's
  documented command) — the FLEET list + testing.md §Remote machine
  verification updated.
- m1 air re-verification (2026-12-28): the machine rejoined the fleet after a
  power-cycle. testing.md — verified-results table gains the m1 row (630 tests
  at `690a7c0`: 28.6 s pytest, 3.5 s e2e conversion; every row refreshed to the
  current suite), the hardware-profile macOS cell corrected 27.2.1 → 27.3.1
  (verified against `sw_vers`), the offline note replaced. benchmarking.md §11 —
  m1 rows added (default 0.1 s/file fast path; `--force-ocr` 119.4 s warm —
  3.2× the M1 Pro, thermally and memory-bound on the fanless 16 GB air; cold
  first run 145.9 s, ~26 s warmup penalty, the warm run recorded per §12's
  warm rule) + the intro (m1 rows live in m1's local history record) and the
  GPU-fingerprint / version-stamp notes updated (the m1 rows report `Apple M1`
  via item 32's probe + `v3.7.0-2-g690a7c0`). The stale m1 machine-record
  commit (`2b6c5b2`, environment.lock only) was reset to origin/main on m1 —
  the committed lock stays canonical (environment-locking.md §Machine records).

## v3.7.0 — tagged v3.7.0 (main) (2026-12-28)

### Added
- Post-conversion completion hook (roadmap 41): an opt-in user script
  (`--on-complete` CLI flag / `on_complete` settings key / GUI "On-complete
  script" field) fires after each EPUB build completes, receiving the
  EPUB/Markdown/source paths as pass-through arguments (argv-list, no shell,
  300 s timeout, warn-only on failure — never blocks the run). Shared runner
  `epub_jobs.run_completion_hook()`, called by both front ends at their final
  EPUB-resolution point (initial builds and successful retries alike; failures
  never fire). 13 new tests (tests/test_on_complete.py + a settings-dialog
  widget test); docs synced: README flag table + bridge list + GUI settings
  list, settings.md schema + bridge, design.md key list, user-guide example
  (TTS), GUI help text + docs-sync pin.
- Stale-pin nudge (report-only): `cli._stale_parallel_warning` +
  `settings.explicit_parallel()` — when settings.yml pins `parallel` at most half
  the hardware-suggested value, a NOTE names both values and the fix (explicit
  overrides win over auto-detection and can go stale after a hardware change; a
  CLI `--parallel` or `SURYA_INFERENCE_PARALLEL` override on the same run
  silences it). Warn-only, never blocks — mirrors the accelerator warnings.
  8 new tests (tests/test_settings_warning.py). Docs: design.md warning state,
  troubleshooting.md performance entry.

### Docs
- CLI examples reference (user-guide §CLI examples — learn by running): every
  CLI option group with a real command and its **real captured output** (fleet
  k12, RTX 5060 Ti): the first-run flow (dry-run → convert), the `--json`
  shape (`summary`/`per_pdf`/`failures`), `--version`/`--info`/`--list-backends`/
  `--check`/`--setup`, the control/quality/EPUB tables (verified behaviour
  strings from the code), `--watch` TUI + `--inbox` drain, `--benchmark`/
  `--bench-report`, and the environment tools (`--settings`/`--snapshot`/
  `--verify`/`--lock`/`--cleanup`). Exit-code contract documented (0/1/2 +
  `--setup` semantics) — verified against `cli.py`, not other docs (B24).
- Roadmap item 41 added (post-conversion completion hook, 7/10) with its
  Decision line: per-file `--on-complete` user script fires on EPUB-build
  completion, receiving EPUB/Markdown/source paths as pass-through arguments
  (argv-list, no shell, explicit timeout, warn-only); full settings surface
  (settings.yml `on_complete` + CLI flag + GUI field). Sole open item;
  implementation-order note updated.
- End-user help hub: new docs/troubleshooting.md — symptom-driven troubleshooting
  (installation, conversion & OCR, runs/resume, EPUB & output, performance) plus a
  short FAQ, gathered from docs/user-guide.md §Troubleshooting (FAQ). The
  user-guide section shrinks to a pointer + the four most common fixes; setup/
  dev deep dives stay in conda-env-setup.md / setup-macos.md and are linked, not
  duplicated (canonical-home rule). README §Guides indexes the new doc; the
  design.md accelerator-state pointer is updated to the new home.

## v3.6.0 — tagged v3.6.0 (main) (2026-12-28)

### Changed
- Docs-sync guard: the settings.md + user-guide.md CLI-only flag lists are now exhaustive and pinned to `gui_bridge.CLI_ONLY_FLAGS` exactly (`test_cli_only_flags_lists_match_bridge`) — adding a CLI-only flag without updating both docs fails the suite instead of waiting for a later audit (the lists' dest-vs-flag underscore/dash mismatch was caught by the pin on first run). 586 tests total.
- Test infrastructure: `fake_backend` records each call as a dict keyed by argument name (`.calls[0]["force_ocr"]`) instead of a positional tuple — the tuple shape forced index-assertion updates on every backend-kwarg addition (consensus, layout; three test files), dict recording removes the drift class. Assertions updated in test_born_digital.py, test_consensus.py, test_ocr_backend.py.
- Roadmap 35 evaluation (evaluation-first, Docling-first — outcome **gate passed**; the item becomes an integration task, tag re-estimated 7/10 → 5/10, cycle now starts at Implement). Measured on ryzen (CPU) and k12 (RTX 5060 Ti, torch 2.16.0+cu132, CUDA verified): (a) boilerplate stripping demonstrated on a purpose-built fully-OCR'd book — tesseract searchable-PDF of the 23-page EcoFlow manual (recipe: `pdftoppm -png -r 200 <book> page` → `tesseract "$f" "${f%.png}" pdf` per page → `qpdf --empty --pages page-*.pdf -- book-ocr.pdf`); the book closes the fully-OCR'd-corpus gap item 34 recorded and classifies all-OCR under the fast-path probe (image coverage 1.0, text layer present); Docling's output carried 0 page-number lines, 0 repeated short lines, and the repeated nav header was removed. (b) Heading/table fidelity on the manuals/datasheets: section headers on every sample (A-9050 172, EcoFlow 71, ONKYO 12, SN10HR1B 3), tables incl. TOC-as-table, lists/footnotes/captions labelled — more structure than the item-34 baseline; integration caveats recorded (markdown export flattens to H2 — use item labels + bboxes; `picture` items on full-page-image scans — filter). (c) Weight: 6.5 GB standard install (torch 1.2 G + CUDA libs 3.2 G + transformers + rapidocr + docling-parse + ~90 packages), ~2 GB CPU-only torch, +506 MB one-time model cache; no torch anywhere in the fleet → wholly additive; optional-extra pattern (item 34's `structure` extra precedent). GPU steady-state 0.5–2.4 s/document vs 2–17 s CPU, identical quality.
- CLI conversion-loop orchestrator (roadmap 27): the `cli.main()` conversion loop (the `_dispatch`/`_handle` closures over large captured state, ~220 lines) extracted into `pdfs_to_epub/run_state.py` — `RunConfig` (immutable run configuration), `RunState` (mutable counters/collectors + the `dispatch`/`handle` steps), `run_conversion()` (main loop + drain). Behaviour-preserving: same jobs semaphore, window wait with the live window count, resume checks, and always-drain-on-interrupt; `cli.main()` passes the real callables (`process_pdf` / `_make_epub_bg` / `_wait_for_window` / the `_stop_requested` probe) and reads the results back off the state object (downstream EPUB wait/summary stages unchanged). The extraction is the loop's test seam: `run_conversion` takes its external dependencies as injected callables, so tests drive the loop hermetically without monkeypatching — 8 new tests (test_run_state.py: converted/failed/dry-run/early-EPUB-rebuild/done-skip/window-interrupt/drain/empty) pin the behaviour; the unchanged test_cli_integration.py pins the same behaviour end-to-end through `main()` (531 tests total). cli.py shrinks ~190 lines; orphaned imports removed (threading, EpubJobTracker, progress helpers). Docs synced: docs/design.md §CLI-specific design (run_state paragraph), docs/testing.md (layout-table row).
- Coverage-floor ratchet (roadmap 31): the CI floor moves 60 → 75 in both workflows (ci.yml + release.yml). Measured CI hermetic coverage on the matrix legs (2026-12-28): 75.82% (3.15), 75.87% (3.12), 75.87% (3.10) — the 2026-12-28 audit's sample-independent tests closed the old CI-vs-local gap the 60 floor guarded against (the stale "61.6% / local ~67%" comment in ci.yml is replaced). Floor = measured-minus-margin (0.82 points ≈ 32 statements of headroom on the tightest leg); re-measure and ratchet up whenever the suite gains covered code. Docs synced: docs/testing.md (run command + snapshot note), AGENTS.md §Tests.

### Fixed
- B40: layout pass dropped every skipped image block — a regression the B37 fix introduced (hoisting the skipped/error guard above the image branch diverged from the base path, which handles image blocks first: error check inside the image branch, skipped guard applying only to non-image blocks). surya marks image blocks "skipped" by design (skipped as OCR targets, not dropped — 127 skipped image blocks across the four corpus samples, zero skipped non-image blocks), so `--layout` silently lost every picture from the Markdown. Found reviewing the new tests themselves: the B37 pin used a Text block, so it could not see the image divergence. Reproduced by a discriminating test (skipped image + normal image — the regression dropped the skipped block AND shifted the normal block's index). Fixed by restoring the base ordering in `render_page`: image branch first (base rules verbatim), then the skipped/error guard for non-image blocks, then the role branches (B36 guarantees images never take roles; the B37 pin stays valid). Verified: k12 e2e re-run on the fix embeds the images under `--layout`. 1 new pin in tests/test_layout.py (587 tests total).
- B36–B39: layout-pass review fixes (found in the post-landing bug review of item 35's code, all reproduced by test before fixing) — **B36**: `refine_roles` promoted image blocks (a Picture inside a Docling footnote region took the role), skipping `render_page`'s `img_idx` increment while the `images` map still held its key — every later image on the page embedded the wrong crop; `refine_roles` now skips image-label blocks (images keep their base rendering). **B37**: the role branch ran before the skipped/error guard, so a role could resurrect an excluded block; the guard now precedes the role branches (base parity regardless of role). **B38**: footnotes were numbered per page (`[^fn1]` on every page), but pages join into one document before pandoc — duplicate names resolve to one definition and a reference shows the wrong page's text; names are now page-prefixed (`[^p<PAGE>fn<N>]`). **B39**: `annotate_pages`' cache-hit path returned the cached page set unfiltered — a `--pages` subset query over unchanged content got pages outside its set; the loaded cache is now filtered to the requested pages (contract: {page: items} for the requested set). Also fixed doc drift found in the same audit: design.md §Output layout showed the stale block-image example `_page_0_Picture_3.jpeg` — the current naming is `images/p<page>_<order>.png` (verified against `_render_block_image` + a live k12 conversion). 4 new pinning tests in tests/test_layout.py (image-label skip, skipped-block parity, cross-page footnote uniqueness, cache subset filtering).
- B35: watchdog pin downgraded 7.1.1 → 6.0.0 — item 38 pinned `watchdog==7.1.1` per the recorded "watchdog 7.x" decision, but 7.x requires Python ≥3.11 while the declared minimum is 3.10 (item 28's matrix leg); the py3.10 CI leg went red at pip-audit's strict nested install (run 52380756645). Fixed by pinning `watchdog==6.0.0` (requires-python ≥3.9 — the newest release installable on the whole matrix; the 6.x Observer/PatternMatchingEventHandler API is identical for the inbox use) and relaxing pyproject to `watchdog>=6.0`; the "7.x" decision is superseded (same dependency-compatibility check pattern as item 28's 3.10-leg precondition). Lock regenerated (watchdog-only diff, no pin drift); verified: full-suite hash-mode resolution at py3.10 (`pip download --require-hashes --python-version 3.10` — all 10 packages incl. watchdog 6.0.0), pip-audit clean, 516 tests green on the 6.0.0 install, mypy/ruff/bash -n green.
- B34: requirements-lock.txt omitted the marker-gated `tomli` — PySide6 6.12.1 declares `tomli>=2.0.1; python_version < "3.11"`; the lock compiles on Python 3.14 (marker false), so tomli was absent and strict pip (`--require-hashes` mode) rejected the unpinned transitive dep — `pip install -r requirements-lock.txt` failed on Python 3.10. Surfaced by the first CI matrix run (roadmap 28): the 3.10 leg red at pip-audit (3.12/3.15 legs + epub-conformance green — the marker is false there). Fixed by pinning `tomli==2.5.0` unconditionally in requirements.in (a marker-gated pin would be excluded by pip-compile's marker evaluation on 3.14) and regenerating the lock with the same pip-compile flags — purely additive diff, no pin drift. Verified: strict-pip install on a fresh 3.10 venv (tomli 2.5.0 installed), pip-audit clean, full suite green; `test_real_repo_files_parse` pin-set updated for the new package.

### Added
- MLX "not active" report-only warning: `cli._mlx_not_active_warning` nudges when Apple Silicon has MLX installed but it is not opted in (`SURYA_INFERENCE_BACKEND` != mlx) and the GPU is enabled — the GPU-enabled path the GPU-not-enabled warning does not cover (the disabled case stays owned by `_gpu_not_enabled_warning`). Warn-only, never blocks; mirrors the accelerator-reporting stance (report, don't switch the backend default). Motivated by the fleet sweep — MLX measured ~2.4–3× faster on the M6 16 GB Mac, parity on the M1 Pro 32 GB (docs/surya.md §7). The run path now computes the detection report once and feeds both warnings. 6 new tests (tests/test_gpu_warning.py — warn-when-not-opted-in; silent when opted-in / MLX absent / GPU disabled / non-macOS; main() stderr integration). Docs synced: docs/design.md §Accelerator state, docs/user-guide.md §Troubleshooting.
- Accelerator state reporting + GPU-warning extension (NPU/MLX): `hardware.py` gains cached best-effort `detect_npu()` (Linux: ACPI device ids for known NPUs — AMD XDNA "Ryzen AI" = `AMDI0050` — then `/dev/accelN` accel-subsystem char devices; macOS: the Apple Neural Engine has no cheap userspace probe → None) and `detect_mlx()` (`mlx_vlm` import check — surya's experimental MLX backend, opt-in via `SURYA_INFERENCE_BACKEND=mlx` + `SURYA_MLX_MODEL`, docs/surya.md §7; roadmap 36: no action). Both feed `detect_hardware()`, the benchmark `hw` fingerprint (`benchlog.fingerprint()`), and the `--info` table (new NPU/MLX lines). `_gpu_not_enabled_warning` now appends NPU/MLX state so the "CPU will be used for inference" claim covers every accelerator path — an installed MLX stack is a real GPU path on Apple Silicon even when the ggml backend lib is missing. The warning was previously undocumented: docs/user-guide.md §Troubleshooting gains the FAQ entry; README `--info` descriptions (×2), docs/design.md §Hardware auto-detection, and the docs/benchmarking.md §4 `hw`-field table updated. Report-only — the inference path and the auto-detection defaults are unchanged. 11 new tests (598 total).
- Layout-aware mode for scans (roadmap 35, opt-in `--layout`): new `pdfs_to_epub/layout.py` — the structure pass over OCR'd pages, the "OCR is ground truth, the model is structure" split. The item-35 evaluation (gate passed) found surya's own OCR output already carries the structure — block labels (PageHeader/PageFooter/SectionHeader/TableOfContents/ListGroup/Table/Caption) plus heading levels inside the block HTML (`<h1>`–`<h5>`, measured richer than Docling's flat H2 export) — so the surya-structure core is the primary source and needs zero new dependencies: page-header/footer + page-number boilerplate stripped (accuracy-outranks-speed), heading levels kept, ListGroup blocks rendered as Markdown list items (the base path's run-on `<ol>` text becomes per-item lines), tables/TOC/equations pass through for pandoc, image blocks follow the base embed rules. Optional **Docling refinement layer** behind the new `layout` extra (Docling MIT — the item-34 `structure`-extra pattern; absent from the lock and the contributor install line): Docling's standard PDF pipeline runs structure-only (`do_ocr=False` — surya is the text source of truth); its prov bboxes (PDF points, bottom-left origin) map onto surya's image-pixel bboxes (top-left origin at the OCR dpi) via `pts = px * 72/dpi` + y-flip, and a block takes a footnote/code/formula role when its centre lands inside a region (robust against OCR bbox jitter; the rest surya already labels). Predictions cache in the output directory (`.layout.json`, keyed by size+sha256 fingerprint — the item-38 identity pattern; atomic write) so a cached hit skips Docling entirely. Wiring mirrors item 37: `--layout` → RunConfig → process_pdf → StageContext/OcrStage → OCRBackend protocol → SuryaBackend → run_surya_single (layout kwarg throughout); best-effort everywhere (absent Docling, failed conversion, or failed annotation degrades to the surya-structure core, which never fails); the default path is untouched (no `layout` key without the flag); gui_bridge warns-and-ignores like the other CLI-only flags; GUI toggle deferred (like consensus). The pass records what it did in `quality.json` under `layout` (annotations flag, page count, per-category counters). Acceptance measured on the ryzen corpus (saved surya results, all four samples): A-9050 strips exactly its 36 PageHeader/PageFooter blocks (5+31), keeps all 215 SectionHeader heading levels, renders all 74 ListGroups and 6 tables; EcoFlow/ONKYO/SN10HR1B likewise — no text loss (word deltas are tag-stripping + list line-splitting, not dropped content). 20 new tests (tests/test_layout.py — boilerplate/heading/list/table/caption/image rendering, role refinement via coordinate conversion, annotation cache + fingerprint invalidation, run_surya_single integration with quality.json `layout` record + flag-off base path unchanged, CLI + GUI-bridge wiring; hermetic via the injected `layout_fn` seam — Docling never required). Docs synced: README.md (usage table + `layout` extra note), docs/design.md §Per-PDF processing (layout paragraph), docs/settings.md + docs/user-guide.md (CLI-only flag lists), docs/testing.md (layout row). Roadmap: item 35 ticked + removed — section B now carries no open items.
- Born-digital structure extraction (roadmap 34): new `pdfs_to_epub/structure.py` — the item-18 fast path now contributes structure-aware Markdown instead of flat text. License-clean baseline (per the recorded decision): pypdfium2 textpage text objects grouped into spans/lines/blocks — headings by effective-size tiers (body size = character-weighted modal size; ≥body+10 H1, ≥body+5 H2, bold ≥body+2 or size ≥body+3 H3), line-start list markers (numbered/lettered/bulleted/bare-number — list interpretation wins at the weakest heading tier so bold body-size "3. Care …" stays a list item), best-effort column-aligned pipe tables (≥2 rows, ≥3 short cells, agreeing x-starts), paragraph joining by line proximity, and boilerplate as a first-class strip target (page-number regex + lines repeated across ≥2 pages, short or in the top/bottom band — the accuracy-outranks-speed constraint). Optional enhancement: pymupdf4llm (AGPL) behind try/except as the new `structure` extra — never required, absent from the lockfile and the contributor install line; when importable it produces per-page Markdown directly (one parse, one extraction per page, C-level parser messages silenced at fd level) and the baseline is skipped. Per-page flat-text fallback keeps the pre-item-34 contract; the whole path never raises. surya_worker's fast path calls `extract_structured` instead of `extract_text` (quality.json page_modes unchanged). Acceptance gate measured on the ryzen corpus (baseline path): 92–100% text retention — the loss is exactly the stripped boilerplate — headings/lists/tables detected on all four samples; no fully-OCR'd book exists in any fleet corpus, so the OCR'd-layer degradation (uniform font layer must not fabricate headings) is pinned hermetically instead; ship: yes. 14 new tests (tests/test_structure.py — heading tiers, uniform-layer degradation, list markers, boilerplate strip, paragraph joining, table detection + single-row guard, enhancement stub + per-page fallback, flat fallback, run_surya_single integration; make_pdf extended with lines/x/y/WinAnsiEncoding support). Docs synced: docs/design.md §Born-digital fast path (execution bullet + acceptance measurement record), README.md (project structure + packaging note), docs/testing.md (layout row).
- Cross-engine consensus gate (roadmap 37, opt-in `--consensus`): new `pdfs_to_epub/consensus.py` — the second-engine review epubOCR proved necessary (engines fabricate whole pages at 0.95–0.99 confidence, invisible to a confidence floor). With the flag, OCR pages whose mean block confidence is below the floor (0.80) or whose text is degenerate by repetition/length tests (repeated line over half the lines, one word over 60% of a page-sized word set, or <10 non-whitespace chars) are re-transcribed with Tesseract (`tesseract <png> stdout`, argv list, 120 s timeout); disagreement (sequence-similarity ratio < 0.5) flags the page's blocks in `quality.json` under `consensus` for review (pages_selected/disagreements/untranscribed). The Markdown keeps the primary engine's text — the gate flags, it does not replace. Wiring: `--consensus` → RunConfig → process_pdf → StageContext/OcrStage → OCRBackend protocol → SuryaBackend → run_surya_single (consensus kwarg throughout); best-effort everywhere (absent tesseract binary or a failed pass never blocks a conversion); the default single-engine path is untouched (no `consensus` key without the flag; gui_bridge warns-and-ignores like the other CLI-only flags; GUI has no toggle — deferred). 16 new tests (tests/test_consensus.py: selection, degeneracy, comparison, flagging, quality.json merge, default path, pipeline + CLI wiring — hermetic via injected transcriber). Docs synced: README.md (usage table + feature table), docs/design.md §Quality report (consensus paragraph), docs/settings.md + docs/user-guide.md (CLI-only flag lists), docs/testing.md (layout row).
- Inbox watcher GUI companion (roadmap 40, drain-aligned per its Decision): the GUI surface for the item-38 watcher — a collapsible inbox pane (hidden by default, 📥 Inbox header toggle, mirroring the YAML-pane pattern) with a watched-folder picker (Choose… via the directory dialog), Refresh (one-shot rescan = arrival re-check; no resident watcher — the daemon on/off toggle stays deferred with item 38(a)), a queue-status line (ready/skipped counts), and failure actions on the existing Failed listing: **Quarantine Failed** moves each failed file still under the watched inbox to `<inbox>/quarantine` via the shared `inbox.quarantine_pdf` (fingerprint record + containment) and prunes queue + listing (the failure reason is now stored on the list item — `Qt.UserRole + 1` — so the record carries it); **Retry Failed** re-queues via the shared `_requeue_failed` path and starts the drain immediately. The scan reuses the item-38 machinery verbatim (`find_pdfs` + `apply_inbox_policy` — quarantine-folder exclusion, size-stability guard, re-drop policy) and the queue mirrors the inbox contents (replace — the watched folder is the source of truth); Convert drains through the existing `_start_conversion` path (source resolution, run lock, ConversionWorker — full reuse, no new worker code). Inbox folder/refresh buttons are disabled mid-run; `_on_finished` refreshes the status line and enables the actions (force semantics mirror `_refresh_failed_ui`). GUI-side quarantine is a user action; the CLI `--inbox` mode quarantines automatically (deliberate divergence, documented in design.md). Help text updated. Docs synced: docs/design.md §GUI-specific design (architecture line + inbox paragraph), docs/user-guide.md §Desktop GUI (inbox walkthrough), README.md GUI walkthrough mention, docs/testing.md (widget count 13 → 20 + coverage). 7 new widget tests (test_gui_widgets.py — hermetic, no OCR/pandoc).
- Inbox watcher mode (roadmap 38, drain-first): new `--inbox DIR` CLI mode — converts everything present in the watched folder in one run (no resident process, cron-friendly; `--inbox DIR` becomes the source verbatim, reusing the batch/resume/EPUB-jobs machinery). New `pdfs_to_epub/inbox.py` implements the decided policies: the partial-file guard (size stability across two polls — tool-agnostic, rclone's temp-then-rename delivery already satisfies it), quarantine of failed PDFs to `<DIR>/quarantine/<rel>` with a fingerprint record (`.quarantine.json`: size/mtime/sha256 + reason; atomic save; containment guard; a re-failed name supersedes), and the re-drop policy (a quarantined name converts again only if its content changed — identity is size+sha256, mtime recorded but not required; unchanged re-drops are removed with a note, the quarantined copy stands). `--inbox-wait SECONDS` adds a bounded watchdog-Observer arrival window before draining (polling fallback when watchdog is absent). `watchdog==7.1.1` joins the core dependencies (pyproject + requirements.in + lock — purely additive, no pin drift; the pin-set test updated, B34-marker pattern). `--json` summary carries a `quarantined` list (empty outside `--inbox`); misuse fails fast (exit 2). The watched folder is a new trust boundary (docs/security.md table row added). Docs synced: README §Usage (Inbox watcher flag group + example + project-structure module list), docs/design.md §CLI-specific design, docs/user-guide.md, docs/testing.md (layout table + stale script/GUI counts corrected). 15 new tests (test_inbox.py).
- AppImage exploration findings (roadmap 22, exploration-only — no implementation commitment): `docs/appimage.md` answers all five open questions with data measured on ryzen (2026-12-28) — (1) resolve the OCR stack from the host (the reference env has no torch; surya is a 724 KB wrapper; the 13 GB model cache is runtime-downloaded either way; host GPU passthrough follows the Dockerfile precedent), (2) GUI-first with the CLI in the same bundle (near-zero marginal cost, matches the unified `--gui` design), (3) linuxdeploy + linuxdeployqt on an Ubuntu 22.04 baseline with a static appimagetool runtime (appimage-builder is coasting — v1.1.0 2026-07, maintainer search open), (4) ≤ 500 MB budget (PySide6 dominates at 673 MB uncompressed), (5) read-only mounts largely pre-solved (settings already `$HOME`-anchored; launchers SCRIPT_DIR-relative; remaining work: `$APPDIR` write-free verification + AppImage-aware env guidance). Recommendation: feasible — build it, scoped, re-estimate 5–6/10; the build-it decision stays with the maintainer.
- GUI pre-run ETA (roadmap 39): the ETA label next to Convert now shows an estimate for the queued files while idle — from the machine's own benchmark history when available (`eta.history_seconds_per_file`: benchlog rows' wall_seconds/pdfs, filtered to this machine's hostname, rolling window) and the hardware-tier default otherwise (`eta.tier_seconds_per_file`: fleet-measured 40 s/file macOS, 16 ≥20 GB VRAM, 18 12–20 GB, 30 else; `eta.pre_run_seconds` = rate × queue). Best-effort — no history is not an error, the lookup never raises into the UI, never blocks Convert; file-list changes refresh via `_refresh_convert_button` (idle-only, so the in-run rolling-average ETA is never clobbered). GUI help text + docs/user-guide.md step 3 + docs/design.md (ETA section + shared-helpers list) updated. Pinned by 3 pure-function tests (test_eta.py) + an offscreen widget test (test_gui_widgets.py).
- macOS GPU/VRAM probe (roadmap 32, cross-ref B27): Apple Silicon hardware fingerprints no longer report `gpu: unknown` / `vram_mb: 0`. `hardware.py` gains a cached `system_profiler SPDisplaysDataType` probe — `detect_gpu_vendor()` returns `apple` for Apple chips, `detect_gpu_vendor_and_name()` returns the chip name (e.g. "Apple M1 Pro"; verified live on m1pro), and `detect_vram_mb()` reports unified memory (`sysctl hw.memsize`) as the VRAM approximation — so the auto-detection tiers size the GPU on macOS (M1 Pro 32 GB → 8 parallel / 192 DPI; 16 GB Macs → 6 parallel / 192 DPI). The core-count tiers (1/5/3) and the macOS RAM DPI branch survive as probe-failure fallbacks; Intel-Mac dGPUs and failed probes stay `unknown`/0. User-visible: the `--info`/`--check` VRAM line is labelled "(unified memory — approximation)" on macOS. docs/surya.md §5 (canonical home — documents the approximation + tier effect), docs/design.md §Hardware auto-detection (probe + tier table rows) updated. 8 new tests (3 GPU probe paths incl. Intel/ failure, 2 VRAM paths, tier flow, 2 report-line pins).
- `scripts/verify-fleet.sh` (roadmap 30): the remote-machine verification sweep codified — per ssh alias (k12, m1pro, macmini) it pulls `--ff-only` with machine-record conflict handling (stash/restore `environment.lock` / `benchmarks/history.jsonl`; the committed lock stays canonical), runs the gates (pytest offscreen, ruff/mypy where `.venv` has them, `--verify` informational — machine-record drift is expected on non-snapshot machines), CLI smoke, GUI smoke (offscreen live-probe + orphan check), one e2e conversion with JSON-summary + EPUB-existence checks, and scratch cleanup. The 2026-12-28 papercuts are baked in as requirements: explicit `git fetch --tags` (ff-only pulls don't reliably carry tags), `PATH="$HOME/.local/bin:$PATH"` first (non-interactive ssh misses it → false pandoc drift), machine-record stash/restore. `--verify` drift on k12/m1pro/macmini reports as INFO, never gates (the committed lock is a ryzen snapshot — python/GPU drift is expected per docs/environment-locking.md §Machine records). docs/testing.md §Remote machine verification now names the script (manual steps kept as fallback); README §Project structure gains the missing `scripts/` entry; `test_setup_scripts.py` syntax-pins the new script. Verified live against the fleet — the sweep's first run caught a real defect in itself: macOS `mktemp -d` stages under `/var/folders/...`, which resolves under `/var` (a `SYSTEM_DIRS` entry, pipeline.py) so the CLI refuses the output directory; staging moved under `$HOME` (m1pro/macmini 2026-12-28 finding).
- Setup-contract CI job (roadmap 29): a new `setup-contract` job builds a fresh venv, installs via the command documented in CONTRIBUTING.md — the extras are read from the docs at runtime with the same pattern the docs-sync test pins (`pip install -e '.[...]'`), never hardcoded — and runs the hermetic suite. The docs-sync test pins the install-command *text*; this job pins that the documented command actually produces a venv the suite runs in (the 2026-12-28 lesson: `.[dev]` alone failed collection — pytest-qt binding + bare pypdfium2 import). Catches extra renames, new optional-dependency imports, and docs drift end-to-end. docs/design.md §Linting & CI + docs/testing.md §The gate updated.
- CI multi-Python matrix (roadmap 28): the CI `test` job now runs the hermetic suite on a matrix — 3.10 (declared minimum, `requires-python >=3.10`), 3.12 (historical leg), 3.15 (newest stable, released 2026-10-09) — so stdlib removals fail CI instead of a later audit (the py3.12 `find_module`/`load_module` removal made the test_imports pypdfium2 blocker vacuously green). `fail-fast: false` so one leg's drift finding doesn't hide the others; the `epub-conformance` job stays single-version (its contract is the pinned toolchain, not the Python version). Dependency-compatibility check at cycle time (the 3.10 leg's precondition per the decision): PyYAML 6.0.5 ships cp310–cp315 wheels, pypdfium2 5.16.1 is py3-universal, PySide6/shiboken6 6.12.1 are cp310-abi3 (forward-compatible), mypy 2.x requires-python >=3.10 — the hashed lock installs on every leg, so all three legs land. docs/testing.md §The gate updated.
- Unified version reporting (roadmap 33): one canonical derivation — `cli._version()` — now backs every version surface, so they agree on every machine. Dev checkouts (`.git` beside the package) report `git describe --tags --always` — an editable install's dist metadata can be stale (observed: a 3.3.1 dist-info on a v3.5.0+11 checkout, while uninstalled checkouts reported git describe — the disagreement this item fixes); installed dists report `importlib.metadata`; each branch falls through to the other on failure, then to `"unknown"`. The `--setup` report gains a `version` key (JSON) and a leading human `Version:` line; `--check` now leads with a `pdfs-to-epub <version>` line. The CLI banner (`--version`) and benchlog rows (CLI `--benchmark`, `bench.py`, GUI worker) already shared `_version()` — unchanged shape, corrected derivation. Pinned by new tests: four `_version()` derivation-path tests (test_cli_integration.py), `--setup` JSON + human-report tests (test_new_features.py), `--check` version line (test_verify.py). Docs synced: docs/design.md §Requirements check (canonical-home restatement), README §Hardware summary line.

### Docs
- Fleet parallel/backend sweep validation + shared-GPU guidance (2026-12-28): the auto-detection parallel tiers are validated against real measurements — a fleet sweep (A-9050 pages 1-8 `--force-ocr`, parallel 1/2/4/6/8, warm, default backend) records the throughput-vs-parallel curve per machine (docs/surya.md §5.1): k12 (RTX 5060 Ti 16 GB, tier 6) hits its measured optimum at 6 with an overshoot at 8 — a clean validation of the VRAM-tier model; ryzen (RX 7900 XTX 24 GB, tier 8) is contention-noisy under the always-on local LLM; the Apple Silicon tiers are a rough approximation (m1pro optimum 4, macmini monotonic to ≥8) but the deviations are shallow, so no tier change. The MLX axis confirms the machine-class split (macmini M6 ~2.4–3× faster with MLX, m1pro parity/no speedup) and the cross-machine context shows M6+MLX landing in the dedicated-GPU-PC league (~25% behind the clean k12, docs/surya.md §7). New shared-GPU guidance: docs/surya.md §4.1 resident-LLM VRAM budget (leave 6–8 GB free for surya on a 24 GB card; size the LLM's model+context+reserves to ≤ 16–18 GB) + a docs/user-guide.md §Troubleshooting entry; docs/benchmarking.md §8 records the ryzen-contention quirk. docs/testing.md verified-test table refreshed to 598 tests at `43a9f60`. docs/roadmap.md Windows entry records that the platform abstraction already exists (`platform.py` + `env.sh`) and the one concrete gap is the config dir (XDG vs `%APPDATA%`).
- Test-review rule added (docs/testing.md §Rules): double-check the tests themselves for bugs before trusting a green suite — verify each new/modified test would fail against the defect it claims to pin, traced against the implementation's real behaviour; prefer discriminating fixtures; when a fix reorders guards/branches, re-review every pin touching the reordered logic. Precedent: B40 (the B37 pin's Text block could not see the skipped-image divergence).
- Session lessons documented (2026-12-28 roadmap session): docs/git-workflow.md §After pushing — robust CI-run lookup (query by branch with a retry loop; `gh run list --commit <sha>` returns empty before the run registers and for any non-head commit — one push produces one run on the head commit); docs/testing.md — new rule: integration boundaries get an empirical check before commit (coordinate/unit conventions spot-checked against a known content match; the layout pass's bbox mapping shipped a units bug docs alone could not catch — scale applied after the y-flip subtraction), a second-run trap note for CLI wiring tests (separate output directories — the resume check skips a done PDF), and the `fake_backend` dict-recording helper row; docs/roadmap.md §Per-Item Cycle — post-landing review pass (focused defect review of the item's new code after landing, with the BUGS.md repro-first discipline; precedent: item 35's post-landing review found B36–B39 that a green suite + green acceptance had not surfaced); docs/session-start.md §Machine notes — k12's surya docker-vllm backend fails GPU discovery (CDI), real OCR uses `SURYA_INFERENCE_BACKEND=llamacpp`.
- MLX backend evaluation (roadmap 36, evaluation-first — outcome **no action**): docs/surya.md gains §7 with the measured result — surya 0.24.1's experimental MLX backend (`mlx-vlm==0.7.10`, `transformers<5.18`, community 8-bit checkpoint `kltng/surya-ocr-2.5-mlx-8bit`) measured on both fleet Macs at the same repo version (warm re-runs; keep-alive servers): **parity on the M1 Pro 32 GB** (32.11 vs 32.35 s/file) and **1.64× faster on the M6 16 GB Mac** (67.0 vs 109.6 wall across 4 files; 1.47–1.85× per file; even the cold MLX run beat warm llama.cpp). Quality tracks llama.cpp (sequence similarity 0.974–0.996 on the close files; the two diverging files differ in phrasing only — every key identifier extracted by both backends; upstream kltng M4 data corroborates: 2.7% vs 2.6% median page error). Decision: setup.sh does not provision MLX — the win is machine-class-conditional, the backend is experimental upstream, provisioning would only save the pip step (activation needs the documented env vars anyway), and ~39 packages on every Mac setup conflicts with the minimal-dependency rule; revisit triggers recorded. Opt-in recipe + the dedicated-HF-cache pitfall documented; the fleet Macs carry the packages (inert unless the env vars are set). The repo passes the environment through to surya_ocr — no code change.
- AGENTS.md + docs/design.md: standing push permission recorded (AGENTS.md §Boundaries + §Git workflow cross-reference) — roadmap/bug-fix branches (`roadmap/<N>-…`, `fix/B<N>-…`) and their `main` squash-merges may be pushed autonomously with CI watched green after every push; everything else stays local until asked. docs/design.md §Overview: **accuracy outranks speed** codified as a project-wide design principle (fidelity over throughput; boilerplate stripping first-class; structure over raw text), from the roadmap triage's maintainer constraint — one-line pointer in AGENTS.md §Design reference.
- BUGS.md + AGENTS.md: codified the **bug triage pass** (BUGS.md §Bug triage pass, pointer in AGENTS.md §Bug handling) — the bugs analogue of docs/roadmap.md §Triage pass: one bug per interactive prompt in severity order, re-validation (repro/code check — bugs go stale), severity confirmation, option vocabulary (fix now / keep open / defer priority / move severity / reclassify to roadmap-§E-§F / close as moot), related bugs may share a prompt, docs-only commits, actionable-file end state.
- BUGS.md: removed B33 — its fix commit (c331255) updated verify.py/tests/CHANGELOG but missed the tick-and-remove required by the lifecycle rule (removal = fixed, in the fix commit). Oversight corrected directly; the CHANGELOG fix entry was already present.
- docs/roadmap.md + AGENTS.md: codified the **triage pass** procedure (docs/roadmap.md §Triage pass, pointer in AGENTS.md §Roadmap discipline) — the interactive portfolio review used for the 2026-12-28 session: one item per prompt in file order, assessments verified against code/fleet, ranked option vocabulary (keep+decide-now / defer / narrow / merge / split / defer-priority / reject→Section A / remove), decisions recorded on the entry, implementation-order note updated in-pass, docs-only commits, actionable-file end state. Distinct from the per-item Decide step.
- docs/roadmap.md + AGENTS.md: codified the implementation-order rule — Section B's order note (difficulty order, recorded sequencing constraints respected) must be kept current on triage changes and item completion (canonical home: docs/roadmap.md §Implementation order; one-line pointer in AGENTS.md §Roadmap discipline per the one-canonical-home rule). It is a planning aid, not a commitment — one-item-at-a-time still governs work.
- docs/roadmap.md: implementation order recorded in Section B (2026-12-28 triage) — difficulty order 33 → 28 → 31 → 29 → 30 → 32 → 39 → 22 → 38 → 40 → 36 → 27 → 37 → 34 → 35, with recorded sequencing constraints respected (31 after 28; 40 after 38; 27 after 33; 28/29/31 as one CI block; 22 exploration-only; 36/35 evaluation-first).
- docs/roadmap.md: full triage of every open item (22, 27–40) — each now carries a recorded Decision (2026-12-28) line, making the file actionable: 22 narrowed to exploration-only (tag 8/10 → 3/10, findings doc first); 27–33, 37, 39 recorded as proceed-as-described (cycles start at Implement); 31/33 sequenced (31 after 28; 33 alongside 27); 34 decided — pypdfium2-spans baseline + optional pymupdf4llm behind try/except (AGPL confined to the optional extra), with the maintainer's accuracy constraint (accuracy outranks speed; boilerplate stripping is first-class; acceptance gate includes a fully-OCR'd book with a text layer); 35 decided — Docling-first evaluation with an explicit acceptance gate (boilerplate stripping on an OCR'd book, fidelity on manuals/datasheets, dependency weight), cycle starts at Evaluate; 36 recorded (Evaluate against the recorded llama.cpp/Metal baseline); 38(a) drain-first with the daemon split deferred, 38(b) watchdog + size-stability guard + changed-only re-drop, 40 drain-aligned scope built after 38. uv dev workflow excluded (convenience-only).
- docs/roadmap.md: items 34/35/38 amended with active-project candidates passing the genuine-improvement filter (2026-12-28) — watchdog named as item 38's presumptive detection backend (cross-platform inotify/FSEvents/kqueue; polling fallback), Docling OSS as item 35's first evaluation option (MIT; Granite Docling V2 Apache 2.0; quality/weight gates; may re-estimate 7/10 downward), pymupdf4llm/MinerU 4.5.x as item 34's candidate implementations with the AGPL license gate and pypdfium2 spans as the license-clean fallback. uv dev workflow evaluated and NOT recorded — convenience-only gain against docs-sync-pinned install surfaces.
- docs/roadmap.md: item 38 remote-delivery decision recorded — rclone sync delivers into the watched inbox and results sync back (optional system tool, never a Python dependency); constraints captured (one-way flow, rclone-config credentials per docs/security.md, sync-vs-quarantine re-drop interaction, atomic delivery simplifies the partial-file guard); HTTP web service rejected-for-now with a revisit trigger (item-36-pattern evaluation if folder delivery proves insufficient).
- docs/roadmap.md: MCP server recorded in Section A (out of scope by design) — evaluated 2026-12-28: shell-driven agents need no MCP, item 38 covers hands-free automation, and the `--json`/structured sidecars already provide the machine-readable surface; revisit only with a concrete chat-client need, via an item-36-style evaluation spike.
- docs/roadmap.md: sharpened item 38 (inbox watcher) — ranked decision points for the cycle (resident daemon vs one-shot drain mode; systemd user unit vs launchd WatchPaths; arrival detection, partial-file guard, re-drop policy), quarantine reuses the `.progress.json` machinery with a test-pinned report shape, and the watched folder is called out as a new docs/security.md trust boundary; GUI companion split out as new item 40 per the no-scope-creep rule.

## v3.5.0 — tagged v3.5.0 (main) (2026-12-28)

_Rationale: MINOR (v3.5.0) — new workflow surface (`scripts/check-latest-deps.py` dependency survey) plus B32/B33 fixes and the toolchain refresh; maintainer's call, 2026-12-28._

### Changed
- Dependency refresh to latest versions (2026-12-28): pypdfium2 5.16.0 → 5.16.1 (`requirements.in` + regenerated `requirements-lock.txt`); pandoc 3.11 → 3.15 installed to `~/.local/bin` and `environment.lock` re-snapshotted (`--verify` reports match; CI `epub-conformance` derives its pandoc pin from the lockfile — B26). Verified already at latest: PyYAML 6.0.5, PySide6 6.12.1, surya-ocr 0.24.1, epubcheck 5.4.0. Gate per docs/dependency-updates.md: full suite (471) + integration (4) green, sample round-trip → epubcheck clean, ruff/mypy/pip-audit green.
- docs/roadmap.md: added items 28–39 from the post-v3.4.0 review — 28 CI multi-Python matrix, 29 setup-contract CI job, 30 `verify-fleet.sh`, 31 coverage-floor ratchet, 32 macOS GPU/VRAM probe, 33 unified version reporting, 34 born-digital structure extraction, 35 layout-aware mode for scans, 36 MLX backend evaluation, 37 cross-engine consensus on low-confidence pages, 38 inbox watcher mode, 39 GUI pre-run ETA — plus a Section-A decision formalizing translation as out of scope (delegated to dedicated tools). Items 22 and 27 remain open.
- README "Comparison with similar tools" refreshed from online research (2026-12-28): facts verified against each project's README/docs + the GitHub API; fixed the self-contradictory "Dual output ✅ (EPUB only)" row; added born-digital path, quality-signal, metadata/cover/library, and license/maturity rows; corrected pdfs-to-epub's GPU row (Apple Metal was missing — verified on the fleet); pdf-craft updated to v2.0.0 / ~7.0k★ / DeepSeek-OCR-2+Unlimited+MiniCPM backends; pdf2epub3 corrected (folder batch exists, no resume; AGPL; HTML output); epubOCR documented accurately (no license file, pluggable engines, fleet fan-out); "Also notable" expanded (jfensign/pdf2epub, codicology, sahaf) plus the Markdown-first engines note.

### Fixed
- B32: strip U+FFFE/U+FFFF from markdown before the EPUB build — surya OCR output can carry U+FFFE/U+FFFF, which XML 1.0 forbids; `sanitize_markdown` (epub.py) and the control-char strip in `inject_metadata` (metadata.py) only removed C0 controls, so pandoc embedded them and epubcheck fatals the built EPUB (RSC-016). Found while running the dependency-update verification gate on the EcoFlow sample. Both sanitizers now strip them; pinned by new tests in test_epub.py/test_metadata.py.
- B33: `--snapshot` via the shim under-recorded the conda env — the shims exec the env python by absolute path without `conda activate`, so `CONDA_DEFAULT_ENV` was unset and `surya_ocr` off PATH; `probe_environment` recorded `conda_env: null` and a null surya path. It now derives both from `sys.executable` (env-name scan + sibling-of-interpreter lookup, no `resolve()` so symlinked homes don't churn the lockfile); pinned by a new test in test_verify.py. Found while re-snapshotting the lock after the pandoc bump.

### Added
- `scripts/check-latest-deps.py` — automated dependency survey (step 0 of the dependency-update flow): reads the current pins from `requirements.in` + `environment.lock`, queries PyPI/GitHub releases, and reports which dependencies have a newer upstream release (table or `--json`; exit 0 current / 1 newer / 2 probes failed). Stdlib-only, read-only; hermetic suite in `tests/test_check_latest_deps.py` (9 tests). docs/dependency-updates.md survey section now leads with the script.

### Docs
- docs/dependency-updates.md: lessons from the 2026-12-28 dependency refresh — new "Survey before you bump" section (PyPI/GitHub-release queries; distro packages can lag upstream), baseline-gate-first rule (B32 lesson: a pre-existing epubcheck failure looked like a pypdfium2 regression), round-trip example fixed to stage one PDF into a scratch dir (samples/ holds flat PDFs; the CLI takes a source directory), ssh PATH note (`~/.local/bin` missing from non-interactive shells → false pandoc drift), pip-tools prerequisite for pip-compile, and the `--snapshot` activation note (B33).

## v3.4.0 — tagged v3.4.0 (main) (2026-12-28)

### Fixed
- Test-venv setup docs were underspecified: `pip install -e '.[dev]'` leaves out PySide6 (GUI tests) and pypdfium2 (page-count probe), so a fresh venv following CONTRIBUTING/README failed collection (pytest-qt binding error + bare `import pypdfium2` in test_benchlog.py). Docs now specify `.[dev,gui,metadata]` (README packaging note + CONTRIBUTING local setup); `tests/test_benchlog.py` importorskips pypdfium2 in its real-PDF helper, so a dev-only venv skips the probe test instead of erroring the module. Found while verifying the remote installations (k12 had no test venv at all — created and gated).
- GUI help text now lists benchmark-history (roadmap 26 drift — the B22 "full settings surface" contract); `tests/test_docs_sync.py` pins the term.

### Changed
- Release rationale — v3.4.0 MINOR: new user-visible capabilities since 3.3.1 (GUI benchmark history rows, GUI EPUB retry parity, CLI-args→GUI settings bridge, unified `--gui` launcher entry, born-digital fast path, benchmarking system) plus the 2026-12-28 test-suite audit, docs hardening, and fleet verification.
- Test-authoring lessons from the 2026-12-28 audit codified. docs/testing.md: five new rules — every assertion must be falsifiable (no tautologies: `x == y or always-true`, substring checks on always-present text), optional deps enter via `pytest.importorskip` never bare module-level imports, simulate missing modules with `ModuleNotFoundError` (pytest ≥9.1 importorskip's default catch; `exc_type=` on ≥8.2), subprocess-isolate module reloads (warm-cache reloads are no-ops), migrate test protocols when the stdlib removes an API (py3.12 `find_module`/`load_module` lesson); the hermetic note now covers host independence ($HOME config, cgroup//proc isolation, shapes-not-host-identities); new §Remote machine verification checklist (pull → gates → CLI/GUI smoke → e2e convert → cleanup — the sweep that found the `.[dev]` setup bug); 14 test files missing from the layout tables now listed. docs/environment-locking.md §Machine records vs. git pulls: the committed lock is canonical — restore before an ff-only pull, re-record uncommitted. Two new docs-sync pins: README/CONTRIBUTING must document an install command covering `dev+gui+metadata` (and pyproject must define those extras); docs/testing.md must name every `tests/test_*.py` and nothing stale.
- Test-suite audit pass (four read-only audit passes over the whole suite + own-files pass): suite 469 → 467. Removed 12 redundant/stale/vacuous tests — platform host-fact + two launcher duplicates + macOS pass-through duplicate (test_platform.py), tracker-timeout duplicate (test_orchestration.py), find_pdfs + epub_path_for duplicates (test_output_validation.py, both strictly covered in test_pipeline_paths.py), CLI skip duplicate (test_bug_fixes.py, covered by test_cli_integration.py), front-matter duplicate (test_epub.py, merged into the keeps-other-keys test), two load_resume_progress tests merged (test_refactor_helpers.py). Fixed weak assertions: vacuous `_render_block_image` images check (the helper does not mutate the dict), vacuous dry-run summary disjunction + hardcoded CPU (test_summary.py), vacuous viewer count assertions (now pin the full count line with ANSI stripped), `locate_conda_sh` delegation now asserts the exact path, ensure-env `--check` now pins the never-print-python-path claim its docstring made. Fixed the py≥3.12-broken pypdfium2 blocker in test_imports.py (`find_module`/`load_module` removed in 3.12 → `find_spec` protocol). Isolated test_static_assets in a subprocess (warm-session reload was a no-op). Promoted the two samples-dependent skips (test_cover.py, test_surya_parsing.py) to generated-PDF tests via `helpers.make_pdf` (moved out of test_born_digital.py per the 2+ files rule — real hand-written PDFs, no samples/ or pypdfium2 needed to build). Consolidated the triplicated `FakeProc` into helpers.py and the triplicated worker setup into `_worker_env` (test_gui_worker.py); test_cli_list_backends no longer reads the real home settings file.
- Coverage added: `env_nvidia_backend_fallback` + `env_all_env_python` hermetic tests (6, test_setup_scripts_isolated.py — the NVIDIA device-node check is pointed at fake paths so every branch runs without root/GPU; closes the R3-extraction gap); `ProgressStore` set/save/reason/merge tests (2, test_progress.py — docs/testing.md claimed coverage that did not exist). Docs synced: docs/testing.md (test counts, helper table + `make_pdf`, skip posture, integration "skipped by default" wording, ProgressStore home).

### Added
- GUI benchmark history rows (roadmap 26): completed GUI runs now record benchmark history — a new opt-in `benchmark` settings key (bool, default false; checkbox in the Settings dialog, objectName `benchmarkCheck`) makes `ConversionWorker` append one `benchlog` row when the run finishes successfully (per-file durations keyed by the CLI's rel-path convention, wall time, hardware fingerprint, failures list — the same row schema the CLI's `--benchmark` writes, via `benchlog.build_row`/`append_row` to the shared `resolve_history_path` location, so `--bench-report` trends cover both front ends). Best-effort: a benchmark failure never breaks the run (logged as a warning); cancelled runs append no row (mirrors the CLI's interrupt behaviour). Docs synced (settings.md key table, design.md key list + comparison table, user-guide.md settings dialog, benchmarking.md quirks). Tests: `tests/test_settings.py` (key validation + round-trip), `tests/test_gui_worker.py` (row appended when on, none by default, none on cancel), `tests/test_gui_widgets.py` (round-trip covers the new key; checkbox defaults off).
- GUI EPUB retry parity (roadmap 25): failed EPUB builds now get the CLI's bounded retry on the GUI too — `epub_jobs.retry_failed_epubs()` is the one owner for both front ends (extracted from the CLI's inline B7 loop: 3 attempts, 10s/20s/40s exponential backoff, `[EPUB-RETRY]`/`[EPUB-RETRY ✓]`/`[EPUB-RETRY ✗]` logging; an already-existing EPUB counts as a win). The CLI delegates to it (identical output, the dead `args.dry_run` guard inside the old loop dropped); `ConversionWorker`'s drain path calls it for failed builds — a retry that succeeds marks the file `done` (epub_done True), exhausted retries mark it `failed` (marker cleared); Cancel abandons remaining attempts (backoff waits and retry builds are cancel-aware, so Cancel never hangs on retries — B7). Docs synced (design.md ×3 + user-guide.md troubleshooting). Tests: `tests/test_epub_retry.py` (7 hermetic owner tests: first/later-attempt success, exhaustion, None-relaunch-as-win, cancel before/during backoff, multi-item ordering), `tests/test_gui_worker.py` (worker retry success + exhaustion), `tests/test_cli_integration.py` (CLI delegation end-to-end).
- BUGS.md B29–B31 + docs/roadmap.md items 25–27 — filed from the 2026-12-28 refactor-pass analysis. Bugs (all Low): B29 `keep_markdown` truthy parsing inconsistent between `settings.validate_settings` (`check_bool` truthy tokens; unparseable → False) and `settings.cli_settings_json` (falsy tokens; unparseable → True); B30 `gui/app.py` `_repopulate_failed` hardcodes `preserve_folders=True` against the worker's setting-driven layout (stale failures not dropped when `preserve_folders: false` + nested PDFs); B31 "already converted" md-existence rule inconsistent — `pipeline.process_pdf`/`run_pipeline` use `.exists()` while `resolve_resume` and the CLI count use `md_exists_nonempty` (zero-byte md → skip/rebuild instead of re-OCR). Roadmap: 25 GUI EPUB retry parity (4/10 — CLI's B7 backoff requeue is CLI-only), 26 GUI benchmark history rows (3/10 — `--benchmark` is CLI-only), 27 CLI conversion-loop orchestrator (5/10 — cohesion follow-up to the refactor pass).
- CLI-args → GUI settings bridge (roadmap 23): `pdfs-to-epub.sh --gui <cli args>` (and `launch-gui.sh <cli args>`) now bridge mappable CLI flags into `settings.yml` before the GUI launches — the GUI ignores argv entirely, so settings.yml is the only channel that reaches it. New `pdfs_to_epub/gui_bridge.py` mirrors the CLI flag surface and maps `--dpi`, `--parallel`, `--ocr-backend`/`--backend`, `--lang`, `--calibre`, `--strict-epub`, `--window` (→ running-hours keys), and an output-dir positional onto settings keys, merge-writing only the passed keys into the resolved settings.yml (fonts/theme and every other key preserved; the write is persistent — values also apply to later plain GUI launches). Unmappable CLI-only flags (`--pages`, `--force-ocr`, `--benchmark`, `--json`, `--watch`, `--cleanup`, …), unknown flags, invalid values, and the source-folder positional warn once and are ignored. `launch-gui.sh`: non-GUI flags/positionals are collected and fed to the bridge via the resolved env python (best-effort — the GUI launches regardless); unknown flags no longer reject the launch (exit 2) — they warn and go. The shim (`pdfs-to-epub.sh`) is untouched — item 21 stays pure delegation. Tests: `tests/test_gui_bridge.py` (mapping, merge-write preservation, one-shot warning, invalid-value skip, `--settings` selector, `main()` never-raise) + three shell-wiring tests in `tests/test_setup_scripts_isolated.py` (bridge-into-settings via launch-gui.sh, unknown-flag warn-and-launch, shim end-to-end). Docs: docs/settings.md §CLI-args → GUI bridge, docs/user-guide.md §Desktop GUI, docs/design.md (GUI layout + launcher table), README §GUI launcher.
- `docs/roadmap.md` — added item 24: probe_missing() env-availability detection (3/10 — the `conda_env` probe reads `CONDA_DEFAULT_ENV`, which the launchers never set, so `--check` reports the env missing on a healthy machine; found during roadmap-21 verification, recorded as an improvement per the BUGS.md boundary — behaviour matches the documented design, so no confirmed defect).
- Unified launcher entry point (roadmap 21): `pdfs-to-epub.sh --gui` launches the desktop GUI — the flag is accepted at any position, stripped, and the remaining args forwarded verbatim to `launch-gui.sh` (which owns all GUI flag semantics, env resolution, and exit codes); dispatch precedes the shim's env scan and resolves via SCRIPT_DIR (cwd-independent). All other launcher files untouched (`launch-gui.command`/`.bat`, `gui/`, `cli.py`, `platform.py`). Tests: three hermetic dispatch tests in `tests/test_setup_scripts_isolated.py` (delegation + verbatim forwarding from a different cwd, any-position stripping, dispatch-before-env-resolution with a missing env). Docs: README (quick start, §Usage GUI launcher, project structure), docs/design.md (CLI/GUI layout + launcher table), docs/conda-env-setup.md §Launcher behavior, docs/user-guide.md §Desktop GUI, AGENTS.md §Entry points.
- `docs/roadmap.md` — added items 21–23: 21 unified launcher entry point (`--gui` on `pdfs-to-epub.sh`, delegates to `launch-gui.sh`; 2/10 — arg handling: any-position, forwarded verbatim), 22 AppImage distribution (8/10 placeholder — exploration needed, not a confirmed shoe-in), 23 CLI-args→GUI settings bridge (4/10 — depends on 21; GUI ignores argv so settings.yml is the only channel; persistent merge-write accepted, one-shot GUI argv deferred).
- Benchmarking (roadmap 20): per-file timing + `--benchmark` + `--bench-report`. Every CLI run now carries per-file durations — the worker pool times each per-PDF orchestration, so `--json` gains `per_pdf[].seconds` (converted/failed) and the human summary prints per-line timings plus a "Per-file durations:" block. New `pdfs_to_epub/benchlog.py` — one shared history-row schema (ts, machine, version, backend, source/output, page spec + best-effort page count, pdfs, per-file durations, wall time, counts, failures, hardware fingerprint via hardware.py, `iteration`), with append/load, repo-root detection (pyproject adjacency), path resolution (explicit PATH > repo-root `benchmarks/history.jsonl` > `<output_dir>/history.jsonl`; chosen location logged to stderr) and pure report formatting. New CLI flags: `--benchmark [PATH]` appends one row per run (opportunistic; dry-runs/interrupts never recorded; `--benchmark` without a source is a usage error); `--bench-report [PATH]` prints the trend report (per-machine latest run, wall mean/min/max, s/page throughput) and exits (2 when no history file exists). `run_pipeline` now returns per-PDF `durations` + `failures` alongside the counts. `bench.py` stays the deliberate N-iteration harness — one row per iteration with the `iteration` field, same schema via `benchlog.build_row`. `benchmarks/history.jsonl` seeded from the verification runs — two real ONKYO sample runs on ryzen (pages 1-2: default fast-path 2.5 s wall + forced-OCR 21.8 s wall), extended with the matching m1pro/macmini rows (6 rows total); the 3-machine timing table is recorded in docs/benchmarking.md §11. Docs: docs/benchmarking.md rewritten (canonical home — per-file timing, `--benchmark`, `--bench-report`, `bench.py`, row schema; ONKYO examples corrected to its current 2 pages), README §Usage (Benchmarking flag group + `--json` per-file seconds), docs/design.md (Benchmarking subsystem entry + accurate `--json` payload shape). Tests: tests/test_benchlog.py (hermetic — schema, append/load, path resolution, fingerprint, page counts, report formatting, CLI end-to-end `--benchmark`/`--json`/`--bench-report`, bench.py harness) + tests/test_pipeline_run.py updated for the new return keys.
- Born-digital fast path (roadmap 18): `pdfs_to_epub/textlayer.py` probes each PDF page with pypdfium2 (lazy import — optional `metadata` extra, no new dependency) and decides per page whether to use the embedded text layer or OCR (≥ `MIN_CHARS_PER_PAGE` 200 chars **and** ≤ `MAX_IMAGE_COVERAGE` 0.75 image coverage → text layer). Hybrid PDFs supported: text pages use the layer, image pages get OCR'd (`--page_range` restricted), merged Markdown in document order; pages whose text extraction fails/empty demote to OCR. `--force-ocr` CLI override (also on the shared OCR args: `pipeline.main`, `cli_main`, `surya_worker` CLI). Missing pypdfium2 / unreadable PDF → full OCR fallback; an all-text PDF skips OCR entirely. Chosen mode recorded per page in `quality.json` (`page_modes` + `mode_summary`). `force_ocr` kwarg threaded through `OCRBackend` protocol, `SuryaBackend.run`, and the pipeline (`run_pipeline`/`run_single_pdf`/`run_full_pipeline`/`process_pdf`, default off — GUI unchanged and gets the fast path automatically). Docs: README §Usage, docs/design.md §Born-digital fast path (+ contents + quality-report paragraph), docs/user-guide.md intro line.

### Changed
- Refactor pass (docs/refactoring-guide.md protocol — cohesion work, no observable behaviour change): seven extractions consolidating the CLI/GUI duplication remaining after the earlier helper work. (1) `cli.py`: one silenced printer — the module-level `_emit()` is now the only printer in `main()` (the identical nested `_print` removed). (2) `pdfs-to-epub-gui.py`: the backend-availability warning reuses the settings dict already loaded for theming (no second `load_settings()` disk read). (3) `progress.init_resume()`: one owner for the run-start resume sequence both front ends ran — prune stale failures, reconcile done-marks, load `epub_done`, corrupt flag; `cli.main()` and `ConversionWorker.run()` call it and keep their own warning formatting. (4) `gui/worker.py`: `_record_epub_state()` owns the EPUB-outcome state mutations the EPUB-REBUILD and converted branches shared (launched/skipped/failed → pending list / done+epub_done / failed); counters and signals stay with the callers. (5) `cli.py`: `_report_modes()` dispatcher — the eight early-exit report modes (--setup/--list-backends/--cleanup/--info/--bench-report/--check/--snapshot·verify·verify-restore/--watch) move out of `main()` verbatim; `main()` focuses on the conversion path. (6) bash: `scripts/lib/env.sh` gains `env_nvidia_backend_fallback()` and `env_all_env_python()` — the NVIDIA→llamacpp fallback and the all-backends conda-env scan were verbatim copies in `pdfs-to-epub.sh` and `launch-gui.sh` (three stanzas, one owner now; both scripts source the lib). (7) `pipeline.py`: `process_pdf()` composes the shared stage chain `(OcrStage, MetadataStage)` via `_make_ctx()` instead of re-implementing the OCR+metadata sequence inline (per-file paths can no longer drift from the stage-chain layouts); the now-unused `flat_md_path` import dropped. Tests: five hermetic `init_resume` tests (`tests/test_refactor_helpers.py`), one `_record_epub_state` test (`tests/test_gui_worker.py`); the full suite (450 tests) + ruff + mypy green at every step. Bugs found during the pass: B29–B31; improvement ideas: roadmap items 25–27 (both filed in the same session).
- Conda-env availability in `--check` (roadmap 24): `verify.probe_missing()` reported the conda env `missing` whenever `CONDA_DEFAULT_ENV` was unset — but the launchers exec the env python directly (no `conda activate`), so a healthy launcher-resolved env read as `[OPTIONAL] conda_env — missing` + exit 1. New `conda.find_env_python()` resolves the env via the launchers' conda-base scan (`envs/<env>/bin/python3`, home layouts then `conda info --base`); new `verify.conda_env_state()` classifies the env active (`CONDA_DEFAULT_ENV`) / available (resolves) / missing, and `probe_missing` reports `conda_env` missing only when neither holds. `--check` now prints `[INFO] conda_env — available (not active)` for a launcher-resolved env (informational — the exit code is driven solely by missing tools). `--verify`/`diff_environment` unchanged. Verified on macmini (brew-cask conda → `_conda_base()` path) and m1pro (home-layout conda → `_home_bases()` path): launcher/unset case → available-not-active + exit 0; active case → no false missing; full suite green on both. Tests: 9 hermetic tests in `tests/test_verify.py` (fake HOME with/without the env — `find_env_python`, `conda_env_state`, `probe_missing`, `--check` end-to-end). Docs: docs/setup-macos.md (`--check` expectations), docs/design.md §Requirements check.
- Session-start guide (2026-12-28): `docs/session-start.md` — prompt template for briefing a coding agent on a new task (task / machine / type / scope / done-when / push / verify-my-claims), three worked examples, session-mechanics machine gotchas (linked to the canonical docs, not restated), what-not-to-include, session hygiene. Committed rather than gitignored — project knowledge for every contributor and their agent. Pointers: `AGENTS.md` intro + README §Guides.
- OCR language handling (roadmap 19, verified — no behaviour change): `surya_ocr` has no language flag (confirmed via `--help` 2026-12-28); Surya 2.5 auto-detects 90+ languages (installed skill text). Full-sample verification — the English EcoFlow STREAM Microinverter manual (23 pages, `--force-ocr`, AMD RX 7900 XTX, 130 s): correct English recognition throughout, 0 low-confidence blocks of 222, spec tables intact; on the default path all 23 pages take the born-digital text layer (roadmap 18), so OCR — and hence language detection — is skipped entirely for born-digital PDFs. No real gap, so no per-PDF language override was added (only backends that accept a language flag would need one; the surya backend accepts none, and the pipeline never forwards `lang` to `backend.run` — it feeds the EPUB front matter only). `lang`-never-in-argv pinned in `tests/test_lang.py`; the OCR-subprocess fake moved to `tests/helpers.py` for reuse. Docs: docs/design.md §OCR backend abstraction (language-handling paragraph — canonical), docs/user-guide.md note (link), docs/roadmap.md item 19 removed (Section A decision recorded).

### Fixed
- B31 ("already converted" md-existence rule inconsistent): four sites counted any existing Markdown as converted — `pipeline.process_pdf`'s skip check, `pipeline.run_pipeline`'s pre-scan skip count and unconverted filter, and `pipeline.cli_main --list`'s `already_converted` count — while `progress.resolve_resume`/`reconcile_progress` and the CLI's own counts require non-empty (`md_exists_nonempty`). A zero-byte md (crash mid-write) was therefore skipped by `process_pdf`, and the CLI launched an EPUB-REBUILD from the empty markdown instead of re-OCRing. All four sites now use `md_exists_nonempty` — one rule everywhere: non-empty md = converted (docs/design.md resume semantics); a zero-byte md re-runs OCR. Docs synced in the same commit (design.md skip-rule statements + user-guide.md resume summary). Tests: `tests/test_ocr_backend.py` (zero-byte md re-OCRs via `process_pdf`), `tests/test_pipeline_run.py` (`run_pipeline` reprocesses it), `tests/test_pipeline_paths.py` (`cli_main --list` count). BUGS.md entry removed in the same commit.
- B30 (GUI `_repopulate_failed` hardcodes `preserve_folders=True`): the Failed-listing re-population validated stale failure records against the preserved layout regardless of the `preserve_folders` setting, while `ConversionWorker` places md/epub per the setting — with `preserve_folders: false` and a nested source PDF, a failure whose deliverables exist at the flat layout stayed listed at run start. The check now passes `bool(self.settings.get("preserve_folders", True))` to `deliverables_ok`, matching the worker's layout. Tests: `tests/test_gui_widgets.py` — stale failure dropped with flat-layout deliverables, kept without them. BUGS.md entry removed in the same commit.
- B29 (keep_markdown truthy parsing inconsistent between settings views): `settings.cli_settings_json` inlined a falsy-token rule (false/no/0/off → False, everything else → True) for `keep_markdown`, while `settings.validate_settings` coerces it through the canonical `check_bool` owner (truthy tokens true/yes/1/on; unparseable → False) — the two settings views disagreed on unparseable strings and non-bool truthy values. `cli_settings_json` now calls `_parse_bool` (the same owner as every other boolean key); the JSON view's unparseable-string result flips True→False to match validate_settings. Tests: `tests/test_settings.py` — both views pinned to the same rule across unparseable strings, falsy/truthy tokens, and the missing-key default. BUGS.md entry removed in the same commit.
- B28 (macOS bash 3.2 GUI launch abort): `launch-gui.sh`'s GUI execs used a bare `"${GUI_ARGS[@]}"` — bash < 4.4 under `set -u` treats an empty array as unbound, so any launch without `--` GUI args exited 1 with "unbound variable" under stock macOS bash (cron/LaunchAgent contexts included; the bare `./launch-gui.sh` launch was already affected before roadmap 23, and roadmap-23's CLI-args path makes the empty case common). Both exec sites now use the `${GUI_ARGS[@]+"${GUI_ARGS[@]}"}` empty-array-safe idiom already used for `BRIDGE_ARGS`/`FORWARD_ARGS`. Found during roadmap-23 verification on m1pro (its shell tests pin a constrained PATH → /usr/bin/bash 3.2); BUGS.md entry recorded and removed in the same pass.
- B27 (macOS hardware probes returned unknown/0): `detect_cpu_model()` and `detect_ram_mb()` in `pdfs_to_epub/hardware.py` read `/proc/cpuinfo` and cgroup/`/proc/meminfo` — Linux-only — so macOS runs reported `unknown`/`0` in `--info`, the run summary, and benchmark `hw` fingerprints. Both probes are now platform-aware via `platform.detect_platform()`: macOS reads `sysctl machdep.cpu.brand_string` (CPU model) and `sysctl hw.memsize` (RAM, bytes → MB) through a new bounded `_sysctl()` helper (15 s timeout; degrades to `unknown`/`0` on failure); the Linux paths are unchanged. `platform.total_memory_mib()` now delegates on macOS too — its duplicated inline sysctl probe (unbounded) is gone; the probe lives in one place. Apple Silicon GPU reporting stays `unknown` (no sysctl key; outside the filed decision). Tests: hermetic sysctl/degradation/Linux-fallback tests in `tests/test_hardware.py`; macOS delegation tests in `tests/test_platform.py` updated. Docs: docs/design.md (hardware auto-detection + platform dispatch), docs/benchmarking.md §11 note. BUGS.md entry removed in the same commit.

## v3.3.1 — tagged v3.3.1 (main) (2026-12-28)

### Changed
- Release-readiness pass (2026-12-28): run before v3.3.1 per docs/releases.md §Release-readiness pass — docs audit (six-class checklist: names, numbers, structure claims, cross-doc consistency, dangling references, aspirational wording; one finding — a broken relative link in docs/releases.md — fixed in the same pass); bug sweep (0 open bugs; full suite 382 passed; integration 4 passed against real pandoc; B24/B25/B26 regression surfaces green); refactor/cohesion check (no new duplication; refactor-helper tests pass). Re-run after the fix: clean.
- Git-process formalisation (2026-12-28): "verify, don't assume" push rule — `docs/git-workflow.md` §After pushing (check the push's own exit status/rejection; verify the CI run via `gh` — `gh run watch --exit-status` / `gh run view --log-failed`; if red or failed, fix what is necessary, commit, push, re-check, iterate until green) + hard-gates bullet aligned ("agents never push" → push-when-asked + verify-and-fix-forward; agents never open PRs kept). `AGENTS.md` "Verify CI after pushing" rewritten as the explicit loop, pointing at the canonical home per §Docs maintenance.
- Docs-process formalisation (2026-12-28): session lessons written into the process docs. `AGENTS.md` §Docs maintenance — canonical-home rule (one canonical home per fact; summaries + links elsewhere; canonical home table for every doc surface), a six-class docs audit checklist (names, numbers, structure claims, cross-doc consistency, dangling references, aspirational wording — each verified against the code, never other docs), "doc drift is a bug" rule (→ BUGS.md §F), release-readiness pointer; git-workflow step 3 points at the checklist. `docs/releases.md` §Release-readiness pass — the iterative pre-release loop (docs audit → bug sweep → refactor pass → re-audit until clean), with the mechanical layer (guards + CI gate) noted as complementary; release flow gains an explicit prerequisite. `BUGS.md` — §F formalised as the home for doc-vs-code drift (entry format + same-commit fix rule); workflow gains the doc-drift bullet. `docs/roadmap.md` per-item cycle step 6 — canonical-home rule for the docs updates. `scripts/release.sh` — preflight plan prints a release-readiness reminder.
- Documentation pass (2026-12-28): concise, de-duplicated, code-verified docs. `README.md` rewritten — formal, optimistic tone; VRAM worker tiers corrected to the code (4–8→2, 8–12→4, 12–20→6, ≥20→8; the old "≥16 GB→8" was stale); `llama-server` reclassified optional (matches `_setup_report()`; needs it at OCR runtime — noted); conda env name fixed (`pdfs-to-epub`); project structure updated for the `gui/` package. `docs/design.md` — GUI section corrected to the `gui/` package structure (was described as a monolithic `pdfs-to-epub-gui.py`); CI facts include mypy; integration count corrected to 4; new subsystem entries (cover extraction, quality report, chapterization, calibre push, cleanup, `--watch`); CLI option table deduplicated against README (env-var mapping kept); internal restatements (output layout, precedence, settings dialog) collapsed to canonical sections + links. `docs/user-guide.md` — options table reduced to the common set with a README pointer; restated FAQ entries shortened; backend table env name + backend-seam wording aligned with code. `AGENTS.md` — "Dependency rules" → "Entry points"; Tests section trimmed (testing.md is canonical for test policy); project structure → README pointer; parallelism decision → design.md pointer. `docs/testing.md` — keep-policy made canonical there; dangling "kept anyway" reference removed; integration count fixed. `docs/conda-env-setup.md` + `docs/setup-macos.md` + `docs/user-guide.md` — launcher fallback behaviour corrected (sh launchers resolve + auto-create the `pdfs-to-epub` env; no `surya`-env fallback on Linux/macOS — it exists only in the Windows `.bat`; `.venv` is a `launch-gui.sh` last resort). `CONTRIBUTING.md` + `docs/git-workflow.md` — stale `stable:` commit prefix removed; dev-extra install; mypy added to the verify block. `docs/environment-locking.md` — "sub-commands" → "flags". `pdfs-to-epub-gui.py` — stale docstring fixed (no `lib/` dir; GUI is the `gui/` package).
- Security pass (2026-12-28): `docs/security.md` rewritten to match the code — trust-boundary map (source → sink → control), explicit type-validation rules (no pydantic dependency; explicit checks + mypy gate), accurate timeout inventory, accurate path-containment story; a per-change checklist added and wired into `AGENTS.md` ("every code change satisfies docs/security.md"). Audit-found fixes: `hardware.py` smi probes now carry `_PROBE_TIMEOUT_S = 15` (a hung probe previously stalled detection); `.gitignore` gains `.env*` (the docs claimed it; the entry did not exist). `tests/test_security.py` pins the mechanical rules (no `shell=True`, `yaml.safe_load` only, CI type + dependency-audit gates).
- Session-learning pass (2026-12-28): added `tests/test_docs_sync.py` — five mechanical drift guards pinning the drift classes found in the B16–B26 audit (README flags vs `cli.py`; design.md key list vs `settings.DEFAULTS`; launcher env names vs `constants.CONDA_ENV`; GUI help settings terms; CI toolchain vs `environment.lock`). AGENTS.md: verify-CI-after-push rule; docs-sync grep and verify-fixes-against-behaviour conventions. `docs/testing.md`: CI-only-surface note + "CI red but local green" troubleshooting (B26 diagnosis path). `docs/conda-env-setup.md`: `env_resolve_python` ordering troubleshooting.
- Release-process hardening (2026-12-28): `scripts/release.sh` — the gate now includes the integration suite (the pandoc → EPUB → epubcheck conformance surface that ships; skipped with a warning when pandoc is absent), and the release commit's `ci.yml` run is watched green **before** tagging (`release.yml` runs lint/type/tests but not epub-conformance, so a red CI could previously publish anyway — B26 lesson). `docs/releases.md` — automated flow vs manual fallback disambiguated; fix-forward path for failed steps documented; post-release `## Unreleased` consumption convention documented; semver criteria added (MINOR = user-visible capability, PATCH = fixes/docs/refactor/CI). `AGENTS.md` — release-commit prefix convention aligned with `release.sh` (`chore: release prep`; `stable:` is a v1.x relic).

## v3.3.0 — tagged v3.3.0 (main) (2026-12-28)

### Changed
- Git workflow — roadmap items and bug fixes each get their own working branch (`roadmap/<N>-<slug>` / `fix/B<N>-<slug>`), squash-merged into `main` when ready and deleted; other work unchanged (docs/git-workflow.md, AGENTS.md, BUGS.md, docs/roadmap.md, docs/releases.md).
- `AGENTS.md` — remote URL corrected to `https://github.com/vijinho/pdfs-to-epub.git` (HTTPS), matching the configured `origin` (was documented as SSH).
- `docs/roadmap.md` — Section B cleared per its lifecycle rule (removal = shipped): items 4–15 and 17 were implemented and verified (history in v3.0.0/v3.2.0 above); item 16 (memoized hardware probes) closed as moot — the probes are already `@cache`'d — and moved to Section A (out of scope) with its Decision line. Item 7 note: the fallback chain is tested as surya/unknown→exit-2/unavailable-warning; the `marker_single` backend does not exist in this codebase.
- `docs/roadmap.md` — added items 18–20 from the 2026-12-28 research pass: 18 born-digital text-layer fast path (5/10), 19 OCR language handling (4/10), 20 per-file timing + bench.py documented/tested (3/10).
- Code cohesion pass over the bug-fix-touched files (per docs/refactoring-guide.md, behaviour unchanged): `paths.epub_exists_nonempty` added and the inlined exists-and-non-empty checks replaced in `progress.py`/`gui/worker.py` (R1); `progress.deliverables_ok` made public and the GUI's failed-revalidation loop extracted into `gui/app.py::_repopulate_failed`, sharing the CLI's resume-time deliverable check (R2); duplicated comment removed from `_start_conversion` (R3); `launch-gui.bat` env-resolution blocks consolidated (R4).

### Fixed
- B15 — EPUB cover now embedded: pandoc 3.11's EPUB writer keys off `cover-image` metadata, not `cover`; the wrong key was silently ignored so every EPUB shipped cover-less despite the cover PNG being rendered beside the Markdown. Hermetic cmd-capture test (`test_epub.py`) + integration assertion on the built zip (`test_epub_integration.py`).
- B16 — `docs/design.md` settings key list corrected: `preserve_folders` now documented as `true` + honoured (was "false — legacy/ignored"); full key list audited against `settings.py` DEFAULTS/validate — `preserve_folders` was the only drift.
- B17 — `docs/refactoring-guide.md` refreshed to the current architecture: surya backend via the `ocr` registry, `gui/` package + thin GUI entry, current module list, updated invariants (`.progress.json` timestamps/epub_done, GUI public names), hardware-derived dpi/parallel note, project test commands, refactor-branch workflow.
- B18 — `ocr.py` module docstring corrected: dropped the false "legacy aliases" claim; `run` inputs now list `page_range`; the "add it to settings.py validation" step replaced with the reality that `_parse_backend` validates against `available_backends()` (registration suffices).
- B19 — legacy `surya` conda-env name drift fixed: `launch-gui.bat` now resolves `envs\pdfs-to-epub` first (legacy `envs\surya` kept as a guarded secondary fallback); `docs/conda-env-setup.md` and `docs/testing.md` aligned with `scripts/lib/env.sh` reality (macOS uses the `pdfs-to-epub` env; no legacy env fallback; `.venv` last-resort only in `launch-gui.sh`).
- B20 — README/user-guide flag documentation synced with `cli.py`: all missing flags documented (`--lang`, `--calibre`, `--setup`, `--info`, `--list-backends`, `--ocr-backend`, `--check`, `--cleanup`, `--cleanup-dry-run`, `--snapshot`, `--verify`, `--verify-restore`, `--lock`), README options table grouped (conversion / backends / environment / maintenance); the `--help` "debug info" claim corrected; tools pointer fixed (`--check`/`--setup`/`--info`); `--dpi` default corrected to auto-detected (96/192); the OCR-backend "settings-validation entry" step updated (validation is automatic via `available_backends()`); user-guide gained `--info`/`--check`/`--cleanup`/`--cleanup-dry-run` rows.
- B21 — `docs/benchmarking.md` §8 consistency: header now describes the actual run (4-PDF samples set, all pages); the contradictory "M1 is the slowest" note dropped (table data untouched); a pointer line records the pages 1-3 single-sample figures (CHANGELOG v3.1.0 §8).
- B22 — GUI help dialog (`gui/app.py` `_show_help()`) now lists the full settings surface (running hours, parallel workers, DPI, output folder, language, OCR backend, keep-markdown, preserve-folders, calibre push, strict-epub, fonts, theme, logs); the output-location line corrected to the `output`-subfolder default.
- B23 — CHANGELOG history gap recorded: the CI coverage floor was reduced 65→60 in 677a61f (2026-12-26, "ci: … set coverage gate to CI-measured floor") — sample/GPU-dependent tests are skipped on GitHub runners (`samples/` untracked), so the CI-measured floor (~61.6%) sits below the local ~67%; the gate was set just under the CI-measured floor and is to be raised deliberately once sample-independent tests close the gap (per the ci.yml comment).
- B24 — GUI help dialog EPUB placement line corrected: "EPUBs are saved next to the source PDF (or into an explicit output folder)" — matching `epub_path_for` (default: beside the source PDF; explicit output folder: inside it); the B22 edit had stated the output-folder default instead. README.md:191 verified correct (same rule) — unchanged.
- B25 — `docs/design.md` backend paragraph corrected: the `run` signature now includes `page_range` (matches the `OCRBackend` Protocol), and the "add-a-backend" step drops the obsolete "settings-validation entry" — validation is automatic via `_parse_backend`/`available_backends()` (consistent with the B18/B20 corrections).
- B26 — CI `epub-conformance` job now actually pins pandoc: the apt install (Ubuntu resolute ships 3.7.0.2, whose EPUB writer lacks `<meta name="cover">`/cover-image properties and falls `xml:lang` back to the runner locale) is replaced by the official release tarball at the `environment.lock` version (parsed with awk; bin dir on `$GITHUB_PATH`). The job's "pinned to environment.lock" comment is now true; every push since the B15 integration test landed had failed `test_cover_embedded_in_epub`. Verified locally by simulating the install (release tarball on PATH → integration suite 4/4).

## v3.2.0 — tagged v3.2.0 (main) (2026-12-28)

### Changed
- `save_settings()` omits auto-derived `parallel`/`dpi` keys when they equal the hardware-detected value — settings.yml never goes stale (roadmap 17).

### Fixed
- B12 — `IMAGE_DPI_HIGHRES` env var now honored in the CLI (previously documented but ignored).
- B14 — removed stale `DEFAULT_DPI` constant and `DEFAULTS["dpi"]` static value; `default_settings()` is the single auto-detection entry point.

## v3.1.0 — tagged v3.1.0 (main) (2026-12-28)

### Added
- `docs/benchmarking.md` §8: all-machine SN10HR1B Datasheet_EN.pdf test-run table (pages 1-3, window off, 2026-12-28) — ryzen 11.7 s, k12 12.8 s, m1 93.1 s, m1pro 19.7 s, macmini 27.8 s; hardware specs inline.

### Changed
- `docs/testing.md`: verified test results refreshed to 2026-12-28 — full pytest suite + ONKYO sample conversion per machine (ryzen/k12 368 passed; m1/m1pro/macmini 367 passed, 1 skipped) — replacing the 2026-12-27 table.

## v3.0.0 — tagged v3.0.0 (main) (2026-12-27)

### Added
- Roadmap 4: `--check` probe-only mode wired into CLI + `launch-gui.sh --check` (verify tools, print missing, exit 1).
- Roadmap 5: `reconcile_progress()` — single pass reconciling md/epub existence into progress, reused by CLI and GUI resume paths.
- Roadmap 6: `--json` failures carry numeric `code` (0 success / 1 OCR / 2 EPUB / 3 skipped) alongside the human-readable message.
- Roadmap 7: `--backend`/`--ocr-backend` flag persists the chosen backend into `settings.yml` (single `ocr_backend` key; rest of file preserved); fallback-chain test for unknown/unavailable/available backends.
- Roadmap 8: per-source-tree cover-image cache in `pipeline.py` (`cover_for()`), reused by the GUI.
- Roadmap 9: `progress.prune_stale()` — stale-entry sweep at run start.
- Roadmap 10: CLI/GUI worker drain joins threads and flushes `.progress.json` on Ctrl-C drain.
- Roadmap 11: `settings.migrate_settings()` + `docs/settings.md` schema table.
- Roadmap 12: GUI split into `gui/` package (themes/fonts/worker/settings_panel/widgets/app); thin `pdfs-to-epub-gui.py` entry re-exports same public names.
- Roadmap 13: `cleanup.py` — `.tmp`/locks/stray-progress sweep with `--dry-run`.
- Roadmap 14: `bench.py` + `benchmarks/history.jsonl` — benchmark suite.
- Roadmap 15: static-asset test + `docker run --rm <img> --check` smoke path.
- `docs/security.md` — security audit rules (validation/escaping, secrets, file-system, deps, logging, subprocess, OCR content); referenced from AGENTS.md and README.md.
- `.progress.json` `epub_done` key — source of truth for EPUB build outcomes (key present = built, absent = legacy fallback); CLI and GUI record it, `resolve_resume` skips on it (absent = fall back to md+epub existence).
- `preserve_folders` setting (default True = preserved source-layout) wired through `paths.py`/`pipeline.py` (CLI + GUI): False = flat `<output>/<stem>/<stem>.md` layout. GUI "Preserve folder structure" checkbox; flat-layout GUI test.
- `epub_jobs.wait_with_progress()` — shared EPUB wait loop (on_done callback, `kill_on_cancel` for the GUI Cancel path); CLI and GUI both use it.
- `progress.resolve_resume()` — single resume-time deliverable-check owner (done_skip/rebuild) consumed by the CLI; `hardware.parallel_default()` — single hardware-derived worker-count entry point used by ocr/settings/pipeline; `epub_jobs.launch_epub_job()` — shared skip-on-exists EPUB spawn now used by the CLI (incl. retry path) and the GUI.
- CLI `--list-backends` (list registered backends + availability + default; `--json` for machines) and `--ocr-backend NAME` (override the backend for a single run) — re-added for scriptability; both are read-only/selection knobs, not registry changes.
- Unlimited OCR backend (`unlimited_ocr`): Baidu's `baidu/Unlimited-OCR` in the OCR stage — multi-page documents parsed in one `infer_multi` request (cross-page context), single pages via `infer`, per-page fallback when the model lacks `infer_multi`; GPU-only (torch + transformers, bf16), model cached per process, `UNLIMITED_OCR_MODEL` env var selects the model (e.g. `baidu/Unlimited-OCR-2`); serial inference (no `--parallel`). Registered in `ocr.py` defaults; shows up in the GUI backend dropdown and settings validation; 9 contract tests in tests/test_unlimited_ocr.py.

### Changed
- PySide6 pin bumped 6.6.3.1 → 6.12.1 (6.6.3.1 stubs incompatible with mypy 2.x); `requirements-lock.txt` regenerated.
- GUI entry `pdfs-to-epub-gui.py` split into `gui/` package (internal refactor; entry file unchanged in behavior).

### Fixed
- `verify.py`: dict-extractor `_tool_version` shadowed by the path-based one — `probe_environment()` crashed (TypeError) and `--snapshot`/`--verify` broke; renamed to `_extract_version`.
- `cli.py`: `--json` output corrupted by `_wait_for_window` raw prints; `--window` pagination now silenced with `--json`.
- `pipeline.py`: `--pdf` single-file path dropped `ram_mb` from `auto_parallel` — low-RAM scaling was silently skipped; now passes `detect_ram_mb()`.
- `setup.sh`: pandoc now a hard requirement (fail fast with a clear message) instead of an advisory note that failed the Step-4 check anyway.
- `launch-gui.sh`: unknown flags rejected (exit 2) and at most one enforce flag allowed (was silently forwarding to the GUI / relying on last-wins MODE overwrite).
- `pdfs-to-epub.sh`: explicit error + exit 1 when ensure-env fails (was a silent exit under `set -e`).
- `scripts/release.sh`: guard for missing `.venv` tools (ruff/python) with a readable message.
- `.github/workflows/release.yml`: coverage floor aligned with CI (50 → 60).
- `tests/helpers.py`: `fake_backend.run` now records `page_range` in the call tuple; `tests/test_pages.py`: removed vacuous `assert True`.
- `epub_jobs.py`: timed-out EPUB jobs are now killed and reaped unconditionally (no `kill_on_timeout` flag) — no hung-job leak regardless of caller.

### Removed
- Dead `kill_on_timeout` parameter on `EpubJobTracker` (always kill+reap now); `tests/test_stubs.py` (23 vacuous skip-stubs).

## v2.2.2 — tagged v2.2.2 (main) (2026-12-26)

### Added
- pytest-qt GUI widget tests (`tests/test_gui_widgets.py`, `gui` marker): drives the real MainWindow/SettingsDialog via `qtbot` + `QTest` — objectName-findable widgets, convert button state, theme toggle, log toggle, settings dialog toggles. GUI widgets tagged with `objectName` for reliable lookup.
- Coverage gate: CI now enforces `--cov-fail-under=65` (measured floor ~67%) so the suite cannot silently degrade. Also added `tests/test_viewer.py` (viewer TUI, 0% → 89%).
- EPUB validation harness: `epub-conformance` CI job (pandoc + epubcheck 5.4.0, pinned to environment.lock versions) runs the integration golden suite (`pytest -m integration -q`) so broken output fails early.
- Progress viewer: `pdfs_to_epub/viewer.py` + `pdfs-to-epub --watch <output_dir>` TUI — live bar, done/pending/failed counts, failure reasons with timestamps, in-flight files.
- Parallel OCR: CLI batch loop dispatches per-PDF OCR to a daemon-thread work queue bounded by `--parallel` (semaphore), drains results in dispatch order; main thread blocks on the semaphore so at most `parallel` surya subprocesses run at once.
- Docker: `Dockerfile` + `docker-compose.yml` + `.dockerignore` and a README section — headless CLI container (surya-ocr + pandoc + torch).
- `scripts/release.sh` — one command automated release: preflight (on main, clean tree, non-empty `## Unreleased`, tag absent) → bump pyproject → rename CHANGELOG section → ruff+pytest gate → commit/tag/push → `gh run watch` → PyPI 200 check → GitHub release object. `--dry-run` previews the plan without mutating.

### Changed
- `docs/releases.md`: release flow now one command (`scripts/release.sh <major|minor|patch>`), not 4 manual steps.

## v2.2.1 — tagged v2.2.1 (main) (2026-12-26)

### Added
- CI: `scripts/gui-smoke.sh` now runs on push/PR (GUI imports, MainWindow instantiation) alongside ruff + pytest.
- Bare `pip install pdfs-to-epub` (no extras) crashed at import time — `cover.py`/`metadata.py` imported pypdfium2 at module top level while pypdfium2 is an optional extra. Both now lazy-import inside the function that renders/extracts. Regression test in tests/test_imports.py.

## v2.2.0 — tagged v2.2.0 (main) (2026-12-26)

### Added

- `--pages <range>` (1-indexed, inclusive, e.g. `1-50,83`) — restricts OCR to the given pages via surya_ocr's `--page_range`; results are re-mapped to original page numbers so images/quality/markdown stay correct.
- Release workflow (`.github/workflows/release.yml`): pushing a `v*` tag runs the full suite (ruff + coverage floor), checks tag == `pyproject.toml` version, builds wheel/sdist, and publishes to PyPI via trusted publishing (OIDC, no stored token). `docs/releases.md` updated with the publish step, one-time trusted-publisher setup, and a manual fallback.

### Changed
- AGENTS.md: push-allowed rule (commits local by default; `gh`/`git push` permitted when user asks); `gh` path documented (`/home/linuxbrew/.linuxbrew/bin/gh`, not on PATH).
- AGENTS.md refreshed: read-only gh rule, 'ready' definition, serial-PDF decision moved to Design reference.
- docs/ brought up to date: testing.md snapshot (293 passed, 23 skipped, ~66% coverage; platform 31 tests; +bug_fixes/easyocr/setup_scripts rows), design.md (CI = lockfile+pip-audit, integration marker populated, easyocr backend registered), user-guide.md (--lang/--calibre/--setup/--verify rows; OCR backend in GUI settings).
- CONTRIBUTING.md PR step aligned with the read-only `gh` rule in AGENTS.md: `gh` for read-only inspection (`gh pr view`/`gh issue view`/`gh run list`/`gh release list`), `gh pr create` as the one write, and agents don't open PRs.
- CI restored the E3 lockfile flow: `pip-audit -r requirements-lock.txt` before install, then `pip install -r requirements-lock.txt && pip install -e . --no-deps` (was `pip install -e ".[dev,metadata,gui]"`).
- README: Internals + Design reference sections merged away (Guides carries the link); llama-server step shows the llama.cpp build URL; CLI llama-server hint now points at llama.cpp docs (SURYA-UPGRADE.md was deleted).
- README: Windows contradiction fixed (out of scope per roadmap, was "experimental, stubbed"); `llama-server` install line added; roadmap/bug/design/testing links in Guides; "What you get" trimmed to 5 differentiating points; "Running multiple instances" detail moved to docs/design.md (README keeps a pointer); dropped the Surya 2→2.5 changelog one-liner; quick-start note (repo checkout + surya env); tone asides trimmed.
- `docs/roadmap.md` leaned down: round labels and empty sections dropped; format spec moved to AGENTS.md → Roadmap discipline. Section A now covers streaming OCR, Windows and DRM/protected PDFs as by-design; Section B reseeded (PyPI publish, Docker, `--pages` range); items already implemented (CI, cover extraction) removed.
- `pyproject.toml`: SPDX license metadata (`license = "MIT"` + `license-files`), dropped the deprecated `License ::` classifier, `setuptools>=77` in build requires. Wheel builds clean.

## v2.1.0 — tagged v2.1.0 (main) (2026-12-26)


### Added
- PyPI publish (done, manual twine upload): `pdfs-to-epub` 2.1.0 uploaded to PyPI (wheel + sdist, twine check PASSED).
- Per-output-dir run lock: `pdfs_to_epub/run_lock.py` — a non-blocking flock on `<output_dir>/.run.lock` held for the whole run. CLI fails fast (exit 1) and GUI aborts with a warning when another instance (CLI or GUI) is already converting into the folder; `--dry-run` is unaffected; different folders still run concurrently.
- `.progress.json` v2: `timestamps` map (`created_at` on first pending, `finished_at` on done/failed, cleared on re-pending); `load_timestamps()` + `stale_done_keys()` helpers — CLI and GUI treat done-marked-without-`finished_at` as untracked (with a warning).
- CI: GitHub Actions workflow (`pytest` + `ruff check .` + coverage floor 50% on push/PR).
- `tests/test_easyocr.py` (8 tests: availability, missing-pdf, Reader init failure, happy path, low-confidence filter, progress callback) and `test_launcher_bat_and_command_reference_existing_gui`.
- easyocr OCR backend wired behind the registry (`ocr_backend: easyocr`); surya remains the default. Optional dependency — `is_available()` is False and `run()` returns None when easyocr is not installed.
- CLI: failed background EPUB jobs are requeued with exponential backoff (10s/20s/40s, max 3 attempts) instead of being left unbuilt.
- GUI: compact settings.yml editor pane (✎ YAML button, collapsible pane with Save/Reload).
- GUI `_first_heading`-style skip sanity: corrupt `.progress.json` is treated as untracked with a warning (CLI and GUI).

### Changed
- `run_full_pipeline` facade: `epub_error` surfaced in the result dict and `success` flips to False on EPUB failure (metadata injection failure stays tolerated, surfaced as `metadata_error`). Contract test updated.
- GUI EPUB-REBUILD branch emits `file_started`/`file_done` (elapsed + idx) symmetrically with the re-run path; per-file ETA/bar now covers rebuild files.
- CLI `_per_pdf_with_epub`: explicit `epub-rebuilt` branch (same outcome mapping as converted files).
- Covers are namespaced per-stem (`cover-<stem>.png`) — same-stem sources never collide.
- `make_epub` skip gate also requires a non-empty input `.md` (not just a non-empty EPUB).
- CLI window/display strings print exclusive-end semantics (`00:00–07:00`, not `00:00–06:59`).
- `_first_heading` regex anchored — orphaned/markup-leading lines (hoisted `<span id="page-N-M">`) are skipped.
- `toc.py` chapterize uses a position dict instead of O(n²) `order.index`.
- bbox-scale fallback removed: missing `image_bbox` logs a warning and skips block-image render for that page (the `dpi/96.0` guess was unverified and wrong at non-96 DPI).


### Fixed
- surya_worker: implement `_set_current_proc` / `kill_current_ocr` (+ `_current_proc` tracking) — the B2 contract was called in 5 places and imported by the GUI but never defined (B9).
- ruff: 13 pre-existing lint errors fixed (import sorting across `cli.py`/`pdfs-to-epub-gui.py`/`progress.py`/tests, `cover.py` E402, `cli.py` B007 unused loop var).
- Bug-hunt round 2:
  - cli: Calibre push builds final outcomes from the post-retry `epub_status` map (rebuilt-via-retry EPUBs are pushed; was using initial rc which skipped them).
  - cli: dry-run per_pdf entries report `epub: "pending"` (were false-positive "built").
  - hardware: `detect_vram_mb` falls through to rocm/amdsmi when nvidia-smi is present-but-broken (was returning 0); `detect_gpu_vendor_and_name()` reports `("nvidia", "NVIDIA GPU")` for nvcc-only/name-probe-failure boxes instead of dropping to ("unknown","unknown").
  - progress: `ProgressStore.save()` only overwrites keys actually mutated by the store (dirty set), so other writers' flips are no longer clobbered.
  - epub: freshness skip requires the EPUB strictly newer than the Markdown; missing/empty Markdown now returns `(False, [msg])` instead of crashing.
  - calibre: `calibre_available(library=...)` requires a real directory.
  - surya_worker: tag-strip regex handles self-closing tags (`<br/>`, `<hr/>`); image embeds keyed by `(page, ordinal)` so same-reading_order blocks don't overwrite each other (first block's image no longer orphaned); test updated accordingly.
  - epub_jobs: timed-out non-killed jobs get a bounded reap attempt.
  - GUI: normal-branch launch failure decrements converted, increments failed, emits epub_outcome/failed, and sets status failed; outcomes loop emits `failed` to the UI for EPUB build failures (files reach the Failed list); Re-queue re-enables at run end via force flag; failed-list revalidation requires non-empty md+epub; ETA uses cumulative done count instead of the per-file index.
- Roadmap C1 (lang note): docs/user-guide.md + docs/design.md document that `lang` feeds the EPUB language tag only; surya ignores it (no language flag), easyocr passes it to its Reader. GUI logs a warning at conversion start when surya + non-English lang.
- Roadmap C2: cleanup deletes `results.json`/`quality.json` sidecars alongside the .md.
- Roadmap C3: GUI worker emits `epub_outcome` per file; file list item colors green/red by per-file EPUB result.
- Roadmap C4: surya missing-image_bbox warning now logs once per run, not once per page.
- Roadmap C5: Re-queue/Add/Clear buttons disabled while a conversion is in flight.
- Roadmap C6: `--json` per_pdf entries carry an `epub` field (built/skipped/failed/pending).
- Roadmap C8: launcher smoke test asserts per-platform command + file existence.

- Bug-hunt fixes:
  - pipeline: nested-subfolder PDFs now pass the source-relative output dir to the OCR backend (was writing flat `<output>/<stem>/` while metadata/EPUB used the nested path — empty EPUBs for subfolder sources).
  - pipeline: `_is_system()` no longer exempts any path with a `src` ancestor (e.g. `/etc/src/x`); the workspace exception now only applies under `~/src` or `/usr/local/src`.
  - pipeline: `run_single_pdf`/`run_full_pipeline` catch any stage exception (not just `_OcrFailed`) and return a failure result instead of crashing the batch; EPUB parent mkdir failure is handled.
  - cli: `--dry-run` no longer writes a `pending` status to .progress.json; `main()` resets `_stop_requested` at entry; Calibre push uses post-retry final outcomes (retried-from-failing EPUBs are pushed).
  - epub: skip gate requires the EPUB to be not-older than the Markdown (stale EPUBs are rebuilt).
  - cover: non-3-channel renders log a warning instead of silently returning None.
  - epub_jobs: jobs killed on timeout are now reaped (no zombies).
  - surya_worker: hoisted `bytes(bitmap.buffer)` out of the row loop; (page, reading_order) collisions get unique image filenames; timeout path no longer double-appends/drains stdout.
  - easyocr_worker: honors the `lang` parameter; contiguous RGB view passed to readtext.
  - toc: headings inside fenced code blocks are no longer rewritten.
  - hardware: `detect_gpu_vendor_and_name()` reports `("nvidia", "NVIDIA GPU")` for nvcc-only boxes (was `("unknown", "unknown")`, breaking GPU-drift detection); `auto_parallel()` uses ram_mb for CPU-only systems.
  - calibre: `calibre_available(library=...)` honors the library argument.
  - platform: windows `launcher_command()` returns `./launch-gui.bat` like every other platform.
  - progress: `ProgressStore.save()` merges into on-disk state under lock (no clobbering by other writers); `_atomic_save` logs failures at warning level.
  - settings: verbatim `ocr_backend` overrides are alias-normalized (`marker` → `surya`).
  - GUI: `_make_epub` reports launch success; `pending_done` only tracks launched jobs; failed EPUB builds no longer count as converted and set status `failed` (was silently marked `done`); failed list re-validates md+epub existence on repopulate; `_start_conversion` catches any exception from output-dir resolution; ETA label no longer no-ops on a prefix the format fn never emits.
- B1 (flat-mode duplicate stems): GUI now namespaces the Markdown layout by source-relative parent (`<output>/<rel>/<stem>/<stem>.md`), same as the CLI — same-stem PDFs in different subfolders no longer collide. The `preserve_folders` checkbox and `_preserve_folders` no-op are gone (layout is always namespaced); the settings key is kept for backward compatibility.
- B2 (md-existence skip defeated EPUB retry): both CLI and GUI now regenerate the EPUB when the Markdown exists but the EPUB is missing/stale, keeping OCR skipped; skip only when md AND non-empty EPUB exist.
- B3 (cleanup rmdirs pre-existing empty parents): cleanup now deletes only md-owned `<stem>` folders and never rmdirs parents.

- CLI `main()` now exits 1 when any OCR/EPUB step failed (was: always 0).
- `run_full_pipeline`/`run_single_pdf` no longer force EPUB placement into the output folder: `explicit_output` now defaults to False (EPUB next to the source PDF, matching the CLI default contract); threaded through `run_pipeline` and `__main__`.
- `pipeline.py` `__main__` no longer defaults `--output` to cwd (`Path(".")`); default is now `<source>/output` with `explicit_output=False`.
- `run_full_pipeline` now propagates `metadata_error` in the result dict (was silently swallowed, unlike `process_pdf`).
- `make_epub` skip gate now treats zero-byte/stale EPUBs as non-done and rebuilds.
- `EpubJobTracker.wait_all()` returns outcomes in insertion order, not poll order.
- `_classify` retry check now looks at stdout+stderr, not stderr only (stdout-only pandoc errors no longer waste 15s of retry backoff).
- `inject_metadata` refreshes the `meta.json` sidecar even when front matter already exists (was: stale sidecar left next to a hand-edited file).
- Calibre integration requires `calibredb` specifically (the `calibre` GUI launcher does not support `add` with a library path).
- `no_epubs` test helper returns rc=0 poll semantics (was a bare MagicMock, which now fails the new exit-code assertion).

### Added
- docs/roadmap.md: improvements section (bbox-scale fallback verification, `_first_heading` span-anchoring, toc O(n²), window/display cosmetics, epub skip sanity, future OCR backends, GUI polish).
- tests/test_bug_fixes.py: regression tests for the three tracked bugs (B1 layout namespacing, B2 EPUB-rebuild-on-missing, B3 parent-folder rmdir).

## v2.0.0 — tagged v2.0.0 (main) (2026-12-25)

### Removed
- CLI `--output` flag (redundant with positional `output_dir`) and `--ocr-backend` flag (backend is chosen via `ocr_backend` in settings.yml; the OCRBackend registry and `register_backend()` remain for adding future backends).
- Dead `detector_batch_size` parameter threading through `run_surya_single` / `SuryaBackend.run` / `process_batch` (Surya 2.5 has no detector batching).


### Added
- `launch-gui.sh` now auto-detects and auto-fixes the environment via
  `scripts/ensure-env.sh`: creates the `surya` conda env (python 3.12) and
  installs `PyYAML`, `pypdfium2`, `PySide6` and `surya-ocr` when missing.
  Flags `--check` (report only) and `--no-install` (report + manual steps).
- Added `setup.sh` — a plain-language one-time setup script for non-programmers
  that walks through tool checks, env creation, package install and verification,
  and calls the same shared library (`scripts/lib/env.sh`) as the launchers.
  `pdfs-to-epub.sh` now also resolves the env via that shared library instead
  of its own inline activation logic.

### Added

- post-upgrade improvements (confirmed scope, record decisions 2026-12-25)
  - A1: table/math passthrough verified — `<table>`/`<math>` survive surya_worker → Markdown → EPUB (test added)
  - A2: inline formatting — keep only `<b>`/`<i>`/`<sup>`/`<sub>`/`<em>`/`<strong>`; everything else stripped (parser + fallback)
  - A3: reading-order regression test — new `tests/test_surya_parsing.py`
  - B1: chapter/TOC — `toc.py` chapterize keeps N most frequent headings as chapters (rest demoted to sub-headings); wired into make_epub
  - B2: quality report — per-block confidence aggregated; `<output>/<stem>/quality.json` (threshold 0.80, no CLI flag)
  - B3: cover image — first page rendered via pypdfium2 (no PIL/numpy dep); EPUB cover via `cover` metadata; wired into EpubStage + CLI/GUI background jobs
  - C1: multi-language — `--lang` CLI flag + settings `lang` key → front-matter `lang:` (EPUB `lang` metadata); GUI language field; surya_ocr has no language flag (backend-detected, documented no-op)
  - C2: EPUB 3.3 accessibility — verified (pandoc 3.11 emits schema:accessMode/accessibilityFeature/accessibilityHazard + DC metadata in the OPF; integration test added)
  - C3: Calibre integration — `--calibre` flag + settings key; `calibre.py` pushes finished EPUBs via calibredb/calibre CLI (no Calibre installed → graceful False)
  - D4: Apple Silicon path — documented in README (brew miniconda, llama.cpp Metal, brew pandoc/epubcheck, platform dispatch); no `--platform` flag yet (docs-only first)

- Surya 2.5 upgrade (Route A): `surya_worker.py` shells out to `surya_ocr` (one PDF in → results.json out); Markdown is generated from results.json blocks (reading_order walk, `clean_block_html` for text/headings, tables/math passed through verbatim, skipped/error blocks dropped); `surya_ocr_path()`/`ensure_surya_ocr()`/`run_surya_single()` kept as aliases. `ocr.py` interface unchanged (detector_batch_size gone from settings/pipeline/CLI/GUI; backend tolerates the no-op). `conda.py`/`verify.py` probe `surya_ocr`/`surya-ocr`. `auto_batch_size()` removed; `IMAGE_DPI_HIGHRES` replaces the `SURYA_*_DPI` trio; `DETECTOR_BATCH_SIZE`/`--detector-batch-size` removed. 222 passed, 23 skipped, ruff clean.

- progress writes are single locked+atomic (flock + tmp rename) (A6)

- launchers exec the env python explicitly (A10)

- GUI flat-mode md_path_for routes through md_path_for (single-stem layout) (A1)

### Removed
- `--window economy7` removed — redundant with `default` (both 00:00–06:59); `--window default` covers it.

### Changed

- Marker removed — `marker.py` renamed to `surya_worker.py`; `MarkerBackend` → `SuryaBackend` (registered name `surya`, legacy `marker` aliased); `run_marker_single` → `run_surya_single`, `surya_ocr_path`/`ensure_surya_ocr` kept; `conda.ensure_marker_env` → `conda.ensure_surya_env`; conda env `markerpdf` → `surya` (env must be recreated: `conda create -y -n surya python=3.12 && pip install surya-ocr pypdfium2`); launchers, docs, README, `environment.lock`, `settings.yml` updated; dependency `marker-pdf` was not present in requirements/pyproject (nothing to remove). `marker_single_path`/`ensure_marker_single` aliases removed. Legacy alias mapping (`marker` → `surya`) kept in settings validation + ocr factory for backwards compatibility. 245 passed, 23 skipped, ruff clean.

- shared test scaffolding in `tests/helpers.py` (touch_pdf/layout/write_md/settings_file/fake_hw/no_conda/no_epubs/load_gui_module+qapp); tests import it instead of re-defining inline

- shared `text_utils.clean_text()` in `metadata.py` + `epub.py` (was duplicated HTML-strip/link-strip)

- settings `_parse_int`/`_parse_bool`/`_parse_str`/`_parse_backend` hoisted module-level (was nested per-function); `cli_settings_json` keeps its loose, no-range-check behavior

- `cli._setup_report` reuses `hardware_json()` instead of re-probing cores/RAM/VRAM/GPU

- shared `pipeline.common_ancestor()` for the GUI's source-root computation

### Fixed

- bug-fix pass across CLI/GUI/library — converted branch records tracked EPUBs (Calibre push no longer skips converted EPUBs); skipped branch no longer launches a wasteful EPUB job/cover render; `save_settings` creates the config directory (saves no longer silently no-op); `cleanup.delete_intermediate_markdown` deletes only the `.md` files (never the whole `<stem>` folder — EPUBs/covers survive); `epub.make_epub` builds on a temp copy (sanitize + chapterize never rewrite the source `.md`); `run_pipeline` discovers PDFs recursively (`find_pdfs`, symlinks skipped) instead of top-level globs; `mid_run_check` guard is live again (CLI/GUI set `pending` before OCR); `surya_worker` self-closing keep tags emit `<tag/>` (was unclosed); GUI common-ancestor output-dir validation (was `pdfs[0].parent`), symlink-safe folder add, orphaned EPUB jobs killed on exception/close. `EpubJobTracker.wait_all` is now poll-based (shared 3h deadline, finished jobs return immediately) — tracker tests updated. 245 passed.

- pipeline skip-check + unconverted filter now use md_path_for (B1)

- _make_ctx md_file doubled path — now output/base/stem.md, matching the surya_worker write path (B2)

- extract_pdf_meta keeps all keys (creationdate/moddate now parse-able; front_matter_for filters) (B3)

- run_surya_single + CLI entry use surya_ocr_path() (PATH → conda env fallback) (B4)

- process_batch chunk math uses math.ceil + bounds-check so no PDFs are dropped (B5)

- GUI done-status now rc-aware after EPUB wait; cancel kills outstanding EPUB jobs instead of blocking on them (B6+B7)

- pipeline/surya_worker auto-detect uses hardware.auto_parallel()/auto_batch_size(); CLI defaults 0=auto (B8)

- inject_metadata builds front matter via front_matter_for (one date path); sidecar only on real write (B9)

- _make_ctx epub_file derived from epub_path_for (B10)

- conda check_output probes bounded (30-60s); expiry treated as conda-not-found (B11)

- guard int() on SURYA_INFERENCE_PARALLEL/DETECTOR_BATCH_SIZE (B12)

- GUI log path computed once and cached, not re-timestamped per line (B13)

- surya_worker subprocess kill drains stdout + kills the process group (B14)

- pipeline log uses unconverted count as numerator (B16)

- --verify-restore reads the --settings file (B17)

- pandoc retry classifies retryable vs deterministic, dedupes stderr, skips empties (B18)

- cancelled runs delete intermediary markdowns (only the created ones) (B19)

- GUI flat-mode EPUB path mirrors CLI layout (source-relative parent preserved) (B20)

- ETA computed from done-count carried through file_done signal (B21)

- launch-gui.bat resolves script dir via %~dp0 + env python (B22)

- ruff check clean (import sort, parens, drop unused var)

### Documentation

- GUI cancel-between-files gap documented in design.md (B15)

- trimmed markdown docs (design.md testing/integration sections -> pointer to docs/testing.md; README testing + structure tightened; AGENTS.md tests/structure tightened; CHANGELOG.md v1.6.0 condensed to bullets; BUGS.md prose tightened)

- new docs/testing.md — how to run the suite + how tests are grouped (pure-logic / end-to-end / integration-gated / skip-stubs); README links it from Testing

- design.md/README.md/user-guide.md reflect session changes (locked atomic progress writes, env-python launchers, flat-mode layout, rc-aware done status, cancel cleanup, pandoc retry classes, ETA done-count, conda timeouts, env-var int guards, surya_worker process-group kill); AGENTS.md push note (end-user owns push); launch-gui.bat experimental banner restored

### Chore

- docstrings on every previously-undocumented function (library + nested); rule added to AGENTS.md ("Every code block is documented") and AGENTS.md/testing.md (shared-code library rule)

- ROADMAP A1–A13 all landed — removed from docs/roadmap.md (A6/A10/A1 via commits; A2–A5/A7–A9/A11–A13 via bug fixes)

## v1.6.0 — tagged v1.6.0 (stable branch) (2026-12-24)

- Duplication consolidation: new `pdfs_to_epub/cleanup.py` (`delete_intermediate_markdown`: dedupe folders, rmdir empty parents) shared by CLI + GUI; `DEFAULTS` dict in `settings.py` as the single source of truth (`default_settings()` builds from it); `surya_ocr_path()`/`ensure_surya_ocr()` delegate to `conda.find_env_bin()`/`ensure_surya_env()`; `cli.py` `_window_bounds()` delegates to `window_hours.settings_bounds()` and the already-converted count to `md_path_for()`; `ProgressStore` loads via free `load_progress()`/`load_failures()`; stale untracked `build/` and `pdfs_to_epub.egg-info/` removed.
- Test-suite audit: latent correctness fixes (stage-chain `_fake_metadata` injected `{}` via `list.append`; no-op `pytest.raises` in `test_verify.py`; dead `if False` in `test_cli_integration.py`); real sanitize/hardware-cgroup tests moved out of stub files; tautological `test_verify_restore_hint_key_mapping` → real `restore_commands(platform=…)` dispatch tests; 5 duplicated `hardware_json` monkeypatch blocks → one `ctx_env` fixture; 7 stub files merged into `tests/test_stubs.py`; 6 new `parse_pdf_date`/`front_matter_for` tests; style cleanup. Behavior-neutral, test-only.
- Docs: README project-structure block fixed; AGENTS.md slimmed and split (release process moved to CONTRIBUTING.md → "Releases").
- Shared orchestration layer (D3): `window_hours.py` (`in_window` / `seconds_until_open` / `settings_bounds`), `epub_jobs.py` (`make_epub_job` + `EpubJobTracker` — ordered `wait_all()`, timeout→-1, rc-or--1), `conda.ensure_surya_env()` — CLI and GUI delegate to them; PySide6 shell untouched. 24 hermetic tests; 217 passed.
- Platform abstraction (D1): `pdfs_to_epub/platform.py` shim — `detect_platform()` (sys.platform → os.uname()), `locate_conda_sh` / `locate_tool` / `gpu_mib` / `total_memory_mib` / `launcher_name` / `launcher_command`; Windows/FreeBSD raise `UnsupportedPlatformError`. Launchers consolidated (`.command` + `.bat` added). 29 hermetic tests. Linux byte-identical.
- Pipeline stage chain (D8): `pipeline.py` composes OCR → metadata → EPUB as `OcrStage` / `MetadataStage` / `EpubStage` (`StageContext`); `OCR_ONLY_CHAIN` for ocr-only. Byte-identical output; 8 stage-chain tests.
- Environment verification (B4): committed `environment.lock` (YAML) pins the last known-good env (python, conda env, surya_ocr, pypdfium2, torch/CUDA, pandoc, epubcheck, GPU probe). CLI flags: `--snapshot` (atomic write), `--verify` (exits 0 match / 1 required drift / 2 optional-only drift), `--verify-restore` (reinstall hints; refuses while a conversion is pending). GPU probe recorded-but-warn. `--lock` overrides the lockfile path. 15 hermetic tests.
- GUI subfolder preservation (B1): `preserve_folders` setting (default false); settings dialog checkbox; markdown placement/skip-exists/OCR out-dir route through the preserved layout (common-ancestor root; `md_path_for`/`epub_path_for` reused). Flat unchanged when off.
- Shared option-resolution facade + parsed settings (D10/D11): `parse_settings()` (defaults ← yaml ← overrides; unknown keys ignored; `ocr_backend` kept verbatim so a bad name raises → exit 2) and `resolve_context()` in `settings.py` — one options dict with lazy imports; CLI `main()` is a thin consumer; GUI output resolution routes through it.
- Golden EPUB + epubcheck in CI (C2): `tests/fixtures/golden.md` (+ committed PNG); CI installs pandoc + pinned EPUBCheck v5.4.0 (sha256-verified), builds + runs epubcheck — ERROR/FATAL fails the job. Integration-gated test via `pytest -m integration`.
- Output path validation (E4): `resolve_output_dir` (expand `~`, resolve symlinks incl. not-yet-existing paths, refuse system/root dirs) shared by CLI + GUI; `find_pdfs` skips symlinked dirs; Markdown/EPUB paths containment-checked.
- Dependency pinning/audit (E3): `requirements-lock.txt` (exact pins + sha256, via pip-compile); CI audits with pip-audit before installing; CI installs from the lockfile + `pip install -e . --no-deps`; `pip-audit>=2.0` in the `dev` extra.

## v1.5.0 — tagged v1.5.0 (stable branch) (2026-12-24)

- `--setup` flag: `pdfs-to-epub --setup` prints a per-tool environment report (python, conda env/surya_ocr, pandoc, epubcheck, pypdfium2, torch/GPU) with exit codes 0 (all required present) / 1 (required missing) / 2 (optional missing); `--json` emits the same report machine-readably.
- `pdfs_to_epub/conda.py`: shared conda discovery + activation helper (find_conda_sh / find_env_bin / activate_conda_env) — replaces the copy-pasted lookup in cli.py, surya_worker.py, GUI. Activation uses `shlex.quote` for the source/activate command.
- `pdfs_to_epub/progress.py` now exposes `ProgressStore` — one in-memory dict per output dir, one save() per status flip (was three read-modify-write cycles in set_status).
- CLI `--json` output now includes `epub_failures` and appends EPUB failures to the `failures` list (was: stderr-only count).
- CLI window pause is interruptible: short-sleep loop honoring SIGINT/SIGTERM; exits 130 on Ctrl-C.
- CI: `pytest-cov` with a 50% floor (pure-logic modules well above; total 53%).
- Silent `except Exception` sites now log at debug level (hardware/surya_worker/metadata/settings/pipeline/json_utils).
- Docs: untrusted-input stance for OCR'd Markdown noted in README Limitations; release checklist gained a clean-git-status step.

## v1.4.0 — tagged v1.4.0 (stable branch) (2026-12-24)

- Docs: AGENTS.md streamlined further — merged branch/prefix tables, compacted structure/commands/GUI-headless/deps sections, fixed typo.

- Docs: markdown docs tightened and consolidated — `design.md` and `roadmap.md` moved to `docs/`; README.md, docs/user-guide.md, AGENTS.md, CONTRIBUTING.md, docs/design.md made more concise and unambiguous; a single CLI-vs-GUI matrix in design.md; AGENTS.md gained a docs/*.md update rule and a BUGS.md/CHANGELOG.md bridge rule; ROADMAP items carry difficulty tags (x/10).

- OCR backend abstraction: `pdfs_to_epub/ocr.py` — `OCRBackend` interface + registry + factory. The pipeline, CLI and GUI resolve the backend once and dispatch through it, so surya_ocr is no longer hard-wired. `surya_worker.py` gained `SuryaBackend` (env vars, command, progress parsing, output layout, timeout, conda-env lookup all owned there); `run_surya_single` kept as a compatible alias. CLI gains `--ocr-backend` (default: settings.yml `ocr_backend`, else `surya`); GUI gains an OCR backend dropdown in the settings dialog. Unknown backend name fails fast (exit 2). `settings.yml` supports `ocr_backend` (validated against registered names). Tests: `tests/test_ocr_backend.py` (factory, dispatch via fake backend, settings round-trip).

- Linting/formatting: `ruff` configured in pyproject.toml (E,F,I,UP,B,RUF,FURB; `E501` and ambiguous-unicode rules ignored), wired into a new CI workflow alongside shellcheck and pytest; `dev` extra now includes ruff. Ruff findings fixed, including a real bug in `front_matter_for` (`date` local shadowed `datetime.date`, causing UnboundLocalError when PDF metadata date was missing).

- Hardware detection now honors cgroup limits — CPU cores and RAM are read from cgroup v2 (`cpu.max` / `memory.max`) or v1 (`cpu.cfs_quota_us` / `cpu.cfs_period_us`, `memory.limit_in_bytes`) when present, falling back to host `os.cpu_count()` / `/proc/meminfo`. The cgroup root is overridable via `PDFS_TO_EPUB_CGROUP_ROOT` for testing.

- GUI: background EPUB jobs — the worker spawns `python3 -m pdfs_to_epub.epub` per PDF (like the CLI) and waits for them after the loop, logging each `[EPUB ✓]` / `[EPUB ✗]`. Strict EPUB failures are surfaced the same way.
- GUI: per-file progress — `run_surya_single` streams surya_ocr's output; each page token parses to a 0..1 fraction emitted as a `file_progress` signal, driving the per-file bar.
- CLI: `--strict-epub` flag (and `strict_epub` setting) — epubcheck ERROR/FATAL lines fail the EPUB job instead of being logged as warnings.
- ETA: `pdfs_to_epub/eta.py` — rolling-average ETA + formatting, unit-tested; GUI uses it instead of the inline math.
- `pdfs_to_epub/pipeline.py` main now uses argparse (was hand-rolled argv parsing).
- `metadata.py` is the single source of PDF metadata extraction; `extract_pdf_meta.py` is a thin YAML-printing shim. Dead `figures.json` sidecar dropped.
- GUI EPUB path uses the shared `epub_path_for` rule (explicit output → output folder; default → next to source PDF).
- Tests: pandoc-backed golden test for sanitize_markdown → make_epub (integration-gated); real ETA tests.
- Docs: `docs/user-guide.md` (batch conversion, GUI usage, troubleshooting FAQ).
- Docs: design.md/README.md updated for all of the above.


- Docs: design.md rewritten as English pseudo-code; CLI design section updated to current behavior (settings-based window, recursive Markdown layout, dry-run, background EPUB jobs for already-converted files). AGENTS.md: new rules — design.md must stay pseudo-code, and CLI/GUI changes must update design.md in the same change.

## v1.3.0 — tagged v1.3.0 (stable branch) (2026-12-24)

- EPUB: epubcheck errors are non-fatal — once pandoc generates the EPUB, any epubcheck ERROR/FATAL/WARNING is logged as warnings and ignored (never surfaced as a build failure).

- GUI: estimated time remaining — the worker timestamps each file (`file_done` signal); the GUI keeps the last 5 durations and shows a rolling-average ETA next to the overall bar (`ETA: ~N min (~Xs/file)`), plus muted/amber/green/red per-file color coding.
- GUI: failed-files listing — worker captures errors from `run_single_pdf` and emits `failed(path, reason)`; `progress.py` records a `failures` map (path → reason) in `.progress.json`; the GUI shows a "Failed (n)" list with reasons and a "Re-queue Failed" button that resets selected (or all) failed files to pending for retry.
- GUI: ETA/failed-files work wired to tests — `tests/test_progress.py` (failures map round-trip) and `tests/test_gui_worker.py` (elapsed timing, failed signal, exception capture).

- Bugs: `inject_metadata` omits empty `author`/`subject`/`creator` front-matter keys (empty `dc:subject` made every OCR'd EPUB fail epubcheck RSC-005).
- Bugs: `pipeline --pdf` now exits 1 when the per-PDF OCR fails (was always 0).
- Bugs: `python3 -m pdfs_to_epub.metadata` no longer emits a RuntimeWarning — `metadata` import made lazy in `__init__.py`.
- Bugs: `make_epub` now calls `sanitize_markdown` — collapses empty-src images (`![alt]()`) into italic alt text, moves empty page-anchor spans out of headings into standalone HTML blocks, strips empty `subject`/`author`/`creator` front-matter keys. Real OCR'd manual rebuilt: epubcheck 0 errors.
- Bugs: installed package metadata was stale (1.2.0 vs pyproject 1.3.0) — reinstalled as editable, `--version` now reports 1.3.0.
- CLI: now honors `running_hours_enabled`/`start_hour`/`stop_hour` from settings.yml (wrap-midnight aware) when `--window` is left at default; `cli_settings_json` exports the hours keys.

- Tests: main-program integration tests — CLI `main()` (dry-run JSON summary,
  converted/failed/skipped, keep_markdown, progress file), GUI `ConversionWorker`
  (skip/done/failed, signals, resume), `run_pipeline` counting — with the OCR
  subprocess monkeypatched out. Real OCR stays manual; the `integration`
  pytest marker is registered but intentionally empty.

- Tests: real tests for the pure-logic library modules (settings,
  json_utils, progress, hardware auto-detect thresholds, metadata injection,
  pipeline path computation / dry-run / skip) plus explicit `pytest.skip`
  stubs with documented reasons for the GPU/subprocess-bound functions
  (`surya_worker`, `epub`, pipeline orchestration, CLI main, hardware probes,
  `extract_pdf_meta`). Adds `[tool.pytest.ini_options]` and an AGENTS.md
  "Tests" rule (every library function must have at least a stub).

- GUI: font selector — variable-width sans (Sora) and fixed-width mono
  (Intel One Mono) families, with fallback to the platform default when a
  family is unavailable. Sora and Intel One Mono TTFs are bundled in
  `assets/fonts/` under the SIL OFL 1.1 (`OFL.txt` included, attribution in
  README); loaded via `QFontDatabase.addApplicationFont` at startup. Two
  combos + live preview in the Settings dialog (default `Sora` / `Intel One
  Mono`). `font_sans` / `font_mono` persist to `settings.yml`.

- GUI: light/dark theme toggle — a header button (`☀ Light` / `🌙 Dark`)
  flips between two themes immediately and persists `theme` to `settings.yml`
  (default `dark`). Both themes are built from a single color dict; inline
  styles (info bar, drop zone, drop label, current-file label, log console)
  are re-applied on toggle.

- CLI: new `--json` flag — emits a machine-readable JSON summary to stdout
  (`total`/`converted`/`skipped`/`failed`/`window_count` + per-PDF status +
  failures list) for scripting. Human-readable output is suppressed; warnings
  go to stderr.
- Shared JSON helpers in `pdfs_to_epub/json_utils.py` (`load_json` / `save_json` /
  `emit_json`), used by `progress.py`, `pipeline.py`, and the CLI.
- GUI: the "Keep markdown files?" yes/no end-of-run popup is replaced by a
  "Keep intermediary markdown files" checkbox on the settings panel (default
  keep). The CLI honors the same `keep_markdown` setting — intermediary
  Markdown created this run is deleted when the checkbox is off.
- Crash-resume: a `.progress.json` file in the output folder records each PDF's
  status (`pending`/`done`/`failed`). On resume, PDFs marked `done` are skipped
  entirely; PDFs marked `failed` or `pending` are retried; PDFs with no status
  fall back to the Markdown-existence check. Applies to both GUI and CLI.

## v1.2.0 — tagged v1.2.0 (stable branch) (2026-12-23)

- Package: `lib/` renamed to `pdfs_to_epub/` and made installable via `pyproject.toml`
  (`pip install .`). The CLI is now a console script (`pdfs-to-epub`) backed by
  `pdfs_to_epub/cli.py` — conda activation, window-pausing, and background EPUB
  jobs moved from bash into Python. `pdfs-to-epub.sh` is a thin Bash shim.
  Version is read from package metadata (git fallback for dev).
- Settings: default settings file is now `~/.config/pdfs-to-epub/settings.yml`
  (repo checkout `settings.yml` is used as a dev fallback).
- GUI: pause/resume for the active job — the Convert button toggles between
  "▶ Convert" (idle, queue non-empty), "Processing…" (running; click pauses),
  and "▶ Resume" (paused; click resumes). Pause is between files only; cancel
  still works during pause. The button reverts to "Convert" when the queue is
  ready and the job is not running.
- Docs: added a "Stalled / looping agents" rule to `AGENTS.md` — when an agent is blocked by a repeating condition, it must stop, describe what was tried, suggest a fix, and prompt the user (cancel/undo, attempt fix, or do nothing further) instead of looping.
- Docs: added a rule to `AGENTS.md` requiring GUI changes to be reflected in `design.md` in the same change.

- CLI: new `--settings <path>` option — specify the settings.yml file to read
  defaults from (default: `<repo>/settings.yml`).
- Both CLI and GUI now use `settings.yml` for default values (parallel, DPI,
  detector batch size, output folder). The file was renamed from
  `pdfs-to-epub-gui-settings.yml` to `settings.yml`. CLI precedence:
  CLI option > environment variable > `settings.yml` > auto-detection.
- CLI: orchestration moved from bash into `lib/pipeline.py` (shared with the GUI).
  `pdfs-to-epub.sh` is now a thin wrapper — conda activation, window-pausing, and
  background EPUB jobs only. Hardware detection delegated to `lib/hardware.py`
  (with fixes: VRAM parsing, CPU model, GPU vendor detection).
- CLI: new options `--dry-run` (print planned actions without converting),
  `--verbose` (extra debug output), and `--version` (print version and exit).
- CLI: default processing window changed from `default` (00:00–06:59) to `off`
  (no pause) — conversion begins immediately unless `--window` is explicitly
  specified. `default` and `economy7` remain available via `--window`.

## v1.0.0 — tagged v1.0.0 (stable branch) (2026-12-22)

**Initial release to GitHub:**

- `pdfs-to-epub.sh` — main Bash script (PDF → Markdown → EPUB pipeline)
- `pdfs-to-epub-gui.py` — PySide6 desktop GUI (drag & drop, settings dialog, EPUB pipeline)
- `launch-gui.sh` — launches the GUI with the `surya` conda env
- `lib/extract_pdf_meta.py` — PDF metadata → YAML front matter helper
- `README.md`, `AGENTS.md`, `CONTRIBUTING.md`, `design.md` — docs
- `LICENSE` — MIT license
- `.gitignore`, `.gitattributes` — repo hygiene
