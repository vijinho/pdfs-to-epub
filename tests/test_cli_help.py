"""CLI help-surface pins (AGENTS.md §Conventions "CLI help surface").

Four drift classes, all mechanically pinned:
1. every long CLI flag carries exactly one single-dash short alias, and
   the aliases are globally unique;
2. the gui_bridge mirror parser carries the identical flag→short mapping;
3. both parsers register options in hyphen-insensitive alphabetical
   order, so --help lists them sorted;
4. help strings describe behaviour only — no internal item references
   (roadmap items, B-numbers).

Mapping rule: first letter of the flag, lowercase then uppercase, else
the next free letter alphabetically. Exhaustion exception: NO_SHORT below.
"""

import ast
import re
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


def _cli_option_order(rel: str) -> list[str]:
    """Source order of the registered long flags (one per add_argument).

    Positionals carry no "--" prefix and drop out; reading source order
    matches what argparse registers — and what --help lists.
    """
    src = (REPO / rel).read_text(encoding="utf-8")
    return re.findall(r'^\s*parser\.add_argument\("(--[\w-]+)"', src, re.MULTILINE)


def _help_strings(rel: str) -> list[tuple[str, str]]:
    """(flag, joined constant text) for every add_argument call.

    Joining all string constants (help fragments, metavars, choices)
    gives the full user-visible surface of each flag.
    """
    tree = ast.parse((REPO / rel).read_text(encoding="utf-8"))
    out: list[tuple[str, str]] = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "add_argument"):
            continue
        flag = next((a.value for a in node.args
                     if isinstance(a, ast.Constant) and isinstance(a.value, str)
                     and a.value.startswith("--")), "?")
        texts = [n.value for n in ast.walk(node)
                 if isinstance(n, ast.Constant) and isinstance(n.value, str)]
        out.append((flag, " ".join(texts)))
    return out


# Flags allowed to carry no short alias. The single-character alias space is
# exhausted: 51 flags hold a-z/A-Z, and the built-in -h help surface holds the
# last free letter. Evicting -h would regress `pdfs-to-epub -h`, so these ride
# long-form instead: --fresh/--no-resume (roadmap 122), --pattern-apply
# (roadmap 102), --undo (roadmap 103), --allow-mount-output (roadmap 133),
# --plain-markdown (roadmap 135), and the whole copy-back block (roadmap 128).
NO_SHORT = {"--fresh", "--pattern-apply", "--undo", "--allow-mount-output",
            "--plain-markdown", "--epub-inline",
            "--copy-back", "--copy-back-layout", "--copy-back-library",
            "--copy-back-map", "--copy-back-marker", "--copy-back-matcher",
            "--copy-back-output", "--copy-back-resolver", "--copy-back-source",
            "--copy-back-stage", "--copy-back-staging"}


def test_every_cli_flag_has_a_unique_short():
    """Every long CLI flag carries exactly one short alias; all unique."""
    shorts = _flag_shorts("pdfs_to_epub/cli.py")
    missing = sorted(f for f, s in shorts.items() if not s and f not in NO_SHORT)
    assert not missing, f"flags without a short alias: {missing}"
    seen: dict[str, str] = {}
    dupes: list[str] = []
    for flag, short in sorted(shorts.items()):
        if not short:
            continue  # documented exception (NO_SHORT) — no uniqueness claim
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


def test_options_are_registered_alphabetically():
    """Both parsers register options in hyphen-insensitive alphabetical order.

    The bridge additionally carries --gui (launcher dispatch, registered
    above the block) — excluded from the ordering check.
    """
    for rel, extra in (("pdfs_to_epub/cli.py", frozenset()),
                       ("pdfs_to_epub/gui_bridge.py", frozenset({"--gui"}))):
        order = [f for f in _cli_option_order(rel) if f not in extra]
        key = [f.lstrip("-").replace("-", "").lower() for f in order]
        assert key == sorted(key), f"{rel}: options not alphabetical: {order}"


def test_help_strings_carry_no_internal_references():
    """Help strings describe behaviour only — no roadmap items or B-numbers.

    The rule keeps the user-facing surface free of internal bookkeeping
    references; the design history lives in docs/dev/design.md, not in
    --help (AGENTS.md §Conventions "CLI help surface").
    """
    pat = re.compile(r"roadmap|\bitems?[- ]?\d+|\bB\d+\b")
    for flag, text in _help_strings("pdfs_to_epub/cli.py"):
        hits = pat.findall(text)
        assert not hits, f"{flag}: internal references in help: {hits}"