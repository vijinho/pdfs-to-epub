#!/usr/bin/env bash
# launch-gui.command — macOS entry point.
# Thin wrapper over launch-gui.sh: identical flag semantics and environment
# resolution (same script, same behavior) — see launch-gui.sh for details.
# launch-gui.sh resolves the env and execs the GUI (pdfs-to-epub-gui.py).

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec "$SCRIPT_DIR/launch-gui.sh" "$@"
