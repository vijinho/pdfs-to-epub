"""Shared pytest fixtures for the test suite.

The settings_file fixture wraps helpers.settings_file so every end-to-end
test file can request it as a fixture without repeating the identical
wrapper — the three files that carried their own copy
(test_cli_integration, test_inbox, test_parse_settings_resolve_context)
now share this one. helpers.py stays function-only (its convention);
pytest-specific wrappers live here.
"""

import os

import pytest
from helpers import qt_env_guard
from helpers import settings_file as mk_settings_file

# Offscreen platform pinned process-wide BEFORE any test module or fixture
# runs (canonical home — roadmap 111; B81 class, found on the roadmap 84
# pass): pytest-qt's session fixture creates the QApplication from the
# ambient environment before function-scoped fixtures run, so without a pin
# a GUI test file can pick wayland/xcb, where QTest.keyClick is not
# delivered to window-scoped shortcuts. conftest is imported before every
# test module, so every current and future pytest-qt file inherits the pin
# instead of each file having to remember it. setdefault leaves an explicit
# override intact; the per-test restore guard below (B81) still snapshots
# and restores the value after every test.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture(autouse=True)
def restore_qt_platform_env():
    """Restore QT_QPA_PLATFORM after every test (B81).

    qapp() (tests/helpers.py) does a plain os.environ.setdefault that no
    monkeypatch can undo, so the first GUI test leaks the platform variable
    process-wide. This autouse fixture snapshots the pre-test state (via the
    shared helpers.qt_env_guard) and restores it in teardown, covering every
    qapp() call site without changing their signatures.
    """
    restore = qt_env_guard()
    yield
    restore()


@pytest.fixture(autouse=True)
def healthy_server_stub(monkeypatch):
    """Stub the roadmap 98 pre-dispatch server-health probe healthy.

    Every test that drives run_surya_single through the OCR path would
    otherwise probe the host's real keep-alive sentinel (an unreachable dev
    box would defer every book). The guard's own units live in
    tests/test_server_health.py (they call the module functions directly —
    this stub patches the surya_worker reference only); tests that need a
    different verdict re-stub it locally.
    """
    from pdfs_to_epub import surya_worker
    monkeypatch.setattr(surya_worker, "server_health_check",
                        lambda: (True, "healthy (test stub)"))


@pytest.fixture
def settings_file(tmp_path):
    """A minimal valid settings.yml under tmp_path; returns its path."""
    return mk_settings_file(tmp_path)