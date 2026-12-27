#!/usr/bin/env bash
# pdfs-to-epub.sh — Thin shim around the pdfs-to-epub console script.
#
# Author: Vijay Mahrra — https://github.com/vijinho — vijay@yoyo.org
#
# All orchestration lives in pdfs_to_epub/cli.py. This script only:
#   - ensures the surya conda environment (shared lib: scripts/lib/env.sh,
#     via scripts/ensure-env.sh)
#   - calls the console script (or `python3 -m pdfs_to_epub.cli` as a fallback)
#
# Usage:
#   ./pdfs-to-epub.sh [options] <source_dir> [output_dir]

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# If the backend is not pinned, surya auto-detects: NVIDIA -> vllm (docker).
# If docker is absent (or has no nvidia runtime, i.e. nvidia-container-toolkit
# removed), vllm cannot start — fall back to the llamacpp backend.
if [[ -z "${SURYA_INFERENCE_BACKEND:-}" ]]; then
    if [[ -e /dev/nvidia0 || -e /proc/driver/nvidia/version ]]; then
        if ! command -v docker >/dev/null 2>&1 || ! docker info 2>/dev/null | grep -qi "nvidia"; then
            export SURYA_INFERENCE_BACKEND=llamacpp
        fi
    fi
fi

# Prefer the all-backends conda env (surya + extras in one env)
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
    PYTHONPATH="$SCRIPT_DIR${PYTHONPATH:+:$PYTHONPATH}" exec "$ALL_ENV_PY" -m pdfs_to_epub.cli "$@"
fi

# Ensure the environment (auto-creates/fixes the surya env if needed)
if ! ENV_PY="$(bash "$SCRIPT_DIR/scripts/ensure-env.sh")"; then
    echo "Error: environment check failed — run ./setup.sh or inspect the ensure-env output above." >&2
    exit 1
fi

# Prefer the console script in the env; fall back to the repo checkout
if [[ -n "$ENV_PY" ]] && [[ -x "$(dirname "$ENV_PY")/pdfs-to-epub" ]]; then
    exec "$(dirname "$ENV_PY")/pdfs-to-epub" "$@"
fi
if command -v pdfs-to-epub &>/dev/null; then
    exec pdfs-to-epub "$@"
fi

PYTHONPATH="$SCRIPT_DIR${PYTHONPATH:+:$PYTHONPATH}" exec "${ENV_PY:-python3}" -m pdfs_to_epub.cli "$@"
