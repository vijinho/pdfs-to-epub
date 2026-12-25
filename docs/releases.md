# Releases

Maintainer-facing release process. First-time contributors don't need this.

## Branch strategy

`main` (working + released) · `feature` (optional isolated PR branch).

## Choosing the version

- **MAJOR** — breaking changes (incompatible CLI/GUI/pipeline behavior)
- **MINOR** — new features, backward compatible
- **PATCH** — bug fixes, backward compatible

If unsure, treat it as MINOR rather than PATCH.

`pyproject.toml` is the single source of truth for the version; `CHANGELOG.md` and the git tag are derived from it.

## Pre-release checklist

1. Verify clean `git status` (no stale tracked artifacts) and full test suite (`pytest tests/`).
2. Bump `pyproject.toml`'s `version` in the same commit as the release changes.
3. Rename `## Unreleased` in `CHANGELOG.md` to `## vX.Y.Z — tagged vX.Y.Z (main) (YYYY-MM-DD)`; commit.
4. Tag on `main`: `git tag vX.Y.Z && git push origin vX.Y.Z`.
5. Rollback if broken: `git checkout vX.Y.Z` (or reset `main` to the previous tag).
