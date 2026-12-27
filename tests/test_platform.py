"""Hermetic tests for the platform abstraction shim (D1).

Purpose: lock down detect_platform() dispatch and the platform-gated shims
(conda/tool lookup, GPU/RAM probes, launcher selection) in
pdfs_to_epub/platform.py so backend swaps (FreeBSD/macOS/Windows) cannot
silently mis-detect or regress on Linux.

Inputs: none beyond the environment — monkeypatched sys.platform / os.uname()
and monkeypatched subprocess/shutil probes. Outputs: no artifacts; tests assert
on Python values (strings, ints, command lists, Path objects).

Pipeline position: these are unit tests for the platform dispatch layer used by
CLI/GUI startup (conda activation, tool lookup, VRAM/RAM detection, launcher
selection) before the OCR → metadata → EPUB/Markdown pipeline runs. No real
hardware or subprocess calls are made (all probes are stubbed).

Dispatch must honor sys.platform first, then os.uname() for FreeBSD (sys.platform == "freebsd" is not guaranteed across CPython).
Windows/FreeBSD/unknown backends raise UnsupportedPlatformError rather than
silently mis-detecting; Linux/macOS delegate to the existing probes.
"""

import os  # monkeypatched os.uname() for FreeBSD fallback testing
import sys  # monkeypatched sys.platform for each dispatch case
import types  # SimpleNamespace fakes for uname/conda shim return values

import pytest  # pytest.raises context manager for the raise-path tests

# Import the shim under test; names mirror the public API of platform.py.
from pdfs_to_epub.platform import (
    UnsupportedPlatformError,  # raised by shims on unsupported platforms
    activate_conda_cmd,  # returns the bash command list that activates the "surya" env
    detect_platform,  # sys.platform → os.uname() dispatch; never raises
    gpu_mib,  # VRAM probe shim; degrades to 0 on probes failure
    launcher_command,  # "./launch-gui.*" command for the host platform
    launcher_name,  # bare launcher script name for the host platform
    locate_conda_sh,  # Path to conda.sh or None (raises on unsupported platforms)
    locate_tool,  # resolve a tool on PATH (raises on unsupported platforms)
    total_memory_mib,  # RAM probe shim; degrades to 0 on probes failure
)

# ─── detect_platform dispatch ─────────────────────────────────────────────

def _fake_uname(sysname):
    """Test helper: build a fake os.uname() returning sysname."""
    return lambda *a, **k: types.SimpleNamespace(sysname=sysname)


def test_detect_platform_linux(monkeypatch):
    """Tests detect platform linux."""
    monkeypatch.setattr(sys, "platform", "linux")  # force the Linux branch of dispatch
    assert detect_platform() == "linux"


def test_detect_platform_darwin(monkeypatch):
    """Tests detect platform darwin."""
    monkeypatch.setattr(sys, "platform", "darwin")  # force the macOS branch
    assert detect_platform() == "macos"


def test_detect_platform_win32(monkeypatch):
    """Tests detect platform win32."""
    monkeypatch.setattr(sys, "platform", "win32")  # force the Windows branch
    assert detect_platform() == "windows"


def test_detect_platform_freebsd_via_sys_platform(monkeypatch):
    """Tests detect platform freebsd via sys platform."""
    monkeypatch.setattr(sys, "platform", "freebsd15")  # prefix match: "freebsd15".startswith("freebsd")
    assert detect_platform() == "freebsd"


def test_detect_platform_freebsd_via_uname(monkeypatch):
    """Tests detect platform freebsd via uname."""
    monkeypatch.setattr(sys, "platform", "aix")  # non-freebsd sys.platform forces the os.uname() fallback
    monkeypatch.setattr(os, "uname", _fake_uname("FreeBSD"))  # fake uname reports FreeBSD
    assert detect_platform() == "freebsd"


def test_detect_platform_unknown(monkeypatch):
    """Tests detect platform unknown."""
    monkeypatch.setattr(sys, "platform", "aix")  # sys.platform gives no answer
    monkeypatch.setattr(os, "uname", _fake_uname("AIX"))  # uname reports a non-FreeBSD sysname
    assert detect_platform() == "unknown"


def test_detect_platform_uname_raises_still_unknown(monkeypatch):
    """Tests detect platform uname raises still unknown."""
    monkeypatch.setattr(sys, "platform", "aix")
    def _boom():
        """Test helper: _boom — simulate os.uname() raising in restricted environments."""
        raise OSError("no uname")
    monkeypatch.setattr(os, "uname", _boom)  # dispatch must swallow this and return "unknown"
    assert detect_platform() == "unknown"


def test_detect_platform_linux_is_host_fact():
    """On this host, detect_platform() agrees with sys.platform."""
    import sys
    sp = sys.platform
    expected = ("linux" if sp.startswith("linux")
                else {"darwin": "macos", "win32": "windows"}.get(sp, "unknown"))
    assert detect_platform() == expected
    assert sys.platform.startswith("linux")


# ─── Unsupported backends raise, never silently mis-detect ─────────────────

def test_locate_conda_sh_windows_raises(monkeypatch):
    """Tests locate conda sh windows raises."""
    monkeypatch.setattr(sys, "platform", "win32")  # Windows has no conda-sh backend
    with pytest.raises(UnsupportedPlatformError):  # shim must raise, not return a fake path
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
    monkeypatch.setattr(sys, "platform", "aix")  # force os.uname() fallback
    monkeypatch.setattr(os, "uname", _fake_uname("FreeBSD"))  # uname identifies FreeBSD
    with pytest.raises(UnsupportedPlatformError):  # FreeBSD backend: no locate_tool
        locate_tool("pandoc")
    with pytest.raises(UnsupportedPlatformError):  # FreeBSD backend: no gpu_mib
        gpu_mib()


# ─── conda shims (delegation) ──────────────────────────────────────────────

def test_locate_conda_sh_delegates(monkeypatch):
    """Tests locate conda sh delegates."""
    fake = types.SimpleNamespace(path="/opt/conda/etc/profile.d/conda.sh")  # stand-in for find_conda_sh result
    # Stub the conda module's find_conda_sh to return a Path with the expected name
    monkeypatch.setattr("pdfs_to_epub.conda.find_conda_sh", lambda: __import__("pathlib").Path(fake.path))
    assert locate_conda_sh().name == "conda.sh"


def test_activate_conda_cmd_returns_bash_command(monkeypatch, tmp_path):
    """Tests activate conda cmd returns bash command."""
    # Stub conda-sh lookup so activate_conda_cmd builds a real command against a temp file
    monkeypatch.setattr("pdfs_to_epub.platform.locate_conda_sh",
                        lambda: tmp_path / "conda.sh")
    cmd = activate_conda_cmd()
    assert cmd[0] == "bash"                       # bash is the shell that sources conda.sh
    assert "conda activate" in cmd[2]             # activation step is present
    assert "surya" in cmd[2]                      # the surya env is activated (CONDA_ENV)


def test_activate_conda_cmd_none_when_conda_sh_missing(monkeypatch):
    """Tests activate conda cmd none when conda sh missing."""
    monkeypatch.setattr("pdfs_to_epub.platform.locate_conda_sh", lambda: None)  # no conda backend found
    assert activate_conda_cmd() is None           # shim must degrade to None, not crash


# ─── hardware shims ────────────────────────────────────────────────────────

def test_gpu_mib_linux_delegates(monkeypatch):
    """Tests gpu mib linux delegates."""
    monkeypatch.setattr(sys, "platform", "linux")
    import pdfs_to_epub.hardware as hw
    monkeypatch.setattr(hw, "detect_vram_mb", lambda: 24564)  # stub vram probe
    assert gpu_mib() == 24564


def test_gpu_mib_macos_nvidia_smi(monkeypatch):
    """Tests gpu mib macos nvidia smi."""
    monkeypatch.setattr(sys, "platform", "darwin")
    # nvidia-smi is on PATH; stub shutil.which to find it
    monkeypatch.setattr("pdfs_to_epub.platform.shutil.which",
                        lambda name: "/usr/bin/nvidia-smi" if name == "nvidia-smi" else None)
    # stub the subprocess call to return a bare MB value
    monkeypatch.setattr("pdfs_to_epub.platform.subprocess.check_output",
                        lambda *a, **k: "24564\n")
    assert gpu_mib() == 24564


def test_gpu_mib_macos_system_profiler_fallback(monkeypatch):
    """Tests gpu mib macos system profiler fallback."""
    monkeypatch.setattr(sys, "platform", "darwin")
    # no nvidia-smi; system_profiler is available as fallback
    monkeypatch.setattr("pdfs_to_epub.platform.shutil.which",
                        lambda name: "/usr/bin/system_profiler" if name == "system_profiler" else None)
    monkeypatch.setattr("pdfs_to_epub.platform.subprocess.check_output",
                        lambda *a, **k: "Intel HD:\n  VRAM: 8192 MB\n")
    assert gpu_mib() == 8192


def test_gpu_mib_macos_no_probes_returns_zero(monkeypatch):
    """Tests gpu mib macos no probes returns zero."""
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr("pdfs_to_epub.platform.shutil.which", lambda name: None)  # no probes on PATH
    assert gpu_mib() == 0  # degrade to 0, never crash


def test_total_memory_mib_linux_delegates(monkeypatch):
    """Tests total memory mib linux delegates."""
    monkeypatch.setattr(sys, "platform", "linux")
    import pdfs_to_epub.hardware as hw
    monkeypatch.setattr(hw, "detect_ram_mb", lambda: 65536)  # stub RAM probe
    assert total_memory_mib() == 65536


def test_total_memory_mib_macos_sysctl(monkeypatch):
    """Tests total memory mib macos sysctl."""
    monkeypatch.setattr(sys, "platform", "darwin")
    # sysctl probe returns raw bytes; shim must convert to MiB (17179869184 B = 16384 MiB)
    monkeypatch.setattr("pdfs_to_epub.platform.subprocess.check_output",
                        lambda *a, **k: "17179869184\n")
    assert total_memory_mib() == 16384


def test_total_memory_mib_macos_probe_failure_returns_zero(monkeypatch):
    """Tests total memory mib macos probe failure returns zero."""
    monkeypatch.setattr(sys, "platform", "darwin")
    def _boom(*a, **k):
        """Test helper: _boom — simulate sysctl failing."""
        raise OSError("no sysctl")
    monkeypatch.setattr("pdfs_to_epub.platform.subprocess.check_output", _boom)
    assert total_memory_mib() == 0  # degrade to 0 on failure


# ─── launcher shims ────────────────────────────────────────────────────────

def test_launcher_name_per_platform(monkeypatch):
    """Tests launcher name per platform."""
    cases = [
        ("linux", "Linux", "launch-gui.sh"),        # Linux → shell launcher
        ("darwin", "Darwin", "launch-gui.command"),  # macOS → double-clickable command
        ("win32", "Windows", "launch-gui.bat"),     # Windows → batch launcher
        ("freebsd15", "FreeBSD", "launch-gui.sh"),  # FreeBSD → shell launcher
        ("aix", "AIX", "launch-gui.sh"),  # unknown falls back to bash launcher
    ]
    for sp, uname_sysname, expected in cases:
        monkeypatch.setattr(sys, "platform", sp)
        monkeypatch.setattr(os, "uname", _fake_uname(uname_sysname))  # fake uname for the fallback branch
        assert launcher_name() == expected, sp  # per-platform launcher name


def test_launcher_command_per_platform(monkeypatch):
    """Tests launcher command per platform."""
    monkeypatch.setattr(sys, "platform", "darwin")
    assert launcher_command() == "./launch-gui.command"  # macOS-style invocation
    monkeypatch.setattr(sys, "platform", "win32")
    assert launcher_command() == "./launch-gui.bat"      # Windows-style invocation
    monkeypatch.setattr(sys, "platform", "linux")
    assert launcher_command() == "./launch-gui.sh"       # Linux-style invocation


# ─── launcher files exist for every platform name ──────────────────────────

def test_launcher_files_exist():
    """Launcher files exist for every platform's command."""
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent  # repo root (tests/ → parent.parent)
    for name in ("launch-gui.sh", "launch-gui.command", "launch-gui.bat"):  # all platform launchers
        assert (root / name).exists(), name  # ship launcher for every supported platform


def test_launcher_bat_and_command_reference_existing_gui():
    """launch-gui.bat and launch-gui.command point at the existing GUI script."""
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    for name in ("launch-gui.bat", "launch-gui.command"):
        content = (root / name).read_text(encoding="utf-8")
        assert "pdfs-to-epub-gui.py" in content, name  # launcher execs the GUI script
        assert (root / "pdfs-to-epub-gui.py").is_file(), "GUI script must exist"


def test_launcher_command_points_at_existing_file(monkeypatch):
    """Windows/macOS smoke test: the command names an existing launcher."""
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    for platform, name in [("linux", "launch-gui.sh"),
                           ("darwin", "launch-gui.command"),
                           ("win32", "launch-gui.bat")]:
        monkeypatch.setattr(sys, "platform", platform)
        cmd = launcher_command()
        assert cmd == f"./{name}"                       # command matches the per-platform launcher
        assert (root / name).is_file(), name             # the named launcher ships in the repo


# ─── call-site integration ─────────────────────────────────────────────────

def test_restore_commands_dispatches_per_platform():
    """macos→darwin, windows→win32, linux→linux: pandoc hint matches the key."""
    from pdfs_to_epub.verify import restore_commands
    # lock dict mirrors the real dependency lock: the shim consumes it to build per-platform restore hints
    lock = {"pandoc": {"version": "3.1.11"}, "epubcheck": {}, "surya_ocr": {}, "pypdfium2": {}}
    for platform, expected in [("macos", "brew install pandoc"), ("windows", "winget install pandoc"),
                               ("linux", "apt-get install pandoc")]:
        lines = restore_commands(lock, platform=platform)
        assert any(expected in line for line in lines), (platform, lines)  # platform-specific hint


def test_restore_commands_default_platform_is_host():
    """Tests restore commands default platform is host."""
    from pdfs_to_epub.verify import restore_commands
    lock = {"pandoc": {"version": "3.1.11"}, "epubcheck": {}, "surya_ocr": {}, "pypdfium2": {}}
    lines = restore_commands(lock)  # no platform arg → defaults to host
    import sys
    hint = "brew install pandoc" if sys.platform.startswith("darwin") else "apt-get install pandoc"
    assert any(hint in line for line in lines)
