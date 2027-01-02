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


# ── Coverage pins (roadmap 149) — the cgroup v1 fallback and the v2-line
#    self-path probe. /proc/self/cgroup is scripted via a builtins.open
#    dispatcher; the cgroup tree itself is a real tmp_path fixture. ──────────

def test_cgroup_v1_limits_parses_quota_and_memory(tmp_path, monkeypatch):
    """_cgroup_v1_limits (the v1 fallback): cpu.cfs_quota_us / cpu.cfs_period_us
    → ceil core count; a negative quota is unlimited (None); memory.
    limit_in_bytes → MB, with the huge no-limit sentinel (>= 2^62) rejected.
    The v2 "0::" unified line is skipped; only "cpu"/"memory" controllers ride."""
    import io

    import pdfs_to_epub.hardware as hw

    # v1 hierarchy lines: "hierarchy:controller:path" — the v2 "0::" entry skipped.
    cgroup_text = ("0::/\n"
                   "4:cpu:/docker/abc\n"
                   "3:memory:/docker/abc\n")
    real_open = open

    def fake_open(path, *a, **k):
        """Fake open: /proc/self/cgroup is scripted; everything else passes through."""
        if str(path) == "/proc/self/cgroup":
            return io.StringIO(cgroup_text)
        return real_open(path, *a, **k)

    monkeypatch.setattr("builtins.open", fake_open)

    (tmp_path / "cpu" / "docker" / "abc").mkdir(parents=True)
    (tmp_path / "cpu" / "docker" / "abc" / "cpu.cfs_quota_us").write_text("200000\n")
    (tmp_path / "cpu" / "docker" / "abc" / "cpu.cfs_period_us").write_text("100000\n")
    (tmp_path / "memory" / "docker" / "abc").mkdir(parents=True)
    (tmp_path / "memory" / "docker" / "abc" / "memory.limit_in_bytes").write_text("2147483648\n")

    cpu, mem = hw._cgroup_v1_limits(tmp_path)
    assert cpu == 2            # ceil(200000 / 100000)
    assert mem == 2048         # 2 GiB in MB

    # A negative quota means unlimited — cpu stays None.
    (tmp_path / "cpu" / "docker" / "abc" / "cpu.cfs_quota_us").write_text("-1\n")
    cpu2, _ = hw._cgroup_v1_limits(tmp_path)
    assert cpu2 is None

    # The huge no-limit sentinel (>= 2^62) is rejected — memory stays None.
    (tmp_path / "cpu" / "docker" / "abc" / "cpu.cfs_quota_us").write_text("200000\n")
    (tmp_path / "memory" / "docker" / "abc" / "memory.limit_in_bytes").write_text(str(1 << 62))
    _, mem2 = hw._cgroup_v1_limits(tmp_path)
    assert mem2 is None


def test_cgroup_self_path_prefers_v2_line(monkeypatch):
    """_cgroup_self_path: the v2 unified "0::" line carries the scope path;
    with no v2 line (v1-only systems) it falls back to the root cgroup."""
    import io

    import pdfs_to_epub.hardware as hw

    real_open = open

    def make_fake(text: str):
        """Test helper: make_fake — script /proc/self/cgroup with the given text."""
        def fake_open(path, *a, **k):
            """Fake open: /proc/self/cgroup is scripted; everything else passes through."""
            if str(path) == "/proc/self/cgroup":
                return io.StringIO(text)
            return real_open(path, *a, **k)
        return fake_open

    monkeypatch.setattr("builtins.open", make_fake("0::/docker/xyz\n"))
    assert hw._cgroup_self_path() == "/docker/xyz"

    # No v2 line — the root-cgroup fallback.
    monkeypatch.setattr("builtins.open", make_fake("4:cpu:/docker/abc\n"))
    assert hw._cgroup_self_path() == "/"


def test_cgroup_limits_v2_first_v1_fills_gaps(tmp_path, monkeypatch):
    """_cgroup_limits: v2 answers win when present; v1 fills the components
    v2 could not provide (cpu.max read, memory.max missing → v1 memory)."""
    import io

    import pdfs_to_epub.hardware as hw

    monkeypatch.setenv("PDFS_TO_EPUB_CGROUP_ROOT", str(tmp_path))
    monkeypatch.setattr(hw, "_cgroup_self_path", lambda: "/")
    (tmp_path / "cpu.max").write_text("400000 100000\n")
    # No memory.max at the root — the v1 fallback must supply memory.
    real_open = open

    def fake_open(path, *a, **k):
        """Fake open: /proc/self/cgroup is scripted; everything else passes through."""
        if str(path) == "/proc/self/cgroup":
            return io.StringIO("3:memory:/\n")
        return real_open(path, *a, **k)

    monkeypatch.setattr("builtins.open", fake_open)
    (tmp_path / "memory").mkdir()
    (tmp_path / "memory" / "memory.limit_in_bytes").write_text("4294967296\n")

    cpu, mem = hw._cgroup_limits()
    assert cpu == 4            # from the v2 cpu.max
    assert mem == 4096         # from the v1 memory limit


# ── Coverage pins (roadmap 149) — the machine probes' failure/multi-vendor
#    paths. Every probe is stubbed (shutil.which / _probe / _sysctl /
#    builtins.open / detect_platform) and every @cache entry point is cleared
#    around the test so no detection leaks across tests. ─────────────────────

def test_detect_vram_mb_probe_chain(monkeypatch):
    """detect_vram_mb's probe chain: nvidia-smi's bare-MB parse (success +
    malformed fall-through) and the amdsmi bytes→MiB parse; the macOS
    hw.memsize ValueError path degrades to 0."""
    import pdfs_to_epub.hardware as hw

    hw.detect_vram_mb.cache_clear()
    try:
        # nvidia-smi present, probe returns a bare MB integer — reported.
        monkeypatch.setattr(hw.shutil, "which",
                            lambda name: "/usr/bin/nvidia-smi" if name == "nvidia-smi" else None)
        monkeypatch.setattr(hw, "_probe", lambda cmd: "24576")
        assert hw.detect_vram_mb() == 24576

        # Malformed nvidia-smi output — the parse failure falls through to 0.
        hw.detect_vram_mb.cache_clear()
        monkeypatch.setattr(hw, "_probe", lambda cmd: "not-a-number")
        assert hw.detect_vram_mb() == 0

        # amdsmi path — VRAM bytes → MiB.
        hw.detect_vram_mb.cache_clear()
        monkeypatch.setattr(hw.shutil, "which",
                            lambda name: "/usr/bin/amdsmi" if name == "amdsmi" else None)
        monkeypatch.setattr(hw, "_probe",
                            lambda cmd: "VRAM Total Memory (B): 8589934592")
        assert hw.detect_vram_mb() == 8192

        # macOS + unparsable hw.memsize — the ValueError path degrades to 0.
        hw.detect_vram_mb.cache_clear()
        monkeypatch.setattr(hw.shutil, "which", lambda name: None)
        monkeypatch.setattr("pdfs_to_epub.platform.detect_platform", lambda: "macos")
        monkeypatch.setattr(hw, "_sysctl", lambda key: "abc")
        assert hw.detect_vram_mb() == 0
    finally:
        hw.detect_vram_mb.cache_clear()


def test_detect_cpu_cores_cgroup_failure_degrades(monkeypatch):
    """detect_cpu_cores: a raising cgroup probe degrades to 1 core — the
    detection never dies on an unreadable container tree."""
    import pdfs_to_epub.hardware as hw

    def boom():
        """Test helper: boom — raise so the generic except path runs."""
        raise OSError("cgroup unreadable")

    monkeypatch.setattr(hw, "_cgroup_limits", boom)
    hw.detect_cpu_cores.cache_clear()
    try:
        assert hw.detect_cpu_cores() == 1
    finally:
        hw.detect_cpu_cores.cache_clear()


def test_detect_ram_mb_macos_unparsable_and_probe_failure(monkeypatch):
    """detect_ram_mb: macOS hw.memsize unparsable → 0; a raising /proc/meminfo
    read → 0 (the generic except path)."""
    import pdfs_to_epub.hardware as hw

    hw.detect_ram_mb.cache_clear()
    try:
        # macOS + unparsable sysctl value.
        monkeypatch.setattr(hw, "_cgroup_limits", lambda: (None, None))
        monkeypatch.setattr("pdfs_to_epub.platform.detect_platform", lambda: "macos")
        monkeypatch.setattr(hw, "_sysctl", lambda key: "abc")
        assert hw.detect_ram_mb() == 0

        # Linux + a raising /proc/meminfo read.
        hw.detect_ram_mb.cache_clear()
        monkeypatch.setattr("pdfs_to_epub.platform.detect_platform", lambda: "linux")
        real_open = open

        def fake_open(path, *a, **k):
            """Fake open: /proc/meminfo raises; everything else passes through."""
            if str(path) == "/proc/meminfo":
                raise OSError("meminfo unreadable")
            return real_open(path, *a, **k)

        monkeypatch.setattr("builtins.open", fake_open)
        assert hw.detect_ram_mb() == 0
    finally:
        hw.detect_ram_mb.cache_clear()


def test_detect_cpu_model_read_failure_unknown(monkeypatch):
    """detect_cpu_model: a raising /proc/cpuinfo read degrades to "unknown"."""
    import pdfs_to_epub.hardware as hw

    monkeypatch.setattr("pdfs_to_epub.platform.detect_platform", lambda: "linux")

    def fake_open(path, *a, **k):
        """Fake open: /proc/cpuinfo raises — the read fails."""
        raise OSError("cpuinfo unreadable")

    monkeypatch.setattr("builtins.open", fake_open)
    hw.detect_cpu_model.cache_clear()
    try:
        assert hw.detect_cpu_model() == "unknown"
    finally:
        hw.detect_cpu_model.cache_clear()


def test_detect_gpu_vendor_cli_precedence(monkeypatch):
    """detect_gpu_vendor CLI precedence: nvidia-smi/nvcc → nvidia; the intel
    tools → intel (the CLI probes run before the driver-file fallback)."""
    import pdfs_to_epub.hardware as hw

    hw.detect_gpu_vendor.cache_clear()
    try:
        monkeypatch.setattr(hw.shutil, "which",
                            lambda name: "/usr/bin/nvcc" if name == "nvcc" else None)
        assert hw.detect_gpu_vendor() == "nvidia"

        hw.detect_gpu_vendor.cache_clear()
        monkeypatch.setattr(hw.shutil, "which",
                            lambda name: "/usr/bin/intel-smi" if name == "intel-smi" else None)
        assert hw.detect_gpu_vendor() == "intel"
    finally:
        hw.detect_gpu_vendor.cache_clear()


def test_detect_gpu_vendor_driver_file_fallback(monkeypatch):
    """detect_gpu_vendor last resort: the NVIDIA driver device file marks the
    vendor; an unreadable file degrades to "unknown". NOTE: the fallback
    returns the file content verbatim — B112 records the defect (the vendor
    should be "nvidia"); the pin matches behaviour until the fix lands."""
    import io as _io

    import pdfs_to_epub.hardware as hw

    real_open = open
    monkeypatch.setattr(hw.shutil, "which", lambda name: None)
    monkeypatch.setattr("pdfs_to_epub.platform.detect_platform", lambda: "linux")

    hw.detect_gpu_vendor.cache_clear()
    try:
        def fake_open(path, *a, **k):
            """Fake open: the driver file carries a device line."""
            if str(path) == "/proc/driver/nvidia/gpu":
                return _io.StringIO("NVIDIA GeForce RTX 5060 Ti\n")
            return real_open(path, *a, **k)

        monkeypatch.setattr("builtins.open", fake_open)
        assert hw.detect_gpu_vendor() == "NVIDIA GeForce RTX 5060 Ti"

        # Unreadable file — the except path degrades to "unknown".
        hw.detect_gpu_vendor.cache_clear()

        def fake_open_missing(path, *a, **k):
            """Fake open: the driver file is unreadable."""
            if str(path) == "/proc/driver/nvidia/gpu":
                raise OSError("no driver file")
            return real_open(path, *a, **k)

        monkeypatch.setattr("builtins.open", fake_open_missing)
        assert hw.detect_gpu_vendor() == "unknown"
    finally:
        hw.detect_gpu_vendor.cache_clear()


def test_detect_gpu_vendor_and_name_probe_paths(monkeypatch):
    """detect_gpu_vendor_and_name: the nvidia-smi name probe (success +
    absent-tool fallback), the amd rocm-smi/amdsmi name parsing (Card Series
    regex + first-line fallbacks), the generic probe failure, and the
    vendor-without-name fallbacks."""
    import pdfs_to_epub.hardware as hw

    hw.detect_gpu_vendor_and_name.cache_clear()
    try:
        # nvidia + nvidia-smi — the probed name rides.
        monkeypatch.setattr(hw.shutil, "which",
                            lambda name: "/usr/bin/nvidia-smi" if name == "nvidia-smi" else None)
        monkeypatch.setattr(hw, "detect_gpu_vendor", lambda: "nvidia")
        monkeypatch.setattr(hw, "_probe", lambda cmd: "NVIDIA GeForce RTX 5060 Ti")
        assert hw.detect_gpu_vendor_and_name() == ("nvidia", "NVIDIA GeForce RTX 5060 Ti")

        # nvidia without the name tool — the vendor-only fallback.
        hw.detect_gpu_vendor_and_name.cache_clear()
        monkeypatch.setattr(hw.shutil, "which", lambda name: None)
        assert hw.detect_gpu_vendor_and_name() == ("nvidia", "NVIDIA GPU")

        # amd + rocm-smi — the "Card Series:" parse wins.
        hw.detect_gpu_vendor_and_name.cache_clear()
        monkeypatch.setattr(hw.shutil, "which",
                            lambda name: "/usr/bin/rocm-smi" if name == "rocm-smi" else None)
        monkeypatch.setattr(hw, "detect_gpu_vendor", lambda: "amd")
        monkeypatch.setattr(hw, "_probe",
                            lambda cmd: "Card Series: Radeon RX 7900 XTX\nmore")
        assert hw.detect_gpu_vendor_and_name() == ("amd", "Radeon RX 7900 XTX")

        # amd + rocm-smi without the Card Series line — the first line rides.
        hw.detect_gpu_vendor_and_name.cache_clear()
        monkeypatch.setattr(hw, "_probe", lambda cmd: "Card: something\nmore")
        assert hw.detect_gpu_vendor_and_name() == ("amd", "Card: something")

        # amd + amdsmi — the first line rides.
        hw.detect_gpu_vendor_and_name.cache_clear()
        monkeypatch.setattr(hw.shutil, "which",
                            lambda name: "/usr/bin/amdsmi" if name == "amdsmi" else None)
        monkeypatch.setattr(hw, "_probe", lambda cmd: "AMD Radeon RX 7900 XTX (ASPM)")
        assert hw.detect_gpu_vendor_and_name() == ("amd", "AMD Radeon RX 7900 XTX (ASPM)")

        # amd with neither tool — the vendor-only fallback.
        hw.detect_gpu_vendor_and_name.cache_clear()
        monkeypatch.setattr(hw.shutil, "which", lambda name: None)
        assert hw.detect_gpu_vendor_and_name() == ("amd", "AMD GPU")

        # The probe raising — the generic except path, vendor fallback.
        hw.detect_gpu_vendor_and_name.cache_clear()
        monkeypatch.setattr(hw.shutil, "which",
                            lambda name: "/usr/bin/nvidia-smi" if name == "nvidia-smi" else None)
        monkeypatch.setattr(hw, "detect_gpu_vendor", lambda: "nvidia")

        def boom(cmd):
            """Test helper: boom — raise so the generic except path runs."""
            raise OSError("probe hung")

        monkeypatch.setattr(hw, "_probe", boom)
        assert hw.detect_gpu_vendor_and_name() == ("nvidia", "GPU")
    finally:
        hw.detect_gpu_vendor_and_name.cache_clear()


def test_macos_gpu_chip_absent(monkeypatch):
    """_macos_gpu_chip: system_profiler absent → None (no probe, no chip)."""
    import pdfs_to_epub.hardware as hw

    monkeypatch.setattr(hw.shutil, "which", lambda name: None)
    hw._macos_gpu_chip.cache_clear()
    try:
        assert hw._macos_gpu_chip() is None
    finally:
        hw._macos_gpu_chip.cache_clear()


def test_cgroup_self_path_unreadable_root(monkeypatch):
    """_cgroup_self_path: an unreadable /proc/self/cgroup degrades to the root
    cgroup — never fatal."""
    import pdfs_to_epub.hardware as hw

    real_open = open

    def fake_open(path, *a, **k):
        """Fake open: /proc/self/cgroup raises — the read fails."""
        if str(path) == "/proc/self/cgroup":
            raise OSError("cgroup file unreadable")
        return real_open(path, *a, **k)

    monkeypatch.setattr("builtins.open", fake_open)
    assert hw._cgroup_self_path() == "/"


def test_cgroup_v2_cpu_zero_period_none(tmp_path):
    """_cgroup_v2_cpu_cores: a zero/negative period is unusable → None."""
    import pdfs_to_epub.hardware as hw
    (tmp_path / "cpu.max").write_text("400000 0\n")
    assert hw._cgroup_v2_cpu_cores(tmp_path, "/") is None


def test_cgroup_v1_limits_unreadable_files(tmp_path, monkeypatch):
    """_cgroup_v1_limits: unreadable quota/limit files leave their component
    None (tolerated); an unreadable /proc/self/cgroup yields (None, None)."""
    import io

    import pdfs_to_epub.hardware as hw

    cgroup_text = "4:cpu:/docker/abc\n3:memory:/docker/abc\n"
    real_open = open

    def fake_open(path, *a, **k):
        """Fake open: script the cgroup file; the controller files raise."""
        if str(path) == "/proc/self/cgroup":
            return io.StringIO(cgroup_text)
        if str(path).endswith(("cpu.cfs_quota_us", "cpu.cfs_period_us",
                               "memory.limit_in_bytes")):
            raise OSError("cgroup file unreadable")
        return real_open(path, *a, **k)

    monkeypatch.setattr("builtins.open", fake_open)
    (tmp_path / "cpu" / "docker" / "abc").mkdir(parents=True)
    (tmp_path / "memory" / "docker" / "abc").mkdir(parents=True)
    assert hw._cgroup_v1_limits(tmp_path) == (None, None)

    # The outer seam: /proc/self/cgroup itself unreadable — (None, None).
    def fake_open_outer(path, *a, **k):
        """Fake open: /proc/self/cgroup raises — the outer except path runs."""
        if str(path) == "/proc/self/cgroup":
            raise OSError("cgroup file unreadable")
        return real_open(path, *a, **k)

    monkeypatch.setattr("builtins.open", fake_open_outer)
    assert hw._cgroup_v1_limits(tmp_path) == (None, None)


def test_detect_npu_probe_failure_none(monkeypatch):
    """detect_npu: a raising ACPI probe degrades to None — report-only, never fatal."""
    import pdfs_to_epub.hardware as hw

    class RaisingRoot:
        """Stand-in whose directory probe raises."""

        def is_dir(self):
            """Report as a directory so the ACPI branch runs."""
            return True

        def iterdir(self):
            """Raise — the probe fails."""
            raise OSError("acpi bus unreadable")

    monkeypatch.setattr("pdfs_to_epub.platform.detect_platform", lambda: "linux")
    monkeypatch.setattr(hw, "_ACPI_DEVICE_ROOT", RaisingRoot())
    hw.detect_npu.cache_clear()
    try:
        assert hw.detect_npu() is None
    finally:
        hw.detect_npu.cache_clear()


def test_detect_mlx_probe_failure_false(monkeypatch):
    """detect_mlx: a raising find_spec degrades to False — never fatal."""
    import importlib.util

    import pdfs_to_epub.hardware as hw

    def boom(name):
        """Test helper: boom — raise so the generic except path runs."""
        raise ValueError("bad spec")

    monkeypatch.setattr(importlib.util, "find_spec", boom)
    hw.detect_mlx.cache_clear()
    try:
        assert hw.detect_mlx() is False
    finally:
        hw.detect_mlx.cache_clear()


def test_auto_parallel_low_ram_scaling(monkeypatch):
    """Low-RAM CPU-only scaling (the <2 GB and <8 GB tiers): <2 GB caps at 1
    worker; <8 GB caps at 2; at/above 8 GB the core cap (4) applies."""
    monkeypatch.setattr("pdfs_to_epub.platform.detect_platform", lambda: "linux")
    assert auto_parallel(0, 8, 1024) == 1
    assert auto_parallel(0, 8, 4096) == 2
    assert auto_parallel(0, 8, 8192) == 4


def test_hardware_main_prints_json(monkeypatch, capsys):
    """The __main__ CLI entry prints the detected hardware as JSON."""
    import json
    import runpy
    import sys as _sys

    monkeypatch.setattr(_sys, "argv", ["hardware"])
    runpy.run_module("pdfs_to_epub.hardware", run_name="__main__")
    payload = json.loads(capsys.readouterr().out)
    assert "cores" in payload and "gpu_vendor" in payload


def test_detect_arch_fallback_chain(monkeypatch):
    """detect_arch: an os.uname failure falls back to platform.machine; a
    double failure degrades to "unknown"."""
    import platform

    import pdfs_to_epub.hardware as hw

    def boom():
        """Test helper: boom — raise so the fallback path runs."""
        raise OSError("uname unavailable")

    hw.detect_arch.cache_clear()
    try:
        monkeypatch.setattr(hw.os, "uname", boom)
        monkeypatch.setattr(platform, "machine", lambda: "x86_64")
        assert hw.detect_arch() == "x86_64"

        hw.detect_arch.cache_clear()
        monkeypatch.setattr(platform, "machine", boom)
        assert hw.detect_arch() == "unknown"
    finally:
        hw.detect_arch.cache_clear()


def test_backend_lib_priority_matches_vendor(monkeypatch):
    """_backend_lib_priority: the backend lib list matches the platform/vendor
    so a stray CUDA lib cannot shadow the real backend (ROCm box with CUDA
    libs in PATH)."""
    import pdfs_to_epub.hardware as hw

    monkeypatch.setattr("pdfs_to_epub.platform.detect_platform", lambda: "macos")
    assert hw._backend_lib_priority() == ("libggml-metal",)

    monkeypatch.setattr("pdfs_to_epub.platform.detect_platform", lambda: "linux")
    monkeypatch.setattr(hw, "detect_gpu_vendor", lambda: "nvidia")
    assert hw._backend_lib_priority() == ("libggml-cuda",)

    monkeypatch.setattr(hw, "detect_gpu_vendor", lambda: "amd")
    assert hw._backend_lib_priority() == ("libggml-hip",)

    monkeypatch.setattr(hw, "detect_gpu_vendor", lambda: "unknown")
    assert hw._backend_lib_priority() == ("libggml-metal", "libggml-cuda", "libggml-hip")


def test_find_lib_search_roots(monkeypatch, tmp_path):
    """_find_lib: a non-directory root is skipped; a matching file inside a
    search root is returned; a raising walk is tolerated (the search continues)."""
    import pdfs_to_epub.hardware as hw

    hw._find_lib.cache_clear()
    try:
        not_a_dir = tmp_path / "file.txt"
        not_a_dir.write_text("x")
        lib_dir = tmp_path / "lib"
        lib_dir.mkdir()
        (lib_dir / "libggml-cuda.so").write_text("")
        monkeypatch.setattr(hw, "_GGML_SEARCH_ROOTS", (str(not_a_dir), str(lib_dir)))
        assert hw._find_lib("libggml-cuda") == str(lib_dir / "libggml-cuda.so")

        # A raising walk — tolerated; no match anywhere → None.
        hw._find_lib.cache_clear()
        empty_root = tmp_path / "empty"
        empty_root.mkdir()
        monkeypatch.setattr(hw, "_GGML_SEARCH_ROOTS", (str(empty_root),))

        def boom(root):
            """Test helper: boom — raise so the walk-tolerance path runs."""
            raise OSError("walk failed")

        monkeypatch.setattr(hw.os, "walk", boom)
        assert hw._find_lib("libggml-metal") is None
    finally:
        hw._find_lib.cache_clear()


def test_gpu_backend_lib_priority_and_none(monkeypatch):
    """gpu_backend_lib: the first priority lib that resolves wins; when none
    resolve, None (the caller disables the GPU backend)."""
    import pdfs_to_epub.hardware as hw

    hw.gpu_backend_lib.cache_clear()
    try:
        monkeypatch.setattr(hw, "_backend_lib_priority",
                            lambda: ("libggml-hip", "libggml-cuda"))
        monkeypatch.setattr(hw, "_find_lib",
                            lambda name: "/usr/lib/hip.so" if name == "libggml-hip" else None)
        assert hw.gpu_backend_lib() == "/usr/lib/hip.so"

        hw.gpu_backend_lib.cache_clear()
        monkeypatch.setattr(hw, "_find_lib", lambda name: None)
        assert hw.gpu_backend_lib() is None
    finally:
        hw.gpu_backend_lib.cache_clear()
