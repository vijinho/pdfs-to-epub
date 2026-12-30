#!/usr/bin/env bash
# fleet-sync.sh — keep every fleet host on current main (regular feature).
#
# When code is updated, each host's checkout should be up to date — a host
# running stale code can miss fixes the run depends on (observed 2026-12-29:
# the production box sat 14 commits behind main, missing the B46 strict-epub
# fix, so its EPUB builds would have failed on dense scans). Per ssh alias:
# fetch origin, compare local HEAD against origin/main, and report drift —
# commits behind, whether the gap touches code (pdfs_to_epub/ or
# environment.lock) or is docs-only. --pull applies `git pull --ff-only`
# per host. It also reports any running pdfs-to-epub CLI (pid + start time)
# and recommends a restart when a running CLI on a drifted box faces a code
# gap (roadmap 66, decided 2026-12-30 — report-only, never restarts).
#
# Pull safety on the production box mid-run (verified 2026-12-29): the
# running CLI keeps its already-loaded modules, and EPUB build subprocesses
# pick up new code at spawn time — so a pull reaches EPUB builds immediately.
# OCR-path code changes need a restart to take effect; the script reports
# that NOTE when a code gap is pulled on the production box.
#
# Idempotent and check-before-act: an up-to-date machine is reported and
# left alone; only --pull changes anything.
#
# Usage:
#   scripts/fleet-sync.sh               # check every fleet alias (report only)
#   scripts/fleet-sync.sh macmini k12   # a subset
#   scripts/fleet-sync.sh --pull        # check + ff-only pull where behind
#   scripts/fleet-sync.sh --dry-run     # explicit report-only (same as default)
#
# Config via env (defaults are this project's fleet; override for yours):
#   FLEET_SYNC_HOSTS       space-separated ssh aliases
#                          (default: the resume-fleet fleet)
#   FLEET_SYNC_PRODUCTION  alias of the production conversion box (default: macmini)
#   FLEET_SYNC_REPO        remote checkout path (default: ~/src/pdfs-to-epub;
#                          the tilde expands on the remote host, so macOS and
#                          Linux fleets both resolve — do not set a local
#                          absolute path unless every host shares it)
#
# Exit: 0 = every host up to date (or pulled successfully); 1 = any host
# unreachable, drifted-and-not-pulled, or pull failed.

set -euo pipefail

FLEET=(k12 m1 m1pro macmini)   # ssh aliases (docs/testing.md §Remote machine verification)

# ── Configuration (env-overridable; no secrets, no IPs — docs/security.md) ──
HOSTS="${FLEET_SYNC_HOSTS:-${FLEET[*]}}"
PRODUCTION="${FLEET_SYNC_PRODUCTION:-macmini}"
# Tilde, not $HOME: $HOME would expand on the LOCAL box (printf %q bakes it in
# before ssh) and point every remote host at the local home. A literal tilde
# survives to the remote script, where bash expands it in the assignment —
# /Users/<user> on macOS, /home/<user> on Linux.
REPO="${FLEET_SYNC_REPO:-~/src/pdfs-to-epub}"

# ── Argument parsing ───────────────────────────────────────────────────────
PULL=0
MACHINES=()
for arg in "$@"; do
    case "$arg" in
        --pull)    PULL=1 ;;
        --dry-run) ;;                     # report-only is the default; accepted for symmetry
        *)         MACHINES+=("$arg") ;;
    esac
done
[[ ${#MACHINES[@]} -gt 0 ]] || read -r -a MACHINES <<< "$HOSTS"

OVERALL=0
for machine in "${MACHINES[@]}"; do
    echo "=== $machine ==="
    IS_PROD=0
    [[ "$machine" == "$PRODUCTION" ]] && IS_PROD=1

    # Build the remote script locally: a config preamble (printf %q — the
    # remote bash parses it regardless of the login shell, and values with
    # spaces survive) plus a quoted-heredoc body. ssh would otherwise join
    # argv with spaces and the remote shell would re-split them. The remote
    # script does NOT use `set -e`: every step runs and is reported, so one
    # failure never hides the rest.
    remote="$(mktemp)"
    {
        # REPO goes through %s, not %q: %q escapes the leading tilde
        # (\~) and the remote assignment would then hold a literal tilde.
        # Raw, the remote bash tilde-expands it in the assignment — the
        # correct home on every host. (A REPO with spaces still works: the
        # assignment takes the whole rest of the line.)
        printf 'REPO=%s\nIS_PROD=%q\nPULL=%q\n' "$REPO" "$IS_PROD" "$PULL"
        cat <<'REMOTE'
set -uo pipefail

# ── 1. Checkout present ────────────────────────────────────────────────────
cd "$REPO" 2>/dev/null || { echo "  FAIL  no checkout at $REPO"; exit 1; }

# ── 2. Fetch origin (best-effort; a stale ref still compares) ──────────────
git fetch --quiet origin 2>/dev/null || echo "  WARN  git fetch failed — comparing against the last known origin/main"

LOCAL="$(git rev-parse HEAD 2>/dev/null || echo '')"
REMOTE="$(git rev-parse origin/main 2>/dev/null || echo '')"
BRANCH="$(git branch --show-current 2>/dev/null || true)"
[[ -n "$BRANCH" ]] || BRANCH="(detached)"

if [[ -z "$REMOTE" ]]; then
    echo "  FAIL  cannot resolve origin/main — no remote or never fetched"
    exit 1
fi

# ── 3. Compare ─────────────────────────────────────────────────────────────
UP_TO_DATE=0
CODE=0
if [[ "$LOCAL" == "$REMOTE" ]]; then
    UP_TO_DATE=1
else
    BEHIND="$(git rev-list --count HEAD..origin/main 2>/dev/null || echo '?')"
    AHEAD="$(git rev-list --count origin/main..HEAD 2>/dev/null || echo '?')"
    echo "  INFO  $BRANCH: $BEHIND behind, $AHEAD ahead of origin/main"
    echo "        newest behind: $(git log --oneline -1 HEAD..origin/main 2>/dev/null || echo unknown)"

    # Classify the gap: runtime code (pdfs_to_epub/ or the dependency lock) needs
    # attention; docs-only drift is cosmetic.
    CODE="$(git diff --name-only HEAD..origin/main -- pdfs_to_epub/ environment.lock 2>/dev/null | wc -l | tr -d ' ')"
    if [[ "$CODE" -gt 0 ]]; then
        echo "        gap touches code ($CODE file(s) under pdfs_to_epub/ or environment.lock)"
    else
        echo "        gap is docs-only"
    fi
fi

# ── 4. Running-CLI awareness (roadmap 66) ──────────────────────────────────
# A running CLI keeps its already-loaded modules (EPUB-build subprocesses pick
# up new code at spawn — header note above), so a running CLI on a drifted box
# owes a restart for OCR-path changes. Report-only: never restarts; the exit
# semantics stay with the drift check above. Pattern verified 2026-12-30:
# 'pdfs_to_epub[.]cli' matches the `-m pdfs_to_epub.cli` invocations on the
# production and wave boxes; keep-alives / multiprocessing children match only
# via the conda env path and are excluded. No date math: a running process
# never reloads regardless of when it started (the raw start time is shown for
# context only). pgrep/ps absent → the block silently reports nothing.
CLI_PIDS="$(pgrep -f 'pdfs_to_epub[.]cli' 2>/dev/null || true)"
if [[ -n "$CLI_PIDS" ]]; then
    for pid in $CLI_PIDS; do
        START="$(ps -o lstart= -p "$pid" 2>/dev/null | sed 's/^ *//' || true)"
        echo "  RUN   running CLI pid $pid since ${START:-unknown}"
    done
    if [[ "$UP_TO_DATE" == "0" && "$CODE" -gt 0 ]]; then
        CODE_COMMITS="$(git rev-list --count HEAD..origin/main -- pdfs_to_epub/ environment.lock 2>/dev/null || echo '?')"
        echo "        RESTART recommended: running CLI predates $CODE_COMMITS code commit(s) on origin/main — EPUB builds pick code up at spawn, OCR-path changes need a restart"
    fi
fi

if [[ "$UP_TO_DATE" == "1" ]]; then
    echo "  PASS  up to date with origin/main ($(git log --oneline -1 2>/dev/null))"
    exit 0
fi

# ── 5. Pull (only with --pull) ─────────────────────────────────────────────
if [[ "$PULL" == "1" ]]; then
    if git pull --ff-only --quiet origin 2>/dev/null; then
        echo "  PASS  pulled to origin/main ($(git log --oneline -1 2>/dev/null))"
        if [[ "$IS_PROD" == "1" && "$CODE" -gt 0 ]]; then
            echo "        NOTE  production box: EPUB builds pick the code up at spawn; OCR-path changes need a restart to take effect"
        fi
        exit 0
    fi
    echo "  FAIL  pull --ff-only failed (diverged or local commits?) — resolve manually"
    exit 1
fi

# Report-only mode: drift is a finding, not a failure of the check itself.
echo "  INFO  drift reported (not pulled) — re-run with --pull to update"
exit 1
REMOTE
    } > "$remote"

    if ! ssh -o ConnectTimeout=10 "$machine" bash -s < "$remote"; then
        OVERALL=1
    fi
    rm -f "$remote"
done

exit "$OVERALL"