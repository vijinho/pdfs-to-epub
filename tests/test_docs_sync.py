"""Docs-sync guards: docs/launchers/help text must match the code.

The 2026-12-28 audit found six stale-doc bugs (B16/B18/B19/B20/B22/B25)
because nothing mechanically pinned docs to code. These tests make drift
fail the suite instead of rotting silently — each test pins one drift
class from that audit, plus the CI-toolchain pin (B26).
"""

import ast
import re
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent


def test_every_doc_is_indexed():
    """Every docs/**/*.md appears in docs/index.md (the canonical doc list).

    The index is the navigation hub and the canonical home of the doc list
    (AGENTS.md §Docs maintenance) — a doc added without an index entry is
    invisible to navigation, so drift fails the suite instead of waiting for
    a later audit. index.md itself is the hub, not a listed doc.
    """
    index = _read("docs/index.md")
    missing = sorted(
        str(p) for p in (REPO / "docs").rglob("*.md")
        if p.name != "index.md" and p.name not in index
    )
    assert not missing, f"docs not listed in docs/index.md: {missing}"


def _read(rel: str) -> str:
    """Return a repo file's text (UTF-8)."""
    return (REPO / rel).read_text(encoding="utf-8")


def _has_whole_token(text: str, token: str) -> bool:
    """True when `token` appears as a whole token in `text` (B76).

    Substring matching lets a short name hide inside a longer one —
    `--v` satisfied by `--verbose`, a key `v` inside `verbose` — so a
    prefix-sharing flag/key could pass undocumented. Hyphens and
    underscores count as name characters: flags and keys contain them,
    and `--strict` must not be satisfied by `--strict-epub`.
    """
    return re.search(
        r"(?<![A-Za-z0-9_-])" + re.escape(token) + r"(?![A-Za-z0-9_-])",
        text,
    ) is not None


def test_cli_flags_documented_in_readme():
    """Every long --flag defined in cli.py appears in README.md (B20 class).

    B76: whole-token matching — a prefix-sharing flag (`--v` vs
    `--verbose`, `--cleanup` vs `--cleanup-dry-run`) must appear as
    itself, not hide inside a longer flag's name.
    """
    tree = ast.parse(_read("pdfs_to_epub/cli.py"))
    flags: set[str] = set()
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "add_argument"):
            for arg in node.args:
                if (isinstance(arg, ast.Constant) and isinstance(arg.value, str)
                        and arg.value.startswith("--")):
                    flags.add(arg.value)
    readme = _read("README.md")
    missing = sorted(f for f in flags if not _has_whole_token(readme, f))
    assert not missing, f"README.md is missing flags: {missing}"


def test_settings_keys_documented_in_design():
    """Every settings.DEFAULTS key appears in design.md's key list (B16 class).

    B76: whole-token matching — a key sharing a prefix with another (`v`
    vs `verbose`) must appear as itself, not hide inside a longer name.
    """
    from pdfs_to_epub.settings import DEFAULTS

    text = _read("docs/dev/design.md")
    m = re.search(r"\*\*Full key list for `settings\.yml`:\*\*(.*?)(?:\n\s*\n)",
                  text, re.DOTALL)
    assert m, "docs/dev/design.md: no 'Full key list' paragraph found"
    missing = sorted(k for k in DEFAULTS if not _has_whole_token(m.group(1), k))
    assert not missing, f"design.md key list is missing: {missing}"


def test_launcher_env_names_match_constants():
    """Launchers resolve the constants.CONDA_ENV env; legacy fallback last (B19 class)."""
    from pdfs_to_epub.constants import CONDA_ENV

    bat = _read("launch-gui.bat")
    m = re.search(r"for %%E in \(([^)]*)\)", bat)
    assert m, "launch-gui.bat: no env-name list found"
    names = m.group(1).split()
    assert CONDA_ENV in names, f"launch-gui.bat does not resolve {CONDA_ENV}: {names}"
    if "surya" in names:
        assert names.index(CONDA_ENV) < names.index("surya"), \
            "legacy surya fallback must come after the CONDA_ENV env"

    envsh = _read("scripts/lib/env.sh")
    m2 = re.search(r'CONDA_ENV="\$\{CONDA_ENV:-([^}]+)\}"', envsh)
    assert m2 and m2.group(1) == CONDA_ENV, \
        f"env.sh CONDA_ENV default != constants.CONDA_ENV ({CONDA_ENV})"


def test_gui_help_points_at_guide_settings_surface():
    """The GUI help points at the user guide; the guide names the settings surface (B22 class).

    B22 pinned the settings surface inside the GUI help text; the help dialog
    was slimmed to an About panel + short usage summary (2026-12-31), so the
    surface lives in docs/user/user-guide.md instead. The drift class moved
    with the text, not away: the GUI help must still point at the guide, and
    the guide must still enumerate the settings surface.
    """
    src = _read("gui/app.py")
    seg = src[src.index("def _show_help"):src.index("def _yaml_path")]
    assert "user-guide.md" in seg, \
        "GUI help no longer points at docs/user/user-guide.md"
    guide = _read("docs/user/user-guide.md")
    terms = ("run-during-hours", "parallel workers", "DPI", "output folder",
             "language", "OCR backend", "intermediary Markdown",
             "preserve folder structure", "benchmark history", "calibre",
             "on-complete", "strict-epub", "Dry run", "fonts", "theme", "logs")
    missing = [t for t in terms if t not in guide]
    assert not missing, f"user guide is missing settings terms: {missing}"


def test_ci_toolchain_matches_environment_lock():
    """CI installs the locked toolchain, not apt drift (B26 class)."""
    lock = yaml.safe_load(_read("environment.lock"))
    ci = _read(".github/workflows/ci.yml")
    conf = ci[ci.index("epub-conformance:"):ci.index("\n  test:")]
    assert "environment.lock" in conf, \
        "epub-conformance job must derive its toolchain from environment.lock"
    assert "apt-get install -y pandoc" not in conf, \
        "epub-conformance apt-installs pandoc — the drift source (B26)"
    ec = set(re.findall(r"epubcheck-(\d+\.\d+\.\d+)\.zip", ci))
    assert ec == {str(lock["epubcheck"]["version"])}, \
        f"epubcheck drift: workflow {ec} vs lock {lock['epubcheck']['version']}"


def test_ci_trigger_surface_matches_git_workflow_doc():
    """ci.yml triggers on main/master pushes + pull_request only — the fact
    git-workflow.md's standing-exception flow rests on: a working-branch push
    registers no CI run, so the PR is the CI mechanism (B16/B19/B20/B22
    class — a trigger change must sync the doc in the same commit)."""
    ci = yaml.safe_load(_read(".github/workflows/ci.yml"))
    on = ci.get(True) if True in ci else ci.get("on")  # YAML 1.1: bare `on:` → True
    assert isinstance(on, dict), "ci.yml has no readable `on:` block"
    push_branches = sorted((on.get("push") or {}).get("branches") or [])
    assert push_branches == ["main", "master"], \
        f"ci.yml push-branch triggers changed: {push_branches}"
    assert "pull_request" in on, "ci.yml lost its pull_request trigger"
    gw = _read("docs/dev/git-workflow.md")
    assert "pull_request" in gw, \
        "git-workflow.md must document the CI trigger surface"


def test_setup_contract_caches_pip():
    """setup-contract restores a pip cache keyed on the dependency surface
    (roadmap 142). The manual run's venv install reuses cached wheels on
    re-runs — an install-only saving; the serial suite still runs in full.
    The pin keeps the cache from being dropped silently."""
    sc = yaml.safe_load(_read(".github/workflows/setup-contract.yml"))
    steps = sc["jobs"]["setup-contract"]["steps"]
    sp = [s for s in steps
          if str(s.get("uses", "")).startswith("actions/setup-python")]
    assert len(sp) == 1, "setup-contract lost its setup-python step"
    with_ = sp[0].get("with") or {}
    assert with_.get("cache") == "pip", "setup-contract lost its pip cache"
    assert with_.get("cache-dependency-path") == "pyproject.toml", \
        "the pip cache key must track the dependency surface"


def test_install_command_documents_suite_extras():
    """README + CONTRIBUTING document an install command the suite can actually run.

    The 2026-12-28 audit found `.[dev]` alone fails collection: the suite needs
    PySide6 (gui tests) and pypdfium2 (page-count probes) too.
    """
    pyproject = _read("pyproject.toml")
    start = pyproject.index("[project.optional-dependencies]")
    end = pyproject.index("\n[", start + 1)
    defined = set(re.findall(r"^(\w+)\s*=\s*\[", pyproject[start:end], re.MULTILINE))
    assert {"dev", "gui", "metadata"} <= defined, \
        f"pyproject.toml lost suite extras: {sorted(defined)}"
    for doc in ("README.md", "CONTRIBUTING.md"):
        cmds = re.findall(r"pip install -e '\.\[([\w,]+)\]'", _read(doc))
        assert cmds, f"{doc}: no `pip install -e '.[...]'` install command"
        assert any({"dev", "gui", "metadata"} <= set(c.split(",")) for c in cmds), \
            f"{doc}: no install command covers dev+gui+metadata " \
            "(the suite needs PySide6 + pypdfium2)"


def test_layout_table_lists_every_test_file():
    """Every tests/test_*.py is named in docs/dev/testing.md; nothing stale is named.

    The 2026-12-28 audit found 14 test files the layout tables never mentioned.
    """
    text = _read("docs/dev/testing.md")
    on_disk = {p.name for p in (REPO / "tests").glob("test_*.py")}
    mentioned = set(re.findall(r"test_\w+\.py", text))
    missing = sorted(on_disk - mentioned)
    assert not missing, f"docs/dev/testing.md does not mention: {missing}"
    stale = sorted(mentioned - on_disk)
    assert not stale, f"docs/dev/testing.md names files that do not exist: {stale}"

def test_cli_only_flags_lists_match_bridge():
    """The settings.md + user-guide.md CLI-only flag lists equal
    gui_bridge.CLI_ONLY_FLAGS exactly.

    The lists are exhaustive by design (no "…" excerpts): adding a CLI-only
    flag without updating both docs fails here instead of waiting for a later
    audit — --layout needed a three-file manual update on 2026-12-28.
    The docs present the list as a bullet run of backticked flags
    (formatting pass 2026-12-29); this extracts that run.
    """
    from pdfs_to_epub import gui_bridge

    expected = {f"--{name.replace('_', '-')}" for name in gui_bridge.CLI_ONLY_FLAGS}
    for doc in ("docs/user/settings.md", "docs/user/user-guide.md"):
        text = _read(doc)
        runs = re.findall(r"CLI-only flags[^`\n]*((?:`--[\w-]+`,?\s*)+)", text)
        assert runs, f"{doc}: no CLI-only flag list found"
        for run in runs:
            found = set(re.findall(r"--[\w-]+", run))
            assert found == expected, \
                f"{doc}: CLI-only list drift — missing {sorted(expected - found)}, " \
                f"extra {sorted(found - expected)}"
