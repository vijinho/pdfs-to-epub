#!/usr/bin/env bash
# setup.sh — One-time setup for pdfs-to-epub.
#
# You don't need to know how to program to run this. It:
#   1. Checks whether the required tools are installed (conda, pandoc).
#   2. Creates the "pdfs-to-epub" conda environment if it is missing.
#   3. Installs the Python packages needed (OCR, GUI, PDF reading).
#
# Run it once, then launch the GUI with ./launch-gui.sh.
#
#   ./setup.sh

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

hr() { printf '\n━━ %s ━━\n' "$1"; }

hr "pdfs-to-epub setup"
echo "This will install the environment needed to convert PDFs to EPUBs."
echo "Takes a few minutes on first run (downloads the OCR engine)."

# shellcheck source=scripts/lib/env.sh
source "$SCRIPT_DIR/scripts/lib/env.sh"

PLATFORM="$(uname -s 2>/dev/null || echo unknown)"
IS_MAC=0
[[ "$PLATFORM" == "Darwin" ]] && IS_MAC=1

hr "Step 1 — checking tools"
env_find_conda
env_resolve_python

if [[ -z "$CONDA_SH" ]]; then
    cat >&2 <<'MSG'
ERROR: I could not find "conda" (the package manager).
Please install Miniconda (https://docs.conda.io/en/latest/miniconda.html)
or Miniforge (https://github.com/conda-forge/miniforge), then run this again.
MSG
    exit 1
fi

if ! command -v pandoc &>/dev/null; then
    # Hint per platform: the fleet's Linux machines run CachyOS (Arch-based,
    # pacman) — an apt-only hint misleads there (B46-era docs drift fix).
    if [[ "$IS_MAC" == "1" ]]; then
        INSTALL_HINT="brew install pandoc"
    elif command -v pacman &>/dev/null; then
        INSTALL_HINT="sudo pacman -S pandoc   (Arch/CachyOS)"
    else
        INSTALL_HINT="sudo apt install pandoc   (Debian/Ubuntu)"
    fi
    cat >&2 <<MSG
ERROR: pandoc (the EPUB builder) is not installed.
      Install it with:  $INSTALL_HINT
      Then re-run:  ./setup.sh
MSG
    exit 1
fi

hr "Step 2 — creating the 'pdfs-to-epub' environment (if missing)"
env_resolve_python
if [[ -z "$ENV_PY" ]]; then
    echo "Environment 'pdfs-to-epub' not found — creating it (python 3.12)…"
    # shellcheck disable=SC1090
    source "$CONDA_SH"
    if ! conda create -y -n pdfs-to-epub python=3.12; then
        echo "ERROR: could not create the conda environment." >&2
        echo "Try running this command yourself:  conda create -y -n pdfs-to-epub python=3.12" >&2
        exit 1
    fi
    env_resolve_python
fi

hr "Step 3 — installing Python packages"
if "$ENV_PY" -c "import yaml, pypdfium2, PySide6" &>/dev/null \
   && { [[ -x "$(dirname "$ENV_PY")/surya_ocr" ]] || command -v surya_ocr &>/dev/null; }; then
    echo "All Python packages already installed — nothing to do."
else
    "$ENV_PY" -m pip install --quiet PyYAML pypdfium2 PySide6 surya-ocr
fi

hr "Step 4 — verifying"
env_resolve_python
if ! env_missing; then
    echo "Setup could not complete. See the MISSING lines above, or check README.md." >&2
    exit 1
fi

hr "Step 4b — checking GPU acceleration"
env_check_gpu || true

hr "All done!"
if [[ "$IS_MAC" == "1" ]]; then
    echo "Note: macOS — the working env is the conda 'pdfs-to-epub' env (python 3.12), NOT .venv (broken)."
    echo "      epubcheck is optional; only optional missing items are expected from --check."
fi
echo "Next:"
echo "  $([[ "$IS_MAC" == "1" ]] && echo "./launch-gui.command" || echo "./launch-gui.sh")     # open the desktop app"
echo "  ./pdfs-to-epub.sh <dir>  # convert a folder of PDFs from the command line"
