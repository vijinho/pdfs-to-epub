"""Shared conda discovery + activation helpers.

One owner for the conda.sh lookup and the activation sequence previously
copy-pasted in cli.py, marker.py, the GUI, and the shell launchers.
"""

import logging
import os
import shlex
import shutil
import subprocess
from pathlib import Path

logger = logging.getLogger(__name__)

CONDA_ENV = "markerpdf"

_CONDA_HOMES = (
    "miniconda3",
    "anaconda3",
    "miniforge3",
    "mambaforge",
    ".conda",
)


def find_conda_sh() -> Path | None:
    """Locate conda.sh (common install layouts, then `conda info --base`)."""
    home = Path.home()
    for name in _CONDA_HOMES:
        candidate = home / name / "etc" / "profile.d" / "conda.sh"
        if candidate.exists():
            return candidate
    conda_bin = shutil.which("conda")
    if conda_bin:
        try:
            base = subprocess.check_output([conda_bin, "info", "--base"], text=True, timeout=30).strip()
            candidate = Path(base) / "etc" / "profile.d" / "conda.sh"
            if candidate.exists():
                return candidate
        except Exception:
            logger.debug("conda info --base failed", exc_info=True)
    return None


def find_env_bin(env: str = CONDA_ENV) -> Path | None:
    """Locate the env's bin directory (for direct PATH prepend)."""
    home = Path.home()
    for name in _CONDA_HOMES:
        bin_dir = home / name / "envs" / env / "bin"
        if (bin_dir / "marker_single").exists():
            return bin_dir
    conda_bin = shutil.which("conda")
    if conda_bin:
        try:
            base = subprocess.check_output([conda_bin, "info", "--base"], text=True, timeout=30).strip()
            bin_dir = Path(base) / "envs" / env / "bin"
            if (bin_dir / "marker_single").exists():
                return bin_dir
        except Exception:
            logger.debug("conda info --base failed", exc_info=True)
    return None


def activate_conda_env(env: str = CONDA_ENV) -> bool:
    """Activate the conda env by prepending its bin dir to PATH.

    Returns True if marker_single is available after the attempt.
    """
    if os.environ.get("CONDA_DEFAULT_ENV") == env:
        return True
    if shutil.which("marker_single"):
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
        logger.warning("conda not found — marker_single may be unavailable")
        return False
    os.environ["PATH"] = str(env_bin) + os.pathsep + os.environ.get("PATH", "")
    return shutil.which("marker_single") is not None


def ensure_marker_env(env: str = CONDA_ENV) -> bool:
    """Activate the marker conda env if marker_single is not already in PATH.

    The shared facade both the CLI (_activate_conda) and the GUI
    (_ensure_marker_in_path) route through (D3). Returns True if
    marker_single is available after the attempt; does not exit, does not
    print — the caller keeps its own messaging.
    """
    if os.environ.get("CONDA_DEFAULT_ENV") == env:
        return True
    if shutil.which("marker_single"):
        return True
    return activate_conda_env(env)
