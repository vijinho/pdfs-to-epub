---
name: pdfs-to-epub-fleet
description: Operate a fleet of machines running pdfs-to-epub conversions — machine roles and SSH access, disjoint work assignment, detached launches, monitoring and watchdog rules, recovery, and scaling. Use when the user asks to run conversions across several machines, split a library, monitor fleet health, recover from a power cut or a dead machine, or add or remove a machine.
license: MIT
---

# Operate a conversion fleet

Generic fleet operation for pdfs-to-epub runs. The full operational guide
is docs/user/fleet-management.md; the real-world case study is
docs/user/large-library-guide.md. This skill is the operating summary an agent
needs to act.

## Roles and access

- Name machines by class, never hostname, in committed content ("AMD
  desktop", "CUDA laptop", "Mac mini", "M1 laptop").
- Every machine is reachable over SSH by alias (keys, not passwords; no IP
  addresses in committed files — docs/user/fleet-management.md).
- Fleet state lives outside the repo: `$HOME/fleet/` (handoff log + scripts
  + their tests). Append to the handoff log on every material change —
  sessions hand off through it, never through chat history.

## Assigning work

- Split into disjoint subsets (author folders, `--files-from` lists, size
  bands); verify disjointness by path intersection and coverage by count.
- Tune per machine with arguments — `--jobs`, `--order`, `--pages`,
  `--min-pages`/`--max-pages` — never hardcoded (user-varying parts are
  arguments, AGENTS.md §Repo hygiene).
- Workers convert on local disks; copy results back as a directory overlay
  (`preserve_folders` mirrors the relative layout); the merge is
  idempotent — re-run until every finished book is marked done.
- Copy-back over a flaky mount: when mount writes fail or sizes look
  padded (macfuse), move bytes over ssh (`ssh host "cat > dst" < src`) and
  verify with sha256 computed over ssh — never trust mount stat().

## Launching and monitoring

- Launch detached: `nohup bash -lc "~/run-script.sh" </dev/null
  >/dev/null 2>&1 & disown`. Stop with `kill -INT` (a draining run finishes
  the in-flight book first).
- Health = four checks, never log silence: processes alive, `.progress.json`
  parses, log tail (no new tracebacks; `[HEARTBEAT]` lines every 10 min;
  in-flight chunk-boundary lines for chunked books), disk above threshold.
- Watch rules: huge-book rule (restart only when the worker is dead or
  frozen AND the inference server idle > 45 min); no-double-restart;
  server-health deferrals are violations; quality-gate re-OCRs, retry
  lines, and quiet logs mid-book are noise.
- Long runs batch their EPUBs at the drain — a zero EPUB count mid-run is
  expected noise, not a stall. To deliver EPUBs progressively during a
  run, run the EPUB prebuild companion loop alongside it — or launch the
  CLI with `--epub-inline` for the same delivery natively (the flag applies
  at launch; a running CLI needs a relaunch). Canonical:
  large-library-guide §7. Reap companion processes by matching the
  worker script name (`pkill -f epub-prebuild`), not just the loop
  wrapper — orphaned workers accumulate across relaunches. Judge
  deliverables by the non-empty EPUB count (fleet-status `EPUBS_NONEMPTY`)
  — an empty EPUB is a failed build, not a conversion.

## Recovery

- Resume is automatic (done marks skip finished books; a killed book
  continues from its furthest completed page). Before relaunching: check
  the mount, compare resume counts (post ≥ pre), and spot-check one book.
  Full runbook: docs/user/power-cut.md.

## Scaling

- Adding a machine: install, SSH access + the verification sweep, a fresh
  disjoint subset, detached launch, inventory row.
- Removing a machine: drain with `kill -INT`, copy back, verify resume
  counts, remove the inventory row and alias.

## Canonical detail

- docs/user/fleet-management.md — the operational guide (roles, access,
  assignment, monitoring, recovery, scaling, delegation, troubleshooting).
- docs/user/large-library-guide.md — the conversion case study (§4 SSH access,
  §6 splitting, §7 monitoring + incremental EPUB delivery, §9 recovery).
- docs/user/power-cut.md — the recovery runbook.