"""Tests for v1.4.0 additions: --setup report, conda helper."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from pdfs_to_epub.conda import find_conda_sh


def test_find_conda_sh_returns_path_or_none():
    """Found conda.sh is a real file ending in etc/profile.d/conda.sh; else skip."""
    result = find_conda_sh()
    if result is None:
        # B52: visible skip — the silent return hid the unrun body; the test
        # passed without asserting anything when no conda.sh was found.
        pytest.skip("no conda.sh")
    assert result.exists()
    assert result.name == "conda.sh"
    assert result.parent.name == "profile.d"


def test_setup_json_exit_codes(tmp_path):
    """--setup --json emits a machine-readable report; exit code reports missing requireds."""
    proc = subprocess.run(
        [sys.executable, "-m", "pdfs_to_epub.cli", "--setup", "--json"],
        capture_output=True, text=True, cwd=Path(__file__).parent.parent,
    )
    report = json.loads(proc.stdout)
    from pdfs_to_epub.platform import detect_platform
    assert report["platform"] == detect_platform()
    # The canonical project version is reported too (roadmap 33) — one
    # derivation shared with the CLI banner and benchlog rows.
    assert isinstance(report.get("version"), str) and report["version"]
    assert isinstance(report["tools"], list) and report["tools"]
    for tool in report["tools"]:
        assert tool["status"] in ("ok", "missing")
    # surya_ocr is expected missing in the test env → required missing → 1
    required_missing = any(t["required"] and t["status"] != "ok" for t in report["tools"])
    assert proc.returncode == (1 if required_missing else (2 if any(not t["required"] and t["status"] != "ok" for t in report["tools"]) else 0))


def test_setup_report_prints_version_line(capsys):
    """_print_setup_report: the human report leads with the canonical version line (roadmap 33)."""
    from pdfs_to_epub.cli import _print_setup_report
    _print_setup_report({"version": "9.9.9", "platform": "linux", "python": "3.12.0",
                         "cores": None, "ram_mb": None, "gpu": None, "vram_mb": None,
                         "tools": []})
    out = capsys.readouterr().out
    assert out.startswith("Version:   9.9.9")


def test_interruptible_sleep_exits_on_sigterm():
    """Regression: handler must set the module global, not a local."""
    import signal
    import threading
    import time

    import pdfs_to_epub.cli as cli

    def fire():
        """Test helper: fire."""
        time.sleep(0.15)
        signal.raise_signal(signal.SIGTERM)

    threading.Thread(target=fire, daemon=True).start()
    cli._stop_requested = False
    t0 = time.time()
    cli._interruptible_sleep(30)
    assert cli._stop_requested is True
    assert time.time() - t0 < 5
    cli._stop_requested = False
