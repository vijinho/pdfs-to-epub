"""Real tests for scripts/check-latest-deps.py (survey tool for docs/dev/maintenance.md §Updating dependencies).

The script is loaded by path (it lives outside the package); all HTTP goes
through a monkeypatched http_json, so the suite is hermetic.
"""

import importlib.util
import json
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "check-latest-deps.py"


def _load_module():
    """Load scripts/check-latest-deps.py as a module (spec_from_file_location)."""
    spec = importlib.util.spec_from_file_location("check_latest_deps", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # module body is pure defs + __main__ guard
    return module


@pytest.fixture
def mod(monkeypatch):
    """Fresh module instance with canned upstream data.

    Canned releases: PyYAML 6.0.5 (current), pypdfium2 5.17.0 (newer),
    PySide6 6.12.1 (current), surya-ocr 0.24.1 (current), pandoc 3.15
    (newer vs locked 3.11), epubcheck 5.4.0 (current, tag carries a 'v').
    """
    module = _load_module()

    def fake_http_json(url):
        if "pypi.org" in url:
            package = url.split("/pypi/")[1].split("/json")[0]
            versions = {"PyYAML": "6.0.5", "pypdfium2": "5.17.0",
                        "PySide6": "6.12.1", "surya-ocr": "0.24.1"}
            return {"info": {"version": versions[package]}}
        if "api.github.com" in url:
            repo = url.split("/repos/")[1].split("/releases")[0]
            tags = {"jgm/pandoc": "3.15", "w3c/epubcheck": "v5.4.0"}
            return {"tag_name": tags[repo]}
        raise AssertionError(f"unexpected URL: {url}")

    monkeypatch.setattr(module, "http_json", fake_http_json)
    return module


def _pin_files(tmp_path, lock_tools=None):
    """Write a minimal requirements.in + environment.lock pair; return their paths."""
    req = tmp_path / "requirements.in"
    req.write_text("# comment\nPyYAML==6.0.5\npypdfium2==5.16.1\nPySide6==6.12.1\n")
    lock = tmp_path / "environment.lock"
    tools = lock_tools if lock_tools is not None else {
        "surya_ocr": {"version": "0.24.1"},
        "pandoc": {"version": "3.11"},
        "epubcheck": {"version": "5.4.0"},
    }
    import yaml
    lock.write_text(yaml.safe_dump({"conda_env": "pdfs-to-epub", **tools}))
    return req, lock


def test_survey_flags_outdated_and_current(mod, tmp_path):
    """Survey marks pypdfium2/pandoc newer, the rest current; exit 1."""
    req, lock = _pin_files(tmp_path)
    rows = mod.survey(req, lock)
    by_name = {r["name"]: r for r in rows}
    assert by_name["pypdfium2"]["status"] == "newer available"
    assert by_name["pandoc"]["status"] == "newer available"
    assert by_name["PyYAML"]["status"] == "current"
    assert by_name["PySide6"]["status"] == "current"
    assert by_name["surya_ocr"]["status"] == "current"
    assert by_name["epubcheck"]["status"] == "current"
    assert mod.main(["--req", str(req), "--lock", str(lock)]) == 1


def test_survey_all_current_exit_zero(mod, tmp_path, capsys):
    """All-current survey exits 0 and prints the table."""
    req = tmp_path / "requirements.in"
    req.write_text("PyYAML==6.0.5\n")
    lock = tmp_path / "environment.lock"
    lock.write_text("surya_ocr:\n  version: 0.24.1\n")
    assert mod.main(["--req", str(req), "--lock", str(lock)]) == 0
    assert "current" in capsys.readouterr().out


def test_survey_all_probes_failed_exit_two(mod, tmp_path, monkeypatch):
    """When every probe fails the exit code is 2 (retry before trusting the result)."""
    monkeypatch.setattr(mod, "http_json", lambda url: (_ for _ in ()).throw(OSError("down")))
    req, lock = _pin_files(tmp_path)
    rows = mod.survey(req, lock)
    assert all(r["status"] == "unknown" for r in rows)
    assert mod.main(["--req", str(req), "--lock", str(lock)]) == 2


def test_survey_partial_failure_does_not_mask_outdated(mod, tmp_path, monkeypatch):
    """A failed probe stays 'unknown' but a real 'newer available' still exits 1."""
    # Keep the canned PyPI data, fail GitHub.
    real = mod.http_json

    def mixed(url):
        if "api.github.com" in url:
            raise OSError("github down")
        return real(url)

    monkeypatch.setattr(mod, "http_json", mixed)
    req, lock = _pin_files(tmp_path)
    rows = mod.survey(req, lock)
    by_name = {r["name"]: r for r in rows}
    assert by_name["pandoc"]["status"] == "unknown"
    assert by_name["pypdfium2"]["status"] == "newer available"
    assert mod.main(["--req", str(req), "--lock", str(lock)]) == 1


def test_current_pins_parses_both_sources(mod, tmp_path):
    """current_pins reads '==' lines from requirements.in and versions from the lock."""
    req, lock = _pin_files(tmp_path)
    pins = mod.current_pins(req, lock)
    assert pins["PyYAML"] == "6.0.5"
    assert pins["pypdfium2"] == "5.16.1"
    assert pins["PySide6"] == "6.12.1"
    assert pins["surya_ocr"] == "0.24.1"
    assert pins["pandoc"] == "3.11"
    assert pins["epubcheck"] == "5.4.0"


def test_current_pins_tolerates_missing_lock_tools(mod, tmp_path):
    """A lock without one of the tool sections still yields the remaining pins."""
    req, lock = _pin_files(tmp_path, lock_tools={"pandoc": {"version": "3.11"}})
    pins = mod.current_pins(req, lock)
    assert "surya_ocr" not in pins
    assert pins["pandoc"] == "3.11"


def test_json_output_is_machine_readable(mod, tmp_path, capsys):
    """--json prints the full row list as JSON."""
    req, lock = _pin_files(tmp_path)
    assert mod.main(["--json", "--req", str(req), "--lock", str(lock)]) == 1
    data = json.loads(capsys.readouterr().out)
    assert {r["name"] for r in data} >= {"pypdfium2", "pandoc"}


def test_latest_github_strips_v_prefix(mod, monkeypatch):
    """GitHub tags carrying a 'v' prefix are normalised for comparison."""
    monkeypatch.setattr(mod, "http_json", lambda url: {"tag_name": "v5.4.0"})
    assert mod.latest_github("w3c/epubcheck") == "5.4.0"


def test_real_repo_files_parse(mod):
    """The shipped requirements.in and environment.lock parse into exact pins.

    B80: the old check only asserted each value digit-led (`re.match(r"^\\d",
    v)` — "1abc" passed). The pins are now asserted exactly; a dependency
    bump edits this dict (the versions live in the pin files, which this
    test asserts against). tomli joined the set in B34 — PySide6's py<3.11
    marker dep, pinned unconditionally so the lock installs on every
    supported Python. watchdog joined in roadmap 38 — the inbox watcher's
    arrival detection.
    """
    pins = mod.current_pins(REPO / "requirements.in", REPO / "environment.lock")
    assert pins == {
        "PySide6": "6.12.1",
        "PyYAML": "6.0.5",
        "epubcheck": "5.4.0",
        "pandoc": "3.15",
        "pypdfium2": "5.16.1",
        "surya_ocr": "0.24.1",
        "tomli": "2.5.0",
        "watchdog": "6.0.0",
    }


def test_pinned_ahead_status_and_exit_zero(mod, tmp_path, monkeypatch):
    """A pin newer than upstream reports 'pinned ahead' and exits 0 (not outdated)."""
    import yaml
    req = tmp_path / "requirements.in"
    req.write_text("PySide6==6.13.0\n")  # pin ahead of the canned upstream 6.12.1
    lock = tmp_path / "environment.lock"
    lock.write_text(yaml.safe_dump({"surya_ocr": {"version": "0.24.1"}}))

    def per_package_latest(url):
        # Coarse per-package answers: PySide6 stays behind the pin, surya-ocr current.
        package = url.split("/pypi/")[1].split("/json")[0]
        return {"info": {"version": {"PySide6": "6.12.1", "surya-ocr": "0.24.1"}[package]}}

    monkeypatch.setattr(mod, "http_json", per_package_latest)
    rows = mod.survey(req, lock)
    by_name = {r["name"]: r for r in rows}
    assert by_name["PySide6"]["status"] == "pinned ahead"
    assert by_name["surya_ocr"]["status"] == "current"
    assert mod.main(["--req", str(req), "--lock", str(lock)]) == 0