"""Security guards: mechanical rules from docs/dev/security.md that must never drift.

Hermetic — inspects production sources and the CI workflow only. Complements
tests/test_docs_sync.py (docs drift) with the security invariants.
"""

from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PY_DIRS = ("pdfs_to_epub", "gui")


def _py_sources() -> list[tuple[Path, str]]:
    """Return (path, text) for every production Python source under PY_DIRS."""
    out: list[tuple[Path, str]] = []
    for d in PY_DIRS:
        for p in sorted((REPO / d).rglob("*.py")):
            if "__pycache__" in p.parts:
                continue
            out.append((p, p.read_text(encoding="utf-8")))
    return out


def test_no_shell_true_in_subprocess_calls():
    """No production subprocess call uses shell=True (argv lists only)."""
    offenders = [str(p.relative_to(REPO)) for p, text in _py_sources()
                 if "shell=True" in text]
    assert not offenders, f"shell=True found in: {offenders}"


def test_yaml_load_uses_safe_loader():
    """YAML is parsed with safe_load only — no bare yaml.load() anywhere.

    The check matches the literal 'yaml.load(' — 'yaml.safe_load(' does not
    contain that substring, so safe usage passes.
    """
    offenders: list[str] = []
    for p, text in _py_sources():
        if "yaml.load(" in text:
            offenders.append(str(p.relative_to(REPO)))
    assert not offenders, f"bare yaml.load() found in: {offenders}"


def test_ci_runs_type_and_dependency_gates():
    """The CI test job runs mypy + pip-audit (type + dependency hygiene gates)."""
    ci = (REPO / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    test_job = ci[ci.index("  test:"):]
    assert "mypy ." in test_job, "CI test job lost the mypy gate"
    assert "pip-audit" in test_job, "CI test job lost the pip-audit gate"