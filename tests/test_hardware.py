"""Real tests for pdfs_to_epub.hardware auto-detect threshold logic.

The threshold tables (auto_parallel / auto_dpi) are pure functions pinned here;
the machine-dependent probes (detect_vram_mb / detect_cpu_model / detect_ram_mb /
detect_gpu_vendor) are stub-driven below (B27 coverage — the former test_stubs.py
file was retired when these real probe tests landed).
"""

import os

import pytest

from pdfs_to_epub.hardware import auto_dpi, auto_parallel


def test_auto_parallel_gpu_thresholds():
    """Tests auto parallel gpu thresholds (docs/surya.md §4 tiers)."""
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
    """Tests auto dpi thresholds (docs/surya.md §5 quick reference)."""
    monkeypatch.setattr("pdfs_to_epub.platform.detect_platform", lambda: "linux")
    assert auto_dpi(24576, 16) == 192   # RX 7900 XTX 24 GB
    assert auto_dpi(16384, 16) == 192   # RTX 5060 Ti 16 GB
    assert auto_dpi(8192, 16) == 96
    monkeypatch.setattr("pdfs_to_epub.platform.detect_platform", lambda: "macos")
    assert auto_dpi(0, 10, 32768) == 192   # M1 Pro (32 GB)
    assert auto_dpi(0, 8, 16384) == 96     # M1 (16 GB)
    assert auto_dpi(0, 12, 16384) == 96    # M6 (16 GB)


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


