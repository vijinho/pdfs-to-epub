# BUGS

Tracked in git — working state here; the durable record of fixes is `CHANGES.md` (`fix: ...` entries). Each bug gets a unique number (B1, B2, ...) under its severity section, numbered globally. Structure mirrors `docs/ROADMAP.md`:

- `- [ ] BN (R/10). <title> — <detail>. Decision (YYYY-MM-DD): <chosen fix>.`
- R = difficulty 1 (easy) .. 10 (hard), estimated at add time.
- Workflow: propose options with a rank, ask the user, record the Decision line.
- Lifecycle: when a fix lands, tick the box and remove the item in the same commit — the durable record is `CHANGES.md`.

Separation from `docs/ROADMAP.md`: BUGS.md = confirmed defects (one per bug, severity sections, B-numbers). ROADMAP.md = improvements/work with no confirmed defect (theme sections); a roadmap item that fixes an existing bug cross-references the B-number and never re-lists the defect. If an item in ROADMAP.md is really a confirmed defect, it belongs in BUGS.md.

## A. Critical

## B. High

- [ ] B1 (3/10). Pipeline skip-check uses double-nested path — `pipeline.py` (~line 97) checks `output/<stem>/<stem>/<stem>.md`, but marker writes `<output>/<stem>/<stem>.md`. Already-converted PDFs are never detected → everything reprocessed, and `unconverted` (~line 108) applies the same wrong path. Note: CLI `process_pdf` itself uses `md_path_for` (correct), the skip loop is separate. Decision (2026-12-24): use `md_path_for` in the skip-check and `unconverted` filter.
- [ ] B2 (3/10). Metadata stage writes front matter to a nonexistent doubled path — `pipeline.py` (~line 233, `_make_ctx`): `md_file = output_dir/base/base/base.md` vs marker output `output_dir/base/base.md`. `inject_metadata` targets the wrong file when run via `run_full_pipeline`; real .md left un-injected. Decision (2026-12-24): derive md_file from md_path_for/out_dir, mirroring the B1 fix.
- [ ] B3 (3/10). `extract_pdf_meta` drops CreationDate/ModDate — `metadata.py` (~line 32) keeps only Title/Author/Subject/Creator/Producer, so `parse_pdf_date` never matches and `front_matter_for`'s date fallback always stamps today. Decision (2026-12-24): keep all keys in extract_pdf_meta; filter at front_matter_for.
- [ ] B4 (2/10). `run_marker_single` ignores conda fallback path — `marker.py` (~line 122): `shutil.which("marker_single")` only; ignores `marker_single_path()` and `find_env_bin()`, returns None + misleading "not found" despite env being active. Decision (2026-12-24): use marker_single_path() everywhere (run_marker_single + CLI entry).
- [ ] B5 (2/10). `process_batch` drops PDFs — `marker.py` (~line 274): `per_worker = len(files) // workers`; chunks taken as `[i*per_worker:(i+1)*per_worker]` for `range(workers)` — with 5 PDFs / 3 workers → only 3 files processed, rest silently skipped. Decision (2026-12-24): math.ceil per_worker + bounds-check per chunk.
- [ ] B6 (3/10). GUI sets status `done` before EPUB build completes — `pdfs-to-epub-gui.py` (~line 355): `set_status(…, "done")` right after `_make_epub()` launches the background job, before `_wait_for_epub_jobs()`. A failed EPUB build is persisted as done and skipped on the next run. Move done-status into/after `_wait_for_epub_jobs()`. Decision (2026-12-24): set done after `_wait_for_epub_jobs()` returns (rc-aware).
- [ ] B7 (4/10). GUI cancel waits for all EPUB jobs — `pdfs-to-epub-gui.py` (~line 359): `run()` calls `_wait_for_epub_jobs()` unconditionally; each job waits up to 3h. Cancel sets `_cancel` and exits the loop quickly but `finished.emit` is delayed and QThread stays alive — Cancel feels broken. Skip/short-circuit the wait when `_cancel` is set. Decision (2026-12-24): kill outstanding EPUB jobs on cancel (also short-circuit the wait).

## C. Medium

- [ ] B8 (3/10). Auto parallel/batch defaults are nonsense — `pipeline.py` (~line 73): `parallel = max(1, min(cores, vram_mb // 2))` and `detector_batch_size = vram_mb // 32` — vram_mb in MB yields absurd values (24 GB → 12288 / 768). `hardware.auto_parallel()` / `auto_batch_size()` exist and are ignored; `cli.py` main() defaults (4 / 64) also override them. Decision (2026-12-24): route auto-defaults through hardware.auto_parallel()/auto_batch_size(); cli.py main defaults to 0=auto.
- [ ] B9 (3/10). `inject_metadata` hardcodes `date.today()` — `metadata.py` (~line 119): front-matter date comes from `front_matter_for` in one path but `inject_metadata` writes `date.today()`, ignoring CreationDate; also writes a `meta.json` sidecar even when front matter already exists. Decision (2026-12-24): refactor inject_metadata into a single front_matter_for call (one date path, no duplicate fields).
- [ ] B10 (2/10). EpubStage epub_file layout inconsistent — `pipeline.py` (~line 234): `_make_ctx` uses `pdf_path.parent/base/base.epub`; `epub_path_for` (~line 499) uses `<out>/<rel>/<base>/<base>.epub` for explicit output. Two different EPUB outputs for the same PDF depending on call path. Decision (2026-12-24): derive epub_file in _make_ctx from epub_path_for (mirror B1/B2).
- [ ] B11 (2/10). Conda subprocess probes have no timeout — `conda.py` (~line 79 + ~37/~56): `subprocess.check_output(["bash","-c",…])` and `conda info --base` run without timeout; a hung/prompting conda blocks startup indefinitely. Add timeout (30–60s) and treat expiry as "conda not found". Decision (2026-12-24): timeout=30-60 on every bash/conda check_output; expiry → 'conda not found'.
- [ ] B12 (2/10). Unguarded `int()` on env vars — `cli.py` (~lines 350/354): `int(env_parallel)` / `int(env_batch)` on `SURYA_INFERENCE_PARALLEL` / `DETECTOR_BATCH_SIZE` raise `ValueError` on garbage → crash before any output. Wrap in try/except; warn and fall back to None/default. Decision (2026-12-24): try/except int() with warn-and-default fallback.
- [ ] B13 (2/10). GUI log file recomputed per line — `pdfs-to-epub-gui.py` (~line 1228): `_log_file_path` is only set in `_start_conversion`; before that every `_write_log_file` re-runs `_compute_log_file_path()` including a fresh timestamp, so each log line can go to a different `mylog-<ts>.log` / `pdfs-to-epub-<ts>.log`. Cache the path once. Decision (2026-12-24): cache log path in __init__/_log, reuse everywhere.
- [ ] B14 (4/10). Marker subprocess kill leaves orphan/reader thread — `marker.py` (~line 176): `proc.wait(timeout=3600)` kills the process but the daemon reader thread can still block on `proc.stdout`, and no process-group/kill-tree is used — Surya engine children may survive. Decision (2026-12-24): kill process group + drain stdout before wait after kill.
- [ ] B15 (1/10). GUI cancelled OCR cannot be interrupted — `pdfs-to-epub-gui.py` (~line 319): `run_single_pdf` blocks for the whole file; cancel/pause only takes effect between files. Pass a cancel-aware progress_cb / check into the pipeline. Decision (2026-12-24): document gap; cancel takes effect between files only.

## D. Low

- [ ] B16 (1/10). Wrong "processing" count log — `pipeline.py` (~line 105): logs `len(pdf_files)/len(pdf_files)-skipped`; numerator should be the unconverted count. Decision (2026-12-24): use unconverted count in the log numerator.
- [ ] B17 (1/10). `--verify-restore` ignores `--settings` — `cli.py` (~line 295): `load_settings()` called without `settings_file=args.settings`, so the mid-run refusal check reads the default file. Pass `args.settings`. Decision (2026-12-24): pass args.settings into load_settings() in --verify-restore branch.
- [ ] B18 (4/10). Duplicate stderr lines on pandoc retry — `epub.py` (~line 160): each failed attempt appends the same stderr to `messages`; 3 attempts → 3x duplicated. Empty output also yields a single empty-line message. Decision (2026-12-25): classify retryable vs deterministic; retry only transient; dedupe stderr; skip empties.
- [ ] B19 (3/10). Cancelled runs skip intermediary-Markdown cleanup — `pdfs-to-epub-gui.py` (~line 1164): cancelled branch returns before `_apply_keep_markdown()`, leaving markdown folders on disk when keep_markdown=False. Decision (2026-12-24): track created-markdowns list through cancel; delete those only.
- [ ] B20 (3/10). GUI flat-mode EPUB path diverges from CLI — `pdfs-to-epub-gui.py` (~line 373): flat mode passes `pdf.parent` as source_dir, so EPUB lands at `<out>/<stem>/<stem>.epub`, while the CLI rule gives `<out>/<rel_parent>/<stem>/<stem>.epub`. Skews the output tree. Decision (2026-12-24): mirror CLI layout in flat mode too — output_dir/<rel>/<stem>/<stem>.epub.
- [ ] B21 (2/10). ETA uses stale overall progress — `pdfs-to-epub-gui.py` (~line 1090): `_on_file_done` passes `overall_bar.value()` (stale; bar updates in `overall_progress` after file_done). Carry done-count through the signal. Decision (2026-12-24): carry done-count through file_done signal; compute ETA from it.
- [ ] B22 (3/10). `.bat` launcher uses cwd-relative path + generic `python` — `launch-gui.bat` (~line 9): `python pdfs-to-epub-gui.py` only works when cwd is the script dir; `python` may not be on PATH. Use `%~dp0` and resolve the env's python. Decision (2026-12-24): %~dp0 prefix + resolve env python (py launcher or markerpdf env).

## E. Not bugs (by design / out of scope)

## F. Documentation inconsistencies (docs vs code)
