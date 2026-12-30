"""Shared pytest fixtures for the test suite.

The settings_file fixture wraps helpers.settings_file so every end-to-end
test file can request it as a fixture without repeating the identical
wrapper — the three files that carried their own copy
(test_cli_integration, test_inbox, test_parse_settings_resolve_context)
now share this one. helpers.py stays function-only (its convention);
pytest-specific wrappers live here.
"""

import pytest
from helpers import qt_env_guard
from helpers import settings_file as mk_settings_file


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


@pytest.fixture
def settings_file(tmp_path):
    """A minimal valid settings.yml under tmp_path; returns its path."""
    return mk_settings_file(tmp_path)