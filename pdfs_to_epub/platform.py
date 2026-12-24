"""Platform abstraction shim.

One dispatch point for OS-specific behavior so the backend can be swapped
for FreeBSD / macOS / Windows later (D1). Linux is fully implemented and
delegates to the existing probes; macOS has a best-effort backend; Windows
and FreeBSD are stubs that raise UnsupportedPlatformError rather than
silently mis-detect.

Dispatch order in detect_platform(): sys.platform first (linux/darwin/win32),
then os.uname().sysname for FreeBSD (sys.platform == "freebsd" is not
guaranteed across CPython builds). Never raises.
"""

from __future__ import annotations

import logging
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

logger = logging.getLogger(__name__)

CONDA_ENV = "markerpdf"

#: Launcher script per platform (repo-root-relative).
_LAUNCHER_NAMES = {
    "linux": "launch-gui.sh",
    "macos": "launch-gui.command",
    "windows": "launch-gui.bat",
    "freebsd": "launch-gui.sh",
    "unknown": "launch-gui.sh",
}


class UnsupportedPlatformError(RuntimeError):
    """Raised when a backend feature is requested on a platform with no backend."""


def detect_platform() -> str:
    """Return the host platform: "linux" | "macos" | "windows" | "freebsd" | "unknown".

    Dispatch: sys.platform first, then os.uname().sysname for FreeBSD.
    Never raises; falls back to "unknown".
    """
    sp = sys.platform
    if sp.startswith("linux"):
        return "linux"
    if sp == "darwin":
        return "macos"
    if sp == "win32":
        return "windows"
    if sp.startswith("freebsd"):
        return "freebsd"
    try:
        sysname = os.uname().sysname.lower()
    except Exception:
        sysname = ""
    if sysname.startswith("freebsd"):
        return "freebsd"
    return "unknown"


def _backend_for(feature: str) -> str:
    """Return the platform, raising UnsupportedPlatformError if it has no backend."""
    plat = detect_platform()
    if plat in ("windows", "freebsd", "unknown"):
        raise UnsupportedPlatformError(
            f"{feature} is not implemented for platform {plat!r} "
            "(Linux and macOS are supported; Windows/FreeBSD/unknown are stubs)"
        )
    return plat


# ─── Conda ────────────────────────────────────────────────────────────────

def locate_conda_sh() -> Path | None:
    """Locate conda.sh (Linux and macOS; delegates to conda.find_conda_sh)."""
    _backend_for("locate_conda_sh")
    from .conda import find_conda_sh
    return find_conda_sh()


def activate_conda_cmd(env: str = CONDA_ENV) -> list[str] | None:
    """Return the subprocess command that activates `env`, or None if conda.sh is absent.

    POSIX-only (bash); Windows/FreeBSD raise UnsupportedPlatformError.
    The returned list is not executed by this module — it is the command spec
    for programmatic callers and tests.
    """
    _backend_for("activate_conda_cmd")
    sh = locate_conda_sh()
    if sh is None:
        return None
    return [
        "bash", "-c",
        f"source {shlex.quote(str(sh))} && conda activate {shlex.quote(env)} && echo $CONDA_PREFIX",
    ]


# ─── Tools ────────────────────────────────────────────────────────────────

def locate_tool(name: str) -> str | None:
    """Locate an external tool on PATH (Linux and macOS; unchanged behavior).

    Windows/FreeBSD raise UnsupportedPlatformError (Scripts/ layout untested).
    """
    _backend_for("locate_tool")
    return shutil.which(name)


# ─── Hardware probes ──────────────────────────────────────────────────────

def gpu_mib() -> int:
    """Total GPU VRAM in MB.

    Linux: delegates to hardware.detect_vram_mb (nvidia-smi / rocm-smi / amdsmi).
    macOS: nvidia-smi if present, else best-effort system_profiler parse (0 if unknown).
    Windows/FreeBSD/unknown raise UnsupportedPlatformError.
    """
    plat = _backend_for("gpu_mib")
    if plat == "linux":
        from .hardware import detect_vram_mb
        return detect_vram_mb()
    # macOS
    try:
        if shutil.which("nvidia-smi"):
            out = subprocess.check_output(
                ["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
                text=True, stderr=subprocess.DEVNULL,
            )
            return int(out.strip().splitlines()[0].strip())
        if shutil.which("system_profiler"):
            out = subprocess.check_output(
                ["system_profiler", "SPDisplaysDataType"], text=True, stderr=subprocess.DEVNULL
            )
            import re
            m = re.search(r"VRAM:?\s*(\d+)\s*MB", out)
            if m:
                return int(m.group(1))
    except Exception:
        logger.debug("macOS GPU VRAM probe failed", exc_info=True)
    return 0


def total_memory_mib() -> int:
    """Total system memory in MB.

    Linux: delegates to hardware.detect_ram_mb.
    macOS: sysctl hw.memsize (bytes → MiB).
    Windows/FreeBSD/unknown raise UnsupportedPlatformError.
    """
    plat = _backend_for("total_memory_mib")
    if plat == "linux":
        from .hardware import detect_ram_mb
        return detect_ram_mb()
    # macOS
    try:
        out = subprocess.check_output(
            ["sysctl", "-n", "hw.memsize"], text=True, stderr=subprocess.DEVNULL
        ).strip()
        return int(out) // (1024 * 1024)
    except Exception:
        logger.debug("macOS memory probe failed", exc_info=True)
        return 0


# ─── Launchers ────────────────────────────────────────────────────────────

def launcher_name() -> str:
    """Launcher script name for this platform (repo-root-relative)."""
    return _LAUNCHER_NAMES.get(detect_platform(), "launch-gui.sh")


def launcher_command() -> str:
    """Command line that launches the GUI, e.g. "./launch-gui.sh"."""
    plat = detect_platform()
    if plat == "windows":
        return _LAUNCHER_NAMES["windows"]
    return f"./{_LAUNCHER_NAMES.get(plat, 'launch-gui.sh')}"
