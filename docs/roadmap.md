# ROADMAP — possible future improvements

Last reviewed: 2026-12-28 — v3.4.0 released; post-release review added items 28–39 (process/infrastructure, fleet, and feature ideas from the test audit, fleet verification, and the tool-comparison research) plus the translation Section-A decision; items 22 and 27 remain open. Same day post-v3.5.0: item 38 sharpened (daemon-vs-drain decision point, arrival semantics, quarantine reuse, security boundary); its GUI companion split out as item 40; MCP server recorded in Section A (no action by design); item 38 remote-delivery decision recorded (rclone sync, optional system tool; HTTP web service rejected-for-now); items 34/35/38 amended with active-project candidates that pass the genuine-improvement filter (watchdog for 38's detection, Docling for 35, pymupdf4llm/MinerU for 34 with license gates) — uv dev workflow evaluated and NOT recorded (convenience-only, churns docs-sync-pinned install surfaces). Full triage completed 2026-12-28: every open item (22, 27–40) carries a recorded Decision line — the file is actionable; cycles may start at Implement except 35/36 (Evaluate-first) and 40 (after 38's drain mode). Same day post-v3.6.0: item 41 added (post-conversion completion hook) with its Decision line — per-file `--on-complete` + full settings surface — and landed the same day; implementation-order note updated. Same day: item 42 added (GUI dry-run surface) with its Decision line — transient checkbox next to Convert; the worker mirrors its resume branches as plan lines, touches nothing; implementation-order note updated — landed the same day.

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

Section B carries an implementation-order note: difficulty order (easiest → hardest by tag), with recorded sequencing constraints respected wherever a Decision line requires it (constraints override pure tag order). Update the note whenever a triage changes a decision, a constraint is added, or an item completes (remove the finished item from the sequence). The note is a planning aid, not a commitment — the one-item-at-a-time rule above still governs actual work.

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
| Severity sections | Yes (A–E) | No — ordered by impact |
| When to file | A reproducible defect exists | An improvement is desired but nothing is broken |

A roadmap item that fixes an existing bug cross-references the B-number and never re-lists the defect.

---

## A. Out of scope (by design)

Permanent design decisions — kept for context, not work items.

- Non-PDF inputs (e.g. DOCX, images) — the pipeline is PDF-only. Decision (2026-12-25): no action (by design).
- Non-EPUB3 output formats — EPUB3 is the only deliverable. Decision (2026-12-25): no action (by design).
- Real-time / streaming OCR — surya emits a single pass; batch-first is the design. Decision (2026-12-26): no action (by design).
- Windows — pipeline is POSIX-only; `platform.py` raises `UnsupportedPlatformError` deliberately. The shared platform abstraction already exists (`platform.py` for Python dispatch, `scripts/lib/env.sh` for bash; home-dir paths are portable via `Path.home()`/`expanduser()`), so no new shared class is needed. The one concrete OS-specific path gap to address when Windows/BSD support is revisited: the **config dir** — `settings.py` hardcodes `~/.config` (XDG); Windows wants `%APPDATA%` (and FreeBSD/OpenBSD conventions differ). Decision (2026-12-26): no action (by design), revisit only with a real need.
- DRM / protected PDFs — not supported, no plan. Decision (2026-12-26): no action (by design).
- Memoized hardware probes — `detect_vram_mb()`/`detect_cpu_cores()`/`detect_ram_mb()` are already `@cache`'d; nothing left to memoize. Decision (2026-12-28): no action (by design) — former roadmap item 16, closed as moot.
- OCR language handling — the surya backend has no language flag (Surya 2.5 auto-detects 90+ languages); `lang` feeds the EPUB front matter only. Verified end-to-end on the English EcoFlow STREAM sample (2026-12-28): correct English throughout, no gap. Decision (2026-12-28): no action (by design) — former roadmap item 19; add a per-PDF language override only if a future backend accepts a language flag.
- Translation — a separate workload (model choice, API keys/quota, output policy) delegated to dedicated tools; pdf-craft v2.0.0 is the reference implementation (translates during conversion, bilingual EPUBs, writes translations back onto pages). Decision (2026-12-28): no action (by design) — formalizes the README §Comparison stance ("The ❌ is intentional").
- MCP server — exposing the tool to AI clients over the Model Context Protocol was evaluated 2026-12-28 and rejected for now: coding agents drive the CLI via shell (no MCP needed — the v3.5.0 session itself was fully shell-driven), item 38 (inbox watcher) already covers hands-free automation, and the global `--json` run summary + structured sidecars (benchlog.jsonl, quality.json, .progress.json) already provide the machine-readable surface a future MCP wrapper would re-expose. Revisit only with a concrete chat-client user need (e.g. Claude Desktop "convert my PDFs"); an evaluation spike would then follow the item-36 (MLX) pattern, outcome may be "no action". Decision (2026-12-28): no action (by design).
- Project license — MIT (LICENSE file; pyproject `license = "MIT"`). The maintainer's other projects are GPLv3, so the switch question was raised and answered 2026-12-28: no technical pressure either way — every linked dependency is permissive (PyYAML/pypdfium2/watchdog MIT, PySide6 LGPLv3 dynamic linking), and the GPL tools (pandoc GPL-2+, Calibre GPL-3) are invoked as subprocesses only (mere aggregation, not linking); the maintainer is the sole copyright holder, so any future relicense is unilateral and applies from the next release forward (published PyPI versions keep their published licenses). Decision (2026-12-28): keep MIT (no action by design) — maximum permissiveness, the PyPI norm, already documented; a GPLv3-or-later switch stays a clean one-commit option if the preference ever changes.
- settings.yml opt-in loading on the CLI — the CLI auto-loads `~/.config/pdfs-to-epub/settings.yml` when present (the shared GUI↔CLI settings contract). Opt-in-by-default was raised 2026-12-28 (would make "proper defaults" the CLI norm) and rejected: hardware-derived keys are stripped on save so they track the machine and cannot go stale; what remains in the file is user intent (keep_markdown, lang, output_dir, running hours, backend); stale explicit pins get the report-only nudge (`cli._stale_parallel_warning`). Opt-in would break the GUI↔CLI contract (a GUI-configured run behaving differently from the shell) and add cron/inbox friction. Decision (2026-12-28): no action (by design) — status quo, rely on auto + the nudge.
- Per-run power/energy display (CLI summary + GUI; live wattmeter variant) — item 43's sampler measures CPU+GPU package power on `--benchmark` runs; extending it to every run's summary is possible (the plumbing exists — the CLI and GUI worker already start/stop the sampler on benchmark runs, so it is a small change), and the flashier live-wattmeter GUI variant is possible too. Not doing it: it would only really pay off on long runs (dozens of 100+ page books), where the benchmark row + `--bench-report` + the benchmarking.md §13 cost note already answer the energy/cost question; on typical runs (fast-path datasheets, seconds) the window mean is dominated by startup, and a live display adds false precision — package rails undercount ~10–20% (fans/disks/VRM unmeasured), macOS excludes the ANE, and the macOS backend needs the scoped sudoers entry (rows record "unavailable" without it). Decision (2026-12-29): no action (by design) — keep energy on the benchmark path; revisit only if long-run (dozens-of-books) usage becomes common, in which case the restrained form (post-run energy line on every run, no live display) is the recommended first step.

## B. Improvements

Implementation order (defined at the 2026-12-28 triage — easiest → hardest by difficulty tag, recorded sequencing constraints respected; completed items are removed from the sequence): **no open items. Landed history: 43 landed 2026-12-28 (energy/power tracking on benchmark runs — platform-dispatched CPU+GPU package-power sampler `pdfs_to_epub/power.py` (Linux: RAPL energy-counter deltas + nvidia-smi/AMD-hwmon reads, no sudo; macOS: per-second `sudo -n powermetrics` calls that never prompt, scoped sudoers entry in docs/setup-macos.md, rows record `source: "unavailable"` without it); `--benchmark` rows gain a `power` section (cpu_w/gpu_w/total_w/seconds/energy_wh/pages_per_kwh — window sleeps subtracted via `add_inactive`) on CLI + GUI; `--bench-report` + run summary energy lines; realistic-workload methodology + Economy 7 cost note in benchmarking.md §13; 20 new tests in tests/test_power.py et al.); 42 landed 2026-12-28 (GUI dry-run surface — transient "Dry run" checkbox next to Convert; the worker mirrors its own resume branches as plan lines, converts nothing, skips the benchmark row — CLI parity; 5 new tests); 41 landed 2026-12-28 (post-conversion completion hook — opt-in `--on-complete` user script fires after each EPUB build completes, receiving EPUB/Markdown/source paths as argv-list arguments; warn-only, 300 s timeout; settings.yml + CLI + GUI surface; shared runner `epub_jobs.run_completion_hook`; 13 new tests); 35 landed 2026-12-28 (layout-aware mode for scans — the evaluation's finding drove the design: surya's own block labels + heading levels are the primary structure source behind opt-in `--layout` (boilerplate stripped, heading levels kept, lists rendered, zero new dependencies); the optional Docling refinement layer behind the `layout` extra adds footnote/code/formula roles via bbox region matching with cached predictions; acceptance measured on the ryzen corpus — exact PageHeader/PageFooter strip, all 215 heading levels kept on A-9050, no text loss; 20 new tests in tests/test_layout.py); 34 landed 2026-12-28 (structure-aware born-digital extraction — pypdfium2 span baseline (headings/lists/boilerplate/paragraphs/best-effort tables) + optional pymupdf4llm enhancement behind the `structure` extra; acceptance measured on the ryzen corpus — 92–100% retention, ship: yes; 14 new tests in tests/test_structure.py); 33 landed 2026-12-28 (unified version reporting); 28 landed 2026-12-28 (CI multi-Python matrix — 3.10/3.12/3.15 legs, dependency compatibility checked); 31 landed 2026-12-28 (coverage floor 60 → 75, measured on the matrix legs); 29 landed 2026-12-28 (setup-contract CI job — fresh venv + documented install + pytest); 30 landed 2026-12-28 (`scripts/verify-fleet.sh` — remote-machine sweep codified with the session's papercuts baked in); 32 landed 2026-12-28 (macOS GPU/VRAM probe — system_profiler chip name + unified memory as VRAM approximation, tiers size the GPU on Apple Silicon); 39 landed 2026-12-28 (GUI pre-run ETA — benchlog history when available, hardware-tier heuristic otherwise, best-effort); 22 landed 2026-12-28 as exploration-only — findings (measured on ryzen 2026-12-28; full record in the CHANGELOG entry): feasible, scoped build recommended at a 5–6/10 re-estimate — GUI + CLI bundle (PySide6 + Python + core deps), OCR stack host-resolved (reference env has no torch; surya is a 724 KB wrapper; the 13 GB model cache is runtime-downloaded either way; host GPU passthrough follows the Dockerfile precedent), linuxdeploy + linuxdeployqt on an Ubuntu 22.04 baseline with a static appimagetool runtime (appimage-builder coasting — v1.1.0 2026-07, maintainer search open), ≤ 500 MB budget (PySide6 dominates at 673 MB uncompressed), read-only mounts largely pre-solved (settings $HOME-anchored, launchers SCRIPT_DIR-relative; remaining work: $APPDIR write-free verification + AppImage-aware env guidance); the build-it decision stays with the maintainer — if not built, this record closes the item; 38 landed 2026-12-28 (inbox watcher — drain-first `--inbox` mode, quarantine + re-drop policy, watchdog adoption); 40 landed 2026-12-28 (inbox watcher GUI companion — drain-aligned scope per its Decision: folder picker, one-shot scan/queue status, quarantine/retry failure actions, full reuse of the item-38 policies and the existing conversion path; the daemon on/off toggle stays deferred with item 38(a)); 36 landed 2026-12-28 as evaluation-first with outcome **no action** (MLX backend measured on both fleet Macs — parity on the 32 GB Mac, 1.64× on the 16 GB Mac; setup.sh unchanged; result + opt-in recipe in docs/surya.md §7); 27 landed 2026-12-28 (CLI conversion-loop orchestrator — RunState/run_conversion extracted from the cli.main() loop, behaviour-preserving, injected callables make the loop hermetically testable; 8 new tests in tests/test_run_state.py); 37 landed 2026-12-28 (cross-engine consensus gate — opt-in `--consensus`: Tesseract re-transcribes low-confidence/degenerate pages, disagreements flagged in quality.json; new pdfs_to_epub/consensus.py; 16 new tests in tests/test_consensus.py). No open sequencing constraints remain (40-after-38 satisfied and both landed). The CI block (28/29/31) is complete. A future triage pass adds new items (and deletes this empty section per the format spec) or closes the file.


