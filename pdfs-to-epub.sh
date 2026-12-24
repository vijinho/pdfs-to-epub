#!/usr/bin/env bash
# pdfs-to-epub.sh — Thin shim around the pdfs-to-epub console script.
#
# Author: Vijay Mahrra — https://github.com/vijinho — vijay@yoyo.org
#
# All orchestration lives in pdfs_to_epub/cli.py. This script only:
#   - activates the markerpdf conda env (if not already active)
#   - calls the console script (or `python3 -m pdfs_to_epub.cli` as a fallback)
#
# Usage:
#   ./pdfs-to-epub.sh [options] <source_dir> [output_dir]

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONDA_ENV="markerpdf"

# Activate the conda env if marker_single is not already available
if [[ "${CONDA_DEFAULT_ENV:-}" != "$CONDA_ENV" ]] && ! command -v marker_single &>/dev/null; then
    echo "Not in conda env '$CONDA_ENV' — attempting to activate…"

    CONDA_SH=""
    for candidate in "$HOME/miniconda3/etc/profile.d/conda.sh" "$HOME/anaconda3/etc/profile.d/conda.sh" "$HOME/miniforge3/etc/profile.d/conda.sh" "$HOME/mambaforge/etc/profile.d/conda.sh" "$HOME/.conda/etc/profile.d/conda.sh"; do
        if [[ -f "$candidate" ]]; then
            CONDA_SH="$candidate"
            break
        fi
    done

    if [[ -z "$CONDA_SH" ]] && command -v conda &>/dev/null; then
        CONDA_SH="$(conda info --base 2>/dev/null)/etc/profile.d/conda.sh"
    fi

    if [[ -n "$CONDA_SH" && -f "$CONDA_SH" ]]; then
        # shellcheck disable=SC1090
        source "$CONDA_SH"
        if conda activate "$CONDA_ENV"; then
            echo "Activated conda env '$CONDA_ENV'."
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
fi

# Prefer the installed console script; fall back to the repo checkout
if command -v pdfs-to-epub &>/dev/null; then
    exec pdfs-to-epub "$@"
fi

# Fallback: run from the repo checkout (no install required)
PYTHONPATH="$SCRIPT_DIR${PYTHONPATH:+:$PYTHONPATH}" exec python3 -m pdfs_to_epub.cli "$@"
