# Updating Dependencies

How to bump the external packages this pipeline shells out to, and what to do
when one breaks things. The lockfile (`environment.lock`) and the Python pin
(`requirements-lock.txt`) are the *known-good* reference — update them
deliberately, never by accident.

## Survey before you bump

Run the survey script first — it reads the current pins (`requirements.in` +
`environment.lock`), queries PyPI and the GitHub releases API, and reports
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

## Order of operations

Bump in dependency order, one group at a time, testing between groups:

1. **surya-ocr + llama-server (conda env `pdfs-to-epub`)** — OCR is the upstream stage;
   everything downstream (markdown → EPUB) depends on its output schema.
   Bump this first and alone, and treat llama-server as part of the same group
   (Surya 2.5 drives it).
2. **pypdfium2** — page rendering / metadata extraction. Independent of surya,
   but pypdfium2 5.x changed render defaults; bump separately.
3. **PySide6** — GUI only; bump last (the pytest-qt widget tests run headless, so the gate covers GUI API drift).
4. **pandoc / epubcheck** (system binaries, not pip) — bump only after the
   Python side is green, since they consume the markdown+front-matter the
   Python stages emit. When the distro package lags upstream, install the
   official release tarball into `~/.local/bin` (it shadows the system binary
   on PATH) and re-snapshot `environment.lock` from the updated machine.
5. **PyYAML** — trivial; fold into any group other than a surya bump.

One group per commit. If a bump fails the gate, revert and go down the list —
don't stack changes to diagnose the real culprit.

**Run the gate on unmodified `main` first** (B32 lesson, 2026-12-28): the
round-trip's epubcheck step failed on a defect that predated any bump (U+FFFE
in OCR output) and looked like a pypdfium2 regression. A baseline run — plus a
look at BUGS.md — separates "the bump broke it" from "it was already broken".

## What breakage looks like here

| Package | Failure mode | Where it shows |
|---|---|---|
| surya-ocr | Output schema change (block `polyg`/`points` shape, page/block ordering) | `pipeline.py` OCR stage → markdown is empty/garbled; `test_surya_parsing.py` fails |
| pypdfium2 | Render/metadata API drift | Cover extraction, `extract_pdf_meta` → metadata front matter missing or wrong |
| pandoc | Front-matter parser changes (YAML scalars, `--from markdown` defaults) | EPUB builds but metadata/TOC is wrong; `epub.py` front-matter cleaning misses new phrasing |
| epubcheck | Stricter validation | `epubcheck` fails on an EPUB that built fine — usually a real markup bug the old checker let through |
| PySide6 | GUI API/behavior drift (Qt6.x) | GUI launch/worker stalls; run the pytest-qt widget tests (`pytest tests/test_gui_widgets.py`) |

## Verification gate (run after every group, not just the final one)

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

## Rollback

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

## After a successful bump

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
