#!/usr/bin/env bash
# ensure-env.sh — CLI wrapper around scripts/lib/env.sh.
#
# Usage:
#   ensure-env.sh [--check] [--no-install]
#
#   (default)     auto-fix; prints resolved env python on stdout
#   --check       report only; exit 0 if all good
#   --no-install  report + print manual steps; never install

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/lib/env.sh
source "$SCRIPT_DIR/lib/env.sh"

MODE="fix"
for arg in "$@"; do
    case "$arg" in
        --check) MODE="check" ;;
        --no-install|--no-auto) MODE="no-install" ;;
        -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
        *) echo "unknown flag: $arg" >&2; exit 2 ;;
    esac
done

env_ensure "$MODE"
