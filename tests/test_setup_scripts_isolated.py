"""Isolated tests for the setup/env scripts.

These stub HOME with a fake conda install (a fake conda.sh, a fake env
python, fake surya_ocr/pandoc binaries) and assert the scripts' behavior
without touching the real environment.
"""

import os
import subprocess
import sys
from pathlib import Path

import yaml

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


# --- launch-gui.sh CLI-args → settings bridge (roadmap 23) ---

_BRIDGE_BASE = "theme: light\nfont_sans: Inter\nocr_backend: surya\n"


def _bridge_home(tmp_path):
    """Fake HOME whose env python runs the real bridge for `-m` calls.

    The stub env python delegates `python -m pdfs_to_epub.gui_bridge ...` to
    the test interpreter (has pyyaml, and PYTHONPATH points at the real repo),
    so launch-gui.sh's bridge invocation is exercised for real; every other
    invocation (the GUI exec) just logs its args. Returns (home, gui_log).
    """
    home, _ = _make_home(tmp_path)
    env_bin = home / "miniconda3" / "envs" / "pdfs-to-epub" / "bin"
    gui_log = tmp_path / "gui_args.log"
    (env_bin / "python3").write_text(
        "#!/bin/bash\n"
        'if [[ "$1" == "-m" && "$2" == "pdfs_to_epub.gui_bridge" ]]; then\n'
        f"    exec {sys.executable} \"$@\"\n"
        "fi\n"
        f'echo "GUI_LAUNCHED:$*" >> "{gui_log}"\n'
        "exit 0\n"
    )
    (env_bin / "python3").chmod(0o755)
    cfg = home / ".config" / "pdfs-to-epub"
    cfg.mkdir(parents=True)
    (cfg / "settings.yml").write_text(_BRIDGE_BASE)
    return home, gui_log


def test_launch_gui_bridges_cli_args_into_settings(tmp_path):
    """launch-gui.sh merge-writes mappable CLI flags before the GUI launches."""
    home, gui_log = _bridge_home(tmp_path)
    env = _env(Path(home).parent, home)
    r = subprocess.run(
        ["bash", str(ROOT / "launch-gui.sh"), "--dpi", "300", "src", "out"],
        capture_output=True, text=True, timeout=60, env=env,
    )
    assert r.returncode == 0, r.stderr
    assert "GUI_LAUNCHED" in gui_log.read_text()  # the GUI still launches
    saved = yaml.safe_load((home / ".config" / "pdfs-to-epub" / "settings.yml").read_text())
    assert saved["dpi"] == 300
    assert saved["output_dir"].endswith("out")
    # Merge-write preserved the untouched GUI-only keys.
    assert saved["theme"] == "light"
    assert saved["font_sans"] == "Inter"
    assert saved["ocr_backend"] == "surya"
    # The source positional has no settings key — warned, not written.
    assert "src" in r.stderr


def test_launch_gui_unknown_flag_warns_and_launches(tmp_path):
    """Unknown flags no longer reject the launch (exit 2) — they warn and go."""
    home, gui_log = _bridge_home(tmp_path)
    env = _env(Path(home).parent, home)
    r = subprocess.run(
        ["bash", str(ROOT / "launch-gui.sh"), "--bogus"],
        capture_output=True, text=True, timeout=60, env=env,
    )
    assert r.returncode == 0, r.stderr
    assert "--bogus" in r.stderr
    assert "GUI_LAUNCHED" in gui_log.read_text()


def test_gui_shim_cli_args_reach_settings(tmp_path):
    """End-to-end: pdfs-to-epub.sh --gui <cli args> bridges into settings.yml."""
    home, gui_log = _bridge_home(tmp_path)
    env = _env(Path(home).parent, home)
    r = subprocess.run(
        ["bash", str(ROOT / "pdfs-to-epub.sh"), "--gui", "--dpi", "300", "--window", "default"],
        capture_output=True, text=True, timeout=60, env=env,
    )
    assert r.returncode == 0, r.stderr
    assert "GUI_LAUNCHED" in gui_log.read_text()
    saved = yaml.safe_load((home / ".config" / "pdfs-to-epub" / "settings.yml").read_text())
    assert saved["dpi"] == 300
    assert saved["running_hours_enabled"] is True
    assert saved["start_hour"] == 0
    assert saved["stop_hour"] == 7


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
    # B66: both failure messages are deterministic under the fake home —
    # pin each branch unconditionally (the old first disjunct matched
    # nothing; the test passed only via the second).
    assert "could not create the 'pdfs-to-epub' environment" in r.stderr
    assert "Setup could not complete" in r.stderr


def _hint_env(tmp_path, *, with_pacman):
    """Fake HOME + a fully controlled PATH for the setup.sh missing-pandoc
    hint branch: stubs for uname/dirname/cat (the only externals the scripts
    run before the hint), plus pacman when requested. No real /usr/bin on
    PATH, so the test is hermetic even on hosts that ship a pandoc there
    (the dev box does) — and on hosts that don't."""
    home, _ = _make_home(tmp_path, with_pandoc=False)
    hintbin = tmp_path / "hintbin"
    _stub_bin(hintbin / "uname", "echo Linux")  # setup.sh PLATFORM detection
    # Pure-builtin cat (reads stdin, echoes lines) and a pure-bash dirname.
    # The cat body is a plain string (not raw): '%s\\n' must land in the file
    # as '%s\n' for printf, and "$line" must be quoted — an unquoted $line
    # word-splits the heredoc into one word per line.
    _stub_bin(hintbin / "cat",
              "while IFS= read -r line; do printf '%s\\n' \"$line\"; done")
    _stub_bin(hintbin / "dirname", r'''p="$1"
if [[ "$p" != */* ]]; then printf '.\n'; exit 0; fi
p="${p%/*}"
[[ -z "$p" ]] && p="/"
printf '%s\n' "$p"''')
    if with_pacman:
        _stub_bin(hintbin / "pacman")
    env = os.environ.copy()
    env["HOME"] = str(home)
    env["PATH"] = str(hintbin)
    return env


def test_setup_sh_missing_pandoc_hints_pacman_on_arch(tmp_path):
    """Arch/CachyOS host (pacman on PATH): the install hint names pacman,
    not apt — the fleet's Linux machines run CachyOS."""
    env = _hint_env(tmp_path, with_pacman=True)
    r = subprocess.run([_bash(), str(ROOT / "setup.sh")],
                       capture_output=True, text=True, timeout=60, env=env)
    assert r.returncode == 1
    assert "pacman -S pandoc" in r.stderr


def test_setup_sh_missing_pandoc_hints_apt_without_pacman(tmp_path):
    """No pacman on PATH: the hint falls back to the Debian/Ubuntu apt form."""
    env = _hint_env(tmp_path, with_pacman=False)
    r = subprocess.run([_bash(), str(ROOT / "setup.sh")],
                       capture_output=True, text=True, timeout=60, env=env)
    assert r.returncode == 1
    assert "apt install pandoc" in r.stderr


# --- scripts/lib/env.sh: shared env functions (R3 extraction) ---

def _bash():
    """Absolute bash path — the test env's PATH may not contain bash."""
    import shutil
    return shutil.which("bash") or "/bin/bash"


def _env_lib_copy(tmp_path):
    """Copy scripts/lib/env.sh with the NVIDIA device check pointed at fake paths.

    The real check tests /dev/nvidia0 || /proc/driver/nvidia/version — host
    truth that needs root to fake. Rewriting those two paths in a copy lets
    the fallback test drive every branch hermetically. Returns (lib_path, node)
    where `node` is the fake device file to touch for the NVIDIA-present cases.
    """
    lib = (ROOT / "scripts" / "lib" / "env.sh").read_text()
    node = tmp_path / "nvidia0"
    lib = lib.replace("/dev/nvidia0", str(node))
    lib = lib.replace("/proc/driver/nvidia/version", str(tmp_path / "nvversion"))
    lib_path = tmp_path / "env_lib.sh"
    lib_path.write_text(lib)
    return lib_path, node


def _run_fallback(tmp_path, lib_path, backend=None):
    """Source the lib copy, call env_nvidia_backend_fallback, echo the backend var.

    PATH holds only tmp_path/bin — docker/nvidia-ctk resolve only when stubbed,
    never from the host. Returns the exported SURYA_INFERENCE_BACKEND ("" unset).
    """
    env = os.environ.copy()
    env["PATH"] = str(tmp_path / "bin")
    env.pop("SURYA_INFERENCE_BACKEND", None)
    if backend is not None:
        env["SURYA_INFERENCE_BACKEND"] = backend
    r = subprocess.run(
        [_bash(), "-c", f'source "{lib_path}"; env_nvidia_backend_fallback; printf \'%s\' "$SURYA_INFERENCE_BACKEND"'],
        capture_output=True, text=True, timeout=60, env=env,
    )
    assert r.returncode == 0, r.stderr
    return r.stdout


def test_nvidia_fallback_exports_llamacpp_without_docker(tmp_path):
    """NVIDIA present + no docker/nvidia-ctk → llamacpp (vllm cannot start)."""
    lib_path, node = _env_lib_copy(tmp_path)
    node.touch()  # fake NVIDIA device node
    assert _run_fallback(tmp_path, lib_path) == "llamacpp"


def test_nvidia_fallback_keeps_pinned_backend(tmp_path):
    """A pinned SURYA_INFERENCE_BACKEND is never overridden."""
    lib_path, node = _env_lib_copy(tmp_path)
    node.touch()
    assert _run_fallback(tmp_path, lib_path, backend="vllm") == "vllm"


def test_nvidia_fallback_silent_when_docker_and_toolkit_present(tmp_path):
    """NVIDIA present + docker + nvidia-ctk on PATH → surya auto-detects (no export)."""
    lib_path, node = _env_lib_copy(tmp_path)
    node.touch()
    _stub_bin(tmp_path / "bin" / "docker")
    _stub_bin(tmp_path / "bin" / "nvidia-ctk")
    assert _run_fallback(tmp_path, lib_path) == ""


def test_nvidia_fallback_silent_without_nvidia(tmp_path):
    """No NVIDIA node → no export regardless of docker presence."""
    lib_path, _node = _env_lib_copy(tmp_path)
    assert _run_fallback(tmp_path, lib_path) == ""


def test_all_env_python_finds_home_layout_env(tmp_path):
    """env_all_env_python resolves envs/$CONDA_ENV/bin/python3 from the home layout."""
    home = tmp_path / "home"
    env_bin = home / "miniconda3" / "envs" / "pdfs-to-epub" / "bin"
    env_bin.mkdir(parents=True)
    _stub_bin(env_bin / "python3")
    lib_path = tmp_path / "env_lib.sh"
    lib_path.write_text((ROOT / "scripts" / "lib" / "env.sh").read_text())
    env = os.environ.copy()
    env["HOME"] = str(home)
    env["PATH"] = "/usr/bin:/bin"  # no conda on PATH → the home-layout scan only
    r = subprocess.run(
        [_bash(), "-c", f'source "{lib_path}"; env_all_env_python; printf \'%s\' "$ALL_ENV_PY"'],
        capture_output=True, text=True, timeout=60, env=env,
    )
    assert r.returncode == 0, r.stderr
    assert r.stdout == str(env_bin / "python3")


def test_all_env_python_empty_when_no_env(tmp_path):
    """env_all_env_python leaves ALL_ENV_PY empty when no env python exists."""
    home = tmp_path / "home"
    home.mkdir()
    lib_path = tmp_path / "env_lib.sh"
    lib_path.write_text((ROOT / "scripts" / "lib" / "env.sh").read_text())
    env = os.environ.copy()
    env["HOME"] = str(home)
    env["PATH"] = "/usr/bin:/bin"
    r = subprocess.run(
        [_bash(), "-c", f'source "{lib_path}"; env_all_env_python; printf \'%s\' "$ALL_ENV_PY"'],
        capture_output=True, text=True, timeout=60, env=env,
    )
    assert r.returncode == 0, r.stderr
    assert r.stdout == ""
