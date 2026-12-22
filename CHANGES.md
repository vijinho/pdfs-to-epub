# CHANGES.md — Changes between stable versions

**Author:** Vijay Mahrra — [https://github.com/vijinho](https://github.com/vijinho) — vijay@yoyo.org

This file lists the changes between each stable version of the project.
Each stable version is a commit on the `stable` branch (the "known-good"
snapshot) and is tagged with a semantic version (`vMAJOR.MINOR.PATCH`).
When the `stable` branch is updated, a new section is added here and a new
tag is created.

Versioning follows [Semantic Versioning](https://semver.org/):

- **MAJOR** — breaking changes (incompatible CLI/GUI/pipeline behavior)
- **MINOR** — new features, backward compatible
- **PATCH** — bug fixes, backward compatible

## v1.0.2 — tagged v1.0.2 (stable branch) (2026-12-22)

**Changes since v1.0.1 (55b9228):**

- Added `CONTRIBUTING.md` — generic contribution defaults (issues, workflow, style, code of conduct)
- Added standard `.gitattributes` (LF line endings, binary types, linguist markers)
- Linked `CHANGES.md` and `CONTRIBUTING.md` from `README.md` and `AGENTS.md`

## v1.0.1 — b5747a2 (2026-12-22)

**Changes since v1.0.0 (892bc60):**

- Switched versioning from incremental numbers to Semantic Versioning
  (`vMAJOR.MINOR.PATCH`); `CHANGES.md`, `AGENTS.md`, `README.md`, and the
  `DESIGN-*.md` files updated accordingly

## v1.0.0 — 892bc60 (2026-12-22)

**Changes since v0.7.0 (390cf4f):**

- Added `pdfs-to-epub-gui.py` — PySide6 desktop GUI (drag & drop PDFs/folders,
  settings dialog, EPUB pipeline)
- Added `launch-gui.sh` — launches the GUI with the `markerpdf` conda env
- Added `DESIGN-CLI.md`, `DESIGN-COMMON.md`, `DESIGN-GUI.md` — design docs
- Updated `README.md`, `AGENTS.md`, `pdfs-to-epub.sh`, `.gitignore`
- Removed unused `useful-scripts/` helpers (apply_opf.py, find_bad_scans.py,
  fix_dates.py, fix_yaml.py, vision_scan.py, vision_scan-rescan-queue.sh)

## v0.7.0 — 390cf4f (2026-12-22)

**Changes since v0.6.0 (d0ccff9):**

- Added `CHANGES.md` — a structured file listing the changes between each
  stable version
- Added an `AGENTS.md` rule to write to `CHANGES.md` when the `stable`
  branch is updated

## v0.6.0 — d0ccff9 (2026-12-22)

**Changes since v0.5.0 (f5d11da):**

- Added the MIT `LICENSE` file (copyright 2026 Vijay Mahrra)
- Updated `README.md` License section to reference the MIT license

## v0.5.0 — f5d11da (2026-12-22)

**Changes since v0.4.0 (66900ff):**

- Fixed `vision_scan-rescan-queue.sh`: the awk regex did not match log lines
  with leading spaces, so the sort by JPEG count was broken

## v0.4.0 — 66900ff (2026-12-22)

**Changes since v0.3.0 (73d7bd0):**

- Removed the test suite (`tests/run_tests.sh`) and all test references from
  `AGENTS.md` and `README.md`
- Replaced "successful test" with "successful verification" in the git workflow

## v0.3.0 — 73d7bd0 (2026-12-22)

**Changes since v0.2.0 (08e6be2):**

- Added git rules and de facto standards to `AGENTS.md` (branch strategy,
  commit message conventions, one commit per logical step, atomic commits,
  no secrets, no generated files, `.gitignore` in sync, `git status` before
  every commit, no dirty working tree, no history rewriting)
- Added a full "Git workflow" section to `README.md` (branches, how changes
  are managed, commit message conventions, de facto standards)

## v0.2.0 — 08e6be2 (2026-12-22)

**Changes since v0.1.0 (3c4a194):**

- Added a "Git workflow" section to `AGENTS.md` (checkpoint before every
  change, stable branch on successful verification, rollback via `stable`,
  no generated files committed)

## v0.1.0 — 3c4a194 (2026-12-22)

**Initial commit — the whole project:**

- `pdfs-to-epub.sh` — main Bash script (PDF → Markdown → EPUB pipeline)
- `lib/extract_pdf_meta.py` — PDF metadata → YAML front matter helper
- `README.md` — user-facing documentation
- `AGENTS.md` — guidance for coding agents
- `.gitignore` — ignores `output/` and `samples/*.pdf`
