"""Hermetic tests for the environment snapshot/verify facade (B4).

All probes are monkeypatched; no real hardware or subprocess calls.
"""

import sys

import pytest

from pdfs_to_epub import verify
from pdfs_to_epub.verify import (
    load_lock,
    restore_commands,
    verify_environment,
    write_lock,
)


@pytest.fixture
def fake_probes(monkeypatch):
    """Deterministic environment probes (no hardware access)."""
    monkeypatch.setattr(verify, "_pkg_version",
                        lambda name: {"surya-ocr": "0.24.1", "pypdfium2": "4.30.3"}.get(name))
    monkeypatch.setattr(verify, "_which",
                        lambda name: {"surya_ocr": "/opt/conda/envs/pdfs-to-epub/bin/surya_ocr",
                                      "pandoc": "/usr/bin/pandoc",
                                      "epubcheck": "/usr/local/bin/epubcheck"}.get(name))
    monkeypatch.setattr(verify, "_pandoc_version", lambda p: "3.1.11" if p else None)
    monkeypatch.setattr(verify, "_epubcheck_version", lambda p: "5.4.0" if p else None)
    monkeypatch.setenv("CONDA_DEFAULT_ENV", "pdfs-to-epub")

    import pdfs_to_epub.hardware as hw
    monkeypatch.setattr(hw, "detect_gpu_vendor_and_name", lambda: ("nvidia", "RTX 4090"))
    monkeypatch.setattr(hw, "detect_vram_mb", lambda: 24564)


@pytest.fixture
def lock_path(tmp_path):
    """Test helper: lock_path."""
    p = tmp_path / "environment.lock"
    return p


def _live():
    """A live snapshot dict matching the fake lock below."""
    return verify.probe_environment()


def _lock_data():
    """Test helper: _lock_data."""
    return {
        "version": 1,
        "recorded_at": "2026-12-24T00:00:00+00:00",
        "platform": "linux",
        "python": {"version": sys.version.split()[0], "executable": sys.executable},
        "conda_env": "pdfs-to-epub",
        "surya_ocr": {"version": "0.24.1", "surya_ocr": "/opt/conda/envs/pdfs-to-epub/bin/surya_ocr"},
        "pypdfium2": {"version": "4.30.3"},
        "pandoc": {"version": "3.1.11", "path": "/usr/bin/pandoc"},
        "epubcheck": {"version": "5.4.0", "path": "/usr/local/bin/epubcheck"},
        "gpu": {"vendor": "nvidia", "name": "RTX 4090", "vram_mb": 24564},
    }


def test_write_load_roundtrip(lock_path, fake_probes):
    """Tests write load roundtrip."""
    data = verify.probe_environment()
    write_lock(lock_path, data)
    loaded = load_lock(lock_path)
    assert loaded["python"]["version"] == data["python"]["version"]
    assert loaded["conda_env"] == "pdfs-to-epub"
    assert loaded["surya_ocr"]["version"] == "0.24.1"
    assert loaded["gpu"]["vendor"] == "nvidia"


def test_diff_match(lock_path, fake_probes):
    """Tests diff match."""
    data = verify.probe_environment()
    assert verify_environment(data, data)["status"] == "match"


def test_diff_required_drift_python(lock_path, fake_probes):
    """Tests diff required drift python."""
    lock = _lock_data()
    live = _live()
    live["python"]["version"] = "3.9.0"
    out = verify_environment(lock, live)
    assert out["status"] == "drift"
    assert any(m["key"] == "python" and m["kind"] == "required" for m in out["mismatches"])


def test_diff_required_drift_pandoc_missing(lock_path, fake_probes):
    """Tests diff required drift pandoc missing."""
    lock = _lock_data()
    live = _live()
    live["pandoc"] = {"version": None, "path": None}
    out = verify_environment(lock, live)
    assert out["status"] == "drift"


def test_diff_optional_only_partial(lock_path, fake_probes):
    """Tests diff optional only partial."""
    lock = _lock_data()
    live = _live()
    live["epubcheck"] = {"version": None, "path": None}
    out = verify_environment(lock, live)
    assert out["status"] == "partial"
    assert all(m["kind"] == "optional" for m in out["mismatches"])


def test_diff_gpu_mismatch_partial(lock_path, fake_probes):
    """Tests diff gpu mismatch partial."""
    lock = _lock_data()
    live = _live()
    live["gpu"]["name"] = "GTX 1650"
    out = verify_environment(lock, live)
    assert out["status"] == "partial"
    assert any(m["key"] == "gpu" for m in out["mismatches"])


def test_diff_conda_mismatch_partial(lock_path, fake_probes):
    """Tests diff conda mismatch partial."""
    lock = _lock_data()
    live = _live()
    live["conda_env"] = "other-env"
    out = verify_environment(lock, live)
    assert out["status"] == "partial"


def test_restore_commands_contains_pins_no_sudo(lock_path, fake_probes):
    """Tests restore commands contains pins no sudo."""
    lock = _lock_data()
    lines = restore_commands(lock)
    text = "\n".join(lines)
    assert "pip install --upgrade" in text
    assert "surya-ocr==0.24.1" in text
    assert "pypdfium2==4.30.3" in text
    assert "pandoc" in text
    assert "epubcheck" in text
    assert "sudo" not in text.lower()


def test_restore_commands_dispatches_per_platform():
    """macos→brew, windows→winget, linux→apt-get: the pandoc hint matches the platform."""
    # lock dict mirrors the real dependency lock: the shim consumes it to build per-platform hints
    lock = {"pandoc": {"version": "3.1.11"}, "epubcheck": {}, "surya_ocr": {}, "pypdfium2": {}}
    for platform, expected in [("macos", "brew install pandoc"), ("windows", "winget install pandoc"),
                               ("linux", "apt-get install pandoc")]:
        lines = restore_commands(lock, platform=platform)
        assert any(expected in line for line in lines), (platform, lines)  # platform-specific hint


def test_restore_commands_default_platform_is_host(monkeypatch):
    """restore_commands defaults to the host platform when no platform arg is given."""
    lock = {"pandoc": {"version": "3.1.11"}, "epubcheck": {}, "surya_ocr": {}, "pypdfium2": {}}
    # B59: pin the host across a fixed platform list. The old test derived
    # `expected` from detect_platform() itself — the expectation restated the
    # dispatch — and the `if expected:` guard passed unknown platforms with
    # nothing asserted. Each fixed platform gets its own hint assertion.
    hints = {"macos": "brew install pandoc", "windows": "winget install pandoc",
             "linux": "apt-get install pandoc"}
    for platform, expected in hints.items():
        monkeypatch.setattr(verify, "detect_platform", lambda p=platform: p)
        lines = restore_commands(lock)  # no platform arg → defaults to the "host"
        assert any(expected in line for line in lines), (platform, lines)


def test_mid_run_check(tmp_path):
    """Tests mid run check."""
    from pdfs_to_epub.progress import set_status
    out = tmp_path / "out"
    out.mkdir()
    set_status(out, "/x/book.pdf", "pending")
    assert verify.mid_run_check(out) == {"output_dir": str(out), "pending": 1}
    set_status(out, "/x/book.pdf", "done")
    assert verify.mid_run_check(out) is None


def test_restore_refuses_mid_run(tmp_path, monkeypatch, fake_probes):
    """--verify-restore exits 1 when .progress.json in the configured output has pending entries."""
    from pdfs_to_epub.cli import main
    from pdfs_to_epub.progress import set_status

    out = tmp_path / "out"
    out.mkdir()
    set_status(out, "/x/book.pdf", "pending")

    def fake_load_settings(settings_file=None):
        """Test helper: fake_load_settings."""
        return {"output_dir": str(out)}

    monkeypatch.setattr("pdfs_to_epub.settings.load_settings", fake_load_settings)
    # snapshot a lockfile at the default path would touch the repo — use --lock
    lock = tmp_path / "environment.lock"
    write_lock(lock, _lock_data())
    rc = main(["--snapshot", "--lock", str(lock)])
    assert rc == 0
    rc = main(["--verify-restore", "--lock", str(lock)])
    assert rc == 1


def test_snapshot_writes_lock_via_cli(tmp_path, fake_probes):
    """Tests snapshot writes lock via cli."""
    from pdfs_to_epub.cli import main

    lock = tmp_path / "environment.lock"
    rc = main(["--snapshot", "--lock", str(lock)])
    assert rc == 0
    loaded = load_lock(lock)
    assert loaded["conda_env"] == "pdfs-to-epub"
    assert loaded["surya_ocr"]["version"] == "0.24.1"


def test_verify_missing_lock_errors(tmp_path):
    """Tests verify missing lock errors."""
    from pdfs_to_epub.cli import main

    lock = tmp_path / "environment.lock"
    rc = main(["--verify", "--lock", str(lock)])
    assert rc == 2


def test_verify_matches_exit_zero(tmp_path, fake_probes):
    """Tests verify matches exit zero."""
    from pdfs_to_epub.cli import main

    lock = tmp_path / "environment.lock"
    write_lock(lock, _lock_data())
    rc = main(["--verify", "--lock", str(lock)])
    assert rc == 0


def test_verify_drift_exit_one(tmp_path, monkeypatch, fake_probes):
    """Tests verify drift exit one."""
    from pdfs_to_epub.cli import main

    lock = tmp_path / "environment.lock"
    write_lock(lock, _lock_data())
    # drift python
    monkeypatch.setattr(verify, "_pkg_version", lambda name: {"surya-ocr": "0.24.1", "pypdfium2": "4.30.3"}.get(name))
    monkeypatch.setattr(sys, "version", "3.9.9 (fake)")
    rc = main(["--verify", "--lock", str(lock)])
    assert rc == 1


def test_verify_restore_prints_no_sudo(tmp_path, fake_probes, capsys):
    """Tests verify restore prints no sudo."""
    from pdfs_to_epub.cli import main

    lock = tmp_path / "environment.lock"
    write_lock(lock, _lock_data())
    rc = main(["--verify-restore", "--lock", str(lock)])
    assert rc == 0
    out = capsys.readouterr().out
    assert "pip install --upgrade" in out
    assert "sudo" not in out.lower()


def test_probe_missing_reports_required_and_optional(fake_probes, monkeypatch):
    """probe_missing: tool with no version/path is reported with its kind."""
    from pdfs_to_epub.verify import probe_missing

    # All tools present -> no missing
    assert probe_missing() == []

    # pandoc + surya missing -> both reported as required
    monkeypatch.setattr(verify, "_which", lambda name: {"epubcheck": "/usr/local/bin/epubcheck"}.get(name))
    monkeypatch.setattr(verify, "_pkg_version", lambda name: "4.30.3" if name == "pypdfium2" else None)
    missing = probe_missing()
    keys = [m["key"] for m in missing]
    assert "surya_ocr" in keys and "pandoc" in keys
    for m in missing:
        if m["key"] in ("surya_ocr", "pandoc"):
            assert m["kind"] == "required"


def test_probe_missing_skips_gpu(fake_probes, monkeypatch):
    """GPU probe is best-effort — it is never reported as missing."""
    from pdfs_to_epub.verify import probe_missing

    monkeypatch.setattr(verify, "_pkg_version", lambda name: "4.30.3" if name == "pypdfium2" else None)
    monkeypatch.setattr(verify, "_which", lambda name: {"surya_ocr": "/x/surya_ocr", "pandoc": "/usr/bin/pandoc"}.get(name))
    # GPU probe is best-effort-probed in probe_environment via hardware import —
    # patch it to raise to keep the test hermetic.

    def _boom(*a, **k):
        raise RuntimeError("no GPU")

    monkeypatch.setattr("pdfs_to_epub.hardware.detect_gpu_vendor_and_name", _boom, raising=False)
    missing = probe_missing()
    assert all(m["key"] != "gpu" for m in missing)


# ─── roadmap 24: conda_env availability (active / available / missing) ───────

def _fake_home(tmp_path, with_env):
    """Fake HOME with (or without) the pdfs-to-epub conda env's python3.

    The env layout mirrors the launchers' home scan (`miniconda3/envs/<env>/bin`);
    an empty python3 file is enough — only its presence is probed.
    """
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    if with_env:
        env_bin = home / "miniconda3" / "envs" / "pdfs-to-epub" / "bin"
        env_bin.mkdir(parents=True)
        (env_bin / "python3").write_text("")
    return home


def test_find_env_python_locates_env_python(tmp_path, monkeypatch):
    """find_env_python resolves envs/<env>/bin/python3 from a home-layout conda."""
    import pdfs_to_epub.conda as conda
    home = _fake_home(tmp_path, with_env=True)
    monkeypatch.setenv("HOME", str(home))
    assert conda.find_env_python("pdfs-to-epub") == home / "miniconda3" / "envs" / "pdfs-to-epub" / "bin" / "python3"


def test_find_env_python_absent(tmp_path, monkeypatch):
    """find_env_python returns None when the env does not resolve."""
    import pdfs_to_epub.conda as conda
    home = _fake_home(tmp_path, with_env=False)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(conda.shutil, "which", lambda name: None)  # no conda on PATH
    assert conda.find_env_python("pdfs-to-epub") is None


def test_conda_env_state_active(monkeypatch):
    """conda_env_state: active when CONDA_DEFAULT_ENV names an active env."""
    from pdfs_to_epub.verify import conda_env_state
    monkeypatch.setenv("CONDA_DEFAULT_ENV", "pdfs-to-epub")
    assert conda_env_state() == "active"


def test_conda_env_state_available(tmp_path, monkeypatch):
    """conda_env_state: available when the env resolves but CONDA_DEFAULT_ENV is unset (the launcher case)."""
    from pdfs_to_epub.verify import conda_env_state
    monkeypatch.delenv("CONDA_DEFAULT_ENV", raising=False)
    monkeypatch.setenv("HOME", str(_fake_home(tmp_path, with_env=True)))
    assert conda_env_state() == "available"


def test_conda_env_state_missing(tmp_path, monkeypatch):
    """conda_env_state: missing when the env is neither active nor resolvable."""
    import pdfs_to_epub.conda as conda
    from pdfs_to_epub.verify import conda_env_state
    monkeypatch.delenv("CONDA_DEFAULT_ENV", raising=False)
    monkeypatch.setenv("HOME", str(_fake_home(tmp_path, with_env=False)))
    monkeypatch.setattr(conda.shutil, "which", lambda name: None)
    assert conda_env_state() == "missing"


def test_probe_missing_launcher_resolved_env_not_missing(fake_probes, monkeypatch, tmp_path):
    """probe_missing: a launcher-resolved env (available, not active) is not 'missing'.

    The shims exec the env python directly, so CONDA_DEFAULT_ENV is unset even on
    a healthy machine — the env must read as available, keeping --check green.
    """
    from pdfs_to_epub.verify import probe_missing
    monkeypatch.delenv("CONDA_DEFAULT_ENV", raising=False)
    monkeypatch.setenv("HOME", str(_fake_home(tmp_path, with_env=True)))
    assert probe_missing() == []


def test_probe_missing_reports_truly_missing_env(fake_probes, monkeypatch, tmp_path):
    """probe_missing: a truly absent env is reported missing (optional)."""
    import pdfs_to_epub.conda as conda
    from pdfs_to_epub.verify import probe_missing
    monkeypatch.delenv("CONDA_DEFAULT_ENV", raising=False)
    monkeypatch.setenv("HOME", str(_fake_home(tmp_path, with_env=False)))
    monkeypatch.setattr(conda.shutil, "which", lambda name: None)
    missing = probe_missing()
    assert any(m["key"] == "conda_env" and m["kind"] == "optional" for m in missing)


def test_check_reports_available_env_not_missing(tmp_path, monkeypatch, capsys, fake_probes):
    """--check: an available-but-not-active env gets an INFO note and exits 0."""
    from pdfs_to_epub.cli import main
    monkeypatch.delenv("CONDA_DEFAULT_ENV", raising=False)
    monkeypatch.setenv("HOME", str(_fake_home(tmp_path, with_env=True)))
    rc = main(["--check"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "[INFO] conda_env — available (not active)" in out
    assert "conda_env — missing" not in out


def test_check_leads_with_canonical_version_line(tmp_path, monkeypatch, capsys, fake_probes):
    """--check: leads with the canonical version line so fleet checks name their build (roadmap 33)."""
    from pdfs_to_epub.cli import _version, main
    monkeypatch.delenv("CONDA_DEFAULT_ENV", raising=False)
    monkeypatch.setenv("HOME", str(_fake_home(tmp_path, with_env=True)))
    rc = main(["--check"])
    out = capsys.readouterr().out
    assert rc == 0
    assert out.startswith(f"pdfs-to-epub {_version()}")


def test_check_reports_missing_env(tmp_path, monkeypatch, capsys, fake_probes):
    """--check: a truly absent env is reported missing and exits 1."""
    import pdfs_to_epub.conda as conda
    from pdfs_to_epub.cli import main
    monkeypatch.delenv("CONDA_DEFAULT_ENV", raising=False)
    monkeypatch.setenv("HOME", str(_fake_home(tmp_path, with_env=False)))
    monkeypatch.setattr(conda.shutil, "which", lambda name: None)
    rc = main(["--check"])
    out = capsys.readouterr().out
    assert rc == 1
    assert "[OPTIONAL] conda_env — missing" in out


# ─── B33: snapshot via the shim must not under-record the conda env ──────────

def test_probe_environment_derives_env_and_surya_from_executable(monkeypatch, tmp_path):
    """B33: the launchers exec the env python directly (no CONDA_DEFAULT_ENV,
    env bin not on PATH) — the snapshot must still record the env name and the
    surya_ocr path, derived from sys.executable."""
    bin_dir = tmp_path / "envs" / "pdfs-to-epub" / "bin"
    bin_dir.mkdir(parents=True)
    py = bin_dir / "python3"
    py.touch()
    surya = bin_dir / "surya_ocr"
    surya.touch()

    monkeypatch.setattr(sys, "executable", str(py))
    monkeypatch.delenv("CONDA_DEFAULT_ENV", raising=False)
    monkeypatch.setattr(verify, "_pkg_version", lambda name: {"surya-ocr": "0.24.1"}.get(name))
    # PATH lookups miss the env bin dir (the shim case): only system tools resolve.
    monkeypatch.setattr(verify, "_which", lambda name: {"pandoc": "/usr/bin/pandoc"}.get(name))
    monkeypatch.setattr(verify, "_pandoc_version", lambda p: "3.15" if p else None)
    monkeypatch.setattr(verify, "_epubcheck_version", lambda p: None)
    monkeypatch.setattr("pdfs_to_epub.hardware.detect_gpu_vendor_and_name", lambda: (None, None), raising=False)
    monkeypatch.setattr("pdfs_to_epub.hardware.detect_vram_mb", lambda: None, raising=False)

    data = verify.probe_environment()
    assert data["conda_env"] == "pdfs-to-epub"
    assert data["surya_ocr"]["surya_ocr"] == str(surya)
    assert data["surya_ocr"]["version"] == "0.24.1"
