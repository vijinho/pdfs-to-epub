"""Repo-hygiene gate — the repo is product-only (AGENTS.md §Repo hygiene).

Every tracked file is scanned for personal-setup tokens: hostnames, personal
absolute paths, the fleet machine-id value, and the example book titles that
once stood in for machine classes. The sanctioned exceptions (machine record,
measurement data, the case-study guide, the machine-id evidence line) are
pinned below, so a future leak fails the suite instead of waiting for a
later audit — the same rule as the docs-sync pin (AGENTS.md §Conventions).
"""

import re
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

#: Word-boundary tokens, matched case-sensitively — hostnames are lowercase
#: single words, so hardware product names ("Ryzen", "M1 Pro") never false-hit.
_WORD_TOKENS: tuple[str, ...] = (
    "k12",
    "macmini",
    "m1pro",
    "ryzen",
    "8dcf020e",
    "samisdat",
    "Gulag",
    "JHR",
    "Montanus",
    "Fomenko",
)

#: Literal tokens — personal absolute paths and example book titles.
_LITERAL_TOKENS: tuple[str, ...] = (
    "/home/vijay",
    "/Users/vijay",
    "/Volumes/m1ssd",
    "Death Object",
    "Egyptian Grammar",
    "New Germany",
)

#: Whole-file exceptions — machine record, measurement data, sanctioned
#: case study (AGENTS.md §Repo hygiene: facts stay, setup goes).
_SKIP_FILES: frozenset[str] = frozenset({
    "environment.lock",
    "benchmarks/history.jsonl",
    "docs/user/large-library-guide.md",
})

#: Per-token file exceptions.
_TOKEN_EXCEPTIONS: dict[str, frozenset[str]] = {
    "8dcf020e": frozenset({"docs/dev/testing.md"}),  # machine-id evidence line
}


def _tracked_files() -> list[str]:
    """Tracked file paths relative to the repo root; empty with no git checkout."""
    proc = subprocess.run(
        ["git", "ls-files"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        return []
    return proc.stdout.splitlines()


def test_no_personal_setup_tokens() -> None:
    """Tracked files carry no personal-setup tokens outside sanctioned files."""
    self_rel = str(Path(__file__).relative_to(REPO_ROOT))
    leaks: list[str] = []
    for rel in _tracked_files():
        if rel in _SKIP_FILES or rel == self_rel:
            continue
        path = REPO_ROOT / rel
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue  # binary asset — no text tokens
        for token in _WORD_TOKENS:
            if rel in _TOKEN_EXCEPTIONS.get(token, frozenset()):
                continue
            if re.search(rf"\b{re.escape(token)}\b", text):
                leaks.append(f"{rel}: {token}")
        for token in _LITERAL_TOKENS:
            if token in text:
                leaks.append(f"{rel}: {token}")
    assert not leaks, "personal-setup tokens found:\n" + "\n".join(leaks)