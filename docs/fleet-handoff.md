# Fleet handoff — model switch + ryzen as the third conversion machine

**Current driver: AMD-ENGINE-35B (Qwen4-35B-A3B SC117, rx7900 GPU)** — the
model running the session. Update this line whenever the session's model
changes (§1). Read this file at the start of any fleet-watch or model-switch
session; append to §4 on every material change.

Why this file exists: the session model switched from the AMD engine
(Qwen4-35B-A3B, GPU) to the Lemonade CPU model (Qwen3.8-4B) on 2026-12-30 so
the RX 7900 XTX VRAM (~22.3 GB held by the engine) is freed. The incoming
model inherits the session context, but this file is the durable handoff:
fleet state, the three-way split plan, and both switch directions.

## 1. Model switch procedures (ryzen host)

The session model is per-session; switching does not rewrite the config
(default already points at the Lemonade model). Two switches exist:

### To the Lemonade CPU model (Qwen3.8-4B-Uncensored) — the light model
- Server: lemond manager at `http://127.0.0.1:13305/v1` → CPU llama-server on
  `:8001` (system RAM, ~14.6 GB). Provider `lemonade-ryzen`, model
  `qwen3.8-4b` in `~/.config/opencode/opencode.json` — capabilities verified
  2026-12-30 (tool calls ✓, `reasoning_content` streaming ✓, ctx 262144 ✓).
- Switch: TUI `/models` → pick it, or
  `opencode api post /api/session/<sessionID>/model --data '{"model":{"id":"qwen3.8-4b","providerID":"lemonade-ryzen"}}'`.
- The first turn after switching is slow (full-history CPU prefill, one-time);
  later turns are fast (llama-server reuses the slot KV prefix).
- Verify afterwards with any tool-call round-trip.

### To the AMD engine model (Qwen4-35B-A3B SC117) — the strong model
- If the engine is stopped, relaunch it detached:
  `cd ~/src/rx7900xtx-local-llm && nohup python3 scripts/launch.py qwen4-sc117-amd --profile 262k </dev/null >/dev/null 2>&1 & disown`
  and wait until `127.0.0.1:8081` answers (launch.py foreground mode does the
  same with a console echo; Ctrl+C semantics differ — prefer the detached form).
- Switch: `/models` → `local-262k/local-262k` (or the legacy alias
  `rx7900/qwen4-sc117-amd`), or the API form above with those ids.
- To stop the engine again (frees the VRAM):
  `cd ~/src/rx7900xtx-local-llm && python3 scripts/launch.py --stop` — SIGINT
  drain (in-flight requests finish), then exit; it reports freed VRAM. Never
  SIGKILL mid-request.
- VRAM fact: the engine holds ~22.3 GB of the RX 7900 XTX's 25.7 GB (model +
  262k-context KV q8 + vision reserve). Stop it whenever the GPU is needed for
  conversion or other work.

Capability note: the 4B is verified for tool calling but is a large step down
from the 35B MoE for multi-step agentic work (fleet fixes, git workflows). If
a watch cycle or fix starts failing on tool-call quality, switch back (§1.2) —
the cost is re-launching the engine, nothing else.

Secondary CPU endpoints (on demand; both stopped 2026-12-30, RAM freed):
- `:8082` CPU-35B — provider `llama-cpu/qwen4-sc117-cpu`, relaunch with
  `~/src/rx7900xtx-local-llm/launch-cpu.sh`.
- `:8083` RANA 9B+MTP — provider `llama-cpu-9b/qwen3.5-9b-cpu`, relaunch with
  `~/src/rx7900xtx-local-llm/launch-cpu-9b.sh`.
Verdict (2026-12-30): RANA 9B (~15 t/s live) is fine for light periodic watch
cycles but too slow for multi-host orchestration turns (15–20 min each); keep
orchestration on the 35B. Wedge health rule for these llama-server slots: a
wedged slot spins CPU with zero token progress and no client connections —
check `/metrics` `tokens_predicted_total` deltas over ~10 s instead of process
liveness; wedged → kill and relaunch (the 8082 slot was wedged and killed
2026-12-30).

## 2. Fleet state (snapshot 2026-12-31 ~13:20 UTC — update on material change)

| Machine | Role | CLI / backend | Source → output | Launcher / log |
|---|---|---|---|---|
| macmini | production Calibre, 5,417 PDFs / 5,753 books (post-dedup, §2 note) | pid 76346 (restarted ~12:51 UTC — second wave: item 91 `--max-size` code at `4d99db3`; INT → 8-min drain timeout → TERM → relaunch; in-flight book abandoned at the timeout — one-book loss, acceptable), MLX | `/Volumes/m1ssd/Calibre Library` → `/Volumes/m1ssd/calibre-epubs` | `~/run-calibre.sh` / `~/calibre-conversion.log`; `--order size`; server 83277 untouched (port 57814); 2603/5417 already converted at the restart enumeration — done count churn-prone (dedup noise reaching done-marked duplicate families, §4 2026-12-31 ~02:55); judge health by server CPU + queued trend, not the done count |
| k12 | share band, 183 books | relaunch 2026-12-31 ~13:18 UTC — pid 3082461 (second-wave takeover: the 11:27 waiter's 90-min bound expired ~13:00 without relaunching — 2942558 still draining at ~90 min; 2nd INT → 12-min drain timeout → TERM ~13:17, in-flight book abandoned at the timeout — one-book loss, acceptable; relaunch via the launcher — `--order pages` + item 91 `--max-size` code at `4d99db3` in the cmdline); surya via llamacpp engine on RTX 5060 Ti (server untouched) | `/mnt/net/Calibre-Library` (fuse.rclone of macmini's rclone-serve share) → `~/k12-share` | `~/run-k12-share.sh` / `~/k12-share.log` + `~/k12-share-launch.log`; `--files-from ~/k12-share-files.txt`; 58/183 already converted via the md rule at the 11:27 wave relaunch — the ~13:18 relaunch re-enumerates from resume state |
| m1pro | Samisdat wave, 83 books | pid 92612 (restarted ~12:38 UTC — second wave: item 91 `--max-size` code at `4d99db3`; worker wedged on a stale server connection → worker restart only, server 3014 untouched per the no-blind-kill rule — port 51326), mlx backend; resume verified 25/83 already converted; server 3014 active (OCR on the in-flight book) | rclone mount `~/mnt/macmini` → `/Users/vijay/samisdat-ocr-out` | `~/run-samisdat-ocr.sh` / `~/samisdat-ocr.log` — the B99-family dense-book timeouts (Mr Jacobs, Catterall Vols 1–5) are behind it; the running CLI carries `4d99db3` (item 91) |
| m1 | idle spare — flaky network sleep/wake (asleep at the second wave ~12:30 UTC — checkout pull deferred, fleet-sync covers it on wake; last known head `ead5b43`) | — | — | provisioned 2026-12-30: ollama auto-start (`dev.olama.serve`, keep-alive 1m, max 1 loaded), RANA imported (ctx 16384, 100% GPU), opencode 2.7.0 + fleet config + conversation DB; repo on main |
| ryzen (this machine) | LLM host + **new third conversion machine** (§3) | no conversion CLI yet; `pdfs-to-epub` conda env ready (surya-ocr 0.24.1 + pypdfium2, no torch — the llama.cpp engine path needs none), `llama-server` at `/usr/sbin/llama-server`, surya HF cache present, rclone `macmini` sftp remote, /home 487 GB free | — | launcher to be created (§3) |

**Re-probe before acting (2026-12-31 lesson):** the table is a snapshot of
the last material change, not of the current state — pids and checkout heads
drift between sessions. At the start of every fleet session, re-probe each
host (`pgrep -fl pdfs_to_epub.cli` for the pid; `git -C <checkout> log
--oneline -1` for the head) before acting on it. Tonight the m1pro row was
stale (recorded pid 23602, "CLI predates B99"; live: pid 79981, checkout at
`ead5b43` — verify the running CLI's currency after a pid change) and m1 was
unreachable (sleep/wake — documented behaviour).

k12 **migrated to current code at the book boundary** (2026-12-30 ~21:25 UTC,
watch tick — user decision executed): the in-flight book changed from "The laws
of England - 29 - Volume XXIX" (1039pp — OCR finished, md landed) to
"Principles of Psychology (5500)", so the recorded recipe ran: checkout pulled
1c5772d → 70177b4 from origin/main (9 commits — picks up B82/B83/item-69 plus
the roadmap 71/72 `--fix-markdown`/`--fix-epub` repair modes), `kill -INT` on
pid 1626932 (exited promptly; pre-B83 code lost the in-flight Principles of
Psychology — bounded one-time loss per the decision, resume redoes it), screen
1626901.k12share quit, relaunched under nohup as **pid 2009840**. Resume
verified: 183 PDFs enumerated, 15 already converted via the md-existence rule
(Vol XXIX EPUB-rebuilds from its landed md — no re-OCR). The k12-bakeoff screen
(33921) and the user's attached screen (3743.pts-0.k12) were left alone. Do not
touch macmini screen 2517.ttys001.macmini (user's); do not kill the surya
server on port 57814. Follow-up applied (2026-12-31 wave — user decision at
the boundary prompt): k12's launcher switched to `--order pages` (item 70);
the relaunch lands after the B83 drain of the in-flight book — k12's
no-double-restart marker is now `--order pages` in the running cmdline.

macmini disk (2026-12-30): the startup disk hit 100% from task-generated
corpora and was rescued to ~61%. `~/k12-share` is now a symlink →
`/Volumes/m2ssd/k12-share` (73G fleet corpus); same user pattern as the
`~/.ollama`, `~/samisdat` and `~/Calibre Library` symlinks — existing paths
keep working through it.

Library dedup (2026-12-30, user policy + execution): 46 duplicate books
removed from the macmini Calibre library — records and folders via
`calibredb remove` (GUI closed for the operation; it routes folders to
`.caltrash`, emptied on user direction — empty the trash to free disk).
Policy (user decision, 2026-12-30): (1) byte-identical → keep the oldest-
dated copy (any if dates tie); (2) high-probability duplicate (same title +
same page count + <1% size spread — re-imports) → keep the least compressed
(largest; size ties fall back to oldest); (3) different editions (page counts
differ or spread ≥1%) → leave alone for judgment — 83 such sets listed in
macmini `/tmp/dup-final.txt`. Scan facts: zero byte-identical pairs existed
library-wide (md5 over size-collision groups); all 46 deletions were
near-identical re-imports, none `done` — no EPUBs orphaned; 46/46 keepers
verified (one PDF each). Post-state: 5,799 → 5,753 books; 5,463 → 5,417
library PDFs; ~59 GB. The running CLI (pid 76535) holds the pre-deletion
enumeration — it logs the 46 deleted paths as **failed** when it reaches them
(expected noise from this operation, not a regression); any restart enumerates
5,417 files cleanly. The Calibre GUI was closed at user direction and not
relaunched.

macmini's code currency: verify with `bash scripts/fleet-sync.sh` (it reports
any running CLI that predates origin/main and recommends a restart).

Copy-back machinery already in place:
- k12 → macmini: `~/k12-share-copyback.py` **on macmini** — overlays `~/k12-share`
  into `/Volumes/m1ssd/calibre-epubs` at the mirrored relative path and merges
  `done` entries; idempotent, races with the CLI's per-event progress rewrites,
  re-run until every k12-done book has a done entry.
- Samisdat matcher: `~/samisdat-match.py` on macmini (v3: 72 matched /
  10 probable / 0 conflict / 1 unmatched of 83; report `~/samisdat-match-report.txt`;
  `--json` is copy-back-ready). The copy-back script for samisdat gets built
  when converted EPUBs land. Decision (2026-12-30, user): **keep it
  macmini-local** — do not move it into the repo; the 1 unmatched book
  (duplicate-id case, 3808/3810 "Mr Jacobs") is handled ad-hoc when the
  copy-back script is built.

Watch rules (all machines): health = processes + progress.json + logs, NOT log
silence. Huge-book rule: restart only when the worker is dead/frozen ~0% AND
the server is idle >45 min; judge by worker/GPU CPU, never by a quiet log.
No-double-restart: `--order size` in the running cmdline = a restart already
happened — verify health only. Server health guard (roadmap 98): `[DEFERRED]`
log lines and the `deferred=` PROGRESS count mean the inference server was
unhealthy at dispatch — a violation (the server is dead/hung/wedged), not
noise; restart it per the huge-book rule — the CLI guard probes the server
but never kills it. Expected noise (do not flag): "Book quality
flag … 0.NNNN" advisories; "Agreement re-OCR flag" lines (consensus gate alive
since B82); occasional "tesseract exit 1 on page N" (sustained 100% =
regression). k12 "2 pending / in flight 1" is expected (jobs=1 serial).

**Watchdog tick (roadmap 94)** — the per-tick procedure (user decision
2026-12-31, option (a): tick-based via the OpenCode automation tooling +
scripts/fleet-status.sh; no new daemon; the 30-min cycle):

1. **Probe** — run `scripts/fleet-status.sh` from the canonical checkout:
   one aggregated read-only status per host (CLI liveness + lifetime CPU,
   checkout head vs origin/main, newest HEARTBEAT + last per-book activity,
   PROGRESS counts, EPUB count). It never pulls or restarts; an m1
   UNREACHABLE (sleeping spare) is expected, not a violation.
2. **Evaluate** — each reported host against the watch rules above and the
   huge-book / frozen-worker rules: worker CPU (CLI_PCPU), progress trend
   (HEARTBEAT converted/queued + PROGRESS done), queue trend, surya
   reachability (in-flight + log activity). A violation = the CLI dead, the
   worker dead or frozen ~0% AND the server idle >45 min, a stuck file
   >45 min without progress, or a `[DEFERRED]` line (roadmap 98 — the
   server health guard deferred the book: the inference server is
   dead/hung/wedged; restart per the huge-book rule, the guard never
   kills the server). Expected noise (never a violation):
   quality/agreement flags, tesseract exit 1, 0 EPUBs mid-run, low done
   counts (drain-only), k12 "2 pending / in flight 1". Drift findings are
   fleet-sync's concern (the freshness step), not violations.
3. **Act — bounded, 1 restart per tick** — on a violation: `kill -INT` the
   CLI, wait a bounded drain for the in-flight book (≤12 min — the observed
   macmini/k12 drain practice; the book's own wall-time cap is the hard
   bound), then `kill -TERM` if still running, and relaunch via
   `nohup bash ~/run-<host>.sh` (the launcher the §2 row names). At most ONE
   restart per tick — a further violation waits for the next tick. The
   no-double-restart rule stands: `--order size` / `--order pages` in the
   running cmdline = a restart already happened — verify health only.
4. **Record + escalate** — append every violation + action to the §4 handoff
   log (the durable state). Before acting, check §4 for the same host +
   violation: on recurrence, do NOT restart again — escalate to an alert to
   the user (the watchdog job's session) and hold automatic restarts for
   that violation until the user clears it.

The fleet watch automation job (30-min tick) runs this procedure; its manual
per-host re-probe steps are superseded by step 1.

Scheduler and clone facts (ryzen): no cron daemon runs — schedule watch cycles
via OpenCode automation tooling (the `~/.crontab` entries are uninstalled
remnants). Two checkouts exist on ryzen: `~/src/pdfs-to-epub` (canonical;
session cwd) and `/usr/local/src/pdfs-to-epub` (duplicate at the same commit —
prefer the canonical one; replace the duplicate with a symlink when convenient).

## 3. Three-way split plan — ryzen joins as the third machine

Roles stay as-is for macmini and k12; ryzen is added, not substituted:
- **macmini** — production, untouched (its run continues smallest-first).
- **k12** — its 183-book share band + copy-back duty, unchanged.
- **ryzen** — the **large tail band** of the Calibre library: the expensive
  OCR-heavy books that serially block other machines. This is the "large PDFs
  better processed on this machine" ask (24 GB VRAM after the engine stop,
  12-core CPU).

Mechanism — the §6 size-band split (docs/large-library-guide.md §6):
1. **Band selection**: top ~30–35% of the library by bytes among books not
   already done on macmini and not in `~/k12-share-files.txt`. Generate on
   ryzen: walk the library over ssh (`macmini.local` alias, key
   `~/.ssh/id_ed25519_vijay`), stat sizes, sort descending, take the top N%,
   write source-relative paths to `~/ryzen-band-files.txt`.
2. **Source access**: copy the band locally with rsync over ssh
   (`rsync -a --files-from=~/ryzen-band-files.txt macmini.local:"/Volumes/m1ssd/Calibre Library/" ~/ryzen-src/`)
   — local disk beats fuse/sftp random reads for OCR, and /home has 487 GB
   free. (Alternative: replicate k12's rclone-serve mount — the pattern works,
   the copy is simply safer for production reads.)
3. **Launcher** `~/run-ryzen-band.sh` — clone the k12 pattern: conda env on
   PATH; leave `SURYA_INFERENCE_BACKEND` unset on AMD (surya's native
   ROCm llama.cpp path — verify with `--info` first; k12 forces `llamacpp`
   only because of its NVIDIA-without-docker situation); source `~/ryzen-src`,
   output `~/ryzen-band` (local disk); flags
   `--layout --consensus --strict-epub --order size --files-from ~/ryzen-band-files.txt
   --benchmark ~/ryzen-band-bench.jsonl --window off`; `tee -a ~/ryzen-band.log`;
   launch under nohup (`</dev/null >/dev/null 2>&1 & disown`).
4. **Dedup**: the band is disjoint from k12's list. macmini's running CLI has
   the full library in memory and will eventually reach the tail — by then
   ryzen's copy-back will have landed those books, and the md-exists fallback
   (`resolve_resume` on an untracked book) skips them live (§6 duplicate-work
   nuance: the skip works only when copy-back lands before the second machine
   arrives; the tail is macmini's last work, so ryzen has hours of head start).
5. **Copy-back ryzen → macmini**: runs **on macmini** (ryzen cannot write
   `/Volumes/m1ssd` directly): pull from ryzen over ssh/rclone, overlay into
   `/Volumes/m1ssd/calibre-epubs` at the mirrored relative path, merge `done`
   entries, idempotent, re-run until complete — extend the
   `~/k12-share-copyback.py` pattern as `~/ryzen-copyback.py` on macmini.
6. **Balance**: after ryzen's first bench rows, rebalance the band % so ryzen's
   wall time ≈ macmini's remaining time (§6). Accuracy outranks speed.
7. **Giant-book escalation**: if a k12 giant book stalls (huge-book rule), its
   book can be reassigned to ryzen — `kill -INT` k12's CLI, add the path to
   ryzen's band list, restart ryzen's CLI.

Once ryzen's CLI runs, the 30-min fleet-watch cycle covers it with the same
health rules (§2). Improvement ideas learned from the ryzen run go to
docs/roadmap.md §B with Decision PENDING, per the standing grant.

## 4. Handoff log — append on every material change

- 2026-12-30 ~18:30 UTC — handoff written. Session switched to
  lemonade-ryzen/qwen3.8-4b; config default set to the same; AMD engine
  stopped (~22.3 GB VRAM freed). Ryzen band: not yet created.
- 2026-12-30 ~19:30 UTC — fleet-watch session; model is back on the AMD
  engine (Qwen4-35B SC117, engine running, ~22.3 GB VRAM held) — §0 driver
  line corrected (it still said Lemonade CPU 4B). 30-min watch automation
  set up. Fleet verified healthy: macmini pid 76535 (server 83% CPU, queue
  draining, done 41 / pending 1836, 0 failures, 40 EPUBs + 1862 md on disk
  from earlier interrupted runs); k12 pid 1626932 (GPU 68%, giant book
  done — now on Laws of England Vol XXIX 1039pp; pre-B83 migration recipe
  available, deferred — mid-book kill would lose the in-flight book); m1pro
  pid 23602 (MLX server 37.5% CPU, Frenzied Finance 576pp in flight).
  k12 copy-back re-run: merged 0 (k12 done marks land at its drain). m1
  pulled 20 commits to main (idle spare). Ryzen band still ON HOLD.
- 2026-12-30 ~19:50 UTC — user decisions recorded: (1) samisdat matcher
  stays macmini-local (~/samisdat-match.py; no repo move, 1 unmatched book
  handled ad-hoc at copy-back build time); (2) k12 migrates at the next book
  boundary — the watch tick runs the migration recipe when the in-flight book
  is no longer Vol XXIX (Laws of England 29, 1039pp); §2 updated, watch
  automation prompt updated to act on both decisions.
- 2026-12-30 ~19:45 UTC — supervisor pass (opencode fleet maintenance):
  configs unified on all five machines (9 providers each; defaults ryzen+k12 →
  rx7900 GPU 35B, m1pro/macmini/m1 → local ollama RANA); conversation DBs
  overwritten from the supervising instance; ollama LaunchAgents live on
  m1pro/macmini/m1 (auto-start, keep-alive 1m, max-loaded 1); model
  rationalisation across ryzen/k12/macs (redundant chat models removed,
  embeddings kept; RANA deployed to all three Macs + k12 lemond on demand);
  RANA judged too slow for orchestration → the watch session runs on the 35B
  (see §1 secondary-endpoint verdict); wedged 8082 CPU-35B killed and 8083
  unloaded (RAM freed); macmini startup disk rescued 100%→61% (`~/k12-share` →
  `/Volumes/m2ssd/k12-share` symlink); all checkouts verified at origin/main
  and clean (m1pro: one untracked `requirements-minimal.txt` dated Dec 27 —
  user's, left alone).
- 2026-12-30 ~19:55 UTC — macmini library dedup executed (§2 policy): 46
  duplicate books removed from Calibre (records + folders via `calibredb
  remove`, GUI closed for the operation; `.caltrash` emptied on user
  direction). Library: 5,799 → 5,753 books, 5,463 → 5,417 PDFs, ~59 GB.
  Zero byte-identical pairs existed — all 46 were near-identical re-imports
  (same pages, <1% size spread); keepers chosen least-compressed (ties →
  oldest); no `done` members deleted (no EPUBs orphaned); 46/46 keepers
  verified. 83 different-edition sets left for judgment (macmini
  `/tmp/dup-final.txt`). Running CLI holds the old enumeration → 46 expected
  'failed' entries as it reaches the deleted paths; restarts enumerate
  cleanly. Calibre GUI closed at user direction, not relaunched.
- 2026-12-30 ~20:30 UTC — roadmap 71 landed on ryzen (branch
  `roadmap/71-fix-markdown` → squash-merged into main): `--fix-markdown
  [PATH]` on-demand Markdown repair + `--backup`/`--no-backup` modifiers;
  prerequisite findings refactor (`epub.compute_markdown_repairs` pure
  engine + `sanitize_markdown` wrapper); 28 new tests in tests/test_repair.py.
  Hermetic work only — no fleet ssh, no GPU/conda touched; macmini/k12/m1pro
  unaffected (running CLIs pick the change up at their next subprocess
  spawn; the OCR path is untouched). Next cycle: item 72 (`--fix-epub`) on
  `roadmap/72-fix-epub`.
- 2026-12-30 ~21:30 UTC — roadmap 72 landed on ryzen (branch
  `roadmap/72-fix-epub` → squash-merged into main): `--fix-epub [PATH]`
  post-hoc EPUB repair — `epub.compute_xhtml_repairs` engine (XHTML-level
  subset of the repair vocabulary; pandoc-syntax passes stay out), structural
  passes shared as helpers (`_strip_fffe_ffff`/`_normalize_img_tags`/
  `_balance_block_tags`), atomic re-zip preserving EPUB ordering, epubcheck
  before/after via the shared probe; `--backup`/`--no-backup` accept either
  repair mode. 34 new tests in tests/test_repair.py. Hermetic work only — no
  fleet ssh, no GPU/conda touched; macmini/k12/m1pro unaffected (running CLIs
  pick the change up at their next subprocess spawn). No open implementable
  roadmap items remain (67 skipped, 70 deferred to the k12 boundary).
- 2026-12-30 ~21:25 UTC — **k12 migrated at the book boundary** (user
  decision executed by the watch tick): the in-flight book changed from
  Vol XXIX (1039pp — OCR finished, md landed) to "Principles of Psychology
  (5500)", so the recorded recipe ran: checkout pulled 1c5772d → 70177b4
  from origin/main (9 commits — B82/B83/item-69 + roadmap 71/72
  `--fix-markdown`/`--fix-epub` repair modes), `kill -INT` 1626932 exited
  promptly (pre-B83 — in-flight Principles of Psychology lost, bounded
  one-time loss per the decision, resume redoes it), screen 1626901.k12share
  quit (user screen 3743.pts-0.k12 + k12-bakeoff 33921 left alone),
  relaunched nohup → pid 2009840. Resume verified: 183 enumerated, 15
  already converted via the md rule (Vol XXIX EPUB-rebuilds without
  re-OCR); GPU 67% busy post-relaunch. Fleet-handoff §2 updated (pid +
  snapshot + pre-B82/B83 note removed); CHANGELOG entry added. Watch
  automation prompt updated (migration marked done — health-only from now).
- 2026-12-30 ~21:45 UTC — item 70 (`--order pages`) landed on ryzen (branch
  `roadmap/70-order-pages` → squash-merged into main as 50ce932, CI green on
  the main push; branch deleted). k12 is the natural first user — switching
  its launcher to `--order pages` is a user decision at its next restart
  boundary (§2 follow-up note; k12 mid-book on `--order size`, not touched).
  fleet-sync --pull: k12/m1/m1pro/macmini all pulled to 50ce932 (no
  environment.lock changes in any gap; running CLIs unaffected — the gap is
  CLI-only modes + ordering choices, OCR path untouched, EPUB builds pick
  code up at spawn; no restarts needed).
- 2026-12-30 ~23:30 UTC — repair wave landed by the parallel roadmap session
  (7 commits after 06ccdbb: 169c5ac item 75 safety bundle — worse-than-before
  guard + atomic md writes; a7000c6 item 76 closed as moot — the --json repair
  surface already existed via emit_json since 71/72, verified end-to-end;
  a7ebe27 item 73 repairability triage — clean/repaired/partial/needs-reconversion/undecidable
  verdicts; 26572d3 item 74 `--fix-epub --rebuild` — re-derive EPUBs from source
  markdown; e528616 item 78 structural EPUB doctor — user's post-74 decision:
  implement anyway, the doctor serves no-source EPUBs and --rebuild skips it;
  36e983d + 7a0fd30 item 80 added and landed — triage needs-reconversion
  verdicts wire into the reprocessing queue). No implementable open items remain
  (67 skipped, 77 deferred). fleet-sync --pull: k12/m1pro/macmini all pulled to
  7a0fd30 (9 behind → current; 5 code commits in the gap — repair-path +
  lm_correction + book_quality queue accommodation; the running CLIs' conversion
  OCR path untouched, they never invoke repair modes or --lm-correct, EPUB builds
  pick code up at spawn → no restarts needed despite the advisory RESTART line).
  m1 unreachable (ssh timeout ×2 — 10 s + 25 s); idle spare, likely asleep, no
  conversion duty — no action (wake only if capacity is ever needed).
- 2026-12-31 ~00:40 UTC — watch tick: B85/B86 fixes + release-readiness
  refactor landed by the parallel session (origin/main at cc6f5d1 — squashed
  refactor/release-pass wave A20–A26: zip-read/zip-write owners, atomic md
  write routing, audit exit-code constants, triage-count owner, CLI repair
  adapter; plus 58788f7 B85 fix — rebuild heading counts rebuilt EPUBs as
  changed — and 5ba07cd B86 fix — repair write keeps permission bits). This
  session's 2c74e60 handoff commit was absorbed into origin history by their
  sync-before-push rebase — nothing lost; local main = origin/main, tree
  clean. fleet-sync --pull: k12/m1pro/macmini pulled to cc6f5d1 (3 code
  commits in the gap — repair/epub/cli/constants/json_utils/corpus_verify
  consolidation only; the conversion OCR path is untouched → no restarts
  needed, standing judgment; EPUB builds pick code up at spawn). m1
  unreachable at the network level (ping 100% loss after ssh timeouts ×3) —
  host asleep/off; idle spare, no conversion duty → no action (wake/power
  check only if capacity is ever needed). macmini done 41→40 explained:
  first dedup-noise arrival — "Toward Soviet America" (William Z. Foster)
  has two duplicate paths (4684)/(4688); the CLI re-dispatched both as
  pending at 23:04/23:05 (set_status pending on dispatch), superseding the
  old done mark; the md exists on disk so the EPUB rebuilds from it (no
  re-OCR — bounded loss); the (4688) PDF was deleted by dedup → surya_ocr
  exit 2 + "OCR failed" in the log (expected, 1 of the ~46). failures-dict
  still 0 (failure marks land later). All three CLIs healthy: macmini queue
  3649→3598 ↓ (server 54.5% CPU), k12 159 flat (Story of Civilization I
  long in flight; GPU 65% / engine 44.5% CPU), m1pro 60→59 ↓ (mlx server
  active); copy-back 0/0.
- 2026-12-31 ~01:55 UTC — watch tick: m1 reachable again (up 3 days —
  network-sleep, not down; idle spare, no action; the next periodic
  fleet-sync covers it). m1pro anomaly: "Judicial cases concerning
  American slavery and the Negro Vol 1" (Catterall) — surya_ocr timed
  out after 5300s, OCR failed; the CLI auto-recovered (worker 50523 ran
  00:15→01:43 = the 5300s window, exited; new worker 55335 dispatched
  01:44 at 49% CPU; server 3014 at 73% R; queue 59→58 ↓ resumed).
  Bounded loss (the book failed; a resume retries it) — not a stall, no
  restart condition; NOT on the expected-noise list (a timeout, not
  tesseract exit 1) — if the next giant book also times out at 5300s,
  record the timeout-vs-book-size interaction in BUGS.md. Parallel
  session landed B89 (24b737c) + B90 (b732231) + cycle-3 refactor
  (9b6df03) on main; B87/B88 in flight — fleet-sync deferred until the
  wave completes (B90 widens the mathml-props except in the pandoc build
  path — EPUB builds pick code up at spawn, no restarts). macmini healthy
  (queue 3566→3550 ↓, server +10.9 min CPU/30 min, fresh worker 01:52);
  k12 healthy (GPU 72%, queue 155→153 ↓, Venetian Conspiracy + Hebrew is
  Greek done); copy-back 0/0.
- 2026-12-31 ~02:30 UTC — watch tick: **v3.11.0 released** — tag v3.11.0 on
  origin pointing at ffab00c (release prep). The parallel session completed
  the full release-readiness loop: B87 (fbc71fb) + B88 (7ed0cc6) + B89
  (24b737c) + B90 (b732231) fixes; cycle-3 re-audit recorded B94–B98
  (68daf99) with B94/B95/B96 fixed (f31a0d6/58275ab/a507570); roadmap
  triage (9dc909d) + items 81–83 landed (CI Node-24 1840d78, B82/B83
  disambiguation b58269a, release.sh hermetic suite 1d3d803); cycle-4
  refactors R1/R2 (bddee7c/34cf33e); then release prep (ffab00c) + tag.
  fleet-sync --pull: k12/m1pro/macmini pulled to ffab00c (21 behind →
  current; 11 code commits — module impact cli.py/epub.py/repair.py only,
  OCR conversion path untouched → no restarts needed, standing judgment;
  EPUB builds pick code up at spawn). m1: "No route to host" — asleep
  again (the ~01:53 reachability was brief; flaky sleep/wake network, idle
  spare, no action). Fleet healthy: macmini queued 3550→3525 ↓ (server
  +9.7 min CPU/30 min, book in a non-MLX phase); k12 queued 153 flat (long
  in-flight book since 01:27 — engine 47% R / GPU 67%, worker +1:19 CPU);
  m1pro queued 58 flat (book in flight since 01:44 — Judicial-cases
  timeout watch item: next 5300 s boundary ~03:12); copy-back 0/0.
- 2026-12-31 ~02:55 UTC — watch tick: macmini done 40→39 — dedup noise is
  now reaching done-marked duplicate families: Gulag Archipelago ×2,
  Western Technology ×2, Secret Relationship ×2, Why Johnny Can't Think
  demoted to pending (done-mark + artifact/md-path mismatch after dedup
  folder changes → full reprocess, bounded loss; net −1 — churn expected
  as the CLI works through the dedup tail; future ticks: read the done
  count as churn-prone, judge health by server CPU + queued trend only).
  k12: Ten Thousand Miles on a Bicycle (35,289 word forms — giant)
  completed ~02:47, new worker dispatched 02:47; GPU 76% / engine 47.4%.
  m1pro: in-flight book since 01:44 — 5300 s timeout boundary ~03:12; a
  second timeout triggers the recorded rule (BUGS.md entry for the
  timeout-vs-book-size interaction). Post-release wave: roadmap 86
  (cd50dff era-aware triage guard) + 85 (82f9a61 --reconvert force bypass
  in cli/run_state) landed on main — repair/queue path + force flag;
  running CLIs unaffected (no restarts); fleet-sync deferred until the
  wave completes (item 87 pending). Fleet healthy: macmini queued
  3525→3497 ↓ (server 44.8% R, fresh worker 02:52); copy-back 0/0.

- 2026-12-31 ~04:15 UTC — watch tick + B99 cycle: m1pro's second timeout
  fired (Catterall Vol 2, 6790 s — past the predicted 03:12 boundary; the
  budget is per-invocation, not per-book wall time) — plus a third earlier
  one (Mr Jacobs, 3600 s floor). Root cause recorded as **B99** (0812118,
  record-first per protocol): the B45 per-page OCR budget (10 s/page) was
  calibrated against macmini's MLX rate; m1pro's M1 Pro is slower — dense
  scans exceed 10 s/page there (Mr Jacobs 314pp > 3600 s floor → >11.5
  s/page; Vol 1 530pp plan > 5300 s; Vol 2 679pp plan > 6790 s; each
  logged "OCR failed", CLI skipped-and-continued, resume re-fails with the
  identical budget). Fixed on `fix/B99-ocr-timeout-margin` → squash-merged
  `ead5b43` (CI green): `OCR_TIMEOUT_PER_PAGE_S` 10.0 → 15.0 (30–50%
  margin on the observed lower bound; floor boundary 360 → 240 pages;
  tests + design.md + testing.md synced). Escalation path: per-hardware
  budget if retries still time out. **The running m1pro CLI predates the
  fix** — Vol 3 (777pp, in flight since 03:38, 7770 s budget — boundary
  ~05:47), Vol 4 (608pp) and Vol 5 (404pp) keep timing out (~1.1–2.2 h
  each) until a restart; recommend restarting m1pro at its next book
  boundary (user decision, not applied). Post-release wave complete:
  roadmap 87 (80b5c09) + 86 (cd50dff) + 85 (82f9a61) all landed;
  fleet-sync pulled all four hosts (k12/m1pro/macmini/m1) to `ead5b43` —
  m1 reachable again ~04:10 after its sleep episode. Fleet healthy:
  macmini queued 3473→3450 (server active +2:18 CPU/10 min; done 38 —
  churn-prone per the 02:55 entry); k12 queued 151→149 (GPU 69%, engine
  48.5% — more books completing); copy-back 0/0. Zero failures on all
  machines; only expected noise.

- **2026-12-31 ~08:55 UTC — Catterall streak over (watch tick).** Vol 5
  timed out at 3990 s (6th and last B99-family timeout on the pre-B99
  CLI: Mr Jacobs 3600 floor + Vols 1–5 5300/6790/7720/6040/3990 ≈ 9.3 h
  wasted on the series alone). The remaining samisdat queue is no longer
  this series. **m1pro restart decision ripe at a fresh boundary** (user
  decision, not applied): Vol 5 resolved ~08:36; a new book (*The Riddle
  Of The Jews Success*, 9,361 word forms) dispatched 08:48 — restarting
  now loses ~4 min of in-flight work and the checkout is verified at
  `ead5b43`, so the B99 fix is picked up immediately. Fleet otherwise
  healthy: macmini queued 3264→3221 (server +10:40 CPU/30 min; dedup
  failure lines 5 of the expected ~46); k12 queued 139→136 (engine
  +27 min CPU/30 min, GPU 64–71%); copy-back 0/0; git static at
  `6c2324b`.

- **2026-12-31 ~10:25 UTC — Roadmap 88 landed (watch tick + implementation).**
  Size-tiered cross-resume retry cap `--retries {auto,N}` on main (`4ac34e5`,
  CI green — run 52944522848): tiering <250 pp: 3 · 251–500: 2 · 501–1000: 1 ·
  1001+: 0 across both the extraction and EPUB-creation stages; the counter
  increments only on terminal failure events (manager kills/hard crashes
  consume none — interrupted books resume for free); at the cap the book is
  marked `retries-exhausted` and skipped on resume (`--reconvert` bypasses).
  Unmeasured books get the smallest-book cap 3 (a failed probe may be
  transient — benefit of the doubt); the 501–1000 tier value (1) flagged to
  the maintainer at landing. **Fleet CLIs all predate the code** (macmini
  76535, k12 2009840, m1pro 79981) — the cap applies only after fleet-sync +
  a restart at each host's next boundary; no mid-run restart needed (the
  behaviour is additive). Fleet healthy at this tick: macmini queued
  3205→3176 (server +9:07 CPU/30 min; pending 2503/done 37, failures 0);
  k12 queued 133→130 (GPU 62%); m1pro post-restart resume verified (CLI
  79981: 24/83 already converted, server 3014 +6:17 CPU — first B99-budget
  book in flight, 0 timeouts); copy-back 0/0. Zero anomalies on all machines.
  Git: the parallel session's docs (items 90–91 `cfe7972` + the sync rule
  `c030bbc`) merged into the 88 branch before landing; branch deleted after
  the squash-merge.

- **2026-12-31 ~10:20 UTC — Maintainer decisions: item-88 tiers confirmed;
  fleet restart right after item 89 lands.** The 501–1000 pp tier cap
  (1 retry) flagged at the item-88 landing is confirmed as landed (user,
  interactive prompt) — no change to the tier table. Fleet update + restart
  timing: **right after item 89 lands** (user, interactive prompt) —
  macmini/k12/m1pro pick up items 88+89 at each host's next safe boundary;
  a second, smaller wave follows items 90/91. Supersedes the roadmap
  order-note sequencing ("fleet follows the cycles"); roadmap.md updated in
  the same commit.

- 2026-12-31 ~11:40 UTC — **Item 89 landed + fleet restart pass.** Item 89
  (`--max-hours` per-book wall-time cap) landed as `2697d19` (amended from
  `6af5c3e` — test-only delta: the CI-red `test_max_hours_wires_into_process_pdf`
  was a missing `no_epubs` stub; reproduced green locally, full suite 1173; CI
  run 52952086620 green). CI-red triage decision (codified — git-workflow.md
  §Concurrent sessions item 6): a test-only red does not block ops work on the
  code — the fleet restart proceeded on `6af5c3e`'s production code (identical
  to `2697d19`) while the parallel session's fix cycle owned the CI. **Fleet
  restart pass** (user-granted; book boundaries): `kill -INT` on macmini 76535,
  k12 2009840, m1pro 79981 (~10:52 UTC) → none reached a boundary within the
  600 s drain window → `kill -TERM` escalation (bounded loss per the user's
  tolerance): macmini lost John Dee (large, quality-flagged), k12 lost
  Principles of Psychology (5500 pp re-OCR, the prior bounded-loss decision) —
  both redone under the new 3 h cap. Relaunch verified: macmini pid 61158 ✓
  (2541/5417 already converted; in flight The Riddle of the Jew's Success; 0
  failures); k12 pid 2942558 ✓ (in flight You Can't Print That! — George
  Seldes; 0 failures); m1pro ✗ stale `.run.lock` blocked the relaunch
  ("output folder is locked by another instance") — lock removal + restart
  pending on wake (host asleep ~11:10+; retry watcher running). m1 asleep
  (No route to host) — checkout update deferred. Pre-restart probe: zero retry
  counters + zero failed/special statuses on all hosts → all resumes free
  under item-88 tiering (nothing to skip). Fleet checkouts at `6af5c3e`
  (pre-amend; test-only delta — no re-pull needed); the docs wave
  (`5849bcb`/`79ce0d1`/`654c14b`) is docs-only. Duplicate macmini watch pids
  72351 + 99040 noted (passive 60 s display monitors, one likely in the user's
  screen — left alone). Item 90 landed `3991aad` (CI green, run 52956873348);
  items 92–98 added to the roadmap (user multi-select; difficulty order 95, 92,
  93, 94, 98, 96, 97); harness config `opencode.json` committed. Next: second
  fleet wave after 90/91 land; item 91 cycle.
- **2026-12-31 ~11:45 UTC — Item 89 landed + fleet wave executed (watch tick).**
  Item 89 (`--max-hours`, main `2697d19`, CI green — run 52952086620):
  squash-merged from `roadmap/89-max-hours`, branch deleted local + remote.
  CI went red once — `test_max_hours_wires_into_process_pdf` passed locally
  for the wrong reason (the dev venv's real pandoc built the EPUB; the CI test
  job has no pandoc → EPUB job rc 1); fixed by stubbing `cli_mod._make_epub_bg`
  with a `FakeProc(0)` fake (the item-25/88 pattern), amended into the squash —
  no runtime-code diff vs `6af5c3e` (test file only). Suite 1173, ruff + mypy
  green. `run_pipeline` (batch API) gained `max_hours` + an `abandoned` result
  key (never `failed`); bench.py consumes via `.get()` — row schema unchanged.
  Landing-record drift fixed in the same docs commit: the 89 record restored
  into roadmap.md §Implementation order Landed history per the `79ce0d1`
  convention (it sat only in the Last-reviewed line).
  Fleet wave (authorized "right after item 89 lands" — user decision):
  all checkouts (local main + macmini/k12/m1pro) reset to `3991aad` (item 90
  landed mid-wave by the parallel session; hosts pick it up at their next
  restart — the second, smaller wave for item 90 is ripe; item 91 still
  unimplemented, decisions recorded only in `654c14b`).
  - macmini: restarted 11:00:47 UTC (parallel session) → pid 61158, items
    88+89 code (checkout `6af5c3e` at launch — runtime-identical to
    `2697d19`, the amend touched only test files); post-dedup re-enumeration
    clean (5417); healthy — server 83277 CPU-time growing across samples
    (1119→1126→1128 min), queued 3101→3092, pending 2552 / done 37 / 0
    failures; `--order size` in the cmdline — restart already happened,
    health-only per the no-double-restart rule.
  - k12: SIGINT 2009840 ~11:09 UTC → drained, exited 11:11:15 (in-flight
    books resume for free — item-88 manager-kill semantics); auto-relaunch
    11:11:24 pid 2942558 (`--order size`, before the launcher edit); user
    decision `--order pages` → SIGINT 2942558 ~11:27 UTC, B83 drain of the
    in-flight Seldes book running, relaunch via the edited launcher pending
    (background waiter, 90-min bound). Resume baseline at the wave relaunch:
    58/183 already converted via the md rule, queued 124 and decreasing,
    GPU 62–64%.
  - m1pro: SIGINT 79981 ~11:09 UTC → drained, exited 11:22:16 (the drain
    completed one book — 24→25 converted); auto-relaunch pid 88187
    (11:22:16), items 88+89+B99 code, resume verified (Found 83 / Already
    converted 25); server 3014 active (CPU-time 578→582→583 min across
    samples); one lock-race instance (88567) exited on the `.run.lock` error
    — a single CLI remains; orphan worker 82542 (old CLI's, ppid 1, 0% CPU)
    harmless — left alone.
  - Copy-back: merged 0 both runs this tick (nothing new to overlay — the
    Macoy EPUB is still building on k12).
  Anomalies: none open; the k12 relaunch is the only pending wave action.

- **2026-12-31 ~11:55 UTC — Item-89 implementation decisions confirmed
  (user, interactive prompt).** All five kept as landed: (1) the cap is measured
  from worker start — queue wait never penalised; (2) `--max-hours 0` disables
  the cap AND re-attempts abandoned books (strictly-greater or 0 both
  re-attempt); (3) the GUI worker hardcodes the 3 h cap (a settings key may
  follow later per the GUI-surface precedent), abandoned books counted as
  `skipped` with an `[ABANDONED]` log, never `failed`; (4) the exit code is
  unaffected by abandons — summary counters `abandoned`/`abandoned_deferred`,
  the heartbeat counts an abandoned book as completed; (5) the `run_pipeline`
  batch-API extension (`max_hours` + `abandoned` key, bench row schema
  unchanged) stays. Task closed — no code change.

- **2026-12-31 ~13:20 UTC — item 91 landed + second fleet wave complete (all
  conversion hosts on `4d99db3`).** Item 91 (`--max-size`) landed `4d99db3`
  (CI green — run 52964403048); the docs batch followed (`1a7eff3` harness
  config, `38f6338` roadmap 92–98 + fleet-handoff — CI green, run 52964087290).
  Second wave (`scripts/fleet-sync.sh --pull`, boundary restarts per the
  second-wave policy): k12, m1pro, macmini pulled to `4d99db3` (5 behind →
  up to date; the gap touched code — restarts required). Restarts: m1pro
  ~12:38 (worker wedged on a stale server connection — worker restart only;
  server 3014 untouched per the no-blind-kill rule, port 51326; recovered —
  server OCR active on the in-flight book); macmini ~12:51 (INT → 8-min drain
  timeout → TERM → relaunch pid 76346; in-flight book abandoned at the timeout
  — one-book loss, acceptable; server 83277 untouched); k12 ~13:18 (the 11:27
  waiter's 90-min bound expired ~13:00 without relaunching — 2942558 still
  draining at ~90 min, actively working past the OCR stage; takeover: 2nd INT
  → 12-min drain timeout → TERM ~13:17 — in-flight book abandoned, one-book
  loss; relaunch pid 3082461 via the launcher — `--order pages` + item 91 code
  confirmed in the cmdline; old launcher 2942531 exited — no duplicates). m1
  asleep (~12:30) — pull deferred, fleet-sync covers on wake. `--max-size auto`
  fleet-launcher opt-in: pending user decision at a restart boundary. Roadmap
  92–98 implementation decisions recorded `f79a82e` (all (a) via interactive
  pre-decisions — cycles start at Implement with 95; CI green, run 52969666031).

- **2026-12-31 ~13:52 UTC — user decisions: `--max-size auto` opt-in (a) all
  three launchers + GUI max-hours reconfirms item 96.** The two-phase
  execution docs landed `0f6a33f` (merge of `docs/two-phase-drain` onto main
  carrying item 95's `77d3c0a` — clean merge, CI green, run 52975770007:
  design.md two-phase paragraph + user-guide cross-ref + CHANGELOG Docs
  entry). User decisions (interactive): (1) `--max-size auto` fleet opt-in —
  option (a) all three launchers: applied to the host launchers macmini
  `~/run-calibre.sh`, k12 `~/run-k12-share.sh`, m1pro `~/run-samisdat-ocr.sh`
  ~13:47 UTC (`--max-size auto` appended to each conversion command,
  `bash -n` verified, `.bak` backup kept on each host; the launchers are
  host-local, not repo-versioned — no repo sync needed; inert until the next
  restart — the running CLIs 76346/3082461/92612 are unaffected). Resolves
  the pending line above. (2) GUI `--max-hours` settings key — already open
  as item 96 (decision (a) recorded on the entry); the user decision
  reconfirms it — no new item, no duplication.

- 2026-12-31 ~14:30 UTC — fleet watchdog tick: all healthy, no action.
  scripts/fleet-status.sh probe: k12 cli=3082461 / m1pro cli=92612 /
  macmini cli=76346 all running, 0 failed / 0 abandoned / 0 deferred on
  every host; macmini draining at 93% CPU (in flight 1, queued 2981,
  done 37, 40 EPUBs — healthy trend, LAST_ACTIVITY a book-quality flag);
  m1pro in flight 1, queued 59; m1 asleep (spare — expected, fleet-sync
  covers on wake). All three active hosts 2 behind (e9f276c + 3706ffa —
  roadmap 98 + 96 code; GIT_CLASS=code): RESTART recommended at the next
  book boundary per §2 (the running CLIs predate both items; the OCR path
  rides the restart). Roadmap 98 landed e9f276c, roadmap 96 landed
  3706ffa (CI green, run 52981742639, headSha verified). Next cycle:
  roadmap 97 (mid-book checkpointing — per-page fragments, resume-from-
  page, decision (a) recorded).

## 5. Pointers

- docs/large-library-guide.md — fleet operations canonical (split §6, monitoring, copy-back).
- docs/git-workflow.md — commit rules incl. the pre-commit self-review rule.
- AGENTS.md — project conventions; BUGS.md / docs/roadmap.md / CHANGELOG.md — open work.
- scripts/fleet-sync.sh, scripts/fleet-status.sh, scripts/resume-fleet.sh, scripts/verify-fleet.sh — fleet tooling.