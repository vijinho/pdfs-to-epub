"""CLI help-surface pins: short options exist, are unique, and mirror.

Every long CLI flag carries exactly one single-dash short alias and the
aliases are globally unique; the gui_bridge mirror parser carries the
identical flag→short mapping (its docstring claims the mirror — drift fails
here instead of waiting for a later audit). Mapping rule (AGENTS.md
§Conventions "CLI help surface"): first letter of the flag, lowercase then
uppercase, else the next free letter alphabetically.
"""

import ast
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def _flag_shorts(rel: str) -> dict[str, str]:
    """Map each long flag of a parser module to its single-dash short alias.

    Walks every ``add_argument`` call: the primary flag is the first
    ``--`` string; further ``--`` strings are aliases (``--backend``) and
    ``-`` strings are short aliases. Flags without a short alias map to
    ``""`` so callers can assert the surface is complete. Positionals are
    skipped.
    """
    tree = ast.parse((REPO / rel).read_text(encoding="utf-8"))
    out: dict[str, str] = {}
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "add_argument"):
            continue
        strs = [a.value for a in node.args
                if isinstance(a, ast.Constant) and isinstance(a.value, str)
                and a.value.startswith("-")]
        longs = [s for s in strs if s.startswith("--")]
        shorts = [s for s in strs if s.startswith("-") and not s.startswith("--")]
        if not longs:
            continue  # positional argument
        primary = longs[0]
        if primary in out:
            continue  # alias line already attributed to its primary flag
        out[primary] = shorts[0] if len(shorts) == 1 else ""
    return out


def test_every_cli_flag_has_a_unique_short():
    """Every long CLI flag carries exactly one short alias; all unique."""
    shorts = _flag_shorts("pdfs_to_epub/cli.py")
    missing = sorted(f for f, s in shorts.items() if not s)
    assert not missing, f"flags without a short alias: {missing}"
    seen: dict[str, str] = {}
    dupes: list[str] = []
    for flag, short in sorted(shorts.items()):
        if short in seen:
            dupes.append(f"{short} ({seen[short]} + {flag})")
        seen[short] = flag
    assert not dupes, f"duplicate short aliases: {dupes}"


def test_gui_bridge_mirror_matches_cli_shorts():
    """The gui_bridge mirror carries the identical flag→short mapping.

    The bridge additionally carries --gui (launcher dispatch, no CLI
    counterpart) — the only allowed bridge-only flag.
    """
    cli = _flag_shorts("pdfs_to_epub/cli.py")
    bridge = _flag_shorts("pdfs_to_epub/gui_bridge.py")
    bridge_only = sorted(set(bridge) - set(cli))
    assert bridge_only == ["--gui"], f"unexpected bridge-only flags: {bridge_only}"
    missing = sorted(k for k in cli if k not in bridge)
    assert not missing, f"bridge is missing CLI flags: {missing}"
    mismatched = sorted(k for k in cli if bridge[k] != cli[k])
    assert not mismatched, f"bridge short mismatch: {mismatched}"