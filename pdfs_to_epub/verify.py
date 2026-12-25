"""Environment verification (B4): snapshot a pinned lockfile, diff live, print restore commands.

The lockfile is a committed YAML snapshot of the last verified-working environment:
python, conda env, marker-pdf, pypdfium2, torch, pandoc, epubcheck and the GPU probe.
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

import yaml

from .platform import detect_platform

LOCKFILE_NAME = "environment.lock"
LOCK_VERSION = 1

#: Tools treated as required: a drift here is exit 1.
REQUIRED_KEYS = ("python", "marker_pdf", "pypdfium2", "pandoc")
#: Tools treated as optional: a drift here is exit 2 (partial).
OPTIONAL_KEYS = ("conda_env", "torch", "epubcheck", "gpu")

PLATFORM_RESTORE = {
    "linux": "apt-get install pandoc  (or: brew install pandoc; choco install pandoc)",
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


def _pandoc_version(path: str | None) -> str | None:
    """`pandoc --version` first line, or None on failure."""
    if not path:
        return None
    try:
        out = subprocess.check_output(
            [path, "--version"], stderr=subprocess.DEVNULL, text=True, timeout=10
        )
    except Exception:
        return None
    m = re.search(r"(\d+\.\d+(?:\.\d+)?(?:\.\d+)?)", out)
    return m.group(1) if m else None


def _epubcheck_version(path: str | None) -> str | None:
    """`epubcheck --version` first line, or None on failure."""
    if not path:
        return None
    try:
        out = subprocess.check_output(
            [path, "--version"], stderr=subprocess.DEVNULL, text=True, timeout=10
        )
    except Exception:
        return None
    m = re.search(r"(\d+\.\d+\.\d+)", out)
    return m.group(1) if m else None


def probe_environment() -> dict:
    """Probe the live environment; every probe is best-effort (None on failure)."""
    python_path = sys.executable
    marker_path = _which("marker_single")
    pandoc_path = _which("pandoc")
    epubcheck_path = _which("epubcheck")

    torch_version = _pkg_version("torch")
    cuda_available: bool | None = None
    if torch_version:
        try:
            import torch
            cuda_available = bool(torch.cuda.is_available())
        except Exception:
            cuda_available = None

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
        "conda_env": os.environ.get("CONDA_DEFAULT_ENV"),
        "marker_pdf": {"version": _pkg_version("marker-pdf"), "marker_single": marker_path},
        "pypdfium2": {"version": _pkg_version("pypdfium2")},
        "torch": {"version": torch_version, "cuda_available": cuda_available},
        "pandoc": {"version": _pandoc_version(pandoc_path), "path": pandoc_path},
        "epubcheck": {"version": _epubcheck_version(epubcheck_path), "path": epubcheck_path},
        "gpu": {"vendor": gpu_vendor, "name": gpu_name, "vram_mb": gpu_vram},
    }


def load_lock(path: Path) -> dict:
    """Load a lockfile; returns {} if missing/malformed."""
    try:
        data = yaml.safe_load(Path(path).read_text())
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def write_lock(path: Path, data: dict) -> None:
    """Atomically write the lockfile (temp file + rename)."""
    path = Path(path)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(yaml.safe_dump(data, sort_keys=False))
    tmp.replace(path)


def _get_tool(data: dict, key: str) -> dict:
    """Fetch a tool dict from a lock/live entry, tolerating missing keys."""
    value = data.get(key)
    return value if isinstance(value, dict) else ({"value": value} if value is not None else {})


def _tool_version(tool: dict) -> str | None:
    """Extract the version string from a tool dict."""
    for key in ("version", "value"):
        if tool.get(key):
            return str(tool[key])
    return None


def diff_environment(lock: dict, live: dict) -> list[dict]:
    """Compare lock vs live. Returns [{key, kind, detail}] mismatches (kind = required|optional)."""
    mismatches: list[dict] = []

    def _compare(key: str, locked: dict, live_tool: dict, kind: str) -> None:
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
    lock_gpu = lock.get("gpu") if isinstance(lock.get("gpu"), dict) else {}
    live_gpu = live.get("gpu") if isinstance(live.get("gpu"), dict) else {}
    if (lock_gpu.get("vendor") or lock_gpu.get("name")) and (
        lock_gpu.get("vendor") != live_gpu.get("vendor") or lock_gpu.get("name") != live_gpu.get("name")
    ):
        mismatches.append({"key": "gpu", "kind": "optional",
                           "detail": f"vendor/name: {lock_gpu.get('vendor')!r}/{lock_gpu.get('name')!r} -> {live_gpu.get('vendor')!r}/{live_gpu.get('name')!r}"})

    # torch cuda flag: compare if both present
    lock_torch = lock.get("torch") if isinstance(lock.get("torch"), dict) else {}
    live_torch = live.get("torch") if isinstance(live.get("torch"), dict) else {}
    if lock_torch.get("cuda_available") is not None and lock_torch.get("cuda_available") != live_torch.get("cuda_available"):
        mismatches.append({"key": "torch", "kind": "optional",
                           "detail": f"cuda_available: {lock_torch.get('cuda_available')!r} -> {live_torch.get('cuda_available')!r}"})

    return mismatches


def verify_environment(lock: dict, live: dict | None = None) -> dict:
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


def restore_commands(lock: dict, platform: str | None = None) -> list[str]:
    """Exact reinstall commands, one per line. Never a sudo command."""
    platform = platform or detect_platform()
    restore_key = {"macos": "darwin", "windows": "win32"}.get(platform, platform)
    lines: list[str] = []
    lines.append("# Restore commands for missing/drifted tools (run manually by the user):")

    marker_v = _get_tool(lock, "marker_pdf").get("version")
    pypdfium_v = _get_tool(lock, "pypdfium2").get("version")
    torch_v = _get_tool(lock, "torch").get("version")
    pins = []
    if marker_v:
        pins.append(f"marker-pdf=={marker_v}")
    if pypdfium_v:
        pins.append(f"pypdfium2=={pypdfium_v}")
    if torch_v:
        pins.append(f"torch=={torch_v}")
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
            lines.append("# verify NVIDIA driver + nvidia-smi; ensure driver/CUDA matches the torch CUDA build recorded in the lockfile")
        elif vendor == "amd":
            lines.append("# verify AMD driver (rocm/amdgpu) + GPU health; ensure driver/ROCm matches the torch build recorded in the lockfile")
        else:
            lines.append(f"# verify the {vendor} driver; ensure it matches the torch build recorded in the lockfile")

    return lines


def mid_run_check(output_dir: Path) -> dict | None:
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
