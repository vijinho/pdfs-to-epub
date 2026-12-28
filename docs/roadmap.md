# ROADMAP — possible future improvements

Last reviewed: 2026-12-28 — v3.4.0 released; post-release review added items 28–39 (process/infrastructure, fleet, and feature ideas from the test audit, fleet verification, and the tool-comparison research) plus the translation Section-A decision; items 22 and 27 remain open. Same day post-v3.5.0: item 38 sharpened (daemon-vs-drain decision point, arrival semantics, quarantine reuse, security boundary); its GUI companion split out as item 40; MCP server recorded in Section A (no action by design); item 38 remote-delivery decision recorded (rclone sync, optional system tool; HTTP web service rejected-for-now); items 34/35/38 amended with active-project candidates that pass the genuine-improvement filter (watchdog for 38's detection, Docling for 35, pymupdf4llm/MinerU for 34 with license gates) — uv dev workflow evaluated and NOT recorded (convenience-only, churns docs-sync-pinned install surfaces).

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

- [ ] 22. (8/10) AppImage distribution — exploration needed, not a confirmed shoe-in — ship a self-contained AppImage so the project runs without a repo checkout or conda setup. GUI-first target (the Dockerfile precedent: CLI in a container, GUI on the host — an AppImage would cover the GUI surface; the unified `--gui` launcher from item 21 would give the bundle a stable entry point). Open questions for the exploration pass: bundle the surya + GPU stack vs resolve it from the host (the Dockerfile chose host GPU passthrough — bundling torch/surya is large); GUI-only vs CLI-in-bundle; packaging tooling (`linuxdeploy` vs `appimage-builder`); size budget; read-only-mount behaviour (launchers must stay SCRIPT_DIR-relative — item 21's tests pin cwd-independence). Difficulty tag is a placeholder (8/10 — GPU/conda stack territory); re-estimate when the exploration starts. Decision line recorded when the item's cycle begins.
- [ ] 27. (5/10) CLI conversion-loop orchestrator — after the 2026-12-28 refactor pass extracted the report modes, `cli.main()` still carries the conversion loop with the `_dispatch`/`_handle` closures over large captured state (~500 lines); extracting a `RunState`/orchestrator object would make the loop hermetically testable without monkeypatching and shrink cli.py further. Motivation: cohesion follow-up to the refactor pass (docs/refactoring-guide.md). Found during the 2026-12-28 refactor pass.
- [ ] 28. (3/10) CI multi-Python matrix — the CI `test` job runs one Python version; stdlib removals can break the suite silently (2026-12-28 lesson: `find_module`/`load_module` removed in py3.12 made the test_imports pypdfium2 blocker vacuously green; the fleet already runs 3.14). Add a matrix leg (or second job) running the hermetic suite on the newest stable Python — and optionally the minimum supported (3.10) — so protocol drift fails CI instead of an audit. Decision line recorded when the item's cycle begins.
- [ ] 29. (3/10) Setup-contract CI job — docs-sync pins the install command *text* in README/CONTRIBUTING; nothing pins that a fresh venv built with the documented command can actually run the suite (2026-12-28 lesson: `.[dev]` alone failed collection — pytest-qt binding + bare pypdfium2 import; k12 had no venv and surfaced it). Add a CI job: fresh venv → install via the documented command (read from the docs, not hardcoded) → run pytest. Catches extra renames, new optional-dependency imports, and docs drift end-to-end. Decision line recorded when the item's cycle begins.
- [ ] 30. (3/10) `scripts/verify-fleet.sh` — codify the remote-machine checklist (docs/testing.md §Remote machine verification) as a script: per ssh alias (k12, m1pro, macmini) pull --ff-only (handling machine-record conflicts in environment.lock/history.jsonl), run the gates, CLI smoke (--version/--check/--list-backends), GUI smoke, one e2e conversion, cleanup. The 2026-12-28 manual sweep found the session's only real bug; the script makes the sweep cheap enough to run after every release. Decision line recorded when the item's cycle begins.
- [ ] 31. (2/10) Coverage-floor ratchet — the CI floor is 60%; measure actual hermetic coverage and raise the floor to actual-minus-a-small-margin so silent regressions can't erode it. Re-measure after item 28 (a matrix leg can change the coverage profile). Decision line recorded when the item's cycle begins.
- [ ] 32. (3/10) macOS GPU/VRAM probe — hardware fingerprints on Mac report `gpu: unknown` / `vram_mb: 0` (observed in the 2026-12-28 benchmark rows on m1pro/macmini); B27 fixed the cpu/ram probes via sysctl, GPU name/VRAM remain missing. Add a `system_profiler SPDisplaysDataType` probe to hardware.py so auto-detection tiers (parallel workers, thread counts) can size the GPU on macOS. Cross-reference B27. Decision line recorded when the item's cycle begins.
- [ ] 33. (2/10) Unified version reporting — three version sources disagree across machines (observed 2026-12-28): CLI `--version` derives from git describe (`v3.3.1-21-g898daa5` on k12 pre-tag), benchlog rows record installed-package metadata (3.3.1), and console-script metadata tracks the checkout. Pick one canonical derivation (importlib.metadata when installed, git describe for dev checkouts) and use it everywhere — CLI banner, benchlog rows, `--check`/`--setup` reports. Decision line recorded when the item's cycle begins.
- [ ] 34. (6/10) Born-digital structure extraction — the item-18 fast path extracts text-layer *text* per page; pdf2epub3's published benchmark (1.5% stray fragments vs Calibre's 18.8%, 1,471 vs 153 headings, 226 vs 0 tables) shows span-level *structure* — headings, tables, footnotes, equations — is what makes born-digital EPUBs good. Derive heading/table/list structure from the text layer (PyMuPDF spans with font/size/bold) instead of flat text, feeding the same Pandoc path. Candidate implementations evaluated 2026-12-28: **pymupdf4llm** (structure-aware markdown from text layers — maintained, replaces hand-rolled span heuristics; PyMuPDF is AGPL — license gate required for the MIT project) or **MinerU 4.5.x** (layout/heading/footnote/table recovery with its own models — heavier, overlaps surya's territory); the license-clean fallback is pypdfium2's own textpage spans (charbox/font/flags, already a dependency) with hand-rolled heuristics. Cross-reference the README comparison table (pdf2epub3 column). Decision line recorded when the item's cycle begins.
- [ ] 35. (7/10) Layout-aware mode for scans — an optional structure pass over OCR'd pages (Docling-style layout model: table grids, footnote regions, equation regions, code blocks) with surya remaining the text source of truth — the "OCR is ground truth, the model is structure" split epubOCR and pdf2epub3 both converged on. Opt-in flag + cached predictions; the hermetic suite stays model-free (generated fixture or monkeypatched layout pass). First option to evaluate when the cycle begins: adopt **Docling OSS** directly (IBM, MIT; Granite Docling V2 page-to-DocLang models Apache 2.0, 2026-11-30) instead of building the structure pass — a genuine improvement if it works (7/10 build → integration task, re-estimate downward); gates: output quality on our document classes (manuals/datasheets, not just papers) and dependency weight on top of the surya stack. Outcome may be "build it ourselves". Decision line recorded when the item's cycle begins.
- [ ] 36. (4/10) MLX backend evaluation (Apple Silicon) — surya 2.5 ships an experimental MLX backend; the Mac fleet currently runs llama.cpp/Metal — 2026-12-28 measurements: m1pro 37.8 s/file, macmini 41.5 s/file forced-OCR vs Linux 15.8–17.1 s. Evaluation task: measure MLX throughput/quality on m1pro/macmini, decide whether setup.sh should provision it, record the result in docs/surya.md. Outcome may be "no action". Decision line recorded when the item's cycle begins.
- [ ] 37. (5/10) Cross-engine consensus on low-confidence pages — epubOCR's differentiator: a second engine re-transcribes the least-trusted pages and disagreement wins over a confident primary (measured there: engines fabricate whole pages at 0.95–0.99 confidence, invisible to a confidence floor). Add an optional consensus gate: pages below a confidence floor (or degenerate by repetition/length tests) get a Tesseract re-transcription; disagreement flags the block in quality.json for review. Default single-engine path untouched. Decision line recorded when the item's cycle begins.
- [ ] 38. (4/10) Inbox watcher mode — jfensign/pdf2epub's differentiator (and the README's own mention): watch a folder for arriving PDFs, convert on arrival, quarantine failures with reports. CLI reusing the existing batch + resume + EPUB-jobs machinery. Reconcile with Section A's batch-first decision — the watcher accumulates arrivals and processes them in batches, not per-page streaming. Decision points for the cycle: (a) resident daemon vs one-shot "drain now" mode (cron-friendly, cheaper ~80% of the value) — rank and ask; if daemon, systemd user unit (Linux fleet) vs launchd WatchPaths (Mac fleet); (b) arrival semantics — detection mechanism: adopt `watchdog` (7.x; cross-platform inotify/FSEvents/kqueue — hand-rolling three backends on the mixed Linux/Mac fleet is the wrong instinct; polling remains the fallback if the dependency budget is contested), partial-file guard (size-stability check or `.part` rename before pickup), re-drop policy for a quarantined name (skip / retry / versioned). Quarantine reuses the `.progress.json` + quarantine machinery (B1/B2 history) with a test-pinned report shape. Security: the watched folder is a new trust boundary per docs/security.md — filename validation/escaping (spaces, unicode; the `find -print0` convention), contained output paths, argv-list subprocesses with explicit timeouts. Naming must not collide with the existing `--watch` (window pause). GUI companion split out to item 40. Remote delivery — Decision (2026-12-28): rclone sync delivers into the watched inbox and results sync back; rclone is an *optional* system tool in the same category as pandoc/epubcheck (located via platform.py/locate_tool, never a Python dependency, never required for the core pipeline). Constraints recorded at decision time: one-way flow (separate inbox/results paths — no bidirectional sync of one folder); rclone config carries credentials (docs/security.md — never read, print, or commit) and remote paths are untrusted input; sync semantics must not resurrect quarantined files as new arrivals (interacts with the re-drop policy in (b)); rclone's write-temp-then-rename delivery makes the partial-file guard nearly trivial. An HTTP web service (POST → EPUB) stays rejected-for-now — revisit trigger: folder-based delivery proves insufficient in practice, then evaluate via the item-36 pattern (outcome may be "no action"). Decision line recorded when the item's cycle begins.
- [ ] 39. (3/10) GUI pre-run ETA — eta.py provides a rolling-average ETA during a run; add a pre-run estimate: on file-list change, show estimated total time from the machine's own benchmark history (benchlog rows carry per-machine wall/page data) or hardware-tier defaults, next to Convert. Best-effort — no history means a hardware-tier heuristic. Decision line recorded when the item's cycle begins.
- [ ] 40. (3/10) Inbox watcher GUI companion — GUI surface for the item-38 watcher: watched-folder picker, arrivals/queue status, failure list with quarantine + retry actions, daemon on/off toggle. Reuses the ConversionWorker + settings machinery; the headless pytest-qt gate covers its logic (never claim it "looks right" headless). Split out of item 38 to keep that item's scope tight. Decision line recorded when the item's cycle begins.

