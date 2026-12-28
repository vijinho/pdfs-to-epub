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


def _read(rel: str) -> str:
    """Return a repo file's text (UTF-8)."""
    return (REPO / rel).read_text(encoding="utf-8")


def test_cli_flags_documented_in_readme():
    """Every long --flag defined in cli.py appears in README.md (B20 class)."""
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
    missing = sorted(f for f in flags if f not in readme)
    assert not missing, f"README.md is missing flags: {missing}"


def test_settings_keys_documented_in_design():
    """Every settings.DEFAULTS key appears in design.md's key list (B16 class)."""
    from pdfs_to_epub.settings import DEFAULTS

    text = _read("docs/design.md")
    m = re.search(r"\*\*Full key list for `settings\.yml`:\*\*(.*?)(?:\n\s*\n)",
                  text, re.DOTALL)
    assert m, "docs/design.md: no 'Full key list' paragraph found"
    missing = sorted(k for k in DEFAULTS if k not in m.group(1))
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


def test_gui_help_lists_settings_surface():
    """The GUI help text names the full settings surface (B22 class)."""
    src = _read("gui/app.py")
    seg = src[src.index("def _show_help"):src.index("def _yaml_path")]
    terms = ("running hours", "parallel workers", "DPI", "output folder",
             "language", "OCR backend", "keep-markdown", "preserve-folders",
             "benchmark-history", "calibre", "strict-epub", "fonts", "theme", "logs")
    missing = [t for t in terms if t not in seg]
    assert not missing, f"GUI help is missing settings terms: {missing}"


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