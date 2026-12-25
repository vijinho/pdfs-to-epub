"""Hermetic tests for the platform abstraction shim (D1).

detect_platform() dispatch must honor sys.platform first, then os.uname()
for FreeBSD (sys.platform == "freebsd" is not guaranteed across CPython).
Windows/FreeBSD/unknown backends raise UnsupportedPlatformError rather than
silently mis-detecting; Linux/macOS delegate to the existing probes.
No real hardware or subprocess calls are made.
"""

import os
import sys
import types

import pytest

from pdfs_to_epub.platform import (
    UnsupportedPlatformError,
    activate_conda_cmd,
    detect_platform,
    gpu_mib,
    launcher_command,
    launcher_name,
    locate_conda_sh,
    locate_tool,
    total_memory_mib,
)

# ─── detect_platform dispatch ─────────────────────────────────────────────

def _fake_uname(sysname):
    """Test helper: _fake_uname."""
    return lambda *a, **k: types.SimpleNamespace(sysname=sysname)


def test_detect_platform_linux(monkeypatch):
    """Tests detect platform linux."""
    monkeypatch.setattr(sys, "platform", "linux")
    assert detect_platform() == "linux"


def test_detect_platform_darwin(monkeypatch):
    """Tests detect platform darwin."""
    monkeypatch.setattr(sys, "platform", "darwin")
    assert detect_platform() == "macos"


def test_detect_platform_win32(monkeypatch):
    """Tests detect platform win32."""
    monkeypatch.setattr(sys, "platform", "win32")
    assert detect_platform() == "windows"


def test_detect_platform_freebsd_via_sys_platform(monkeypatch):
    """Tests detect platform freebsd via sys platform."""
    monkeypatch.setattr(sys, "platform", "freebsd15")
    assert detect_platform() == "freebsd"


def test_detect_platform_freebsd_via_uname(monkeypatch):
    """Tests detect platform freebsd via uname."""
    monkeypatch.setattr(sys, "platform", "aix")
    monkeypatch.setattr(os, "uname", _fake_uname("FreeBSD"))
    assert detect_platform() == "freebsd"


def test_detect_platform_unknown(monkeypatch):
    """Tests detect platform unknown."""
    monkeypatch.setattr(sys, "platform", "aix")
    monkeypatch.setattr(os, "uname", _fake_uname("AIX"))
    assert detect_platform() == "unknown"


def test_detect_platform_uname_raises_still_unknown(monkeypatch):
    """Tests detect platform uname raises still unknown."""
    monkeypatch.setattr(sys, "platform", "aix")
    def _boom():
        """Test helper: _boom."""
        raise OSError("no uname")
    monkeypatch.setattr(os, "uname", _boom)
    assert detect_platform() == "unknown"


def test_detect_platform_linux_is_host_fact():
    """On this host, detect_platform() agrees with sys.platform."""
    assert detect_platform() == "linux"
    assert sys.platform.startswith("linux")


# ─── Unsupported backends raise, never silently mis-detect ─────────────────

def test_locate_conda_sh_windows_raises(monkeypatch):
    """Tests locate conda sh windows raises."""
    monkeypatch.setattr(sys, "platform", "win32")
    with pytest.raises(UnsupportedPlatformError):
        locate_conda_sh()


def test_activate_conda_cmd_windows_raises(monkeypatch):
    """Tests activate conda cmd windows raises."""
    monkeypatch.setattr(sys, "platform", "win32")
    with pytest.raises(UnsupportedPlatformError):
        activate_conda_cmd()


def test_locate_tool_windows_raises(monkeypatch):
    """Tests locate tool windows raises."""
    monkeypatch.setattr(sys, "platform", "win32")
    with pytest.raises(UnsupportedPlatformError):
        locate_tool("surya_ocr")


def test_gpu_mib_windows_raises(monkeypatch):
    """Tests gpu mib windows raises."""
    monkeypatch.setattr(sys, "platform", "win32")
    with pytest.raises(UnsupportedPlatformError):
        gpu_mib()


def test_total_memory_mib_windows_raises(monkeypatch):
    """Tests total memory mib windows raises."""
    monkeypatch.setattr(sys, "platform", "win32")
    with pytest.raises(UnsupportedPlatformError):
        total_memory_mib()


def test_freebsd_raises_via_uname(monkeypatch):
    """Tests freebsd raises via uname."""
    monkeypatch.setattr(sys, "platform", "aix")
    monkeypatch.setattr(os, "uname", _fake_uname("FreeBSD"))
    with pytest.raises(UnsupportedPlatformError):
        locate_tool("pandoc")
    with pytest.raises(UnsupportedPlatformError):
        gpu_mib()


# ─── conda shims (delegation) ──────────────────────────────────────────────

def test_locate_conda_sh_delegates(monkeypatch):
    """Tests locate conda sh delegates."""
    fake = types.SimpleNamespace(path="/opt/conda/etc/profile.d/conda.sh")
    monkeypatch.setattr("pdfs_to_epub.conda.find_conda_sh", lambda: __import__("pathlib").Path(fake.path))
    assert locate_conda_sh().name == "conda.sh"


def test_activate_conda_cmd_returns_bash_command(monkeypatch, tmp_path):
    """Tests activate conda cmd returns bash command."""
    monkeypatch.setattr("pdfs_to_epub.platform.locate_conda_sh",
                        lambda: tmp_path / "conda.sh")
    cmd = activate_conda_cmd()
    assert cmd[0] == "bash"
    assert "conda activate" in cmd[2]
    assert "surya" in cmd[2]


def test_activate_conda_cmd_none_when_conda_sh_missing(monkeypatch):
    """Tests activate conda cmd none when conda sh missing."""
    monkeypatch.setattr("pdfs_to_epub.platform.locate_conda_sh", lambda: None)
    assert activate_conda_cmd() is None


# ─── hardware shims ────────────────────────────────────────────────────────

def test_gpu_mib_linux_delegates(monkeypatch):
    """Tests gpu mib linux delegates."""
    monkeypatch.setattr(sys, "platform", "linux")
    import pdfs_to_epub.hardware as hw
    monkeypatch.setattr(hw, "detect_vram_mb", lambda: 24564)
    assert gpu_mib() == 24564


def test_gpu_mib_macos_nvidia_smi(monkeypatch):
    """Tests gpu mib macos nvidia smi."""
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr("pdfs_to_epub.platform.shutil.which",
                        lambda name: "/usr/bin/nvidia-smi" if name == "nvidia-smi" else None)
    monkeypatch.setattr("pdfs_to_epub.platform.subprocess.check_output",
                        lambda *a, **k: "24564\n")
    assert gpu_mib() == 24564


def test_gpu_mib_macos_system_profiler_fallback(monkeypatch):
    """Tests gpu mib macos system profiler fallback."""
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr("pdfs_to_epub.platform.shutil.which",
                        lambda name: "/usr/bin/system_profiler" if name == "system_profiler" else None)
    monkeypatch.setattr("pdfs_to_epub.platform.subprocess.check_output",
                        lambda *a, **k: "Intel HD:\n  VRAM: 8192 MB\n")
    assert gpu_mib() == 8192


def test_gpu_mib_macos_no_probes_returns_zero(monkeypatch):
    """Tests gpu mib macos no probes returns zero."""
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr("pdfs_to_epub.platform.shutil.which", lambda name: None)
    assert gpu_mib() == 0


def test_total_memory_mib_linux_delegates(monkeypatch):
    """Tests total memory mib linux delegates."""
    monkeypatch.setattr(sys, "platform", "linux")
    import pdfs_to_epub.hardware as hw
    monkeypatch.setattr(hw, "detect_ram_mb", lambda: 65536)
    assert total_memory_mib() == 65536


def test_total_memory_mib_macos_sysctl(monkeypatch):
    """Tests total memory mib macos sysctl."""
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr("pdfs_to_epub.platform.subprocess.check_output",
                        lambda *a, **k: "17179869184\n")
    assert total_memory_mib() == 16384


def test_total_memory_mib_macos_probe_failure_returns_zero(monkeypatch):
    """Tests total memory mib macos probe failure returns zero."""
    monkeypatch.setattr(sys, "platform", "darwin")
    def _boom(*a, **k):
        """Test helper: _boom."""
        raise OSError("no sysctl")
    monkeypatch.setattr("pdfs_to_epub.platform.subprocess.check_output", _boom)
    assert total_memory_mib() == 0


# ─── launcher shims ────────────────────────────────────────────────────────

def test_launcher_name_per_platform(monkeypatch):
    """Tests launcher name per platform."""
    cases = [
        ("linux", "Linux", "launch-gui.sh"),
        ("darwin", "Darwin", "launch-gui.command"),
        ("win32", "Windows", "launch-gui.bat"),
        ("freebsd15", "FreeBSD", "launch-gui.sh"),
        ("aix", "AIX", "launch-gui.sh"),  # unknown falls back to bash launcher
    ]
    for sp, uname_sysname, expected in cases:
        monkeypatch.setattr(sys, "platform", sp)
        monkeypatch.setattr(os, "uname", _fake_uname(uname_sysname))
        assert launcher_name() == expected, sp


def test_launcher_command_per_platform(monkeypatch):
    """Tests launcher command per platform."""
    monkeypatch.setattr(sys, "platform", "darwin")
    assert launcher_command() == "./launch-gui.command"
    monkeypatch.setattr(sys, "platform", "win32")
    assert launcher_command() == "launch-gui.bat"
    monkeypatch.setattr(sys, "platform", "linux")
    assert launcher_command() == "./launch-gui.sh"


# ─── launcher files exist for every platform name ──────────────────────────

def test_launcher_files_exist():
    """Tests launcher files exist."""
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    for name in ("launch-gui.sh", "launch-gui.command", "launch-gui.bat"):
        assert (root / name).exists(), name


# ─── call-site integration ─────────────────────────────────────────────────

def test_restore_commands_dispatches_per_platform():
    """macos→darwin, windows→win32, linux→linux: pandoc hint matches the key."""
    from pdfs_to_epub.verify import restore_commands
    lock = {"pandoc": {"version": "3.1.11"}, "epubcheck": {}, "surya_ocr": {}, "pypdfium2": {}}
    for platform, expected in [("macos", "brew install pandoc"), ("windows", "winget install pandoc"),
                               ("linux", "apt-get install pandoc")]:
        lines = restore_commands(lock, platform=platform)
        assert any(expected in line for line in lines), (platform, lines)


def test_restore_commands_default_platform_is_host():
    """Tests restore commands default platform is host."""
    from pdfs_to_epub.verify import restore_commands
    lock = {"pandoc": {"version": "3.1.11"}, "epubcheck": {}, "surya_ocr": {}, "pypdfium2": {}}
    lines = restore_commands(lock)
    assert any("apt-get install pandoc" in line for line in lines)


