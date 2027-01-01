"""Real tests for pdfs_to_epub.hardware auto-detect threshold logic.

The threshold tables (auto_parallel / auto_dpi) are pure functions pinned here;
the machine-dependent probes (detect_vram_mb / detect_cpu_model / detect_ram_mb /
detect_gpu_vendor) are stub-driven below (B27 coverage — the former test_stubs.py
file was retired when these real probe tests landed).
"""

import os

import pytest

from pdfs_to_epub.hardware import (
    auto_dpi,
    auto_max_size_mb,
    auto_parallel,
    ocr_stream_budget,
    oversubscription_warning,
)


def test_auto_parallel_gpu_thresholds():
    """Tests auto parallel gpu thresholds (docs/user/surya.md §4 tiers)."""
    assert auto_parallel(24576, 16) == 8   # RX 7900 XTX 24 GB
    assert auto_parallel(20480, 16) == 8
    assert auto_parallel(16384, 16) == 6   # RTX 5060 Ti 16 GB
    assert auto_parallel(8192, 16) == 4
    assert auto_parallel(4096, 16) == 2
    assert auto_parallel(2048, 16) == 1


def test_auto_parallel_no_gpu_macos_tiers(monkeypatch):
    """Tests macOS unified-memory tiers (M1/M1 Pro/M6)."""
    monkeypatch.setattr("pdfs_to_epub.platform.detect_platform", lambda: "macos")
    assert auto_parallel(0, 8) == 1    # M1 (8C)
    assert auto_parallel(0, 10) == 5    # M1 Pro (10C)
    assert auto_parallel(0, 12) == 3    # M6 (12C)


def test_auto_dpi_thresholds(monkeypatch):
    """Tests auto dpi thresholds (docs/user/surya.md §5 quick reference)."""
    monkeypatch.setattr("pdfs_to_epub.platform.detect_platform", lambda: "linux")
    assert auto_dpi(24576, 16) == 192   # RX 7900 XTX 24 GB
    assert auto_dpi(16384, 16) == 192   # RTX 5060 Ti 16 GB
    assert auto_dpi(8192, 16) == 96
    monkeypatch.setattr("pdfs_to_epub.platform.detect_platform", lambda: "macos")
    assert auto_dpi(0, 10, 32768) == 192   # M1 Pro (32 GB)
    assert auto_dpi(0, 8, 16384) == 96     # M1 (16 GB)
    assert auto_dpi(0, 12, 16384) == 96    # M6 (16 GB)


def test_auto_max_size_mb_memory_proportional(monkeypatch):
    """Roadmap 91: memory-proportional ceiling — K × (basis GB) × tier.
    Fleet anchors pinned (docs/dev/design.md): the 16 GB / tier-6 machines land
    at ~960 MB, the 24 GB / tier-8 desktop at ~1.9 GB; the basis is VRAM when
    detected, else RAM."""
    monkeypatch.setattr("pdfs_to_epub.platform.detect_platform", lambda: "linux")
    # a CUDA laptop (RTX 5060 Ti 16 GB, tier 6, basis = VRAM): 10 × 15.93 × 6 ≈ 956
    assert auto_max_size_mb(16311, 16, 15231) == 956
    # an Apple M6 laptop (16 GB unified reported as VRAM, tier 6): 10 × 16 × 6 = 960
    assert auto_max_size_mb(16384, 12, 16384) == 960
    # an AMD desktop (RX 7900 XTX 24 GB, tier 8): 10 × 23.98 × 8 ≈ 1919
    assert auto_max_size_mb(24560, 24, 63893) == 1919
    # CPU-only box (4 cores, 8 GB RAM → tier 4, RAM basis): 10 × 8 × 4 = 320
    assert auto_max_size_mb(0, 4, 8192) == 320


def test_auto_max_size_mb_no_memory_falls_back(monkeypatch):
    """Roadmap 91: no detectable memory → the conservative fallback (512 MB)."""
    monkeypatch.setattr("pdfs_to_epub.platform.detect_platform", lambda: "linux")
    assert auto_max_size_mb(0, 1, 0) == 512


def test_auto_max_size_mb_macos_no_vram_uses_ram_basis(monkeypatch):
    """Roadmap 91: macOS VRAM-probe failure → RAM basis + the core-count tier
    (M1 Pro 10C → tier 5): 10 × 16 × 5 = 800."""
    monkeypatch.setattr("pdfs_to_epub.platform.detect_platform", lambda: "macos")
    assert auto_max_size_mb(0, 10, 16384) == 800


def test_max_size_default_mb_entry_point(monkeypatch):
    """The single entry point wires the live probes into auto_max_size_mb."""
    from pdfs_to_epub import hardware
    monkeypatch.setattr(hardware, "detect_vram_mb", lambda: 16384)
    monkeypatch.setattr(hardware, "detect_cpu_cores", lambda: 12)
    monkeypatch.setattr(hardware, "detect_ram_mb", lambda: 16384)
    assert hardware.max_size_default_mb() == 960


def test_auto_parallel_caps_at_cpu_cores():
    """Tests auto parallel caps at cpu cores."""
    assert auto_parallel(32000, 2) == 2
    assert auto_parallel(16, 1) == 1


def test_auto_parallel_no_gpu_uses_min_cores_four(monkeypatch):
    """Tests auto parallel no gpu uses min cores four."""
    monkeypatch.setattr("pdfs_to_epub.platform.detect_platform", lambda: "linux")
    assert auto_parallel(0, 16) == 4
    assert auto_parallel(0, 2) == 2
    assert auto_parallel(0, 1) == 1


# --- Oversubscription guidance (roadmap 140) ------------------------------

def test_ocr_stream_budget_is_double_the_tier():
    """The budget is 2× the auto_parallel tier (roadmap 119 A/B: jobs=2
    comfortable, jobs=4 stretched) — every tier, GPU and CPU-only."""
    assert ocr_stream_budget(24576, 16) == 16   # ≥20 GB tier 8
    assert ocr_stream_budget(16384, 16) == 12   # 12-20 GB tier 6
    assert ocr_stream_budget(8192, 16) == 8     # 8-12 GB tier 4
    assert ocr_stream_budget(32000, 2) == 4     # core-capped tier 2


def test_oversubscription_warning_fires_over_budget():
    """Product over the budget → the notice names both numbers and states
    the run is not capped (surfaced, never clamped)."""
    msg = oversubscription_warning(8, 2, 8192, 4, 16384)  # 16 > budget 8
    assert msg is not None
    assert "jobs×parallel = 16 concurrent OCR streams" in msg
    assert "exceeds the 8-stream budget" in msg
    assert "not capped" in msg


def test_oversubscription_warning_silent_at_or_under_budget():
    """Product == budget stays silent (the boundary is inclusive); so does
    a serial run at the auto parallel default (jobs=1 × tier ≤ 2×tier)."""
    assert oversubscription_warning(4, 2, 8192, 4, 16384) is None   # 8 == 8
    assert oversubscription_warning(1, 4, 8192, 4, 16384) is None   # 4 ≤ 8
    assert oversubscription_warning(2, 6, 16384, 16, 32768) is None  # 12 == 12


def test_oversubscription_warning_floors_non_positive_inputs():
    """jobs/parallel below 1 floor to 1 (a settings snapshot may carry odd
    values; the product never under-reports them as zero pressure — without
    the floor, (0, 16) would read as 0 and stay silent)."""
    assert oversubscription_warning(0, 0, 8192, 4, 16384) is None   # 1 ≤ 8
    assert "16 concurrent OCR streams" in oversubscription_warning(0, 16, 8192, 4, 16384)


def test_probe_strips_stdout_and_degrades_to_none(monkeypatch):
    """_probe (shared hardware-probe primitive): stripped stdout on success,
    empty success stays "", any failure returns None."""
    import pdfs_to_epub.hardware as hw
    monkeypatch.setattr("pdfs_to_epub.hardware.subprocess.check_output",
                        lambda argv, **k: "  value \n")
    assert hw._probe(["tool"]) == "value"
    monkeypatch.setattr("pdfs_to_epub.hardware.subprocess.check_output",
                        lambda argv, **k: "")
    assert hw._probe(["tool"]) == ""  # empty success stays "" — callers decide
    def _boom(*a, **k):
        """Test helper: _boom."""
        raise OSError("no tool")
    monkeypatch.setattr("pdfs_to_epub.hardware.subprocess.check_output", _boom)
    assert hw._probe(["tool"]) is None


@pytest.fixture
def cgroup_env(tmp_path, monkeypatch):
    """Test helper: cgroup_env."""
    import pdfs_to_epub.hardware as hw
    monkeypatch.setenv("PDFS_TO_EPUB_CGROUP_ROOT", str(tmp_path))
    sub = tmp_path / "scope"
    sub.mkdir()
    monkeypatch.setattr(hw, "_cgroup_self_path", lambda: "/scope")
    yield sub
    hw.detect_cpu_cores.cache_clear()
    hw.detect_ram_mb.cache_clear()


def test_detect_cpu_cores_cgroup_v2(cgroup_env):
    """Tests detect cpu cores cgroup v2."""
    import pdfs_to_epub.hardware as hw
    (cgroup_env / "cpu.max").write_text("200000 100000\n")
    (cgroup_env / "memory.max").write_text("1073741824\n")
    hw.detect_cpu_cores.cache_clear()
    hw.detect_ram_mb.cache_clear()
    assert hw.detect_cpu_cores() == 2
    assert hw.detect_ram_mb() == 1024


def test_cgroup_max_falls_back_to_host(cgroup_env, monkeypatch):
    """A missing cgroup scope falls back to the host core count."""
    import pdfs_to_epub.hardware as hw
    # The fixture sets the root env + clears caches; point the scope at a
    # path that does not exist so the cgroup read fails and we fall back.
    monkeypatch.setattr(hw, "_cgroup_self_path", lambda: "/nope")
    hw.detect_cpu_cores.cache_clear()
    try:
        assert hw.detect_cpu_cores() == (os.cpu_count() or 1)
    finally:
        hw.detect_cpu_cores.cache_clear()


# ─── B27: platform-aware CPU model / RAM probes ────────────────────────────

def test_detect_cpu_model_linux_proc(monkeypatch):
    """Linux CPU model comes from /proc/cpuinfo (unchanged path, B27)."""
    import io

    import pdfs_to_epub.hardware as hw

    monkeypatch.setattr("pdfs_to_epub.platform.detect_platform", lambda: "linux")

    def fake_open(path, *a, **k):
        """Fake open: only /proc/cpuinfo exists, carrying a model-name line."""
        if str(path) == "/proc/cpuinfo":
            return io.StringIO(
                "processor\t: 0\nmodel name\t: AMD Ryzen 9 5950X 12-Core Processor\n"
            )
        raise FileNotFoundError(path)

    monkeypatch.setattr("builtins.open", fake_open)
    hw.detect_cpu_model.cache_clear()
    try:
        assert hw.detect_cpu_model() == "AMD Ryzen 9 5950X 12-Core Processor"
    finally:
        hw.detect_cpu_model.cache_clear()


def test_detect_cpu_model_macos_sysctl(monkeypatch):
    """macOS CPU model comes from sysctl machdep.cpu.brand_string (B27)."""
    import pdfs_to_epub.hardware as hw

    monkeypatch.setattr("pdfs_to_epub.platform.detect_platform", lambda: "macos")
    monkeypatch.setattr(
        "pdfs_to_epub.hardware.subprocess.check_output",
        lambda *a, **k: "Apple M1 Pro\n",
    )
    hw.detect_cpu_model.cache_clear()
    try:
        assert hw.detect_cpu_model() == "Apple M1 Pro"
    finally:
        hw.detect_cpu_model.cache_clear()


def test_detect_cpu_model_probe_failure_returns_unknown(monkeypatch):
    """A failing sysctl probe degrades to "unknown", never raises (B27)."""
    import pdfs_to_epub.hardware as hw

    monkeypatch.setattr("pdfs_to_epub.platform.detect_platform", lambda: "macos")

    def _boom(*a, **k):
        """Test helper: _boom — simulate sysctl missing/failing."""
        raise OSError("no sysctl")

    monkeypatch.setattr("pdfs_to_epub.hardware.subprocess.check_output", _boom)
    hw.detect_cpu_model.cache_clear()
    try:
        assert hw.detect_cpu_model() == "unknown"
    finally:
        hw.detect_cpu_model.cache_clear()


def test_detect_ram_mb_linux_meminfo(monkeypatch, tmp_path):
    """Linux RAM falls back to /proc/meminfo when the cgroup has no limit (B27)."""
    import io

    import pdfs_to_epub.hardware as hw

    monkeypatch.setenv("PDFS_TO_EPUB_CGROUP_ROOT", str(tmp_path))  # empty root → no cgroup limit
    monkeypatch.setattr("pdfs_to_epub.platform.detect_platform", lambda: "linux")

    def fake_open(path, *a, **k):
        """Fake open: a v2-only cgroup line plus a /proc/meminfo MemTotal in kB."""
        p = str(path)
        if p == "/proc/self/cgroup":
            return io.StringIO("0::/\n")  # v2 line; tmp_path holds no cpu.max/memory.max
        if p == "/proc/meminfo":
            return io.StringIO("MemTotal:       16384000 kB\n")
        raise FileNotFoundError(p)

    monkeypatch.setattr("builtins.open", fake_open)
    hw.detect_ram_mb.cache_clear()
    try:
        assert hw.detect_ram_mb() == 16000  # kB → MB
    finally:
        hw.detect_ram_mb.cache_clear()


def test_detect_ram_mb_cgroup_wins_over_host_probe(monkeypatch, tmp_path):
    """A cgroup memory limit wins over the host probe on any platform (B27 order)."""
    import pdfs_to_epub.hardware as hw

    monkeypatch.setenv("PDFS_TO_EPUB_CGROUP_ROOT", str(tmp_path))
    monkeypatch.setattr(hw, "_cgroup_self_path", lambda: "/scope")
    sub = tmp_path / "scope"
    sub.mkdir()
    (sub / "memory.max").write_text("2147483648\n")  # 2048 MB limit
    # If the host probe ran (order regression), _sysctl would raise below and
    # the result would drop to 0; with the cgroup limit winning it never runs.
    monkeypatch.setattr("pdfs_to_epub.platform.detect_platform", lambda: "macos")

    def _boom(*a, **k):
        """Test helper: _boom — host probe must not be reached."""
        raise AssertionError("sysctl probe should not run when cgroup has a limit")

    monkeypatch.setattr("pdfs_to_epub.hardware.subprocess.check_output", _boom)
    hw.detect_ram_mb.cache_clear()
    try:
        assert hw.detect_ram_mb() == 2048
    finally:
        hw.detect_ram_mb.cache_clear()


def test_detect_ram_mb_macos_sysctl(monkeypatch, tmp_path):
    """macOS RAM comes from sysctl hw.memsize, bytes → MB (B27)."""
    import pdfs_to_epub.hardware as hw

    monkeypatch.setenv("PDFS_TO_EPUB_CGROUP_ROOT", str(tmp_path))  # empty root → cgroup never wins
    monkeypatch.setattr("pdfs_to_epub.platform.detect_platform", lambda: "macos")
    # 32 GiB expressed in bytes → 32768 MB, matching the /proc/meminfo unit
    monkeypatch.setattr(
        "pdfs_to_epub.hardware.subprocess.check_output",
        lambda *a, **k: "34359738368\n",
    )
    hw.detect_ram_mb.cache_clear()
    try:
        assert hw.detect_ram_mb() == 32768
    finally:
        hw.detect_ram_mb.cache_clear()


def test_detect_ram_mb_macos_probe_failure_returns_zero(monkeypatch, tmp_path):
    """A failing sysctl probe degrades to 0, never raises (B27)."""
    import pdfs_to_epub.hardware as hw

    monkeypatch.setenv("PDFS_TO_EPUB_CGROUP_ROOT", str(tmp_path))  # empty root → cgroup never wins
    monkeypatch.setattr("pdfs_to_epub.platform.detect_platform", lambda: "macos")

    def _boom(*a, **k):
        """Test helper: _boom — simulate sysctl missing/failing."""
        raise OSError("no sysctl")

    monkeypatch.setattr("pdfs_to_epub.hardware.subprocess.check_output", _boom)
    hw.detect_ram_mb.cache_clear()
    try:
        assert hw.detect_ram_mb() == 0
    finally:
        hw.detect_ram_mb.cache_clear()




# --- macOS GPU/VRAM probe (roadmap 32) ----------------------------------

def _fake_which(*names):
    """Build a shutil.which stub: truthy path for `names`, None otherwise."""
    def _which(name):
        """Test helper: _which — return a fake path for the named tools."""
        return f"/usr/bin/{name}" if name in names else None
    return _which


_SP_M1PRO = """Graphics/Displays:

    Apple M1 Pro:

      Chipset Model: Apple M1 Pro
      Type: GPU
      Vendor: Apple Inc.
"""


def test_detect_gpu_vendor_and_name_macos_apple_silicon(monkeypatch):
    """Apple Silicon reports ("apple", chip name) via system_profiler (roadmap 32)."""
    import pdfs_to_epub.hardware as hw

    monkeypatch.setattr("pdfs_to_epub.platform.detect_platform", lambda: "macos")
    monkeypatch.setattr(hw.shutil, "which", _fake_which("system_profiler"))
    monkeypatch.setattr(
        "pdfs_to_epub.hardware.subprocess.check_output", lambda *a, **k: _SP_M1PRO
    )
    hw._macos_gpu_chip.cache_clear()
    hw.detect_gpu_vendor.cache_clear()
    hw.detect_gpu_vendor_and_name.cache_clear()
    try:
        assert hw.detect_gpu_vendor() == "apple"
        assert hw.detect_gpu_vendor_and_name() == ("apple", "Apple M1 Pro")
    finally:
        hw._macos_gpu_chip.cache_clear()
        hw.detect_gpu_vendor.cache_clear()
        hw.detect_gpu_vendor_and_name.cache_clear()


def test_detect_gpu_vendor_and_name_macos_intel_dgpu_unknown(monkeypatch):
    """An Intel-Mac dGPU (non-Apple chip) keeps the vendor "unknown" (roadmap 32)."""
    import pdfs_to_epub.hardware as hw

    monkeypatch.setattr("pdfs_to_epub.platform.detect_platform", lambda: "macos")
    monkeypatch.setattr(hw.shutil, "which", _fake_which("system_profiler"))
    monkeypatch.setattr(
        "pdfs_to_epub.hardware.subprocess.check_output",
        lambda *a, **k: "Graphics/Displays:\n\n  Radeon Pro 550X:\n\n    Chipset Model: Radeon Pro 550X\n",
    )
    hw._macos_gpu_chip.cache_clear()
    hw.detect_gpu_vendor.cache_clear()
    hw.detect_gpu_vendor_and_name.cache_clear()
    try:
        assert hw.detect_gpu_vendor() == "unknown"
        assert hw.detect_gpu_vendor_and_name() == ("unknown", "unknown")
    finally:
        hw._macos_gpu_chip.cache_clear()
        hw.detect_gpu_vendor.cache_clear()
        hw.detect_gpu_vendor_and_name.cache_clear()


def test_detect_gpu_vendor_and_name_macos_probe_failure(monkeypatch):
    """A failing system_profiler probe degrades to unknown, never raises (roadmap 32)."""
    import pdfs_to_epub.hardware as hw

    monkeypatch.setattr("pdfs_to_epub.platform.detect_platform", lambda: "macos")
    monkeypatch.setattr(hw.shutil, "which", _fake_which("system_profiler"))

    def _boom(*a, **k):
        """Test helper: _boom — simulate system_profiler missing/failing."""
        raise OSError("no system_profiler")

    monkeypatch.setattr("pdfs_to_epub.hardware.subprocess.check_output", _boom)
    hw._macos_gpu_chip.cache_clear()
    hw.detect_gpu_vendor.cache_clear()
    hw.detect_gpu_vendor_and_name.cache_clear()
    try:
        assert hw.detect_gpu_vendor() == "unknown"
        assert hw.detect_gpu_vendor_and_name() == ("unknown", "unknown")
    finally:
        hw._macos_gpu_chip.cache_clear()
        hw.detect_gpu_vendor.cache_clear()
        hw.detect_gpu_vendor_and_name.cache_clear()


def test_detect_vram_mb_macos_unified_memory(monkeypatch):
    """macOS reports unified memory as the VRAM approximation (roadmap 32)."""
    import pdfs_to_epub.hardware as hw

    monkeypatch.setattr("pdfs_to_epub.platform.detect_platform", lambda: "macos")
    monkeypatch.setattr(hw.shutil, "which", lambda name: None)  # no smi probes
    # 32 GB unified memory (M1 Pro class): hw.memsize is bytes
    monkeypatch.setattr(hw, "_sysctl", lambda key: "34359738368" if key == "hw.memsize" else None)
    hw.detect_vram_mb.cache_clear()
    try:
        assert hw.detect_vram_mb() == 32768
    finally:
        hw.detect_vram_mb.cache_clear()


def test_detect_vram_mb_macos_probe_failure_returns_zero(monkeypatch):
    """A failing sysctl probe degrades to 0 (CPU-only), never raises (roadmap 32)."""
    import pdfs_to_epub.hardware as hw

    monkeypatch.setattr("pdfs_to_epub.platform.detect_platform", lambda: "macos")
    monkeypatch.setattr(hw.shutil, "which", lambda name: None)
    monkeypatch.setattr(hw, "_sysctl", lambda key: None)
    hw.detect_vram_mb.cache_clear()
    try:
        assert hw.detect_vram_mb() == 0
    finally:
        hw.detect_vram_mb.cache_clear()


def test_macos_unified_vram_flows_to_tiers(monkeypatch):
    """Unified-memory VRAM feeds the GPU tiers; the macOS branches are fallbacks (roadmap 32).

    M1 Pro 32 GB → 8 workers (VRAM tier, not the 5-worker probe-failure
    fallback); 16 GB unified → DPI 192 (the ≥16 GB VRAM threshold).
    """
    monkeypatch.setattr("pdfs_to_epub.platform.detect_platform", lambda: "macos")
    assert auto_parallel(32768, 10) == 8   # M1 Pro 32 GB unified → VRAM tier
    assert auto_parallel(16384, 10) == 6   # 16 GB unified → VRAM tier
    assert auto_dpi(16384, 8) == 192       # 16 GB unified → 192 DPI
    # Probe-failure fallbacks still hold when the probe reports 0:
    assert auto_parallel(0, 10) == 5       # M1 Pro cores tier (unchanged)
    assert auto_dpi(0, 10, 32768) == 192   # macOS RAM branch (unchanged)


# ── NPU / MLX accelerator probes (report-only; the GPU-warning extension) ──

def test_detect_npu_linux_acpi_hit(monkeypatch, tmp_path):
    """Linux NPU probe: an AMD XDNA ACPI device id (AMDI0050) is detected."""
    import pdfs_to_epub.hardware as hw

    acpi = tmp_path / "acpi"
    acpi.mkdir()
    (acpi / "AMDI0050:00").mkdir()
    monkeypatch.setattr(hw, "_ACPI_DEVICE_ROOT", acpi)
    monkeypatch.setattr(hw, "_DEV_ROOT", tmp_path)
    monkeypatch.setattr("pdfs_to_epub.platform.detect_platform", lambda: "linux")
    hw.detect_npu.cache_clear()
    try:
        assert hw.detect_npu() == "AMD XDNA (Ryzen AI)"
    finally:
        hw.detect_npu.cache_clear()


def test_detect_npu_linux_dev_accel_fallback(monkeypatch, tmp_path):
    """No ACPI hit → the /dev/accelN accel-subsystem char device is the fallback."""
    import pdfs_to_epub.hardware as hw

    acpi = tmp_path / "acpi"
    acpi.mkdir()  # empty — no ACPI id match
    dev = tmp_path / "dev"
    dev.mkdir()
    (dev / "accel0").write_text("")
    monkeypatch.setattr(hw, "_ACPI_DEVICE_ROOT", acpi)
    monkeypatch.setattr(hw, "_DEV_ROOT", dev)
    monkeypatch.setattr("pdfs_to_epub.platform.detect_platform", lambda: "linux")
    hw.detect_npu.cache_clear()
    try:
        assert hw.detect_npu() == "NPU accelerator (accel0)"
    finally:
        hw.detect_npu.cache_clear()


def test_detect_npu_linux_none(monkeypatch, tmp_path):
    """No ACPI id and no accel device → None (no NPU)."""
    import pdfs_to_epub.hardware as hw

    acpi = tmp_path / "acpi"
    acpi.mkdir()
    dev = tmp_path / "dev"
    dev.mkdir()
    monkeypatch.setattr(hw, "_ACPI_DEVICE_ROOT", acpi)
    monkeypatch.setattr(hw, "_DEV_ROOT", dev)
    monkeypatch.setattr("pdfs_to_epub.platform.detect_platform", lambda: "linux")
    hw.detect_npu.cache_clear()
    try:
        assert hw.detect_npu() is None
    finally:
        hw.detect_npu.cache_clear()


def test_detect_npu_macos_not_probeable(monkeypatch):
    """macOS: the Apple Neural Engine has no cheap userspace probe → None."""
    import pdfs_to_epub.hardware as hw

    monkeypatch.setattr("pdfs_to_epub.platform.detect_platform", lambda: "macos")
    hw.detect_npu.cache_clear()
    try:
        assert hw.detect_npu() is None
    finally:
        hw.detect_npu.cache_clear()


def test_detect_npu_probe_failure_degrades(monkeypatch):
    """A failing probe degrades to None, never raises."""
    import pdfs_to_epub.hardware as hw

    monkeypatch.setattr(hw, "_ACPI_DEVICE_ROOT", hw.Path("/nonexistent-acpi"))
    monkeypatch.setattr(hw, "_DEV_ROOT", hw.Path("/nonexistent-dev"))
    monkeypatch.setattr("pdfs_to_epub.platform.detect_platform", lambda: "linux")
    hw.detect_npu.cache_clear()
    try:
        assert hw.detect_npu() is None
    finally:
        hw.detect_npu.cache_clear()


def test_detect_mlx_installed(monkeypatch):
    """mlx_vlm present → True (the surya MLX backend's runtime package)."""
    import pdfs_to_epub.hardware as hw

    monkeypatch.setattr("importlib.util.find_spec",
                        lambda name: object() if name == "mlx_vlm" else None)
    hw.detect_mlx.cache_clear()
    try:
        assert hw.detect_mlx() is True
    finally:
        hw.detect_mlx.cache_clear()


def test_detect_mlx_absent(monkeypatch):
    """mlx_vlm absent → False (non-Mac fleet machines; inert elsewhere)."""
    import pdfs_to_epub.hardware as hw

    monkeypatch.setattr("importlib.util.find_spec", lambda name: None)
    hw.detect_mlx.cache_clear()
    try:
        assert hw.detect_mlx() is False
    finally:
        hw.detect_mlx.cache_clear()
