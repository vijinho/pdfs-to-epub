"""Tests for the environment setup scripts (setup.sh / launch-gui.sh /
scripts/ensure-env.sh / scripts/lib/env.sh) and the fleet verification
script (scripts/verify-fleet.sh).

Scripts are bash — these tests exercise them via subprocess and never run
the GUI, never create envs, and never install anything.
"""

import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

SCRIPTS = [
    "setup.sh",
    "launch-gui.sh",
    "pdfs-to-epub.sh",
    "scripts/ensure-env.sh",
    "scripts/lib/env.sh",
    "scripts/verify-fleet.sh",
]


@pytest.mark.parametrize("script", SCRIPTS)
def test_script_syntax(script):
    """Every setup/launch script parses cleanly."""
    r = subprocess.run(["bash", "-n", str(ROOT / script)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def _run(script, *args):
    return subprocess.run(
        ["bash", str(ROOT / script), *args], capture_output=True, text=True, timeout=120
    )


def test_ensure_env_check_exit_code_is_valid():
    """--check reports healthy (0) or missing (1); never crashes with 2/3+."""
    r = _run("scripts/ensure-env.sh", "--check")
    assert r.returncode in (0, 1)


def test_ensure_env_no_install_never_installs():
    """--no-install reports and never creates/installs anything."""
    r = _run("scripts/ensure-env.sh", "--no-install")
    assert r.returncode in (0, 1)
    assert "conda create" not in (r.stdout + r.stderr) or "manual" in (r.stdout + r.stderr).lower()


def test_ensure_env_unknown_flag_rejected():
    r = _run("scripts/ensure-env.sh", "--bogus")
    assert r.returncode == 2


def test_ensure_env_missing_reports_lines():
    """--check reports MISSING lines for absent requireds; never prints the resolved env python."""
    r = _run("scripts/ensure-env.sh", "--check")
    if r.returncode == 1:
        assert "MISSING" in r.stderr
    # check mode only verifies — the resolved interpreter path (default-mode
    # stdout) must not appear here.
    assert "bin/python" not in (r.stdout + r.stderr)


def test_launch_gui_check_does_not_launch_gui():
    """--check must verify and exit without launching the GUI."""
    r = _run("launch-gui.sh", "--check")
    assert r.returncode in (0, 1)
    assert "pdfs-to-epub-gui" not in (r.stdout + r.stderr)


def test_launch_gui_no_install_does_not_launch_gui():
    r = _run("launch-gui.sh", "--no-install")
    assert r.returncode in (0, 1)
    assert "pdfs-to-epub-gui" not in (r.stdout + r.stderr)
