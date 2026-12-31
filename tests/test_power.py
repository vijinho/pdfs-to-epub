"""Power sampler (roadmap item 43) — platform backends, unit rules, measurements.

Hermetic: RAPL/hwmon files live in tmp_path, the NVIDIA and powermetrics
subprocesses are monkeypatched, and the platform dispatch is pinned per test —
no real /sys reads and no sudo anywhere in the suite.
"""

import subprocess
import time
from pathlib import Path

import pdfs_to_epub.platform as platform_mod
import pdfs_to_epub.power as power_mod
from pdfs_to_epub.power import (
    PowerSampler,
    _amd_gpu_w,
    _linux_gpu_w,
    _macos_power_lines,
    _nvidia_gpu_w,
    _rapl_energy_uj,
    _rapl_max_uj,
    _rapl_zone,
)

# ── B67: deterministic time ──────────────────────────────────────────────

class FakeClock:
    """Deterministic monotonic clock — the test advances it, the sampler reads it.

    Replaces real wall-clock timing in the sampler tests: start() captures the
    current value as the window origin and stop() measures against it, so
    advancing the clock by hand pins every timing assertion exactly.
    """

    def __init__(self, t: float = 0.0) -> None:
        self.t = t

    def monotonic(self) -> float:
        """Current fake monotonic time."""
        return self.t

    def advance(self, dt: float) -> None:
        """Move the clock forward by dt seconds."""
        self.t += dt


class FakeStopEvent:
    """Stop-event stand-in: wait() advances the clock and counts polls.

    Returns False for a fixed number of polls (each advancing the clock by the
    poll interval), then True — the sampling loop terminates deterministically
    with no wall-clock sleeps, so the number of samples and the window length
    are exact. set() ends it early if the test stops before the poll budget.
    """

    def __init__(self, clock: FakeClock, polls: int) -> None:
        self.clock = clock
        self.polls = polls
        self.n = 0
        self._set = False

    def wait(self, interval: float) -> bool:
        """Advance the clock by the poll interval; True once the budget is used."""
        if self._set or self.n >= self.polls:
            return True
        self.n += 1
        self.clock.advance(interval)
        return False

    def set(self) -> None:
        """Request termination (the loop's next wait returns True)."""
        self._set = True


# ── RAPL probes ──────────────────────────────────────────────────────────

def test_rapl_zone_selection(tmp_path):
    """_rapl_zone picks the shallow intel-rapl:N package zone; junk is skipped."""
    base = tmp_path / "powercap"
    base.mkdir()
    (base / "intel-rapl").mkdir()                       # no colon — not a zone
    (base / "intel-rapl:0").mkdir()
    (base / "intel-rapl:0" / "energy_uj").write_text("100")
    (base / "intel-rapl:0:0").mkdir()                   # per-domain child
    (base / "intel-rapl:0:0" / "energy_uj").write_text("50")
    (base / "other").mkdir()
    assert _rapl_zone(base).name == "intel-rapl:0"
    # A zone without energy_uj is not a candidate.
    (base / "intel-rapl:0" / "energy_uj").unlink()
    assert _rapl_zone(base) is None
    # Missing directory → None, never raises.
    assert _rapl_zone(tmp_path / "nope") is None


def test_rapl_reads(tmp_path):
    """_rapl_energy_uj / _rapl_max_uj parse ints; garbage and misses are None/0."""
    zone = tmp_path / "intel-rapl:0"
    zone.mkdir()
    (zone / "energy_uj").write_text("12345\n")
    (zone / "energy_uj_max").write_text("999\n")
    assert _rapl_energy_uj(zone) == 12345
    assert _rapl_max_uj(zone) == 999
    (zone / "energy_uj").write_text("not-an-int")
    assert _rapl_energy_uj(zone) is None
    assert _rapl_max_uj(zone) == 999  # the max file is untouched — still readable
    (zone / "energy_uj_max").unlink()
    assert _rapl_max_uj(zone) == 0    # missing file → 0 (no wrap handling)


# ── GPU probes ───────────────────────────────────────────────────────────

def test_nvidia_gpu_w(monkeypatch):
    """nvidia-smi power.draw parses to watts; absent binary or failure → None."""
    monkeypatch.setattr(power_mod.shutil, "which", lambda name: "/usr/bin/nvidia-smi")

    def fake_run(cmd, **kw):
        """Test helper: fake_run."""
        assert cmd[0] == "nvidia-smi" and "--query-gpu=power.draw" in cmd
        return subprocess.CompletedProcess(cmd, 0, stdout="25.03\n", stderr="")

    monkeypatch.setattr(power_mod.subprocess, "run", fake_run)
    assert _nvidia_gpu_w() == 25.03

    def boom(cmd, **kw):
        """Test helper: boom."""
        raise RuntimeError("probe failed")

    monkeypatch.setattr(power_mod.subprocess, "run", boom)
    assert _nvidia_gpu_w() is None
    # No nvidia-smi on PATH → None without spawning.
    monkeypatch.setattr(power_mod.shutil, "which", lambda name: None)
    assert _nvidia_gpu_w() is None


def _hwmon(root: Path, card: str, average: str, cap: str | None) -> None:
    """Write one fake AMD hwmon rail (average + optional cap_default)."""
    d = root / f"card{card}" / "device" / "hwmon" / "hwmon4"
    d.mkdir(parents=True, exist_ok=True)
    (d / "power1_average").write_text(average)
    if cap is not None:
        (d / "power1_cap_default").write_text(cap)


def test_amd_gpu_w_unit_rule(tmp_path):
    """µW-scale rails (> 1e6) divide by 1e6, mW-scale by 1e3 — verified on the AMD host."""
    root = tmp_path / "drm"
    root.mkdir()
    # the AMD host reality: cap 315000000 µW = 315 W, average 71000000 µW = 71 W.
    _hwmon(root, "1", "71000000", "315000000")
    assert _amd_gpu_w(root) == 71.0
    # B58: the mW card must WIN the selection to exercise the mW branch —
    # selection compares raw cap ints, so a realistic mW cap (180000) can
    # never beat a µW cap (315000000); the old fixture left the /1e3 branch
    # unreachable. A synthetic higher cap makes card0 (mW scale: average
    # 25000 < 1e6) win, so the mW conversion runs.
    _hwmon(root, "0", "25000", "400000000")
    assert _amd_gpu_w(root) == 25.0  # mW branch: 25000 / 1e3


def test_amd_gpu_w_edge_cases(tmp_path):
    """Missing cap files are skipped; no rails → None; torn average → None."""
    root = tmp_path / "drm"
    root.mkdir()
    _hwmon(root, "1", "50000", None)          # no cap → skipped
    assert _amd_gpu_w(root) is None
    _hwmon(root, "1", "50000", "100000")
    assert _amd_gpu_w(root) == 50.0
    (root / "card1" / "device" / "hwmon" / "hwmon4" / "power1_average").write_text("bad")
    assert _amd_gpu_w(root) is None
    assert _amd_gpu_w(tmp_path / "nope") is None  # missing drm root


def test_linux_gpu_w_dispatch(monkeypatch):
    """Vendor dispatch: nvidia/amd probe their backend; anything else → None."""
    monkeypatch.setattr(power_mod, "_nvidia_gpu_w", lambda: 11.0)
    monkeypatch.setattr(power_mod, "_amd_gpu_w", lambda: 22.0)
    assert _linux_gpu_w("nvidia") == 11.0
    assert _linux_gpu_w("amd") == 22.0
    assert _linux_gpu_w("apple") is None
    assert _linux_gpu_w("") is None


# ── macOS parsing ────────────────────────────────────────────────────────

def test_macos_power_lines_parses_real_format():
    """Parse the M1-verified powermetrics format (CPU/GPU Power: X mW lines)."""
    text = ("CPU Power: 101 mW\n"
            "GPU Power: 577 mW\n"
            "ANE Power: 0 mW\n"
            "Combined Power (CPU + GPU + ANE): 679 mW\n")
    cpu, gpu = _macos_power_lines(text)
    assert cpu == [0.101]
    assert gpu == [0.577]
    # Multiple samples are all collected (the caller averages).
    cpu2, gpu2 = _macos_power_lines(text + text)
    assert cpu2 == [0.101, 0.101] and gpu2 == [0.577, 0.577]
    # No power lines → empty lists (unavailable), and "Combined ..." never
    # matches the CPU/GPU patterns on its own.
    assert _macos_power_lines("Combined Power (CPU + GPU + ANE): 679 mW\n") == ([], [])
    assert _macos_power_lines("") == ([], [])


# ── sampler lifecycle ────────────────────────────────────────────────────

def test_sampler_linux_backend(monkeypatch, tmp_path):
    """Linux backend: RAPL counter deltas give CPU watts; GPU read averages."""
    monkeypatch.setattr(platform_mod, "detect_platform", lambda: "linux")
    monkeypatch.setattr(power_mod, "_rapl_zone", lambda: tmp_path / "zone")
    zone = tmp_path / "zone"
    zone.mkdir()
    (zone / "energy_uj_max").write_text("0")  # no wrap handling in this test

    # Counter advances 500000 µJ per read; at ~0.05 s polls that is ~10 W.
    counter = {"n": 0}

    def fake_read(z):
        """Test helper: fake_read."""
        counter["n"] += 1
        return counter["n"] * 500000

    monkeypatch.setattr(power_mod, "_rapl_energy_uj", fake_read)
    monkeypatch.setattr(power_mod, "_linux_gpu_w", lambda vendor: 25.0)
    import pdfs_to_epub.hardware as hardware_mod
    monkeypatch.setattr(hardware_mod, "detect_gpu_vendor", lambda: "nvidia")

    # B67: frozen clock + fixed poll budget — the timing asserts are exact.
    # 4 polls: the first establishes the RAPL baseline, the remaining 3 each
    # integrate 500000 µJ over the 0.05 s interval -> exactly 10 W; the window
    # is exactly 4 x 0.05 = 0.2 s.
    clock = FakeClock(100.0)
    monkeypatch.setattr(time, "monotonic", clock.monotonic)
    s = PowerSampler(interval=0.05)
    s._stop_evt = FakeStopEvent(clock, polls=4)
    s.start()
    s._thread.join(timeout=5)          # the loop ends by its own poll budget
    result = s.stop()
    assert result["gpu_w"] == 25.0
    assert result["cpu_w"] == 10.0     # 500000 µJ / 0.05 s, exact
    assert result["total_w"] == 35.0
    assert result["source"] == "rapl+nvidia"
    assert result["seconds"] == 0.2    # 4 polls x 0.05 s, exact


def test_sampler_linux_counter_wrap(monkeypatch, tmp_path):
    """A negative energy delta (counter wrap) adds the wrap value, not -W."""
    monkeypatch.setattr(platform_mod, "detect_platform", lambda: "linux")
    zone = tmp_path / "zone"
    zone.mkdir()
    (zone / "energy_uj_max").write_text("1000000")
    monkeypatch.setattr(power_mod, "_rapl_zone", lambda: zone)
    counter = {"n": 0}

    def fake_read(z):
        """Test helper: fake_read — 500000 µJ steps, wrapping at 1e6."""
        counter["n"] += 1
        return (counter["n"] * 500000) % 1000000

    monkeypatch.setattr(power_mod, "_rapl_energy_uj", fake_read)
    monkeypatch.setattr(power_mod, "_linux_gpu_w", lambda vendor: None)
    import pdfs_to_epub.hardware as hardware_mod
    monkeypatch.setattr(hardware_mod, "detect_gpu_vendor", lambda: "amd")

    # B67: frozen clock + fixed poll budget — exact asserts (no wall-clock).
    clock = FakeClock(0.0)
    monkeypatch.setattr(time, "monotonic", clock.monotonic)
    s = PowerSampler(interval=0.05)
    s._stop_evt = FakeStopEvent(clock, polls=4)
    s.start()
    s._thread.join(timeout=5)
    result = s.stop()
    # Every wrapped delta (-500000 + 1000000 = 500000 µJ over 0.05 s) is
    # exactly 10 W — never negative, never dropped.
    assert result["cpu_w"] == 10.0
    assert result["gpu_w"] is None
    assert result["source"] == "rapl"
    assert result["seconds"] == 0.2


def test_sampler_macos_backend(monkeypatch):
    """macOS backend: finite powermetrics calls parse to CPU/GPU watts."""
    monkeypatch.setattr(platform_mod, "detect_platform", lambda: "macos")
    monkeypatch.setattr(power_mod.shutil, "which", lambda name: "/usr/bin/powermetrics")

    def fake_run(cmd, **kw):
        """Test helper: fake_run."""
        assert cmd[:3] == ["sudo", "-n", "powermetrics"]
        return subprocess.CompletedProcess(
            cmd, 0, stdout="CPU Power: 100 mW\nGPU Power: 50 mW\n", stderr="")

    monkeypatch.setattr(power_mod.subprocess, "run", fake_run)
    # B67: frozen clock + fixed poll budget — 2 powermetrics samples, exact.
    clock = FakeClock(0.0)
    monkeypatch.setattr(time, "monotonic", clock.monotonic)
    s = PowerSampler(interval=0.05)
    s._stop_evt = FakeStopEvent(clock, polls=2)
    s.start()
    s._thread.join(timeout=5)
    result = s.stop()
    assert result["cpu_w"] == 0.1
    assert result["gpu_w"] == 0.05
    assert result["total_w"] == 0.15
    assert result["source"] == "powermetrics"
    assert result["seconds"] == 0.1


def test_sampler_macos_no_sudoers(monkeypatch):
    """Without the sudoers entry every call fails → 'unavailable', never raises."""
    monkeypatch.setattr(platform_mod, "detect_platform", lambda: "macos")
    monkeypatch.setattr(power_mod.shutil, "which", lambda name: "/usr/bin/powermetrics")

    def fail(cmd, **kw):
        """Test helper: fail."""
        raise subprocess.CalledProcessError(1, cmd)

    monkeypatch.setattr(power_mod.subprocess, "run", fail)
    # B67: frozen clock + fixed poll budget — every call fails, the window is
    # exactly 2 x 0.05 s, and the sampler degrades to "unavailable" exactly.
    clock = FakeClock(0.0)
    monkeypatch.setattr(time, "monotonic", clock.monotonic)
    s = PowerSampler(interval=0.05)
    s._stop_evt = FakeStopEvent(clock, polls=2)
    s.start()
    s._thread.join(timeout=5)
    result = s.stop()
    assert result["cpu_w"] is None and result["gpu_w"] is None
    assert result["total_w"] is None
    assert result["source"] == "unavailable"
    assert result["seconds"] == 0.1


def test_sampler_unsupported_platform(monkeypatch):
    """unknown/windows/bsd: sampler stays unavailable (no UnsupportedPlatformError)."""
    monkeypatch.setattr(platform_mod, "detect_platform", lambda: "windows")
    # B67: frozen clock — no thread runs, no time advances: the window is
    # exactly 0 s and the result dict compares exactly.
    clock = FakeClock(50.0)
    monkeypatch.setattr(time, "monotonic", clock.monotonic)
    s = PowerSampler()
    s.start()
    result = s.stop()
    assert result == {"cpu_w": None, "gpu_w": None, "total_w": None,
                      "seconds": 0.0, "source": "unavailable"}


def test_add_inactive_subtracts_window_sleep(monkeypatch):
    """Window-sleep seconds are excluded from the energy window (floor at 0)."""
    monkeypatch.setattr(platform_mod, "detect_platform", lambda: "windows")
    # B67: the fake clock replaces the private _t0 mutation — start() at
    # t=0, advance the window by hand, and assert the net exactly.
    clock = FakeClock(0.0)
    monkeypatch.setattr(time, "monotonic", clock.monotonic)
    s = PowerSampler()
    s.start()
    clock.advance(10.0)               # simulate 10 s elapsed
    s.add_inactive(4.0)
    result = s.stop()
    assert result["seconds"] == 6.0   # 10 s window - 4 s sleep, exact
    # Over-subtraction floors at 0 — never a negative window.
    clock2 = FakeClock(0.0)
    monkeypatch.setattr(time, "monotonic", clock2.monotonic)
    s2 = PowerSampler()
    s2.start()
    clock2.advance(2.0)
    s2.add_inactive(5.0)
    assert s2.stop()["seconds"] == 0.0