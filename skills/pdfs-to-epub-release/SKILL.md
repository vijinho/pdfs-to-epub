---
name: pdfs-to-epub-release
description: Cut a pdfs-to-epub release — the readiness pass, scripts/release.sh, CI and PyPI verification, and the post-release housekeeping commit. Use when the user asks to release a new version (major/minor/patch), prepare a release, verify a release published, or roll one back.
license: MIT
---

# Cut a release

Operating summary for releasing pdfs-to-epub. The canonical process is
docs/dev/releases.md (readiness pass, release flow, post-release convention,
rollback); this skill is the agent-side summary needed to act. Long-running
command handling (detached execution, CI-watch patience) is
docs/agents/long-running-commands.md.

## Before the release

- The release-readiness pass (docs/dev/releases.md) is complete: docs audit,
  bug sweep, refactor pass — iterated until a full cycle finds nothing new.
- Trigger the manual setup contract and confirm green:
  `gh workflow run setup-contract.yml` (it is manual-only since 2027-01-01 —
  the automatic CI runs no longer include it).
- Preconditions the script enforces: on `main`, clean tree, non-empty
  `## Unreleased`, tag absent.

## Cutting the release

```bash
nohup scripts/release.sh minor > /tmp/opencode/release.log 2>&1 &
```

- Run it DETACHED — the script's serial gates + CI watch outlive the harness
  timeout (docs/agents/long-running-commands.md). `--dry-run` prints the plan
  without mutating; use it first when unsure.
- The script: bumps `pyproject.toml` → renames `## Unreleased` to the tagged
  heading → gates (ruff + mypy + pytest + integration) → commit
  (`chore: release prep for vX.Y.Z`) → tag → push → CI watch → PyPI check.
- Wait for the exit with a background waiter; re-establish it on timeout.
- A watch timeout is not a stuck signal — the run continues on GitHub.

## Verify, then housekeeping

- Verify: CI green for the release commit; `https://pypi.org/project/pdfs-to-epub/X.Y.Z/`
  shows the version; `pip install pdfs-to-epub==X.Y.Z` works.
- Post-release commit (same convention every release): re-add a bare
  `## Unreleased` to CHANGELOG.md AND bump the README comparison-matrix
  maturity cell (`License / maturity` → `MIT · vX.Y.Z`). The release consumes
  the Unreleased section; a forgotten re-add fails the NEXT release's preflight.
- Rollback: bump a PATCH or reset `main` to the previous tag — never re-tag
  or re-upload the same version (PyPI immutable).

## Notes

- Release commits use `chore: release prep for vX.Y.Z` (the `stable:` prefix
  is a v1.x-era relic — do not reuse it).
- Machine facts: the release runs from a clean checkout on `main`; tags are
  created here and pushed to `origin`.