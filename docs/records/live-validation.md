# Live-validation ledger

[TOC]

The repo-visible record of **owed live-validations**: behaviour claims that
cannot be measured at write time (race windows, cold-start timings,
load-dependent effects — AGENTS.md §Conventions: "unmeasured runtime claims
are inferences until live-validated") and must be confirmed against real
fleet/hardware before they can be treated as facts.

**Why this file exists:** the operational fleet state lives outside the repo
(`~/fleet/fleet-handoff.md` — personal state, product-only rule), so owed
validations recorded only there are invisible from a clean clone. This ledger
is the canonical home for validation debt: every owed validation gets an
entry here when its fix lands, cross-referenced from the originating
CHANGELOG entry. The fleet handoff log stays the operational record (hosts,
pids, run state) — this file carries only the debt and its trigger
conditions.

**Format:** one entry per owed validation —

```
- [ ] <origin> — <what the validation must confirm>.
  Owed (YYYY-MM-DD), landed <commit or release>.
  Trigger: <the condition that lets the validation run>.
  Validate by: <where and how>.
```

On validation: tick the box, record the date and the result under the entry.
Completed entries are pruned at the next release (the outcome folds into the
originating CHANGELOG entry if material — the anti-bloat convention, same as
docs/roadmap.md). A validation that **contradicts** the landed claim is a
bug: record it in BUGS.md and re-open the item's claim.

## Owed

- [ ] B113 — the health-monitor load window keeps the inference server alive
  through a genuine cold-start model load (the tolerance resets the failure
  streak while the keep-alive sentinel is younger than the window; a truly
  dead server ages out and is condemned by the window's end, never skipped).
  Owed (2027-01-02), landed pre-v3.15.0-tag (CHANGELOG ## Unreleased, B113
  entry). Trigger: the next docker inference-server cold start (container
  restart, or the first dispatch after one). Validate by: running the fleet's
  conversion job against a cold server — the health verdict must not condemn
  mid-load; converted counts must not drop to zero on the cold start (the
  2027-01-02 live runs 48545de4 / 944d614a showed the pre-fix shape:
  0/25 converted + 3 failed + 1 deferred).

- [ ] Roadmap 152 — the `health_load_window_seconds` settings key applies
  end-to-end (the key reaches `resolve_context` → `server_health.set_load_window`,
  SCHEMA_VERSION 2 migration converges older files, 0 disables the tolerance).
  Owed (2027-01-02), landed a3d19da. Trigger: any fleet run on a cold server
  (same trigger as B113 — the default path exercises the key's application);
  a non-default value additionally needs one deliberate edit + run. Validate
  by: fleet cold-start run — the server survives a load longer than 300 s when
  the key is widened (set e.g. 600 for the validation run, then restore).

- [ ] Roadmap 150 — `--epub-inline` hands each book's EPUB off during the
  remaining books' OCR and preserves exactly-once on a real run (no double
  build, no dropped book; the drain-time fallback covers handoff failures).
  Owed (2027-01-02), landed 1084c51. Trigger: a fleet band run with
  `--epub-inline`. Validate by: one band — EPUBs must appear before the band
  ends (timestamps interleaved with OCR progress), the final EPUB count equals
  the converted count, and a re-run of the same band builds nothing new.

- [ ] Roadmap 153 — copy-back verification catches a corrupted copy on a
  flaky mount and the re-run recovers (a mismatch earns no done mark; the
  re-run re-copies, verifies clean, and merges). Owed (2027-01-02), landed
  22c7941. Trigger: a copy-back over a flaky mount (the macfuse band — EPERM
  write failures / stat-padding are the observed shapes). Validate by: a
  copy-back run on the flaky band — `verify_failed` must be zero on a clean
  mount (no false positives) and any reported mismatch must clear on the
  re-run; the resume must not honour a book whose EPUB failed verification.

- [ ] B116 — the PDFium serialization lock eliminates the native heap abort
  under concurrent PDFium use (the faulthandler-pinned shape: two worker
  threads inside PDFium — an in-flight born-digital probe racing an inline
  handoff's cover rasterisation — aborted the heap ~20 s later). A fleet
  band with `--epub-inline` completes N books with zero SIGABRT
  (faulthandler stays on), or a controlled repro (two workers, one on a
  fast-path book's cover + one probing) completes under faulthandler.
  Owed (2027-01-02), landed with the B116 fix (CHANGELOG ## Unreleased).
  Trigger: the next fleet band with `--epub-inline` on the affected machine
  (fast-path books give frequent short completions — the wide-overlap-window
  shape); or the controlled repro on demand. Validate by: the fleet run log
  + a DiagnosticReports (.ips) scan — zero new python3.12 SIGABRT entries
  across the band.

## Completed

(none yet — completed entries are pruned at the next release.)