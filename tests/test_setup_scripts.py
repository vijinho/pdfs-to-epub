"""Tests for the environment setup scripts (setup.sh / launch-gui.sh /
scripts/ensure-env.sh / scripts/lib/env.sh).

The fleet verification script (verify-fleet.sh) lives outside the repo
(~/fleet/scripts/ — roadmap 99); its suite runs from ~/fleet/tests/.

Scripts are bash — these tests exercise them via subprocess and never run
the GUI, never create envs, and never install anything.
"""

import os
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
]


@pytest.mark.parametrize("script", SCRIPTS)
def test_script_syntax(script):
    """Every setup/launch script parses cleanly."""
    r = subprocess.run(["bash", "-n", str(ROOT / script)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def _run(script, *args, env=None):
    return subprocess.run(
        ["bash", str(ROOT / script), *args], capture_output=True, text=True,
        timeout=120, env=env
    )


def _stub_env(tmp_path, *, healthy):
    """Controlled HOME + PATH so the scripts' env probe is deterministic.

    healthy=True builds a fake conda env under HOME (a python3 stub that
    exits 0, a surya_ocr stub in the env bin, a pandoc stub on PATH), so the
    check reports rc 0. healthy=False leaves an empty HOME and a PATH without
    conda/surya_ocr/pandoc, so the check reports rc 1 with MISSING lines.
    Returns the subprocess env dict (os.environ with HOME/PATH overridden).
    """
    home = tmp_path / "home"
    home.mkdir()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    if healthy:
        conda_sh = home / "miniconda3" / "etc" / "profile.d" / "conda.sh"
        conda_sh.parent.mkdir(parents=True)
        conda_sh.write_text("")
        env_bin = home / "miniconda3" / "envs" / "pdfs-to-epub" / "bin"
        env_bin.mkdir(parents=True)
        for name in ("python3", "surya_ocr"):
            stub = env_bin / name
            stub.write_text("#!/bin/bash\nexit 0\n")
            stub.chmod(0o755)
        pandoc = bin_dir / "pandoc"
        pandoc.write_text("#!/bin/bash\nexit 0\n")
        pandoc.chmod(0o755)
    return {**os.environ, "HOME": str(home), "PATH": f"{bin_dir}:/usr/bin:/bin"}


def test_ensure_env_check_exit_code_is_valid(tmp_path):
    """--check reports the exact rc for a stubbed host: healthy -> 0, never 2/3+."""
    r = _run("scripts/ensure-env.sh", "--check", env=_stub_env(tmp_path, healthy=True))
    assert r.returncode == 0


def test_ensure_env_no_install_never_installs(tmp_path):
    """--no-install reports the exact rc (missing host -> 1) and never installs."""
    r = _run("scripts/ensure-env.sh", "--no-install", env=_stub_env(tmp_path, healthy=False))
    assert r.returncode == 1
    # B66: the stubbed missing host makes the guidance deterministic — pin
    # both branches unconditionally (the old disjunct let the no-guidance
    # branch pass trivially).
    combined = r.stdout + r.stderr
    assert "conda create" in combined
    assert "manual" in combined.lower()
    # never installed: the env was not created under the stubbed HOME.
    assert not (tmp_path / "home" / "miniconda3" / "envs" / "pdfs-to-epub").exists()


def test_ensure_env_unknown_flag_rejected():
    r = _run("scripts/ensure-env.sh", "--bogus")
    assert r.returncode == 2


def test_ensure_env_missing_reports_lines(tmp_path):
    """--check reports MISSING lines for absent requireds; never prints the resolved env python."""
    r = _run("scripts/ensure-env.sh", "--check", env=_stub_env(tmp_path, healthy=False))
    # B65: the missing host makes rc deterministically 1 — assert it exactly
    # and the MISSING lines unconditionally (the old `if rc == 1:` guard and
    # the rc-in-(0, 1) window both let a wrong outcome slip through).
    assert r.returncode == 1
    assert "MISSING" in r.stderr
    # check mode only verifies — the resolved interpreter path (default-mode
    # stdout) must not appear here.
    assert "bin/python" not in (r.stdout + r.stderr)


def test_launch_gui_check_does_not_launch_gui(tmp_path):
    """--check must verify and exit without launching the GUI."""
    r = _run("launch-gui.sh", "--check", env=_stub_env(tmp_path, healthy=True))
    assert r.returncode == 0
    assert "pdfs-to-epub-gui" not in (r.stdout + r.stderr)


def test_launch_gui_no_install_does_not_launch_gui(tmp_path):
    r = _run("launch-gui.sh", "--no-install", env=_stub_env(tmp_path, healthy=True))
    assert r.returncode == 0
    assert "pdfs-to-epub-gui" not in (r.stdout + r.stderr)
