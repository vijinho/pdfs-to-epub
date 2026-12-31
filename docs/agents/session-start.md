# Starting a new task — coding-agent session prompt

[toc]

How to brief a coding agent (opencode or similar) at the start of a new task on
this project. The repo is the agent's memory — `AGENTS.md` carries the standing
rules, the docs carry the conventions, `CHANGELOG.md`/`BUGS.md` carry the
history. Your prompt should carry only what the repo cannot know: the task, the
machine context, and your constraints for this instance.

> The agent trusts your prompt the way it trusts docs: a stale claim in the
> prompt becomes a stale fact for the session (B24 lesson, pointed at you).
> State verified facts — or tell the agent to verify them, as the template
> does by default.

## Template

```
Task: <one sentence: what and why>
Machine(s): <local | ssh <host>> — project checkout (~/src/pdfs-to-epub by default)
Type: <bug | roadmap item | chore/docs>
Scope: <what's in — and explicitly what's out>
Done when: gates green (ruff + pytest + mypy; integration if the EPUB surface
           changed) + docs synced + CHANGELOG entry + <extra verification>
Push: only when I ask; then watch CI green before reporting done.
Before acting: orient — git pull, git status, run the suite; verify any claim
in this prompt against the code itself, not against other docs.
```

Type determines the workflow (`AGENTS.md`): **bug** → file it in `BUGS.md`
first (Repro + Expected vs actual), work on `fix/B<N>-…`, one bug at a time;
**roadmap item** → `roadmap/<N>-…` branch; **everything else** → `main`.
Roadmap-item sessions have a dedicated fill-in template:
[session-start-roadmap.md](session-start-roadmap.md).

## Worked examples

**A bug:**

> Task: the GUI's Re-queue Failed button leaves the status bar stale after
> re-queueing. Machine: local. Type: bug — file it in BUGS.md first, then
> `fix/B<N>-…` branch, one bug at a time. Scope: GUI worker + widget test only;
> don't touch the CLI. Done when: gates green + a widget test pins the fix +
> docs/CHANGELOG updated. Push when I ask.

**A real-conversion verification (machine-specific):**

> Task: verify a real conversion end-to-end on the AMD host (RX 7900 XTX) — fresh
> output folder, one `samples/` PDF, `--pages 1-2`, confirm `[EPUB ✓]` and
> [epubcheck](https://github.com/w3c/epubcheck) clean. Note: `samples/` is gitignored — copy a PDF in first if
> empty; the `.venv` is test-only, use the `pdfs-to-epub` [conda](https://docs.conda.io) env.

**A docs/process task:**

> Task: review whether docs/dev/releases.md still matches what release.sh actually
> does. Verify every claim against the script itself, not against other docs.
> Trivial drift → fix directly, same commit; anything bigger → BUGS.md §F.
> Push when I ask, watch CI.

## Machine notes (session mechanics)

Hardware profiles per machine: [../dev/testing.md](../dev/testing.md) §Hardware profiles.
Session-relevant gotchas only:

- **Fresh checkouts have no `samples/`** (gitignored) — copy a PDF in before a
  real conversion ([../user/conda-env-setup.md](../user/conda-env-setup.md) troubleshooting).
- **`.venv` is the test-only venv** (hermetic suite); real conversions use the
  `pdfs-to-epub` conda env ([../user/conda-env-setup.md](../user/conda-env-setup.md)).
- **Mac mini:** conda lives at `/opt/homebrew/Caskroom/miniconda/base` — only
  reachable via `conda info --base` ([../user/setup-macos.md](../user/setup-macos.md)).
- **M1 Pro machine:** no [ruff](https://docs.astral.sh/ruff/) installed — its gate is [pytest](https://docs.pytest.org/) only.
- **CUDA laptop:** [surya](https://github.com/datalab-to/surya)'s docker-vllm backend fails GPU discovery (`failed to
  discover GPU vendor from CDI`) — run real OCR with
  `SURYA_INFERENCE_BACKEND=llamacpp` (measured working on CUDA;
  [../user/surya.md](../user/surya.md) §4.2).
- **First GUI conversion can fail cold** (surya warm-up) — retry once
  ([../user/setup-macos.md](../user/setup-macos.md)).
- **SSH aliases** (`ssh <alias>` etc.) live in your local shell config — name the
  host you mean in the prompt.

## What not to put in the prompt

- **A recap of project history** — `CHANGELOG.md`/`BUGS.md` carry it.
- **Re-stated conventions** — `AGENTS.md` carries them; re-stating risks
  contradicting the canonical version (canonical-home rule: `AGENTS.md`
  §Docs maintenance).
- **Guessed code structure** — state only what you have verified, or say
  "check the code first".
- **Multiple unrelated tasks** — one task per session; fresh context is cheap,
  stale context is expensive.

## Session hygiene

1. **End every session green and pushed** (CI verified) — the next session
   inherits certainty, not archaeology.
2. **Start every session with the orient step** — `git pull && git status &&
   .venv/bin/python -m pytest tests/ -q` — before any task work.
3. **At decision points, ask for ranked options** (the roadmap/bug workflow
   mandates it) — judgment is where the human adds the most value.
4. **When something goes wrong, ask "what guard would have caught this?"** —
   turn the failure into a process improvement. That is the pattern behind
   every 2026-12 improvement: B26 → the CI toolchain pin, doc drift → the
   docs-sync guards, the release surprise → the readiness pass.
