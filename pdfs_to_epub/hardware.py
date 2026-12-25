"""Hardware detection utilities."""

import logging
import os
import re
import shutil
import subprocess
from functools import cache
from pathlib import Path

logger = logging.getLogger(__name__)


@cache
def detect_vram_mb() -> int:
    """Detect total VRAM in MB.

    Returns:
        Total VRAM in megabytes, or 0 if no GPU detected.
    """
    try:
        # NVIDIA: query total memory via nvidia-smi
        if shutil.which("nvidia-smi"):
            out = subprocess.check_output(
                ["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
                text=True, stderr=subprocess.DEVNULL
            )
            return int(out.strip().splitlines()[0].strip())

        # AMD (ROCm): parse VRAM Total Memory from rocm-smi output
        elif shutil.which("rocm-smi"):
            out = subprocess.check_output(
                ["rocm-smi", "--showmeminfo", "VRAM"], text=True, stderr=subprocess.DEVNULL
            )
            m = re.search(r"VRAM Total Memory \(B\):\s*(\d+)", out)
            if m:
                return int(int(m.group(1)) / 1048576)

        # AMD (amdsmi): same parsing via amdsmi
        elif shutil.which("amdsmi"):
            out = subprocess.check_output(
                ["amdsmi", "--showmeminfo"], text=True, stderr=subprocess.DEVNULL
            )
            m = re.search(r"VRAM Total Memory \(B\):\s*(\d+)", out)
            if m:
                return int(int(m.group(1)) / 1048576)
    except Exception:
        logger.debug('ignored exception', exc_info=True)
        pass
    return 0



def _cgroup_root() -> Path:
    """Find the cgroup filesystem root (v1 or v2), honoring the test override."""
    return Path(os.environ.get("PDFS_TO_EPUB_CGROUP_ROOT", "/sys/fs/cgroup"))


def _cgroup_self_path() -> str:
    """Path of this process's cgroup from /proc/self/cgroup (v2)."""
    try:
        with open("/proc/self/cgroup", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line.startswith("0::"):
                    return line[3:]
    except Exception:
        logger.debug('ignored exception', exc_info=True)
        pass
    return "/"


def _cgroup_v2_cpu_cores(root: Path, rel: str) -> int | None:
    """Read cgroup v2 cpu.max → core count (ceil of quota/period)."""
    try:
        with open(root / rel.lstrip("/") / "cpu.max", encoding="utf-8") as f:
            parts = f.read().split()
        if not parts or parts[0] == "max":
            return None
        quota, period = int(parts[0]), int(parts[1]) if len(parts) > 1 else 100000
        if period <= 0:
            return None
        return max(1, -(-quota // period))  # ceil
    except Exception:
        logger.debug('ignored exception', exc_info=True)
        return None


def _cgroup_v2_memory_mb(root: Path, rel: str) -> int | None:
    """Read cgroup v2 memory.max → MB."""
    try:
        with open(root / rel.lstrip("/") / "memory.max", encoding="utf-8") as f:
            val = f.read().strip()
        if not val or val == "max":
            return None
        return int(val) // (1024 * 1024)
    except Exception:
        logger.debug('ignored exception', exc_info=True)
        return None


def _cgroup_v1_limits(root: Path) -> tuple[int | None, int | None]:
    """Read cgroup v1 cpu.cfs_quota_us and memory.limit_in_bytes."""
    cpu = mem = None
    try:
        with open("/proc/self/cgroup", encoding="utf-8") as f:
            entries = [line.strip() for line in f if line.strip()]
        for e in entries:
            fields = e.split(":")
            if len(fields) != 3 or fields[0] == "0":
                continue
            _, controller, rel = fields
            rel = rel.lstrip("/")
            if controller == "cpu":
                try:
                    with open(root / "cpu" / rel / "cpu.cfs_quota_us") as f:
                        quota = int(f.read().strip())
                    with open(root / "cpu" / rel / "cpu.cfs_period_us") as f:
                        period = int(f.read().strip())
                    if quota > 0 and period > 0:
                        cpu = max(1, -(-quota // period))
                except Exception:
                    logger.debug('ignored exception', exc_info=True)
                    pass
            elif controller == "memory":
                try:
                    with open(root / "memory" / rel / "memory.limit_in_bytes") as f:
                        val = int(f.read().strip())
                    # v1 limit with no limit is huge (>= host RAM threshold)
                    if val < 1 << 62:
                        mem = val // (1024 * 1024)
                except Exception:
                    logger.debug('ignored exception', exc_info=True)
                    pass
    except Exception:
        pass
    return cpu, mem


def _cgroup_limits() -> tuple[int | None, int | None]:
    """Combined cgroup-derived (cores, memory_mb) limits, v2 first then v1 fallback."""
    root = _cgroup_root()
    rel = _cgroup_self_path()
    cpu = _cgroup_v2_cpu_cores(root, rel)
    mem = _cgroup_v2_memory_mb(root, rel)
    if cpu is None or mem is None:
        v1_cpu, v1_mem = _cgroup_v1_limits(root)
        cpu = cpu if cpu is not None else v1_cpu
        mem = mem if mem is not None else v1_mem
    return cpu, mem


@cache
def detect_cpu_cores() -> int:
    """Detect the number of CPU cores.

    Returns:
        Number of CPU cores.
    """
    try:
        cpu, _ = _cgroup_limits()
        if cpu:
            return cpu
        return os.cpu_count() or 1
    except Exception:
        logger.debug('ignored exception', exc_info=True)
        return 1


@cache
def detect_ram_mb() -> int:
    """Detect total system RAM in MB.

    Returns:
        Total RAM in megabytes, or 0 if detection fails.
    """
    try:
        _, mem = _cgroup_limits()
        if mem:
            return mem
        with open("/proc/meminfo", encoding="utf-8") as f:
            for line in f:
                if line.startswith("MemTotal:"):
                    # MemTotal is in kB; convert to MB
                    return int(line.split()[1]) // 1024
    except Exception:
        logger.debug('ignored exception', exc_info=True)
        pass
    return 0


@cache
def detect_cpu_model() -> str:
    """Detect CPU model name.

    Returns:
        CPU model name string, or "unknown".
    """
    try:
        with open("/proc/cpuinfo", encoding="utf-8") as f:
            for line in f:
                m = re.match(r"model name\s*:\s*(.*)", line)
                if m:
                    return m.group(1).strip()
    except Exception:
        logger.debug('ignored exception', exc_info=True)
        pass
    return "unknown"


@cache
def detect_gpu_vendor() -> str:
    """Detect GPU vendor.

    Returns:
        GPU vendor string, or "unknown".
    """
    if shutil.which("nvidia-smi") or shutil.which("nvcc"):
        return "nvidia"
    if shutil.which("rocm-smi") or shutil.which("rocminfo") or shutil.which("amdsmi"):
        return "amd"
    if shutil.which("intel-smi") or shutil.which("xpu-smi"):
        return "intel"

    try:
        with open("/proc/driver/nvidia/gpu") as f:
            return f.read().strip()
    except Exception:
        logger.debug('ignored exception', exc_info=True)
        pass
    return "unknown"


@cache
def detect_gpu_vendor_and_name() -> tuple[str, str]:
    """Detect GPU vendor and name.

    Returns:
        Tuple of (vendor, model name).
    """
    vendor = detect_gpu_vendor()
    try:
        if vendor == "nvidia" and shutil.which("nvidia-smi"):
            out = subprocess.check_output(
                ["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
                text=True, stderr=subprocess.DEVNULL
            )
            return ("nvidia", out.strip().strip().strip('"'))
        elif vendor == "amd":
            if shutil.which("rocm-smi"):
                out = subprocess.check_output(
                    ["rocm-smi", "--showproductname"],
                    text=True, stderr=subprocess.DEVNULL
                )
                m = re.search(r"Card Series:\s*(.+)", out)
                if m:
                    return ("amd", m.group(1).strip())
                lines = out.strip().split("\n")
                if lines:
                    return ("amd", lines[0].strip())
            elif shutil.which("amdsmi"):
                out = subprocess.check_output(
                    ["amdsmi", "--showproductname"],
                    text=True, stderr=subprocess.DEVNULL
                )
                lines = out.strip().split("\n")
                if lines:
                    return ("amd", lines[0].strip())
            else:
                return ("amd", "AMD GPU")
    except Exception:
        logger.debug('ignored exception', exc_info=True)
        pass
    return ("unknown", "unknown")


def detect_hardware() -> dict:
    """Detect hardware and return a dictionary of detected values.

    Returns:
        Dictionary containing:
            - "cores": number of CPU cores
            - "model": CPU model name
            - "ram_mb": total RAM in MB
            - "vram_mb": total VRAM in MB
            - "gpu_name": GPU model name
            - "gpu_vendor": GPU vendor
    """
    return {
        "cores": detect_cpu_cores(),
        "model": detect_cpu_model(),
        "ram_mb": detect_ram_mb(),
        "vram_mb": detect_vram_mb(),
        "gpu_name": detect_gpu_vendor_and_name()[1],
        "gpu_vendor": detect_gpu_vendor(),
    }


def auto_parallel(vram_mb: int, cpu_cores: int = 1, ram_mb: int = 0) -> int:
    """Auto-detect number of parallel inference workers based on VRAM/CPU.

    GPU VRAM is the primary driver; CPU cores cap the result.
    RAM is considered only for CPU-only systems.

    Args:
        vram_mb: GPU VRAM in MB.
        cpu_cores: Number of CPU cores.
        ram_mb: Total system RAM in MB.

    Returns:
        Recommended number of parallel workers.
    """
    if vram_mb is None or vram_mb == 0:
        # No GPU: use CPU cores, capped at 4 for reasonable parallelism
        return min(cpu_cores, 4)

    if vram_mb >= 16384:
        n = 8
    elif vram_mb >= 8192:
        n = 4
    elif vram_mb >= 4096:
        n = 2
    else:
        # Small GPU: conservative
        n = 2

    # Cap by CPU cores
    n = min(n, cpu_cores)
    return max(1, n)


def auto_batch_size(
    vram_mb: int, cpu_cores: int = 1, ram_mb: int = 0
) -> int:
    """Auto-detect detector batch size based on VRAM/RAM.

    Args:
        vram_mb: GPU VRAM in MB.
        cpu_cores: Number of CPU cores.
        ram_mb: Total system RAM in MB.

    Returns:
        Recommended detector batch size.
    """
    if vram_mb is None or vram_mb == 0:
        # No GPU: use RAM as proxy
        if ram_mb >= 16384:
            return 32
        elif ram_mb >= 8192:
            return 16
        else:
            return 8

    if vram_mb >= 16384:
        return 64
    elif vram_mb >= 8192:
        return 48
    elif vram_mb >= 4096:
        return 32
    else:
        return 16


if __name__ == "__main__":
    import json

    # CLI entry point: print detected hardware as JSON
    hw = detect_hardware()
    print(json.dumps(hw, indent=2))