#!/usr/bin/env bash
# Headless smoke test: import the GUI, construct MainWindow, load settings.
# Usage: scripts/gui-smoke.sh   (uses the surya env python; falls back to python3)
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR/.."
# shellcheck source=scripts/lib/env.sh
source "$SCRIPT_DIR/lib/env.sh"
env_find_conda
env_resolve_python
PY_BIN="${ENV_PY:-python3}"
QT_QPA_PLATFORM=offscreen "$PY_BIN" - <<'PY'
import importlib.util
spec = importlib.util.spec_from_file_location("gui", "pdfs-to-epub-gui.py")
g = importlib.util.module_from_spec(spec)
spec.loader.exec_module(g)
from PySide6.QtWidgets import QApplication
app = QApplication([])
w = g.MainWindow(); w.show()
print("GUI_INSTANTIATED_OK")
print("settings:", g.load_settings())
PY
