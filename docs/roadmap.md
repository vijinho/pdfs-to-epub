# ROADMAP — possible future improvements

Last reviewed: 2026-12-31 — post-release bug triage complete (B91/B92/B93/B97/B98 re-validated by repro against current main, all confirmed, decided (a) + landed); roadmap items 100 + 101 decided (a) via interactive prompts + landed; no implementable open items remain (67 skipped, 77 deferred, 84 keep-open until the repair workflow settles on the corpus). Capped convention (2026-12-31 trim, AGENTS.md §Roadmap discipline): this line carries only the latest round — replace it, never append; earlier rounds' detail lives in CHANGELOG.md.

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

Implementation order (updated 2026-12-31 — easiest → hardest by difficulty tag; completed items are removed from the sequence): **open items: 77 (4/10 — deferred until a corpus-scale repair pass is planned), 84 (5/10 — keep open until the repair workflow settles on the corpus; the item-77 corpus-scale pass is the settling event), 67 (6/10 — skipped; revisit only if the compute/LLM split becomes permanent)**. No item is implementable today — all three carry a recorded Decision blocking the cycle. Open sequencing constraints: 84-after-77 only (item 84 waits on the item-77 settling event); every historical constraint is satisfied and its record lives in CHANGELOG.md, not here.

Done history: CHANGELOG.md is the canonical done record — every landed item and bug carries its full entry there. This note keeps only a one-line pointer, replaced (never appended to) by each landing commit. Last landed: 2026-12-31 — roadmap 101 (Agent Skills adaptation), roadmap 100 (chunk-boundary progress visibility), fleet-management guide, bugs B91/B92/B93/B97/B98 — see CHANGELOG.md ## Unreleased.

- [ ] 67. (6/10) Remote LM backend for lm_correction (OpenAI-compatible) — the correction backend is mlx_lm local-only (`mlx_generate`); the two-computer plan sidesteps this by running correction on the LLM host. An optional remote backend (env override, same generate seam, retries + fidelity gate unchanged) would let any compute host use any LLM host. Options: (a) implement when the compute/LLM split becomes permanent (Recommended — later step); (b) skip, local-only covers the current plan; (c) revisit after the two-computer plan lands. Priority: low. Decision (2026-12-30): (b) — skip for now; the two-computer plan runs correction locally on the LLM host, so a remote backend is not needed. Revisit only if that plan changes.

- [ ] 77. (4/10) Corpus-scale repair performance — repairs are serial per file and epubcheck spawns a JVM per EPUB (~1–3 s each): hours across a 5,000-book corpus. Options: batch epubcheck across files in one invocation (`run_epubcheck` is the shared owner — the CI epub-conformance job also uses it, so a surface change is deliberate), parallel probes under a jobs bound, and/or an explicit `--no-epubcheck` skip (the probe already degrades gracefully when absent — the skip avoids the wait, not the absence). Options: (a) defer until a corpus-scale repair pass is actually planned (Recommended — no corpus pass exists yet); (b) implement now (prepare before a 5,000-book pass); (c) skip — serial repairs are acceptable. Decision (2026-12-30): (a) — defer until a corpus-scale repair pass is actually planned (user, interactive prompt); no corpus pass exists yet.

- [ ] 84. (5/10) GUI repair surface — the repair wave (items 71–80: `--fix-markdown` / `--fix-epub` / `--rebuild` / backup flags / triage / queue) is entirely CLI-only; gui_bridge reports every repair flag ignored (CLI_ONLY_FLAGS). The GUI carries native precedents for adjacent surfaces — the dry-run checkbox (item 42) and the LM post-correction checkbox (item 62) — so a repair surface (path picker + mode selector + backup options, running the same repair runners through the worker) would complete the parity pattern. Options: (a) implement after the repair workflow settles on the corpus (Recommended — the CLI path is proven first; the fleet runs CLI); (b) implement now; (c) skip — CLI-only is the design (repair targets the user's own tree, not the conversion output the GUI owns). Decision (2026-12-31): (a) keep open until the repair workflow settles on the corpus — the item-77 corpus-scale pass is the settling event; the wave landed 2026-12-30 and v3.11.0 is still hardening it (B87–B90), so build against a settled CLI contract, not a one-day-old one; the surface then follows the item-42/62 checkbox precedent (path picker + mode selector + backup options through the worker); CLI-only remains the design until then.
