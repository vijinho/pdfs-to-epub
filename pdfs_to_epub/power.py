"""Power sampling for benchmark runs (roadmap item 43).

Purpose: measure CPU+GPU package power over a run so benchmark rows carry an
energy view (Wh, pages/kWh) — the cost dimension electricity pricing makes
relevant (UK Economy 7 overnight tariffs run at ~1/3 of the day rate; the
window option schedules conversion into them — docs/user/user-guide.md).

Inputs: nothing from the caller beyond start()/stop() around the measured
window; platform probes read /sys/class/powercap (Linux RAPL), the DRM hwmon
power rails + nvidia-smi (Linux GPU), and powermetrics under `sudo -n`
(macOS — needs the scoped sudoers entry in docs/user/setup-macos.md; without it
the sampler degrades to "unavailable" and never prompts, so cron/inbox runs
cannot hang on a password).

Outputs: PowerSampler.stop() -> measurements dict
    {"cpu_w", "gpu_w", "total_w", "seconds", "source"} — mean watts over the
    net measurement window (window sleeps subtracted via add_inactive), and
    source names what was actually read ("unavailable" when nothing was).
    benchlog.build_row turns these into energy_wh / pages_per_kwh.

Pipeline position: benchmarking sits beside the conversion path — the sampler
wraps a measured window like the benchmark row itself; best-effort everywhere,
never raises into the run (mirrors the hardware/fingerprint probes).

Usage:
    >>> from pdfs_to_epub.power import PowerSampler
    >>> s = PowerSampler()
    >>> s.start()
    >>> result = s.stop()
    >>> result["source"] in ("rapl+nvidia", "rapl+amd", "powermetrics",
    ...                      "unavailable", "rapl", "nvidia", "amd")
    True
"""

import logging
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# Linux poll interval (seconds). 1 s averages out short spikes; the NVIDIA
# path costs one nvidia-smi call per poll (~50 ms) — tolerable at 1 Hz.
SAMPLE_INTERVAL = 1.0

# macOS powermetrics sample interval (ms) — 1 s averages out spikes.
_MACOS_SAMPLE_MS = 1000

# A GPU power rail value above this is physically impossible as milliwatts
# (> 1000 W), so the file reports micro-watts. Verified on the AMD host
# 2026-12-28: power1_cap_default reads 315000000 for the RX 7900 XTX = 315 W
# in µW. The rule converges for both unit conventions: mW-scale values (< 1e6) are
# divided by 1e3, µW-scale values by 1e6.
_HWMON_MW_THRESHOLD = 1_000_000


def _mean(values: list[float]) -> float | None:
    """Mean of a sample list; None when empty (nothing was sampled)."""
    return sum(values) / len(values) if values else None


# ── Linux CPU: RAPL energy counter ────────────────────────────────────────

def _rapl_zone(base: Path = Path("/sys/class/powercap")) -> Path | None:
    """Return the RAPL package zone with a readable energy counter, or None.

    Matches `intel-rapl:N` zones (the package level; the `:N:M` children are
    per-domain splits). AMD exposes the same sysfs layout under an
    intel-rapl-style name (verified on the AMD host 2026-12-28), so the probe
    is layout-based, not name-trusted.
    """
    if not base.is_dir():
        return None
    candidates = [p for p in sorted(base.iterdir())
                  if re.fullmatch(r"intel-rapl:\d+", p.name)
                  and (p / "energy_uj").is_file()]
    return candidates[0] if candidates else None


def _rapl_energy_uj(zone: Path) -> int | None:
    """Read the RAPL energy counter (µJ); None when unreadable."""
    try:
        return int((zone / "energy_uj").read_text().strip())
    except (OSError, ValueError):
        return None


def _rapl_max_uj(zone: Path) -> int:
    """Read the counter's wrap value (energy_uj_max); 0 when absent (no wrap fix)."""
    try:
        return int((zone / "energy_uj_max").read_text().strip())
    except (OSError, ValueError):
        return 0


# ── Linux GPU: vendor-dispatched power reads ──────────────────────────────

def _nvidia_gpu_w() -> float | None:
    """NVIDIA GPU power draw in watts via nvidia-smi; None when unavailable."""
    if not shutil.which("nvidia-smi"):
        return None
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=power.draw", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5, check=True).stdout
        return float(out.strip().splitlines()[0])
    except Exception:
        logger.debug("nvidia-smi power probe failed", exc_info=True)
        return None


def _amd_gpu_w(drm_root: Path = Path("/sys/class/drm")) -> float | None:
    """AMD GPU power in watts via the DRM hwmon power1_average rail.

    Picks the rail with the highest power1_cap_default (the dGPU, not an idle
    iGPU on hybrid machines), then applies the µW/mW sanity rule (values
    above _HWMON_MW_THRESHOLD are micro-watts).
    """
    best: tuple[int, Path] | None = None
    for avg in sorted(drm_root.glob("card*/device/hwmon/hwmon*/power1_average")):
        try:
            cap = int(avg.with_name("power1_cap_default").read_text().strip())
        except (OSError, ValueError):
            continue
        if best is None or cap > best[0]:
            best = (cap, avg)
    if best is None:
        return None
    try:
        raw = int(best[1].read_text().strip())
    except (OSError, ValueError):
        return None
    return raw / 1e6 if raw > _HWMON_MW_THRESHOLD else raw / 1e3


def _linux_gpu_w(vendor: str) -> float | None:
    """GPU power by vendor (shared hardware.py probe); None when unknown."""
    if vendor == "nvidia":
        return _nvidia_gpu_w()
    if vendor == "amd":
        return _amd_gpu_w()
    return None


# ── macOS: powermetrics under sudo -n ─────────────────────────────────────

def _macos_power_lines(text: str) -> tuple[list[float], list[float]]:
    """Parse powermetrics output into (cpu_watts, gpu_watts) sample lists.

    Matches "CPU power: X mW" / "GPU power: X mW" lines case-insensitively
    (powermetrics label casing varies across macOS versions) and converts
    mW → W. Lines that match nothing simply yield empty lists.
    """
    cpu = [float(m) / 1000.0 for m in
           re.findall(r"cpu\s+power:\s*([\d.]+)\s*mW", text, re.IGNORECASE)]
    gpu = [float(m) / 1000.0 for m in
           re.findall(r"gpu\s+power:\s*([\d.]+)\s*mW", text, re.IGNORECASE)]
    return cpu, gpu


class PowerSampler:
    """Sample CPU+GPU package power across a measured window (item 43).

    start() launches the platform backend — a polling thread on Linux (RAPL
    energy-counter deltas for CPU; nvidia-smi or the AMD hwmon rail for GPU),
    a `sudo -n powermetrics` subprocess on macOS (never prompts, so unattended
    runs degrade instead of hanging). stop() ends sampling and returns
    {"cpu_w", "gpu_w", "total_w", "seconds", "source"} — mean watts over the
    net window, with window-sleep time subtracted via add_inactive (the
    energy figure must reflect conversion work, not idle time inside a
    window pause). Never raises: any failed probe degrades that component to
    None, and source names what was actually read ("unavailable" when
    nothing was). total_w sums the known components (both when measured,
    else the one known — source names which).
    """

    def __init__(self, interval: float = SAMPLE_INTERVAL) -> None:
        """Build a sampler; the platform backend is chosen at start()."""
        self.interval = interval
        self._backend = ""
        self._stop_evt = threading.Event()
        self._thread: threading.Thread | None = None
        self._cpu_samples: list[float] = []
        self._gpu_samples: list[float] = []
        self._gpu_vendor = ""
        self._rapl: Path | None = None
        self._inactive = 0.0
        self._t0 = 0.0
        self._lock = threading.Lock()

    # ── lifecycle ──────────────────────────────────────────────────────────

    def start(self) -> None:
        """Begin sampling on the current platform (best-effort, never raises).

        unknown/windows/bsd platforms keep the sampler unavailable — power
        is a benchmarking convenience, not a platform requirement, so no
        UnsupportedPlatformError here (unlike platform.py's hard dispatch).
        """
        self._t0 = time.monotonic()
        from .platform import detect_platform
        plat = detect_platform()
        try:
            if plat == "linux":
                self._backend = "linux"
                self._start_linux()
            elif plat == "macos":
                self._backend = "macos"
                self._start_macos()
        except Exception:
            logger.debug("power sampler start failed on %s", plat, exc_info=True)

    def _start_linux(self) -> None:
        """Start the Linux polling thread (RAPL CPU + vendor GPU reads)."""
        from .hardware import detect_gpu_vendor
        self._gpu_vendor = detect_gpu_vendor()
        self._rapl = _rapl_zone()
        self._thread = threading.Thread(target=self._linux_loop, daemon=True)
        self._thread.start()

    def _linux_loop(self) -> None:
        """Poll RAPL energy deltas + GPU power every self.interval until stopped.

        The CPU path integrates the RAPL energy counter between consecutive
        polls (delta µJ / delta s = watts); the first poll only establishes
        the baseline. A negative delta means the counter wrapped — the wrap
        value is added when readable.
        """
        wrap = _rapl_max_uj(self._rapl) if self._rapl is not None else 0
        prev: tuple[int, float] | None = None
        while not self._stop_evt.wait(self.interval):
            if self._rapl is not None:
                energy = _rapl_energy_uj(self._rapl)
                now = time.monotonic()
                if energy is not None:
                    if prev is not None:
                        d_energy = energy - prev[0]
                        d_t = now - prev[1]
                        if d_t > 0:
                            if d_energy < 0 and wrap:
                                d_energy += wrap
                            if d_energy >= 0:
                                with self._lock:
                                    self._cpu_samples.append(d_energy / (d_t * 1e6))
                    prev = (energy, now)
            gpu_w = _linux_gpu_w(self._gpu_vendor)
            if gpu_w is not None:
                with self._lock:
                    self._gpu_samples.append(gpu_w)

    def _start_macos(self) -> None:
        """Start the macOS sampling thread (per-sample powermetrics calls).

        Each iteration runs `sudo -n powermetrics --samplers cpu_power,gpu_power
        -i 1000 -n 1` — a finite invocation that samples for 1 s and exits,
        flushing its output naturally. A long-lived `-n 0` process cannot be
        used: powermetrics block-buffers when piped and loses the buffer on
        SIGTERM (verified on an M1 machine 2026-12-28 — a killed `-n 0` run yielded zero
        samples, `-n 1` invocations always flush). `sudo -n` never prompts:
        without the scoped sudoers entry (docs/user/setup-macos.md) every call
        fails fast and the run degrades to "unavailable" — unattended runs
        (cron/inbox) can never hang on a password.
        """
        if shutil.which("powermetrics") is None:
            return
        self._thread = threading.Thread(target=self._macos_loop, daemon=True)
        self._thread.start()

    def _macos_loop(self) -> None:
        """Sample once per iteration via finite powermetrics calls until stopped.

        Each call takes ~1.4 s (1 s sampling + process overhead), so the
        effective rate is ~0.7 Hz — ample for averaging a benchmark run.
        A failed call (missing sudoers entry, transient probe error) is
        logged and skipped; the source stays "unavailable" when nothing
        ever parsed.
        """
        while not self._stop_evt.wait(self.interval):
            try:
                out = subprocess.run(
                    ["sudo", "-n", "powermetrics", "--samplers", "cpu_power,gpu_power",
                     "-i", str(_MACOS_SAMPLE_MS), "-n", "1"],
                    capture_output=True, text=True, timeout=10, check=True).stdout
            except Exception:
                logger.debug("powermetrics sample failed", exc_info=True)
                continue
            cpu_m, gpu_m = _macos_power_lines(out)
            with self._lock:
                self._cpu_samples.extend(cpu_m)
                self._gpu_samples.extend(gpu_m)

    def add_inactive(self, seconds: float) -> None:
        """Subtract window-sleep time so the energy figure reflects work only."""
        if seconds > 0:
            self._inactive += seconds

    def stop(self) -> dict[str, Any]:
        """End sampling; return the measurements dict (never raises).

        Returns:
            {"cpu_w", "gpu_w", "total_w", "seconds", "source"} — mean watts
            per component over the net window (elapsed minus window sleeps,
            floored at 0), and source naming the probes that actually
            produced samples ("unavailable" when none did).
        """
        self._stop_evt.set()
        if self._thread is not None:
            self._thread.join(timeout=15)

        elapsed = max(0.0, time.monotonic() - self._t0)
        net_seconds = max(0.0, elapsed - self._inactive)

        cpu_w = _mean(self._cpu_samples)
        gpu_w = _mean(self._gpu_samples)

        sources: list[str] = []
        if self._backend == "macos":
            if self._cpu_samples or self._gpu_samples:
                sources.append("powermetrics")
        else:
            if cpu_w is not None:
                sources.append("rapl")
            if gpu_w is not None:
                sources.append(self._gpu_vendor or "gpu")

        total_w: float | None = None
        known = [w for w in (cpu_w, gpu_w) if w is not None]
        if known:
            total_w = sum(known)

        return {
            "cpu_w": round(cpu_w, 2) if cpu_w is not None else None,
            "gpu_w": round(gpu_w, 2) if gpu_w is not None else None,
            "total_w": round(total_w, 2) if total_w is not None else None,
            "seconds": round(net_seconds, 1),
            "source": "+".join(sources) if sources else "unavailable",
        }