# Managing a fleet of machines — a practical guide

[toc]

A generic operational guide for running a fleet of two or more machines:
what roles to give them, how they reach each other, how work is assigned,
how you watch them, how you recover them, and how you scale them up or
down. The patterns are workload-agnostic; the worked examples come from
the project's own fleet (large-library conversion), generalised into
machine classes so any setup can copy them.

This is the operational counterpart to
[large-library-guide.md](large-library-guide.md), which is the conversion
case study — one real workload end to end, with the decisions and why.
Where a fact already has a canonical home, this guide links to it instead
of restating it (AGENTS.md §Docs maintenance — one canonical home per
fact).

---

## 1. Machine classes and roles

Name your machines by **class**, not by hostname, in anything committed —
hostnames vary per setup, classes travel (AGENTS.md §Repo hygiene). The
classes used in the project's own fleet:

| Role | Machine class (example) | What it does |
|------|-------------------------|--------------|
| **Coordinator / dev box** | Linux workstation (AMD Ryzen desktop) | Repository, CI, monitoring automation, fleet coordination |
| **Production box** | Quiet Mac mini (Apple M6, MLX backend) | The long unattended run; library and outputs on its own drive |
| **GPU box** | Linux + NVIDIA GPU (GeForce RTX 5060 Ti laptop or desktop) | Bursty heavy compute — bake-offs, OCR-heavy subsets |
| **QA box** | Laptop (the slowest converter — Apple M1 machine) | Editorial review, verification, spot-checks |

Three rules that make the class table work:

1. **Roles are chosen per workload, not per machine.** A two-machine fleet
   collapses the table: one machine runs, the other coordinates and does
   QA. A machine may hold two roles; a role may move between machines
   between projects.
2. **Every machine is reachable over SSH, by alias** (§2) — the fleet is a
   set of aliases, never a set of IP addresses in committed files.
3. **The library and its outputs live on the machine that runs them** (or
   on a drive attached to it). Workers write locally and copy back (§4);
   nobody converts over a network mount for days at a time.

**Do it yourself:** write down your fleet as a class table before touching
any machine — one row per machine, role, hardware class, where its data
lives. This table is the seed of your inventory (§3).

**Checkpoint:** every machine in the table has a role, a class, and a data
location; no row contains a hostname or a personal absolute path.

---

## 2. Access — SSH keys and aliases

Machines reach each other with keys, never passwords:

```bash
ssh-keygen -t ed25519                    # if you have no key yet
ssh-copy-id <user>@<production-box>      # per machine
ssh <production-box> 'echo ok'           # must return ok without a password
```

Give each machine a short alias in `~/.ssh/config` (host name + user).
Committed files carry **aliases or mDNS names only — no IP addresses**
(the repository is public; see [../dev/security.md](../dev/security.md)).

Then run one verification sweep across every alias — pull, run the test
suite, smoke-test the CLI, convert one pilot book:

```bash
$HOME/fleet/scripts/verify-fleet.sh      # every fleet alias
```

The script is personal state and lives outside the repo (§3); what matters
is the pattern: **one command, every machine, same checks.**

Canonical detail: [large-library-guide.md](large-library-guide.md) §4.

**Checkpoint:** the sweep reports 0 failures on every machine.

---

## 3. Fleet state lives outside the repo

The repo ships as a product: any machine clones it and runs it with no
knowledge of the maintainer's setup (AGENTS.md §Repo hygiene). Personal
operational state — hosts, running pids, queues, handoff notes — lives in
`$HOME/fleet/`, never in the repo:

```
$HOME/fleet/
  fleet-handoff.md      # current state: hosts, pids, queues, handoff log
  scripts/
    verify-fleet.sh     # the §2 sweep
    resume-fleet.sh     # the §7 recovery sweep
    fleet-status.sh     # the §6 status view — read-only, KEY=VALUE
    fleet-sync.sh       # checkout freshness — drift report, ff-only pull
  tests/                # tests for the scripts themselves
```

Three disciplines make this work:

- **The handoff log is append-only.** Every material change — a machine
  added, a run launched, a recovery performed — gets a dated line: what
  changed, what to watch, what the next session should verify. Sessions
  and models hand off through this file, not through chat history: a new
  session reads it at start and never inherits stale assumptions.
- **One canonical home per fact.** The repo documents product behaviour;
  `$HOME/fleet/` documents operational state. A fact stated in both is a
  fact that will drift — keep the product fact in the repo and the
  operational fact (pids, queues, host state) outside.
- **Test the scripts hermetically.** They drive the fleet over ssh and read
  live state — their tests stub ssh/pgrep/ps and drive them against a
  fixture git repo (cloned from a bare origin), never the real fleet or
  the network, so the suite runs anywhere.

**Checkpoint:** `git grep` for your hostnames and personal paths in the
repo returns nothing outside sanctioned exception files
(`tests/test_repo_hygiene.py` enforces this mechanically).

---

## 4. Assigning work across machines

Split the workload into **disjoint subsets** so no unit is processed twice:

- **Folder subsets** — stage non-overlapping directory trees per machine
  (symlinks work). The simplest split; no code change needed.
- **Explicit file lists** — `--files-from PATH` takes a list of files, so
  any partition works (page-count-balanced, mixed groups) without
  re-staging.
- **Size bands** — give the slower machine a `--files-from` list of the
  largest units and run `--order size` on both machines; the fast machine
  works smallest-first, the slow machine takes the expensive tail, and
  both converge. Balance so the slower machine's wall time ≈ the faster
  machine's remaining time.

Two invariants to verify before launch:

1. **Disjoint** — intersect the subsets by path; the intersection is empty.
2. **Complete** — the subsets together cover the workload by count.

Per-machine tuning is argument-passed, never hardcoded: `--jobs`
(parallelism per machine), `--order {alpha,size,pages}`, `--pages`
(band filtering), `--min-pages`/`--max-pages` — the user-varying parts are
CLI flags and settings keys (AGENTS.md §Repo hygiene).

**Copy-back:** workers convert on their local disks (faster, safer) and
results are periodically folded into the production tree with
`pdfs-to-epub --copy-back` (stage, resolve, overlay, verify each copy, merge the done marks).
The output root, library root, resolver and layout can come from the `copy_back`
settings keys (`copy_back_output` / `copy_back_library` / `copy_back_resolver` /
`copy_back_layout`; the CLI flags win), so a scheduled invocation carries only
the per-run source flag.
With `preserve_folders: true` (the default) on both machines, the worker's
output tree mirrors the relative layout, so the copy is a directory overlay
at the matching relative path — idempotent, re-runnable until every finished
unit is marked done. Mechanism:
[../dev/design.md](../dev/design.md) §Copy-back.

If subsets *do* overlap, resume semantics save you: a unit whose output
already exists is skipped, not redone — but only when the copy-back landed
before the second machine reaches it; otherwise it is genuinely processed
twice. Disjoint lists avoid the question entirely.

Canonical detail: [large-library-guide.md](large-library-guide.md) §6.

**Checkpoint:** subsets disjoint (path intersection empty) and covering
(count matches); each machine's job only sees its own subset.

---

## 5. Launching detached

Long runs must outlive your SSH session. Detachment comes from `nohup` +
`disown` — no `screen`/`tmux` required:

```bash
# Launcher script per machine: explicit source dir, output dir, log.
nohup bash -lc "$HOME/run-conversion.sh" </dev/null >/dev/null 2>&1 &
disown
```

The launcher script sets the environment and invokes the CLI with explicit
paths and a log (`2>&1 | tee run.log`). Resume is automatic on relaunch:
finished units are skipped via the progress file; the unit in flight at
interruption continues from its checkpoint — completed chunks of its work
are persisted, so only the partial chunk is redone (mechanism:
[../dev/design.md](../dev/design.md) §CLI-specific design — "Mid-book
checkpointing").

**Stopping is `kill -INT`:** during a pause window the run exits at once;
during processing it drains first — the in-flight unit gets a bounded grace
(5 minutes) to finish and its done mark lands if it does; otherwise the run
abandons it and exits on its own, the book resumes from its checkpoint (B106 —
the watchdog's TERM escalation stays a rare backstop). Never `kill -9` a
running converter: you lose the in-flight unit's done mark, not its
work-in-progress (the resume logic continues it from its checkpoint either
way, but a clean drain also closes the log and the progress file
consistently).

**Checkpoint:** the run survives a dropped SSH session (check the log grows
after reconnecting); `kill -INT` drains cleanly on the next stop.

---

## 6. Monitoring and watchdogs

**Do not judge job health by a single glance at the log** — it can sit
quiet for minutes while a large unit is mid-flight. Check four things
instead (canonical detail: [large-library-guide.md](large-library-guide.md)
§7):

1. **Processes** — the run and its worker are alive (`pgrep`). On a split
   backend (client + separate inference server), sample the *server's* CPU
   as the processing evidence — the client can sit near-idle while waiting.
2. **Progress file** — `<output>/.progress.json` parses; pending counts grow
   as work is enqueued. A flat done count mid-run is expected (done marks
   land at drain), not a stall.
3. **Log tail** — no new tracebacks or repeated errors. Long runs emit a
   `[HEARTBEAT]` line every 10 minutes (converted / in flight / queued /
   built / failures / ETA); identical counters across consecutive beats are
   the stall signal — silence on a large unit is not.
4. **Disk** — free space above your threshold; outputs grow, source is
   untouched. Below the floor, stop that host's CLI (kill -INT → bounded
   drain → kill -TERM if it hangs) and do not relaunch — hold until the
   user restarts it; a halted host is not a violation on later ticks.

**Watch rules — violations vs noise.** Health is judged from processes +
the progress file + logs, never from log silence:

- **Huge-unit rule:** restart only when the worker is dead or frozen at ~0%
  CPU **and** the inference server has been idle for more than 45 minutes.
  Judge by worker/GPU CPU and the queue trend — never by a quiet log.
- **No-double-restart:** if the running command line already carries the
  restart marker (a flag added at the last restart), a restart already
  happened — verify health only, do not restart again.
- **Server-health deferrals are violations:** deferred log lines and the
  deferred count in the progress file mean the server was unhealthy at
  dispatch — restart it per the huge-unit rule.
- **Expected noise (never a violation):** quality-gate re-OCRs, retry lines,
  a quiet log mid-unit, a flat done count before drain, a zero EPUB count
  mid-run (EPUBs batch at drain; an EPUB prebuild companion can deliver them
  progressively — large-library-guide §7).

**The watchdog itself.** Run a periodic tick (every ~30 minutes is a
proven interval) with standing authority to fix — relaunch, pull, restart —
and bounded retry-with-backoff on transient races (10–30 s waits, ≤ ~2 min)
before surfacing anything. Each tick appends to the handoff log (§3), so
the next watchdog or human session inherits the state. Each tick's report
carries per-host deliverable counts — the non-empty EPUB count (the real
conversions; an empty EPUB is a failed build) and copy-back state — so
finished work is visible, not raw file counts (canonical:
[large-library-guide.md](large-library-guide.md) §7).

**Checkout freshness.** Keep every host's checkout current while code is
being updated — a host on old code can miss the very fix its run depends
on. `fleet-sync.sh` (§3) owns this duty: it reports drift and pulls
ff-only, and never restarts anything. Canonical detail:
[large-library-guide.md](large-library-guide.md) §7.

**Record per-host quirks in the handoff inventory.** Quirks are expected
behaviour worth carrying between sessions — a run launched before the B106
handler fix can ignore SIGINT (launch-context inheritance) and needs TERM
for restarts; a sleeping spare reporting UNREACHABLE is expected noise, not
an alarm. Write them to the handoff file (§3) so every watchdog session
inherits them instead of rediscovering them.

**Concurrent sessions.** If more than one session (human or agent) touches
the fleet's repo, isolate: concurrent sessions work in their own git
worktree, never moving HEAD under a live session; a quiet window precedes
touching `main`; the base is verified before landing
(`docs/dev/git-workflow.md` §Concurrent sessions).

**Checkpoint:** every tick's verdict is backed by the four checks, not by
the log's mood; every violation has a handoff-log line.

---

## 7. Recovery and resume

Resume is automatic — finished units are skipped on relaunch — but three
cautions cover the failures resume logic cannot protect against (canonical
detail: [power-cut.md](power-cut.md) and
[large-library-guide.md](large-library-guide.md) §9):

1. **Mount check before relaunch** — a stale or missing volume is the one
   failure resume cannot fix. Check the mount on every machine before its
   sweep relaunches it.
2. **Compare resume counts** — the post-recovery "Already converted: N"
   must be at least the pre-recovery N. A smaller N means the progress file
   was lost or clobbered — stop and investigate before relaunching.
3. **Spot-check one unit** — the unit in flight at cut time is the most
   likely to carry a partial artifact; convert-check one of them by hand.

The automated sweep (`$HOME/fleet/scripts/resume-fleet.sh`) codifies the
pattern: check-before-act — healthy machines are reported, dead sessions
are relaunched, resume skips finished units.

**Checkpoint:** every machine reports a resume count ≥ its pre-cut count;
one spot-checked unit reads correctly.

---

## 8. Scaling up and down

**Adding a machine:**

1. Install per machine (the repo's own setup docs —
   [conda-env-setup.md](conda-env-setup.md),
   [setup-macos.md](setup-macos.md) for the macOS deltas).
2. SSH access from the coordinator (§2) + the verification sweep.
3. Re-split if needed: give the new machine a disjoint subset (§4); the
   existing machines keep their lists — resume makes the overlap harmless
   but wasteful, so prefer fresh disjoint lists.
4. Launch on the new machine detached (§5); add it to the inventory (§3).

**Removing a machine:**

1. Drain it: `kill -INT`, wait for the in-flight unit's done mark (§5).
2. Copy its outputs back (§4) and verify the resume counts on the remaining
   machines before any further splitting.
3. Remove its row from the inventory and its alias from the sweep.

**Checkpoint:** inventory, SSH aliases, and running jobs agree — no alias
without a job, no job without an inventory row.

---

## 9. Delegating fleet work

Fleet work delegates well — installs, benchmarks, splits, launches,
monitoring, recovery, gated reprocessing. Three things make delegation
work (canonical detail:
[large-library-guide.md](large-library-guide.md) §10):

- **Grant standing authority explicitly.** Vague requests get vague
  results: "monitor every 30 minutes with full authority to fix — relaunch,
  pull, restart, commit fixes with tests green" is a working instruction;
  "keep an eye on it" is not. Set scope boundaries too ("never modify the
  source library", "do not touch my terminal session").
- **Verify, don't assume.** The delegate's claims are inputs, not proof:
  "CI is green" → check the run yourself; "the job is healthy" → check
  processes, progress file, and disk yourself, at least until you trust
  the pattern; "recovery complete" → compare resume counts and spot-check.
- **Keep the irreplaceable jobs.** The readability judgment (sample units
  and read them), the trust decisions on quality flags, and the final
  accept stay with the human.

**Checkpoint:** every delegated claim you act on has been independently
verified at least once.

---

## 10. Troubleshooting patterns

| Symptom | First check | Action |
|---------|-------------|--------|
| Log silent for a long time | Worker/server CPU + queue trend | Huge-unit rule (§6): restart only if dead/frozen **and** server idle > 45 min |
| Run exited unexpectedly | Handoff log + log tail + progress file | Recovery sweep (§7); mount check before relaunch |
| Relaunch converts a finished unit | Progress file + copy-back state | Resume fallback only covers units whose outputs landed — verify, then `--reconvert` selectively if needed |
| Two machines produce the same unit | Subset path intersection | Subsets overlap (§4) — re-split disjointly |
| Red CI on `main` | The failing job's log | Reproduce the failing test locally before blocking on it; fix-forward, never leave `main` red across sessions |
| Disk fills overnight | Free space + output growth rate | Below the floor: stop the CLI (kill -INT → bounded drain → TERM if it hangs), no relaunch — hold until the user restarts; then prune or copy back |
| A machine stops answering | SSH from the coordinator; power state | Physical check; on return, recovery sweep + resume-count comparison |

---

## Related reading

- [large-library-guide.md](large-library-guide.md) — the conversion case
  study this guide generalises: the real fleet, the real decisions.
- [power-cut.md](power-cut.md) — power-cut recovery runbook.
- [../dev/security.md](../dev/security.md) — why committed files carry no IPs, secrets,
  or personal paths.
- [../dev/git-workflow.md](../dev/git-workflow.md) — concurrent sessions, sync-before-
  push, landing discipline (§Concurrent sessions is the fleet-relevant part).
- [../agents/session-start.md](../agents/session-start.md) — the orientation pass every agent
  session runs first (fleet state lives outside the repo).
- [benchmarking.md](benchmarking.md) — measuring machines before you assign
  them roles.