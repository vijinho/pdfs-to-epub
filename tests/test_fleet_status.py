"""Tests for the fleet status script (scripts/fleet-status.sh) — roadmap 93.

The harness pattern is test_fleet_sync.py's: the script is bash and drives
the fleet over ssh, so these tests run it via subprocess with a stub ssh (the
remote body runs locally through `bash -s`), stub pgrep/ps on PATH, and a
fixture git repo cloned from a bare origin — never the real fleet, never the
network. The stub ssh additionally fails for a designated "unreach" host
alias, covering the sleeping-spare transport-failure path. Pins the KEY=VALUE
report contract the item-94 watchdog consumes: CLI liveness (+ pcpu), git
drift classification, heartbeat/last-activity extraction from a bounded log
tail, progress counts from .progress.json, the EPUB count through a symlinked
output dir (the k12 ~/k12-share shape — pins `find -H`), the idle-spare
(no-paths) shape, the summary block, and the exit semantics.
"""

import json
import os
import subprocess
from pathlib import Path

from helpers import _git, _git_config

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "fleet-status.sh"

# A healthy up-to-date host: two books converted (b, c), one OCR failure (a),
# one retries-exhausted (d), one abandoned (e), one pending (f), one deferred
# (g — roadmap 98 server health).
DEFAULT_PROGRESS = {
    "pdfs": {
        "a.pdf": "failed",
        "b.pdf": "done",
        "c.pdf": "done",
        "d.pdf": "retries-exhausted",
        "e.pdf": "abandoned",
        "f.pdf": "pending",
        "g.pdf": "deferred",
    },
    "failures": {"a.pdf": "OCR failed"},
    "retry_attempts": {"a.pdf": 1, "d.pdf": 3},
}

# Log lines in order — the LAST_ACTIVITY pin is the newest per-book line
# (the trailing [CONVERT] c.pdf); the heartbeat is the mid-log line.
DEFAULT_LOG = [
    "Found 6 PDF(s) in /src",
    "Already converted: 2 / 6",
    "  [CONVERT] b.pdf (12.3s)",
    "  [WARN]    a.pdf — OCR failed",
    ("Agreement re-OCR flag for c.pdf: 4 sampled page(s): mean agreement "
     "0.65 (trust >= 0.95, re-OCR < 0.9); rescued pages: []; demoted "
     "pages: [2]"),
    ("[HEARTBEAT] converted 2/6 · in flight 1 · queued 2 · EPUBs built 1 · "
     "failures 1 · ETA ~1.5h"),
    "  [CONVERT] c.pdf (45.6s)",
]

DEFAULT_EPUBS = 2  # two top-level + one nested by the fixture = 3 total


def _make_host_fixture(tmp_path, *, drift=None, log_lines=None,
                       progress=DEFAULT_PROGRESS, epubs=DEFAULT_EPUBS):
    """Build one host fixture: a repo against a bare origin (optional drift),
    a log file, and an output dir SYMLINKED to the real dir — the k12 shape
    (~/k12-share → a volume), which pins `find -H` following the path.

    drift=None → up to date; "code"/"docs" → one commit behind origin/main.
    progress: dict → written as .progress.json; None → absent; str → written
    raw (corrupt). epubs: int → that many top-level EPUBs + one nested.
    Returns (repo, log, out) — out is the symlink path.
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

    log = tmp_path / "host.log"
    if log_lines:
        log.write_text("\n".join(log_lines) + "\n")
    else:
        log.write_text("\n".join(DEFAULT_LOG) + "\n")

    out_real = tmp_path / "out-real"
    out_real.mkdir()
    if epubs:
        for i in range(epubs):
            (out_real / f"e{i}.epub").write_text("epub")
        sub = out_real / "Author"
        sub.mkdir()
        (sub / "nested.epub").write_text("epub")
    if progress is not None:
        text = progress if isinstance(progress, str) else json.dumps(progress)
        (out_real / ".progress.json").write_text(text)

    out = tmp_path / "out"
    out.symlink_to(out_real)
    return repo, log, out


def _stub_env(tmp_path, repo, log, out, *, running_cli, hosts="fake"):
    """Stub ssh/pgrep/ps + controlled env so the script runs hermetically.

    The ssh stub executes the remote body locally (`bash -s` reads stdin) and
    fails for the "unreach" alias (ssh's transport-failure shape — a sleeping
    host); the pgrep stub echoes a pid when running_cli is set; the ps stub
    answers the lstart and pcpu queries separately. FLEET_STATUS_* point at
    the fixture; the stub dir precedes the system paths so the stubs win
    resolution. The per-host LOG/OUT overrides are absolute fixture paths (no
    tilde — the remote body runs locally here).
    """
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()

    ssh = bin_dir / "ssh"
    ssh.write_text(
        "#!/bin/bash\n"
        # The host alias is $3: ssh -o <timeout> <host> bash -s.
        '[[ "$3" == "unreach" ]] && exit 255\n'
        "exec bash -s\n"
    )
    ssh.chmod(0o755)

    pgrep = bin_dir / "pgrep"
    pgrep.write_text(
        "#!/bin/bash\n"
        'if [[ "${FLEET_STATUS_TEST_RUNNING_CLI:-0}" == "1" ]]; then\n'
        "    echo 4242\n    exit 0\n"
        "fi\nexit 1\n"
    )
    pgrep.chmod(0o755)

    ps = bin_dir / "ps"
    ps.write_text(
        "#!/bin/bash\n"
        'case "$*" in\n'
        "    *lstart*) printf 'Tue Dec 30 02:00:00 2026\\n' ;;\n"
        "    *pcpu*)   printf '12.3\\n' ;;\n"
        "    *)        printf '' ;;\n"
        "esac\n"
    )
    ps.chmod(0o755)

    return {
        **os.environ,
        "PATH": f"{bin_dir}:/usr/bin:/bin",
        "FLEET_STATUS_HOSTS": hosts,
        "FLEET_STATUS_REPO": str(repo),
        "FLEET_STATUS_LOG_fake": str(log),
        "FLEET_STATUS_OUT_fake": str(out),
        "FLEET_STATUS_TEST_RUNNING_CLI": "1" if running_cli else "0",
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


def test_healthy_host_full_report(tmp_path):
    """Every key reported for a healthy, up-to-date host with a running CLI;
    exit 0; the summary line carries cli/git/progress."""
    repo, log, out = _make_host_fixture(tmp_path)
    env = _stub_env(tmp_path, repo, log, out, running_cli=True)
    r = _run(env)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "CLI_PID=4242" in r.stdout
    assert "CLI_SINCE=Tue Dec 30 02:00:00 2026" in r.stdout
    assert "CLI_PCPU=12.3" in r.stdout
    assert "BRANCH=main" in r.stdout
    assert "GIT_DRIFT=up-to-date" in r.stdout
    assert "GIT_BEHIND=0" in r.stdout
    assert "GIT_AHEAD=0" in r.stdout
    assert ("HEARTBEAT=converted 2/6 · in flight 1 · queued 2 · "
            "EPUBs built 1 · failures 1 · ETA ~1.5h") in r.stdout
    assert "LAST_ACTIVITY=  [CONVERT] c.pdf (45.6s)" in r.stdout
    assert ("PROGRESS=tracked=7 done=2 failed=1 retries-exhausted=1 "
            "abandoned=1 deferred=1") in r.stdout
    assert f"EPUBS={DEFAULT_EPUBS + 1}" in r.stdout  # through the symlink (-H)
    assert f"OUTPUT={out}" in r.stdout
    mtime_lines = [line for line in r.stdout.splitlines() if line.startswith("LOG_MTIME=")]
    assert len(mtime_lines) == 1
    assert mtime_lines[0][len("LOG_MTIME="):].isdigit()
    assert "=== SUMMARY ===" in r.stdout
    assert ("fake  cli=4242  git=up-to-date  tracked=7 done=2 failed=1 "
            "retries-exhausted=1 abandoned=1 deferred=1") in r.stdout


def test_no_cli_reports_none(tmp_path):
    """No running CLI: CLI_PID=none, no CLI_SINCE/CLI_PCPU; the log-derived
    keys still report (the log is evidence after the run ends too); exit 0."""
    repo, log, out = _make_host_fixture(tmp_path)
    env = _stub_env(tmp_path, repo, log, out, running_cli=False)
    r = _run(env)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "CLI_PID=none" in r.stdout
    assert "CLI_SINCE" not in r.stdout
    assert "CLI_PCPU" not in r.stdout
    assert "HEARTBEAT=converted 2/6" in r.stdout


def test_drift_code_exit_1(tmp_path):
    """Drift with a code gap: GIT_BEHIND=1 + GIT_CLASS=code; exit 1; the
    summary carries the drift string."""
    repo, log, out = _make_host_fixture(tmp_path, drift="code")
    env = _stub_env(tmp_path, repo, log, out, running_cli=True)
    r = _run(env)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "GIT_BEHIND=1" in r.stdout
    assert "GIT_CLASS=code (1 file(s))" in r.stdout
    assert "fake  cli=4242  git=1 behind, 0 ahead" in r.stdout


def test_drift_docs_only(tmp_path):
    """Docs-only drift: GIT_CLASS=docs-only; exit 1 (drift is a finding)."""
    repo, log, out = _make_host_fixture(tmp_path, drift="docs")
    env = _stub_env(tmp_path, repo, log, out, running_cli=True)
    r = _run(env)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "GIT_CLASS=docs-only" in r.stdout


def test_unreachable_host(tmp_path):
    """A host whose ssh fails (sleeping spare): UNREACHABLE line + exit 1;
    the reachable host still reports; the summary carries both."""
    repo, log, out = _make_host_fixture(tmp_path)
    env = _stub_env(tmp_path, repo, log, out, running_cli=True,
                    hosts="fake unreach")
    r = _run(env)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "=== fake ===" in r.stdout
    assert "CLI_PID=4242" in r.stdout
    assert "=== unreach ===" in r.stdout
    assert "UNREACHABLE  ssh failed" in r.stdout
    assert "unreach  UNREACHABLE" in r.stdout


def test_idle_spare_no_paths(tmp_path):
    """An unknown alias with no LOG/OUT defaults (the m1 idle-spare shape):
    CLI + git keys only; no HEARTBEAT/LAST_ACTIVITY/PROGRESS/EPUBS/OUTPUT/
    LOG_MTIME lines; exit 0."""
    repo, log, out = _make_host_fixture(tmp_path)
    env = _stub_env(tmp_path, repo, log, out, running_cli=False, hosts="spare")
    r = _run(env)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "CLI_PID=none" in r.stdout
    assert "GIT_DRIFT=up-to-date" in r.stdout
    for key in ("HEARTBEAT=", "LAST_ACTIVITY=", "PROGRESS=", "EPUBS=",
                "OUTPUT=", "LOG_MTIME="):
        assert key not in r.stdout


def test_missing_progress_file(tmp_path):
    """No .progress.json in the output dir: PROGRESS=none (not a hard gate);
    EPUBS still counted; exit 0."""
    repo, log, out = _make_host_fixture(tmp_path, progress=None)
    env = _stub_env(tmp_path, repo, log, out, running_cli=False)
    r = _run(env)
    assert r.returncode == 0, r.stdout + r.stderr
    assert f"PROGRESS=none (no .progress.json in {out})" in r.stdout
    assert f"EPUBS={DEFAULT_EPUBS + 1}" in r.stdout


def test_corrupt_progress_file(tmp_path):
    """Corrupt .progress.json: PROGRESS=unreadable (the python guard);
    exit 0."""
    repo, log, out = _make_host_fixture(tmp_path, progress="not json{")
    env = _stub_env(tmp_path, repo, log, out, running_cli=False)
    r = _run(env)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "PROGRESS=unreadable" in r.stdout


def test_bounded_log_tail(tmp_path):
    """The heartbeat older than the 2000-line bound is not reported (the
    bounded-tail probe); a recent last-activity line still is."""
    lines = [("[HEARTBEAT] converted 0/6 · in flight 1 · queued 5 · "
              "EPUBs built 0 · failures 0 · ETA —")]
    lines += [f"filler line {i}" for i in range(2500)]
    lines.append("  [CONVERT] z.pdf (9.9s)")
    repo, log, out = _make_host_fixture(tmp_path, log_lines=lines)
    env = _stub_env(tmp_path, repo, log, out, running_cli=False)
    r = _run(env)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "HEARTBEAT=" not in r.stdout  # the old heartbeat is outside the tail
    assert "LAST_ACTIVITY=  [CONVERT] z.pdf (9.9s)" in r.stdout