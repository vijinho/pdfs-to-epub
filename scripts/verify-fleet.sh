#!/usr/bin/env bash
# verify-fleet.sh — the remote-machine verification sweep as a script (roadmap 30).
#
# Codifies docs/testing.md §Remote machine verification: per ssh alias
# (k12, m1pro, macmini) — pull --ff-only with machine-record conflict
# handling, gates, CLI smoke, GUI smoke, one e2e conversion, cleanup. The
# 2026-12-28 manual sweep found the session's only real bug this way; this
# makes the sweep cheap enough to run after every release.
#
# Papercuts baked in as requirements (2026-12-28 session):
#   - explicit `git fetch --tags` before the pull — `--ff-only` pulls do not
#     reliably carry tags after releases;
#   - `export PATH="$HOME/.local/bin:$PATH"` on the remote shell first —
#     non-interactive ssh misses it → false pandoc drift (and the
#     pandoc-dependent integration test would skip silently);
#   - machine-record conflict handling: environment.lock / benchmarks/
#     history.jsonl can carry uncommitted machine records (docs/
#     environment-locking.md §Machine records — the committed lock is the
#     canonical snapshot). Locally-modified records are stashed so the
#     ff-only pull lands, then restored; a record that conflicts upstream
#     stays stashed and is reported, never silently dropped.
#
# Usage:
#   scripts/verify-fleet.sh              # every fleet alias
#   scripts/verify-fleet.sh k12 m1pro    # a subset
#
# Exit: 0 = every step on every machine passed; 1 = any step failed.

set -euo pipefail

FLEET=(k12 m1 m1pro macmini)   # ssh aliases (docs/testing.md §Remote machine verification)

if [[ $# -gt 0 ]]; then
    MACHINES=("$@")
else
    MACHINES=("${FLEET[@]}")
fi

OVERALL=0
for machine in "${MACHINES[@]}"; do
    echo "=== $machine ==="
    # One ssh session per machine, script fed via stdin (quoted heredoc —
    # nothing expands locally; fleet constants are defined inside). The
    # remote script does NOT use `set -e`: every step runs and is reported,
    # so one failure never hides the rest.
    if ! ssh "$machine" bash -s <<'REMOTE'
set -uo pipefail

REPO_REL="src/pdfs-to-epub"                 # checkout path under $HOME (testing.md)
SAMPLE="ONKYO_A-9030_datasheet_EN.pdf"      # fleet-convention sample (testing.md)

# Papercut first: non-interactive ssh misses ~/.local/bin → false pandoc
# drift (and the pandoc-dependent integration test would skip silently).
export PATH="$HOME/.local/bin:$PATH"

cd "$HOME/$REPO_REL" 2>/dev/null || {
    echo "  FAIL  cd: no checkout at ~/$REPO_REL"
    exit 1
}

FAILS=0
step() {
    # Run a named step; report PASS/FAIL and count failures. Output is
    # shown on failure (tail) so the sweep is diagnosable from one log.
    local desc="$1"; shift
    local out
    if out="$("$@" 2>&1)"; then
        echo "  PASS  $desc"
    else
        echo "  FAIL  $desc"
        printf '%s\n' "$out" | tail -5 | sed 's/^/        /'
        FAILS=$((FAILS + 1))
    fi
}

# ── 1. Pull, with machine-record conflict handling ──────────────────────
# environment.lock and benchmarks/history.jsonl can carry uncommitted
# machine records; the committed lock is canonical (environment-locking.md
# §Machine records). Stash them so the ff-only pull lands, then restore.
RECORDS=(environment.lock benchmarks/history.jsonl)
DIRTY=()
for f in "${RECORDS[@]}"; do
    [[ -n "$(git status --porcelain -- "$f" 2>/dev/null)" ]] && DIRTY+=("$f")
done
STASHED=0
if [[ ${#DIRTY[@]} -gt 0 ]]; then
    git stash push -m "verify-fleet: machine records" -- "${DIRTY[@]}" >/dev/null 2>&1 && STASHED=1
fi

step "git fetch --tags"   git fetch --tags
step "git pull --ff-only" git pull --ff-only

if [[ "$STASHED" == "1" ]]; then
    if git stash pop >/dev/null 2>&1; then
        echo "  PASS  machine records restored (${DIRTY[*]})"
    else
        echo "  WARN  machine records conflict upstream — kept in stash (${DIRTY[*]})"
        echo "        resolve per docs/environment-locking.md §Machine records"
    fi
fi

# ── 2. Gates ────────────────────────────────────────────────────────────
# Hermetic suite (offscreen Qt, no GPU/conda needed); ruff/mypy where the
# test venv carries them. QT_QPA_PLATFORM=offscreen pins the GUI tests the
# same way the local runs do.
step "pytest tests/" env QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest tests/ -q
[[ -x .venv/bin/ruff ]] && step "ruff check ." .venv/bin/ruff check .
[[ -x .venv/bin/mypy ]] && step "mypy ." .venv/bin/mypy .
# --verify: informational, never a sweep gate — on non-snapshot machines
# the committed lock (the canonical snapshot from the known-good machine)
# legitimately reports machine-record drift (python version, GPU — docs/
# environment-locking.md §Machine records). The report surfaces drift for a
# human; the suite/smoke/e2e steps are the gates. The PATH papercut above
# keeps its output honest (no false pandoc drift from a missing
# ~/.local/bin).
VERIFY_OUT="$(./pdfs-to-epub.sh --verify 2>&1)" && VERIFY_RC=0 || VERIFY_RC=$?
case "$VERIFY_RC" in
    0) echo "  PASS  --verify (match)" ;;
    *) echo "  INFO  --verify (rc=$VERIFY_RC — drift reported, not gated)"
       printf '%s\n' "$VERIFY_OUT" | tail -4 | sed 's/^/        /' ;;
esac

# ── 3. CLI smoke ────────────────────────────────────────────────────────
step "cli --version"       ./pdfs-to-epub.sh --version
step "cli --check"         ./pdfs-to-epub.sh --check
step "cli --list-backends" ./pdfs-to-epub.sh --list-backends

# ── 4. GUI smoke ────────────────────────────────────────────────────────
step "gui --check" ./launch-gui.sh --check
# Live probe: start the GUI, confirm it stays alive, kill it, confirm no
# orphan (docs/testing.md §Remote machine verification step 4). Offscreen
# pins it headless over ssh — a machine without a console display session
# cannot show the GUI, and offscreen still proves the launch path (env
# resolution, GUI construction, event loop); the display-specific part
# stays in the manual checklist. The launcher exec's the GUI, so $! is the
# GUI process itself.
QT_QPA_PLATFORM=offscreen ./launch-gui.sh >/dev/null 2>&1 &
GUI_PID=$!
sleep 6
if kill -0 "$GUI_PID" 2>/dev/null; then
    echo "  PASS  gui live probe (alive after 6s)"
    kill "$GUI_PID" 2>/dev/null || true
    wait "$GUI_PID" 2>/dev/null || true
    sleep 2
    if pgrep -f "pdfs-to-epub-gui" >/dev/null 2>&1; then
        echo "  FAIL  gui orphan after kill"
        FAILS=$((FAILS + 1))
    else
        echo "  PASS  gui no orphan after kill"
    fi
else
    # Offscreen: the GUI must start regardless of display — not staying
    # alive is a real finding (env resolution or GUI construction failed).
    echo "  FAIL  gui live probe — did not stay alive (offscreen)"
    FAILS=$((FAILS + 1))
fi

# ── 5. End-to-end: one sample PDF, staged into a scratch dir ───────────
# samples/ holds flat PDFs and the CLI takes a source directory (the
# CHANGELOG v3.4.0 lesson), so one PDF is staged into a scratch dir;
# rc + converted/failed/epub_failures checked, EPUB existence asserted.
# With an explicit output dir the EPUB lands at <out>/<stem>/<stem>.epub
# (paths.epub_path_for).
# Stage under $HOME, NOT mktemp's default: on macOS that is /var/folders/...
# which resolves under /var — a SYSTEM_DIR (pipeline.SYSTEM_DIRS) — so the
# CLI refuses the output directory (m1pro/macmini finding, 2026-12-28).
STAGE="$(mktemp -d "$HOME/.verify-fleet.XXXXXX")"
trap 'rm -rf "$STAGE"' EXIT
if cp "samples/$SAMPLE" "$STAGE/" 2>/dev/null; then
    E2E_JSON="$STAGE/result.json"
    ./pdfs-to-epub.sh --pages 1-2 --window off --json \
        "$STAGE/$SAMPLE" "$STAGE/out" >"$E2E_JSON" 2>"$STAGE/err.log" \
        && E2E_RUN=0 || E2E_RUN=$?
    if [[ "$E2E_RUN" != "0" ]]; then
        echo "  FAIL  e2e conversion (rc=$E2E_RUN)"
        tail -5 "$STAGE/err.log" | sed 's/^/        /'
        FAILS=$((FAILS + 1))
    elif python3 - "$E2E_JSON" <<'PYCHECK'
# Stdlib-only check of the JSON summary (cli.py emits converted/failed/
# epub_failures); a non-zero exit fails the step.
import json, sys
data = json.load(open(sys.argv[1]))
assert data["converted"] == 1, data
assert data["failed"] == 0, data
assert data["epub_failures"] == 0, data
PYCHECK
    then
        echo "  PASS  e2e conversion (rc=0, 1 converted, 0 failed, 0 epub_failures)"
        if find "$STAGE/out" -name '*.epub' -print -quit | grep -q .; then
            echo "  PASS  e2e EPUB exists"
        else
            echo "  FAIL  e2e EPUB missing"
            FAILS=$((FAILS + 1))
        fi
    else
        echo "  FAIL  e2e JSON summary (converted/failed/epub_failures)"
        FAILS=$((FAILS + 1))
    fi
else
    echo "  FAIL  e2e: samples/$SAMPLE not present"
    FAILS=$((FAILS + 1))
fi

echo "  machine total: $FAILS failure(s)"
exit "$((FAILS > 0 ? 1 : 0))"
REMOTE
    then
        OVERALL=1
    fi
done

exit "$OVERALL"