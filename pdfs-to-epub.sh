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

# Ensure the environment (auto-creates/fixes the surya env if needed)
ENV_PY="$(bash "$SCRIPT_DIR/scripts/ensure-env.sh")"

# Prefer the console script in the env; fall back to the repo checkout
if [[ -n "$ENV_PY" ]] && [[ -x "$(dirname "$ENV_PY")/pdfs-to-epub" ]]; then
    exec "$(dirname "$ENV_PY")/pdfs-to-epub" "$@"
fi
if command -v pdfs-to-epub &>/dev/null; then
    exec pdfs-to-epub "$@"
fi

PYTHONPATH="$SCRIPT_DIR${PYTHONPATH:+:$PYTHONPATH}" exec "${ENV_PY:-python3}" -m pdfs_to_epub.cli "$@"
