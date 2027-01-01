"""Hermetic tests for the suite-runtime budget guard (roadmap 143).

check_duration_budget is pure formatting over accumulated per-test
durations — the synthetic reports here feed it directly (no timing
dependency, per the item's Decision). The hook wiring (conftest's
pytest_runtest_logreport / pytest_sessionfinish) is exercised by every
suite run: durations accumulate, and an over-budget run fails with the
ten slowest tests printed.
"""

from conftest import SUITE_BUDGET_SECONDS, check_duration_budget


def test_check_duration_budget_flags_over_budget_with_slowest_tests():
    """Over budget: the message names the total and the budget, and lists
    the ten slowest tests — the cause is visible immediately (B107
    lesson). With 14 entries (t1=10 s .. t14=140 s) the ten slowest are
    t14..t5; t4..t1 fall off the list (exact-set assertion — node ids
    share substrings, e.g. "t1" in "t14")."""
    durations = {f"t{i}": float(i) * 10 for i in range(1, 15)}
    msg = check_duration_budget(200.0, durations)
    assert msg is not None
    assert "200.0 s" in msg
    assert f"{SUITE_BUDGET_SECONDS:.0f} s" in msg
    listed = {ln.rsplit("  ", 1)[-1] for ln in msg.splitlines()
              if ln.startswith("  ") and " s  " in ln}
    assert listed == {f"t{i}" for i in range(5, 15)}


def test_check_duration_budget_silent_under_budget():
    """Under the recorded baseline (~57 s as of 2027-01-01) the guard is
    silent — normal growth never fires it."""
    durations = {"a": 50.0, "b": 7.0}
    assert check_duration_budget(57.0, durations) is None


def test_check_duration_budget_boundary_is_inclusive():
    """total == budget does not fire — only a strict excess does."""
    assert check_duration_budget(SUITE_BUDGET_SECONDS,
                                 {"a": SUITE_BUDGET_SECONDS}) is None