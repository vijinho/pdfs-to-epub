#!/usr/bin/env bash
# Automated release: bump version, rename CHANGELOG section, commit, tag,
# push, watch the release workflow, and verify the release is live on PyPI.
#
# Usage:
#   scripts/release.sh <major|minor|patch> [--dry-run]
#
# Examples:
#   scripts/release.sh patch          # 2.2.1 -> 2.2.2
#   scripts/release.sh minor --dry-run
#
# Behavior:
#   - Preconditions: on main, no uncommitted tracked changes, CHANGELOG has a
#     non-empty "## Unreleased" section, tag v<next> does not exist yet.
#   - Steps: bump pyproject.toml version -> rename CHANGELOG section ->
#     ruff + pytest gate -> commit -> tag -> push -> gh watch -> PyPI check.
#   - --dry-run: does every preflight/computation, prints the plan, exits 0
#     before any mutation (no commit, no tag, no push).
#   - gh is optional (best-effort watch + GitHub release); the tag push is the
#     hard trigger. If gh is missing, the script prints how to verify manually.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR/.."

DRY_RUN=0
BUMP=""
for arg in "$@"; do
    case "$arg" in
        --dry-run) DRY_RUN=1 ;;
        major|minor|patch) BUMP="$arg" ;;
        *) echo "Usage: $0 <major|minor|patch> [--dry-run]" >&2; exit 2 ;;
    esac
done
if [[ -z "$BUMP" ]]; then
    echo "Usage: $0 <major|minor|patch> [--dry-run]" >&2
    exit 2
fi

# ── gh discovery (optional) ─────────────────────────────────────────────
# Never prepend a brew bin dir to PATH — it shadows the system python3 with
# a bare brew python and breaks subprocess tests. Invoke gh by absolute path.
GH="$(command -v gh || true)"
if [[ -z "$GH" && -x /home/linuxbrew/.linuxbrew/bin/gh ]]; then
    GH=/home/linuxbrew/.linuxbrew/bin/gh
fi

# ── preconditions ────────────────────────────────────────────────────────
branch="$(git rev-parse --abbrev-ref HEAD)"
[[ "$branch" == "main" ]] || { echo "Error: must be on main (on: $branch)" >&2; exit 1; }

if [[ -n "$(git status --porcelain=v1 | grep -v '^??')" ]]; then
    echo "Error: uncommitted tracked changes — commit or stash first (see git status)" >&2
    exit 1
fi

# ── version + CHANGELOG parsing (fail loudly, never guess) ──────────────
current="$(sed -n 's/^version *= *"\([^"]*\)".*/\1/p' pyproject.toml)"
[[ -n "$current" ]] || { echo "Error: could not read version from pyproject.toml" >&2; exit 1; }

# Unreleased section must exist and carry at least one substantive line.
section="$(awk '/^## Unreleased/{found=1; next} /^## /{if(found) exit} found' CHANGELOG.md)"
[[ -n "$section" ]] || { echo "Error: CHANGELOG.md has no '## Unreleased' section" >&2; exit 1; }
# The match runs in bash (no pipe): piping a large section into `grep -q`
# lets echo die of SIGPIPE while grep still writes, and pipefail turns the
# pipeline into a failure — a false "empty" verdict on a big Unreleased
# (measured: 117 KB > the 64 KB pipe buffer, v3.11.0 prep).
[[ "$section" =~ [^[:space:]] ]] || { echo "Error: CHANGELOG '## Unreleased' section is empty" >&2; exit 1; }

# ── compute next version (semver) ───────────────────────────────────────
IFS=. read -r major minor patch <<< "$current"
case "$BUMP" in
    major) major=$((major + 1)); minor=0; patch=0 ;;
    minor) minor=$((minor + 1)); patch=0 ;;
    patch) patch=$((patch + 1)) ;;
esac
next="$major.$minor.$patch"
tag="v$next"

if git rev-parse -q --verify "refs/tags/$tag" >/dev/null; then
    echo "Error: tag $tag already exists" >&2
    exit 1
fi

# ── show the plan ────────────────────────────────────────────────────────
echo "Release: $current -> $next ($BUMP)"
echo "  pyproject.toml: version = \"$current\" -> \"$next\""
echo "  CHANGELOG.md:   '## Unreleased' -> '## $tag — tagged $tag (main) ($(date +%Y-%m-%d))'"
echo "  gates: ruff + mypy + pytest + integration (pandoc conformance surface)"
echo "  push: origin main → ci.yml watched green for the release commit → tag $tag (triggers release.yml)"
echo "  reminder: the release-readiness pass (docs/dev/releases.md §Release-readiness pass) should be complete — docs audit, bug sweep, refactor pass, iterated until clean"

if [[ "$DRY_RUN" == 1 ]]; then
    echo "DRY RUN — stopping before any mutation."
    exit 0
fi

# ── gates: ruff + tests on the clean tree, before any mutation ──────────
for tool in .venv/bin/ruff .venv/bin/python; do
    [[ -x "$tool" ]] || { echo "Error: $tool not found — create the project .venv first (see README)." >&2; exit 1; }
done
echo "== gate: ruff =="
.venv/bin/ruff check .
echo "== gate: mypy =="
.venv/bin/mypy .
echo "== gate: pytest =="
.venv/bin/python -m pytest tests/ -q
echo "== gate: integration (pandoc conformance surface) =="
# B26 lesson: release.yml runs lint/type/tests but NOT the epub-conformance
# suite — without this gate a conformance-breaking change can publish. The
# integration suite exercises the real pandoc → EPUB → epubcheck path.
if command -v pandoc >/dev/null 2>&1; then
    .venv/bin/python -m pytest tests/test_epub_integration.py -m integration -q
else
    echo "WARN: pandoc not on PATH — integration gate skipped." >&2
fi

# ── mutations ────────────────────────────────────────────────────────────
current_escaped="$(printf '%s' "$current" | sed 's/[][\.^$*]/\\&/g')"
sed -i "s/^version *= *\"$current_escaped\"/version = \"$next\"/" pyproject.toml
[[ "$(sed -n 's/^version *= *\"\([^\"]*\)\".*/\1/p' pyproject.toml)" == "$next" ]] || {
    echo "Error: pyproject.toml bump failed" >&2; exit 1
}

python3 - <<PY
import re
p = "CHANGELOG.md"
s = open(p).read()
date = "$(date +%Y-%m-%d)"
matches = list(re.finditer(r"^## Unreleased\b[^\n]*\n", s, flags=re.M))
assert len(matches) == 1, f"expected exactly one '## Unreleased' heading, found {len(matches)}"
heading = matches[0].group(0)
s = s.replace(heading, f"## $tag — tagged $tag (main) ({date})\n", 1)
open(p, "w").write(s)
PY

# ── commit, tag, push ────────────────────────────────────────────────────
git add pyproject.toml CHANGELOG.md
git commit -m "chore: release prep for $tag

Rename Unreleased into $tag; bump pyproject $current -> $next."
git push origin main

# ── gate on CI for the release commit before tagging ─────────────────────
# The release commit's ci.yml run (test + epub-conformance jobs) must be green
# before the tag triggers release.yml — release.yml does not run the
# conformance suite, so without this check a red CI can still publish (B26).
if [[ -n "$GH" ]]; then
    commit_sha="$(git rev-parse HEAD)"
    ci_run=""
    for attempt in $(seq 1 24); do
        ci_run="$("$GH" run list --workflow=ci.yml --branch main --limit 10 \
            --json databaseId,headSha --jq ".[] | select(.headSha == \"$commit_sha\") | .databaseId" | head -1)"
        [[ -n "$ci_run" ]] && break
        sleep 5
    done
    if [[ -z "$ci_run" ]]; then
        echo "Could not find the ci.yml run for $commit_sha — check the Actions tab." >&2
        exit 1
    fi
    echo "Gating on CI run $ci_run (release commit)…"
    "$GH" run watch "$ci_run" --exit-status
else
    echo "gh not found — CI gate skipped; watch the Actions tab manually." >&2
fi

git tag "$tag"
git push origin "$tag"

# ── watch + verify ───────────────────────────────────────────────────────
if [[ -z "$GH" ]]; then
    echo
    echo "gh not found — tag pushed. Watch the release manually:"
    echo "  https://github.com/vijinho/pdfs-to-epub/actions/workflows/release.yml"
    exit 0
fi

run_id=""
for attempt in $(seq 1 24); do
    run_id="$("$GH" run list --workflow=release.yml --limit 20 --json databaseId,headBranch \
        --jq ".[] | select(.headBranch == \"$tag\") | .databaseId" | head -1)"
    [[ -n "$run_id" ]] && break
    sleep 5
done
if [[ -z "$run_id" ]]; then
    echo "Could not find the release.yml run for $tag — check the Actions tab." >&2
    exit 1
fi

echo "Watching workflow run $run_id ($tag)…"
"$GH" run watch "$run_id" --exit-status

echo "== verify PyPI =="
for attempt in $(seq 1 30); do
    if [[ "$(curl -s -o /dev/null -w '%{http_code}' "https://pypi.org/project/pdfs-to-epub/$next/")" == "200" ]]; then
        echo "✓ $next is live on PyPI"
        break
    fi
    sleep 10
    if [[ "$attempt" == 30 ]]; then
        echo "PyPI page for $next never showed 200 — check https://pypi.org/project/pdfs-to-epub/$next/" >&2
        exit 1
    fi
done

# ── GitHub release object (best-effort) ──────────────────────────────────
if ! "$GH" release view "$tag" >/dev/null 2>&1; then
    "$GH" release create "$tag" --verify-tag --title "$tag" --generate-notes \
        || echo "Note: gh release create failed — check the Releases tab manually." >&2
fi

echo "✓ $tag released"
