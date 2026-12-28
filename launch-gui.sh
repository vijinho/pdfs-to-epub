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

# If the backend is not pinned, surya auto-detects: NVIDIA -> vllm (docker).
# If docker is absent or the NVIDIA container toolkit is removed
# (no `nvidia-ctk`), vllm cannot start — fall back to the llamacpp backend.
if [[ -z "${SURYA_INFERENCE_BACKEND:-}" ]]; then
    if [[ -e /dev/nvidia0 || -e /proc/driver/nvidia/version ]]; then
        if ! command -v docker >/dev/null 2>&1 || ! command -v nvidia-ctk >/dev/null 2>&1; then
            export SURYA_INFERENCE_BACKEND=llamacpp
        fi
    fi
fi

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
        # Resolve the env python for the probe (same pdfs-to-epub layout
        # as the launch path; the probe never installs and never launches).
        CHECK_PY=""
        _CONDA_BASE_FROM_CMD="$(conda info --base 2>/dev/null || true)"
        for prefix in ${_CONDA_BASE_FROM_CMD:+$_CONDA_BASE_FROM_CMD} "$HOME/miniconda3" "$HOME/anaconda3" "$HOME/miniforge3" "$HOME/mambaforge" "$HOME/.conda"; do
            if [[ -x "$prefix/envs/pdfs-to-epub/bin/python3" ]]; then CHECK_PY="$prefix/envs/pdfs-to-epub/bin/python3"; break; fi
        done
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
ALL_ENV_PY=""
CONDA_BASE_CANDS=""
_CONDA_BASE_FROM_CMD="$(conda info --base 2>/dev/null || true)"
[[ -n "$_CONDA_BASE_FROM_CMD" ]] && CONDA_BASE_CANDS="$_CONDA_BASE_FROM_CMD"
for prefix in "$HOME/miniconda3" "$HOME/anaconda3" "$HOME/miniforge3" "$HOME/mambaforge" "$HOME/.conda"; do
    [[ -x "$prefix/envs/pdfs-to-epub/bin/python3" ]] && CONDA_BASE_CANDS="$CONDA_BASE_CANDS $prefix"
done
for prefix in $CONDA_BASE_CANDS; do
    if [[ -x "$prefix/envs/pdfs-to-epub/bin/python3" ]]; then
        ALL_ENV_PY="$prefix/envs/pdfs-to-epub/bin/python3"
        break
    fi
done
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
