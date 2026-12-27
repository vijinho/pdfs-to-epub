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
