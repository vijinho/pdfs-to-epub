#!/usr/bin/env bash
# launch-gui.sh — Wrapper to launch the PDF → EPUB desktop GUI.
#
# Auto-detects the environment and fixes what it can (creates the conda
# env, installs python deps). Flags: --check (only report), --no-install
# (report only, never install), --no-auto (same as --no-install for the GUI).
# At most one enforce flag may be passed. Everything after "--" is forwarded
# to the GUI. All other flags and positional arguments are treated as CLI
# args (roadmap 23): the GUI ignores argv, so they are fed to
# pdfs_to_epub/gui_bridge.py, which merge-writes the mappable ones
# (--dpi, --parallel, --ocr-backend, --lang, --calibre, --strict-epub,
# --window, output dir) into settings.yml before the GUI launches;
# unmappable ones warn once and are ignored.
#
# Usage:
#   ./launch-gui.sh [--check | --no-install] [cli args] [-- <gui args>]

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Shared env helpers (scripts/lib/env.sh — the same stanzas the CLI shim
# uses): NVIDIA backend fallback.
# shellcheck source=scripts/lib/env.sh
source "$SCRIPT_DIR/scripts/lib/env.sh"
env_nvidia_backend_fallback

# Split enforce flags, GUI args (after "--"), and CLI args (everything else).
# CLI args go to the settings bridge below — the GUI ignores argv, so
# settings.yml is the only channel that reaches it (roadmap 23).
ENFORCE_ARGS=()
GUI_ARGS=()
BRIDGE_ARGS=()
while [[ $# -gt 0 ]]; do
    case "$1" in
        --check|--no-install|--no-auto) ENFORCE_ARGS+=("$1"); shift ;;
        --) shift; GUI_ARGS=("$@"); break ;;
        *) BRIDGE_ARGS+=("$1"); shift ;;
    esac
done

if [[ "${#ENFORCE_ARGS[@]}" -gt 1 ]]; then
    echo "Error: pass at most one enforce flag (--check | --no-install | --no-auto), got: ${ENFORCE_ARGS[*]}" >&2
    exit 2
fi

# CLI-args → settings.yml bridge (roadmap 23). Best-effort: the GUI launches
# regardless of the bridge outcome (`|| true`). Needs an env python with
# pyyaml, so callers pass the resolved interpreter; PYTHONPATH makes the
# package importable from this checkout regardless of cwd.
run_cli_bridge() {
    local py="$1"; shift
    [[ "$#" -eq 0 ]] && return 0
    PYTHONPATH="$SCRIPT_DIR${PYTHONPATH:+:$PYTHONPATH}" "$py" -m pdfs_to_epub.gui_bridge "$@" || true
}

if [[ "${#ENFORCE_ARGS[@]}" -gt 0 ]]; then
    case "${ENFORCE_ARGS[0]}" in
        --no-auto) ENFORCE_ARGS=("--no-install") ;;
    esac
    if [[ "${ENFORCE_ARGS[0]}" == "--check" ]]; then
        # Report only (never installs): env report, then a tool-probe probe.
        bash "$SCRIPT_DIR/scripts/ensure-env.sh" --check || true
        # Resolve the env python for the probe (shared env scan — same
        # pdfs-to-epub layout as the launch path; the probe never installs
        # and never launches).
        env_all_env_python
        CHECK_PY="$ALL_ENV_PY"
        # .venv is a last resort: only use it if it actually works (a broken venv
        # with dangling bin/python, e.g. a stale symlink on macOS, must not be probed)
        if [[ -z "$CHECK_PY" && -x "$SCRIPT_DIR/.venv/bin/python" ]] \
           && "$SCRIPT_DIR/.venv/bin/python" -c "import sys" &>/dev/null; then
            CHECK_PY="$SCRIPT_DIR/.venv/bin/python"
        fi
        [[ -z "$CHECK_PY" ]] && CHECK_PY="python3"
        PYTHONPATH="$SCRIPT_DIR${PYTHONPATH:+:$PYTHONPATH}" exec "$CHECK_PY" -m pdfs_to_epub.cli --check
    fi
    exec bash "$SCRIPT_DIR/scripts/ensure-env.sh" "${ENFORCE_ARGS[@]}"
fi

# Prefer the all-backends conda env (the pdfs-to-epub env)
env_all_env_python
if [[ -n "$ALL_ENV_PY" ]]; then
    run_cli_bridge "$ALL_ENV_PY" ${BRIDGE_ARGS[@]+"${BRIDGE_ARGS[@]}"}
    export PYTHONPATH="$SCRIPT_DIR${PYTHONPATH:+:$PYTHONPATH}"
    # Empty-array-safe expansion — bash < 4.4 + set -u treats "${GUI_ARGS[@]}"
    # as unbound when the array is empty (B28).
    exec "$ALL_ENV_PY" "$SCRIPT_DIR/pdfs-to-epub-gui.py" ${GUI_ARGS[@]+"${GUI_ARGS[@]}"}
fi

if ! ENV_PY="$(bash "$SCRIPT_DIR/scripts/ensure-env.sh" "${ENFORCE_ARGS[@]}")"; then
    echo "Environment check failed — GUI not launched. Run './launch-gui.sh --no-install' for guidance." >&2
    exit 1
fi

if [[ -z "$ENV_PY" ]]; then
    echo "Environment check failed — GUI not launched." >&2
    exit 1
fi

export CONDA_ENV=pdfs-to-epub
run_cli_bridge "$ENV_PY" ${BRIDGE_ARGS[@]+"${BRIDGE_ARGS[@]}"}
# Empty-array-safe expansion (B28 — see the fast path above).
exec "$ENV_PY" "$SCRIPT_DIR/pdfs-to-epub-gui.py" ${GUI_ARGS[@]+"${GUI_ARGS[@]}"}
