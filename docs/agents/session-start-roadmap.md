# Roadmap sessions — working on docs/roadmap.md

[toc]

Companion to [session-start.md](session-start.md) — the roadmap-item
specialisation. The canonical rules live elsewhere and are linked, not
restated: the file format and Decision-line discipline live in
`docs/roadmap.md` itself, and the branch/merge/push mechanics live in
`AGENTS.md` §Roadmap discipline and §Git workflow. This document describes
the session procedure: how an agent takes roadmap items and lands them.

## Starting a roadmap session

1. **Orient first** — the full pass in [session-start.md](session-start.md)
   (sync `main`, run the suite, verify the handoff's claims against the repo).
2. **Verify the item against the file** — quote the item number, title,
   difficulty tag, and Decision line exactly as `docs/roadmap.md` carries
   them. The Decision line is already recorded there, so the session starts
   at Implement, not Decide; re-decide only when the scope forces a new
   decision (then ask with ranked options — the human confirms or redirects).
3. **Cut the working branch** — `roadmap/<N>-<slug>` from fresh `main`
   (`git fetch origin` first; `AGENTS.md` §Git workflow, the
   sync-before-starting rule).
4. **One item per cycle** — never bundle two unrelated items; if the prompt
   names a sequence, respect the recorded sequencing constraint in
   `docs/roadmap.md` §Implementation order.

## Running the cycle

- Implement against the recorded Decision; accuracy outranks speed
  (`docs/dev/design.md` §Overview).
- Gates before commit: `ruff check .` + the full pytest suite + `mypy .`
  over the whole tree, tests included. Suite red = never commit.
- Docs synced in the same commit: remove the item from `docs/roadmap.md`
  (done history lives in `CHANGELOG.md`), add the `CHANGELOG.md` entry, and
  update any doc that restates the changed behaviour (the docs-sync grep —
  `AGENTS.md` §Conventions).
- Push under the standing roadmap exception (tests green + docs + CHANGELOG
  in the same commit), then watch CI green after every push — red means fix
  forward until green. Land via squash-merge into `main` immediately; never
  leave an item on its working branch across sessions.

## Multiple items

- One at a time, each landing via its own `roadmap/<N>-<slug>` branch
  squash-merged into `main`.
- Never start the next item before the previous one has landed green.
- If `main` moves mid-item (another session landed), merge it into the branch
  before continuing or pushing (`AGENTS.md` §Git workflow).

## Keeping the roadmap current

- Difficulty tags, Decision lines, and the implementation-order note are
  updated in the same commit as any material scope change or landing — the
  roadmap file carries only the live backlog; landed detail lives in its
  `CHANGELOG.md` entry (`AGENTS.md` §Roadmap discipline, anti-bloat
  convention).
- Triage passes (and bug triage passes) are docs-only commits — one item per
  interactive prompt, decisions recorded on the entry, never bundled with
  implementation work.

## What not to put in the task prompt

- **No history recap** — `CHANGELOG.md` carries it.
- **No re-stated conventions** — `AGENTS.md` carries them; re-stating risks
  contradicting the canonical version.
- **No guessed code structure** — state only what is verified, or say "check
  the code first" (B24 lesson: a prompt claim the agent trusts becomes a
  stale fact for the session).
- **One task per session** — fresh context is cheap, stale context is
  expensive.