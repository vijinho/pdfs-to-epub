# Running multiple sessions

[TOC]

*How-to.* Coordinating two or more OpenCode sessions working on this repo at
the same time — the cross-session messaging mechanism, the clash-check
workflow, and a worked example (a dev session + a conversion/fleet session).

---

## Why multiple sessions

This project routinely runs more than one session at once, split by machine
and role:

- **Dev / roadmap session** — implements roadmap items and bug fixes, lands
  them on `main` through the standing-exception flow
  ([docs/dev/git-workflow.md](../dev/git-workflow.md) §Standing exception).
  Edits code, docs, and CHANGELOG.
- **Conversion / fleet session** — runs conversions on the fleet hosts,
  watches the fleet, and maintains the handoff log
  ([docs/user/large-library-guide.md](../user/large-library-guide.md) §7).
  Its edit scope may be narrowed by the maintainer (e.g. docs-only).

Contention is real: HEAD moves, dirty files mix, and two sessions can add to
the same file (`CHANGELOG.md` is the classic). The git-side rules live in
[docs/dev/git-workflow.md](../dev/git-workflow.md) §Concurrent sessions in a
shared checkout (the tiered rule: isolate first, liveness check, quiet
window). This doc covers the **OpenCode-side** coordination — how sessions
talk to each other and how the clash check runs as a workflow.

## Sessions and IDs

Every session has an ID (`ses_…`). Your own is the `OPENCODE_SESSION_ID`
environment variable (`echo $OPENCODE_SESSION_ID`); other sessions' IDs come
from the maintainer or the fleet handoff. IDs are ephemeral — never hard-code
one in committed content (the repo is product-only; AGENTS.md §Repo hygiene).
Address a session by its current ID, not by its title.

## Cross-session messaging

OpenCode exposes `tools.opencode.session.prompt` — send an instruction to
another independent session, immediately (`queue: false`) or queued behind its
current work (`queue: true`). Use it when the maintainer asks for
cross-session communication, or when it is necessary inside an explicitly
requested cross-session workflow — not as ambient chatter.

- The recipient receives the message as a user-role message prefixed
  `[From session <id> — respond normally here, do not reply back unless
  asked]`. The prefix tells you whether a reply is expected: "do not reply
  back unless asked" means absorb and act; an explicit ask ("reply either
  way") means reply.
- Reply with the same tool, targeting the sender's session ID. Keep the reply
  self-contained — the other session does not share your context (include
  file paths, the decision, and what you need from it).
- `tools.opencode.session.interrupt` stops a session (and its background
  commands and subagents) — for a runaway, not as a default.

## The clash check (workflow)

Before two sessions edit the same checkout concurrently, run the check — it
takes seconds and prevents the classic failures (a staged sweep of the other's
work, a mid-write edit, a moved HEAD):

1. **Enumerate the dirty set.** `git status --short` in the shared checkout.
   Files you did not touch belong to the other session (or are stale —
   investigate ownership first: `git diff`, mtimes, `ps`; unexpected changes
   are usually the other session's work in progress, never stale leftovers).
2. **Check mtime liveness.** A dirty file with an mtime inside the last 10
   minutes means a live editor — defer that file (git-workflow.md §Concurrent
   sessions, tier rule 2). When in doubt, treat it as live.
3. **Compare edit sets.** List the files you are about to touch and the files
   the other session announced. Overlap → sequence (one commits before the
   other starts), split (different files), or isolate (worktree per the tier
   rule). No overlap → proceed in parallel.
4. **Never `git add -A`.** Stage by name only — a sweep picks up the other
   session's uncommitted entries. The `CHANGELOG.md` race is the common case:
   both sessions add an entry under `## Unreleased`; whichever commits second
   re-reads the file first so both entries survive.
5. **Announce your edit set.** When you are about to touch shared files, tell
   the other session which files and when (cross-session messaging) — the
   worked example below shows the payoff.
6. **Async state goes to the handoff log.** Releases, landings, verification
   results, and fleet state belong in the fleet handoff
   (`~/fleet/fleet-handoff.md`), not in live prompts — prompts coordinate, the
   handoff records.

## Worked example — a dev session and a conversion session

Two sessions shared this checkout on 2027-01-02 (the overnight release +
roadmap batch). The example is by role, not by session ID (IDs are ephemeral).

- **The dev session** (roadmap work) landed the v3.15.0 release, roadmap item
  128 (copy-back tool), and bug B113 (health-monitor load window) — each on
  its own branch, PR-CI-watched, squash-merged into `main`.
- **The conversion session** (fleet watch + conversion ops) ran the fleet
  bands, live-validated roadmap 145, and found the B113 load-window race
  during a cold start.

The maintainer granted the conversion session a **docs-only edit exception**
(it may edit `docs/` but no code). The clash check then ran as a workflow:

1. The conversion session announced its three intended files
   (`docs/dev/design.md`, `docs/user/large-library-guide.md`, `CHANGELOG.md`)
   and asked whether any were in the dev session's edit set.
2. The dev session's dirty set was `AGENTS.md`, `docs/dev/git-workflow.md`,
   `tests/test_docs_sync.py` (a git-workflow reconciliation in progress),
   plus a pending `docs/roadmap.md` and `CHANGELOG.md`. Overlap: **only
   `CHANGELOG.md`** — the two sessions sequenced it (the conversion session
   committed first; the dev session re-read and appended its entry). The
   other two files had no overlap.
3. The conversion session flagged a stale line (`docs/dev/design.md` — the
   GUI's EPUB overlap described as "gone", superseded by roadmap 136). The dev
   session verified the claim against the code (`gui/worker.py` carries the
   bounded handoff) and approved a minimal annotation; neither session edited
   the same file concurrently.

The same loop carried the B113 fix: the conversion session reported the race
and proposed two fix options; the dev session recorded the bug (BUGS.md),
chose and implemented one (the sentinel-age load-window tolerance), landed it,
and the conversion session live-validated it on the next cold start.
**Ops discovery → dev fix → ops validation** is the two-session pattern this
repo relies on; the handoff log and explicit cross-session replies are what
keep it coherent.

## Rules of thumb

- Prompts coordinate; the handoff log records. Never let a decision live only
  in a prompt.
- One canonical home per fact — a second session's doc edit should link to the
  canonical home, not restate it (AGENTS.md §Docs maintenance).
- When a session asks "reply either way", reply — silence reads as "proceed
  with your default", which is fine only when it is.
- Isolation beats waiting (the tier rule): when both sessions need to edit
  code, the second takes a worktree.