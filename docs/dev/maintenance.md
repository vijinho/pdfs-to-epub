# Maintenance — environment locking and dependency updates

[toc]

Merged 2026-12-29 (docs refactor) from the former `environment-locking.md`
and `dependency-updates.md` — two halves of one workflow: keeping the
external toolchain pinned and known-good, and bumping it deliberately when
it moves.

## Environment locking

The pipeline depends on several external tools (surya_ocr, [pandoc](https://pandoc.org), python3,
[pypdfium2](https://pypdfium2.readthedocs.io), [epubcheck](https://github.com/w3c/epubcheck), [conda](https://docs.conda.io)) that live *outside* the Python environment —
on PATH, in a conda env, or in a system package manager. A `requirements.txt`
can't capture all of that.

`environment.lock` solves this: it's a snapshot of every external dependency
and its expected version, location, and role (required vs. optional).

### Commands

Four flags of the main script — `--lock` combines with the others; when
several action flags are given together, `--snapshot` takes precedence:

| Flag | What it does | Exit codes |
|---|---|---|
| `--snapshot` | Records the current environment into the lockfile and exits. | 0 = recorded; 2 = probe/write failure |
| `--verify` | Diffs the live environment against the lockfile. | 0 = match, 1 = required drift, 2 = optional-only drift |
| `--verify-restore` | Prints exact reinstall commands for any drifting tools. Never modifies anything. Refuses to run mid-conversion. | 0 = restore commands printed; 1 = refused mid-conversion; 2 = lockfile missing/unreadable |
| `--lock PATH` | Override the default lockfile location (`<repo root>/environment.lock`). | — |

### When to use each

#### `--snapshot`

Run this **once**, on a machine you've confirmed works end-to-end. It inspects
every declared tool, records its version and resolved path, and writes
`environment.lock`.

```bash
./pdfs-to-epub.sh --snapshot
```

After this, the lockfile is your "known-good" reference. Commit it to the repo.

#### Machine records vs. git pulls

The committed lockfile is the canonical snapshot from the known-good machine.
Re-recording on another machine (`--snapshot` there) makes the file dirty and
blocks `git pull --ff-only` whenever upstream also changed it. On a
non-snapshot machine: restore the committed snapshot before pulling
(`git checkout -- environment.lock`), pull, then re-record locally if the
machine's own facts matter — and keep that re-record uncommitted (the
2026-12-28 CUDA-laptop/Mac mini pattern).

#### `--verify`

Run this **before a batch job** or in **CI** as a pre-flight check. It compares
what's actually installed against the lockfile and reports drift.

```bash
./pdfs-to-epub.sh --verify
echo $?   # 0 = clean, 1 = required tool missing/changed, 2 = optional-only
```

In CI you can gate on the exit code:

```yaml
- name: Verify environment
  run: ./pdfs-to-epub.sh --verify
```

A non-zero exit fails the job and tells you *which* tool drifted.

#### `--verify-restore`

When `--verify` reports drift, this prints the exact shell commands to restore
each drifted tool to its locked state. It is **read-only** — it never runs
anything itself. It also refuses to execute if a conversion is already in
progress, to avoid interfering with a live job.

```bash
./pdfs-to-epub.sh --verify-restore
# Example output:
#   [DRIFT] surya_ocr 1.0.2 → 1.1.0
#     → pip install --target /opt/tools surya-ocr==1.0.2
#   [DRIFT] pandoc not found
#     → conda install -c conda-forge pandoc==3.1.3
```

Copy-paste and run the printed commands to restore.

#### `--lock PATH`

Point at a different lockfile if you maintain separate profiles (e.g. a GPU
workstation vs. a CPU-only laptop):

```bash
./pdfs-to-epub.sh --lock environment.gpu.lock --verify
```

### Recommended workflow

```
┌─────────────────────────────────────────────────────────────────┐
│  One-time setup (on a known-good machine)                       │
│                                                                 │
│    ./pdfs-to-epub.sh --snapshot                                 │
│    git add environment.lock && git commit                       │
└─────────────────────────────────────────────────────────────────┘

┌─────────────────────────────────────────────────────────────────┐
│  Before every batch run / in CI                                 │
│                                                                 │
│    ./pdfs-to-epub.sh --verify                                   │
│    # exit 0 → proceed                                            │
│    # exit 1 → run --verify-restore, fix, re-verify              │
│    # exit 2 → optional; proceed with reduced features           │
└─────────────────────────────────────────────────────────────────┘
```

### How it differs from a lockfile you already know

| Concept | `requirements.txt` / `uv.lock` | `environment.lock` |
|---|---|---|
| Scope | Python packages | System tools, conda envs, PATH binaries |
| Install mechanism | `pip` / `uv` | conda, apt, brew, manual binary |
| Captures | Version + hash | Version + resolved path + required/optional role |
| Restores via | `pip install -r …` | Human-readable shell commands (printed, not auto-run) |

The two are complementary: `uv.lock` pins the Python side, `environment.lock`
pins everything else the pipeline shells out to.

### Updating these dependencies

See [Updating dependencies](#updating-dependencies) below for the
version-bump workflow: order of operations, what breakage looks like in this
pipeline, the verification gate, and rollback.

## Updating dependencies

How to bump the external packages this pipeline shells out to, and what to do
when one breaks things. The lockfile (`environment.lock`) and the Python pin
(`requirements-lock.txt`) are the *known-good* reference — update them
deliberately, never by accident.

### Survey before you bump

Run the survey script first — it reads the current pins (`requirements.in` +
`environment.lock`), queries PyPI and the [GitHub](https://github.com) releases API, and reports
which groups actually need a bump:

```bash
.venv/bin/python scripts/check-latest-deps.py        # table; exit 0 current / 1 newer / 2 probes failed
.venv/bin/python scripts/check-latest-deps.py --json # machine-readable
```

Most pins are usually already current — the survey scopes the work, and the
table is worth pasting into the commit message so the "already current"
verdicts stay auditable. Exit 2 means nothing probed (network/API failure) —
retry before trusting 0/1. Underlying sources, for manual checks:

```bash
# pip packages (PyPI JSON API)
curl -s https://pypi.org/pypi/<package>/json | python3 -c "import json,sys; print(json.load(sys.stdin)['info']['version'])"
# pandoc / epubcheck (GitHub releases API)
curl -s https://api.github.com/repos/jgm/pandoc/releases/latest | python3 -c "import json,sys; print(json.load(sys.stdin)['tag_name'])"
```

The script checks upstream releases only. Distro packages can lag upstream
(2026-12-28: Arch carried `pandoc-cli` 3.11 while upstream was 3.15) — check
the package repo too (`pacman -Si` / `apt-cache policy`) before assuming the
system tool is current.

### Order of operations

Bump in dependency order, one group at a time, testing between groups:

1. **surya-ocr + llama-server (conda env `pdfs-to-epub`)** — OCR is the upstream stage;
   everything downstream ([markdown](https://daringfireball.net/projects/markdown/) → EPUB) depends on its output schema.
   Bump this first and alone, and treat llama-server as part of the same group
   ([Surya](https://github.com/datalab-to/surya) 2.5 drives it).
2. **pypdfium2** — page rendering / metadata extraction. Independent of surya,
   but pypdfium2 5.x changed render defaults; bump separately.
3. **[PySide6](https://www.riverbankcomputing.com/software/pyside/)** — GUI only; bump last (the pytest-qt widget tests run headless, so the gate covers GUI API drift).
4. **pandoc / epubcheck** (system binaries, not pip) — bump only after the
   Python side is green, since they consume the markdown+front-matter the
   Python stages emit. When the distro package lags upstream, install the
   official release tarball into `~/.local/bin` (it shadows the system binary
   on PATH) and re-snapshot `environment.lock` from the updated machine.
5. **[PyYAML](https://pyyaml.org)** — trivial; fold into any group other than a surya bump.

One group per commit. If a bump fails the gate, revert and go down the list —
don't stack changes to diagnose the real culprit.

**Run the gate on unmodified `main` first** (B32 lesson, 2026-12-28): the
round-trip's epubcheck step failed on a defect that predated any bump (U+FFFE
in OCR output) and looked like a pypdfium2 regression. A baseline run — plus a
look at BUGS.md — separates "the bump broke it" from "it was already broken".

### What breakage looks like here

| Package | Failure mode | Where it shows |
|---|---|---|
| surya-ocr | Output schema change (block `polyg`/`points` shape, page/block ordering) | `pipeline.py` OCR stage → markdown is empty/garbled; `test_surya_parsing.py` fails |
| pypdfium2 | Render/metadata API drift | Cover extraction, `extract_pdf_meta` → metadata front matter missing or wrong |
| pandoc | Front-matter parser changes (YAML scalars, `--from markdown` defaults) | EPUB builds but metadata/TOC is wrong; `epub.py` front-matter cleaning misses new phrasing |
| epubcheck | Stricter validation | `epubcheck` fails on an EPUB that built fine — usually a real markup bug the old checker let through |
| PySide6 | GUI API/behavior drift (Qt6.x) | GUI launch/worker stalls; run the pytest-qt widget tests (`[pytest](https://docs.pytest.org/) tests/test_gui_widgets.py`) |

### Verification gate (run after every group, not just the final one)

```bash
# 1. Full test suite (integration tests are opt-in and need GPU/real surya)
pytest -m "not integration" -q

# 2. Sample PDF → EPUB round-trip. samples/ holds flat PDFs and the CLI takes
#    a source directory — stage one small PDF into a scratch dir first:
mkdir -p /tmp/rt-check && cp samples/<smallest>.pdf /tmp/rt-check/
./pdfs-to-epub.sh /tmp/rt-check output/tmp-check

# 3. Check the result (not a byte-diff — eyeball TOC/metadata/cover,
#    and run epubcheck):
epubcheck output/tmp-check/<stem>.epub
```

On remote machines over ssh, non-interactive shells do not source `.bashrc`,
so `~/.local/bin` (where a manually installed pandoc lives) is missing from
PATH and `--verify` reports a false pandoc drift — prefix the remote command
with `export PATH="$HOME/.local/bin:$PATH"`.

Expected: tests green, round-trip produces a valid EPUB with correct
front matter/TOC/cover, epubcheck clean.

### Rollback

```bash
git checkout -- requirements-lock.txt requirements.in environment.lock
source <conda env>/bin/activate  # or: conda activate pdfs-to-epub
pip install -r requirements-lock.txt
conda install -c conda-forge surya-ocr==<previous version>   # if surya was bumped
./pdfs-to-epub.sh --verify     # confirm environment is clean
pytest -m "not integration" -q
```

`--verify` should report the environment back to the locked state before you
call it done.

### After a successful bump

- Edit `requirements.in` (the only hand-edited pin file), regenerate
  `requirements-lock.txt` with pip-compile, and commit both. pip-compile ships
  with `pip-tools`, which is not in the test venv by default — install it
  first: `.venv/bin/python -m pip install pip-tools`.
- Re-snapshot `environment.lock` on the now-known-good machine:
  `./pdfs-to-epub.sh --snapshot`. The shim execs the conda env python without
  activating it; the snapshot probe derives the env name and the `surya_ocr`
  path from `sys.executable`, so no manual `conda activate` is needed (B33).
  Running the CLI *directly* with the system python (not via the shim) records
  `conda_env: null` — activate the env first in that case.
- Commit the lockfile together with the code changes that adapt to the new
  schema.