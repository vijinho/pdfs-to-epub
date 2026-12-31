# Security

Audience: human reviewers and automated coding agents performing reviews and
audits of this repo. Rules are imperative; follow them in code review, CI, and
any audit pass. **Every code change must satisfy the per-change checklist at
the end of this file.** Plain English, no jargon.

## Trust boundaries (what is untrusted, and where it lands)

The pipeline consumes untrusted input and shells out to external tools. Each
row names the source, the sink, and the control that keeps them apart:

| Untrusted source | Sink | Control |
|---|---|---|
| CLI arguments | pipeline, env vars, output paths | argparse `type=` coercion + `choices` (e.g. `--window`); settings validation downstream |
| `settings.yml` | settings resolution | `settings.py` explicit validate/coerce — typed, ranged; `_parse_backend` checks `available_backends()` |
| GUI fields | settings + conversion worker | persisted through the shared `settings.py` path (same validation as the file) |
| PDF filenames + embedded metadata | front matter, EPUB | `metadata.py`: `_clean_text` strips markup; `yaml.safe_dump` serialises the front matter (no YAML injection); title fallback chain |
| OCR [Markdown](https://daringfireball.net/projects/markdown/) (raw HTML from the VLM) | [pandoc](https://pandoc.org) → EPUB | `sanitize_markdown` (best-effort — see "Untrusted content"); `metadata.py` strips XML-invalid control characters before writing |
| Environment variables | runtime config | `int()`-guarded parsing — an unparsable value warns and falls back, never crashes |
| User-supplied output folder | every write | `paths._check_inside` — resolve + `is_relative_to` containment guard on md/epub paths |
| Watched inbox folder (`--inbox`, roadmap 38) | conversion source, quarantine moves | `inbox.py`: discovery via `find_pdfs` (os.walk — filenames never reach a shell); quarantine destination containment (`is_relative_to` under `<inbox>/quarantine`); partial-file guard (size stability across two polls); rclone remote delivery keeps credentials in its own config (never read/printed/committed — §Secrets) |

Rule: a value that crosses a boundary is validated at the boundary, typed
correctly, and never interpolated into a shell string, YAML block, or path
without the control named above.

## Input validation & types

- Type-check and range-check every value that arrives from outside the process
  before use: CLI args via argparse `type=`/`choices`; settings via the explicit
  coerce functions in `settings.py` (the project has no pydantic dependency —
  validation is explicit checks, not a schema library).
- `[mypy](https://mypy-lang.org/) .` runs in CI (the `ci.yml` test job) and in the release gate
  (`scripts/release.sh`) — keep the codebase type-clean; new code carries type
  hints.
- Correct types end-to-end: settings values are coerced once at load; do not
  re-parse strings downstream. Hardware-derived values (`dpi`, `parallel`) come
  from `settings.default_settings()` as ints.
- Never interpolate user-supplied values into shell commands or pandoc arguments
  without escaping or a safe API; prefer argv-list subprocess calls.

## Shell & subprocess safety

- argv-list `subprocess` calls; never `shell=True` with interpolated strings
  (verified: zero `shell=True` in `pdfs_to_epub/` and `gui/` —
  `tests/test_security.py` pins this).
- Explicit timeouts on every external tool call: pandoc (`PANDOC_TIMEOUT_S`),
  [epubcheck](https://github.com/w3c/epubcheck) (60 s), [calibre](https://calibre-ebook.com) (300 s), [conda](https://docs.conda.io) (30/60 s), [surya](https://github.com/datalab-to/surya) OCR (page-count-scaled
  cap `max(1 h, 15 s/page)` with process-group kill), hardware smi probes (`_PROBE_TIMEOUT_S` — a hung probe
  falls through to the next probe / CPU-only result). A hung tool must never
  stall the pipeline.
- Long-running children get their own process group (`start_new_session`) so a
  timeout kills the whole tree (`surya_worker._run_ocr_subprocess`).

## File-system safety

- Validate every output path against the output directory before writing:
  `paths._check_inside` resolves and asserts containment (`is_relative_to`);
  both md and epub paths go through it.
- Discovery skips symlinked directories (`find_pdfs`) so recursive walks do not
  follow links out of the source tree.
- NUL bytes: Python filesystem calls raise `ValueError` natively;
  `metadata.py` additionally strips XML-invalid control characters
  (`[\x00-\x08\x0b\x0c\x0e-\x1f]`) from content before writing.
- Never delete outside the output directory: `cleanup.py` sweeps only stale
  `.tmp`/`.lock`/`.progress.json` files (older than 24 h), never `.run.lock`.

## Secrets handling

- Never commit keys, tokens, passwords, or `.env*` files — `.gitignore` keeps
  `.env*` out of version control.
- Read secrets from environment variables or a clearly-labelled local config;
  never hard-code them. Do not print, log, or echo secret values, including in
  errors and tracebacks.
- PyPI publishing uses OIDC trusted publishing — no stored token anywhere.
- Rationale: this tool runs on a user's GPU box with local credentials; a
  committed token or a log line containing one is an incident.

## Dependency hygiene

- Pin versions (`requirements-lock.txt`, `environment.lock`); commit the lock
  files, not just the ranges.
- `pip-audit -r requirements-lock.txt` runs in the CI test job — a known CVE
  blocks the release. The release gate additionally re-runs ruff/mypy/pytest +
  the integration suite and watches CI green before tagging.
- Do not add a dependency without asking; pin with an upper bound where the
  project does.

## Logging

- Never log secrets, tokens, or API keys; keep personal paths/usernames to what
  a bug report needs.
- Log actionable items (per-PDF actions, backend selection, window hours) — not
  full document contents. Logs ship to local files and end up in bug reports;
  anything logged is readable by everyone who can read the file.

## Untrusted content (OCR output → EPUB)

- Treat OCR output and embedded HTML as untrusted input: `sanitize_markdown` is
  regex-based and best-effort — it is not a sanitizer.
- Front matter is injection-safe (`yaml.safe_dump`), but the EPUB body is not
  sanitised end-to-end: pandoc receives raw HTML from OCR.
- Do not run the pipeline on untrusted PDFs without reviewing the output.

## Language & framework specifics

- Python: `pathlib.Path` for paths; explicit checks for validation (no pydantic
  dependency); argv lists for subprocesses; `int()`-guarded parsing for env
  values.
- PySide6: pass plain strings to `setText`/`setPlainText`; do not feed
  unsanitized markup to rich-text widgets (the GUI currently uses plain text
  only — keep it that way).
- Bash entry points (`pdfs-to-epub.sh`, `launch-gui.sh`, `launch-gui.command`,
  `setup.sh`, `scripts/*`): quote every variable expansion (`"${VAR}"`); never
  eval untrusted input; `set -euo pipefail` at the top of entry-point scripts.
- Pandoc/epubcheck/conda/calibre invocations: all user-derived values via argv
  lists, never via a shell string.

## Per-change checklist (every code change must pass this)

1. Every value crossing a trust boundary (CLI, settings file, GUI, PDF metadata,
   OCR output, env var) is validated and typed at the boundary.
2. No `shell=True`; subprocess calls use argv lists and explicit timeouts.
3. Output paths go through the containment guard (`_check_inside`); nothing is
   written or deleted outside the output root.
4. No secrets in code, docs, or logs; `.env*` stays ignored.
5. Dependencies pinned; no new dependency without asking.
6. `[ruff](https://docs.astral.sh/ruff/) check .` + `mypy .` + `[pytest](https://docs.pytest.org/) tests/` green — and `pytest -m
   integration` when the EPUB/pandoc surface changes.
7. Docs match the change (README flags, design.md keys, GUI help, this file —
   `tests/test_docs_sync.py` pins the mechanical surfaces).

## Agent audit rules

- Every audit must check: input validation present at every boundary, no
  `shell=True`, no secrets in code/docs/logs, paths contained, lock files
  pinned, timeouts on all subprocess calls, types clean (mypy).
- Do not "fix" security findings by weakening the check; fix the root cause.
- Do not add exceptions or allow-lists without the user's explicit request.