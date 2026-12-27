# Updating Dependencies

How to bump the external packages this pipeline shells out to, and what to do
when one breaks things. The lockfile (`environment.lock`) and the Python pin
(`requirements-lock.txt`) are the *known-good* reference — update them
deliberately, never by accident.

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
   Python stages emit.
5. **PyYAML** — trivial; fold into any group other than a surya bump.

One group per commit. If a bump fails the gate, revert and go down the list —
don't stack changes to diagnose the real culprit.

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

# 2. Sample PDF → EPUB round-trip (use a real sample, not a fixture)
./pdfs-to-epub.sh samples/<dir-with-one-small-pdf> output/tmp-check

# 3. Check the result (not a byte-diff — eyeball TOC/metadata/cover,
#    and run epubcheck):
epubcheck output/tmp-check/<stem>.epub
```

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
  `requirements-lock.txt` with pip-compile, and commit both.
- Re-snapshot `environment.lock` on the now-known-good machine:
  `./pdfs-to-epub.sh --snapshot`.
- Commit the lockfile together with the code changes that adapt to the new
  schema.
