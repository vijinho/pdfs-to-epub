# history.md — how this project got here

[toc]

This is the story of pdfs-to-epub, told informally. It is not the
authoritative record — that is [CHANGELOG.md](../CHANGELOG.md), with every
release and every fix — this file is the narrated version: the arc, the false
starts, the one-day sprints, and the OCR backends that were tried, measured,
and deservedly forgotten. If you want dates and diffs, read the changelog. If
you want to know how a bash script became a six-hundred-test pipeline that
measures its own power draw in watt-hours, pull up a chair and mind the gap.

Everything below is checked against git history and the recovered pre-release
CHANGES.md. Provenance note, for the pedants (and there are always pedants):
the project's first weeks lived on a `stable` branch whose history was squashed
into main's first commit, so the earliest commit SHAs are unrecoverable — some
chapter numbers are literally lost to the void, and the void does not give
things back. The CHANGELOG's "Pre-release history" section carries the full
recovery notes.

## Chapter 1 — One day, zero to "stable" (2026-12-22)

The project was born in a single afternoon, and it shows — the way a maypole
shows. Within hours of the first commit there was a working pipeline —
`pdfs-to-epub.sh`, a Bash script driving `marker_single` (the [marker](https://github.com/datalab-to/marker) 1.x OCR
stack) — PDF in, [Markdown](https://daringfireball.net/projects/markdown/) out, [pandoc](https://pandoc.org) to EPUB. Then came a governance sprint
that reads like speed-running bureaucracy, or a Victorian parliament deciding
what's for lunch, except the lunch was branch strategy:

- **v0.2.0–v0.3.0**: git workflow rules, branch strategy, commit-message
  conventions, atomic commits. The project learned discipline before it had
  users — buying a smoke alarm for a house that doesn't exist yet, and
  wiring it before the bricks.
- **v0.4.0**: the test suite was *deleted*. Not refactored. Deleted. The
  philosophy of the day was "verification over tests" — a human eyeballing a
  conversion beat an automated suite, like a sommelier beating a lab report.
  (The suite would return, multiply like rabbit, and eventually pass six
  hundred tests. The project would spend the next week eating humble pie and
  calling it a roadmap.)
- **v0.5.0**: an awk regex fixed in `vision_scan-rescan-queue.sh` — the one
  genuine bug fix of the day, and the project's first.
- **v0.6.0**: the MIT license, because shipping without one is a crime — in
  the literal sense, apparently.
- **v0.7.0**: `CHANGES.md` appears — changelog discipline installed on day
  one, which would later prove prescient. And, as Chapter 6 reveals, it would
  later prove in need of a loft clear-out.
- **v1.0.0**: the [PySide6](https://www.riverbankcomputing.com/software/pyside/) GUI (drag & drop, settings dialog, progress bar),
  the design docs, and the `stable` branch declaring the project
  "known-good". Same day as v0.1.0. From zero to GUI-to-stable in one
  afternoon is either great momentum or a very long afternoon — possibly
  both, possibly with coffee.
- **v1.0.1–v1.0.2**: semantic versioning and CONTRIBUTING.md — the project
  grows up in the time it takes to make coffee, the twin pillars of pretending
  you always knew.

By the end of 2026-12-22 the project had a license, a changelog, a GUI,
semver, and a philosophy about tests it would spend the rest of the week
undoing. It was, in short, a well-organised toddler.

## Chapter 2 — Growing up on marker (v1.1.0 – v1.6.0, 12-23 → 12-24)

Two days of steady, unglamorous, excellent work — the architectural
equivalent of repainting the ceiling while the house is still being built,
and getting it right the first time. The bash script gave way to a real
Python package (`lib/`, then `pdfs_to_epub/` in v1.2.0 — the project became
installable, with a console script, and stopped being a clever script and
started being an application, the way a street performer becomes a headliner).
The GUI learned to pause and resume between files, grew light/dark themes and
bundled fonts, and the whole thing gained crash-resume: a `.progress.json`
that remembers what was already converted, so re-running a folder never redoes
work. The project invented its own memory and then never forgot anything
again.

The OCR engine stayed `marker_single` in the `markerpdf` [conda](https://docs.conda.io) env the whole
time — and yet, as Chapter 6 reveals, the changelog entries written later
would describe this era with *[surya](https://github.com/datalab-to/surya)* names that would not exist for another
week. Retrocausal bug fixes. An Adam and Eve situation — you've simply got to
believe.

Highlights of the era: an OCR-backend abstraction (`ocr.py` registry — built
for a future the project would test immediately, like packing a parachute in
the ground-floor hallway and then jumping), [ruff](https://docs.astral.sh/ruff/) and CI appear, a golden-EPUB
CI gate ([epubcheck](https://github.com/w3c/epubcheck) on a fixture, sha256-pinned — the project's first
"the book must come out exactly right" rule), shared orchestration
(`window_hours.py`, `epub_jobs.py` — the overnight-processing machinery, i.e.
the project learning to work while it sleeps), an environment lockfile with
`--snapshot`/`--verify`, and the `stable` branch merged into `main`, ending
the two-branch era. By v1.6.0 the project was a real application with 224
tests. It just hadn't heard yet that its engine was about to be swapped out
from under it — the equivalent of being told mid-drive that the engine bay is
about to be rebuilt around a different engine entirely.

## Chapter 3 — The great switch (v2.0.0, 12-25)

Three days after the GUI appeared, the engine changed. v2.0.0 replaced the
`marker_single` dependency with a native Surya 2.5 backend (`surya_worker.py`,
served via llama-server on the GPU) in a single 76-file squash — the largest
commit in the project's history, a commit with its own weather system. It was
changing the engines mid-flight, except the flight was a PDF, the engines were
VLMs, and the passengers were bookshelves. The conda env was renamed
(`markerpdf` → `surya`, later `pdfs-to-epub`), the CLI broke intentionally
(`--output`, `--ocr-backend`, `--window economy7` removed — breaking things on
purpose is the highest form of confidence), and twenty-two bugs (B1–B22) were
fixed one commit each, in the same release — whack-a-mole with a budget and a
grudge. 276 tests passed at the tag.

The payoff was measured much later — and, fittingly, in this very session: on
the same machine, a 4-page archive-scan slice, both sides forced to re-OCR,
the original marker pipeline took **796.5 s** where v3.8.0 takes **37.0 s**.
About **21.5× faster** — one VLM on the GPU instead of a serial multi-model
pipeline, the difference between a motorway and a queue at the post office.
The measurement, reproduction recipe, and an honest quality note live in
docs/benchmarking.md §14. (The quality note matters: on 1920s print, marker's
column flow was slightly cleaner on one page. The project's standing
principle, recorded later: accuracy outranks speed. The engine changed; the
standards didn't.)

## Chapter 4 — The experiment phase, and the backends that sucked (v2.1.0 – v3.0.0, 12-26 → 12-27)

v2.1.0 put the package on PyPI (manual twine upload — the automation came
next, because of course it did) and added an easyocr backend behind the
registry seam. v2.2.0 added `--pages` and trusted-publishing CI. v2.2.2 gave
the project its one-command release script.

And then, in the run-up to v3.0.0, the project tried alternatives — and they
lost. Not lost like a narrow defeat; lost like a horse that finishes last but
still gets a certificate. The unlimited_ocr backend (Baidu's multi-page
document parser) and easyocr were both implemented, wired into the registry,
documented, tested — and then removed **before v3.0.0 shipped**, because both
were "below the quality bar for the product" (the changelog's diplomatic
phrasing; the maintainer's blunt one was that they sucked — and in this
project, "sucked" is a measured verdict, not an insult; there is a benchmark
for everything). Trying them was like buying a jumper at a car boot sale:
perfect under the stall light, catastrophic in daylight.

The registry seam stayed — future engines can still be added — but surya
became the only registered built-in, and stale backend names now fail fast
instead of silently running something worse. A clean experiment: build it,
measure it, drop it, keep the door open. The revolving door of regret, with a
little sign on it saying "we tried, the numbers don't lie".

v3.0.0 itself was a monster: **75 commits** between v2.2.2 and the tag —
roadmap items 4–15 in one sweep, the GUI split into the `gui/` package, the
[mypy](https://mypy-lang.org/) gate wired in (38 pre-existing type errors fixed — the project finding
out, all at once, how many loose ends it had been tying), Docker, `--watch`
TUI, parallel OCR, pytest-qt widget tests. The project's middle-age crisis,
compressed into one release, and somehow it came out the other side fit.

## Chapter 5 — The fleet era (v3.1.0 – v3.8.0, 12-27 → 12-28)

One day, five machines. The project grew a fleet: the Ryzen box with the RX
7900 XTX (24 GB), an RTX 5060 Ti box (k12), and three Macs — an M1 Pro
(32 GB), a fanless M1 air (16 GB), and an M6 mini (16 GB). Everything that
follows was learned by running the same conversion on all five and letting
them argue — a five-voice choir where each machine sings its own doubts, and
the truth is whatever all five agree on:

- **macOS turned out to be a different operating system**, the way a holiday
  resort is a different country once you've lost your keys. `/etc` is a
  symlink to `/private/etc` (path containment had to resolve per call — like
  checking your coat for tickets and finding the coat inside your other
  coat); stock bash 3.2 treats empty arrays as unbound under `set -u` (ancient
  as the hills and twice as dangerous); brew-cask [miniconda](https://docs.conda.io/en/latest/miniconda.html) installs
  somewhere prefix-scanning never looks (the map is right, the town is
  elsewhere); and a bare `~/.conda` directory full of ToS tokens can shadow
  the real install (a decoy — the nastiest kind, because it looks like the
  answer). Each bug was found by a Mac failing where Linux worked, and each
  fix was pinned with a test, so it could never sneak back in through the
  window.
- **The fanless M1 air became a character**: thermally and memory-bound,
  3.2× slower than the M1 Pro on forced OCR, and it still finishes. No fans,
  no complaints, no excuses — the little bloke that keeps turning up. Respect.
- **The GPU learned not to nap**: suspending a machine with VRAM full was
  observed to hang it on resume, so every launch path now wraps the server in
  `systemd-inhibit`. The model must not be disturbed mid-thought — you don't
  wake a sleeping cat mid-stretch, and you don't suspend a GPU mid-inference.
- **Process became product**: roadmap items carry difficulty ratings, triage
  passes record decisions one-by-one, every fact has one canonical home (one
  truth, one address — the council house of documentation, no sublets), and
  docs-drift guards (`test_docs_sync.py`) fail the suite instead of waiting
  for a later audit. The suite passed 625 tests across the fleet by v3.7.0;
  `verify-fleet.sh` automates the whole sweep — one command, five machines,
  no excuses.
- **Electricity got a vote**: the UK Economy 7 tariff (overnight power at
  roughly a third of the day rate) gave the processing window a real-world
  justification — run the big books overnight, on cheap power, and the window
  stops being a gimmick and becomes a savings strategy. The electricity bill
  finally got a seat at the table, and it voted for night shifts.

By v3.8.0 the project was a five-machine pipeline with 630+ tests, a release
script that watches its own CI, and documentation that audits itself. It also
— fittingly — started measuring its own power draw, the final frontier of
self-observation.

## Chapter 6 — The changelog audits itself (2026-12-29)

On the morning after v3.8.0, someone asked a dangerous question: *do the
changelog entries actually match the commits?* The answer, after cross-checking
every release against every tagged tree — taking a butcher's hook (a look) at
diffs nobody had read since Christmas Eve: mostly yes, but with interesting
scars, the sort you only find by reading your own autobiography aloud and
wincing. The v1.4.0–v1.6.0 entries described the marker era using surya names
that the tagged trees disprove. The v2.2.2 entry had absorbed six commits
that landed *after* its tag. v1.1.0 was missing entirely (25 commits, misfiled
under v1.2.0 like a diary page glued into the wrong week). The v1.0.0 entry
claimed the GUI used the `surya` env — at that commit it was `markerpdf`. And
the project's origin story existed only in a CHANGES.md that itself had been
squashed away, recoverable from the first commit's tree like fossil text —
read it the way archaeologists read potsherds, with tweezers and guesswork.

So the changelog was rewritten, era by era, against the diffs — including the
recovered pre-release history (v0.1.0 through v1.0.2, the day-zero sprint of
Chapter 1), with an honest note about the SHAs the void ate. The retrospective
is itself recorded in the changelog it corrected. The changelog wrote its own
biography, then audited it, then filed the audit under Unreleased. This is the
sort of project that does that — the only family I know where the diary
audits the diarist, and the audit gets a minuted entry.

## Chapter 7 — Where it stands (the present)

The newest arrival is an electricity meter. Roadmap item 43 — landing as
v3.9.0 — teaches every benchmark run to record its own CPU+GPU package power
(RAPL counters and hwmon on Linux, scoped-passwordless `powermetrics` on
macOS), so every conversion reports its energy in watt-hours and its
throughput in pages per kilowatt-hour. Combined with the Economy 7 window,
the project can now answer the only question that matters about a 116-page
archive scan: *what did this book cost to convert, and when was it cheapest
to run?* The meter has a vote now, and it's standing for office.

And here is the closing irony, which the chronicler cannot escape: the agent
writing this history runs on the project's own benchmark machine — the RX
7900 XTX, serving a local Qwen4-35B through the very engine the project's
benchmarks measure. The tool converts the books; the agent documents the tool;
both share one GPU and one electricity bill. The history of this project is,
at the time of writing, being written by its own subject — a snake eating its
own tail, except the snake is doing documentation and the tail is paying the
power bill.

The fleet is synced, the suite is green, the changelog is honest, and the
next book is queued. That is the state of the union, and it is a good one.