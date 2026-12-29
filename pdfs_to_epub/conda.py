"""Shared conda discovery + activation helpers.

One owner for the conda.sh lookup and the activation sequence previously
copy-pasted in cli.py, surya_worker.py, the GUI, and the shell launchers.
"""

import logging
import os
import shlex
import shutil
import subprocess
from pathlib import Path

from .constants import CONDA_ENV

logger = logging.getLogger(__name__)

_CONDA_HOMES = (
    "miniconda3",
    "anaconda3",
    "miniforge3",
    "mambaforge",
    ".conda",
)


def _home_bases() -> list[Path]:
    """Existing home-layout conda installs (miniconda/anaconda/miniforge/mambaforge/.conda)."""
    home = Path.home()
    bases = []
    for name in _CONDA_HOMES:
        base = home / name
        # A home-layout dir that is not a real conda install (e.g. a bare ~/.conda
        # holding only conda ToS/auth tokens, no conda.sh or envs/) must not shadow
        # the actual install.
        if not base.is_dir():
            continue
        if (base / "etc" / "profile.d" / "conda.sh").exists() or (base / "envs").is_dir():
            bases.append(base)
    return bases


def _conda_base() -> Path | None:
    """Locate the conda install base: home-scan layouts, then `conda info --base`."""
    home_bases = _home_bases()
    if home_bases:
        return home_bases[0]
    conda_bin = shutil.which("conda")
    if conda_bin:
        try:
            base = subprocess.check_output([conda_bin, "info", "--base"], text=True, timeout=30).strip()
            if base:
                return Path(base)
        except Exception:
            logger.debug("conda info --base failed", exc_info=True)
    return None


def find_conda_sh() -> Path | None:
    """Locate conda.sh (every home-layout base, then `conda info --base`)."""
    for base in _home_bases():
        candidate = base / "etc" / "profile.d" / "conda.sh"
        if candidate.exists():
            return candidate
    conda_base = _conda_base()
    if conda_base is None:
        return None
    candidate = conda_base / "etc" / "profile.d" / "conda.sh"
    return candidate if candidate.exists() else None


def find_env_bin(env: str = CONDA_ENV) -> Path | None:
    """Locate the env's bin directory (for direct PATH prepend).

    Falls back to the canonical env (CONDA_ENV) when `env` itself has no
    surya_ocr — the launcher prefers it, so the backend lookup must find it
    too. (ALL_BACKENDS_ENV was a same-valued alias merged into CONDA_ENV in
    the cohesion pass; the fallback behaviour is unchanged.)
    """
    names = [env] if env == CONDA_ENV else [env, CONDA_ENV]
    for candidate in names:
        for base in _home_bases():
            bin_dir = base / "envs" / candidate / "bin"
            if (bin_dir / "surya_ocr").exists():
                return bin_dir
        conda_base = _conda_base()
        if conda_base is not None:
            bin_dir = conda_base / "envs" / candidate / "bin"
            if (bin_dir / "surya_ocr").exists():
                return bin_dir
    return None


def find_env_python(env: str = CONDA_ENV) -> Path | None:
    """Locate the env's python3 — an availability probe for `envs/<env>/bin/python3`.

    Uses the same conda-base scan as the launchers (home layouts first, then
    `conda info --base`), so a launcher-resolved env — which the shims exec
    directly and therefore never sets CONDA_DEFAULT_ENV — is detected as
    available rather than missing. Distinct from find_env_bin, which probes for
    the surya_ocr binary. Returns the python3 path, or None when the env does
    not resolve.
    """
    for base in _home_bases():
        candidate = base / "envs" / env / "bin" / "python3"
        if candidate.exists():
            return candidate
    conda_base = _conda_base()
    if conda_base is not None:
        candidate = conda_base / "envs" / env / "bin" / "python3"
        if candidate.exists():
            return candidate
    return None


def activate_conda_env(env: str = CONDA_ENV) -> bool:
    """Activate the conda env by prepending its bin dir to PATH.

    Returns True if surya_ocr is available after the attempt.
    """
    if os.environ.get("CONDA_DEFAULT_ENV") == env:
        return True
    if shutil.which("surya_ocr"):
        return True

    conda_sh = find_conda_sh()
    env_bin = None
    if conda_sh is not None:
        try:
            prefix = subprocess.check_output(
                ["bash", "-c", f"source {shlex.quote(str(conda_sh))} && conda activate {shlex.quote(env)} && echo $CONDA_PREFIX"],
                text=True,
                timeout=60,
            ).strip()
            if prefix:
                env_bin = Path(prefix) / "bin"
        except Exception:
            logger.debug("conda activate subprocess failed", exc_info=True)
    if env_bin is None:
        env_bin = find_env_bin(env)
    if env_bin is None:
        logger.warning("conda not found — surya_ocr may be unavailable")
        return False
    os.environ["PATH"] = str(env_bin) + os.pathsep + os.environ.get("PATH", "")
    return shutil.which("surya_ocr") is not None


def ensure_surya_env(env: str = CONDA_ENV) -> bool:
    """Activate the pdfs-to-epub conda env if surya_ocr is not already in PATH.

    The shared facade both the CLI (_activate_conda) and the GUI
    (_ensure_surya_in_path) route through (D3). Returns True if
    surya_ocr is available after the attempt; does not exit, does not
    print — the caller keeps its own messaging.
    """
    if os.environ.get("CONDA_DEFAULT_ENV") == env:
        return True
    if shutil.which("surya_ocr"):
        return True
    return activate_conda_env(env)


if __name__ == "__main__":
    import argparse
    import json
    import sys

    parser = argparse.ArgumentParser(description="Conda env check for pdfs-to-epub (shared by launchers)")
    parser.add_argument("--json", action="store_true", help="Print env status as JSON and exit")
    args = parser.parse_args()

    from .surya_worker import surya_ocr_path

    status = {"env": CONDA_ENV, "surya_ocr": surya_ocr_path(), "available": bool(surya_ocr_path())}
    if args.json:
        print(json.dumps(status))
    else:
        print(f"env: {status['env']}  surya_ocr: {status['surya_ocr'] or '(not found)'}", file=sys.stderr)
