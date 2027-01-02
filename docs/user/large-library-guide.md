# Converting a large library on a home fleet — a real-world guide

[toc]

This is a how-to written from a real project: a **5,465-book [Calibre](https://calibre-ebook.com) library
(~660,000 pages, mixed born-digital PDFs and scans)** converted to EPUBs
across a home network of ordinary machines — a quiet Mac mini as the
production converter, a Linux NVIDIA box, a laptop as the QA host, and a
development machine. The aim was *excellent accuracy*: output that reads like
the original, judged per book.

It is written for regular users, not developers. Every phase gives you two
tracks — **do it yourself** (exact commands) and **delegate it** (what to say
to an AI assistant, and what you still check yourself). Placeholders like
`<library>`, `<output>`, `<production-box>` stand in for your paths; machine
roles (production box, GPU box, QA box, dev box) are used instead of personal
names, because this repository is public (see [power-cut.md](power-cut.md)
§What is safe to expose).

Unfamiliar terms are defined in the glossary at the end of this guide.

> **The one principle that governs everything: accuracy outranks speed.**
> Every trade-off below — which machine converts, how quality is gated, when
> to re-OCR — follows from it.

---

## Start here — planning your own task

Planning before touching any machine is where this project earned its keep.
Work through this checklist first; each item points at the section that
expands it.

1. **Inventory the library.** Count books and pages; note how many are scans
   vs born-digital PDFs, and the language mix. The inventory drives every
   later estimate — the real library averaged ~120 pages per file (§12).
2. **Define the acceptance bar in one sentence** — e.g. "output reads like
   the original" — and pick the ~20 books you will personally spot-check
   (§8).
3. **Decide what never gets touched.** The source library stays read-only in
   spirit: pick the output directory now and keep resume state beside it
   (§2).
4. **List your machines and specs** — RAM, VRAM, disk headroom, noise
   tolerance, how many days each can run. Mark candidate roles (§1), but
   decide nothing yet.
5. **Set up SSH between the machines** — keys and short aliases, no IPs in
   committed files — then run the fleet verification sweep (§4).
6. **Install the stack on every machine** and verify with `--check` (§3).
7. **Run the bake-off**: the same 3–5 sample books on every candidate
   machine, spanning your content types; record time, power, and text
   agreement (§5).
8. **Assign roles from the evidence** — measured rate × stability over days ×
   noise × energy, per task class (§1, §13). Never peak speed alone.
9. **Decide the split**: one machine, or disjoint author-folder subsets with
   zero overlap (§6). Coordinate duplicate work before launching anything.
10. **Plan recovery before you need it** — power-cut runbook, resume
    semantics, the automated sweep (§9 and power-cut.md).
11. **Budget the quality tail** — gated reprocessing and light editing on
    top of conversion time; old and dense books are the hard tail (§8, §12).
12. **Launch detached, with logging and resume**, and monitor by processes +
    progress files + disk — not by watching screens (§7).

**Decisions only you can make.** The guide shows where judgment is needed,
not just clicks: which machine is the production box; trust-gate thresholds
for your content; which books to spot-check and what "good enough" means to
you; the final accept. Everything else delegates well (§10).

**When this plan is overkill.** A library one machine finishes in a day or
two needs no split, no cross-machine bake-off, and no fleet sweep: install,
launch detached with resume, spot-check. The phases still apply — only the
multi-machine parts drop out.

**One piece of advice.** Expect a multi-day job for a large library (the
real one: ~6.7 days on one quiet machine), delegate the mechanics with the
verification habits in §10, and keep the readability judgment for yourself —
it is the one thing the automation cannot decide for you.

---

## 1. The setup you are copying

| Role | Machine class in the real project | What it does |
|------|-----------------------------------|--------------|
| **Production box** | Quiet Mac mini, [MLX](https://github.com/ml-explore/mlx) backend | Runs the whole library conversion, overnight, for days |
| **GPU box** | Linux + NVIDIA GPU | Bake-off + the OCR-heavy subset of the library |
| **QA box** | Laptop (slowest converter) | Editorial/readability review, verification, spot-checks |
| **Dev box** | Linux workstation | Repository, CI, monitoring automation, fleet coordination |

The fleet at a glance (roles, not names — all reachable over SSH):

```
  Dev box ──────────────► Production box (quiet Mac, MLX)
  coordinates, CI,               runs the whole library
  overnight monitoring           for days; library + outputs
                                 on its own drive
        │
        ├──────────────► GPU box (Linux + NVIDIA)
        │                bake-off + OCR-heavy subset (bursty work)
        │
        └──────────────► QA box (laptop)
                         readability review of outputs (human judgment)
```

### Why each machine got its role

The roles were assigned by evidence, not assumption: a bake-off (§5) measured
every candidate machine on the same real books, and each task class went to
the machine whose measured strengths fit it. The decision rule was
**measured rate × stability over days × noise × energy** — never peak speed
alone (§13 records the full decision list):

- **The whole-library run went to the quiet Mac mini (production box).** A
  ~660k-page job must run uninterrupted for about a week, so the deciding
  criteria are stability and energy, not speed. Measured at 0.87 s/page on
  real books, the full library comes to ~6.7 days at ~2.1 kWh — wall time
  comparable to the GPU box at ~3% of its energy draw — and it is quiet
  enough to run overnight in a home. The GPU box would have been faster on
  some books but louder and hungrier, and bought nothing for a serial
  multi-day job.
- **The OCR-heavy subset went to the GPU box.** The bake-off measured it
  fastest on simple scans (0.117 s/page) — bursty heavy work suits a loud,
  power-hungry machine that runs in bursts rather than for days. The same
  bake-off showed the rate is content-driven, not machine-driven — 0.117 to
  2.94 s/page across three books on the same hardware — so no machine is
  "the fast one" in general; roles follow measured task fit, and the
  production box keeps the whole-library run. Per-book analysis:
  [benchmarking.md](benchmarking.md) §15.
- **The laptop took QA, not conversion.** Measured at ~42 s/file — too slow
  for a days-long run — but readability review is a human-paced, interactive
  task where throughput is irrelevant. A slow machine is fine for judging
  books; it is not fine for producing them.
- **The dev box kept coordination.** Repository, CI, and the overnight
  monitor need an always-on machine with the dev stack, and monitoring must
  never compete with the job it watches — so coordination lives on its own
  machine, away from the converter.

Any subset of this works for a smaller library — the method is what
transfers: measure each machine on real samples, then assign by task class.

**Real numbers, as expectations** (your hardware will differ — §5 shows how
to measure):

- The production box ran the library at a measured **0.87 s/page on real
  books** → about **6.7 days at ~2.1 kWh** for ~660k pages (estimate band
  4–9 days / 2.7 kWh).
- The GPU box measured **0.117–2.94 s/page depending on the book** — a 25×
  spread. Page complexity, not the machine, dominates. Never benchmark with
  one book and extrapolate.
- Library mean: **~120 pages per file**; 21% of books carried source URLs
  (useful as reference, never as ground truth).

---

## 2. What you need

**Hardware**

- One machine to run for days, quietly, with the library attached (an
  external drive is ideal — the source stays untouched, outputs go elsewhere).
- Optional: any faster machine for a bake-off; any machine for QA.
- 8 GB+ RAM per converter; 4 GB+ VRAM for GPU OCR (workers auto-detect and
  size themselves from VRAM).

**Software (per machine)**

- [miniconda](https://docs.conda.io/en/latest/miniconda.html) — the project
  creates its own `pdfs-to-epub` environment automatically.
- `[pandoc](https://pandoc.org)` (system package) — [Markdown](https://daringfireball.net/projects/markdown/) → EPUB.
- Optional: `[epubcheck](https://github.com/w3c/epubcheck)` (quality gate), `[tesseract](https://github.com/tesseract-ocr/tesseract)` (consensus gate).
- SSH access between the machines (keys, not passwords).
- An AI assistant if you want to delegate (this guide's second track).

Every external tool the project relies on — what each does and where to find
it — is listed in §14.

**The library itself**

- Calibre library or a plain folder tree of PDFs — both work; the CLI takes
  a source directory and recurses. Calibre metadata (`metadata.opf`) is read
  for titles/authors when present.
- Decide up front: **the source is never modified.** Outputs go to a separate
  directory; resume state lives beside the outputs.

---

## 3. Phase 1 — install on each machine

**Do it yourself:**

```bash
git clone https://github.com/vijinho/pdfs-to-epub.git
cd pdfs-to-epub
./setup.sh          # creates the conda env, checks the stack, plain-English output
./pdfs-to-epub.sh --check
```

Repeat per machine. On macOS follow [setup-macos.md](setup-macos.md); the
GPU box additionally needs its GPU backend (NVIDIA: CUDA build of [llama.cpp](https://github.com/ggml-org/llama.cpp);
Apple Silicon: the opt-in MLX backend per [surya.md](surya.md) §7).

**Delegate:**

> "Install pdfs-to-epub on machine X: clone the repository, run setup, and
> verify with `--check`. Report the backend it detects and anything missing."

**Checkpoint:** `--check` exits clean on every machine; each machine reports
the OCR backend it will use.

---

## 4. Phase 2 — SSH access and fleet verification

Machines need to reach each other without passwords: generate a key pair,
copy the public key to each machine's `authorized_keys`, and give each
machine a short alias in `~/.ssh/config` (host name + user). No IP addresses
in committed files — aliases or mDNS names only (public repository; see
[../dev/security.md](../dev/security.md)).

**Do it yourself:**

```bash
ssh-keygen -t ed25519            # if you have no key yet
ssh-copy-id <user>@<production-box>
ssh <production-box> 'echo ok'   # must return ok without a password
```

Then run the codified fleet sweep — it pulls, runs the test suite, smoke-tests
the CLI/GUI, and converts one sample PDF per machine:

```bash
~/fleet/scripts/verify-fleet.sh       # every fleet alias
```

**Delegate:**

> "Set up passwordless SSH from the dev box to all fleet machines with named
> aliases, then run ~/fleet/scripts/verify-fleet.sh and report any failure."

**Checkpoint:** `verify-fleet` reports 0 failures on every machine. This is
the trust gate — do not proceed on a machine that fails it.

---

## 5. Phase 3 — measure before you commit (the bake-off)

Do not assign roles by assumption. Convert **the same 3–5 sample books on
every candidate machine** and compare time, power, and *text quality*:

- Pick samples that span the library: one born-digital PDF, one clean scan,
  one dense old scan. The real project's bake-off used three books spanning
  0.117–2.94 s/page — the spread is the lesson.
- Record per-file durations and power (`--benchmark` appends history rows;
  `--bench-report` renders trends).
- Compare **text agreement** between machines on the same book (word-level
  overlap). Two engines that disagree materially on the same page mean one
  of them is guessing — investigate before trusting either.

**Choose the production box on measured rate × stability × noise × energy**,
not peak speed. In the real project the quiet Mac mini won on energy
(~3% of the GPU box's draw for comparable wall time) and quiet operation —
the GPU box kept the OCR-heavy subset (§1 and §13 record the decision and
its evidence).

**Delegate:**

> "Run a bake-off: convert the same sample books on machines X and Y, record
> timing and power per book, compare text agreement, and recommend which
> machine should be the production converter. Show me the evidence."

**Checkpoint:** a written comparison (the project keeps it in
[benchmarking.md](benchmarking.md)) with per-book numbers and a decision.

---

## 6. Phase 4 — split the library (optional, for multi-machine runs)

One machine can do the whole library (the real project's ETA was ~6.7 days
alone). Split when you want it faster:

- **Disjoint author folders** — the simplest split: stage symlink trees of
  non-overlapping folders per machine, so no book is converted twice. Calibre
  libraries sort naturally by author folder.
- **`--files-from`** *(roadmap item 54 — landed)* — an explicit file-list subset for arbitrary partitions
  (page-count-balanced, mixed scan/digital groups) without re-staging; the disjoint author-folder split above works today with no code change.
- **Size-band split** — no author-folder staging needed: give the slower
  machine a `--files-from` list of the largest books (e.g. the top ~35% of
  remaining bytes) and run `--order size` on both. The fast machine chews the
  small-book head smallest-first while the slow machine takes the expensive
  OCR-heavy tail; both converge, and the fast machine skips the tail once
  copy-back has landed it. Balance the band so the slower machine's wall time
  ≈ the fast machine's remaining time.
- **Coordinate duplicate work**: disjoint lists (author folders or size bands)
  avoid overlap entirely. If the lists *do* overlap, the resume fallback
  (non-empty Markdown → treated done) means a book both machines reach is
  skipped, not re-OCRed — but only when copy-back has landed before the second
  machine gets there; otherwise it is genuinely converted twice.
- **Copy-back**: worker machines write to their local disk (faster, safer);
  `pdfs-to-epub --copy-back` folds their finished books into the production
  tree — optional rsync staging, resolve each done book to its library entry
  (path overlay or a matcher executable), overlay the output at the matching
  relative path, verify each copy byte-for-byte (size + sha256 — a mismatch
  earns no done mark, so a re-run re-copies it), and merge the `done` marks
  into the production `.progress.json`. With `preserve_folders: true` on both machines the
  worker's output tree mirrors the production box's relative layout, so the
  copy is a direct directory overlay. The merge is idempotent — the
  production box's per-event progress rewrites can clobber a just-written
  entry, so re-run until every finished book is marked done. Mechanism:
  [../dev/design.md](../dev/design.md) §Copy-back.

**Verified production merge procedure.** Merge a finished band in two
phases: `--copy-back --dry-run` first (the plan — would-merge / skip /
epub-only / unresolved counts, no writes), then the real `--copy-back` —
the production run should match the dry-run plan exactly. Then spot-check
one merged book byte-for-byte (size + sha256 against its source) and
confirm the done-mark count delta matches the merged count. A production
fleet merge ran this shape on 2027-01-02: the dry-run plan (116 merge /
88 skip / 0 unresolved) matched the production run exactly, a byte-exact
sha256 spot-check verified, and the done-mark count delta confirmed the
merge (155 → 271).

**Delegate:**

> "Split the library across machines X and Y into disjoint author-folder
> subsets, balanced by page count, with no overlap. Stage them so each
> machine's job only sees its own subset."

**Checkpoint:** the subsets are disjoint (verify by path intersection) and
cover the library (verify by count).

---

## 7. Phase 5 — launch and run overnight

Run the conversion **detached** (it will outlive your session), with resume
state and a log:

**Do it yourself:**

```bash
# Detached launch — survives the ssh session, no terminal needed:
nohup bash -lc "~/run-conversion.sh" </dev/null >/dev/null 2>&1 &
disown
# No resident status loop — monitoring is the tick procedure below.
```

The launcher script sets the backend environment and runs the CLI with an
explicit source directory, an output directory, and a log (`2>&1 | tee`).
Resume is automatic: finished files are skipped; the file in flight at any
interruption continues from its checkpoint — the OCR dispatch is chunked and
every completed chunk is persisted, so a restart redoes at most the partial
chunk (a book below the chunk size, or a stale checkpoint, starts over;
canonical: [../dev/design.md](../dev/design.md) §CLI-specific design —
"Mid-book checkpointing"). `screen` is not required — detachment
comes from `nohup` + `disown`, monitoring from the log, the progress file,
and the overnight check below. Stopping is `kill -INT`: during a window
pause the run exits at once; during conversion it drains first — the
in-flight book gets a bounded grace (5 minutes) and its done mark lands if
it finishes in time; otherwise the run abandons it and exits on its own,
the book resumes from its checkpoint (B106).

**Optional — incremental EPUB delivery.** The CLI builds every book's EPUB
at the run's end (the drain), so a multi-day band shows no EPUBs until it
finishes (see the Troubleshooting list below). For incremental delivery you
can run a small companion loop alongside the run: it polls the progress
file and, for each book whose status is `converted` (OCR complete, Markdown
final) but whose EPUB is missing, builds that one EPUB with the EPUB module
(`python -m pdfs_to_epub.epub`), then repeats on an interval. It reads the
run's `preserve_folders` setting so its paths match the drain's exactly,
and the drain skips any EPUB that already exists — so nothing is built
twice and the run's own bookkeeping is untouched. EPUBs then appear
progressively during the run instead of batching at its end. The CLI also
does this natively: `--epub-inline` (roadmap 150) hands each book's final
Markdown to a bounded EPUB build the moment it is final — the same overlap
shape, first-class and exactly-once (mechanism:
[../dev/design.md](../dev/design.md) §CLI-specific design — "Opt-in inline
handoff"). The flag applies at launch — adopting it means relaunching the
CLI with `--epub-inline` — so the companion loop is how progressive
delivery is added to a run already in flight. Launch it detached like the
run (`nohup bash ~/epub-prebuild-loop.sh <python-path> <source-dir>
<output-dir> &`) and it exits when the run's CLI is gone. It builds every
converted book; gate it on the per-book `quality.json` if you want only
high-quality deliverables.

**Monitoring — the reliable way.** Do not judge job health by a single glance
at the log; it can sit quiet for minutes on a huge book. Check instead:

1. **Processes** — the CLI and the OCR worker are alive (`pgrep`). On a split
   backend (a client process plus a separate inference server, e.g. MLX), the
   client can sit near-idle while it waits on the server — sample the server's
   CPU as the processing evidence, not the client's.
2. **Progress file** — `<output>/.progress.json` parses. Pending counts grow
   as the run enqueues; fresh-conversion done marks land at drain only, so a
   flat done count mid-run is expected, not a stall — books that finish OCR
   carry a live `converted` status mid-run (roadmap 124) and the heartbeat
   counts them (roadmap 125); watch those, not the done count, for mid-run
   progress.
3. **Log tail** — no new tracebacks or repeated errors. Long runs emit a
   `[HEARTBEAT]` line every 10 minutes (converted / in flight / queued /
   EPUBs built / failures / ETA); identical counters across consecutive beats
   are the stall signal — silence on a huge book is not (the worker may be
   mid-book; check item 1).
4. **Disk** — free space above your threshold (outputs grow; source is
   untouched). Below the floor, stop that host's CLI (kill -INT → bounded
   drain → kill -TERM if it hangs) and do not relaunch — hold until the
   user restarts it; a halted host is not a violation on later ticks.

An overnight monitor checks these every ~30 minutes and fixes what it finds
(see §10 for the prompt).

**Watch rules — violations vs noise.** Health is judged from processes + the
progress file + logs, never from log silence:

- **Huge-book rule:** restart only when the worker is dead or frozen at ~0%
  CPU **and** the inference server has been idle for more than 45 minutes.
  Judge by worker/GPU CPU and the queue trend — never by a quiet log (a huge
  book is legitimately silent mid-book; CLI runs emit a `[HEARTBEAT] in
  flight: <book> — N/M pages OCR'd` line at each OCR chunk boundary —
  roadmap 100 — so a chunked book shows log progress, but a single-dispatch
  book or the gap between boundaries is still quiet). On very large books
  the N/M counter itself can park at the same value across watchdog ticks
  while the worker is healthy — the counter advances at chunk/results
  boundaries (observed 2027-01-01: a 954-page book sat at 575/954 across
  two ticks while the GPU box's inference server ran at 89–108% CPU and
  the GPU at 100%) — so a parked heartbeat is never by itself a violation;
  sample the server's CPU before judging. The CLI's liveness
  telemetry (roadmap 132) also records the worker-side signal per run:
  `<output>/.liveness.jsonl` — a `frozen:true` record is this rule's trigger
  (design.md — "Liveness / throughput telemetry"); the server-idle side is
  still judged by sampling per this rule.
- **No-double-restart:** if the running command line already carries the
  restart marker (e.g. an `--order` flag added at the last restart), a
  restart already happened — verify health only.
- **Server-health deferrals are violations:** `[DEFERRED]` log lines and the
  `deferred=` progress count mean the inference server was unhealthy at
  dispatch — restart it per the huge-book rule (the CLI guard probes the
  server but never kills it).
  Cold-start calibration (case-study fleet, measured 2027-01-02): the
  inference-server model-load window after a cold start ran **~2–5 minutes**
  on the docker host — deferrals inside that window are the B113 load-window
  race the in-book health monitor now tolerates (sentinel-age check against
  `LOAD_WINDOW_SECONDS`); keeping the server warm avoids the window entirely.
- **Expected noise (never a violation):** quality/agreement advisories,
  occasional `tesseract exit 1 on page N` (sustained 100% is a regression),
  zero EPUBs mid-run, low done counts mid-run (done marks land at drain),
  a sleeping spare reporting UNREACHABLE.

**The tick procedure.** Each watch tick (30-minute cycle, no daemon):

1. **Probe** — one aggregated read-only status per host: CLI liveness + CPU,
   checkout head vs origin/main, the newest heartbeat + last per-book
   activity, progress counts, EPUB count.
2. **Evaluate** — every host against the rules above. A violation = the CLI
   dead, the worker dead or frozen ~0% AND the server idle >45 min, a stuck
   file >45 min without progress, or a deferral line. Drift findings are the
   freshness sync's concern, not violations.
3. **Act — bounded, at most one restart per tick** — `kill -INT` the CLI,
   wait a bounded drain for the in-flight book (the CLI's own drain grace
   is 5 min; keep the host-side bound at ≤12 min — the book's own
   wall-time cap is the hard bound), `kill -TERM` if still running (a rare
   backstop since B106 — INT now drains on every host), relaunch via the
   host's launcher. A further violation waits for the next tick.
4. **Record + escalate** — append every violation + action to a durable
   handoff log. On recurrence of the same host + violation, do NOT restart
   again — escalate to the user and hold automatic restarts until cleared.

**Holding a fix pending live validation.** When a host runs a mitigated
configuration while a fix for the defect it addresses lands, keep the
mitigation until a stated release condition is met — record the mitigation,
the host's pid, the observed crash-free window, and the release condition
in the handoff log. A fleet validation ran this shape on 2027-01-02: a host
held inline-off (pid recorded, crash-free window watched) until the hold
condition was met, then released.

Re-probe before acting: any recorded fleet table is a snapshot, not the
current state — pids and checkout heads drift between sessions. Re-probe
each host (process probe + checkout head) before acting on it.

**Code freshness across the fleet.** The production machine runs from a git
checkout, so while code is being updated the fleet drifts unless you sync it —
a host on old code can miss the very fix its run depends on (the production box
once sat 14 commits behind main, missing a strict-epub repair, so its EPUB
builds would have failed). The fleet-sync script (`~/fleet/scripts/fleet-sync.sh`
— outside the repo; hostnames and per-host paths are setup-specific) checks
every host against
`origin/main` and reports drift — commits behind, and whether the gap touches
code or is docs-only; `--pull` updates each host. Pulling mid-run is safe: the
running process keeps its loaded code, and EPUB builds pick up new code when
they spawn — OCR-path changes need a restart to take effect, which the script
reports. It also reports any running pdfs-to-epub CLI (pid + start time) and
recommends a restart when a running CLI on a drifted box faces a code gap —
report-only; it never restarts anything.

**Aggregated fleet status.** The fleet-status script
(`~/fleet/scripts/fleet-status.sh` — the same external tooling) runs the overnight
monitor's per-host re-probe as one script: CLI liveness (+ lifetime CPU),
checkout head vs origin/main, the latest [HEARTBEAT] progress line and the
newest per-book activity, progress/failure counts, and the EPUB count ready
for copy-back — read-only, never pulls or restarts (fleet-sync.sh owns
updates, verify-fleet.sh owns verification). The EPUB count is reported
twice — a total and a non-empty count (`EPUBS_NONEMPTY`): an empty EPUB is a
failed build, not a conversion, so the non-empty count is the deliverable
signal a watchdog judges by (a host with EPUBs > 0 but non-empty = 0 means
every build failed, not that work is flowing). The output is
machine-parseable (KEY=VALUE blocks + a summary line per host) so a watchdog
can consume it directly; a sleeping spare reports UNREACHABLE and is not an
alarm by itself — the watchdog (roadmap 94) decides escalation.

**Delegate (launch):**

> "Convert the library at `<library>` to `<output>` with accuracy-first
> settings, in a detached session with a log and resume. Confirm it started
> and report the first book's result."

**Delegate (monitor):**

> "Watch the conversion job every 30 minutes overnight: check processes,
> progress counts, log errors, and disk space. Fix anything broken with full
> authority — relaunch dead jobs, pull fixes, restart — but do not touch my
> own terminal session. Report at each wake."

**Checkpoint:** after one hour, converted count has increased, the log has no
tracebacks, and disk is stable.

---

## 8. Phase 6 — quality, not just conversion

Conversion finishing is not the goal; **books that read like the originals**
are. The acceptance bar is per-book readability, judged by a human on a
sample. The project's quality chain, in plain language (internals:
[../dev/design.md](../dev/design.md)):

1. **Text-layer gate** — a born-digital PDF's embedded text is scored before
   it is trusted: garbled characters and lexical implausibility demote a page
   to OCR. Good layers are kept (fast path); bad ones are re-read.
2. **Provenance check** — text that is an *invisible OCR overlay* (scans
   pre-OCR'd by someone else) is treated as untrusted until proven good.
3. **Agreement cross-check** — sample pages, re-OCR them, and compare word
   agreement against the existing layer. High agreement (≥ ~95%) → trust the
   layer; low (< ~90%) → re-OCR. Provenance is not destiny: an invisible
   layer can be *good*, and the agreement gate — not the label — decides.
4. **Book-level score** — the finished book is scored Impresso-style: the
   proportion of distinct word forms found in a reference vocabulary. Below
   the threshold → flag in `quality.json` and join a reprocessing queue.
   Non-English books score low against an English reference and flag — an
   accepted, advisory caveat.
5. **Light editing** — flagged books get fidelity restoration: recover the
   author's words from OCR damage (no grammar fixes, no rephrasing — the
   author's content is sacred). A local language model (on the production box — §10) does the bulk on
   flagged books; a human reviews the uncertain decisions in batches and
   audits the automation.

**Archaic English (the rare case):** books 200+ years old — 40 measured of
~5,795 dated OPFs, 19 of them 300+ years — use forms no longer in use; the
modern-vocabulary gates under-score them (expected, advisory). Modernising
them is a distinct editorial mode — a full editor conversion to modern
English, a per-book human decision — recorded in [../agents/editor.md](../agents/editor.md).

**The hard tail:** old books (100+ years) — dense old-style typography, faded
ink — stress every layer. The real library held 985 pre-1926 books; they were
deliberately included in the calibration set. Budget extra time for them.

**Checkpoint:** sample ~20 random completed books, read a page or two of
each, and check the `quality.json` flags. Books that fail the readability
bar go back through the queue.

---

## 9. Phase 7 — recovery

Power-cuts, dead machines, stale mounts: the full runbook is
[power-cut.md](power-cut.md), and the automated sweep is
`resume-fleet.sh` (`~/fleet/scripts/` — check-before-act: healthy machines are reported,
dead conversion sessions are relaunched, resume skips finished files).

The three cautions that matter most:

1. **Mount check before relaunch** — a stale or missing volume is the one
   failure resume logic cannot protect against.
2. **Compare resume counts** — the post-cut "Already converted: N" must be at
   least the pre-cut N.
3. **Spot-check one book after recovery** — the in-flight book at cut time is
   the most likely to carry a partial artifact.

---

## 10. Delegating effectively — prompts, authority, verification

The second track throughout this guide. Three things make delegation work:

**Grant standing authority explicitly.** Vague requests get vague results.
What the real project granted its assistant:

- *Fix authority*: "monitor every 30 minutes with full authority to fix —
  relaunch, pull, restart, commit fixes with tests green."
- *Scope boundaries*: "do not touch my own terminal session"; "never modify
  the source library".
- *Push discipline*: "commit on a branch, tests green + docs in the same
  commit, squash-merge, push, and watch CI green — never leave main red."

**Verify, don't assume.** The assistant's claims are inputs, not proof:

- "CI is green" → check the run yourself (`gh run view`). A masked exit code
  once hid five consecutive red runs; the fix was to capture the real exit
  status. Trust, but verify the verification.
- "The job is healthy" → check processes, the progress file, and disk
  yourself, at least until you trust the pattern.
- "Recovery complete" → compare resume counts and spot-check one book.
- **A fleet finding is a hypothesis, not a decision.** Findings routed from a
  running session carry the reporter's mechanism guess and often a proposed
  fix — re-verify against the code before deciding (B118 lesson — the
  reporter located the right function but the mechanism was wrong: the entry
  was dropped on read, not skipped at write; verification turned a proposed
  shape-contract widening into a docs-only fix). The routing channel itself
  works: B117 and B118 were both found by production fleet runs and landed
  from the handoff log.

**The human's irreplaceable jobs:** the readability judgment (sample books
and read them), the trust decisions on quality flags, and the final accept.
Everything else — installs, benchmarks, splits, launches, monitoring,
recovery, gated reprocessing — delegates well.

**Where the language model runs — local inference.** Two language models
take part, on different machines, for different jobs:

- **The orchestration assistant** (the one you delegate to) runs on the dev
  box. Running it locally keeps your library, commands, and editorial
  decisions on the home network — nothing about the collection leaves it —
  and costs nothing per token. The assistant used here was a ~3B-active
  mixture-of-experts model (35B total parameters) at aggressive quantization
  on a 24 GB AMD GPU with speculative decoding: measured ~350 tokens/sec
  decode and ~0.5 s to the first token. You do not need that hardware — a
  cloud assistant works too — but local inference is the privacy-preserving,
  zero-API-cost choice, and a mid-range GPU runs a small active-parameter
  model at usable speed.
- **The light-editing model** (§8 step 5) runs on the production box's MLX
  stack (Apple Silicon); it does the bulk fidelity restoration on flagged
  books while a human reviews the uncertain decisions. It is a smaller job
  than orchestration and rides the machine already running the conversion.

Two caveats. The assistant's speed is not just token generation — reasoning
effort, a large context, and tool calls add latency, so judge it by how
quickly it finishes real tasks, not raw tokens/sec. And "local" is a
spectrum worth choosing deliberately: the conversion itself needs no cloud
service, so keeping the assistant local means the whole pipeline — OCR,
quality gates, editing, orchestration — stays inside your home.

---

## 11. Lessons learned (each one real)

- **Fixed timeouts kill big books.** A 1-hour OCR cap failed a 682-page dense
  scan; the timeout now scales with page count. Scale every budget with the
  workload, not the average.
- **Bad scans emit invalid bytes.** OCR stdout carried invalid UTF-8 on real
  books; decode with replacement, never raise, or the page is lost.
- **Extrapolate by pages, not files.** A heavy-biased early sample over-
  projected the ETA by ~2×; page counts are the honest unit.
- **Provenance is not destiny.** An invisible text layer can be excellent;
  measure agreement before demoting or trusting.
- **Old books are the stress test.** Include 100+-year-old scans in any
  calibration set — dense typography and faded ink cross the trust boundary.
- **Screens lie.** Job health comes from processes + progress files + output
  activity, not from watching a terminal scroll.
- **Check the mount before relaunching** after any power event.
- **Use SSH aliases, never IPs**, in anything committed (the repo is public).
- **Verify CI claims.** Exit codes get masked by pipes; capture them honestly.
- **Machine settings beat CLI defaults.** A flat output layout once traced to a
  machine's own settings file (`preserve_folders: false`), not a code default —
  the fleet now runs `preserve_folders: true` (foldered output), so read the
  machine's config before debugging the code.
- **The change ratio cannot see a tag.** An LM repair pass dropped two
  `<i>` tags, the YAML front matter, and reflowed an HTML table — invisible
  to the token change ratio, fatal at EPUB build time. Protect structure
  deterministically (correct around protected regions, never inside), count
  tags explicitly, and validate on a real book before trusting the pass.
- **A silent log is the weakest monitoring surface.** A multi-day batch pass
  that speaks only at book boundaries is unwatchable; per-unit progress
  (n/m, elapsed, rate, ETA) is what an overnight watch can read — the CLI's
  `[HEARTBEAT]` line (every 10 minutes on long runs — converted, in flight,
  queued, EPUBs built, failures, ETA) is that surface; judge a stall by
  repeated identical counters across consecutive beats, not by the absence
  of CONVERT lines.
- **Share the GPU, not the memory.** On a 16 GB machine one small correction
  model coexists with the OCR server; a second copy OOMs. Concurrency
  budgets are memory budgets.
- **Validate on a copy.** A long batch pass was calibrated against a copy of
  the live tree, never the live tree itself — no write contention, and the
  validation run's verdict is the pre-trust gate.

---

## Troubleshooting — a short gotcha list

A brief list of things you will encounter, what they usually mean, and the
one action to take. Read it once before you launch; it will save you from
panicking over symptoms that are normal.

- **The job looks idle or stuck.** Dense old scans are genuinely slow — they
  can run many times slower per page than clean ones. Before intervening,
  check the processes and the progress file (§7); if they are moving, it is
  working, not hung.
- **Zero EPUBs mid-run, but files keep appearing.** Expected — the run works
  in two phases: OCR dispatches go first, and the EPUB jobs launch after all
  OCR dispatches complete (the drain phase); already-Markdown-only books take
  the inline EPUB-rebuild path when the loop reaches them. Judge by the
  processes and the progress file, not the EPUB count. Planning consequence:
  a multi-day band delivers its EPUBs in one batch at its end. For
  incremental delivery you have two options — run smaller bands (each
  band's EPUBs land at that band's end), or run the EPUB prebuild companion
  loop alongside the run so EPUBs appear progressively as OCR completes (§7;
  with it, the EPUB count is no longer zero mid-run). The Markdown is the
  durable intermediate: an interrupted band rebuilds its EPUBs on resume via
  the same inline path. Mechanism: [design.md](../dev/design.md)
  §CLI-specific design — "Two-phase execution".
- **A book shows as failed.** Not fatal: resume skips finished files and
  redoes the failed one on the next run (§9). The worst loss is one in-flight
  book.
- **A quality flag appeared on a book.** Usually expected, not a failure —
  non-English and very old (archaic) books score low against a modern English
  reference (§8). Read the flag, then judge the book yourself; the gate is
  advisory.
- **Disk space is dropping.** Normal — outputs grow while the source stays
  untouched (§2). Watch free space and raise your threshold if the library is
  large.
- **After a power cut the count looks wrong.** Compare the resume count to the
  pre-cut count — it must be at least as high (§9). If it dropped, the resume
  state was lost; spot-check one book before walking away.
- **My terminal session dropped.** The job runs detached (`nohup`, §7) and
  outlives your session — there is no terminal to reattach to; just check the
  processes or tail the log — the work is not lost.
- **Two machines produced the same book.** The split overlapped. Make the
  subsets disjoint (§6) and exclude each machine's folders from the other's
  job.
- **An old or dense book is taking a long time.** Expected — it is the hard
  tail (§8, §12). Budget for the tail, not the mean; do not assume it is hung.
- **The LM correction pass seems to run forever.** Expected — it repairs
  flagged books chunk-by-chunk (~36 s/chunk under GPU contention on a 16 GB
  macmini, measured 2026-12-29; surya.md §7). Its log carries per-chunk
  progress (chunk n/m, elapsed, rate, ETA); a slow line with a live process
  is contention, not a hang.

The general rule behind all of these: judge job health by processes, the
progress file, and disk — not by a single glance at the log (§7, §11).

---

## 12. Realistic expectations

| Machine class | Measured rate (real project) | Notes |
|---------------|------------------------------|-------|
| Quiet Mac (MLX) | 0.87 s/page | ~6.7 days / ~2.1 kWh for 660k pages; quiet, low power |
| NVIDIA GPU (CUDA) | 0.117–2.94 s/page | 25× spread by content; faster on simple scans |
| Laptop (llama.cpp) | ~42 s/file | Too slow to convert with; fine for QA |

- **ETA math:** pages × measured rate. 660,000 × 0.87 s ≈ 6.6 days. Add a
  bounded tail for the quality chain (gated reprocessing + light editing).
- **Energy:** the whole library on the production box cost ~2.1 kWh —
  comparable wall time to the GPU box at ~3% of the energy.
- **The hard tail:** dense old scans run 3–25× slower per page than clean
  ones. Budget for the tail, not the mean.
- **Your numbers will differ** — that is the point of §5: measure on your own
  hardware with your own samples, then decide. The method transfers even when
  the numbers don't.

---

## 13. Decisions and their reasons

The project's major decisions, and why — so you can re-derive them on your
own hardware instead of copying them blindly. The machine-role decisions are
expanded in §1; the measured evidence is in
[benchmarking.md](benchmarking.md).

| Decision | Why |
|----------|-----|
| **Accuracy outranks speed** | The acceptance bar is per-book readability — output that reads like the original. Every other trade-off follows: quality gates, gated re-OCR, light editing, and choosing machines for stability over peak speed |
| **The source library is never modified** | The originals are irreplaceable; outputs go to a separate directory and resume state lives beside them, so any mistake is recoverable by re-running |
| **Tasks farmed out by measured task class (§1)** | Rate × stability × noise × energy per machine, measured on real books in a bake-off — not peak speed, not assumption. Production run → the quiet, low-energy box; OCR-heavy bursts → the GPU box; review → the slow laptop; coordination → its own machine |
| **Multi-machine splits use disjoint author folders** | The simplest overlap-free partition — Calibre libraries already sort by author folder, so symlinked author subsets guarantee no book is converted twice; `--files-from` (landed, item 54) covers arbitrary page-balanced partitions |
| **Job health from processes + progress files, not screens** | Screens lag and scroll; process CPU, progress counts, log tails, and free disk are objective, automatable, and survive a dropped session |
| **Resume state beside outputs, written atomically** | Power-cuts are expected, not exceptional: atomic writes (tmp + rename under a lock) make the worst loss one in-flight book, and resume skips finished files |
| **Timeouts scale with page count** | A fixed 1-hour OCR cap failed a 682-page dense scan; budgets must scale with the workload, not the average |
| **Archive.org source links are reference, not ground truth** | 21% of books carried them; the link can point at a different edition or a worse scan — the source PDF plus the readability standard remain the bar |
| **Non-English books flag against an English vocabulary** | Accepted advisory caveat: the reference vocabulary is English, so non-English books score low and flag — expected, not a failure |
| **Light editing restores fidelity only** | The author's content is sacred: recover the author's words from OCR damage; no grammar fixes, no rephrasing, no style changes |

---

## 14. External software tools

Everything the project leans on that is *not* part of it — what each tool
does and where to find it. Runtime dependencies installed into the [conda](https://docs.conda.io)
env are marked **(dep)**; the rest are system packages, optional gates, or
workflow tools.

| Tool | What it does here | Homepage |
|------|-------------------|----------|
| **Calibre** | The source library in this case study — an e-book manager; its `metadata.opf` supplies titles/authors when present | [calibre-ebook.com](https://calibre-ebook.com) |
| **[pypdfium2](https://pypdfium2.readthedocs.io)** (dep) | Renders PDF pages and reads embedded text layers — the born-digital probe and the quality-gate input | [pypdfium2.readthedocs.io](https://pypdfium2.readthedocs.io) |
| **[PyYAML](https://pyyaml.org)** (dep) | Reads and writes `settings.yml` | [pyyaml.org](https://pyyaml.org) |
| **[PySide6](https://www.riverbankcomputing.com/software/pyside/)** (dep) | Qt for Python — the desktop GUI toolkit | [riverbankcomputing.com/software/pyside](https://www.riverbankcomputing.com/software/pyside/) |
| **[Surya](https://github.com/datalab-to/surya) / `surya-ocr`** (dep) | The default OCR engine: a 689M-parameter document vision-language model (OCR, layout, reading order, 90+ languages); a lightweight client that talks to an inference server | [github.com/datalab-to/surya](https://github.com/datalab-to/surya) · [docs.datalab.to](https://docs.datalab.to/) |
| **llama.cpp** | The `llama-server` inference backend that runs the Surya model (CUDA/ROCm/Metal builds) | [github.com/ggml-org/llama.cpp](https://github.com/ggml-org/llama.cpp) |
| **MLX / mlx-lm** | Apple's array framework for Apple Silicon; the opt-in MLX backend runs the Surya model on the Apple GPU | [github.com/ml-explore/mlx](https://github.com/ml-explore/mlx) · [mlx-lm](https://github.com/ml-explore/mlx-lm) |
| **Tesseract OCR** | The second OCR engine — the consensus/agreement gate re-reads sample pages with it | [github.com/tesseract-ocr/tesseract](https://github.com/tesseract-ocr/tesseract) |
| **Pandoc** | Markdown → [EPUB3](https://www.w3.org/publishing/epub3/) conversion (the output stage) | [pandoc.org](https://pandoc.org) |
| **epubcheck** | Optional EPUB validation gate | [github.com/w3c/epubcheck](https://github.com/w3c/epubcheck) |
| **[miniconda](https://docs.conda.io/en/latest/miniconda.html)** | Python environment manager — `setup.sh` creates the `pdfs-to-epub` conda env | [docs.conda.io/miniconda](https://docs.conda.io/en/latest/miniconda.html) |
| **[OCRmyPDF](https://ocrmypdf.readthedocs.io)** | Not required at runtime — used in the layer calibration pilot (scan → PDF with an invisible text layer); the typical source of pre-OCR'd layers | [ocrmypdf.readthedocs.io](https://ocrmypdf.readthedocs.io) |
| **[GNU screen](https://www.gnu.org/software/screen/)** | Optional — detached conversion sessions that outlive your SSH session; `nohup` achieves the same detachment with no terminal (§7) | [gnu.org/software/screen](https://www.gnu.org/software/screen/) |
| **[GitHub CLI](https://cli.github.com) (`gh`)** | CI checks and fleet operations in the workflow — not part of conversion | [cli.github.com](https://cli.github.com) |

Notes:

- **Licenses:** check each project's LICENSE. One caveat worth knowing:
  Surya's code is Apache-2.0 but its model weights carry a modified
  OpenRAIL-M license (free for research, personal use, and startups under
  $5M).
- The quality scoring follows the OCRQA/Impresso approach — a published
  method, not installed software.
- This table is a reference snapshot; the canonical dependency list is the
  runtime-dependency note in README.md §Installation and `environment.lock`.

---

## Glossary — plain language

Terms used in this guide, in plain language (no programming background
needed):

- **EPUB / EPUB3** — the e-book file format (the output of the conversion).
  EPUB3 is the current standard; it reflows to fit the reader's device and
  screen size.
- **OCR** — optical character recognition: reading text off a scanned image.
  "Re-OCR" means running it again, usually because the first pass was poor.
- **Born-digital PDF** — a PDF created digitally rather than scanned; it
  usually already contains selectable text.
- **Text layer** — the hidden, selectable text inside a PDF. A *good* text
  layer means the PDF already has clean text; an *invisible OCR overlay* is
  text a previous tool added on top of a scan (sometimes good, sometimes not
  — hence the checks in §8).
- **CLI** — command-line interface: you type commands instead of clicking
  buttons.
- **conda / miniconda / environment** — tools that install and isolate Python
  software. The project creates its own `pdfs-to-epub` environment so it does
  not clash with other software on the machine.
- **Backend** — the engine that does the OCR. MLX (Apple Silicon), CUDA
  (NVIDIA GPU), and llama.cpp (CPU/other GPUs) are different backends; the
  project picks one per machine (§5).
- **VRAM** — a GPU's own memory. More VRAM lets the OCR run faster and on more
  pages at once.
- **MoE / active parameters / quantization** — ways of describing a language
  model. "Mixture of experts" (MoE) activates only part of the model per
  token; "active parameters" is that part. "Quantization" compresses the model
  (e.g. to ~3-bit) so it runs on smaller hardware, at a small accuracy cost.
- **CI** — continuous integration: the server that automatically tests every
  change before it is accepted ([GitHub](https://github.com) Actions here).
- **Docker / container** — a sealed box that holds a program plus everything
  it needs to run, so it behaves the same on any machine with no installation.
  This project ships an optional container for the CLI (README §Docker) —
  not human-tested yet; the conda environment is the reference path.
- **Symlink** — a shortcut file pointing at another folder; used to split the
  library without copying it (§6).
- **mDNS** — a way for machines to find each other by name on a local network,
  so no IP addresses need to be written down (§4).
- **`metadata.opf`** — the metadata file inside a Calibre book folder (title,
  author); the project reads it to label the output (§2).
- **ETA / kWh** — estimated time to finish / energy used (kilowatt-hours, a
  unit of electricity cost) (§12).
- **Accuracy-first** — the project's governing rule: prefer a slower, more
  accurate result over a fast, lossy one. "Reads like the original" is the bar.

---

## Related reading

- [power-cut.md](power-cut.md) — the recovery runbook (this guide's §9 in full).
- [benchmarking.md](benchmarking.md) — the measured numbers behind §12.
- [../dev/design.md](../dev/design.md) — pipeline internals: the fast path, quality chain.
- [user-guide.md](user-guide.md) — day-to-day CLI/GUI usage.
- [../agents/editor.md](../agents/editor.md) — the book-editor role: readability QA on output.
- [../dev/security.md](../dev/security.md) — secrets, trust boundaries, public-repo hygiene.