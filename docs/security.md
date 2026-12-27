# Security

Audience: human reviewers and automated coding agents performing a security audit of this repo.
Rules are imperative; follow them in code review, CI, and any audit pass. Plain English, no jargon.

## Input validation & escaping

- Type-check and range-check every value that arrives from outside the process (CLI args, `settings.yml`, GUI fields, filenames, OCR output) before use.
- Never interpolate user-supplied values into shell commands, SQL, HTML, or pandoc arguments without escaping or a safe API. Prefer argv-list subprocess calls (no `shell=True`).
- Validate PDF/EPUB filenames and paths; reject anything containing `..`, absolute paths, or NUL bytes.
- Rationale: the pipeline consumes untrusted input (scanned PDFs, OCR output) and shells out to pandoc/epubcheck — a single unvalidated string becomes a shell injection or path traversal.

## Secrets handling

- Never commit keys, tokens, passwords, or `.env*` files. The repo's `.gitignore` must keep `.env*`, credentials and model-weight bundles out of version control.
- Read secrets from environment variables or a clearly-labeled local config; never hard-code them.
- Do not print, log, or echo secret values, including errors and tracebacks (`exc_info` captures included).
- Rationale: this tool runs on a user's GPU box with local credentials; a committed token or a log line with a token is an incident.

## File-system safety

- Validate every output path against the configured output directory before writing; resolve with `Path.resolve()` and assert it stays under the intended root.
- Never follow symlinks outside the output root; reject or refuse-to-create paths that escape it.
- Do not delete files outside the output directory, ever (cleanup modules included).
- Rationale: the pipeline writes EPUB/Markdown and `.progress.json` into user-supplied folders; a traversal bug here deletes or overwrites the user's library.

## Dependency hygiene

- Pin versions (`requirements-lock.txt`, `environment.lock`); commit the lock file, not just the ranges.
- Audit transitive dependencies (`pip-audit` / `uv pip` audit / `safety`) in CI or before a release; a known CVE blocks the release.
- Do not add a dependency without asking; pin with an upper bound where the project does.
- Rationale: OCR + PySide6 + pandoc stack is large; transitive CVEs in `wheel`/`pypdf`/`pypdfium2`-style libs are the realistic exposure.

## Logging

- Never log secrets, tokens, API keys, or personal paths/usernames; strip them from format strings and `logger.debug` calls.
- Log only actionable items (per-PDF actions, backend selection, window hours) — not full document contents.
- Rationale: logs ship to local files and can end up in bug reports; anything logged is readable by everyone who can read the file.

## Process / subprocess safety

- Use argv-list `subprocess` calls; never `shell=True` with interpolated strings.
- Set explicit timeouts on external tool calls (pandoc, epubcheck, conda, llama-server); kill hung processes.
- Rationale: all external invocations (pandoc, epubcheck, conda activation, llama.cpp) are untrusted-adjacent; a missing timeout or a shell string turns a slow/hung tool into a stalled pipeline or an injection.

## OCR / untrusted-content handling

- Treat OCR output and embedded HTML as untrusted input: `sanitize_markdown` is regex-based and best-effort; do not assume it is a sanitizer.
- Do not run the pipeline on untrusted PDFs without reviewing output; the EPUB is not sanitized end-to-end.
- Rationale: pandoc is passed raw HTML from OCR — a malicious scan can inject markup that lands in the EPUB.

## Language & framework specifics (Python + PySide6 + Bash + pandoc)

- Python: use `pathlib.Path` for paths; validate with `pydantic`/explicit checks rather than `try/except` control flow.
- PySide6: do not pass unsanitized strings to `QLabel.setText`/HTML widgets; use `setText`/`setPlainText` or escape.
- Bash (`pdfs-to-epub.sh`, `launch-gui.sh`, `setup.sh`, `scripts/*`): quote every variable expansion (`"${VAR}"`); never eval untrusted input; use `set -euo pipefail`.
- Pandoc/epubcheck invocations: pass all user-derived values via argv list, never via `shell=True`.

## Agent audit rules

- Every audit must check: input validation present, no shell=True, no secrets in code/docs/logs, paths validated, lock files pinned, timeouts on subprocesses.
- Do not "fix" security findings by weakening the check; fix the root cause.
- Do not add exceptions or allow-lists without the user's explicit request.
