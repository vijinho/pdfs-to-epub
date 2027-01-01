# ROADMAP — possible future improvements

Last reviewed: 2027-01-01 — backlog reopened in three passes: 102–104 (pattern-review apply surface, repair undo, repair cancel seam), 105–108 (GUI: log export/copy, queue persistence, inbox auto-refresh, repair per-file progress), and 109–110 (GUI settings-panel parity: calibre/strict_epub controls; early calibre-target validation); all added at the user's request, approach decisions pending at Implement. Capped convention (2026-12-31 trim, AGENTS.md §Roadmap discipline): this line carries only the latest round — replace it, never append; earlier rounds' detail lives in CHANGELOG.md.

Work items with no confirmed defect — improvements and optimizations, ordered roughly by impact. None are committed or promised; suggestions to evaluate.

## Entry Format

- `- [ ] N. (R/10) <title> — <detail / motivation>.`
- R = difficulty 1 (easy) .. 10 (hard), estimated at add time — never re-estimate mid-flight.
- N is a global sequential number (1, 2, 3, …) shared across all sections.

## Lifecycle

- **Open:** `- [ ]`
- **Done:** tick the box (`- [x]`) and remove the item in the same commit — removal = shipped. Closed items live in `CHANGELOG.md` (`feat: ...` or `perf: ...` entries).
- **Rejected / out of scope:** move to section A with a Decision line. Do not delete.
- **Escalated to a bug:** if working on a roadmap item uncovers a confirmed defect, file it in `BUGS.md` with a B-number and cross-reference it here. The roadmap item stays open (or is closed if the fix was the whole point).

## Workflow

### Scope & Ground Rules
- **One item at a time.** Do not start work on a second roadmap item until the current one is fully implemented, tested, and merged.
- **No scope creep.** A roadmap item covers exactly what its title and detail describe. If the work expands, split it into a new item.
- **No bug-fixing in disguise.** If the "improvement" is actually a confirmed defect, file it in `BUGS.md` instead.

### Implementation order

Section B carries an implementation-order note: difficulty order (easiest → hardest by tag), with recorded sequencing constraints respected wherever a Decision line requires it (constraints override pure tag order). Update the note whenever a triage changes a decision, a constraint is added, or an item completes (remove the finished item from the sequence). The note is a planning aid, not a commitment — the one-item-at-a-time rule above still governs actual work. The note carries live constraints only — no landed-item history: the done record is `CHANGELOG.md` (the one-line "Last landed" pointer is replaced, never appended to, by each landing commit; 2026-12-31 anti-bloat trim).

### Triage pass

A portfolio-level review of every open Section-B item in one session — distinct from the per-item Decide step (which fires when a single item's cycle begins). Trigger: after a release, or on maintainer request. Procedure:

1. **One item per prompt, in file order.** For each open item: a brief assessment verified against the code/fleet (never against other docs), then ranked options presented interactively (a popup where the harness provides one) and the maintainer's choice awaited. Option vocabulary, ranked when applicable: keep open + record approach now (cycle may start at Implement) · keep open + defer decision · narrow scope · merge into / split from another item · defer priority · reject → Section A · remove.
2. **Record on the item.** The chosen outcome lands as a `Decision (YYYY-MM-DD): ...` line on the entry itself. A material scope change updates the difficulty tag with a reason; otherwise tags never change mid-flight. Cross-item constraints (sequencing, shared-file conflicts) are recorded on the affected items and respected by the implementation-order note.
3. **Update the implementation-order note** in the same pass (see §Implementation order).
4. **End state — an actionable file.** Every open item carries a decision line; the Last-reviewed line and CHANGELOG record the pass; future cycles start at Implement (or Evaluate for evaluation-first items) unless a decision says otherwise. Triage commits are docs-only — no code changes.

### Per-Item Cycle
Work through each item in this exact order:

1. **Understand** — Read the item. Confirm the motivation is still valid and the approach is feasible. If blocked, stop and ask the user.
2. **Decide** — Propose ranked options to the user, ask for a choice, record the decision in the entry (append `Decision (YYYY-MM-DD): <chosen approach>.`).
3. **Implement** — Create the working branch `roadmap/<N>-<slug>` off `main` and make the change there. Keep it focused; do not refactor unrelated code in the same edit.
4. **Check for new issues** — Review the changed code for side effects, regressions, or newly introduced bugs. If you find one, file it in `BUGS.md` (do not fix it here unless it's a direct regression of this item's change).
5. **Test** — Run the relevant test suite on the branch. Confirm the improvement works and no existing tests fail.
6. **Land** — Only after steps 1–5 are complete: squash-merge the branch into `main` with a conventional commit message (e.g., `feat(docker): add docker-compose.yml for one-command setup`), then delete the branch. The CHANGELOG entry, docs updates, and ticking/removing the roadmap item happen on the branch and land inside the squash commit. Docs updates follow the canonical-home rule (AGENTS.md §Docs maintenance): update the doc that owns the changed fact; every other mention is a summary + link.

**Post-landing review pass.** After an item lands, spend one focused pass reviewing its new code for defects the implementation-time review missed, with the BUGS.md discipline (write the repro first, file it, then fix on a `fix/…` branch). The implementation-time checks (suite green + live acceptance) do not cover rare-input paths. Precedent: item 35's post-landing review found B36–B39 (four real defects in ~400 new lines — image-role misalignment, role resurrecting skipped blocks, cross-page footnote-name collision, unfiltered cache hit) that a green suite + green acceptance had not surfaced.

### User Interaction
- **Prompt early.** The moment you hit a decision point that requires user input (ambiguous scope, multiple valid approaches, missing context, permission to proceed), **stop and ask immediately** with a numbered list of concrete options.
- Do not guess, do not proceed silently, and do not batch multiple questions together. One decision point per prompt.

### Completion
A roadmap item is **done** when:
- The implementation is committed.
- All relevant tests pass.
- Any newly discovered bugs are filed in `BUGS.md`.

## Separation from `BUGS.md`

| | `BUGS.md` | `ROADMAP.md` (this file) |
|---|---|---|
| Contains | Confirmed defects | Improvements with no confirmed defect |
| Numbering | B1, B2, … (global) | 1, 2, 3, … (global) |
| Severity sections | Yes (A–D; E/F are non-severity sections) | No — ordered by impact |
| When to file | A reproducible defect exists | An improvement is desired but nothing is broken |

A roadmap item that fixes an existing bug cross-references the B-number and never re-lists the defect.

---

## A. Out of scope (by design)

Permanent design decisions — kept for context, not work items.

- Non-PDF inputs (e.g. DOCX, images) — the pipeline is PDF-only. Decision (2026-12-25): no action (by design).
- Non-EPUB3 output formats — [EPUB3](https://www.w3.org/publishing/epub3/) is the only deliverable. Decision (2026-12-25): no action (by design).
- Real-time / streaming OCR — [surya](https://github.com/datalab-to/surya) emits a single pass; batch-first is the design. Decision (2026-12-26): no action (by design).
- Windows — pipeline is POSIX-only; `platform.py` raises `UnsupportedPlatformError` deliberately. The shared platform abstraction already exists (`platform.py` for Python dispatch, `scripts/lib/env.sh` for bash; home-dir paths are portable via `Path.home()`/`expanduser()`), so no new shared class is needed. The one concrete OS-specific path gap to address when Windows/BSD support is revisited: the **config dir** — `settings.py` hardcodes `~/.config` (XDG); Windows wants `%APPDATA%` (and FreeBSD/OpenBSD conventions differ). Decision (2026-12-26): no action (by design), revisit only with a real need.
- DRM / protected PDFs — not supported, no plan. Decision (2026-12-26): no action (by design).
- Memoized hardware probes — `detect_vram_mb()`/`detect_cpu_cores()`/`detect_ram_mb()` are already `@cache`'d; nothing left to memoize. Decision (2026-12-28): no action (by design) — former roadmap item 16, closed as moot.
- OCR language handling — the surya backend has no language flag (Surya 2.5 auto-detects 90+ languages); `lang` feeds the EPUB front matter only. Verified end-to-end on the English EcoFlow STREAM sample (2026-12-28): correct English throughout, no gap. Decision (2026-12-28): no action (by design) — former roadmap item 19; add a per-PDF language override only if a future backend accepts a language flag.
- Translation — a separate workload (model choice, API keys/quota, output policy) delegated to dedicated tools; pdf-craft v2.0.0 is the reference implementation (translates during conversion, bilingual EPUBs, writes translations back onto pages). Decision (2026-12-28): no action (by design) — formalizes the README §Comparison stance ("The ❌ is intentional").
- MCP server — exposing the tool to AI clients over the Model Context Protocol was evaluated 2026-12-28 and rejected for now: coding agents drive the CLI via shell (no MCP needed — the v3.5.0 session itself was fully shell-driven), item 38 (inbox watcher) already covers hands-free automation, and the global `--json` run summary + structured sidecars (benchlog.jsonl, quality.json, .progress.json) already provide the machine-readable surface a future MCP wrapper would re-expose. Revisit only with a concrete chat-client user need (e.g. Claude Desktop "convert my PDFs"); an evaluation spike would then follow the item-36 (MLX) pattern, outcome may be "no action". Decision (2026-12-28): no action (by design).
- Project license — MIT (LICENSE file; pyproject `license = "MIT"`). The maintainer's other projects are GPLv3, so the switch question was raised and answered 2026-12-28: no technical pressure either way — every linked dependency is permissive (PyYAML/pypdfium2/watchdog MIT, [PySide6](https://www.riverbankcomputing.com/software/pyside/) LGPLv3 dynamic linking), and the GPL tools ([pandoc](https://pandoc.org) GPL-2+, [Calibre](https://calibre-ebook.com) GPL-3) are invoked as subprocesses only (mere aggregation, not linking); the maintainer is the sole copyright holder, so any future relicense is unilateral and applies from the next release forward (published PyPI versions keep their published licenses). Decision (2026-12-28): keep MIT (no action by design) — maximum permissiveness, the PyPI norm, already documented; a GPLv3-or-later switch stays a clean one-commit option if the preference ever changes.
- settings.yml opt-in loading on the CLI — the CLI auto-loads `~/.config/pdfs-to-epub/settings.yml` when present (the shared GUI↔CLI settings contract). Opt-in-by-default was raised 2026-12-28 (would make "proper defaults" the CLI norm) and rejected: hardware-derived keys are stripped on save so they track the machine and cannot go stale; what remains in the file is user intent (keep_markdown, lang, output_dir, running hours, backend); stale explicit pins get the report-only nudge (`cli._stale_parallel_warning`). Opt-in would break the GUI↔CLI contract (a GUI-configured run behaving differently from the shell) and add cron/inbox friction. Decision (2026-12-28): no action (by design) — status quo, rely on auto + the nudge.
- Per-run power/energy display (CLI summary + GUI; live wattmeter variant) — item 43's sampler measures CPU+GPU package power on `--benchmark` runs; extending it to every run's summary is possible (the plumbing exists — the CLI and GUI worker already start/stop the sampler on benchmark runs, so it is a small change), and the flashier live-wattmeter GUI variant is possible too. Not doing it: it would only really pay off on long runs (dozens of 100+ page books), where the benchmark row + `--bench-report` + the benchmarking.md §13 cost note already answer the energy/cost question; on typical runs (fast-path datasheets, seconds) the window mean is dominated by startup, and a live display adds false precision — package rails undercount ~10–20% (fans/disks/VRM unmeasured), macOS excludes the ANE, and the macOS backend needs the scoped sudoers entry (rows record "unavailable" without it). Decision (2026-12-29): no action (by design) — keep energy on the benchmark path; revisit only if long-run (dozens-of-books) usage becomes common, in which case the restrained form (post-run energy line on every run, no live display) is the recommended first step.

- Repair-vocabulary expansion for the repair modes — standing practice, not a work item: as corpus-verify / quality flags discover new artifact classes (OCR hyphenation across line breaks, interleaved page numbers, header/footer residue, soft-hyphen runs), add each as a new category + test in the shared pure engines (`compute_markdown_repairs` / `compute_xhtml_repairs`) — the B46/legacy-emphasis/RSC precedent; each addition ~1–2/10. Decision (2026-12-30): no action (by design) — former roadmap item 79; recorded as a standing practice, not a roadmap item.
- Machine-readable repair output (`--json`) — former roadmap item 76, closed as moot: both repair modes already emit the run summary as JSON through the shared `emit_json` seam — verified end-to-end 2026-12-30 (`--fix-markdown --json` / `--fix-epub --json` each print one machine-readable object with the per-file records; the human table is suppressed under `--json`), and the contract is pinned by `test_cli_fix_markdown_json` / `test_cli_fix_epub_json` since the original 71/72 commits (`git log -S` confirms the `emit=None if args.json else print` surface landed with them). The item's premise (the modes "print a human table only and ignore the global `--json` flag") was stale against the code. Decision (2026-12-30): closed as moot (user, interactive prompt) — no action; a `.repair.jsonl` sidecar stays a future idea only if fleet aggregation ever needs one.

## B. Improvements

Implementation order (updated 2027-01-01 — easiest → hardest by difficulty tag; completed items are removed from the sequence): **open items: 105 (2/10 — GUI log export/copy), 109 (2/10 — GUI settings-panel calibre/strict_epub controls), 110 (2/10 — early calibre-target validation), 102 (3/10 — pattern-review apply surface), 106 (3/10 — GUI queue persistence), 107 (3/10 — GUI inbox auto-refresh), 103 (4/10 — repair undo), 104 (4/10 — repair cancel seam), 108 (4/10 — GUI repair per-file progress)**. No recorded sequencing constraints among them — the GUI items touch different files (105 → `gui/app.py` log console, 109 → `gui/settings_panel.py`, 107 → the inbox pane), the repair items touch `repair.py`'s runner seams, and 102 touches `cli.py` + `pattern_review.py`. Two shared-file notes: 110 and 108 both touch `gui/worker.py` (110 adds the early calibre check to the worker path, 108 adds repair progress signals), and 104 and 108 both touch the repair runner signatures — do not work 104/108/110 concurrently. The corpus-scale repair pass remains the fleet acceptance event for the repair wave (a fleet operation, not a roadmap item; it also exercises the undo mode if 103 lands first). Next upkeep: a periodic triage pass per §Triage pass (after releases, or on request) to run the Decide step for 102–110.

Done history: CHANGELOG.md is the canonical done record — every landed item and bug carries its full entry there. This note keeps only a one-line pointer, replaced (never appended to) by each landing commit. Last landed: 2026-12-31 — roadmap 84 (GUI repair surface) — see CHANGELOG.md ## Unreleased.

- [ ] 102. (3/10) Pattern-review apply surface — `pattern_review.apply_accepted` (the consumer half of the light-editing loop: applies accepted patterns in place to the books the LM did not repair, with a spot-check re-read) is unit-tested (`tests/test_pattern_review.py`) but has no CLI surface: `--pattern-review` builds the queue and the workflow's `.pattern-decisions.jsonl` has no CLI consumer, so the apply half is dead code outside its module (verified 2027-01-01 — no cli.py/gui call sites). Add an apply flag mirroring `--pattern-review`'s root resolution, exit-code mapping, and `--json` surface, with the short-alias + gui_bridge mirror rules (AGENTS.md §Conventions). Decision (2027-01-01): added at the user's request — approach decision pending at Implement (the flagged function is the whole implementation; the work is surface + docs-sync + tests).

- [ ] 103. (4/10) Repair undo — restore backups — both repair modes write a per-file backup before repairing (verified 2027-01-01: `<stem>.<ext>` beside the file, default `bak`, `--backup[=EXT]` overrides the extension, `--no-backup` disables it, an existing backup wins so the true original is never overwritten, and only files with findings get a backup) — but no first-class way to undo a completed pass: the worse-than-before guard restores within a run only, and undoing a finished pass means manual file copies. Add a restore mode walking the tree and restoring backups. Options: (a) walk-restore — restore every file with a backup of the chosen extension (simple, no state; because backups exist only for repaired files and the true original wins, this undoes every repair exactly — the limitation is it cannot distinguish passes, so a per-pass partial undo is impossible); (b) sidecar — record repaired files in a per-run sidecar for precise per-pass undo (accurate, adds a state file beside the root, alongside `.reprocess.jsonl`). Decision (2027-01-01): added at the user's request — approach decision pending at Implement ((a) recommended as the first step: it needs no new state and its semantics match the backup-wins rule).

- [ ] 104. (4/10) Repair cancel seam — the repair runners are synchronous with no cancel seam (verified 2027-01-01: `run_fix_markdown`/`run_fix_epub` take no cancel parameter; the GUI's closeEvent confirms then waits/detaches — "the repair batch finishes in the background" — and the CLI can only interrupt via Ctrl-C). Long EPUB repair passes (epubcheck probes per file) are therefore uncancellable in-window, unlike a conversion (ConversionWorker's cancel between files). Add a cancel check between files — a threading.Event seam threaded through the runners, mirroring ConversionWorker's cancel — so repair gains conversion's interruptibility in both the CLI and the GUI repair surface. Decision (2027-01-01): added at the user's request — approach decision pending at Implement.

- [ ] 105. (2/10) GUI log export/copy — the log console is a read-only QTextEdit with no export or copy surface (verified 2027-01-01: `log_view` is append-only, no context menu, no save button). Long runs produce logs worth keeping — attaching a run log when reporting an issue, or debugging a fleet run — currently requires selecting-by-hand or re-running with output redirected. Add a "Save log…" action (and a right-click copy-all on the console) writing the console's contents to a chosen file. Decision (2027-01-01): added at the user's request — approach decision pending at Implement.

- [ ] 106. (3/10) GUI queue persistence — the file queue is in-memory only; QSettings persists window geometry/position but deliberately not the queue (verified 2027-01-01: `_ui_settings` saves geometry only, "UI state, deliberately NOT" persisted), and the user guide flags the consequence ("the queue is not saved anywhere, so an accidental clear cannot be undone"). A restart or a stray close loses the queued PDFs. Persist the queued paths across restarts (save on change/close, restore on launch with the existing dedup, and decide the restore-vs-fresh policy at Implement). Decision (2027-01-01): added at the user's request — approach decision pending at Implement.

- [ ] 107. (3/10) GUI inbox auto-refresh — the inbox watcher pane refreshes only on the manual Refresh button (verified 2027-01-01: no QTimer in gui/app.py; the pane is a GUI surface of the CLI's `--inbox` mode, drain-aligned). The CLI's inbox mode watches continuously; the GUI pane does not poll, so arrivals are only seen when the user clicks. Add an optional auto-refresh timer (poll on an interval while the pane is open, reusing the existing scan/stability logic) so the pane reflects arrivals without a manual click. Decision (2027-01-01): added at the user's request — approach decision pending at Implement.

- [ ] 108. (4/10) GUI repair per-file progress — the repair surface (item 84) streams the per-file table into the log but carries no per-file progress signals (verified 2027-01-01: RepairWorker has only `log`/`finished`, while ConversionWorker carries `file_started`/`file_done`/`file_progress`/`overall_progress`). During a repair pass the overall/per-file bars stay static and the user sees no progress until the batch ends — poor feedback on a long EPUB repair (epubcheck probes per file). Add per-file progress to RepairWorker: a progress callback threaded through the repair runners (they already stream per-file results through `emit`), surfaced as signals the app wires to the bars, mirroring ConversionWorker. Decision (2027-01-01): added at the user's request — approach decision pending at Implement.

- [ ] 109. (2/10) GUI settings-panel parity — expose `calibre` and `strict_epub` — the SettingsDialog form exposes running_hours, save_logs, keep_markdown, preserve_folders, and benchmark as checkboxes (verified 2027-01-01), but two user-visible DEFAULTS keys have no GUI control: `calibre` (push finished EPUBs into the Calibre library — roadmap 61) and `strict_epub` (fail the EPUB job when epubcheck reports errors). Both are reachable only by editing the YAML pane / settings.yml, breaking the form's parity with the rest of the schema. Add both as checkboxes following the existing checkbox pattern (round-trip invariant in the widget tests + docs-sync for the settings surfaces). Decision (2027-01-01): added at the user's request — approach decision pending at Implement.

- [ ] 110. (2/10) Early calibre-target validation — `calibre_available()` (probes the calibredb CLI on PATH and the library folder) exists in `pdfs_to_epub/calibre.py` but is never called by the CLI (verified 2027-01-01: 0 references in cli.py); the push is fire-and-forget at the end of the run (a failure logs a warning, never aborts — by design). So an unusable target (calibredb missing, library folder missing/invalid) is only discovered after a long conversion, when every push fails with a warning. Add a startup check when the `calibre` setting/flag is on: warn before any work starts (keep the fire-and-forget design — the warning does not abort the run), and cover the GUI worker's push path too. Decision (2027-01-01): added at the user's request — approach decision pending at Implement.
