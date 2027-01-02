# Git Workflow

Single source of truth for how changes land in this repo. Detailed conventions
live in `AGENTS.md`; release/versioning rules live in `docs/dev/releases.md`.

## Branch strategy

- `main` — working + released. Tags are created here. Always in a working state.
- **Roadmap items and bug fixes each get their own working branch**: `roadmap/<N>-<slug>` (roadmap item N) or `fix/B<N>-<slug>` (bug B<N>). Created when actual work begins (after the decision is recorded in the tracking file), worked and tested on, **squash-merged into `main` when ready, then deleted**. One branch per item/bug; one item/bug at a time.
- Other isolated work (features, refactors, chores) — optional `feat/`/`refactor/`/`chore/`/`docs/`-prefixed branch, for work expected to outlive one sitting or needing review before landing.
- Trivial fixes (typos, single-line constants, docs) and ad-hoc chores may be committed directly to `main`.

Branches are short-lived: merge within the same sitting if possible, delete after merging.

## Naming

| Prefix | Purpose | Example |
|--------|---------|---------|
| `feat/` | New functionality | `feat/deepseek-ocr-backend` |
| `fix/` | Bug fixes (bug B<N>: `fix/B<N>-<slug>`) | `fix/B16-design-key-list` |
| `roadmap/` | Roadmap item N | `roadmap/18-text-layer-fast-path` |
| `refactor/` | Restructuring, no behavior change | `refactor/extract-shared-hardware-detect` |
| `chore/` | Dependency updates, config, CI | `chore/bump-marker-0.12` |
| `docs/` | Documentation only | `docs/dependency-update-workflow` |

Prefixes apply to the isolated branch name; they are not used as commit prefixes
(commits use the `AGENTS.md` prefixes: `checkpoint:` / `fix:` / `feat:` / `docs:` /
`chore:`; releases use `chore: release prep for vX.Y.Z`).

## Workflow

### Roadmap items and bug fixes (mandatory branch)

```bash
# 1. Branch off clean, up-to-date main
git checkout main && git pull origin main
git checkout -b roadmap/18-text-layer-fast-path   # or: fix/B16-design-key-list

# 2. Work on the branch; checkpoint before each change, never git add -A
git add <files you changed>
git commit -m "checkpoint: before <change>"
git add <files you changed>
git commit -m "feat: <what and why>"    # fix: for bugs

# 3. Verify on the branch — the CHANGELOG entry, docs check, and the bug
#    tick/roadmap-item removal all happen here, on the branch
.venv/bin/python -m pytest tests/   # hermetic, no GPU
ruff check .
mypy .
bash -n pdfs-to-epub.sh
# plus a real conversion run — [EPUB ✓] in the log (CONTRIBUTING §5)

# 4. Squash-merge into main: ONE complete commit per item/bug
git checkout main
git merge --squash roadmap/18-text-layer-fast-path
git commit -m "feat: born-digital text-layer fast path (roadmap 18)"

# 5. Delete the working branch. Squash records no ancestry, so `git branch -d`
#    refuses — `-D` is the correct deletion here (not a force-delete of
#    unmerged work).
git branch -D roadmap/18-text-layer-fast-path
```

Push only when the user asks (push `main` after the merge). Agents never open
PRs — one exception: the standing exception below. For review-before-landing
work the human owner may push the branch and `gh pr create` instead.

**Standing exception — roadmap/bug-fix branches (`roadmap/<N>-…` /
`fix/B<N>-…`):** pushed when ready and squash-merged into `main` without a
per-push ask (AGENTS.md §Boundaries), with CI watched green after every
push. The PR is the CI mechanism, not a review gate: `ci.yml` triggers on
pushes to `main`/`master` and on `pull_request` — a working-branch push
registers no run — so the flow is: push the branch → open the PR
(`gh pr create`) → watch the PR's CI green (`gh run watch <id>
--exit-status`) → squash-merge (`gh pr merge --squash --delete-branch`) →
watch `main`'s CI green (§After pushing). `main` stays green throughout.
Other branches (`feat/`/`refactor/`/`chore/`/`docs/`) and trivial direct
commits follow the rules above.

### Sync before starting; land on `main` immediately

Rule (2026-12-31, user): cycles never start on a stale base, and completed
work never lingers off `main`. Two halves, both mandatory:

1. **Land immediately on completion.** The cycle above ends on `main`: one
   squash commit per item/bug, pushed, CI watched green. No completed item
   sits on a working branch across sessions — that is how this checkout and
   the fleet drift.
2. **Sync before starting or resuming.** Before step 1 — and before any
   session resumes an item it did not start — `git fetch origin` and bring
   local `main` to `origin/main` (`git pull --rebase` on `main`, clean tree;
   from a checkout where `main` is not the current branch:
   `git fetch origin main:main` or `git branch -f main origin/main` — no
   checkout needed).
   Cut the working branch from that fresh main. If `main` moves while an item
   is in progress, bring it into the working branch before continuing or
   pushing: `git merge main` when the tree is dirty (checkpoint first if you
   own the WIP; never `--autostash`), rebase when clean. §Sync before pushing
   is the last line of defence; this is the first.

### Sync before pushing

`git pull --rebase` before pushing, so the push lands first try — fleet drift
is the reason (multiple machines and sessions write the same repo; item 66's
fleet-sync exists because of it). Rebase against a clean tree: checkpoint
uncommitted work first; never `--autostash` (it hides uncommitted work from
the rebase). A rebase before push replays only *unpushed local* commits, so
it never needs a force-push to `main`. On a box with a live conversion
running, pulling mid-run is acceptable — the running CLI picks up new code at
its next subprocess spawn (known, accepted precedent). If the push is still
rejected after syncing (race between fetch and push), rebase onto
`origin/main` and push again (§After pushing: verify, don't assume).

### Everything else (direct or optional branch)

Trivial fixes and ad-hoc chores may be committed directly to `main`. Isolated
work that outlives one sitting may use a `feat/`/`refactor/`/`chore/`/`docs/`
branch: checkpoint on `main` first, branch off, verify, merge (direct for small
work; PR as the maintainer prefers otherwise), `git branch -d` afterwards.

### After pushing: verify, don't assume

A `git push` that returns without error is not a finished push — verify what
actually landed and whether CI is happy before the work counts as done:

1. **Check the push itself** — a non-zero exit or a rejected update
   (non-fast-forward, auth failure) means the push did not land; resolve and
   push again.
2. **Check CI via `gh`** — `gh run watch <id> --exit-status`, or
   `gh run list --repo vijinho/pdfs-to-epub --limit 3` and, for a red run,
   `gh run view <id> --log-failed`. The run for your commit must be green.
   Finding the run: `gh run list --commit <sha>` returns an empty list when
   the run is not registered yet (immediately after a push) and for any commit
   other than the push head (one push = one run, on the head commit — short
   SHAs have also returned empty). Robust pattern: query by branch
   (`gh run list --branch main --limit 1`) in a short retry loop until the id
   is non-empty, then confirm the run's head SHA matches your pushed commit
   (`gh run view <id> --json headSha`) before trusting its conclusion.
   On a working branch the push registers no run at all (`ci.yml` triggers on
   `main`/`master` pushes and `pull_request` only) — open the PR first
   (§Standing exception above), then query by the branch
   (`gh run list --branch <branch>`) or the PR (`gh pr checks <n>`); the same
   retry-loop and head-SHA check apply.
3. **If red or the push failed: fix what is necessary and try again** — fix
   forward (`main` or the working branch), commit, push, re-check. Iterate
   until green; never leave `main` red across sessions (B26 lesson: a red
   `epub-conformance` run sat unnoticed for a day because the local gate did
   not cover it).

Local gates ([ruff](https://docs.astral.sh/ruff/) + [mypy](https://mypy-lang.org/) + [pytest](https://docs.pytest.org/)) do not cover CI-only jobs — the
`epub-conformance` toolchain surface fails only in CI, so this check is the
only place that drift surfaces.

## Code agent sessions

When using a code agent (see `docs/agents/refactoring-guide.md`):

1. Create the checkpoint commit (and an isolated branch if the work warrants it) **before** starting the session.
2. The agent works on that branch only.
3. Review the full diff (`git diff main...HEAD`) before merging.
4. If the agent's output is wrong: `git checkout main` and delete the branch — no cleanup needed.
5. Agents never push and never open PRs; they leave the tree committed on `main` (or the branch) and the human owner pushes/merges.

### Concurrent sessions in a shared checkout

Two code-agent sessions (or an agent and the human owner) can share one
checkout; contention is real — HEAD moves, dirty files, mid-write edits.
OpenCode-side coordination — cross-session messaging, the clash-check
workflow, and a worked dev+conversion example — lives in
[agents/multi-session.md](../agents/multi-session.md); the tiered git rule
below is the shared-checkout half.
Tiered rule (2026-12-31, user — isolation beats waiting):

1. **Isolate first.** A second concurrent session works in its own `git
   worktree` (`git worktree add /tmp/<slug> -b <branch> origin/main`) and
   lands through the normal cycle — the same tool for landing a small
   docs-only change from a second session without moving HEAD under the
   live one. Never `checkout`/`merge`/`rebase`, or edit a file, under a
   session that is still editing.
2. **Liveness check before touching the shared checkout.** Probe first:
   any dirty file (`git status --short`) with an mtime inside the last
   10 minutes, or a known-live agent session, means defer — coordinate onto
   its branch or take a worktree per 1. The quiet period covers the gaps
   while it runs tests; when in doubt, treat it as live. Investigate
   ownership first (`git diff`, mtimes, `ps`) — unexpected changes are
   usually the other session's work in progress, never stale leftovers.
3. **Quiet window before touching `main` while a session is active.** Wait
   until the checkout has been unmodified for 15 minutes (no dirty-file mtime
   within 15 min, no new commit on `main`); any activity resets the timer
   (user instruction 2026-12-31, extended to 15 minutes the same day).
4. **Bounded retry for transient git races.** `.git/index.lock` held or a
   push rejected between fetch and push: wait 10–30 s and retry, ≤ ~2
   minutes total, then surface. §Sync before pushing covers the push-
   rejection rebase; this covers every other transient race.
 5. **Verify the base before landing — the other session may amend `main`.**
    Both sessions push to the same `main`; a fix cycle there can **amend** a
    commit you already based on (force-push), silently invalidating your
    merge parent or rebase base. Before landing: `git fetch origin`, then
    `git merge-base --is-ancestor <base> origin/main` — false means the base
    was amended or replaced, true means a follow-up commit on top. On an
    amend: abort any in-flight merge and redo it against the new
    `origin/main`; replay an unpushed docs-only commit with `git rebase
    --onto origin/main <old-base> <branch>` — a plain `git rebase
    origin/main` can try to re-apply the dangling original itself.
    (2026-12-31 lesson: an item-89 CI fix amended `6af5c3e`→`2697d19` under
    an in-flight merge and rebase; both had to be redone against the new
    base.)
 6. **Triage a red `main` before blocking on it.** The other session's red
    CI does not automatically block dependent work: reproduce the failing
    test locally (own venv, against the failing commit's code). A test-only
    or environment-dependent red — the failing test passes locally — does
    not block ops work on that code (fleet pull/restart may proceed on the
    commit); a code red does. Record the judgment and who owns the fix
    cycle (fleet handoff log — `~/fleet/fleet-handoff.md` §4) so the next
    session doesn't re-litigate it.
    (2026-12-31 lesson: item 89's CI red was a missing test stub that
    passed locally; the fleet restart proceeded on the code while the fix
    cycle owned the CI.)
 7. **Split the surfaces: the quiet window serialises `main`, not ops.**
    The quiet window (3) gates only git work touching `main`. Remote/ops
    work — fleet probes, pulls, restarts, verifications — proceeds in
    parallel and never idles behind a main hold; conversely, ops work on
    remote hosts does not reset the quiet timer unless it touches the
    shared checkout. Track other-session state changes with **bounded
    background watchers** (fix-landed, quiet-window-open, fleet-drain-done),
    each with a timeout and a single report, instead of manual polling.

## Reminder of the hard gates

- `checkpoint:` before every change; never `git add -A`; new files staged by name.
- **Pre-commit self-review — code and tests.** Before staging a commit, run a deliberate defect-review pass over every changed file (read the full diff). For code: edge/error paths (exceptions, signals, empty/missing/corrupt input), concurrency hazards (locks, shared state, thread lifetimes), side effects on callers. For tests: assertions pin the intended behaviour, not implementation details; no test passes for the wrong reason (e.g. asserting a default that would pass regardless); no timing-dependent flakiness; helpers/fixtures match what the code actually calls. Findings follow the BUGS.md discipline — record first, then fix; a pass that finds nothing still runs. This is a review step, not a gate: ruff/mypy/pytest do not catch a wrong assertion or a missed error path.
- Roadmap items and bug fixes land via their own working branch (`roadmap/<N>-…` / `fix/B<N>-…`), squash-merged into `main` — never committed directly on `main`.
- Sync before starting; land immediately: fetch + fresh `main` before every cycle, and every completed item/bug lands on `main` in the same sitting (§Sync before starting; land on `main` immediately).
- Concurrent sessions: isolate via worktree; never move HEAD or edit under a live session (dirty-file mtime within 10 min or a known-live agent → defer); 15-minute quiet window before touching `main` while a session is active; transient git races get bounded retry (10–30 s, ≤ ~2 min); verify the base before landing — the other session may amend `main` (`git merge-base --is-ancestor <base> origin/main`); triage a red `main` by reproducing the failing test locally before blocking on it; ops/fleet work proceeds in parallel — the quiet window serialises `main` only (§Concurrent sessions in a shared checkout).
- `CHANGELOG.md` `## Unreleased` entry + docs check in the same commit as the change.
- Verify step is not optional — see CONTRIBUTING §5.
- Push only when the user asks; after every push, verify via `gh` that CI is green and fix red forward, retrying until green (§After pushing: verify, don't assume). Agents never open PRs — the human owner does.

## What NOT to do

- Don't commit roadmap-item or bug-fix work directly on `main` — it gets `roadmap/<N>-…` / `fix/B<N>-…` and a squash-merge.
- Don't mix a bug fix and a feature in the same branch.
- Don't let a branch live for more than a day or two.
- Don't start or resume work on a stale base — sync `main` to `origin/main` first, and bring `main` into a working branch that has fallen behind before continuing (§Sync before starting; land on `main` immediately).
- Don't `checkout`/`merge`/`rebase` or edit files in a checkout a live session is working in — take a worktree or wait until quiet (§Concurrent sessions in a shared checkout).
- Don't force-push to `main`.
- Don't skip the verification step just because "it's small."
- Don't `git add -A` — stage only the files you changed; a new file is never left untracked for the next commit.
- Don't open a PR from an agent session — the human owner does.
