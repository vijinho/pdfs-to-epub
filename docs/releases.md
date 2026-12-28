# Releases

Maintainer-facing release process. First-time contributors don't need this.

## Branch strategy

`main` (working + released) · per-item working branches for roadmap items and bug fixes (`roadmap/<N>-…`, `fix/B<N>-…`, squash-merged into `main` then deleted) · optional isolated `feat/`/`chore/`/`docs/` branch. Full strategy, naming, and agent protocol: [docs/git-workflow.md](docs/git-workflow.md).

## Choosing the version

- **MAJOR** — breaking changes (incompatible CLI/GUI/pipeline behavior)
- **MINOR** — new features, backward compatible
- **PATCH** — bug fixes, backward compatible

If unsure, treat it as MINOR rather than PATCH.

`pyproject.toml` is the single source of truth for the version; `CHANGELOG.md` and the git tag are derived from it.

## Release flow (one command)

```bash
scripts/release.sh <major|minor|patch> [--dry-run]
```

The script does the whole flow, no manual steps: preflight (on `main`, no uncommitted
tracked changes, `## Unreleased` section present and non-empty, tag absent) → bump
`pyproject.toml` → rename `## Unreleased` in `CHANGELOG.md` to the new version section
→ ruff + pytest gate → commit → `git tag vX.Y.Z` → push `main` + tag (triggers
`release.yml`) → `gh run watch` → PyPI 200 check → GitHub release object (best-effort,
skipped when `gh` is missing). `--dry-run` prints the plan and exits before any
mutation. If the release workflow fails or PyPI never shows the new version, the
script exits 1 — fix forward with a PATCH release (never re-tag a published version).

## Pre-release checklist

1. Verify clean `git status` (no stale tracked artifacts) and full test suite (`pytest tests/`).
2. Bump `pyproject.toml`'s `version` in the same commit as the release changes.
3. Rename `## Unreleased` in `CHANGELOG.md` to `## vX.Y.Z — tagged vX.Y.Z (main) (YYYY-MM-DD)`; commit.
4. Tag on `main`: `git tag vX.Y.Z && git push origin vX.Y.Z`. Pushing a `v*` tag triggers `.github/workflows/release.yml`: the test suite must pass (lint + coverage floor), then the tag is checked against `pyproject.toml`'s version and the wheel/sdist are built and published to PyPI via trusted publishing (OIDC — no stored token). If the tag/version mismatch or the suite fails, nothing publishes.
5. Verify the release is live: `https://pypi.org/project/pdfs-to-epub/X.Y.Z/` shows the new version; `pip install pdfs-to-epub==X.Y.Z` works.
6. Rollback if broken: bump a PATCH (`vX.Y.Z+1`-style), or `git checkout vX.Y.Z` (or reset `main` to the previous tag) — never re-tag or re-upload the same version to PyPI.

### One-time PyPI setup (trusted publishing)

In the PyPI project settings for `pdfs-to-epub`, add a trusted publisher: owner `vijinho`, repo `pdfs-to-epub`, workflow `release.yml`, job `publish`. After that, pushing a `v*` tag publishes automatically — no token or credentials needed in the repo or CI secrets.

Manual fallback (no trusted publisher): `python -m build && python -m twine upload dist/*` with `~/.pypirc` configured (`username = __token__`, `password = pypi-xxxx...`).
