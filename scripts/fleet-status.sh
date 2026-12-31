#!/usr/bin/env bash
# fleet-status.sh — aggregated fleet status, read-only (roadmap 93).
#
# One aggregated status view per host — the watch-tick re-probe rule
# (docs/fleet-handoff.md §2) as a script: per host, CLI liveness (+ CPU),
# checkout head vs origin/main, the latest [HEARTBEAT] progress line + the
# newest per-book activity line, the .progress.json status counts, and the
# EPUB count under the output dir (copy-back readiness). Read-only: never
# pulls, never restarts — fleet-sync.sh owns updates, verify-fleet.sh owns
# verification; this is the status view item 94's watchdog consumes.
#
# Output is human-readable AND machine-parseable: one block per host
# ("=== <alias> ===") of KEY=VALUE lines, plus a final SUMMARY block with
# one line per host. Keys absent when the host has no log/output configured
# (an idle spare like m1) or the file is missing.
#
# Usage:
#   scripts/fleet-status.sh              # every fleet alias
#   scripts/fleet-status.sh k12 macmini  # a subset of aliases
#
# Config via env (same pattern as fleet-sync.sh — defaults are this
# project's fleet; override for yours):
#   FLEET_STATUS_HOSTS       space-separated ssh aliases (default: the fleet)
#   FLEET_STATUS_REPO        remote checkout path (default: ~/src/pdfs-to-epub;
#                            a leading tilde expands on the remote host, so
#                            macOS and Linux fleets both resolve)
#   FLEET_STATUS_TIMEOUT     ssh ConnectTimeout seconds (default: 10)
#   FLEET_STATUS_LOG_<alias> per-host log path (default: the §2 role's log)
#   FLEET_STATUS_OUT_<alias> per-host output dir (default: the §2 role's
#                            output; an unknown alias gets neither → the
#                            report carries CLI + git only)
#
# Report keys per host (a host always reports CLI_* and GIT_*):
#   CLI_PID / CLI_SINCE / CLI_PCPU   CLI_PID=none when no CLI runs
#                                    (multiple lines when >1 CLI matches;
#                                    CLI_PCPU is the lifetime-average CPU —
#                                    ps semantics — a near-zero value on a
#                                    long-running CLI is the stall signal)
#   GIT_HEAD / BRANCH / GIT_DRIFT / GIT_BEHIND / GIT_AHEAD / GIT_CLASS
#   HEARTBEAT      the newest [HEARTBEAT] line minus its tag (roadmap 65 —
#                  emitted at most every 10 min, so a stale line on a
#                  healthy run is normal; judge by CLI_PCPU + LOG_MTIME)
#   LAST_ACTIVITY  the newest per-book log line (terminal markers or the
#                  quality-flag lines, which name the book being processed)
#   LOG_MTIME      log mtime as epoch seconds (the §2 stall signal; GNU
#                  stat -c / BSD stat -f both covered)
#   PROGRESS       tracked/done/failed/retries-exhausted/abandoned/deferred
#                  counts from .progress.json (missing → "none", corrupt →
#                  "unreadable" — never a hard gate; deferred = roadmap 98
#                  server-health deferrals — DEFERRED lines in a log tail are
#                  a §2 watch-rule violation: the server is unhealthy)
#   EPUBS / OUTPUT EPUB count under the output dir (symlinked output dirs
#                  are followed — k12's ~/k12-share) and the dir itself
#
# The log tail is bounded to the last 2000 lines so a huge log never slows
# the probe. The EPUB count walks the whole output tree (mirrored folders)
# — seconds on a 5k-book corpus, fine for a 30-minute tick.
#
# Exit: 0 = every host reachable, reported, and up to date with origin/main;
# 1 = any host unreachable (a sleeping spare reports UNREACHABLE — expected,
# not an alarm by itself; the watchdog decides escalation), drifted
# (behind/ahead, or unknown), or its report failed.

set -euo pipefail

FLEET=(k12 m1 m1pro macmini)   # ssh aliases — same fleet as fleet-sync.sh

# ── Configuration (env-overridable; no secrets, no IPs — docs/security.md) ──
HOSTS="${FLEET_STATUS_HOSTS:-${FLEET[*]}}"
REPO="${FLEET_STATUS_REPO:-~/src/pdfs-to-epub}"
SSH_TIMEOUT="${FLEET_STATUS_TIMEOUT:-10}"

# Per-host default log/output paths — the fleet roles of
# docs/fleet-handoff.md §2. Tildes stay literal (the remote bash expands
# them in the assignment — same rule as REPO above); absolute paths are
# host-specific by nature. An unknown alias gets no defaults → CLI + git
# only (the idle-spare shape, like m1).
default_log() {
    case "$1" in
        macmini) echo "~/calibre-conversion.log" ;;
        k12)     echo "~/k12-share.log" ;;
        m1pro)   echo "~/samisdat-ocr.log" ;;
        *)       echo "" ;;
    esac
}
default_out() {
    case "$1" in
        macmini) echo "/Volumes/m1ssd/calibre-epubs" ;;
        k12)     echo "~/k12-share" ;;
        m1pro)   echo "/Users/vijay/samisdat-ocr-out" ;;
        *)       echo "" ;;
    esac
}

MACHINES=("$@")
[[ ${#MACHINES[@]} -gt 0 ]] || read -r -a MACHINES <<< "$HOSTS"

OVERALL=0
SUMMARY=()
for machine in "${MACHINES[@]}"; do
    echo "=== $machine ==="

    # Per-host overrides via indirect expansion. eval (not ${!var:-}) so
    # bash 3.2 (macOS local runs) behaves identically; the alias is a single
    # token (space-separated HOSTS list), so the eval target is safe.
    log_var="FLEET_STATUS_LOG_${machine}"
    out_var="FLEET_STATUS_OUT_${machine}"
    LOG=""
    OUT=""
    eval "LOG=\${$log_var:-}"
    eval "OUT=\${$out_var:-}"
    [[ -n "$LOG" ]] || LOG="$(default_log "$machine")"
    [[ -n "$OUT" ]] || OUT="$(default_out "$machine")"

    # Build the remote script locally (the fleet-sync.sh pattern): a config
    # preamble through %s (a leading tilde must survive to the remote bash —
    # %q would escape it) plus a quoted-heredoc body. The remote script does
    # NOT use `set -e`: every section runs and is reported, so one failure
    # never hides the rest.
    remote="$(mktemp)"
    {
        printf 'REPO=%s\nLOG=%s\nOUT=%s\n' "$REPO" "$LOG" "$OUT"
        cat <<'REMOTE'
set -uo pipefail

# ── 1. Checkout head vs origin/main (the §2 re-probe rule, as git) ─────────
# Best-effort fetch: a stale ref still compares (fleet-sync.sh precedent).
if cd "$REPO" 2>/dev/null; then
    git fetch --quiet origin 2>/dev/null || true
    HEAD_ONELINE="$(git log --oneline -1 2>/dev/null || echo '?')"
    BRANCH="$(git branch --show-current 2>/dev/null || true)"
    [[ -n "$BRANCH" ]] || BRANCH="(detached)"
    REMOTE_REF="$(git rev-parse origin/main 2>/dev/null || echo '')"
    LOCAL_REF="$(git rev-parse HEAD 2>/dev/null || echo '')"
    if [[ -z "$REMOTE_REF" ]]; then
        echo "GIT_HEAD=$HEAD_ONELINE"
        echo "BRANCH=$BRANCH"
        echo "GIT_DRIFT=unknown (no origin/main)"
        echo "GIT_BEHIND=?"
        echo "GIT_AHEAD=?"
    elif [[ "$LOCAL_REF" == "$REMOTE_REF" ]]; then
        echo "GIT_HEAD=$HEAD_ONELINE"
        echo "BRANCH=$BRANCH"
        echo "GIT_DRIFT=up-to-date"
        echo "GIT_BEHIND=0"
        echo "GIT_AHEAD=0"
    else
        BEHIND="$(git rev-list --count HEAD..origin/main 2>/dev/null || echo '?')"
        AHEAD="$(git rev-list --count origin/main..HEAD 2>/dev/null || echo '?')"
        # Classify the gap: runtime code (pdfs_to_epub/ or the dependency
        # lock) needs attention; docs-only drift is cosmetic (fleet-sync.sh).
        CODE="$(git diff --name-only HEAD..origin/main -- pdfs_to_epub/ environment.lock 2>/dev/null | wc -l | tr -d ' ')"
        CLASS="docs-only"
        [[ "$CODE" -gt 0 ]] && CLASS="code ($CODE file(s))"
        echo "GIT_HEAD=$HEAD_ONELINE"
        echo "BRANCH=$BRANCH"
        echo "GIT_DRIFT=$BEHIND behind, $AHEAD ahead"
        echo "GIT_BEHIND=$BEHIND"
        echo "GIT_AHEAD=$AHEAD"
        echo "GIT_CLASS=$CLASS"
    fi
else
    echo "GIT_HEAD=none (no checkout at $REPO)"
    echo "BRANCH="
    echo "GIT_BEHIND=?"
    echo "GIT_AHEAD=?"
fi

# ── 2. Running CLI (the §2 re-probe rule, as pgrep) ────────────────────────
# Same pattern as fleet-sync.sh (verified 2026-12-30): 'pdfs_to_epub[.]cli'
# matches the `-m pdfs_to_epub.cli` invocations; keep-alives / multiprocessing
# children match only via the conda env path and are excluded. CLI_PCPU is
# the worker-activity signal the §2 watch rules ask for — health by CPU and
# log mtime, never by log silence alone.
CLI_PIDS="$(pgrep -f 'pdfs_to_epub[.]cli' 2>/dev/null || true)"
if [[ -n "$CLI_PIDS" ]]; then
    for pid in $CLI_PIDS; do
        START="$(ps -o lstart= -p "$pid" 2>/dev/null | sed 's/^ *//; s/ *$//' || true)"
        PCPU="$(ps -o pcpu= -p "$pid" 2>/dev/null | sed 's/^ *//; s/ *$//' || echo '?')"
        echo "CLI_PID=$pid"
        echo "CLI_SINCE=${START:-unknown}"
        echo "CLI_PCPU=${PCPU:-?}"
    done
else
    echo "CLI_PID=none"
fi

# ── 3. Log-derived live status (bounded tail — a huge log never slows the
# probe). The heartbeat is the roadmap-65 progress line; LAST_ACTIVITY is
# the newest per-book line (terminal markers or the quality-flag lines,
# which name the book being processed). LOG_MTIME is the §2 stall signal
# (GNU stat -c / BSD stat -f — the || chain covers both).
if [[ -n "$LOG" && -f "$LOG" ]]; then
    TAIL="$(tail -n 2000 "$LOG" 2>/dev/null || true)"
    HB="$(grep -F '[HEARTBEAT]' <<<"$TAIL" | tail -1 || true)"
    if [[ -n "$HB" ]]; then
        HB="${HB#\[HEARTBEAT\]}"          # strip the tag — the value is the
        echo "HEARTBEAT=${HB# }"          # progress line minus the prefix
    fi
    LA="$(grep -E '\[CONVERT\]|\[WARN\]|\[ABANDONED\]|\[SKIPPED\]|\[EPUB-REBUILD\]|Agreement re-OCR flag|Book quality flag' <<<"$TAIL" | tail -1 || true)"
    [[ -n "$LA" ]] && echo "LAST_ACTIVITY=$LA"
    MT="$(stat -c %Y "$LOG" 2>/dev/null || stat -f %m "$LOG" 2>/dev/null || echo '')"
    echo "LOG_MTIME=${MT:-unknown}"
fi

# ── 4. Progress counts + EPUB count (copy-back readiness) ──────────────────
# .progress.json is the status owner (progress.py layout — the pdfs section
# carries done/failed/retries-exhausted/abandoned/pending). The python parse
# is stdlib-only and guarded: missing → "none", corrupt → "unreadable" (the
# never-a-hard-gate convention). EPUBS counts the deliverables under the
# output dir — the copy-back source (k12/m1pro → macmini); macmini's own
# count is the corpus total. -H follows a symlinked output dir (k12's
# ~/k12-share is a symlink — find would otherwise not descend into it).
if [[ -n "$OUT" && -d "$OUT" ]]; then
    PROG="$OUT/.progress.json"
    if [[ -f "$PROG" ]]; then
        python3 - "$PROG" <<'PY' 2>/dev/null || echo "PROGRESS=unreadable"
import json
import sys

try:
    with open(sys.argv[1]) as fh:
        data = json.load(fh)
except Exception:
    sys.exit(1)
pdfs = data.get("pdfs", {})
counts = {}
for status in pdfs.values():
    counts[status] = counts.get(status, 0) + 1
print(
    "PROGRESS=tracked={t} done={d} failed={f} "
    "retries-exhausted={r} abandoned={a} deferred={df}".format(
        t=len(pdfs),
        d=counts.get("done", 0),
        f=counts.get("failed", 0),
        r=counts.get("retries-exhausted", 0),
        a=counts.get("abandoned", 0),
        df=counts.get("deferred", 0),
    )
)
PY
    else
        echo "PROGRESS=none (no .progress.json in $OUT)"
    fi
    EPUBS="$(find -H "$OUT" -name '*.epub' -type f 2>/dev/null | wc -l | tr -d ' ')"
    echo "EPUBS=$EPUBS"
    echo "OUTPUT=$OUT"
fi
REMOTE
    } > "$remote"

    # The remote body always exits 0 (report-only): a non-zero ssh status
    # means the transport failed (sleeping host, network, auth) — the only
    # failure mode. Drift is decided locally from the reported keys, so a
    # drifted host is reported in full AND fails the exit.
    if report="$(ssh -o ConnectTimeout="$SSH_TIMEOUT" "$machine" bash -s < "$remote" 2>&1)"; then
        printf '%s\n' "$report"
        # || true on each pipeline: pipefail + head's early close must not
        # trip set -e on the local side (a missing key reads as "?").
        behind="$(grep '^GIT_BEHIND=' <<<"$report" | head -1 | cut -d= -f2- || true)"
        ahead="$(grep '^GIT_AHEAD=' <<<"$report" | head -1 | cut -d= -f2- || true)"
        cli="$(grep '^CLI_PID=' <<<"$report" | head -1 | cut -d= -f2- || true)"
        drift="$(grep '^GIT_DRIFT=' <<<"$report" | head -1 | cut -d= -f2- || true)"
        progress="$(grep '^PROGRESS=' <<<"$report" | head -1 | cut -d= -f2- || true)"
        SUMMARY+=("$machine  cli=${cli:-?}  git=${drift:-?}  ${progress:-progress=n/a}")
        if [[ "$behind" != "0" || "$ahead" != "0" ]]; then
            OVERALL=1
        fi
    else
        echo "  UNREACHABLE  ssh failed (sleeping host? network?)"
        SUMMARY+=("$machine  UNREACHABLE")
        OVERALL=1
    fi
    rm -f "$remote"
done

if [[ ${#SUMMARY[@]} -gt 0 ]]; then
    echo ""
    echo "=== SUMMARY ==="
    for line in "${SUMMARY[@]}"; do
        echo "  $line"
    done
fi

exit "$OVERALL"