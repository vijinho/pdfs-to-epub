#!/usr/bin/env python3
"""check-latest-deps.py — report which pinned dependencies have a newer upstream release.

Reads the current pins from the two hand-maintained sources — requirements.in
(pip group) and environment.lock (surya-ocr / pandoc / epubcheck) — queries
PyPI and the GitHub releases API, and prints a survey table. Read-only: never
installs or rewrites anything. This is step 0 of docs/dev/maintenance.md §Updating dependencies —
run it before bumping so only genuinely outdated groups get touched.

Usage:
    .venv/bin/python scripts/check-latest-deps.py     # human-readable table
    .venv/bin/python scripts/check-latest-deps.py --json

Exit codes:
    0  every probed dependency is already at its latest version
    1  at least one newer upstream release exists
    2  no probe succeeded at all (network/API failure — retry before trusting 0/1)
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

#: PyPI JSON API — info.version is the latest release.
PYPI_URL = "https://pypi.org/pypi/{package}/json"
#: GitHub releases API — tag_name is the latest release tag (may carry a 'v').
GITHUB_URL = "https://api.github.com/repos/{repo}/releases/latest"

#: GitHub repos for the system-binary tools pinned in environment.lock.
GITHUB_REPOS = {"pandoc": "jgm/pandoc", "epubcheck": "w3c/epubcheck"}
#: Tools read from environment.lock, mapped to their upstream source.
LOCK_TOOLS = {"surya_ocr": "pypi:surya-ocr", "pandoc": "gh:jgm/pandoc",
              "epubcheck": "gh:w3c/epubcheck"}


def http_json(url: str) -> dict:
    """GET a URL and parse its JSON body; raises on transport or parse errors."""
    # A UA header keeps the GitHub API from rejecting the default urllib agent.
    req = urllib.request.Request(url, headers={"User-Agent": "pdfs-to-epub-dep-check"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def latest_pypi(package: str) -> str | None:
    """Latest release version of a PyPI package; None when the probe fails."""
    try:
        return str(http_json(PYPI_URL.format(package=package))["info"]["version"])
    except Exception:
        return None


def latest_github(repo: str) -> str | None:
    """Latest release tag of a GitHub repo (leading 'v' stripped); None on failure."""
    try:
        tag = str(http_json(GITHUB_URL.format(repo=repo))["tag_name"])
        return tag.removeprefix("v")
    except Exception:
        return None


def current_pins(req_path: Path, lock_path: Path) -> dict:
    """Current pins as {name: version} from requirements.in and environment.lock.

    requirements.in carries the pip group ('Name==version' lines); the lockfile
    snapshot carries the conda/system tools (surya_ocr, pandoc, epubcheck).
    """
    import yaml  # deferred: the parse helpers stay importable without PyYAML

    pins: dict[str, str] = {}
    for line in req_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "==" not in line:
            continue
        name, _, version = line.partition("==")
        pins[name.strip()] = version.strip()
    lock = yaml.safe_load(lock_path.read_text(encoding="utf-8")) or {}
    for tool in LOCK_TOOLS:
        entry = lock.get(tool)
        if isinstance(entry, dict) and entry.get("version") is not None:
            pins[tool] = str(entry["version"])
    return pins


def _latest_for(name: str) -> str | None:
    """Latest upstream version for one dependency by its pin-file name."""
    source = LOCK_TOOLS.get(name)
    if source is None:
        return latest_pypi(name)  # requirements.in pins are all PyPI packages
    kind, ref = source.split(":", 1)
    return latest_github(ref) if kind == "gh" else latest_pypi(ref)


def _version_key(version: str) -> tuple:
    """Numeric-prefix tuple of a version for ordered comparison ("6.12.1.140" → (6,12,1,140)).

    Stops at the first non-numeric component, so prerelease suffixes ("6.12.1rc1")
    compare on their release numbers — enough to order real-world pins; the
    report only needs a direction, not exact semantics.
    """
    key = []
    for part in re.split(r"[.\-+]", version):
        if not part.isdigit():
            break
        key.append(int(part))
    return tuple(key)


def survey(req_path: Path, lock_path: Path) -> list[dict]:
    """Probe every pinned dependency; return [{name, current, latest, status}].

    status is "current", "newer available", "pinned ahead" (the pin is newer
    than upstream — e.g. after a rollback), or "unknown" (probe failed).
    Ordering uses numeric-prefix comparison; deciding whether to act on a
    finding is docs/dev/maintenance.md §Updating dependencies.
    """
    rows: list[dict] = []
    for name, current in sorted(current_pins(req_path, lock_path).items()):
        latest = _latest_for(name)
        if latest is None:
            status = "unknown"
        elif latest == current:
            status = "current"
        elif _version_key(latest) > _version_key(current):
            status = "newer available"
        elif _version_key(latest) < _version_key(current):
            status = "pinned ahead"
        else:
            # Equal numeric prefixes but different spellings (e.g. a build
            # suffix) — still a difference worth flagging.
            status = "newer available"
        rows.append({"name": name, "current": current, "latest": latest, "status": status})
    return rows


def _print_table(rows: list[dict]) -> None:
    """Print the human-readable survey table."""
    name_w = max(len(r["name"]) for r in rows) if rows else 4
    print(f"{'dependency':<{name_w}}  current   latest    status")
    for r in rows:
        latest = r["latest"] or "?"
        print(f"{r['name']:<{name_w}}  {r['current']:<9}  {latest:<9}  {r['status']}")


def main(argv: list[str] | None = None) -> int:
    """CLI entry point: survey the pinned dependencies and report; returns the exit code."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--req", type=Path, default=REPO_ROOT / "requirements.in")
    parser.add_argument("--lock", type=Path, default=REPO_ROOT / "environment.lock")
    args = parser.parse_args(argv)

    rows = survey(args.req, args.lock)
    probed = [r for r in rows if r["status"] != "unknown"]
    outdated = [r for r in rows if r["status"] == "newer available"]

    if args.json:
        print(json.dumps(rows, indent=2))
    else:
        _print_table(rows)
        for r in outdated:
            print(f"# {r['name']}: {r['current']} -> {r['latest']}")

    # Exit 2 only when nothing probed at all — partial failures stay visible in
    # the table as "unknown" but must not mask a real "newer available" verdict.
    if not probed:
        return 2
    return 1 if outdated else 0


if __name__ == "__main__":
    sys.exit(main())