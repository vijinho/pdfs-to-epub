# Long-running commands in agent sessions

[toc]

How to handle commands that outlive the harness's foreground/background
window — CI watches, `scripts/release.sh`, and the recovery pattern when one
is interrupted mid-run.

## The 600 s cap and CI watches

Background shell commands are killed at the harness timeout (default 600 s).
A `gh run watch <id> --exit-status` on a slow CI job will hit that cap even
when the run is healthy — **a watch timeout is not a stuck signal**; the run
continues on GitHub's runners. Re-establish the watch after each timeout
(`gh run watch <id> --exit-status` again) until it reports the conclusion.
Never treat a timeout as failure; check the run state with
`gh run view <id> --json status,conclusion` when in doubt.

CI timing (as of 2027-01-02): `setup-contract` is manual-only
(`.github/workflows/setup-contract.yml`, `workflow_dispatch` — decision
2027-01-01), so an ordinary CI run (push to main, PR) completes in ~3
minutes. Before the exclusion every run paid a 35–45 min `setup-contract`
pole (fresh venv + full dependency install + serial suite). Manual runs now
install from a pip cache (roadmap 142 — keyed on `pyproject.toml`), so re-runs
skip the wheel download/build — an install-only saving (the serial suite still
runs in full); the measured improvement awaits the next manual run — until
then, treat it like a long job.

## Detached execution for scripts longer than the cap

`scripts/release.sh` runs its own serial gates (ruff + mypy + pytest +
integration) plus a CI watch and a PyPI check — typically well over 10
minutes. Run it detached so the harness timeout cannot kill it mid-mutation:

```bash
nohup scripts/release.sh minor > /tmp/opencode/release.log 2>&1 &
echo "release pid: $!"
```

Then wait for the exit with a background waiter, and re-establish the waiter
on timeout (same pattern as the CI watch):

```bash
while kill -0 <pid> 2>/dev/null; do sleep 10; done
echo "=== release script exited ==="; tail -15 /tmp/opencode/release.log
```

Check the log's tail once at a natural breakpoint to confirm progress; the
script prints its gate results and the PyPI verification as it goes.

## Recovery after a mid-run interruption

If a long command was killed, verify which stage it reached before rerunning
— mutations happen at a specific point, so a kill may have lost nothing or
everything:

- `scripts/release.sh`: mutations (version bump, CHANGELOG rename, commit,
  tag, push) happen AFTER its local gates. Check `git log --oneline -1`,
  `git tag --list "v*"`, `git ls-remote --tags origin`, the `pyproject.toml`
  version, and `git status` before rerunning. If nothing mutated (the common
  case when the kill lands during the gates), the rerun is clean.
- Never rerun blindly on top of a partial mutation — the preconditions
  (clean tree, non-empty Unreleased, absent tag) fail loudly, which is the
  designed behaviour.

## gh CLI quirks

- `gh` may not be on PATH — it can live at
  `/home/linuxbrew/.linuxbrew/bin/gh`; invoke by absolute path or prepend.
- Some `gh run view ... -q '<template>'` invocations intermittently return
  empty output (transient API/formatting quirk). Retry with `gh run list` or
  a `--jq` form; do not conclude the run is missing from one empty response.