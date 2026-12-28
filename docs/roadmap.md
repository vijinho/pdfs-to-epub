# ROADMAP — possible future improvements

Last reviewed: 2026-12-28 — v3.4.0 released; post-release review added items 28–39 (process/infrastructure, fleet, and feature ideas from the test audit, fleet verification, and the tool-comparison research) plus the translation Section-A decision; items 22 and 27 remain open. Same day post-v3.5.0: item 38 sharpened (daemon-vs-drain decision point, arrival semantics, quarantine reuse, security boundary); its GUI companion split out as item 40; MCP server recorded in Section A (no action by design); item 38 remote-delivery decision recorded (rclone sync, optional system tool; HTTP web service rejected-for-now); items 34/35/38 amended with active-project candidates that pass the genuine-improvement filter (watchdog for 38's detection, Docling for 35, pymupdf4llm/MinerU for 34 with license gates) — uv dev workflow evaluated and NOT recorded (convenience-only, churns docs-sync-pinned install surfaces). Full triage completed 2026-12-28: every open item (22, 27–40) carries a recorded Decision line — the file is actionable; cycles may start at Implement except 35/36 (Evaluate-first) and 40 (after 38's drain mode).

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
- Windows — pipeline is POSIX-only; `platform.py` raises `UnsupportedPlatformError` deliberately. Decision (2026-12-26): no action (by design), revisit only with a real need.
- DRM / protected PDFs — not supported, no plan. Decision (2026-12-26): no action (by design).
- Memoized hardware probes — `detect_vram_mb()`/`detect_cpu_cores()`/`detect_ram_mb()` are already `@cache`'d; nothing left to memoize. Decision (2026-12-28): no action (by design) — former roadmap item 16, closed as moot.
- OCR language handling — the surya backend has no language flag (Surya 2.5 auto-detects 90+ languages); `lang` feeds the EPUB front matter only. Verified end-to-end on the English EcoFlow STREAM sample (2026-12-28): correct English throughout, no gap. Decision (2026-12-28): no action (by design) — former roadmap item 19; add a per-PDF language override only if a future backend accepts a language flag.
- Translation — a separate workload (model choice, API keys/quota, output policy) delegated to dedicated tools; pdf-craft v2.0.0 is the reference implementation (translates during conversion, bilingual EPUBs, writes translations back onto pages). Decision (2026-12-28): no action (by design) — formalizes the README §Comparison stance ("The ❌ is intentional").
- MCP server — exposing the tool to AI clients over the Model Context Protocol was evaluated 2026-12-28 and rejected for now: coding agents drive the CLI via shell (no MCP needed — the v3.5.0 session itself was fully shell-driven), item 38 (inbox watcher) already covers hands-free automation, and the global `--json` run summary + structured sidecars (benchlog.jsonl, quality.json, .progress.json) already provide the machine-readable surface a future MCP wrapper would re-expose. Revisit only with a concrete chat-client user need (e.g. Claude Desktop "convert my PDFs"); an evaluation spike would then follow the item-36 (MLX) pattern, outcome may be "no action". Decision (2026-12-28): no action (by design).

## B. Improvements

Implementation order (defined at the 2026-12-28 triage — easiest → hardest by difficulty tag, recorded sequencing constraints respected; completed items are removed from the sequence): **38 → 40 → 36 → 27 → 37 → 34 → 35**. 33 landed 2026-12-28 (unified version reporting); 28 landed 2026-12-28 (CI multi-Python matrix — 3.10/3.12/3.15 legs, dependency compatibility checked); 31 landed 2026-12-28 (coverage floor 60 → 75, measured on the matrix legs); 29 landed 2026-12-28 (setup-contract CI job — fresh venv + documented install + pytest); 30 landed 2026-12-28 (`scripts/verify-fleet.sh` — remote-machine sweep codified with the session's papercuts baked in); 32 landed 2026-12-28 (macOS GPU/VRAM probe — system_profiler chip name + unified memory as VRAM approximation, tiers size the GPU on Apple Silicon); 39 landed 2026-12-28 (GUI pre-run ETA — benchlog history when available, hardware-tier heuristic otherwise, best-effort); 22 landed 2026-12-28 as exploration-only (findings doc docs/appimage.md — feasible, scoped build recommended at a 5–6/10 re-estimate; the build-it decision stays with the maintainer). Constraints override pure tag order where a Decision line requires it: 40 after 38's drain mode (recorded in 40). The CI block (28/29/31) is complete. 36 and 35 are evaluation-first (outcomes may re-estimate or close them).

- [ ] 27. (5/10) CLI conversion-loop orchestrator — after the 2026-12-28 refactor pass extracted the report modes, `cli.main()` still carries the conversion loop with the `_dispatch`/`_handle` closures over large captured state (~500 lines); extracting a `RunState`/orchestrator object would make the loop hermetically testable without monkeypatching and shrink cli.py further. Motivation: cohesion follow-up to the refactor pass (docs/refactoring-guide.md). Found during the 2026-12-28 refactor pass. Decision (2026-12-28): proceed as described — extract a RunState/orchestrator object from the cli.main() loop, behaviour-preserving, tests first; the cycle may start at Implement, not Decide.
- [ ] 34. (6/10) Born-digital structure extraction — the item-18 fast path extracts text-layer *text* per page; pdf2epub3's published benchmark (1.5% stray fragments vs Calibre's 18.8%, 1,471 vs 153 headings, 226 vs 0 tables) shows span-level *structure* — headings, tables, footnotes, equations — is what makes born-digital EPUBs good. Derive heading/table/list structure from the text layer (PyMuPDF spans with font/size/bold) instead of flat text, feeding the same Pandoc path. Candidate implementations evaluated 2026-12-28: **pymupdf4llm** (structure-aware markdown from text layers — maintained, replaces hand-rolled span heuristics; PyMuPDF is AGPL — license gate required for the MIT project) or **MinerU 4.5.x** (layout/heading/footnote/table recovery with its own models — heavier, overlaps surya's territory); the license-clean fallback is pypdfium2's own textpage spans (charbox/font/flags, already a dependency) with hand-rolled heuristics. Decision (2026-12-28): **pypdfium2 textpage spans + structure heuristics as the baseline** (license-clean, existing dependency); **pymupdf4llm as an optional enhancement behind try/except** — AGPL confined to the optional extra, never required; MinerU not adopted (heavier, overlaps surya) but kept as a future comparison point. **Accuracy constraint (maintainer, 2026-12-28): accuracy outranks speed** — structure extraction must treat boilerplate (headers, footers, page numbers, running titles) as a first-class strip target, because fully-OCR'd books and text-layered scans carry that rubbish and it defeats EPUB coherence. Acceptance gate: measure heading/table fidelity and residual stray fragments on real samples **including a fully-OCR'd book with a text layer**; if the fast path trades coherence away, it does not ship. Cross-reference the README comparison table (pdf2epub3 column). The cycle may start at Implement, not Decide.
- [ ] 35. (7/10) Layout-aware mode for scans — an optional structure pass over OCR'd pages (Docling-style layout model: table grids, footnote regions, equation regions, code blocks) with surya remaining the text source of truth — the "OCR is ground truth, the model is structure" split epubOCR and pdf2epub3 both converged on. Opt-in flag + cached predictions; the hermetic suite stays model-free (generated fixture or monkeypatched layout pass). First option to evaluate when the cycle begins: adopt **Docling OSS** directly (IBM, MIT; Granite Docling V2 page-to-DocLang models Apache 2.0, 2026-11-30) instead of building the structure pass — a genuine improvement if it works (7/10 build → integration task, re-estimate downward). Decision (2026-12-28): Docling-first evaluation with an explicit acceptance gate — (a) boilerplate stripping (headers, footers, page numbers, running titles) demonstrated on a fully-OCR'd book (maintainer's accuracy constraint: accuracy outranks speed; rubbish defeats EPUB coherence), (b) heading/table fidelity on manuals and datasheets (our document classes, not just papers), (c) dependency weight on top of the surya stack. Gate failed → build the structure pass in-house (7/10 stands); gate passed → integration task, re-estimate downward. The cycle starts at Evaluate, not Implement.
- [ ] 36. (4/10) MLX backend evaluation (Apple Silicon) — surya 2.5 ships an experimental MLX backend; the Mac fleet currently runs llama.cpp/Metal — 2026-12-28 measurements: m1pro 37.8 s/file, macmini 41.5 s/file forced-OCR vs Linux 15.8–17.1 s. Evaluation task: measure MLX throughput/quality on m1pro/macmini, decide whether setup.sh should provision it, record the result in docs/surya.md. Outcome may be "no action". Decision (2026-12-28): proceed as described — baseline to beat is the current llama.cpp/Metal stack (2026-12-28 fleet measurements: m1pro 37.8 s/file, macmini 41.5 s/file forced-OCR vs Linux 15.8–17.1 s); the cycle starts at Evaluate, not Decide.
- [ ] 37. (5/10) Cross-engine consensus on low-confidence pages — epubOCR's differentiator: a second engine re-transcribes the least-trusted pages and disagreement wins over a confident primary (measured there: engines fabricate whole pages at 0.95–0.99 confidence, invisible to a confidence floor). Add an optional consensus gate: pages below a confidence floor (or degenerate by repetition/length tests) get a Tesseract re-transcription; disagreement flags the block in quality.json for review. Default single-engine path untouched. Decision (2026-12-28): proceed as described — Tesseract is the second engine; the consensus gate stays opt-in so the default path and the hermetic suite (model-free) are unchanged. The cycle may start at Implement, not Decide.
- [ ] 38. (4/10) Inbox watcher mode — jfensign/pdf2epub's differentiator (and the README's own mention): watch a folder for arriving PDFs, convert on arrival, quarantine failures with reports. CLI reusing the existing batch + resume + EPUB-jobs machinery. Reconcile with Section A's batch-first decision — the watcher accumulates arrivals and processes them in batches, not per-page streaming. Decision points for the cycle: (a) **decided (2026-12-28): drain-first** — implement the one-shot "drain now" mode first (watch the folder → convert everything present → exit; cron-friendly, no resident process, no systemd/launchd surface); split the resident daemon into a follow-up item only if the drain mode proves the need (then: systemd user unit on the Linux fleet, launchd WatchPaths on the Mac fleet); (b) **decided (2026-12-28)** — detection: adopt `watchdog` (7.x; cross-platform inotify/FSEvents/kqueue — hand-rolling three backends on the mixed Linux/Mac fleet is the wrong instinct; polling remains the fallback if the dependency budget is contested); partial-file guard: size-stability check (size unchanged across two polls before pickup — tool-agnostic; rclone's temp-then-rename already satisfies it); re-drop: a quarantined name converts again only if its content changed (size/mtime/hash), otherwise it stays quarantined with a note. Quarantine reuses the `.progress.json` + quarantine machinery (B1/B2 history) with a test-pinned report shape. Security: the watched folder is a new trust boundary per docs/security.md — filename validation/escaping (spaces, unicode; the `find -print0` convention), contained output paths, argv-list subprocesses with explicit timeouts. Naming must not collide with the existing `--watch` (window pause). GUI companion split out to item 40. Remote delivery — Decision (2026-12-28): rclone sync delivers into the watched inbox and results sync back; rclone is an *optional* system tool in the same category as pandoc/epubcheck (located via platform.py/locate_tool, never a Python dependency, never required for the core pipeline). Constraints recorded at decision time: one-way flow (separate inbox/results paths — no bidirectional sync of one folder); rclone config carries credentials (docs/security.md — never read, print, or commit) and remote paths are untrusted input; sync semantics must not resurrect quarantined files as new arrivals (interacts with the re-drop policy in (b)); rclone's write-temp-then-rename delivery makes the partial-file guard nearly trivial. An HTTP web service (POST → EPUB) stays rejected-for-now — revisit trigger: folder-based delivery proves insufficient in practice, then evaluate via the item-36 pattern (outcome may be "no action"). All decision points decided (2026-12-28) — the cycle may start at Implement, not Decide.
- [ ] 40. (3/10) Inbox watcher GUI companion — GUI surface for the item-38 watcher: watched-folder picker, arrivals/queue status, failure list with quarantine + retry actions. Reuses the ConversionWorker + settings machinery; the headless pytest-qt gate covers its logic (never claim it "looks right" headless). Split out of item 38 to keep that item's scope tight. Decision (2026-12-28): drain-aligned scope — the daemon on/off toggle is deferred until a resident daemon is split out of item 38 (item 38(a) is drain-first); build after the item-38 drain mode lands (explicit dependency). The cycle may start at Implement, after 38.

