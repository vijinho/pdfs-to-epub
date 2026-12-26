#!/usr/bin/env bash
# launch-gui.sh — Wrapper to launch the PDF → EPUB desktop GUI.
#
# Auto-detects the environment and fixes what it can (creates the conda
# env, installs python deps). Flags: --check (only report), --no-install
# (report only, never install), --no-auto (same as --no-install for the GUI).
#
# Usage:
#   ./launch-gui.sh [--check | --no-install] [-- <gui args>]

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Split our flags from GUI args
ENFORCE_ARGS=()
GUI_ARGS=()
while [[ $# -gt 0 ]]; do
    case "$1" in
        --check|--no-install|--no-auto) ENFORCE_ARGS+=("$1"); shift ;;
        --) shift; GUI_ARGS=("$@"); break ;;
        *) GUI_ARGS=("$@"); break ;;
    esac
done

if [[ "${#ENFORCE_ARGS[@]}" -gt 0 ]]; then
    case " ${ENFORCE_ARGS[*]} " in
        *--no-auto*) ENFORCE_ARGS=("${ENFORCE_ARGS[@]/--no-auto/--no-install}") ;;
    esac
fi

for a in "${ENFORCE_ARGS[@]}"; do
    case "$a" in
        --check|--no-install|--no-auto)
            exec bash "$SCRIPT_DIR/scripts/ensure-env.sh" "${ENFORCE_ARGS[@]}"
            ;;
    esac
done

# Prefer the all-backends conda env (surya + easyocr + unlimited_ocr in one env)
ALL_ENV_PY=""
for prefix in "$HOME/miniconda3" "$HOME/anaconda3" "$HOME/miniforge3" "$HOME/mambaforge" "$HOME/.conda"; do
    if [[ -x "$prefix/envs/pdfs-to-epub/bin/python3" ]]; then
        ALL_ENV_PY="$prefix/envs/pdfs-to-epub/bin/python3"
        break
    fi
done
if [[ -n "$ALL_ENV_PY" ]]; then
    export PYTHONPATH="$SCRIPT_DIR${PYTHONPATH:+:$PYTHONPATH}"
    exec "$ALL_ENV_PY" "$SCRIPT_DIR/pdfs-to-epub-gui.py" "${GUI_ARGS[@]}"
fi

if ! ENV_PY="$(bash "$SCRIPT_DIR/scripts/ensure-env.sh" "${ENFORCE_ARGS[@]}")"; then
    echo "Environment check failed — GUI not launched. Run './launch-gui.sh --no-install' for guidance." >&2
    exit 1
fi

if [[ -z "$ENV_PY" ]]; then
    echo "Environment check failed — GUI not launched." >&2
    exit 1
fi

# unlimited_ocr runs on the project .venv (ROCm torch), not the conda env.
# Check the user's settings.yml for the configured backend and prefer .venv.
if [[ -f "$SCRIPT_DIR/.venv/bin/python" ]]; then
    backend="$(PYTHONPATH="$SCRIPT_DIR${PYTHONPATH:+:$PYTHONPATH}" "$SCRIPT_DIR/.venv/bin/python" -c "
try:
    from pdfs_to_epub.settings import load_settings
    print(load_settings().get('ocr_backend', 'surya'))
except Exception:
    print('surya')
" 2>/dev/null)"
    if [[ "$backend" == "unlimited_ocr" ]]; then
        export PYTHONPATH="$SCRIPT_DIR${PYTHONPATH:+:$PYTHONPATH}"
        exec "$SCRIPT_DIR/.venv/bin/python" "$SCRIPT_DIR/pdfs-to-epub-gui.py" "${GUI_ARGS[@]}"
    fi
fi

export CONDA_ENV=surya
exec "$ENV_PY" "$SCRIPT_DIR/pdfs-to-epub-gui.py" "${GUI_ARGS[@]}"
