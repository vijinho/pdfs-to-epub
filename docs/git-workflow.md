# Git Workflow

Single source of truth for how changes land in this repo. Detailed conventions
live in `AGENTS.md`; release/versioning rules live in `docs/releases.md`.

## Branch strategy

- `main` — working + released. Tags are created here. Always in a working state.
- A `feat/` branch (or an isolated `fix/`/`chore/`/`docs/`/`refactor/`-prefixed branch) — optional, only for work that is expected to outlive one sitting or needs review before landing.
- Trivial fixes (typos, single-line constants, docs) may be committed directly to `main`.

Branches are short-lived: merge within the same sitting if possible, delete after merging.

## Naming

| Prefix | Purpose | Example |
|--------|---------|---------|
| `feat/` | New functionality | `feat/torchvision-ocr-backend` |
| `fix/` | Bug fixes | `fix/progress-json-corruption` |
| `refactor/` | Restructuring, no behavior change | `refactor/extract-shared-hardware-detect` |
| `chore/` | Dependency updates, config, CI | `chore/bump-marker-0.12` |
| `docs/` | Documentation only | `docs/dependency-update-workflow` |

Prefixes apply to the isolated branch name; they are not used as commit prefixes
(commits use the `AGENTS.md` prefixes: `checkpoint:` / `fix:` / `feat:` / `docs:` / `chore:` / `stable:`).

## Workflow

```bash
# 1. Clean, up-to-date main, then checkpoint commit
#    Always checkpoint on `main` first, then branch.
git checkout main && git pull origin main
git add <files you changed>   # never git add -A
git commit -m "checkpoint: before <change>"

# 2. Branch off main (only if the work is isolated; trivial fixes stay on main)
git checkout -b fix/progress-json-corruption

# 3. Work; commit as often as you like (small, atomic commits)
git add <files you changed>   # never git add -A
git commit -m "fix: <what and why>"

# 4. Verify before merging
.venv/bin/python -m pytest tests/   # hermetic, no GPU
ruff check .
mypy pdfs_to_epub/
bash -n pdfs-to-epub.sh
# plus a real conversion run — [EPUB ✓] in the log (CONTRIBUTING §5)
# plus: CHANGELOG.md entry (## Unreleased) and docs check (AGENTS.md rules 3–4)

# 5. Merge
#    - Direct to main for small/trivial work (no push until the user asks).
#    - Otherwise push the branch and open a PR — agents do NOT open PRs;
#      the human owner runs gh pr create (PR body = diff summary + agent
#      report). Squash-merge or regular merge as the maintainer prefers.

# 6. Delete the branch after merging (git branch -d <name>; -D only for
#    discarded agent work — never force-delete a merged branch)
git branch -d fix/progress-json-corruption
```

## Code agent sessions

When using a code agent (see `docs/refactoring-guide.md`):

1. Create the checkpoint commit (and an isolated branch if the work warrants it) **before** starting the session.
2. The agent works on that branch only.
3. Review the full diff (`git diff main...HEAD`) before merging.
4. If the agent's output is wrong: `git checkout main` and delete the branch — no cleanup needed.
5. Agents never push and never open PRs; they leave the tree committed on `main` (or the branch) and the human owner pushes/merges.

## Reminder of the hard gates

- `checkpoint:` before every change; never `git add -A`; new files staged by name.
- `CHANGELOG.md` `## Unreleased` entry + docs check in the same commit as the change.
- Verify step (step 4) is not optional — see CONTRIBUTING §5.
- Pushing/PR: only when the user asks; agents never push or open PRs.

## What NOT to do

- Don't mix a bug fix and a feature in the same branch.
- Don't let a branch live for more than a day or two.
- Don't force-push to `main`.
- Don't skip the verification step just because "it's small."
- Don't `git add -A` — stage only the files you changed; a new file is never left untracked for the next commit.
- Don't open a PR from an agent session — the human owner does.
