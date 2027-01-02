# Power cuts and recovery

A power-cut kills processes, not disks. This project is built to survive one:
the resume state is written atomically, all work is pushed, models and
environments persist, and every machine's conversion is idempotent — the worst
loss is whatever was in flight on each machine at the moment power went away.
This page is the recovery runbook; for the wider story of running a large
library across a home fleet, see [large-library-guide.md](large-library-guide.md).

## What survives vs what dies

| Asset | Survives a power-cut? | Why |
|-------|-----------------------|-----|
| Git state | Yes | Everything is pushed; `main` on the remote is the source of truth |
| Conversion progress | Yes | `.progress.json` is written atomically (tmp + rename under an exclusive lock) — a torn write leaves the previous good state |
| Converted books / EPUBs | Yes | On disk (output tree; EPUBs beside their source files) |
| Models, [conda](https://docs.conda.io) envs, caches | Yes | Persist on disk — no re-download after a cut |
| Benchmark history | Yes | Append-per-run files (`.jsonl`) — finished rows survive |
| Screen sessions, CLI, in-flight OCR | **No** | Processes die; the in-flight book's completed chunks survive on disk, so it resumes from its furthest completed page (roadmap 97) |

## Automated recovery: `resume-fleet.sh`

The runbook as a script — check-before-act and idempotent: a healthy machine
is reported and left alone; only a dead conversion session is relaunched.
It lives outside the repo (`~/fleet/scripts/` — ssh aliases and per-host
paths are setup-specific, roadmap 99):

```bash
~/fleet/scripts/resume-fleet.sh       # every fleet alias
~/fleet/scripts/resume-fleet.sh <alias> ...   # a subset
~/fleet/scripts/resume-fleet.sh --dry-run     # report only; relaunch nothing
~/fleet/scripts/resume-fleet.sh --verify      # also run the full verify-fleet sweep
```

Per machine it checks: ssh reachability, then — on the **production box** —
the library volume mount, the resume-state file (parses + resume picture), and
the conversion session (relaunch + confirm if dead). Worker boxes get a
reachability + checkout/process report.

Configuration is env-overridable (defaults are this project's fleet — no
secrets, no IPs baked in; see [../dev/security.md](../dev/security.md)):

| Env var | Meaning |
|---------|---------|
| `RESUME_FLEET_HOSTS` | space-separated ssh aliases |
| `RESUME_FLEET_PRODUCTION` | alias of the production conversion box |
| `RESUME_FLEET_LIBRARY` | library volume mount point on the production box |
| `RESUME_FLEET_OUTPUT` | output directory holding `.progress.json` |
| `RESUME_FLEET_LAUNCH` | relaunch command for the conversion session |
| `RESUME_FLEET_WATCH` | watcher-window command (run after launch) |

Exit status: 0 = every machine healthy or recovered; 1 = any machine needs
attention.

## Manual recovery, in order

Do these in order; each step has a check so you know you are on track.

### 1. The development / monitoring box

Boot it, then confirm the repository is clean and current
(`git status`, `git log -1` should match the remote `main`), and that any
scheduled monitoring jobs fire again. The repo is the source of truth — if
this machine's disk was lost too, clone fresh and re-establish SSH access and
agent authentication (see §Full rebuild below).

### 2. The production conversion box

1. **Confirm the library volume mounted.** This is the classic post-cut
   failure: the external drive is missing or stale, and the launch command
   hardcodes its paths. `df -h <library-mount>` must show the volume.
2. **Confirm the resume state.** `<output-dir>/.progress.json` should exist
   and parse. (Atomic writes make a torn write unlikely, but check.)
3. **Relaunch the detached job** (example values — adapt the launcher script
   and paths):

   ```bash
   nohup bash -lc "~/run-conversion.sh" </dev/null >/dev/null 2>&1 &
   disown
   # No resident status loop — the watchdog tick probes fleet-status.sh.
   ```

   Resume skips finished files; the in-flight book continues from its
   checkpoint — the furthest completed page (roadmap 97).
4. **Verify.** The log should show a resume line (`Already converted: N of
   M` with N at least the pre-cut count), a conversion process should appear
   within a minute, and the log should carry no tracebacks.

### 3. Worker / GPU boxes

Re-run their job scripts (idempotent — finished books skip). Pull first so
they run current code; a running job keeps its loaded modules until restart,
so pulling mid-run is safe.

### 4. Everything

Run `~/fleet/scripts/verify-fleet.sh` — the codified sweep that catches dead
processes, drift, and missing mounts in one pass.

## Cautions

- **Never relaunch before the mount check.** Writing against a stale or
  missing volume is the one failure mode resume logic cannot protect against.
- **Do not trust a silent resume.** Compare the resume count against the
  pre-cut count; a lower count means the resume state was lost or reset.
- **After a cut, spot-check one converted book** before walking away — the
  in-flight book at cut time is the one most likely to have a partial artifact.

## Full rebuild (this machine's disk lost too)

1. Clone the repository; recreate the virtual environment (`./setup.sh` or
   the conda steps in [conda-env-setup.md](conda-env-setup.md)).
2. Re-establish SSH access to the fleet (keys, host aliases) and agent
   authentication; regenerate host-key trust if DHCP changed addresses.
3. Recreate any scheduled monitoring jobs.
4. Nothing else is unique to the machine — the library, outputs, and code
   live on the production box and the remote.

## What is safe to expose

This repository is public. Fleet topology, hardware, measured rates, book
titles, and output statistics are fine to publish; keep IP addresses,
credentials, tokens, and personally-named paths out of commits (rules:
[../dev/security.md](../dev/security.md)). The guide and its examples use role names
(production box, GPU box, QA box) and placeholders for exactly this reason.