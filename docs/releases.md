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
4. Tag on `main`: `git tag vX.Y.Z && git push origin vX.Y.Z`. Pushing a `v*` tag triggers `.github/workflows/release.yml`: the test suite must pass (lint + coverage floor), then the tag is checked against `pyproject.toml`'s version and the wheel/sdist are built and published to PyPI via trusted publishing (OIDC — no stored token). If the tag/version mismatch or the suite fails, nothing publishes.
5. Verify the release is live: `https://pypi.org/project/pdfs-to-epub/X.Y.Z/` shows the new version; `pip install pdfs-to-epub==X.Y.Z` works.
6. Rollback if broken: bump a PATCH (`vX.Y.Z+1`-style), or `git checkout vX.Y.Z` (or reset `main` to the previous tag) — never re-tag or re-upload the same version to PyPI.

### One-time PyPI setup (trusted publishing)

In the PyPI project settings for `pdfs-to-epub`, add a trusted publisher: owner `vijinho`, repo `pdfs-to-epub`, workflow `release.yml`, job `publish`. After that, pushing a `v*` tag publishes automatically — no token or credentials needed in the repo or CI secrets.

Manual fallback (no trusted publisher): `python -m build && python -m twine upload dist/*` with `~/.pypirc` configured (`username = __token__`, `password = pypi-xxxx...`).
