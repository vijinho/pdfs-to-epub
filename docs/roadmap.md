# ROADMAP — possible future improvements

Last reviewed: 2027-01-02 — triage pass on maintainer request: every open Section-B item re-validated against the code, one interactive prompt per item in file order (154/156/158/160/161/162/163/164/165/166): 154 merge into 156 — the per-book strict-epub errors ride in the run-summary sidecar; close as subsumed when 156 lands · 156/158/160/161/162/163/164/165/166 keep open, decisions stand unchanged. Same-day axis change (user decision): the implementation-order note now orders by production importance (difficulty tiebreak, Decision-line constraints override both) — 156 first, then 158, 160, 164, 162, 165, 166, 161, 163 (154 merged into 156). B118 recorded (copy-back marker history promise vs legacy string timestamps — docs-only fix). Previous round (items 151–152 + B114 add + Decide steps) lives in CHANGELOG.md. Capped convention (2026-12-31 trim, AGENTS.md §Roadmap discipline): this line carries only the latest round — replace it, never append; earlier rounds' detail lives in CHANGELOG.md.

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

Section B carries an implementation-order note: **production-importance order** (order by the value each item delivers to the fleet production process — the product's real use — not by ease of implementation), with difficulty as a tiebreak among equal-importance items and recorded sequencing constraints respected wherever a Decision line requires it (constraints override both axes). Axis changed 2027-01-02 (user decision): difficulty order is a risk-minimisation heuristic that fits an interactive tool, not a production fleet; the fleet's acute pain (triage friction, mid-band deaths, crash diagnosis) is what the ordering should minimise. Update the note whenever a triage changes a decision, a constraint is added, or an item completes (remove the finished item from the sequence). The note is a planning aid, not a commitment — the one-item-at-a-time rule above still governs actual work. The note carries live constraints only — no landed-item history: the done record is `CHANGELOG.md` (the one-line "Last landed" pointer is replaced, never appended to, by each landing commit; 2026-12-31 anti-bloat trim).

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

Implementation order (updated 2027-01-02 — production importance first, difficulty as tiebreak; user decision; completed items are removed from the sequence): **order: 156 (4/10), 158 (3/10), 160 (2/10), 164 (2/10), 162 (3/10), 165 (2/10), 166 (2/10), 161 (2/10), 163 (5/10)** — 156 first (the observability foundation; item 154 MERGED INTO IT — triage decision 2027-01-02: the per-book strict-epub errors ride in the sidecar; 154 closes as subsumed when 156 lands), 158 pairs with 156 (shared `progress.py` surface — sequence 156 first), 160 prevents the ENOSPC mid-band death class, 164 prevents B116-style diagnosis pain, 162 throughput on duplicate books, 165/166 guard and measure the fresh B116 fix, 161 future-proofs resume, 163 evaluate-first on 166's measurement (GPU-bound anyway — 119's finding). Items 160–166 (added 2027-01-02 — disk-space preflight; progress-file schema versioning; content-identity dedupe; PDFium document-handle reuse; faulthandler-on-by-default; the pypdfium2 lock static pin; lock-contention measurement) came from the conversion-session review. Fit tags (from the fleet-operations analysis) record who should drive each item: [agent-led] = a running agent is the ideal driver and validator; [live-validate] = moderate fit; [human-product] = product/public-interface decision. The fleet agent's assigned set is complete — every [agent-led] + [live-validate] item landed (124/125/126/127/129/130/131/132 + REASSIGNED 137/141; decision 2027-01-01). Within each tag the ordering is by impact, not a hard sequence — the one-item-at-a-time rule governs actual work. Shared-file constraints (do not work concurrently): 158 + 162 both touch the progress file's failure/status surface (`progress.py`) — sequence them or coordinate their edits. The corpus-scale repair pass remains the fleet acceptance event for the repair wave (a fleet operation, not a roadmap item). Every open item carries a Decision line (the 2027-01-01 pass re-confirmed the standing entries; 160–166 added decided 2027-01-02; the 2027-01-02 triage pass re-validated all ten — 154 merged into 156, the rest stand). The next periodic triage pass per §Triage pass runs after releases or on request; Last landed: 159 (copy-back defaults in settings).

Done history: CHANGELOG.md is the canonical done record — every landed item and bug carries its full entry there. This note keeps only a one-line pointer, replaced (never appended to) by each landing commit. Last landed: 2027-01-02 — roadmap 159 (copy-back defaults in settings) — see CHANGELOG.md ## Unreleased.

- [ ] 154. (4/10) [live-validate] Surface per-book strict-epubcheck failures — when `--strict-epub` validation fails for a book, the specific errors (e.g. MathML namespace, undefined fragment ID, malformed URL) surface only in the build log; observed 2027-01-02: 3 books failed strict epubcheck on the fleet and had to be triaged by reading the prebuild log. Record each book's validation errors in a structured surface (progress sidecar / run summary / quality flag) so operators triage without grepping logs. Verify the current reporting surface first (B24 lesson — the EPUBs are written, so the gap is observability, not a confirmed defect). Decision (2027-01-02): add as drafted. Decision (2027-01-02, triage pass): merge into 156 — the per-book strict-epub errors surface rides in the run-summary sidecar; close as subsumed in 156's landing commit.

- [ ] 156. (4/10) [agent-led] Run-summary sidecar — write one machine-readable `.run-summary.json` per run (converted/failed/deferred/skipped counts, EPUB outcomes incl. `--epub-inline` handoff results, copy-back verify failures, per-book `--strict-epub` errors) so operators triage without grepping logs or joining the progress file. SUBSUMES item 154's slice — decide 154-vs-156 before implementing either (the sidecar answers the broader need; 154 stays open until that decision). Motivation: 2027-01-02 fleet triage needed log-grepping for both epubcheck failures and copy-back mismatches. Decision (2027-01-02): add as drafted (user, interactive prompt).

- [ ] 158. (3/10) [agent-led] Failure-reason classification — record a structured failure cause per failed book (ocr-error, pandoc-error, timeout, disk-full, …) in the progress file so fleet triage groups by cause instead of reading logs; pairs with item 156 (the sidecar is the natural surface — land after it or together). Decision (2027-01-02): add as drafted (user, interactive prompt).

- [ ] 160. (2/10) [live-validate] Disk-space preflight — estimate the run's output footprint before OCR starts (the discovered sources' sizes/page counts feed a conservative estimate; the estimator's shape is an implementation-time decision) and compare it against the output volume's free space (`shutil.disk_usage` — no disk check exists anywhere in the codebase today): report the shortfall per volume up front instead of hitting ENOSPC hours into a long band. An `--check` free-space line is the natural surface. Decision (2027-01-02): add as drafted (user, interactive prompt).

- [ ] 161. (2/10) [agent-led] Progress-file schema versioning — a `schema_version` field in `.progress.json` plus a `migrate_progress()` on load (the settings `SCHEMA_VERSION`/`migrate_settings` precedent): legacy shapes are handled ad hoc per field today (`page_counts` accepts both `<int>` and dict) — a versioned migration future-proofs crash-resume across upgrades that change the file's shape. Decision (2027-01-02): add as drafted (user, interactive prompt).

- [ ] 162. (3/10) [agent-led] Content-identity dedupe (`--dedupe`) — within a run, convert only the first PDF of each content fingerprint and place the first copy's deliverables at each duplicate's own output path (`content_fingerprint` exists in `inbox.py` but serves only the inbox quarantine today); duplicates are marked done in the progress file with a dedupe note, so duplicate copies of the same book are not re-OCRed. Off by default (accuracy-first: explicit opt-in); the copy-vs-share mechanism is an implementation-time decision. Decision (2027-01-02): add as drafted (user, interactive prompt).

- [ ] 163. (5/10) [agent-led] PDFium document-handle reuse across stages — after B116 every pipeline stage re-opens the same document under the global lock (up to ~6 opens per book: page count, born-digital probe, structure/text extraction, cover render, block images, consensus gate). A per-book document cache (open once, close at the book's end, guarded by the same lock) removes the repeated open/parse churn and lock acquisitions. Evaluate first — handles must survive stage failures without leaking, and the error paths differ per stage; item 166's lock-contention measurement is the evidence base for whether the reuse is worth it. Decision (2027-01-02): add as drafted, evaluate-first (user, interactive prompt).

- [ ] 164. (2/10) [agent-led] Faulthandler on by default in the CLI — `faulthandler.enable()` at the CLI entry point so every native crash self-dumps all thread stacks without host-side setup: B116 needed `PYTHONFAULTHANDLER=1` added host-side mid-diagnosis to get the stack that pinned the race. The handler overhead is negligible (signal handlers only); a settings key to disable it only if it proves noisy. Decision (2027-01-02): add as drafted (user, interactive prompt).

- [ ] 165. (2/10) [agent-led] Static pin — every pypdfium2 session under the lock — an AST scan over `pdfs_to_epub/` fails the suite when a new `PdfDocument(`/`rasterize_page(` site appears without a `pdfium_lock()` wrapper: B116's fix is class-wide by hand (10 sites), and a future unwrapped site would silently re-open the race (the docs-sync pin precedent applied to the lock invariant). Decision (2027-01-02): add as drafted (user, interactive prompt).

- [ ] 166. (2/10) [live-validate] Measure PDFium lock contention — record lock-wait time (a benchmark-row field or a one-off timing harness over a concurrent run) to validate B116's "wall-time cost is negligible" claim — an unmeasured runtime claim, an inference until live-validated (B111 lesson) — and to form the evidence base for item 163. Decision (2027-01-02): add as drafted (user, interactive prompt).
