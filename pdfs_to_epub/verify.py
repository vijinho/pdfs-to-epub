"""Environment verification (B4): snapshot a pinned lockfile, diff live, print restore commands.

The lockfile is a committed YAML snapshot of the last verified-working environment:
python, conda env, surya-ocr, pypdfium2, pandoc, epubcheck and the GPU probe.
The three commands:

    pdfs-to-epub --snapshot          record the current env into environment.lock
    pdfs-to-epub --verify            diff live env against the lockfile
    pdfs-to-epub --verify-restore    print exact reinstall commands (never modifies anything)

Exit codes for --verify: 0 match, 1 required drift, 2 optional-only drift.
`--verify-restore` never runs installs (prints commands only, refuses mid-run).
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from importlib import metadata as importlib_metadata
from pathlib import Path
from typing import Any

import yaml

from .json_utils import atomic_replace
from .platform import detect_platform

LOCKFILE_NAME = "environment.lock"
LOCK_VERSION = 1

#: Tools treated as required: a drift here is exit 1.
REQUIRED_KEYS = ("python", "surya_ocr", "pypdfium2", "pandoc")
#: Tools treated as optional: a drift here is exit 2 (partial).
OPTIONAL_KEYS = ("conda_env", "epubcheck", "gpu")

PLATFORM_RESTORE = {
    "linux": "apt-get install pandoc  (or: pacman -S pandoc on Arch; brew install pandoc)",
    "darwin": "brew install pandoc",
    "win32": "winget install pandoc",
}


def _now_iso() -> str:
    """UTC timestamp in the lockfile format."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _pkg_version(name: str) -> str | None:
    """Installed dist version for `name`, or None when not installed."""
    try:
        return importlib_metadata.version(name)
    except Exception:
        return None


def _which(name: str) -> str | None:
    """PATH lookup for `name`, or None when missing."""
    return shutil.which(name)


def _tool_version(path: str | None, pattern: str) -> str | None:
    """Run `<tool> --version` and regex the version out of the first line."""
    if not path:
        return None
    try:
        out = subprocess.check_output(
            [path, "--version"], stderr=subprocess.DEVNULL, text=True, timeout=10
        )
    except Exception:
        return None
    m = re.search(pattern, out)
    return m.group(1) if m else None


def _pandoc_version(path: str | None) -> str | None:
    """`pandoc --version` first line, or None on failure."""
    return _tool_version(path, r"(\d+\.\d+(?:\.\d+)?(?:\.\d+)?)")


def _epubcheck_version(path: str | None) -> str | None:
    """`epubcheck --version` first line, or None on failure."""
    return _tool_version(path, r"(\d+\.\d+\.\d+)")


def _env_name_from_executable() -> str | None:
    """Derive the conda env name from sys.executable (B33 fallback).

    The launchers exec the env python directly (``exec "$ENV_PY" -m …``)
    without ``conda activate``, so CONDA_DEFAULT_ENV is unset even though the
    CLI runs inside the env. Conda env pythons live at ``…/envs/<name>/bin/…``
    — scan the interpreter path for an ``envs`` component. No ``resolve()``:
    symlinks may prefix the path (e.g. a symlinked home), and the env-name
    component is unaffected, while resolving would canonicalize the recorded
    paths and make the lockfile churn across machines.
    """
    parts = Path(sys.executable).parts
    for i, part in enumerate(parts):
        if part == "envs" and i + 1 < len(parts):
            return parts[i + 1]
    return None


def _sibling_of_executable(name: str) -> str | None:
    """Path to an executable next to sys.executable (the env's bin dir), or None (B33).

    When the CLI is exec'd by absolute path the env's bin dir is not on PATH,
    so ``shutil.which`` misses tools that live beside the interpreter (e.g.
    the surya_ocr console script). Best-effort: None when absent.
    """
    candidate = Path(sys.executable).parent / name
    return str(candidate) if candidate.exists() else None


def probe_environment() -> dict[str, Any]:
    """Probe the live environment; every probe is best-effort (None on failure)."""
    python_path = sys.executable
    # B33: PATH lookup first, then the env bin dir beside the interpreter.
    surya_path = _which("surya_ocr") or _sibling_of_executable("surya_ocr")
    pandoc_path = _which("pandoc")
    epubcheck_path = _which("epubcheck")

    gpu_vendor = gpu_name = None
    gpu_vram: int | None = None
    try:
        from .hardware import detect_gpu_vendor_and_name, detect_vram_mb
        vendor, name = detect_gpu_vendor_and_name()
        gpu_vendor = vendor or None
        gpu_name = name or None
        gpu_vram = detect_vram_mb()
    except Exception:
        pass

    return {
        "version": LOCK_VERSION,
        "recorded_at": _now_iso(),
        "platform": detect_platform(),
        "python": {"version": sys.version.split()[0], "executable": python_path},
        "conda_env": os.environ.get("CONDA_DEFAULT_ENV") or _env_name_from_executable(),
        "surya_ocr": {"version": _pkg_version("surya-ocr"), "surya_ocr": surya_path},
        "pypdfium2": {"version": _pkg_version("pypdfium2")},
        "pandoc": {"version": _pandoc_version(pandoc_path), "path": pandoc_path},
        "epubcheck": {"version": _epubcheck_version(epubcheck_path), "path": epubcheck_path},
        "gpu": {"vendor": gpu_vendor, "name": gpu_name, "vram_mb": gpu_vram},
    }


def load_lock(path: Path) -> dict[str, Any]:
    """Load a lockfile; returns {} if missing/malformed."""
    try:
        data = yaml.safe_load(Path(path).read_text())
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def write_lock(path: Path, data: dict[str, Any]) -> None:
    """Atomically write the lockfile (temp file + rename).

    Delegates the tmp+rename mechanics to json_utils.atomic_replace; this site
    keeps its with_suffix(suffix+".tmp") convention, its sort_keys=False
    payload, and its raise-on-failure policy. The shared helper writes UTF-8
    (the previous locale-default encoding normalises — YAML lock content is
    ASCII either way).
    """
    path = Path(path)
    atomic_replace(path.with_suffix(path.suffix + ".tmp"), path,
                   yaml.safe_dump(data, sort_keys=False))


def _get_tool(data: dict[str, Any], key: str) -> dict[str, Any]:
    """Fetch a tool dict from a lock/live entry, tolerating missing keys."""
    value = data.get(key)
    return value if isinstance(value, dict) else ({"value": value} if value is not None else {})


def _extract_version(tool: dict[str, Any]) -> str | None:
    """Extract the version string from a tool dict."""
    for key in ("version", "value"):
        if tool.get(key):
            return str(tool[key])
    return None


def conda_env_state(live: dict[str, Any] | None = None) -> str:
    """Classify the conda env as "active" | "available" | "missing" (roadmap 24).

    active    — CONDA_DEFAULT_ENV names an active env (set by `conda activate`).
    available — not active, but the env's python3 resolves via the launchers'
                conda-base scan. The shims exec the env python directly, so a
                healthy launcher-resolved env lands here and is never "active".
    missing   — neither: the env does not resolve at all.

    `live` may carry a pre-probed snapshot (its "conda_env" value is the
    CONDA_DEFAULT_ENV read); when omitted, only that variable is consulted, so
    no full re-probe is needed.
    """
    if live is None:
        live = {"conda_env": os.environ.get("CONDA_DEFAULT_ENV")}
    if live.get("conda_env"):
        return "active"
    from .conda import find_env_python
    return "available" if find_env_python() is not None else "missing"


def probe_missing(live: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Report tools that are missing or unavailable (never writes anything).

    Required tools first, then optional. A tool counts as missing when its
    version/path is absent — python/surya/pypdfium2/pandoc (required) plus
    epubcheck (optional). conda_env is availability-aware: it counts as missing
    only when the env is neither active (CONDA_DEFAULT_ENV) nor available via
    the launchers' conda-base scan — the shims exec the env python directly, so
    a healthy launcher-resolved env must not read as "missing". GPU is
    best-effort-probed and skipped.
    """
    live = live or probe_environment()
    missing: list[dict[str, Any]] = []
    for key in REQUIRED_KEYS:
        tool = _get_tool(live, key)
        if not _extract_version(tool):
            missing.append({"key": key, "kind": "required"})
    for key in OPTIONAL_KEYS:
        if key == "gpu":
            continue  # GPU probe is best-effort — never a hard failure
        if key == "conda_env":
            # Availability-aware (roadmap 24): active or available => not missing.
            if conda_env_state(live) == "missing":
                missing.append({"key": key, "kind": "optional"})
            continue
        tool = _get_tool(live, key)
        if not _extract_version(tool) and not tool.get("path"):
            missing.append({"key": key, "kind": "optional"})
    return missing


def diff_environment(lock: dict[str, Any], live: dict[str, Any]) -> list[dict[str, Any]]:
    """Compare lock vs live. Returns [{key, kind, detail}] mismatches (kind = required|optional)."""
    mismatches: list[dict[str, Any]] = []

    def _compare(key: str, locked: dict[str, Any], live_tool: dict[str, Any], kind: str) -> None:
        """Record one tool's match/mismatch."""
        if key == "conda_env":
            l_val = locked.get("value")
            v_val = live_tool.get("value")
            if l_val != v_val:
                mismatches.append({"key": "conda_env", "kind": kind,
                                   "detail": f"{l_val!r} -> {v_val!r}"})
            return
        l_val = locked.get("version")
        v_val = live_tool.get("version")
        if l_val is None and v_val is not None:
            # lock predates this key — tolerate
            return
        if l_val != v_val:
            mismatches.append({"key": key, "kind": kind,
                               "detail": f"version: {l_val!r} -> {v_val!r}"})

    for key in REQUIRED_KEYS:
        _compare(key, _get_tool(lock, key), _get_tool(live, key), "required")
    for key in OPTIONAL_KEYS:
        _compare(key, _get_tool(lock, key), _get_tool(live, key), "optional")

    # GPU probe: compare vendor+name (vram tolerates small drift)
    _lock_gpu = lock.get("gpu")
    lock_gpu = _lock_gpu if isinstance(_lock_gpu, dict) else {}
    _live_gpu = live.get("gpu")
    live_gpu = _live_gpu if isinstance(_live_gpu, dict) else {}
    if (lock_gpu.get("vendor") or lock_gpu.get("name")) and (
        lock_gpu.get("vendor") != live_gpu.get("vendor") or lock_gpu.get("name") != live_gpu.get("name")
    ):
        mismatches.append({"key": "gpu", "kind": "optional",
                           "detail": f"vendor/name: {lock_gpu.get('vendor')!r}/{lock_gpu.get('name')!r} -> {live_gpu.get('vendor')!r}/{live_gpu.get('name')!r}"})

    return mismatches


def verify_environment(lock: dict[str, Any], live: dict[str, Any] | None = None) -> dict[str, Any]:
    """Return {"status": match|drift|partial, "mismatches": [...]}."""
    if live is None:
        live = probe_environment()
    mismatches = diff_environment(lock, live)
    required = [m for m in mismatches if m["kind"] == "required"]
    if required:
        status = "drift"
    elif mismatches:
        status = "partial"
    else:
        status = "match"
    return {"status": status, "mismatches": mismatches}


def restore_commands(lock: dict[str, Any], platform: str | None = None) -> list[str]:
    """Exact reinstall commands, one per line. Never a sudo command."""
    platform = platform or detect_platform()
    restore_key = {"macos": "darwin", "windows": "win32"}.get(platform, platform)
    lines: list[str] = []
    lines.append("# Restore commands for missing/drifted tools (run manually by the user):")

    surya_v = _get_tool(lock, "surya_ocr").get("version")
    pypdfium_v = _get_tool(lock, "pypdfium2").get("version")
    pins = []
    if surya_v:
        pins.append(f"surya-ocr=={surya_v}")
    if pypdfium_v:
        pins.append(f"pypdfium2=={pypdfium_v}")
    if pins:
        lines.append("")
        lines.append("# Python deps (pip):")
        lines.append(f"pip install --upgrade {' '.join(pins)}")

    conda_env = lock.get("conda_env")
    py_v = _get_tool(lock, "python").get("version")
    if conda_env:
        lines.append("")
        lines.append("# Conda env (recreate if missing; requires the original conda env file):")
        lines.append(f"conda create -n {conda_env} python={py_v}" if py_v else f"conda create -n {conda_env} python")

    pandoc_v = _get_tool(lock, "pandoc").get("version")
    platform_hint = PLATFORM_RESTORE.get(restore_key, PLATFORM_RESTORE["linux"])
    lines.append("")
    lines.append("# pandoc (system tool):")
    lines.append(f"# {pandoc_v}: {platform_hint}" if pandoc_v else f"# {platform_hint}")

    epubcheck_v = _get_tool(lock, "epubcheck").get("version")
    lines.append("")
    lines.append("# epubcheck (optional EPUB validation):")
    if epubcheck_v:
        lines.append(f"# download the pinned release ({epubcheck_v}) and verify its checksum, then place epubcheck in PATH")
    else:
        lines.append("# install any recent epubcheck and ensure it is in PATH")

    gpu = lock.get("gpu") if isinstance(lock.get("gpu"), dict) else {}
    if gpu:
        vendor = gpu.get("vendor") or "unknown"
        lines.append("")
        lines.append("# GPU probe (optional):")
        if vendor == "nvidia":
            lines.append("# verify NVIDIA driver + nvidia-smi; ensure driver/CUDA matches the GPU build recorded in the lockfile")
        elif vendor == "amd":
            lines.append("# verify AMD driver (rocm/amdgpu) + GPU health; ensure driver/ROCm matches the build recorded in the lockfile")
        else:
            lines.append(f"# verify the {vendor} driver; ensure it matches the build recorded in the lockfile")

    return lines


def mid_run_check(output_dir: Path) -> dict[str, Any] | None:
    """Refuse when a conversion is actively in progress (pending entries in .progress.json)."""
    from .progress import load_progress
    try:
        statuses = load_progress(Path(output_dir))
    except Exception:
        return None
    pending = sum(1 for v in statuses.values() if v == "pending")
    if pending:
        return {"output_dir": str(output_dir), "pending": pending}
    return None
