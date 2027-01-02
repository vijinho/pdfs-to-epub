# Documentation index

[toc]

The navigation hub for every document in this repo — find the right doc here
without guessing file names. Docs are grouped by **who they are for** and live
in audience folders: `user/` (converting books, running the tool), `dev/`
(changing the project), `agents/` (coding agents and automation), `records/`
(history and audit records). The one exception is the roadmap, which sits at
the `docs/` root as top-level project state. Each entry carries its Diátaxis
kind (tutorial / how-to / reference / explanation / record) so you know what a
doc is for before opening it.

This index is the canonical home of the doc list (AGENTS.md §Docs maintenance —
one canonical home per fact): README.md §Documentation and AGENTS.md point here
rather than restating it.

## For users — converting books and running the tool

- [User guide](user/user-guide.md) — *tutorial + how-to*. Batch conversion, CLI usage, GUI walkthrough — the main user document.
- [Troubleshooting](user/troubleshooting.md) — *how-to*. Symptom-driven help and FAQ.
- [Conda env setup](user/conda-env-setup.md) — *how-to*. Setting up the `pdfs-to-epub` conda env and the launchers.
- [macOS setup](user/setup-macos.md) — *how-to*. macOS-specific deltas: Homebrew, conda locations, traps, verification.
- [Settings](user/settings.md) — *reference*. The `settings.yml` schema — every key, type, and default.
- [Surya](user/surya.md) — *reference + explanation*. VRAM/GPU budgeting, concurrency tuning, backend tuning (incl. the MLX opt-in).
- [Benchmarking](user/benchmarking.md) — *how-to + reference*. Timing your own runs: `--benchmark` history, `--bench-report` trends, the `bench.py` harness.
- [Large-library guide](user/large-library-guide.md) — *explanation + how-to*. Real-world case study: converting a 5,465-book library across a home fleet — the decisions and why.
- [Fleet management](user/fleet-management.md) — *how-to*. Generic fleet operations: roles, access, work assignment, monitoring, recovery, scaling.
- [Power-cut recovery](user/power-cut.md) — *how-to*. What survives a power cut, the automated recovery sweep, manual runbook.

## For maintainers — changing the project

- [Design](dev/design.md) — *reference + explanation*. The unified design reference: pipeline internals, CLI/GUI layout, thresholds, failure modes, output layout. Read the Overview first.
- [Testing](dev/testing.md) — *reference + how-to*. Test suite layout, how to run it, the coverage gate, keep/remove rules.
- [Security](dev/security.md) — *reference*. Security rules: trust boundaries, validation, subprocesses, secrets, file-system, deps, logging — plus the per-change checklist every commit must satisfy.
- [Git workflow](dev/git-workflow.md) — *how-to*. Branch strategy, naming, commit discipline, CI verification, concurrent-session rules.
- [Releases](dev/releases.md) — *how-to*. Release process: version choice, readiness pass, one-command flow, rollback.
- [Maintenance](dev/maintenance.md) — *how-to*. Environment snapshot/verify/restore + dependency-bump workflow.
- [Reimplementation](dev/reimplementation.md) — *reference*. The rebuild contract for porting the project to another language.

## For agents — coding agents and automation

- [AGENTS.md](../AGENTS.md) — *reference*. The standing rules every coding agent follows (repo root — the agent entry point).
- [Session start](agents/session-start.md) — *how-to*. The orientation pass every agent session runs first: git sync, test suite, backlog verification, readiness report.
- [Multi-session coordination](agents/multi-session.md) — *how-to*. Running two or more sessions on the repo at once — cross-session messaging (`session.prompt`), the clash-check workflow, and a worked dev+conversion example.
- [Session start — roadmap items](agents/session-start-roadmap.md) — *how-to*. The roadmap-item session procedure: working on docs/roadmap.md.
- [Refactoring guide](agents/refactoring-guide.md) — *how-to*. The behaviour-preserving refactoring protocol (prompt).
- [Editor](agents/editor.md) — *how-to*. The book-editor role prompt: layout/structure/artifact QA on converted output (not the author's prose).
- [Long-running commands](agents/long-running-commands.md) — *how-to*. Handling commands that outlive the harness timeout: CI-watch re-establishment, detached release.sh execution with a completion waiter, mid-run recovery checks, gh CLI quirks.
- [skills/](../skills/) — *reference*. Agent Skills (convert / repair / fleet) — the project's agent-facing guidance packaged in the Agent Skills format; skills link to the canonical docs, never restate them.

## Records and backlog

- [CHANGELOG.md](../CHANGELOG.md) — *record*. Every release and every fix — the authoritative history (repo root).
- [BUGS.md](../BUGS.md) — *record*. Confirmed defects — open and fixed-in-tree (repo root).
- [Roadmap](roadmap.md) — *record*. The live improvement backlog + out-of-scope decisions (docs/ root — top-level project state, not an audience doc).
- [History](records/history.md) — *explanation + record*. The project's story, told informally — era by era, from the first commit to the present.
- [Refactor findings](records/refactor-findings.md) — *record*. Refactor-pass findings tables — the working record of audit passes.
- [Live-validation ledger](records/live-validation.md) — *record*. The live-validations owed on real fleet/hardware — each with its trigger condition and due date; the repo-visible counterpart of the external fleet handoff log (canonical home for validation debt).

## Repo-root conventions

- [README.md](../README.md) — the front door: what the project is, quick start, installation, usage.
- [AGENTS.md](../AGENTS.md) — standing rules for coding agents: boundaries, git workflow, conventions, docs maintenance.
- [CONTRIBUTING.md](../CONTRIBUTING.md) — the contributor workflow for humans.
- [CODE_OF_CONDUCT.md](../CODE_OF_CONDUCT.md) — conduct expectations.