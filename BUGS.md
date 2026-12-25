# BUGS

Tracked in git — working state here; the durable record of fixes is `CHANGES.md` (`fix: ...` entries). Each bug gets a unique number (B1, B2, ...) under its severity section, numbered globally. Structure mirrors `docs/ROADMAP.md`:

- `- [ ] BN (R/10). <title> — <detail>. Decision (YYYY-MM-DD): <chosen fix>.`
- R = difficulty 1 (easy) .. 10 (hard), estimated at add time.
- Workflow: propose options with a rank, ask the user, record the Decision line.
- Lifecycle: when a fix lands, tick the box and remove the item in the same commit — the durable record is `CHANGES.md`.

Separation from `docs/ROADMAP.md`: BUGS.md = confirmed defects (one per bug, severity sections, B-numbers). ROADMAP.md = improvements/work with no confirmed defect (theme sections); a roadmap item that fixes an existing bug cross-references the B-number and never re-lists the defect. If an item in ROADMAP.md is really a confirmed defect, it belongs in BUGS.md.

## A. Critical

## B. High


## C. Medium


## D. Low

- [ ] B22 (3/10). `.bat` launcher uses cwd-relative path + generic `python` — `launch-gui.bat` (~line 9): `python pdfs-to-epub-gui.py` only works when cwd is the script dir; `python` may not be on PATH. Use `%~dp0` and resolve the env's python. Decision (2026-12-24): %~dp0 prefix + resolve env python (py launcher or markerpdf env).

## E. Not bugs (by design / out of scope)

## F. Documentation inconsistencies (docs vs code)
