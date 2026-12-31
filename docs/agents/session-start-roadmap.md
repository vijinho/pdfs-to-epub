# Roadmap-item session — fill-in prompt template

[toc]

Companion to [session-start.md](session-start.md) — the roadmap-item
specialisation. Copy the template below into the new session's first message
and fill every `<…>` blank; delete the lines that do not apply. The repo is
the agent's memory — `AGENTS.md` carries the standing rules (per-item cycle,
gates, docs-sync surfaces, branch/merge mechanics), so the prompt carries
only what the repo cannot know: the item(s), the machine, and this
instance's constraints.

## Template

```
Task: <one sentence: which roadmap item(s), what and why>
Machine(s): <local | ssh <host>> — project checkout (~/src/pdfs-to-epub by
            default)
Type: roadmap item — one item per cycle (docs/roadmap.md)
Items: <N — <title>> [<N+1 — <title>, sequenced after N>] — Decision line(s)
       already recorded in docs/roadmap.md; no re-deciding at Implement
       unless scope forces a new decision (then ask with ranked options)
Scope: <CLI-only / also GUI; new module vs existing module; prerequisite
       refactor (name it); explicitly what's out>
Cycle: <if several items: one at a time, each landing via its own
       roadmap/<N>-<slug> branch squash-merged into main; recorded
       sequencing constraint, if any>
Fleet: <what runs where — ssh allowed or not; hermetic-only (no GPU/conda)
       constraint, if any>
Push: <autonomous under the standing roadmap exception — tests green + docs
       + CHANGELOG in the same commit; CI watched green after every push |
       ask first>
Done when: gates green (ruff + full pytest + mypy over the whole tree incl.
           tests) + docs synced in the same commit + CHANGELOG entry + the
           roadmap item removed from docs/roadmap.md (done history lives in
           CHANGELOG) + CI verified green
Before acting: orient — git pull, git status, run the suite; verify any claim
in this prompt against the code itself, not against other docs.
```

## Filling notes

- **Items** — quote the item number and title exactly as `docs/roadmap.md`
  carries them; the Decision line is already recorded there, so the session
  starts at Implement, not Decide. For several items, state the recorded
  sequence (e.g. "72 sequenced after 71 — shares the findings refactor").
- **Scope** — name the surfaces the item touches and the ones it must not.
  "CLI-only" is a real scope fact: it drives `gui_bridge.CLI_ONLY_FLAGS` +
  the settings.md/user-guide.md CLI-only lists. A prerequisite refactor
  belongs in the same cycle only when the item needs it (the 71/72 pair:
  the findings refactor landed with 71 because 72 consumes it).
- **Fleet** — name the machines with live work and the access rule (this
  session: batch conversions on the Mac mini / CUDA laptop — no ssh, hermetic-only on
  the AMD host; running CLIs pick up code at their next subprocess spawn).
- **Push** — the standing exception covers roadmap/bug-fix work: autonomous
  push when "ready" (tests green + docs + CHANGELOG in the same commit),
  squash-merge into `main`, CI watched green after every push (red → fix
  forward until green). Anything outside it stays local until asked.
- **Precedent** — the 71/72 repair-mode cycle (2026-12-30) is the worked
  example: `roadmap/71-fix-markdown` and `roadmap/72-fix-epub`, each
  squash-merged into `main` with docs synced and CI green. The CHANGELOG
  carries the full record; do not restate it in the prompt.

## Intake mode — let the agent ask

Instead of filling the template by hand, start the new session with the
instruction below and let the agent pop the questions itself (opencode's
question tool):

> Use docs/agents/session-start-roadmap.md as this session's intake: read the
> template, then ask me to fill every blank with the question tool — one
> question per blank, batching the independent ones, and offering a
> recommended option wherever the repo already constrains the answer (the
> item's recorded Decision line, the standing push exception, the gates).
> After the last blank, restate the filled-in task prompt for my
> confirmation, then run the orient step (git pull, git status, run the
> suite) and start the item cycle.

The questions map 1:1 to the template's blanks: machine(s), item(s) +
title, scope (in/out), cycle/sequencing, fleet access rules, push policy,
done-when extras. Where `docs/roadmap.md` already carries the answer
(Decision line, difficulty tag), the agent should propose it as the
recommended option rather than asking open-endedly — the human confirms or
redirects, never re-types facts the repo knows (B24 lesson: a prompt claim
the agent trusts becomes a stale fact for the session).

## What not to put in the prompt

Same rules as [session-start.md](session-start.md) §What not to put in the
prompt — no history recap, no re-stated conventions, no guessed code
structure, one task per session. For a roadmap item that is the cycle
discipline itself: never bundle two unrelated items, and never start the
next item before the previous one has landed green.