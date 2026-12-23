"""Hardware detection utilities."""

import re
import shutil
import subprocess
from pathlib import Path
import os
from functools import lru_cache


@lru_cache(maxsize=None)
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
        pass
    return 0


@lru_cache(maxsize=None)
def detect_cpu_cores() -> int:
    """Detect the number of CPU cores.

    Returns:
        Number of CPU cores.
    """
    try:
        return os.cpu_count() or 1
    except Exception:
        return 1


@lru_cache(maxsize=None)
def detect_ram_mb() -> int:
    """Detect total system RAM in MB.

    Returns:
        Total RAM in megabytes, or 0 if detection fails.
    """
    try:
        with open("/proc/meminfo", "r", encoding="utf-8") as f:
            for line in f:
                if line.startswith("MemTotal:"):
                    # MemTotal is in kB; convert to MB
                    return int(line.split()[1]) // 1024
    except Exception:
        pass
    return 0


@lru_cache(maxsize=None)
def detect_cpu_model() -> str:
    """Detect CPU model name.

    Returns:
        CPU model name string, or "unknown".
    """
    try:
        with open("/proc/cpuinfo", "r", encoding="utf-8") as f:
            for line in f:
                m = re.match(r"model name\s*:\s*(.*)", line)
                if m:
                    return m.group(1).strip()
    except Exception:
        pass
    return "unknown"


@lru_cache(maxsize=None)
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
        with open("/proc/driver/nvidia/gpu", "r") as f:
            return f.read().strip()
    except Exception:
        pass
    return "unknown"


@lru_cache(maxsize=None)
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
