"""Platform abstraction shim.

Purpose: single dispatch point for OS-specific behavior so the backend can be
swapped for FreeBSD / macOS / Windows later (D1) without touching callers.
Linux is fully implemented and delegates to the existing probes; macOS has a
best-effort backend; Windows and FreeBSD are stubs that raise
UnsupportedPlatformError rather than silently mis-detect.

Inputs: none beyond the process environment (sys.platform, os.uname(), PATH,
subprocess probes). Outputs: plain strings / ints / command-list specs /
Path objects — never executes a launcher or probe itself except for the
read-only hardware probes below.

Pipeline position: called by CLI/GUI startup and hardware probing (conda
activation, tool lookup, VRAM/RAM detection, launcher selection) before the
OCR → metadata → EPUB/Markdown pipeline runs. Functions raise
UnsupportedPlatformError on unsupported platforms and otherwise never raise;
hardware probes degrade to 0 rather than crashing.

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

from .constants import CONDA_ENV

logger = logging.getLogger(__name__)

#: Launcher script per platform (repo-root-relative).
_LAUNCHER_NAMES = {
    "linux": "launch-gui.sh",
    "macos": "launch-gui.command",
    "windows": "launch-gui.bat",
    "freebsd": "launch-gui.sh",
    "unknown": "launch-gui.sh",  # safe default: POSIX-style launcher
}


class UnsupportedPlatformError(RuntimeError):
    """Raised when a backend feature is requested on a platform with no backend."""


def detect_platform() -> str:
    """Return the host platform: "linux" | "macos" | "windows" | "freebsd" | "unknown".

    Dispatch: sys.platform first, then os.uname().sysname for FreeBSD.
    Never raises; falls back to "unknown".
    """
    sp = sys.platform  # e.g. "linux", "linux2", "darwin", "win32", "freebsd13"
    if sp.startswith("linux"):
        return "linux"  # covers "linux", "linux2", etc.
    if sp == "darwin":
        return "macos"
    if sp == "win32":
        return "windows"
    if sp.startswith("freebsd"):
        return "freebsd"
    # Fallback: os.uname().sysname catches builds where sys.platform is not
    # "freebsd*". os.uname() can fail (e.g. restricted environments) — swallow
    # the error and treat as unknown rather than crashing detection.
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
    # Windows/FreeBSD/unknown are stubs: fail loudly with the feature name so
    # callers see which capability was unavailable instead of a silent mis-detect.
    if plat in ("windows", "freebsd", "unknown"):
        raise UnsupportedPlatformError(
            f"{feature} is not implemented for platform {plat!r} "
            "(Linux and macOS are supported; Windows/FreeBSD/unknown are stubs)"
        )
    return plat


# ─── Conda ────────────────────────────────────────────────────────────────

def locate_conda_sh() -> Path | None:
    """Locate conda.sh (Linux and macOS; delegates to conda.find_conda_sh)."""
    _backend_for("locate_conda_sh")  # gate unsupported platforms first
    from .conda import find_conda_sh  # deferred import: keep module import light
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
        return None  # no conda.sh found: caller decides whether that is fatal
    # POSIX bash -c with quoted conda.sh path and env name; echo CONDA_PREFIX
    # gives the caller the activated env path on stdout.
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
    return shutil.which(name)  # None if not on PATH — caller handles absence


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
    # macOS best-effort path: probe nvidia-smi first (discrete GPU), then fall
    # back to system_profiler's memory string. Missing tools or parse failures
    # degrade to 0 (unknown) rather than crashing the pipeline.
    try:
        if shutil.which("nvidia-smi"):
            out = subprocess.check_output(
                ["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
                text=True, stderr=subprocess.DEVNULL,
            )
            return int(out.strip().splitlines()[0].strip())  # first GPU, MB, no units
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
    # macOS: hw.memsize is in bytes; integer-divide to MiB. Any failure
    # (missing sysctl, bad output) degrades to 0 rather than raising.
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
    return _LAUNCHER_NAMES.get(detect_platform(), "launch-gui.sh")  # default covers unknown


def launcher_command() -> str:
    """Command line that launches the GUI, e.g. "./launch-gui.sh"."""
    plat = detect_platform()
    return f"./{_LAUNCHER_NAMES[plat]}"  # all detected plats are keys; get() used in launcher_name
