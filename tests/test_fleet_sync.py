"""Tests for the fleet sync script (scripts/fleet-sync.sh) — roadmap 66.

The script is bash and drives the fleet over ssh. These tests exercise it via
subprocess with a stub ssh (the remote body runs locally through `bash -s`),
stub pgrep/ps on PATH, and a fixture git repo cloned from a bare origin —
never the real fleet, never the network. Covers the running-CLI awareness
(RUN report line + RESTART recommendation on a code gap) and pins the
pre-existing up-to-date / drift / pull behaviour against the restructure.
"""

import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "fleet-sync.sh"


def _git(cwd, *args):
    """Run git in cwd; fail loudly on error (fixture setup helper)."""
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    assert r.returncode == 0, f"git {args}: {r.stderr}"


def _git_config(cwd):
    """Per-repo identity so fixture commits work without global git config."""
    _git(cwd, "config", "user.email", "test@example.com")
    _git(cwd, "config", "user.name", "Test")


def _make_fixture(tmp_path, drift):
    """Build a repo checked out against a bare origin, optionally behind it.

    drift=None → up to date; "code" → a pdfs_to_epub/ commit pushed to the
    origin (the gap touches code); "docs" → a docs-only commit. Returns the
    repo path the script checks. The second clone pushes the drift commit so
    the checked-out repo is BEHIND origin/main by one commit.
    """
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "checkout", "-b", "main")
    _git_config(repo)
    (repo / "book.md").write_text("initial\n")
    pkg = repo / "pdfs_to_epub"
    pkg.mkdir()
    (pkg / "pkg.py").write_text("value = 1\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "initial")

    bare = tmp_path / "origin.git"
    _git(tmp_path, "init", "--bare", str(bare))
    _git(bare, "symbolic-ref", "HEAD", "refs/heads/main")
    _git(repo, "remote", "add", "origin", str(bare))
    _git(repo, "push", "-u", "origin", "main")

    if drift is not None:
        other = tmp_path / "other"
        _git(tmp_path, "clone", str(bare), str(other))
        _git_config(other)
        if drift == "code":
            target = other / "pdfs_to_epub" / "pkg.py"
            target.write_text("value = 2\n")
        else:
            docs = other / "docs"
            docs.mkdir()
            (docs / "note.md").write_text("docs only\n")
        _git(other, "add", ".")
        _git(other, "commit", "-m", f"drift {drift}")
        _git(other, "push", "origin", "main")
    return repo


def _stub_env(tmp_path, repo, *, running_cli):
    """Stub ssh/pgrep/ps + controlled env so the script runs hermetically.

    The ssh stub executes the remote body locally (`bash -s` reads stdin);
    the pgrep stub echoes a pid when running_cli is set, the ps stub reports
    a fixed start time. FLEET_SYNC_HOSTS/REPO point at the fixture; the stub
    dir precedes the system paths so the stubs win resolution.
    """
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()

    ssh = bin_dir / "ssh"
    ssh.write_text("#!/bin/bash\nexec bash -s\n")
    ssh.chmod(0o755)

    pgrep = bin_dir / "pgrep"
    pgrep.write_text(
        "#!/bin/bash\n"
        "if [[ \"${FLEET_SYNC_TEST_RUNNING_CLI:-0}\" == \"1\" ]]; then\n"
        "    echo 4242\n    exit 0\n"
        "fi\nexit 1\n"
    )
    pgrep.chmod(0o755)

    ps = bin_dir / "ps"
    ps.write_text("#!/bin/bash\nprintf 'Tue Dec 30 02:00:00 2026\\n'\n")
    ps.chmod(0o755)

    return {
        **os.environ,
        "PATH": f"{bin_dir}:/usr/bin:/bin",
        "FLEET_SYNC_HOSTS": "fake",
        "FLEET_SYNC_REPO": str(repo),
        "FLEET_SYNC_TEST_RUNNING_CLI": "1" if running_cli else "0",
    }


def _run(script_env, *args):
    """Run the script with the stub env; capture everything."""
    return subprocess.run(
        ["bash", str(SCRIPT), *args], capture_output=True, text=True,
        timeout=120, env=script_env,
    )


def test_script_syntax():
    """The script parses cleanly."""
    r = subprocess.run(["bash", "-n", str(SCRIPT)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_up_to_date_no_cli(tmp_path):
    """Up-to-date host, no running CLI: PASS, exit 0, no RUN line (regression)."""
    repo = _make_fixture(tmp_path, drift=None)
    env = _stub_env(tmp_path, repo, running_cli=False)
    r = _run(env)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "PASS  up to date with origin/main" in r.stdout
    assert "RUN" not in r.stdout


def test_up_to_date_running_cli(tmp_path):
    """Up-to-date host with a running CLI: RUN line reported, exit 0, no RESTART.

    The up-to-date case carries no restart recommendation — a running CLI on
    a current checkout loaded current code (a pull landing under it is the
    subtle case the raw start time lets a human judge).
    """
    repo = _make_fixture(tmp_path, drift=None)
    env = _stub_env(tmp_path, repo, running_cli=True)
    r = _run(env)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "RUN   running CLI pid 4242 since Tue Dec 30 02:00:00 2026" in r.stdout
    assert "RESTART" not in r.stdout


def test_drift_code_running_cli_restart(tmp_path):
    """Drift + code gap + running CLI: RUN + RESTART with the commit count, exit 1."""
    repo = _make_fixture(tmp_path, drift="code")
    env = _stub_env(tmp_path, repo, running_cli=True)
    r = _run(env)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "1 behind" in r.stdout
    assert "gap touches code (1 file(s) under pdfs_to_epub/ or environment.lock)" in r.stdout
    assert "RUN   running CLI pid 4242" in r.stdout
    assert ("RESTART recommended: running CLI predates 1 code commit(s) "
            "on origin/main") in r.stdout


def test_drift_docs_only_no_restart(tmp_path):
    """Docs-only drift: RUN line reported but no RESTART recommendation, exit 1."""
    repo = _make_fixture(tmp_path, drift="docs")
    env = _stub_env(tmp_path, repo, running_cli=True)
    r = _run(env)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "gap is docs-only" in r.stdout
    assert "RUN   running CLI pid 4242" in r.stdout
    assert "RESTART" not in r.stdout


def test_drift_code_no_cli(tmp_path):
    """Drift + code gap, no running CLI: the existing drift report is unchanged."""
    repo = _make_fixture(tmp_path, drift="code")
    env = _stub_env(tmp_path, repo, running_cli=False)
    r = _run(env)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "gap touches code" in r.stdout
    assert "RUN" not in r.stdout
    assert "RESTART" not in r.stdout


def test_pull_production_code_gap_note(tmp_path):
    """--pull on the production alias with a code gap: PASS + the existing NOTE.

    Pins the pull path against the restructure and that the running-CLI report
    coexists with it (RUN line before the pull, NOTE after).
    """
    repo = _make_fixture(tmp_path, drift="code")
    env = _stub_env(tmp_path, repo, running_cli=True)
    env["FLEET_SYNC_PRODUCTION"] = "fake"   # the fixture machine IS the production box
    r = _run(env, "--pull")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "RUN   running CLI pid 4242" in r.stdout
    assert "PASS  pulled to origin/main" in r.stdout
    assert "NOTE  production box: EPUB builds pick the code up at spawn" in r.stdout