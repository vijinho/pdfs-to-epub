"""Hardware detection utilities.

Purpose: probe the local machine (CPU, RAM, VRAM, GPU vendor/name) and derive
auto-detected parallel-worker / batch defaults for the pipeline.

Inputs: none (reads /proc, cgroup files, sysctl on macOS, nvidia-smi/rocm-smi/
amdsmi/intel-smi binaries, and the PDFS_TO_EPUB_CGROUP_ROOT test override env var).

Outputs: dicts/ints/strs consumed by pipeline.py, settings.py, cli.py,
surya_worker.py, verify.py and the GUI hardware bar.

Pipeline position: runs right after conda activation and before the settings
default-resolution stage (settings precedence: CLI flag > env var >
settings.yml > hardware auto-detection). Used for the --detect report, the
GPU-drift check in verify.py, and auto-detected worker counts.
"""

import logging
import os
import re
import shutil
import subprocess
from functools import cache
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# Cap (seconds) for the smi/sysctl probe subprocesses. A hung probe raises
# TimeoutExpired, which the surrounding try/except turns into a fall-through
# to the next probe / CPU-only result — never a stalled pipeline
# (docs/dev/security.md: every external tool call carries an explicit timeout).
_PROBE_TIMEOUT_S = 15


def _probe(argv: list[str]) -> str | None:
    """Run one hardware probe command; return stripped stdout or None on failure.

    The shared probe primitive (cohesion pass step 21 / A18): every detection
    probe is a bounded subprocess.check_output with DEVNULL stderr and
    _PROBE_TIMEOUT_S, degrading to None rather than stalling detection
    (docs/dev/security.md: explicit timeouts on every external call; B27).
    The result is stripped — an empty successful probe yields "" (callers
    decide whether empty means failure); any exception yields None.
    """
    try:
        out = subprocess.check_output(
            argv, text=True, stderr=subprocess.DEVNULL, timeout=_PROBE_TIMEOUT_S,
        )
    except Exception:
        logger.debug("hardware probe failed: %s", " ".join(argv), exc_info=True)
        return None
    return out.strip()


def _sysctl(key: str) -> str | None:
    """Read one macOS sysctl key; stripped value or None on any failure (B27).

    macOS-only: callers gate on detect_platform() == "macos" first — sysctl is
    not present on Linux/Windows. Bounded by _PROBE_TIMEOUT_S so a hung probe
    degrades to unknown/0 rather than stalling detection. Thin delegation to
    the shared _probe owner (cohesion pass step 21 / A18).
    """
    return _probe(["sysctl", "-n", key]) or None


@cache
def _macos_gpu_chip() -> str | None:
    """Apple GPU chip name via `system_profiler SPDisplaysDataType` (roadmap 32).

    Returns the "Chipset Model" value (e.g. "Apple M1 Pro"), or None when the
    probe is absent/fails/unparsable. Bounded by _PROBE_TIMEOUT_S like the
    other probes. Intel Macs (non-Apple dGPUs) parse a name too — callers
    decide whether the name marks an Apple chip.
    """
    if not shutil.which("system_profiler"):
        return None
    out = _probe(["system_profiler", "SPDisplaysDataType"])
    if out is None:
        return None
    m = re.search(r"Chipset Model:\s*(.+)", out)
    return m.group(1).strip() if m else None


@cache
def detect_vram_mb() -> int:
    """Detect total VRAM in MB.

    Returns:
        Total VRAM in megabytes, or 0 if no GPU detected.
    """
    # NVIDIA: query total memory via nvidia-smi (fall through on failure)
    if shutil.which("nvidia-smi"):
        out = _probe(["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"])
        if out is not None:
            try:
                # Take the first GPU's line; strip and parse the bare MB integer
                return int(out.splitlines()[0].strip())
            except Exception:
                # Probe failed/malformed: log at debug and fall through to AMD probes
                logger.debug("nvidia-smi probe failed, trying AMD", exc_info=True)

    # AMD (ROCm): parse VRAM Total Memory from rocm-smi output
    if shutil.which("rocm-smi"):
        out = _probe(["rocm-smi", "--showmeminfo", "VRAM"])
        if out is not None:
            m = re.search(r"VRAM Total Memory \(B\):\s*(\d+)", out)
            if m:
                # Bytes -> MiB
                return int(int(m.group(1)) / 1048576)

    # AMD (amdsmi): same parsing via amdsmi
    if shutil.which("amdsmi"):
        out = _probe(["amdsmi", "--showmeminfo"])
        if out is not None:
            m = re.search(r"VRAM Total Memory \(B\):\s*(\d+)", out)
            if m:
                return int(int(m.group(1)) / 1048576)

    # Apple Silicon (roadmap 32): no discrete VRAM — unified memory is the
    # GPU-addressable pool, reported as the VRAM approximation so the
    # auto-detection tiers can size the GPU (documented as an approximation
    # in docs/user/surya.md). Same source as detect_ram_mb (sysctl hw.memsize,
    # bytes -> MB); failures degrade to 0 (CPU-only) as before.
    from .platform import detect_platform
    if detect_platform() == "macos":
        val = _sysctl("hw.memsize")
        if val is not None:
            try:
                return int(val) // (1024 * 1024)
            except ValueError:
                logger.debug("sysctl hw.memsize unparsable: %r", val)
    # No GPU probe succeeded: report 0 (callers treat 0 as CPU-only)
    return 0



def _cgroup_root() -> Path:
    """Find the cgroup filesystem root (v1 or v2), honoring the test override."""
    # Test override via env var; otherwise the standard mount point
    return Path(os.environ.get("PDFS_TO_EPUB_CGROUP_ROOT", "/sys/fs/cgroup"))


def _cgroup_self_path() -> str:
    """Path of this process's cgroup from /proc/self/cgroup (v2)."""
    try:
        with open("/proc/self/cgroup", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                # v2 unified hierarchy lines look like "0::/path"
                if line.startswith("0::"):
                    return line[3:]
    except Exception:
        logger.debug('ignored exception', exc_info=True)
        pass
    # Fallback to root cgroup if the v2 line is missing/unreadable
    return "/"


def _cgroup_v2_cpu_cores(root: Path, rel: str) -> int | None:
    """Read cgroup v2 cpu.max → core count (ceil of quota/period)."""
    try:
        with open(root / rel.lstrip("/") / "cpu.max", encoding="utf-8") as f:
            parts = f.read().split()
        # "max" quota means no CPU limit; missing data also means unlimited
        if not parts or parts[0] == "max":
            return None
        # Default period when the file omits it is the kernel default 100ms
        quota, period = int(parts[0]), int(parts[1]) if len(parts) > 1 else 100000
        if period <= 0:
            return None
        # Ceil of quota/period expressed in cores; at least 1 core
        return max(1, -(-quota // period))  # ceil
    except Exception:
        logger.debug('ignored exception', exc_info=True)
        return None


def _cgroup_v2_memory_mb(root: Path, rel: str) -> int | None:
    """Read cgroup v2 memory.max → MB."""
    try:
        with open(root / rel.lstrip("/") / "memory.max", encoding="utf-8") as f:
            val = f.read().strip()
        # "max"/empty means unlimited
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
            # v1 lines: hierarchy:controller:path — skip v2 unified ("0") entries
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
                    # quota <= 0 means unlimited; require positive period too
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
    # Try v2 (unified hierarchy) first
    cpu = _cgroup_v2_cpu_cores(root, rel)
    mem = _cgroup_v2_memory_mb(root, rel)
    # Fall back to v1 per-controller files for any component v2 couldn't provide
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
        # Cgroup limit wins over host core count
        if cpu:
            return cpu
        return os.cpu_count() or 1
    except Exception:
        logger.debug('ignored exception', exc_info=True)
        return 1


@cache
def detect_ram_mb() -> int:
    """Detect total system RAM in MB.

    A cgroup memory limit wins when present (Linux containers, or the
    PDFS_TO_EPUB_CGROUP_ROOT test override on any platform). Host probe:
    /proc/meminfo MemTotal on Linux, sysctl hw.memsize on macOS (B27 —
    the /proc reads are Linux-only and returned 0 on Macs).

    Returns:
        Total RAM in megabytes, or 0 if detection fails.
    """
    try:
        _, mem = _cgroup_limits()
        # Cgroup limit wins over the host probe value
        if mem:
            return mem
        from .platform import detect_platform
        if detect_platform() == "macos":
            # macOS has no /proc/meminfo: hw.memsize is bytes; integer-divide
            # to MB so both host probes report one unit. Failures degrade to 0.
            val = _sysctl("hw.memsize")
            if val is None:
                return 0
            try:
                return int(val) // (1024 * 1024)
            except ValueError:
                logger.debug("sysctl hw.memsize unparsable: %r", val)
                return 0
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

    Linux: the /proc/cpuinfo "model name" line (unchanged). macOS: sysctl
    machdep.cpu.brand_string — B27 (the /proc read is Linux-only and returned
    "unknown" on Macs). Other platforms: "unknown".

    Returns:
        CPU model name string, or "unknown".
    """
    from .platform import detect_platform
    if detect_platform() == "macos":
        # Apple Silicon reports "Apple M1 Pro"-style strings; Intel Macs
        # report the CPU brand string — either way it is the model name.
        return _sysctl("machdep.cpu.brand_string") or "unknown"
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


# Test-overridable driver-file root (same pattern as _ACPI_DEVICE_ROOT —
# tests point the probe at a tmp path). The NVIDIA kernel driver writes it;
# presence marks the vendor (B112 — the vendor string, not the file content).
_NVIDIA_DRIVER_VERSION_FILE = Path("/proc/driver/nvidia/version")


@cache
def detect_gpu_vendor() -> str:
    """Detect GPU vendor.

    Returns:
        GPU vendor string, or "unknown".
    """
    # Prefer CLI probes (nvidia/amd/intel) before falling back to driver file
    if shutil.which("nvidia-smi") or shutil.which("nvcc"):
        return "nvidia"
    if shutil.which("rocm-smi") or shutil.which("rocminfo") or shutil.which("amdsmi"):
        return "amd"
    if shutil.which("intel-smi") or shutil.which("xpu-smi"):
        return "intel"

    from .platform import detect_platform
    if detect_platform() == "macos":
        # Apple Silicon: the GPU is the M-series chip's integrated GPU
        # (roadmap 32). Only Apple chips qualify ("Apple M1 Pro" etc.); an
        # Intel-Mac dGPU or a failed probe stays "unknown" — the /proc
        # fallback below is Linux-only and never fires on macOS.
        chip = _macos_gpu_chip()
        if chip and chip.startswith("Apple"):
            return "apple"
        return "unknown"

    # Last resort: the NVIDIA kernel driver's presence (B112). env.sh's GPU
    # check mirrors this — /proc/driver/nvidia/version existence
    # (scripts/lib/env.sh lines 52/244). The vendor string is what every
    # downstream comparison consumes; the model name stays unprobeable
    # without the CLI — detect_gpu_vendor_and_name reports "NVIDIA GPU" for
    # exactly this vendor-known/no-tool case. (The raw device-file content
    # used to ride out instead, so `vendor == "nvidia"` never matched.)
    if _NVIDIA_DRIVER_VERSION_FILE.exists():
        return "nvidia"
    return "unknown"


@cache
def detect_gpu_vendor_and_name() -> tuple[str, str]:
    """Detect GPU vendor and name.

    Returns:
        Tuple of (vendor, model name).
    """
    vendor = detect_gpu_vendor()
    try:
        if vendor == "nvidia":
            if shutil.which("nvidia-smi"):
                out = _probe(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"])
                if out is not None:
                    return ("nvidia", out.strip().strip('"'))
            # Vendor known (nvcc/driver present) but name unprobeable — report it.
            return ("nvidia", "NVIDIA GPU")
        elif vendor == "amd":
            if shutil.which("rocm-smi"):
                out = _probe(["rocm-smi", "--showproductname"])
                if out is not None:
                    m = re.search(r"Card Series:\s*(.+)", out)
                    if m:
                        return ("amd", m.group(1).strip())
                    lines = out.split("\n")
                    if lines:
                        return ("amd", lines[0].strip())
            elif shutil.which("amdsmi"):
                out = _probe(["amdsmi", "--showproductname"])
                if out is not None:
                    lines = out.split("\n")
                    if lines:
                        return ("amd", lines[0].strip())
            else:
                return ("amd", "AMD GPU")
        elif vendor == "apple":
            # Apple Silicon (roadmap 32): the chip name IS the GPU name
            # ("Apple M1 Pro"). detect_gpu_vendor only returns "apple" when
            # the system_profiler probe succeeded, so the name is available;
            # the @cache helper makes this a free call. "Apple GPU" guards a
            # cleared cache between the two probes.
            return ("apple", _macos_gpu_chip() or "Apple GPU")
    except Exception:
        logger.debug('ignored exception', exc_info=True)
        pass
    # Vendor detected but name unprobeable — report it instead of dropping to unknown.
    if vendor in ("nvidia", "amd"):
        return (vendor, "GPU")
    return ("unknown", "unknown")


# NPU/MLX accelerator probes (report-only — see detect_npu/detect_mlx).
# Best-effort, never raises; module-level roots so tests can point the
# probes at tmp dirs (same pattern as _cgroup_root / PDFS_TO_EPUB_CGROUP_ROOT).
_NPU_ACPI_IDS = frozenset({"AMDI0050"})  # AMD XDNA (Ryzen AI); extend per vendor
_ACPI_DEVICE_ROOT = Path("/sys/bus/acpi/devices")
_DEV_ROOT = Path("/dev")


@cache
def detect_npu() -> str | None:
    """Best-effort NPU detection — report-only, no inference path uses an NPU yet.

    The probe is reserved so a future NPU backend lands against a real
    fingerprint field instead of a new one; today it feeds the --info table,
    the benchmark hw fingerprint, and the GPU-not-enabled warning (so the
    "CPU will be used" claim covers every accelerator path).

    Linux: ACPI device ids for known NPUs (AMD XDNA "Ryzen AI" = AMDI0050),
    then the Linux accel subsystem char devices (/dev/accelN — NPUs and
    other accelerators expose themselves there). macOS: the Apple Neural
    Engine has no cheap userspace probe — None (not probeable).

    Returns:
        Human-readable NPU name, or None when no NPU is detected.
    """
    from .platform import detect_platform
    if detect_platform() == "macos":
        return None
    try:
        if _ACPI_DEVICE_ROOT.is_dir():
            for entry in _ACPI_DEVICE_ROOT.iterdir():
                if entry.name.split(":", 1)[0] in _NPU_ACPI_IDS:
                    return "AMD XDNA (Ryzen AI)"
        for dev in sorted(_DEV_ROOT.glob("accel*")):
            return f"NPU accelerator ({dev.name})"
    except Exception:
        logger.debug('ignored exception', exc_info=True)
    return None


@cache
def detect_mlx() -> bool:
    """Whether the MLX OCR stack is installed — report-only (roadmap 36: no action).

    Probes mlx_vlm — the package surya's experimental MLX backend runs
    through (opt-in via SURYA_INFERENCE_BACKEND=mlx + SURYA_MLX_MODEL;
    docs/user/surya.md §7). A plain import check: False wherever the package is
    absent, True where it is installed and inert until the env vars are set.
    The measured win is machine-class-conditional (1.64x on the 16 GB Mac,
    parity on 32 GB — docs/user/surya.md §7), which is why this reports rather
    than switches the backend default.
    """
    try:
        import importlib.util
        return importlib.util.find_spec("mlx_vlm") is not None
    except Exception:
        logger.debug('ignored exception', exc_info=True)
    return False


def detect_hardware() -> dict[str, Any]:
    """Detect hardware and return a dictionary of detected values.

    Returns:
        Dictionary containing:
            - "cores": number of CPU cores
            - "model": CPU model name
            - "ram_mb": total RAM in MB
            - "vram_mb": total VRAM in MB
            - "gpu_name": GPU model name
            - "gpu_vendor": GPU vendor
            - "npu": NPU name or None (detect_npu; report-only)
            - "mlx": whether the MLX OCR stack is installed (detect_mlx)
    """
    return {
        "cores": detect_cpu_cores(),
        "model": detect_cpu_model(),
        "ram_mb": detect_ram_mb(),
        "vram_mb": detect_vram_mb(),
        "gpu_name": detect_gpu_vendor_and_name()[1],
        "gpu_vendor": detect_gpu_vendor(),
        "npu": detect_npu(),
        "mlx": detect_mlx(),
    }


def auto_parallel(vram_mb: int, cpu_cores: int = 1, ram_mb: int = 0) -> int:
    """Auto-detect number of parallel inference workers based on VRAM/CPU.

    GPU VRAM is the primary driver; CPU cores cap the result.
    RAM is considered only for CPU-only systems.

    Tiers (docs/user/surya.md §4, compiled December 2026):
      - VRAM >= 20 GB: 8 (desktop RX 7900 XTX 24 GB)
      - VRAM 12-20 GB: 6 (mini PC RTX 5060 Ti 16 GB)
      - VRAM 8-12 GB: 4 (smaller NVIDIA/AMD cards)
      - VRAM 4-8 GB: 2
      - VRAM < 4 GB: 1
      - macOS with no VRAM probe (roadmap 32 fallback — Apple Silicon reports
        unified memory as VRAM, so this path is probe-failure only):
        1 (M1, <=9 cores) / 5 (M1 Pro, 10 cores) / 3 (M6, >=11 cores)
      - Other CPU-only: min(cores, 4), scaled down on low-RAM boxes

    Args:
        vram_mb: GPU VRAM in MB.
        cpu_cores: Number of CPU cores.
        ram_mb: Total system RAM in MB.

    Returns:
        Recommended number of parallel workers.
    """
    if vram_mb is None or vram_mb == 0:
        from .platform import detect_platform
        if detect_platform() == "macos":
            # Fallback when the Apple Silicon VRAM probe failed (roadmap 32:
            # unified memory normally reports as VRAM via detect_vram_mb) —
            # tier by core count, the discriminator between M1/M1 Pro/M6.
            if cpu_cores <= 9:
                return 1
            if cpu_cores == 10:
                return 5
            return 3
        # No GPU: CPU cores capped at 4, further scaled down on low-RAM boxes
        n = min(cpu_cores, 4)
        if ram_mb and ram_mb < 2048:
            n = min(n, 1)
        elif ram_mb and ram_mb < 8192:
            n = min(n, 2)
        return max(1, n)

    # GPU VRAM-tier thresholds
    if vram_mb >= 20480:
        n = 8
    elif vram_mb >= 12288:
        n = 6
    elif vram_mb >= 8192:
        n = 4
    elif vram_mb >= 4096:
        n = 2
    else:
        # Small GPU: conservative
        n = 1

    # Cap by CPU cores
    n = min(n, cpu_cores)
    return max(1, n)


def ocr_stream_budget(vram_mb: int, cpu_cores: int = 1, ram_mb: int = 0) -> int:
    """Comfortable ceiling for concurrent OCR streams (jobs × parallel) — roadmap 140.

    The auto_parallel tier is the measured comfortable intra-book worker count
    for the hardware class. The product jobs × parallel is the real GPU
    pressure (concurrent OCR streams); the fleet A/B (roadmap 119 — GPU-shared
    machine, 6 books ~277 pp: jobs=1 1281.3 s / jobs=2 988.7 s / jobs=4 768.3 s,
    one book failed) showed jobs=2 stayed comfortable while jobs=4 stretched
    per-book durations. The budget is 2× the tier: the line between the
    comfortable and the stretched. Best-effort heuristic — callers surface,
    never clamp.
    """
    return 2 * auto_parallel(vram_mb, cpu_cores, ram_mb)


def oversubscription_warning(jobs: int, parallel: int, vram_mb: int,
                             cpu_cores: int = 1, ram_mb: int = 0) -> str | None:
    """Soft notice when jobs × parallel exceeds the hardware's stream budget.

    Beyond the tier budget (ocr_stream_budget) per-book durations stretch
    under GPU contention (roadmap 119 A/B). Returns None when the product
    fits — never raises, never clamps: the run proceeds regardless (guidance,
    not a cap — roadmap 140). The message carries no internal item references
    (the CLI log convention).
    """
    product = max(1, jobs) * max(1, parallel)
    budget = ocr_stream_budget(vram_mb, cpu_cores, ram_mb)
    if product <= budget:
        return None
    return (f"WARNING: jobs×parallel = {product} concurrent OCR streams exceeds "
            f"the {budget}-stream budget for this hardware — per-book durations "
            f"may stretch under GPU contention; the run is not capped.")


def auto_dpi(vram_mb: int, cpu_cores: int = 1, ram_mb: int = 0) -> int:
    """Auto-detect OCR image DPI based on hardware (docs/user/surya.md §4).

    192 covers ≥16 GB VRAM desktops/mini PCs and Apple Silicon Macs with
    ≥16 GB unified memory (reported as VRAM, roadmap 32); everything else
    stays at 96 (low-RAM boxes; on Macs where the VRAM probe failed, the
    macOS RAM branch below still gives 192 at ≥24 GB RAM).

    Args:
        vram_mb: GPU VRAM in MB.
        cpu_cores: Number of CPU cores.
        ram_mb: Total system RAM in MB.

    Returns:
        Recommended image DPI (96 or 192).
    """
    if vram_mb and vram_mb >= 16384:
        return 192
    from .platform import detect_platform
    if detect_platform() == "macos" and ram_mb >= 24576:
        return 192
    return 96


def default_dpi() -> int:
    """Hardware-derived default OCR image DPI (single entry point)."""
    return auto_dpi(detect_vram_mb(), detect_cpu_cores(), detect_ram_mb())


# Roadmap 91: memory-proportional file-size ceiling calibration (docs/dev/design.md).
# K = MB of ceiling per GB of memory basis per tier unit. Derivation (fleet
# anchors, 2026-12-31): a CUDA laptop (~400 pp/h on dense scans — a 5500 pp
# reference book in flight ~13.5 h on the pre-cap CLI) completes ~1200 pp
# under the 3 h wall-time cap (item 89 default) ≈ 0.6–1.2 GB of dense scan;
# K = 10 lands the 16 GB / tier-6 fleet machines (an Apple M6 box, an RTX
# 5060 Ti laptop) at ~960 MB and the 24 GB / tier-8 desktop (RX 7900 XTX)
# at ~1.9 GB. The
# refinement path records measured fleet anchors (largest book completing
# within the cap) as they accumulate and re-calibrates K if they drift.
MAX_SIZE_MB_PER_GB_TIER = 10.0
MAX_SIZE_FALLBACK_MB = 512


def auto_max_size_mb(vram_mb: int, cpu_cores: int = 1, ram_mb: int = 0) -> int:
    """Auto-detect per-run file-size ceiling in MB (roadmap 91).

    Memory-proportional formula (maintainer decision, 2026-12-31):
    ``ceiling = K × (memory basis in GB) × tier``, where the basis is GPU
    VRAM when detected and system RAM otherwise (the ``auto_parallel`` basis
    rule), and the tier is the ``auto_parallel`` worker count — a
    machine-class proxy (a faster machine both holds more memory and sits in
    a higher tier, so the product double-counts memory class by design).
    K = ``MAX_SIZE_MB_PER_GB_TIER`` (10 MB per GB per tier — see the
    constant's derivation). No detectable memory → ``MAX_SIZE_FALLBACK_MB``
    (conservative — skip more rather than waste a wall-time slot on an
    unprocessable book). The ``--max-size auto`` flag selects this estimate;
    ``paths.filter_pdfs_by_size`` applies it at discovery.

    Args:
        vram_mb: GPU VRAM in MB.
        cpu_cores: Number of CPU cores.
        ram_mb: Total system RAM in MB.

    Returns:
        Per-run file-size ceiling in MB (>= 1).
    """
    tier = auto_parallel(vram_mb, cpu_cores, ram_mb)
    basis_mb = vram_mb or ram_mb
    if not basis_mb:
        return MAX_SIZE_FALLBACK_MB
    return max(1, round(MAX_SIZE_MB_PER_GB_TIER * (basis_mb / 1024) * tier))


def max_size_default_mb() -> int:
    """Hardware-derived default file-size ceiling in MB (single entry point, roadmap 91)."""
    return auto_max_size_mb(detect_vram_mb(), detect_cpu_cores(), detect_ram_mb())


if __name__ == "__main__":
    import json

    # CLI entry point: print detected hardware as JSON
    hw = detect_hardware()
    print(json.dumps(hw, indent=2))


def parallel_default() -> int:
    """Hardware-derived default inference worker count (single entry point)."""
    return auto_parallel(detect_vram_mb(), detect_cpu_cores(), detect_ram_mb())


def hardware_summary() -> dict[str, Any]:
    """Detect hardware and return display-ready values (incl. no-GPU fallback)."""
    hw = detect_hardware()
    gpu = hw.get("gpu_name") or ""
    if gpu in ("unknown", ""):
        gpu = "no GPU"
    return {**hw, "gpu_display": gpu}


@cache
def detect_arch() -> str:
    """Detect the CPU architecture (e.g. "x86_64", "arm64").

    Returns:
        Architecture string, or "unknown".
    """
    try:
        arch = os.uname().machine
        if arch:
            return arch
    except Exception:
        logger.debug('os.uname unavailable', exc_info=True)
    try:
        import platform
        return platform.machine() or "unknown"
    except Exception:
        return "unknown"


_GGML_LIB_NAMES = ("libggml-metal", "libggml-cuda", "libggml-hip")
_GGML_SEARCH_ROOTS = (
    "/usr/lib", "/usr/local/lib", "/opt/homebrew/lib",
    "/opt/homebrew/Cellar", "/usr/local/Cellar",
)


def _backend_lib_priority() -> tuple[str, ...]:
    """Return the ggml backend lib names to try, in priority order.

    Matches the detected GPU vendor so a stray CUDA lib in PATH does not
    shadow the real backend (e.g. a ROCm box whose PATH carries a CUDA lib).
    """
    from .platform import detect_platform

    plat = detect_platform()
    if plat == "macos":
        return ("libggml-metal",)
    vendor = detect_gpu_vendor()
    if vendor == "nvidia":
        return ("libggml-cuda",)
    if vendor == "amd":
        return ("libggml-hip",)
    return _GGML_LIB_NAMES


_GGML_MAX_DEPTH = 6  # depth cap, mirrors scripts/lib/env.sh maxdepth 6


@cache
def _find_lib(name: str) -> str | None:
    """Return the first {name}* file found within _GGML_SEARCH_ROOTS, or None."""
    for root in _GGML_SEARCH_ROOTS:
        root_path = Path(root)
        if not root_path.is_dir():
            continue
        root_str = str(root_path)
        try:
            for dirpath, dirnames, filenames in os.walk(root_path):
                depth = dirpath.count(os.sep) - root_str.count(os.sep) + 1
                if depth >= _GGML_MAX_DEPTH:
                    dirnames[:] = []
                for f in filenames:
                    if f.startswith(name):
                        p = Path(dirpath) / f
                        if p.is_file():
                            return str(p)
        except Exception:
            continue
    return None


@cache
def gpu_backend_lib() -> str | None:
    """Locate a ggml backend library (Metal/CUDA/HIP) for llama-server.

    Returns:
        Absolute path to the first backend lib found, or None.
    """
    for name in _backend_lib_priority():
        found = _find_lib(name)
        if found:
            return found
    return None


def gpu_enabled() -> bool:
    """Return True when a ggml GPU backend lib is present and a GPU is usable.

    macOS: Metal is implicit on Apple Silicon — backend lib presence decides.
    Linux: backend lib + a detected GPU vendor (nvidia/amd/intel).
    """
    lib = gpu_backend_lib()
    if lib is None:
        return False
    from .platform import detect_platform

    if detect_platform() == "macos":
        # Apple Silicon has an implicit Metal GPU — lib presence is the check.
        return True
    return detect_gpu_vendor() != "unknown"
