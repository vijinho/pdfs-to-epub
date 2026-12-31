# Session start — orientation procedure

[toc]

Every coding-agent session opens with the same orientation pass, before any
task work. The repo is the agent's memory — `AGENTS.md` carries the standing
rules, `BUGS.md` and `docs/roadmap.md` carry the live backlog, `CHANGELOG.md`
carries the history. The orientation pass re-establishes the current state
from the repo itself, so a stale claim in the handoff prompt never becomes a
stale fact for the session (B24 lesson: verify every claim against the code
and the files, never against other docs).

## Orientation steps

Run these before touching any task file:

1. **Read the standing rules** — `AGENTS.md` (conventions, boundaries, git
   workflow) and this document.
2. **Git state** — `git status --porcelain` and the current branch; from a
   clean tree, sync `main`: `git fetch origin && git pull --rebase`.
   Uncommitted changes or a branch other than `main` mean the previous
   session left work in flight — triage before starting.
3. **Test suite** — `.venv/bin/python -m pytest tests/ -q` (hermetic; no
   GPU/conda env). Green before any work; red means triage first (the failing
   test is reproduced locally before it blocks anything —
   [../dev/git-workflow.md](../dev/git-workflow.md)).
4. **Verify the handoff's claims against the repo** — not against other docs:
   - Release state — `git tag --list` and the top section of `CHANGELOG.md`.
   - Backlog — open items in `BUGS.md` and `docs/roadmap.md` (the canonical
     live backlog; grep the checkbox markers, count them).
   - Recent state — `git log --oneline` against the commits the handoff
     describes.
5. **Fleet sessions only** — read `~/fleet/fleet-handoff.md` (fleet state
   lives outside the repo — the Fleet watch + model handoff note in
   `AGENTS.md`).

## Readiness report

Report once, then wait for the task — do not start work unprompted. The
report covers:

- **Git state** — branch, sync status against `origin/main`, HEAD commit.
- **Suite** — test count and result (green/red).
- **Backlog** — open-item counts in `BUGS.md` and `docs/roadmap.md`,
  verified against the files themselves.
- **Discrepancies** — anything the handoff claimed that the repo does not
  confirm. The repo wins; state the drift explicitly.
- **Readiness** — green and synchronized; awaiting the task.

## Pointers

- Roadmap-item sessions — the working procedure lives in
  [session-start-roadmap.md](session-start-roadmap.md).
- Standing rules and workflow — `AGENTS.md` and
  [../dev/git-workflow.md](../dev/git-workflow.md).
- Session-relevant machine gotchas (fresh checkouts have no `samples/`, the
  `.venv` is test-only, per-machine quirks) live in the canonical setup docs
  — [../user/conda-env-setup.md](../user/conda-env-setup.md),
  [../user/setup-macos.md](../user/setup-macos.md),
  [../user/surya.md](../user/surya.md) — not restated here.