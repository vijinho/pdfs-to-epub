#!/usr/bin/env bash
# setup.sh — One-time setup for pdfs-to-epub.
#
# You don't need to know how to program to run this. It:
#   1. Checks whether the required tools are installed (conda, pandoc).
#   2. Creates the "pdfs-to-epub" conda environment if it is missing and
#      installs the Python packages needed (OCR, GUI, PDF reading).
#   3. Verifies the installation (and checks GPU acceleration, advisory).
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

hr "Step 2 — environment and Python packages"
# The env create + package install live in env.sh (env_setup -> env_auto_fix,
# cohesion pass step 10): the env name is pinned there ($CONDA_ENV), and the
# CONDA_PREFIX fallback and error handling come with the shared owner.
if ! env_setup; then
    echo "ERROR: could not create the '$CONDA_ENV' environment or install its packages." >&2
    echo "Setup could not complete — see the messages above." >&2
    exit 1
fi

hr "Step 3 — verifying"
env_resolve_python
if ! env_missing; then
    echo "Setup could not complete. See the MISSING lines above, or check README.md." >&2
    exit 1
fi

hr "Step 3b — checking GPU acceleration"
env_check_gpu || true

hr "All done!"
if [[ "$IS_MAC" == "1" ]]; then
    echo "Note: macOS — the working env is the conda 'pdfs-to-epub' env (python 3.12), NOT .venv (broken)."
    echo "      epubcheck is optional; only optional missing items are expected from --check."
fi
echo "Next:"
echo "  $([[ "$IS_MAC" == "1" ]] && echo "./launch-gui.command" || echo "./launch-gui.sh")     # open the desktop app"
echo "  ./pdfs-to-epub.sh <dir>  # convert a folder of PDFs from the command line"
