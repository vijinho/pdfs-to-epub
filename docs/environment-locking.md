# Environment Locking

The pipeline depends on several external tools (surya_ocr, pandoc, python3,
pypdfium2, epubcheck, conda) that live *outside* the Python environment —
on PATH, in a conda env, or in a system package manager. A `requirements.txt`
can't capture all of that.

`environment.lock` solves this: it's a snapshot of every external dependency
and its expected version, location, and role (required vs. optional).

## Commands

All four are mutually exclusive flags of the main script:

| Flag | What it does | Exit codes |
|---|---|---|
| `--snapshot` | Records the current environment into the lockfile and exits. | 0 |
| `--verify` | Diffs the live environment against the lockfile. | 0 = match, 1 = required drift, 2 = optional-only drift |
| `--verify-restore` | Prints exact reinstall commands for any drifting tools. Never modifies anything. Refuses to run mid-conversion. | 0 = clean, 1 = drift found |
| `--lock PATH` | Override the default lockfile location (`<repo root>/environment.lock`). | — |

## When to use each

### `--snapshot`

Run this **once**, on a machine you've confirmed works end-to-end. It inspects
every declared tool, records its version and resolved path, and writes
`environment.lock`.

```bash
./pdfs-to-epub.sh --snapshot
```

After this, the lockfile is your "known-good" reference. Commit it to the repo.

### Machine records vs. git pulls

The committed lockfile is the canonical snapshot from the known-good machine.
Re-recording on another machine (`--snapshot` there) makes the file dirty and
blocks `git pull --ff-only` whenever upstream also changed it. On a
non-snapshot machine: restore the committed snapshot before pulling
(`git checkout -- environment.lock`), pull, then re-record locally if the
machine's own facts matter — and keep that re-record uncommitted (the
2026-12-28 k12/macmini pattern).

### `--verify`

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

### `--verify-restore`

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

### `--lock PATH`

Point at a different lockfile if you maintain separate profiles (e.g. a GPU
workstation vs. a CPU-only laptop):

```bash
./pdfs-to-epub.sh --lock environment.gpu.lock --verify
```

## Recommended workflow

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

## How it differs from a lockfile you already know

| Concept | `requirements.txt` / `uv.lock` | `environment.lock` |
|---|---|---|
| Scope | Python packages | System tools, conda envs, PATH binaries |
| Install mechanism | `pip` / `uv` | conda, apt, brew, manual binary |
| Captures | Version + hash | Version + resolved path + required/optional role |
| Restores via | `pip install -r …` | Human-readable shell commands (printed, not auto-run) |

The two are complementary: `uv.lock` pins the Python side, `environment.lock`
pins everything else the pipeline shells out to.

## Updating these dependencies

See [dependency-updates.md](dependency-updates.md) for the version-bump
workflow: order of operations, what breakage looks like in this pipeline,
the verification gate, and rollback.

