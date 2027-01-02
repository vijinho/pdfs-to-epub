# AGENTS.md — pdfs-to-epub

[toc]

Guidance for coding agents working on this project. Read this before making
changes.

**Session start:** every agent session opens with an orientation pass — the
procedure lives in [docs/agents/session-start.md](docs/agents/session-start.md);
roadmap-item sessions follow
[docs/agents/session-start-roadmap.md](docs/agents/session-start-roadmap.md).
Expect a prompt to name the machine and the task scope, with its claims
verified against the code before acting.

**Fleet watch + model handoff:** the current fleet state, the fleet
architecture, and the model-switch procedures live outside the repo in
`~/fleet/fleet-handoff.md` (personal operational state — hosts, pids, the
handoff log; the repo stays product-only) — read it at the start of a
fleet-watch or model-switch session and append to its handoff log on every
material change. The generic fleet-watch rules (watch rules, huge-book rule,
tick procedure) live in
[docs/user/large-library-guide.md](docs/user/large-library-guide.md) §7.

**Author:** Vijay Mahrra — [https://github.com/vijinho](https://github.com/vijinho) — vijay@yoyo.org

## Boundaries

- Push only when asked — commits stay local by default. **Standing exception:** roadmap/bug-fix work may be pushed autonomously — `roadmap/<N>-…` / `fix/B<N>-…` branches pushed when ready and squash-merged into `main` without a per-push ask, with CI watched green after every push (the §Git workflow rule). The branch push registers no CI run (`ci.yml` triggers on `main` pushes and `pull_request` only) — the PR is the CI mechanism: push the branch, open the PR, watch its CI green, then squash-merge and watch `main`'s CI (full flow: docs/dev/git-workflow.md §Standing exception). Everything else stays local until asked. "Ready" = tests green + docs updated in the same commit + CHANGELOG entry added.
- Never add dependencies beyond what's needed; no new packages/services without asking.
- Never remove the `sleep` in `wait_for_window` — it prevents a busy-loop that would spin the CPU/GPU during the pause window.
- Never touch `sys.platform` in call sites — import from `pdfs_to_epub.platform`.
- Never read, print, or commit secrets, `.env*`, credentials, or tokens.

## Security

Follow [docs/dev/security.md](docs/dev/security.md) during any audit, review, or code change. It covers input validation/escaping, secrets handling, file-system safety, dependency hygiene, logging, subprocess safety, and OCR-content handling. Do not bypass it; fix the root cause instead.

## Git workflow

**Pushing:** commits stay local until the user asks — standing exception for roadmap/bug-fix work: §Boundaries. When asked, push to `origin` (`main`) — the remote is `https://github.com/vijinho/pdfs-to-epub.git` (HTTPS); use `git push` for the branch (or `gh` for GitHub-side inspection and PRs). Sync before pushing: `git pull --rebase` from a clean tree (docs/dev/git-workflow.md §Sync before pushing). See Boundaries.

**Sync before starting; land immediately on completion.** Before beginning or resuming any roadmap item / bug fix: `git fetch origin`, bring `main` to `origin/main`, and cut the working branch from that fresh main; if `main` moves mid-item, merge it into the branch before continuing or pushing. Every completed item/bug lands on `main` immediately — one squash commit per item, CI watched green — never left on a working branch across sessions. Full rule: [docs/dev/git-workflow.md](docs/dev/git-workflow.md) §Sync before starting; land on `main` immediately.

**Concurrent sessions in a shared checkout (tiered):** isolate first — a second concurrent session works in its own `git worktree`, never moving HEAD or editing files under a live session (a dirty file with mtime inside the last 10 minutes, or a known-live agent session, means defer); wait for a 15-minute quiet window before touching `main` while a session is active; transient git races (`.git/index.lock`, push rejection) get bounded retry-with-backoff (10–30 s waits, ≤ ~2 min) before surfacing; verify the base before landing — the other session may amend `main` (`git merge-base --is-ancestor <base> origin/main`, redo on an amend); triage a red `main` by reproducing the failing test locally before blocking on it; ops/fleet work proceeds in parallel — the quiet window serialises `main` only. Full rule: [docs/dev/git-workflow.md](docs/dev/git-workflow.md) §Concurrent sessions in a shared checkout. OpenCode multi-session coordination (cross-session messaging via `session.prompt`, the clash-check workflow, worked example): [docs/agents/multi-session.md](docs/agents/multi-session.md).

**Remote work with GitHub: use `gh`.** if brew is installed, `gh` maybe at `/home/linuxbrew/.linuxbrew/bin/gh` (not on PATH) — prepend it to PATH or use the full path. Inspect via `gh pr view` / `gh issue view` / `gh run list` / `gh release list`; pushes (`git push`) and [GitHub](https://github.com) writes (`gh pr create`, etc.) are permitted when the user asks. When the user asks to push, run `git push` (or the `gh` write) after the commit and report the result.

**Verify CI after every push — never assume success.** A `git push` returning ≠ done: confirm the push landed (exit status / rejection — resolve and push again if not), then check the CI run via `gh` (`gh run watch <id> --exit-status`; red → `gh run view <id> --log-failed`). If red or the push failed, fix what is necessary, commit, push again, re-check — iterate until green; never leave `main` red across sessions. Local gates ([ruff](https://docs.astral.sh/ruff/) + [pytest](https://docs.pytest.org/) + [mypy](https://mypy-lang.org/)) do not cover CI-only jobs: the `epub-conformance` toolchain surface fails only in CI (B26 lesson: apt [pandoc](https://pandoc.org) 3.7.0.2 vs locked 3.11 sat red for a day before anyone looked). Full rule: [docs/dev/git-workflow.md](docs/dev/git-workflow.md) §After pushing: verify, don't assume.

1. **Before every change:** `git add <files you changed> && git commit -m "checkpoint: before <change>"` — never `git add -A` (sweeps in untracked artifacts). New files are staged by name in the checkpoint commit — never leave a new file untracked for the next commit.
2. **Self-review before committing:** every commit gets a deliberate defect-review pass over the changed code AND its tests before staging — edge/error paths, concurrency, caller side effects; test assertions pin intended behaviour (no wrong-reason passes, no timing-dependent flakiness). Full rule: [docs/dev/git-workflow.md](docs/dev/git-workflow.md) §Reminder of the hard gates.
3. **After successful verification:** roadmap items and bug fixes commit on their working branch (`roadmap/<N>-<slug>` / `fix/B<N>-<slug>`) and land via squash-merge into `main` — one complete commit per item/bug. Everything else commits on `main` (`fix:`, `feat:`, `docs:`, `chore:`; reserve `checkpoint:` for pre-change checkpoints). Release commits use `chore: release prep for vX.Y.Z`, created by `scripts/release.sh` (the `stable:` prefix is a v1.x-era relic of the manual flow — do not reuse it).
4. **Docs check before committing** — verify every `docs/*.md` and top-level doc (`README.md`, `CONTRIBUTING.md`) matches the change (see `Design reference` → docs rule); update stale docs in the same commit. Apply the §Docs maintenance checklist; drift found goes to BUGS.md §F or is fixed directly, same commit.
5. **Update `CHANGELOG.md`** — add entries to `## Unreleased` as you work.
6. Branches: `main` (working + released — tags are created here) · **every roadmap item and bug fix gets its own working branch** (`roadmap/<N>-<slug>` / `fix/B<N>-<slug>`), squash-merged into `main` and deleted when ready · optional `feat/`/`refactor/`/`chore/`/`docs/` branches for other isolated work; trivial fixes and ad-hoc chores go straight to `main`. Full branch strategy, naming, and the agent-session protocol: [docs/dev/git-workflow.md](docs/dev/git-workflow.md). Release process — version bump, pre-release checklist, tag/rollback — lives in [docs/dev/releases.md](docs/dev/releases.md).

## Platform support

`pdfs_to_epub/platform.py` is the single dispatch point (detect_platform / locate_conda_sh / locate_tool / gpu_mib / total_memory_mib / launcher_name / launcher_command). Linux is fully tested; macOS experimental; Windows/FreeBSD raise `UnsupportedPlatformError`. Call sites never touch `sys.platform` — import from `pdfs_to_epub.platform` (see Boundaries). Detail: README.md → "Platform support".

## Roadmap discipline

Format spec for `docs/roadmap.md`:

- The file is lean: no format spec, no lifecycle rules — those live here. Sections: `A. Out of scope (by design)` (permanent decisions, no numbers) and `B. Improvements` (numbered, checkboxed, `(N/10)` tag each). No round labels; empty sections are deleted and recreated when content arrives.
- Item format: `- [ ] 3. (5/10) <title> — <detail>. Decision (YYYY-MM-DD): <chosen fix>.` Out-of-scope entries: `- <title> — <detail>. Decision (YYYY-MM-DD): no action (by design).`
- Workflow: propose options with a rank, ask the user, record the Decision line.
- Separation from `BUGS.md`: roadmap.md = improvements with no confirmed defect (theme sections); BUGS.md = confirmed defects (severity sections, B-numbers). A roadmap item that fixes an existing bug cross-references the B-number and never re-lists the defect; an item that is really a confirmed defect belongs in BUGS.md.
- Done history lives in `CHANGELOG.md` — never duplicate a done item in the roadmap. Anti-bloat landing-record convention (2026-12-31 trim — the roadmap file had reached 104 KB from appended history): `docs/roadmap.md` carries only the format/lifecycle spec and the live backlog (Sections A + B); every landed item's full detail lives in its `CHANGELOG.md` entry (the canonical home). One landing-record convention for every session: the landing commit replaces the one-line "Last landed" pointer in the roadmap's implementation-order note (item number + title only — never mechanism detail) in the same commit; the "Last reviewed" line tracks review/triage rounds and carries only the latest round — replace it, never append earlier rounds (2026-12-31 lesson: two concurrent sessions recorded landings differently — one in the Landed history, the other in the "Last reviewed" line — the convention diverged within a day).

Every item in `docs/roadmap.md` carries a difficulty tag `(x/10)` after the number — `- [ ] 3. (5/10) <title>`, 10 = hardest. Estimate at add time, update on material scope change (1 module + test → 1–3; module + integration points → 4–6; multi-module restructure → 7–8; GPU/conda stack or external protocol → 8–10). Out-of-scope items (Section A) carry no tags — informational.

When a commit addresses a roadmap item, **tick its box (`- [x]`) and remove the item from `docs/roadmap.md` in the same commit** — the done history lives in `CHANGELOG.md` (e.g. `fix: ...` entries). Note partial scope in the commit/CHANGELOG entry instead of the roadmap (e.g. "CLI report only; --fix pending"). Likewise when the implementation supersedes a recorded design or Decision (a better mechanism found mid-flight), update the item's mechanism/Decision line in the same commit that records the divergence — never leave the roadmap describing a superseded mechanism. Do not leave an implemented item unchecked; do not tick an item only partially done without flagging the gap in the box line. Section B carries an implementation-order note (production-importance order, difficulty tiebreak, recorded sequencing constraints respected — docs/roadmap.md §Implementation order); keep it current on triage changes and item completion. Periodic **triage passes** (after releases, or on request) pre-decide every open item per docs/roadmap.md §Triage pass — one item per interactive prompt, decisions recorded on the entry, docs-only commits — keeping the file actionable.

## Conventions

- **Repeated code blocks live in a shared library.** Never copy-paste the same logic into two files. Production reuse → a module in `pdfs_to_epub/` (e.g. `text_utils.py`, `epub_jobs.py`, `hardware.py`); test reuse → `tests/helpers.py` (shared fixtures: `touch_pdf`, `layout`, `write_md`, `settings_file`, `fake_hw`, `no_conda`/`no_epubs`/`no_gui_epubs`, `load_gui_module()` + `qapp()`). If two files reach for the same block, that block is a candidate for the library in the same commit.
- **Every function and class carries a docstring** — top-level and nested; one line is fine; says *what* and, where the *why* isn't obvious, *why*. No empty docstrings. `ruff` does not check this; it is a review rule.
- **New/modified code blocks are fully commented and tested before commit.** Every new or modified block (function, class, module-level statement, shell stanza) carries a docstring/comment explaining why where the why is non-obvious, and has a real test that pins its behavior (or a named stub). A commit that adds or changes logic without a corresponding test, comment, or stub is not complete — no exceptions for "small" changes. Existing functions touched must stay docstring-complete; a modified function that loses its docstring is regressed code.
- **Docs-sync grep on user-visible changes.** When adding or renaming anything user-visible (a CLI flag, settings key, [conda](https://docs.conda.io) env name, GUI help text), grep every surface in the same change — `grep -rn '<old-name>' docs/ README.md gui/ pdfs_to_epub/ launch-gui.* *.sh scripts/` — and update every hit. `tests/test_docs_sync.py` mechanically pins the main surfaces (README flags vs `cli.py`, design.md key list vs `DEFAULTS`, launcher env names vs `constants.CONDA_ENV`, GUI help terms, CI toolchain vs `environment.lock`) — drift fails the suite instead of waiting for a later audit (B16/B19/B20/B22 lessons).
- **CLI help surface stays clean.** Every CLI flag carries a single-dash
  short alias — first letter of the flag, lowercase then uppercase, else
  the next free letter alphabetically; keep them all unique (the `-v`/`-V`
  precedent stays). The single-character space is exhausted (the built-in
  `-h` help holds the last free letter), so long-form-only flags ride
  long-form — `--fresh`/`--no-resume`, `--pattern-apply` — `NO_SHORT` in
  `tests/test_cli_help.py` pins the exceptions.
  Options are registered alphabetically
  (hyphen-insensitive) so `--help` lists them sorted; help strings
  describe behaviour only — no internal item references (roadmap items,
  B-numbers). The `gui_bridge` mirror parser carries the identical
  mapping. `tests/test_cli_help.py` pins all of it; a new flag follows
  the same rules in the same commit (docs-sync for the flag tables).
- **Verify a fix against behaviour, not against other docs.** A doc fix that restates how the code behaves must be checked against the code itself (read the implementation or run it) — neighbouring docs can be stale too (B24 lesson: a "fix" asserted output-folder placement, but `epub_path_for` puts the EPUB beside the source PDF by default).
- **Unmeasured runtime claims are inferences until live-validated.** When recording an answer about behaviour that cannot be measured at write time (race windows, cold-start timings, load-dependent effects), mark it as an inference and schedule live validation — never present it as a confirmed fact (B111 lesson: the B111-vs-B113 distinction was reasoned from code, and only the docker cold start could confirm the load-window race it described).
- **Every code change satisfies `docs/dev/security.md`.** Its per-change checklist (trust-boundary validation at the boundary, argv-list subprocesses with explicit timeouts, contained output paths, no secrets, pinned dependencies, gates green, docs synced) is mandatory for every commit — the audit rules at the end of that file apply to review and to any audit pass. `tests/test_security.py` pins the mechanical rules (no `shell=True`, `yaml.safe_load` only, CI type + dependency-audit gates).
- `CONDA_DEFAULT_ENV` is read-only (detect the active env).
- **Harness config lives in `opencode.json`** (repo root, committed — every machine and session shares it): permission gates (force-push / `rm -rf` / `sudo` ask) + slash commands (`/gates`, `/fleet-status`) only. No workflow rules there — rules stay in this file and docs/ (one canonical home per fact). OpenCode discovers and merges it automatically; edits apply live (no restart).

## Repo hygiene (product-only)

The repo ships as a product: any machine clones and runs it with no knowledge
of the maintainer's setup. Personal state lives outside the repo — `~/fleet/`
(the fleet handoff, the fleet scripts, and their tests; roadmap 99 moved them
out wholesale — never leave a sanitized in-repo copy beside the external
original; one canonical home per fact). Rules:

- **No personal setup in committed content.** Hostnames and machine nicknames
  become machine classes ("AMD desktop", "CUDA laptop", "Mac mini", "M1
  machine/laptop"); personal absolute paths (`/home/<user>`, `/Users/<user>`,
  personal `/Volumes/...`) become `$HOME`-based or argument-passed; book
  titles used as examples become classes ("pilot book", "the library's
  densest book", "the magazine refresh"); fleet pids, queues, and host state
  never enter the repo.
- **User-varying parts are arguments.** CLI flags, `settings.yml` keys,
  function parameters, and standard-location discovery (`$HOME`, PATH,
  `/opt/homebrew`) carry the setup-specific values — never hardcode them (the
  Calibre library path, `on_complete` script paths, and fleet ssh aliases all
  follow this pattern).
- **Facts stay; setup goes.** Measured calibration values and timings,
  author/attribution lines, hardware product names (Apple M1/M1 Pro/M6, AMD
  Ryzen, Radeon RX 7900 XTX, GeForce RTX 5060 Ti), sample names, and
  machine-record files (`environment.lock`, `benchmarks/history.jsonl`) are
  the record — they stay. `docs/user/large-library-guide.md` is the sanctioned
  case study.
- **Mechanical pin.** `tests/test_repo_hygiene.py` scans every tracked file
  for the forbidden tokens (hostnames, personal paths, the fleet machine-id
  value, example book titles) with the sanctioned exceptions above — a leak
  fails the suite instead of waiting for a later audit (same rule as the
  docs-sync pin, §Conventions). The scan covers **tracked files only** —
  an untracked file with a forbidden token passes the suite until it is
  staged; clean tokens *before* `git add`, never rely on the pin to catch
  a leak in a file you are about to stage.

## Docs maintenance

The 2026-12 audit and docs pass showed the root cause of most drift: the same
fact restated in several docs with small variations, which then diverged. Rules:

- **The doc list lives in `docs/index.md`.** The navigation hub — every doc,
  grouped by audience (`user/`, `dev/`, `agents/`, `records/`), one line each —
  is its canonical home; adding, renaming, or moving a doc updates the index in
  the same commit. README.md §Documentation and this file point at it, never
  restate it.
- **One canonical home per fact.** State a fact in full in exactly one place;
  every other mention is a one-line summary plus a link. Canonical homes:
  CLI flags/defaults/usage examples → README.md §Usage · pipeline internals
  (stages, thresholds, timeouts, retries, failure modes, output layout) →
  docs/dev/design.md · settings schema → docs/user/settings.md **and** the guarded key
  list in design.md (update both in the same commit — `test_docs_sync.py` pins
  the latter) · test policy → docs/dev/testing.md · git workflow →
  docs/dev/git-workflow.md · release process → docs/dev/releases.md · security rules →
  docs/dev/security.md · env setup + launchers → docs/user/conda-env-setup.md · macOS
  deltas → docs/user/setup-macos.md · per-machine hardware tuning → docs/user/surya.md ·
  environment locking + dependency updates → docs/dev/maintenance.md ·
  benchmarking → docs/user/benchmarking.md · refactor
  protocol → docs/agents/refactoring-guide.md · bug format → BUGS.md · roadmap format
  → docs/roadmap.md. When a restatement is genuinely needed (user-facing docs),
  update every copy in the same commit.
- **Docs audit checklist** — apply per change and in the release-readiness
  pass; verify every item against the code (read the implementation or run
  it), never against another doc (B24 lesson):
  1. **Names** — conda env name, module/package paths, file names, commit
     prefixes (old-name grep: §Conventions docs-sync rule).
  2. **Numbers** — versions, test counts, thresholds, required/optional
     classifications, exit codes.
  3. **Structure claims** — "X lives in file Y", entry-point and directory
     descriptions (check the files as described — e.g. the GUI moved to the
     `gui/` package before design.md caught up).
  4. **Cross-doc consistency** — the same fact must not be described
     differently in two docs.
  5. **Dangling references** — pointers to sections or rules that no longer
     exist (e.g. the retired `stable:` prefix, a removed "kept anyway" rule).
  6. **Aspirational wording** — docs, or code comments, describing intended
     or promised behaviour rather than actual behaviour (B118 lesson — a
     merge comment promised history-preservation that the progress reader's
     shape contract silently broke; a comment that promises behaviour is
     documentation and is checked the same way).
- **Doc drift is a bug.** Drift found during any work goes to BUGS.md §F
  (Documentation inconsistencies) or is fixed directly in the same commit —
  never left for a later audit. The fix updates the stale doc in the same
  commit.
- **Release-readiness pass.** Before every release, run the iterative loop in
  docs/dev/releases.md §Release-readiness pass (docs audit → bug sweep → refactor
  pass → re-audit until clean).

## Tests

Canonical guide: [docs/dev/testing.md](docs/dev/testing.md) — suite layout, grouping,
coverage gate, keep/remove rules, and the manual GUI checklist. What matters
for every change:

- **Run it:** `.venv/bin/python -m pytest tests/` (hermetic; no GPU/conda env).
  `pytest -m integration` is opt-in (real pandoc + fixture); `pytest -m gui`
  runs the pytest-qt widget tests offscreen.
- **The gate:** before every commit — `ruff check .` + the full suite (a manual
  discipline, not an installed hook); CI adds mypy,
  pip-audit, and the coverage floor (90%), plus the `epub-conformance` job;
  the `setup-contract` job is MANUAL-ONLY (`workflow_dispatch` —
  `.github/workflows/setup-contract.yml`, decision 2027-01-01 — run it by hand
  after setup-surface changes). Run `mypy .` (full scope — CI checks the whole
  tree, tests included) locally before pushing; scoping it to `pdfs_to_epub/`
  misses test-file errors and left main red for five runs (the unused-ignore
  lesson). Suite red = never commit.
- **Helpers:** reuse `tests/helpers.py` (`touch_pdf`, `layout`, `write_md`,
  `settings_file`, `fake_hw`, `fake_backend`, `no_conda`/`no_epubs`/`no_gui_epubs`,
  `load_gui_module()` + `qapp()`) — never re-define inline.
- **Hard rules:** every function has a real test or a named stub; `cli.main()`,
  `ConversionWorker`, `run_pipeline` are covered end-to-end with the OCR
  subprocess monkeypatched; real OCR is never automated. Deleting a test
  requires all four keeping conditions (docs/dev/testing.md §Rules for keeping
  tests). Settings round-trip (load → save → load returns identical values) is
  a widget-test invariant. Never claim the GUI "looks right" headless — only
  that it constructs and its logic works.

## Stalled / looping agents

When blocked by a repeating condition (same error recurring, infinite loop, same command failing the same way every attempt), do not silently retry. Instead:

1. **Stop** the failing action — no same-command retry without a new hypothesis.
2. **Describe exactly what was tried** — command, error, attempt count.
3. **Suggest concrete fixes** — check X / change Y / tool broken → fall back.
4. **Prompt the user** — cancel/undo · attempt the fix · do nothing further; do not proceed without the answer.

## Bug handling (BUGS.md)

- `BUGS.md` is tracked in git — commit it normally. The durable record of fixed bugs is `CHANGELOG.md` (bug-fix entries) — never duplicate a fix in both.
- Bugs are tracked one entry per bug (B1, B2, ...), unique number, grouped by severity (Critical/High/Medium/Low). Each item carries a checkbox (`- [ ]` open / `- [x]` fixed-in-tree), a `(N/10)` difficulty tag, `Repro:` / `Expected vs actual:` one-liners, and a `Decision (YYYY-MM-DD): ...` line. Same checkbox discipline as `docs/roadmap.md`.
- When you find a bug: record it in BUGS.md (file, symptom, root cause) first — do not fix silently. When you fix it: tick the box, remove the item in the same commit, add the matching `fix: ...` line under `## Unreleased` in `CHANGELOG.md`.
- **Suite-wide test-infrastructure bugs get urgency** (decision 2027-01-01): a defect that slows or destabilizes the whole suite rather than one behaviour — e.g. a leaked GUI timer making every later test crawl (B107: the suite went ~4 min → ~35 min) — is fixed immediately on its own `fix/B<N>-…` branch and landed promptly: never queued behind roadmap items, never bundled into an unrelated item. Record and land it per the standard flow above; then re-run the full suite and confirm the runtime is back to baseline.
- Non-fatal issues (e.g. [epubcheck](https://github.com/w3c/epubcheck) warnings) go under "Not bugs" or as a Medium entry — do not mark them fixed.
- Boundary with `docs/roadmap.md`: BUGS.md = confirmed defects (severity sections, B-numbers). roadmap.md = improvements with no confirmed defect (theme sections). A roadmap item that fixes an existing bug cross-references the B-number and never re-lists the defect. Periodic **bug triage passes** (after releases, or on request) re-validate every open bug per BUGS.md §Bug triage pass — one bug per interactive prompt in severity order, reclassification/moot options, docs-only commits — keeping the file actionable (analogue of docs/roadmap.md §Triage pass). An item that is really a confirmed defect belongs in BUGS.md, not roadmap.md.

## Naming conventions

- Shell scripts / Python functions: `snake_case` — `inject_metadata`, `make_epub`, `extract_pdf_meta`.
- Shell locals: `snake_case` — `md_file`, `pdf`, `out_dir`. Python locals: `snake_case` — `pdf`, `md_file`, `epub_file`.
- Constants / env vars: `UPPER_SNAKE_CASE` — `SURYA_INFERENCE_PARALLEL`.

## Bash best practices

- `set -euo pipefail`; quote all variables; `$(...)`; `local` function-locals.
- Capture exit codes explicitly (`|| pandoc_status=$?`) before `set -euo pipefail` clobbers it.
- `10#` prefix for `date` arithmetic (`10#$H` avoids octal parsing of `08`); `[[ ... ]]` for tests; `find -print0 | sort -z` for filenames with spaces.

## Python best practices

- `#!/usr/bin/env python3` shebang; imports stdlib → third-party → local; `if __name__ == '__main__': main()`.
- Type hints on signatures; docstring usage examples (`>>> load_settings()`) for functions in `pdfs_to_epub/`.
- `try/except` around optional imports (e.g. `[pypdfium2](https://pypdfium2.readthedocs.io)`); never print raw tracebacks; `pathlib` over `os.path`.

## Design reference

See [docs/dev/design.md](docs/dev/design.md) — the unified design reference, plain-English pseudo-code (no programming language syntax). Read it as prose, not code. Standing design principle: **accuracy outranks speed** (docs/dev/design.md §Overview) — it governs trade-offs project-wide.

**Agent Skills:** `skills/` packages the project's agent-facing guidance in the Agent Skills format (https://agentskills.io/specification) — one skill per task surface (`pdfs-to-epub-convert`, `pdfs-to-epub-repair`, `pdfs-to-epub-fleet`). Each skill links to the canonical docs rather than restating them (one canonical home per fact); `tests/test_skills.py` pins the frontmatter against the spec.

**Rule:** any change to the CLI (`cli.py`, `pdfs-to-epub.sh`, `pipeline.py`) or the GUI (`pdfs-to-epub-gui.py`, `launch-gui.sh`) must be reflected in `docs/dev/design.md` in the same change. A change that leaves design.md stale is not complete.

**Rule:** any change to user-visible behavior (commands, options, flags, paths, defaults, output layout, window behavior, settings) must update the matching `docs/*.md` in the same commit — user-facing → `docs/user/user-guide.md`; design/architecture → `docs/dev/design.md`; roadmap items → `docs/roadmap.md`. Docs-only changes don't need a behavior commit. A commit that changes behavior but leaves docs stale is not complete.

**Design decision — cross-PDF parallelism (CLI):** the CLI dispatches PDFs to a
semaphore-bound thread pool (`--jobs`, default 1, serial); the GUI is serial.
Full rationale and mechanics: docs/dev/design.md §Overview. Do not change without
updating that section.

## Project structure

Canonical structure: README.md §Project structure. Entry points: `pdfs-to-epub.sh`,
`pdfs-to-epub-gui.py`, `launch-gui.{sh,command,bat}`; the GUI is the `gui/`
package; `pdfs_to_epub/` holds the shared pipeline modules.

## Commands

| Command | Description |
|---------|-------------|
| `bash -n pdfs-to-epub.sh` | Syntax check before committing a shell change |
| `pdfs-to-epub samples/ output/` | Full verification run (needs OCR env) |

Run/usage details live in README.md; GUI details in docs/user/user-guide.md.

## Entry points

- CLI: the console script `pdfs-to-epub` (`pdfs_to_epub/cli.py`) plus the thin Bash shim `pdfs-to-epub.sh` (conda activation + console-script call). The CLI owns only conda activation, window-pausing, and background EPUB jobs; everything else lives in `pdfs_to_epub/pipeline.py` (shared with the GUI). `pdfs-to-epub.sh --gui` is the unified GUI entry point — it delegates to `launch-gui.sh` (dispatch before the env scan; remaining args forwarded verbatim).
- GUI: the `gui/` [PySide6](https://www.riverbankcomputing.com/software/pyside/) package (entry `pdfs-to-epub-gui.py`; launchers `launch-gui.sh`/`.command`/`.bat`; also reachable via `pdfs-to-epub.sh --gui`).
- Settings precedence (canonical: `docs/user/settings.md` + `docs/dev/design.md`): CLI option > env var > `settings.yml` > auto-detection.

