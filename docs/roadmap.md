# ROADMAP — possible future improvements

Last reviewed: 2027-01-01 — triage pass ran the Decide step for all 22 open items (102–123), one interactive prompt per item: every item took its recommended option — 20 implement (112 as a 75→85 coverage-floor ratchet, 122 as document-the-procedure + an opt-in --fresh/--no-resume flag) and 2 evaluate-first spikes (119 hardware-derived jobs default, 120 content-addressed OCR cache); decisions recorded on each entry, no items closed, moved, or rejected. Capped convention (2026-12-31 trim, AGENTS.md §Roadmap discipline): this line carries only the latest round — replace it, never append; earlier rounds' detail lives in CHANGELOG.md.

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

Implementation order (updated 2027-01-01 — easiest → hardest by difficulty tag; completed items are removed from the sequence): **open items (9): 128 (6/10); 133 (3/10); 135 (5/10); 136 (4/10); 138 (2/10); 139 (2/10); 140 (3/10); 142 (2/10); 144 (3/10)**. Items 128/133 (added 2027-01-01 from fleet-operations recommendations — each carries its drafted Decision line): 128 takes a design pass first (mine both copy-back scripts for the resolver variation); 133 is additive, low-risk, no prerequisite — no conversion-output change. Item 135 (added 2027-01-01 from a user request — handwritten-markdown mode for `--fix-markdown`) is additive, low-risk, no prerequisite — a dev-session item, not in the fleet agent's set. Items 136–140 (added 2027-01-01 from dev-session observations during the 118/119/120 work — each carries its drafted Decision line): 136 restores the GUI EPUB/OCR overlap lost by 118; 138 a throughput-based overall ETA; 139 a repair-mode spinbox clarity fix; 140 documents the `jobs`×`parallel` interaction + a soft warning. All additive, low-risk; 135/136/138/139/140 remain dev-session items, not in the fleet agent's set. Item 142 (added 2027-01-01 from session learnings — CI pip caching for the manual setup-contract run) is additive, low-risk, no prerequisite — low priority; fold into the next setup-contract surface touch. Item 144 (added 2027-01-01 from session learnings — carries its drafted Decision line): a single-owner page-count lookup for the GUI annotation (the roadmap-127 lesson — one shape change should touch one surface). Additive, low-risk, no prerequisite. Fit tags (from the fleet-operations analysis) record who should drive each item: [agent-led] = a running agent is the ideal driver and validator; [live-validate] = moderate fit; [human-product] = product/public-interface decision. The fleet agent's assigned set is complete — every [agent-led] + [live-validate] item landed (124/125/126/127/129/130/131/132 + REASSIGNED 137/141; decision 2027-01-01); the remaining open items follow their fit tags. Within each tag the ordering is by impact, not a hard sequence — the one-item-at-a-time rule governs actual work. Shared-file constraints (do not work concurrently): 104/108/110/118 all touch `gui/worker.py` or the repair runner signatures (110 landed; 103 landed — it touched `repair.py` + `cli.py` + `gui_bridge.py` + `gui/repair_dialog.py` + `gui/worker.py`; 104 landed (it touched `repair.py` + `gui/worker.py` + `gui/app.py`; 108 landed (it touched the same surfaces plus `gui/app.py`); 118 landed (it touched the same surfaces); 106/107 touched `gui/app.py`, landed); 119 landed (evaluated — keep the serial default; docs-only — no code change, `cli.py` untouched; the A/B showed the GPU is the bottleneck and a VRAM-mirroring default is too aggressive); 112/115 landed (`pyproject.toml` + `.github/workflows/ci.yml` + testing.md); 121 landed (json_utils + progress + surya_worker + epub + repair; 117 annotated them first); 113/116 landed; 120 landed (evaluated — no action; no code change — the resume file + checkpoints already cover the routine cases); 123 landed (`progress.py` + `paths.py` + `pipeline.py` + `run_state.py` + `gui/worker.py`; 117 annotated them first); 114 touched `settings.py` + `cli.py` (landed). The corpus-scale repair pass remains the fleet acceptance event for the repair wave (a fleet operation, not a roadmap item; 103 landed, so it exercises the undo mode). Decide step executed 2027-01-01 for all 22 items — each entry's Decision line carries the recorded approach; user decision pass 2027-01-01 (one item per prompt) re-confirmed all 8 non-fleet items (128/133/134/135/136/138/139/140) — recorded decisions stand unchanged; next work is implementation across the remaining open items per the sequence above; 119 landed. The next periodic triage pass per §Triage pass runs after releases or on request. Last landed: 143 (suite-runtime budget guard).

Done history: CHANGELOG.md is the canonical done record — every landed item and bug carries its full entry there. This note keeps only a one-line pointer, replaced (never appended to) by each landing commit. Last landed: 2027-01-01 — roadmap 143 (suite-runtime budget guard) — see CHANGELOG.md ## Unreleased.



- [ ] 128. (6/10) [human-product] Generalise copy-back into a codebase tool — returning EPUBs to the source library is two ad-hoc ~/ scripts (a share-band copy-back and a publisher-wave copy-back) duplicating the same flow: stage → resolve each book to its library entry → rename EPUB/md to the library PDF stem → merge done marks library-relative, idempotent re-run as race insurance. Decision (2027-01-01): implement — design pass first (mine both ad-hoc scripts for the real resolver variation: path-overlay vs matcher --json) so the pluggable resolver interface captures it; then promote to a shared module + a `pdfs-to-epub copy-back` CLI (--library/--output, pluggable resolver); port both ~/ scripts onto it; keep the idempotent merge + skip-when-library-already-holds-an-EPUB semantics and report merged/skipped/unresolved counts.




- [ ] 133. (3/10) [human-product] Allow an explicit mount/NAS output override — pipeline.py _is_system refuses any output under /mnt, forcing a bind-mount workaround on the CUDA box (a $HOME share directory bind-mounted under /mnt). Decision (2027-01-01): implement — add an explicit opt-in (CLI flag --allow-mount-output or a settings key) that accepts a named /mnt/NAS output when the user names it; default _is_system refusal unchanged; validate the path stays inside the named mount.

- [ ] 135. (5/10) Handwritten-markdown mode for `--fix-markdown` — the repair engine's B46 emphasis escape treats every unescaped `*`/`_` run as an OCR stray and escapes it (`**` → `\*\*`); the legacy-emphasis gate keeps real emphasis raw only when a body carries ≥ 3 balanced `*word*`/`**word**` pairs and no `<b|i>**…**` index entries, so hand-written markdown (verified 2027-01-01 on a CMS user site's markdown files) with fewer matching pairs loses its `**bold**` to escapes — deliberate for the OCR corpus (a feature, not a bug at this time; the README/user-guide now say so), but there is no opt-out for hand-written trees. Decision (2027-01-01): add a long-form-only `--plain-markdown` flag (NO_SHORT — the single-character space is exhausted) that skips the emphasis-escape pass for hand-written trees (asterisks and underscore runs stay raw); the OCR default path is unchanged, the GUI repair dialog rides the default (no surface change); gui_bridge mirror parser + test_cli_help.py NO_SHORT + docs-sync for the flag table + behaviour pins (escape skipped under the flag; gate unchanged without it). Dev-session item (user request) — not in the fleet agent's set.

- [ ] 136. (4/10) [live-validate] GUI two-phase overlap (restore EPUB/OCR overlap) — roadmap 118 made the GUI strictly two-phase (EPUB jobs launch at the drain after ALL OCR); the pre-118 serial GUI overlapped one book's EPUB build under the next book's OCR — that overlap is gone. A bounded producer/consumer hand-off (the EPUB worker starts as soon as a book's md is final, gated by a small semaphore) restores the overlap without touching the dispatch-order-preserving drain semantics. Decision (2027-01-01): implement — producer/consumer hand-off between the OCR drain and the EPUB worker (bounded, dispatch-order-preserving drain kept); jobs=1 behaviour unchanged.


- [ ] 138. (2/10) [live-validate] Throughput-based overall ETA under jobs>1 — the GUI overall bar rides a completed counter (roadmap 118); per-file ETAs are per-file wall times. Under cross-PDF parallelism books finish in bursts, so the aggregate ETA over-estimates tail time. A throughput-based overall ETA (completed / elapsed → remaining) tracks the parallel reality; the jobs=1 behaviour stays identical. Decision (2027-01-01): implement — overall ETA from throughput (completed/elapsed); per-file ETA unchanged; jobs=1 identical.

- [ ] 139. (2/10) [human-product] GUI jobs spinbox inert in repair mode — the settings-panel "Parallel books" (`jobs`) key governs conversion only; repair mode keeps its own jobs knob (gui/repair_dialog.py) and markdown repair stays serial under any value. The main-panel spinbox is visible but inert during a repair run. Decision (2027-01-01): implement — disable the jobs spinbox during repair mode + a tooltip naming the repair-mode knob.

- [ ] 140. (3/10) [live-validate] `jobs` × `parallel` oversubscription guidance/guard — after roadmap 118 the GUI exposes TWO concurrency knobs: `parallel` (intra-book OCR workers, auto-derived) and `jobs` (cross-PDF books). Their PRODUCT is the real GPU pressure (jobs × parallel concurrent OCR streams), undocumented and unguarded; the roadmap-119 A/B showed the GPU is the bottleneck at jobs=4 alone (durations stretched; one book failed). Decision (2027-01-01): implement — document the interaction (design.md §Overview + settings.md rows) + a soft warning when jobs×parallel exceeds the VRAM-tier budget (surfaced, not clamped — no hard cap).


- [ ] 142. (2/10) [any] CI pip caching for the manual setup-contract run — `setup-contract` is manual-only since 2027-01-01 (`.github/workflows/setup-contract.yml`, `workflow_dispatch`); each manual run rebuilds a fresh venv and installs every dependency from PyPI (~35–45 min). An `actions/cache` step on the venv/pip install would shorten manual runs; low priority because manual runs are now rare (the automatic CI runs no longer include the job). Decision (2027-01-01): implement — low priority; fold into the next setup-contract surface touch.
- [ ] 144. (3/10) [any] Single-owner page-count lookup for the GUI annotation — the roadmap-127 lesson: `gui/app.py::_annotate_page_counts` re-implements the cache lookup (exact key + posix-suffix `endswith`) and reads the raw `.progress.json` instead of the progress module's owner, so 127's shape change ({pages, size, mtime}) needed a separate GUI-side fix (`page_count_value`) — one shape change touched two surfaces. Expose `progress.page_count_for_path(output_dir, path)` as the single lookup owner (the `map_get` rel/abs-key convention + `page_count_value` extraction) and have the annotation consume it. Decision (2027-01-01): implement — the new owner function + GUI rewire; the widget tests already pin the annotation behaviour (both cache shapes + malformed unannotated), so they are the regression pin.


