#!/usr/bin/env bash
# resume-fleet.sh — post-outage recovery sweep (docs/power-cut.md).
#
# Codifies the power-cut runbook: per ssh alias — reachability check, then
# role-specific recovery. The production box gets the full sequence: library
# volume mount check, resume-state integrity (.progress.json parses), relaunch
# of the detached conversion session when the CLI is dead, and confirmation
# the CLI came back. Other boxes get a reachability + checkout/process report.
#
# Idempotent and check-before-act: a healthy machine is reported and left
# alone; only a dead conversion session is relaunched. --dry-run reports
# without relaunching anything.
#
# Usage:
#   scripts/resume-fleet.sh               # every fleet alias
#   scripts/resume-fleet.sh macmini k12   # a subset
#   scripts/resume-fleet.sh --dry-run     # report only; relaunch nothing
#   scripts/resume-fleet.sh --verify      # also run scripts/verify-fleet.sh
#
# Config via env (defaults are this project's fleet; override for yours):
#   RESUME_FLEET_HOSTS       space-separated ssh aliases
#                            (default: the verify-fleet fleet)
#   RESUME_FLEET_PRODUCTION  alias of the production conversion box (default: macmini)
#   RESUME_FLEET_LIBRARY     library volume mount point on the production box
#   RESUME_FLEET_OUTPUT      output directory holding .progress.json
#   RESUME_FLEET_LAUNCH      relaunch command for the conversion session
#   RESUME_FLEET_WATCH       watcher-window command (run after LAUNCH)
#
# Exit: 0 = every machine healthy or recovered; 1 = any machine needs attention.

set -euo pipefail

FLEET=(k12 m1 m1pro macmini)   # ssh aliases (docs/testing.md §Remote machine verification)

# ── Configuration (env-overridable; no secrets, no IPs — docs/security.md) ──
HOSTS="${RESUME_FLEET_HOSTS:-${FLEET[*]}}"
PRODUCTION="${RESUME_FLEET_PRODUCTION:-macmini}"
LIB="${RESUME_FLEET_LIBRARY:-/Volumes/m1ssd}"
OUT="${RESUME_FLEET_OUTPUT:-/Volumes/m1ssd/calibre-epubs}"
LAUNCH="${RESUME_FLEET_LAUNCH:-nohup bash -lc \"\$HOME/run-calibre.sh\" </dev/null >/dev/null 2>&1 &}"
WATCH="${RESUME_FLEET_WATCH:-nohup bash -lc \"\$HOME/calibre-watch.sh\" </dev/null >/dev/null 2>&1 &}"

# ── Argument parsing ───────────────────────────────────────────────────────
DRY=0
VERIFY=0
MACHINES=()
for arg in "$@"; do
    case "$arg" in
        --dry-run) DRY=1 ;;
        --verify)  VERIFY=1 ;;
        *)         MACHINES+=("$arg") ;;
    esac
done
[[ ${#MACHINES[@]} -gt 0 ]] || read -r -a MACHINES <<< "$HOSTS"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

OVERALL=0
for machine in "${MACHINES[@]}"; do
    echo "=== $machine ==="
    if [[ "$machine" == "$PRODUCTION" ]]; then
        ROLE="production"
    else
        ROLE="worker"
    fi

    # Build the remote script locally: a config preamble (printf %q — the
    # remote bash parses it regardless of the login shell, and values with
    # spaces survive) plus a quoted-heredoc body. ssh would otherwise join
    # argv with spaces and the remote shell would re-split them. The remote
    # script does NOT use `set -e`: every step runs and is reported, so one
    # failure never hides the rest.
    remote="$(mktemp)"
    {
        printf 'ROLE=%q\nLIB=%q\nOUT=%q\nLAUNCH=%q\nWATCH=%q\nDRY=%q\n' \
            "$ROLE" "$LIB" "$OUT" "$LAUNCH" "$WATCH" "$DRY"
        cat <<'REMOTE'
set -uo pipefail

FAILS=0

if [[ "$ROLE" == "production" ]]; then
    # ── 1. Library volume mount ──────────────────────────────────────────
    # The classic post-power-cut failure: the external volume is missing or
    # stale. The launch command hardcodes its paths, so check before acting.
    if df -h "$LIB" >/dev/null 2>&1; then
        echo "  PASS  library volume mounted ($LIB)"
    else
        echo "  FAIL  library volume NOT mounted ($LIB) — mount it, then re-run"
        FAILS=$((FAILS + 1))
    fi

    # ── 2. Resume-state integrity ────────────────────────────────────────
    # .progress.json is written atomically (tmp + rename under flock), so a
    # power-cut mid-write leaves the previous good state; verify it parses
    # and report the resume picture.
    if [[ -f "$OUT/.progress.json" ]]; then
        if python3 -c "
import json, sys
from collections import Counter
d = json.load(open(sys.argv[1]))
pdfs = d.get('pdfs', {})
counts = Counter(v if isinstance(v, str) else v.get('status', '?') for v in pdfs.values())
print('  INFO  resume state: tracked', len(pdfs), dict(counts))
" "$OUT/.progress.json" 2>/dev/null; then
            echo "  PASS  .progress.json intact"
        else
            echo "  FAIL  .progress.json unreadable — resume state may be torn"
            FAILS=$((FAILS + 1))
        fi
    else
        echo "  WARN  no .progress.json in $OUT — resume state absent (fresh start)"
    fi

    # ── 3. Conversion session ────────────────────────────────────────────
    if pgrep -f "pdfs_to_epub.cli" >/dev/null 2>&1; then
        echo "  PASS  conversion CLI already running"
    elif [[ "$DRY" == "1" ]]; then
        echo "  DRY   CLI dead — would relaunch: $LAUNCH"
    else
        echo "  INFO  conversion CLI dead — relaunching"
        bash -c "$LAUNCH" || { echo "  FAIL  relaunch command failed"; FAILS=$((FAILS + 1)); }
        sleep 4
        [[ -n "$WATCH" ]] && bash -c "$WATCH" || true
        sleep 6
        if pgrep -f "pdfs_to_epub.cli" >/dev/null 2>&1; then
            echo "  PASS  CLI relaunched (resume skips finished files)"
        else
            echo "  FAIL  CLI did not come back — check the conversion log"
            FAILS=$((FAILS + 1))
        fi
    fi
else
    # ── Worker box: reachability is proven by ssh; report state ──────────
    if cd "$HOME/src/pdfs-to-epub" 2>/dev/null; then
        echo "  PASS  checkout present at ~/src/pdfs-to-epub"
        echo "  INFO  at: $(git log --oneline -1 2>/dev/null || echo 'unknown')"
    else
        echo "  WARN  no checkout at ~/src/pdfs-to-epub"
    fi
    RUNNING="$(pgrep -fl 'pdfs_to_epub.cli|surya_ocr' 2>/dev/null | head -2)"
    if [[ -n "$RUNNING" ]]; then
        echo "  INFO  running: $RUNNING"
    else
        echo "  INFO  no conversion processes running"
    fi
fi

echo "  machine total: $FAILS failure(s)"
exit "$((FAILS > 0 ? 1 : 0))"
REMOTE
    } > "$remote"

    if ! ssh -o ConnectTimeout=10 "$machine" bash -s < "$remote"; then
        OVERALL=1
    fi
    rm -f "$remote"
done

# ── Optional full verification sweep ───────────────────────────────────────
if [[ "$VERIFY" == "1" ]]; then
    if [[ -x "$SCRIPT_DIR/verify-fleet.sh" ]]; then
        echo "=== verify-fleet ==="
        "$SCRIPT_DIR/verify-fleet.sh" "${MACHINES[@]}" || OVERALL=1
    else
        echo "WARN  verify-fleet.sh not found next to this script — skipping --verify"
    fi
fi

exit "$OVERALL"