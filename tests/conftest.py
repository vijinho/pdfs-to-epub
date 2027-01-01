"""Shared pytest fixtures for the test suite.

The settings_file fixture wraps helpers.settings_file so every end-to-end
test file can request it as a fixture without repeating the identical
wrapper — the three files that carried their own copy
(test_cli_integration, test_inbox, test_parse_settings_resolve_context)
now share this one. helpers.py stays function-only (its convention);
pytest-specific wrappers live here.

The suite-runtime budget (roadmap 143 — the B107 lesson) lives here too:
the per-test duration hook + the session-end check below.
"""

import os
import sys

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


# ─── Suite-runtime budget (roadmap 143 — the B107 lesson) ─────────────────
# A leaked GUI timer took the suite ~4 min -> ~35 min and nothing mechanical
# caught it; the suite-infra urgency rule landed with the fix, but the next
# runtime regression would again go unnoticed until someone runs the suite.
# The hook below accumulates per-test durations (every phase) and the
# session-end check fails when the total exceeds the budget, printing the
# ten slowest tests so the cause is visible immediately. The budget is
# generous — 3x the recorded baseline (~57 s as of 2027-01-01, so 180 s) —
# and is updated when the suite changes materially; it catches regressions,
# never normal growth. A subset run (-k / -m) stays under the budget by
# construction — the guard is for the full suite.

SUITE_BUDGET_SECONDS = 180.0


def check_duration_budget(total_seconds: float,
                          durations: dict[str, float]) -> str | None:
    """Return the budget-violation message when the suite total exceeds it.

    Pure formatting over the accumulated per-test durations — the hook
    wiring below feeds it; tests/test_conftest_budget.py feeds synthetic
    reports through it directly (no timing dependency, roadmap 143). The
    ten slowest tests are listed so the cause is visible immediately.
    """
    if total_seconds <= SUITE_BUDGET_SECONDS:
        return None
    slowest = sorted(durations.items(), key=lambda kv: -kv[1])[:10]
    lines = "\n".join(f"  {d:8.1f} s  {n}" for n, d in slowest)
    return (f"SUITE RUNTIME BUDGET EXCEEDED: {total_seconds:.1f} s > "
            f"{SUITE_BUDGET_SECONDS:.0f} s (roadmap 143 — B107 lesson).\n"
            f"Ten slowest tests:\n{lines}")


# nodeid -> summed duration across setup/call/teardown, filled by the hook.
_durations: dict[str, float] = {}


def pytest_runtest_logreport(report: pytest.TestReport) -> None:
    """Accumulate every phase's duration per test for the runtime budget."""
    _durations[report.nodeid] = _durations.get(report.nodeid, 0.0) + report.duration


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    """Fail the session when the suite total exceeds the runtime budget.

    pytest reads session.exitstatus after this hook returns (wrap_session's
    finally), so flipping it here is the session-fail mechanism. A session
    that already failed keeps its code — the message still informs; only a
    passing run over budget becomes a failure.
    """
    msg = check_duration_budget(sum(_durations.values()), _durations)
    if msg is None:
        return
    sys.stderr.write("\n" + msg + "\n")
    if exitstatus == 0:
        session.exitstatus = 1