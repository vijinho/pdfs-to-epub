"""Tests for v1.4.0 additions: ProgressStore, --setup report, conda helper."""

import json
import subprocess
import sys
from pathlib import Path

from pdfs_to_epub.conda import find_conda_sh
from pdfs_to_epub.progress import PROGRESS_FILE, ProgressStore


def test_progress_store_single_save(tmp_path):
    """Tests progress store single save."""
    store = ProgressStore(tmp_path)
    store.set("/a.pdf", "done")
    store.set("/b.pdf", "failed", "boom")
    store.save()
    data = json.loads((tmp_path / PROGRESS_FILE).read_text())
    assert data["pdfs"] == {"/a.pdf": "done", "/b.pdf": "failed"}
    assert data["failures"] == {"/b.pdf": "boom"}
    # reload sees the same state
    store2 = ProgressStore(tmp_path)
    assert store2.status("/a.pdf") == "done"
    assert store2.failures == {"/b.pdf": "boom"}


def test_progress_store_overwrite_clears_reason(tmp_path):
    """Tests progress store overwrite clears reason."""
    store = ProgressStore(tmp_path)
    store.set("/a.pdf", "failed", "boom")
    store.set("/a.pdf", "done")
    store.save()
    data = json.loads((tmp_path / PROGRESS_FILE).read_text())
    assert data["pdfs"]["/a.pdf"] == "done"
    assert "/a.pdf" not in data["failures"]


def test_progress_store_invalid_status_ignored(tmp_path):
    """Tests progress store invalid status ignored."""
    store = ProgressStore(tmp_path)
    store.set("/a.pdf", "bogus")
    store.save()
    assert json.loads((tmp_path / PROGRESS_FILE).read_text())["pdfs"] == {}


def test_find_conda_sh_returns_path_or_none():
    """Found conda.sh is a real file ending in etc/profile.d/conda.sh; else None."""
    result = find_conda_sh()
    if result is None:
        return
    assert result.exists()
    assert result.name == "conda.sh"
    assert result.parent.name == "profile.d"


def test_setup_json_exit_codes(tmp_path):
    """--setup --json emits a machine-readable report; exit code reports missing requireds."""
    proc = subprocess.run(
        [sys.executable, "-m", "pdfs_to_epub.cli", "--setup", "--json"],
        capture_output=True, text=True, cwd=Path(__file__).parent.parent,
    )
    report = json.loads(proc.stdout)
    assert report["platform"] == sys.platform
    assert isinstance(report["tools"], list) and report["tools"]
    for tool in report["tools"]:
        assert tool["status"] in ("ok", "missing")
    # surya_ocr is expected missing in the test env → required missing → 1
    required_missing = any(t["required"] and t["status"] != "ok" for t in report["tools"])
    assert proc.returncode == (1 if required_missing else (2 if any(not t["required"] and t["status"] != "ok" for t in report["tools"]) else 0))


def test_interruptible_sleep_exits_on_sigterm():
    """Regression: handler must set the module global, not a local."""
    import signal
    import threading
    import time

    import pdfs_to_epub.cli as cli

    def fire():
        """Test helper: fire."""
        time.sleep(0.15)
        signal.raise_signal(signal.SIGTERM)

    threading.Thread(target=fire, daemon=True).start()
    cli._stop_requested = False
    t0 = time.time()
    cli._interruptible_sleep(30)
    assert cli._stop_requested is True
    assert time.time() - t0 < 5
    cli._stop_requested = False
