"""Hermetic tests for the release script (scripts/release.sh) — roadmap 83.

The script bumps the version, renames the CHANGELOG Unreleased section,
commits, tags, pushes, and watches the release workflows. These tests
exercise it via subprocess against a fixture git repo (bare origin,
checked out on main) with stubbed gh/curl on PATH and stubbed gate
binaries under the fixture's .venv — never the network, never the real
release. The precedent is tests/test_fleet_sync.py (stubbed PATH + fixture
git repo). Covers the preflight checks (on main, clean tracked tree —
untracked files pass, non-empty Unreleased, tag absent), the semver bump
arithmetic for all three bump kinds, the dry-run no-mutation contract, and
the full run's version bump + Unreleased rename + release commit + tag
push. The 6582418 SIGPIPE regression (pipefail + `grep -q` reading a large
section through a pipe returned a false "empty" verdict) gets a pin on a
>64 KB Unreleased section.
"""

import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "release.sh"

# The standard fixture CHANGELOG — a non-empty Unreleased section.
_UNRELEASED = "# CHANGELOG\n\n## Unreleased\n\n### Fixed\n- Something fixed.\n"


def _git(cwd, *args):
    """Run git in cwd; fail loudly on error (fixture setup helper)."""
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    assert r.returncode == 0, f"git {args}: {r.stderr}"


def _git_config(cwd):
    """Per-repo identity so fixture commits work without global git config."""
    _git(cwd, "config", "user.email", "test@example.com")
    _git(cwd, "config", "user.name", "Test")


def _git_out(cwd, *args):
    """Run git in cwd and return stripped stdout (assertion helper)."""
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    assert r.returncode == 0, f"git {args}: {r.stderr}"
    return r.stdout.strip()


def _make_fixture(base, *, version="3.10.2", changelog=None,
                  branch="main", dirty=False, tag=None):
    """Build the release fixture under ``base``: a repo on main against a
    bare origin, the script copied into it, and stubbed gate binaries under
    its .venv.

    The script resolves every path from its own location (``SCRIPT_DIR/..``),
    so the copy inside the fixture makes the fixture root the release root.
    ``changelog`` overrides the CHANGELOG content (the Unreleased-section
    variants); ``dirty`` adds an uncommitted tracked change; ``tag`` creates
    a local tag (the tag-absent preflight variant). Returns the repo path.
    """
    base.mkdir(parents=True, exist_ok=True)
    repo = base / "repo"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "checkout", "-b", branch)
    _git_config(repo)
    (repo / "pyproject.toml").write_text(
        f'[project]\nname = "pdfs-to-epub"\nversion = "{version}"\n')
    (repo / "CHANGELOG.md").write_text(
        changelog if changelog is not None else _UNRELEASED)
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "initial")

    bare = base / "origin.git"
    _git(base, "init", "--bare", str(bare))
    _git(bare, "symbolic-ref", "HEAD", "refs/heads/main")
    _git(repo, "remote", "add", "origin", str(bare))
    _git(repo, "push", "-u", "origin", branch)

    if tag:
        _git(repo, "tag", tag)

    if dirty:
        (repo / "pyproject.toml").write_text(
            (repo / "pyproject.toml").read_text() + "\n# scratch\n")

    scripts = repo / "scripts"
    scripts.mkdir()
    shutil.copy2(SCRIPT, scripts / "release.sh")

    # Stubbed gate binaries — the script only checks they are executable,
    # then runs them; every gate passes silently.
    venv_bin = repo / ".venv" / "bin"
    venv_bin.mkdir(parents=True)
    for tool in ("ruff", "mypy", "python"):
        p = venv_bin / tool
        p.write_text("#!/bin/bash\nexit 0\n")
        p.chmod(0o755)
    return repo


def _stub_env(base):
    """Stub gh + curl on PATH so the workflow-watch and PyPI surfaces are
    hermetic.

    gh: ``run list`` emits one run id, ``run watch`` succeeds, ``release
    view`` fails (not found), ``release create`` succeeds. curl: always
    answers HTTP 200 (the PyPI-live check). The stub dir precedes the
    system paths so the stubs win resolution; the real python3 stays
    reachable for the CHANGELOG-rename heredoc.
    """
    bin_dir = base / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)

    gh = bin_dir / "gh"
    gh.write_text(
        "#!/bin/bash\n"
        "case \"$1 $2\" in\n"
        "    \"run list\") echo 123456 ;;\n"
        "    \"run watch\") exit 0 ;;\n"
        "    \"release view\") exit 1 ;;\n"
        "    \"release create\") exit 0 ;;\n"
        "    *) exit 0 ;;\n"
        "esac\n"
    )
    gh.chmod(0o755)

    curl = bin_dir / "curl"
    curl.write_text("#!/bin/bash\nprintf '200'\n")
    curl.chmod(0o755)

    return {
        **os.environ,
        "PATH": f"{bin_dir}:{os.environ.get('PATH', '/usr/bin:/bin')}",
    }


def _run(repo, *args, env):
    """Run the fixture's copy of the release script; capture everything."""
    return subprocess.run(
        ["bash", str(repo / "scripts" / "release.sh"), *args],
        capture_output=True, text=True, timeout=120, env=env, cwd=repo,
    )


def test_script_syntax():
    """The script parses cleanly."""
    r = subprocess.run(["bash", "-n", str(SCRIPT)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_requires_main(tmp_path):
    """The on-main preflight: a non-main branch fails before any mutation."""
    repo = _make_fixture(tmp_path, branch="release-work")
    r = _run(repo, "minor", env=_stub_env(tmp_path))
    assert r.returncode == 1, r.stdout + r.stderr
    assert "must be on main (on: release-work)" in r.stderr


def test_requires_clean_tracked_tree(tmp_path):
    """The clean-tree preflight: an uncommitted tracked change fails; an
    untracked file does not block (the ``grep -v '^??'`` exclusion)."""
    repo = _make_fixture(tmp_path, dirty=True)
    r = _run(repo, "minor", env=_stub_env(tmp_path))
    assert r.returncode == 1, r.stdout + r.stderr
    assert "uncommitted tracked changes" in r.stderr

    # Restore the tracked file, leave an untracked one — the gate passes.
    (repo / "pyproject.toml").write_text(
        '[project]\nname = "pdfs-to-epub"\nversion = "3.10.2"\n')
    (repo / "scratch.txt").write_text("untracked\n")
    r = _run(repo, "minor", "--dry-run", env=_stub_env(tmp_path))
    assert r.returncode == 0, r.stdout + r.stderr


def test_requires_nonempty_unreleased(tmp_path):
    """The Unreleased preflight: a missing section and a whitespace-only
    section each fail with their own message."""
    base_a = tmp_path / "a"
    repo = _make_fixture(base_a, changelog="# CHANGELOG\n\n### Fixed\n- x\n")
    r = _run(repo, "minor", env=_stub_env(base_a))
    assert r.returncode == 1, r.stdout + r.stderr
    assert "no '## Unreleased' section" in r.stderr

    base_b = tmp_path / "b"
    repo2 = _make_fixture(base_b,
                          changelog="# CHANGELOG\n\n## Unreleased\n\n   \n")
    r2 = _run(repo2, "minor", env=_stub_env(base_b))
    assert r2.returncode == 1, r2.stdout + r2.stderr
    assert "section is empty" in r2.stderr


def test_large_unreleased_passes(tmp_path):
    """6582418 regression: a Unreleased section larger than the 64 KB pipe
    buffer passes the non-empty check. The old implementation piped the
    section into ``grep -q`` under pipefail — echo died of SIGPIPE while
    grep still wrote, so the pipeline failed and a big section read as
    "empty" (measured: 117 KB). The bash regex match reads no pipe."""
    big = ("# CHANGELOG\n\n## Unreleased\n\n### Fixed\n"
           + "".join(f"- Entry {i} — " + "x" * 90 + "\n"
                     for i in range(1300)))
    assert len(big) > 64 * 1024          # past the pipe-buffer threshold
    repo = _make_fixture(tmp_path, changelog=big)
    r = _run(repo, "minor", "--dry-run", env=_stub_env(tmp_path))
    assert r.returncode == 0, r.stdout + r.stderr
    assert "Release: 3.10.2 -> 3.11.0 (minor)" in r.stdout


def test_tag_must_be_absent(tmp_path):
    """The tag preflight: an existing tag for the next version fails."""
    repo = _make_fixture(tmp_path, tag="v3.11.0")
    r = _run(repo, "minor", env=_stub_env(tmp_path))
    assert r.returncode == 1, r.stdout + r.stderr
    assert "tag v3.11.0 already exists" in r.stderr


def test_bump_arithmetic(tmp_path):
    """The semver arithmetic for all three bump kinds (dry-run output)."""
    for bump, expected in (("major", "4.0.0"), ("minor", "3.11.0"),
                           ("patch", "3.10.3")):
        base = tmp_path / bump
        repo = _make_fixture(base)
        r = _run(repo, bump, "--dry-run", env=_stub_env(base))
        assert r.returncode == 0, r.stdout + r.stderr
        assert f"Release: 3.10.2 -> {expected} ({bump})" in r.stdout


def test_dry_run_mutates_nothing(tmp_path):
    """--dry-run: every preflight/computation runs, the plan prints, and
    nothing changes — no version bump, no rename, no commit, no tag."""
    repo = _make_fixture(tmp_path)
    before = (repo / "pyproject.toml").read_text()
    changelog_before = (repo / "CHANGELOG.md").read_text()
    commits_before = _git_out(repo, "rev-list", "--count", "HEAD")
    r = _run(repo, "minor", "--dry-run", env=_stub_env(tmp_path))
    assert r.returncode == 0, r.stdout + r.stderr
    assert "DRY RUN — stopping before any mutation." in r.stdout
    assert (repo / "pyproject.toml").read_text() == before
    assert (repo / "CHANGELOG.md").read_text() == changelog_before
    assert _git_out(repo, "rev-list", "--count", "HEAD") == commits_before
    assert "v3.11.0" not in _git_out(repo, "tag", "--list")


def test_full_run_bumps_renames_commits_and_tags(tmp_path):
    """The full hermetic run: the version bumps, the Unreleased heading
    renames into the tag section, the release-prep commit lands, and the
    tag is created and pushed to origin (the gh/curl stubs make the
    watch + PyPI surfaces hermetic)."""
    repo = _make_fixture(tmp_path)
    r = _run(repo, "minor", env=_stub_env(tmp_path))
    assert r.returncode == 0, r.stdout + r.stderr

    assert 'version = "3.11.0"' in (repo / "pyproject.toml").read_text()

    changelog = (repo / "CHANGELOG.md").read_text()
    assert "## v3.11.0 — tagged v3.11.0 (main) (" in changelog
    assert "## Unreleased" not in changelog

    assert (_git_out(repo, "log", "-1", "--format=%s")
            == "chore: release prep for v3.11.0")
    assert "v3.11.0" in _git_out(repo, "tag", "--list")
    assert "refs/tags/v3.11.0" in _git_out(repo, "ls-remote", "--tags", "origin")
    assert "✓ v3.11.0 released" in r.stdout