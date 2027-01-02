# Releases

Maintainer-facing release process. First-time contributors don't need this.

## Branch strategy

`main` (working + released) · per-item working branches for roadmap items and bug fixes (`roadmap/<N>-…`, `fix/B<N>-…`, squash-merged into `main` then deleted) · optional isolated `feat/`/`chore/`/`docs/` branch. Full strategy, naming, and agent protocol: [git-workflow.md](git-workflow.md).

## Choosing the version

- **MAJOR** — breaking changes (incompatible CLI/GUI/pipeline behavior)
- **MINOR** — new features, backward compatible
- **PATCH** — bug fixes, backward compatible

Project criteria — make the choice deliberate and record the rationale in the
CHANGELOG entry: **MINOR** = a new user-visible capability (new CLI flag, GUI
feature, new OCR backend, new workflow surface); **PATCH** = fixes, docs,
refactors, CI/toolchain, internal-only changes. The maintainer may deliberately
choose a higher bump (v3.3.0 shipped fixes + docs + a refactor pass as a MINOR).
If unsure, treat it as MINOR rather than PATCH.

`pyproject.toml` is the single source of truth for the version; `CHANGELOG.md` and the git tag are derived from it. Nothing else hard-codes the version (`pdfs-to-epub --version` derives it from `git describe` at runtime).

## Release-readiness pass (before every release)

An iterative audit loop — run it before `scripts/release.sh`, and repeat the
whole pass after each fix round until a full cycle finds nothing new:

1. **Docs audit** — verify every doc against the code (never against other
   docs): names, numbers, structure claims, cross-doc consistency, dangling
   references, aspirational wording (checklist: AGENTS.md §Docs maintenance).
   File findings in BUGS.md §F, or fix directly when trivial — the fix updates
   the stale doc in the same commit.
2. **Bug sweep** — re-audit the surfaces touched since the last release and
   re-check previously fixed bugs for regressions; file new findings in
   BUGS.md (do not fix silently). The sweep is a fresh review of the code
   itself: landing-time reviews, design notes, and CHANGELOG descriptions
   record intent, not current state, and a green suite proves the pinned
   behaviour, not the absence of unpinned defects (2026-12-28 lesson: the
   v3.8.0 sweep initially leaned on landing-time reviews — the user had to
   prompt a dedicated hunt before the surfaces were re-read).
3. **Refactor/cohesion pass** — if the release touched many files, run the
   docs/agents/refactoring-guide.md protocol (behaviour-preserving; findings table
   first, one refactoring per turn, gate after each).
4. **Re-run steps 1–3** after each fix round. The pass is complete when a full
   cycle produces no new findings. Only then proceed to the release flow.

The mechanical layer is automatic and does not replace the loop: the release
gate runs the full suite (including `tests/test_docs_sync.py` and
`tests/test_security.py`) and watches CI green before tagging. The loop above
covers the unpinned doc surfaces those guards do not. The setup contract is
MANUAL-ONLY since 2027-01-01 (decision: `setup-contract` moved to
`.github/workflows/setup-contract.yml`, `workflow_dispatch`) — the automatic
gates no longer run it. Trigger it before the release
(`gh workflow run setup-contract.yml`) and confirm it is green; it pins that a
fresh venv built with the documented install command can run the suite
(roadmap 29).

## Release flow (one command)

Prerequisite: the release-readiness pass above is complete.

```bash
scripts/release.sh <major|minor|patch> [--dry-run]
```

The script does the whole flow, no manual steps: preflight (on `main`, no uncommitted
tracked changes, `## Unreleased` section present and non-empty, tag absent) → bump
`pyproject.toml` → rename `## Unreleased` in `CHANGELOG.md` to the new version
section → gates: [ruff](https://docs.astral.sh/ruff/) + [mypy](https://mypy-lang.org/) + [pytest](https://docs.pytest.org/) + the integration suite (the real
[pandoc](https://pandoc.org) → EPUB → [epubcheck](https://github.com/w3c/epubcheck) conformance surface; skipped with a warning when
pandoc is absent) → commit → push `main` → **watch the release commit's
`ci.yml` run green (test + epub-conformance) before tagging** → `git tag vX.Y.Z`
→ push tag (triggers `release.yml`) → `gh run watch` → PyPI 200 check → [GitHub](https://github.com)
release object (best-effort, skipped when `gh` is missing). `--dry-run` prints
the plan and exits before any mutation.

**Tags are lightweight** (`git cat-file -t vX.Y.Z` → commit, not tag) since the
v2.x series — a bare `git describe` under-reports (it falls back to the last
annotated tag, e.g. `v2.0.0-634-g…`). `pdfs_to_epub/version.py` uses
`git describe --tags --always`, so `pdfs-to-epub --version` stays correct; for
manual checks use `git describe --tags`.

Any step failing exits non-zero (usage errors exit 2) — **fix forward, never re-tag a published version.** If
a step after the version bump fails (CI gate red, `release.yml` failure, PyPI
timeout): fix the underlying problem on `main`; if the `## Unreleased` section
was already consumed by the rename, re-add it noting the fix; re-run
`scripts/release.sh` — it bumps from the current version, so an untagged 3.3.0
retry becomes 3.3.1 (the untagged number stays in history only).

## Manual fallback (only when scripts/release.sh is unavailable)

The automated flow above covers all of this; use these steps only if the script
cannot run. They mirror what the script does:

1. Verify clean `git status` (no stale tracked artifacts); run the gates:
   `ruff check .`, `mypy .`, `pytest tests/`, `pytest -m integration`.
2. Bump `pyproject.toml`'s `version` in the same commit as the release changes.
3. Rename `## Unreleased` in `CHANGELOG.md` to `## vX.Y.Z — tagged vX.Y.Z (main) (YYYY-MM-DD)`; commit.
4. Confirm CI is green for the release commit (`gh run list` / `gh run watch`), then tag on `main`: `git tag vX.Y.Z && git push origin vX.Y.Z`. Pushing a `v*` tag triggers `.github/workflows/release.yml`: its test job (lint + type check + coverage floor) must pass, then the tag is checked against `pyproject.toml`'s version and the wheel/sdist are built and published to PyPI via trusted publishing (OIDC — no stored token). Note: `release.yml` does **not** run the epub-conformance suite — that is `ci.yml`'s job, hence the CI check in this step. If the tag/version mismatch or the suite fails, nothing publishes.
5. Verify the release is live: `https://pypi.org/project/pdfs-to-epub/X.Y.Z/` shows the new version; `pip install pdfs-to-epub==X.Y.Z` works.
6. Rollback if broken: bump a PATCH (`vX.Y.Z+1`-style), or `git checkout vX.Y.Z` (or reset `main` to the previous tag) — never re-tag or re-upload the same version to PyPI.

## Post-release convention

The release **consumes** the `## Unreleased` section (it is renamed, not copied).
Re-add `## Unreleased` when recording the next change — `release.sh`'s preflight
requires a non-empty section, so a forgotten re-add fails loudly at the next
release rather than silently.

In the same post-release commit that re-adds `## Unreleased`, bump the README
comparison-matrix maturity cell (the `License / maturity` row → `MIT · vX.Y.Z`)
to the new version. `release.sh` does not touch it — the cell has drifted
before (a v3.4.0 value stood until v3.7.0), so it is a named step here, not
an assumption.

### One-time PyPI setup (trusted publishing)

In the PyPI project settings for `pdfs-to-epub`, add a trusted publisher: owner `vijinho`, repo `pdfs-to-epub`, workflow `release.yml`, job `publish`. After that, pushing a `v*` tag publishes automatically — no token or credentials needed in the repo or CI secrets.

Manual fallback (no trusted publisher): `python -m build && python -m twine upload dist/*` with `~/.pypirc` configured (`username = __token__`, `password = pypi-xxxx...`).
