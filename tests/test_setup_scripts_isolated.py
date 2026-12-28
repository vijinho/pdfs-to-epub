"""Isolated tests for the setup/env scripts.

These stub HOME with a fake conda install (a fake conda.sh, a fake env
python, fake surya_ocr/pandoc binaries) and assert the scripts' behavior
without touching the real environment.
"""

import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _stub_bin(path, body="exit 0"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/bin/bash\n{body}\n")
    path.chmod(0o755)
    return path


def _make_home(tmp_path, *, with_env=True, python_ok=True, with_ocr=True, with_pandoc=True):
    """Build a fake HOME with a conda env."""
    home = tmp_path / "home"
    home.mkdir()

    # fake conda.sh (just needs to exist; scripts only check for its presence)
    conda = home / "miniconda3" / "etc" / "profile.d"
    conda.mkdir(parents=True)
    (conda / "conda.sh").write_text("# stub conda\n")

    if with_env:
        env_bin = home / "miniconda3" / "envs" / "pdfs-to-epub" / "bin"
        env_bin.mkdir(parents=True)
        python_body = "exit 0" if python_ok else "exit 1"
        _stub_bin(env_bin / "python3", python_body)
        if with_ocr:
            _stub_bin(env_bin / "surya_ocr")

    if with_pandoc:
        bin = tmp_path / "bin"
        bin.mkdir()
        _stub_bin(bin / "pandoc")

    return home, tmp_path / "bin"


def _env(tmp_path, home, with_pandoc=True):
    env = os.environ.copy()
    env["HOME"] = str(home)
    bin_dir = tmp_path / "bin"
    env["PATH"] = f"{bin_dir}:/usr/bin:/bin"
    return env


def _run(script, home, *args, env_extra=None):
    env = _env(Path(home).parent, home)
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        ["bash", str(ROOT / script), *args],
        capture_output=True, text=True, timeout=60, env=env,
    )


# --- ensure-env.sh check ---

def test_healthy_env_check_passes(tmp_path):
    home, _ = _make_home(tmp_path)
    r = _run("scripts/ensure-env.sh", home, "--check")
    assert r.returncode == 0, r.stderr
    assert "MISSING" not in r.stderr


def test_missing_env_reported(tmp_path):
    home, _ = _make_home(tmp_path, with_env=False)
    r = _run("scripts/ensure-env.sh", home, "--check")
    assert r.returncode == 1
    assert "conda env 'pdfs-to-epub'" in r.stderr


def test_missing_python_module_reported(tmp_path):
    home, _ = _make_home(tmp_path, python_ok=False)
    r = _run("scripts/ensure-env.sh", home, "--check")
    assert r.returncode == 1
    assert "python module" in r.stderr


def test_missing_surya_ocr_reported(tmp_path):
    home, _ = _make_home(tmp_path, with_ocr=False)
    r = _run("scripts/ensure-env.sh", home, "--check")
    assert r.returncode == 1
    assert "surya_ocr" in r.stderr


def _minimal_path(tmp_path):
    """A PATH with bash+dirname only, no pandoc."""
    import os
    bin_dir = tmp_path / "sandbox"
    bin_dir.mkdir()
    for tool in ("bash", "dirname", "sh"):
        for candidate in (f"/usr/bin/{tool}", f"/bin/{tool}", f"/usr/local/bin/{tool}"):
            if os.path.exists(candidate):
                (bin_dir / tool).symlink_to(candidate)
                break
    return bin_dir


def test_missing_pandoc_reported(tmp_path):
    home, _ = _make_home(tmp_path, with_pandoc=False)
    sandbox = _minimal_path(tmp_path)
    env = _env(Path(home).parent, home)
    env["PATH"] = str(sandbox)
    r = subprocess.run(
        ["bash", str(ROOT / "scripts/ensure-env.sh"), "--check"],
        capture_output=True, text=True, timeout=60, env=env,
    )
    assert r.returncode == 1
    assert "pandoc" in r.stderr


# --- ensure-env.sh no-install / check contract ---

def test_no_install_healthy_exits_zero(tmp_path):
    home, _ = _make_home(tmp_path)
    r = _run("scripts/ensure-env.sh", home, "--no-install")
    assert r.returncode == 0
    assert "conda create" not in r.stderr


def test_no_install_missing_exits_one_and_prints_guidance(tmp_path):
    home, _ = _make_home(tmp_path, with_env=False)
    r = _run("scripts/ensure-env.sh", home, "--no-install")
    assert r.returncode == 1
    assert "conda create -y -n pdfs-to-epub" in r.stderr


def test_check_prints_nothing_on_stdout(tmp_path):
    home, _ = _make_home(tmp_path)
    r = _run("scripts/ensure-env.sh", home, "--check")
    assert r.stdout.strip() == ""


# --- pdfs-to-epub.sh --gui dispatch (roadmap 21) ---


def _repo_with_stub_gui(tmp_path):
    """Copy the CLI shim next to a stub launch-gui.sh that prints its args.

    The shim execs "$SCRIPT_DIR/launch-gui.sh", so copying the shim next to a
    stub pins both the delegation target and the SCRIPT_DIR-relative resolution
    (a stub launch-gui.sh in the repo root would not isolate the test).
    """
    repo = tmp_path / "repo"
    repo.mkdir()
    shim = repo / "pdfs-to-epub.sh"
    shim.write_text((ROOT / "pdfs-to-epub.sh").read_text())
    shim.chmod(0o755)
    stub = repo / "launch-gui.sh"
    stub.write_text('#!/bin/bash\necho "GUI_LAUNCHED:$*"\n')
    stub.chmod(0o755)
    return repo


def test_gui_flag_delegates_to_gui_launcher(tmp_path):
    """--gui delegates to launch-gui.sh; remaining args forwarded verbatim."""
    repo = _repo_with_stub_gui(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    r = subprocess.run(
        ["bash", str(repo / "pdfs-to-epub.sh"), "--gui", "--check", "foo"],
        capture_output=True, text=True, timeout=60, cwd=str(elsewhere),
    )
    assert r.returncode == 0, r.stderr
    assert "GUI_LAUNCHED:--check foo" in r.stdout


def test_gui_flag_any_position_is_stripped(tmp_path):
    """--gui may appear at any position; it is stripped, other args forwarded as-is."""
    repo = _repo_with_stub_gui(tmp_path)
    r = subprocess.run(
        ["bash", str(repo / "pdfs-to-epub.sh"), "foo", "--gui", "--bar"],
        capture_output=True, text=True, timeout=60,
    )
    assert r.returncode == 0, r.stderr
    assert "GUI_LAUNCHED:foo --bar" in r.stdout


def test_gui_dispatch_precedes_env_resolution(tmp_path):
    """--gui dispatches before the shim's env scan: a missing env still delegates."""
    home, _ = _make_home(tmp_path, with_env=False)
    repo = _repo_with_stub_gui(tmp_path)
    env = _env(Path(home).parent, home)
    r = subprocess.run(
        ["bash", str(repo / "pdfs-to-epub.sh"), "--gui"],
        capture_output=True, text=True, timeout=60, env=env,
    )
    assert r.returncode == 0, r.stderr
    assert "GUI_LAUNCHED:" in r.stdout


# --- launch-gui.sh report modes never launch the GUI ---

def test_launch_gui_check_exits_without_gui(tmp_path):
    home, _ = _make_home(tmp_path)
    r = _run("launch-gui.sh", home, "--check")
    assert r.returncode == 0
    assert "pdfs-to-epub-gui" not in r.stdout + r.stderr


def test_launch_gui_no_install_never_launches(tmp_path):
    home, _ = _make_home(tmp_path, with_env=False)
    r = _run("launch-gui.sh", home, "--no-install")
    assert r.returncode == 1
    assert "pdfs-to-epub-gui" not in r.stdout + r.stderr


# --- setup.sh happy path (healthy stub) ---

def test_setup_sh_happy_path(tmp_path):
    home, _ = _make_home(tmp_path)
    r = _run("setup.sh", home)
    assert r.returncode == 0, r.stderr
    assert "All done!" in r.stdout


def test_setup_sh_missing_env_fails_cleanly(tmp_path):
    home, _ = _make_home(tmp_path, with_env=False)
    r = _run("setup.sh", home)
    assert r.returncode == 1
    # env is missing -> setup attempts creation and reports it cleanly
    assert "could not create the conda environment" in r.stderr or "Setup could not complete" in r.stderr
