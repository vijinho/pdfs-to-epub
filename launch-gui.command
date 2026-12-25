#!/usr/bin/env bash
# launch-gui.sh — Wrapper to launch the PDF → EPUB desktop GUI.
#
# Activates the "markerpdf" conda env (if present) so marker_single is on PATH,
# then execs the env's python (falling back to python3) against the GUI.
#
# Usage:
#   ./launch-gui.sh

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONDA_ENV="markerpdf"

# Locate conda.sh
CONDA_SH=""
for candidate in \
    "$HOME/miniconda3/etc/profile.d/conda.sh" \
    "$HOME/anaconda3/etc/profile.d/conda.sh" \
    "$HOME/miniforge3/etc/profile.d/conda.sh" \
    "$HOME/mambaforge/etc/profile.d/conda.sh" \
    "$HOME/.conda/etc/profile.d/conda.sh"; do
    if [[ -f "$candidate" ]]; then
        CONDA_SH="$candidate"
        break
    fi
done

if [[ -z "$CONDA_SH" ]] && command -v conda &>/dev/null; then
    CONDA_SH="$(conda info --base 2>/dev/null)/etc/profile.d/conda.sh"
fi

# Resolve the env's python (explicit); fall back to python3 after activation.
ENV_PY=""
if [[ -n "$CONDA_SH" && -f "$CONDA_SH" ]]; then
    # shellcheck disable=SC1090
    source "$CONDA_SH"
    if conda activate "$CONDA_ENV" 2>/dev/null; then
        echo "Activated conda env '$CONDA_ENV'."
        # Resolve the env's python from CONDA_PREFIX
        if [[ -n "${CONDA_PREFIX:-}" && -x "$CONDA_PREFIX/bin/python3" ]]; then
            ENV_PY="$CONDA_PREFIX/bin/python3"
        fi
    else
        echo "WARNING: could not activate conda env '$CONDA_ENV' — continuing anyway." >&2
    fi
else
    echo "WARNING: conda not found — continuing anyway." >&2
fi

if ! command -v marker_single &>/dev/null; then
    echo "WARNING: marker_single not found in PATH — OCR will likely fail." >&2
    echo "         Activate the env manually: conda activate $CONDA_ENV" >&2
fi

exec "${ENV_PY:-python3}" "$SCRIPT_DIR/pdfs-to-epub-gui.py" "$@"
