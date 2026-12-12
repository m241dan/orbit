"""The stray-process rule: an agent's tagged processes beyond its baseline are strays, and a
failed scan leaves them unknown."""

import pytest

from orbit.agent.domain.stray_processes import ProcessIdentity, check_processes

_SLEEP = ProcessIdentity(pid=41, start_ticks=100)
_BUILD = ProcessIdentity(pid=42, start_ticks=200)


def test_the_baseline_processes_alone_are_clear() -> None:
    assert check_processes(frozenset({_SLEEP}), frozenset({_SLEEP})) == "clear"


def test_a_process_beyond_the_baseline_is_a_stray() -> None:
    assert check_processes(frozenset({_SLEEP}), frozenset({_SLEEP, _BUILD})) == "strays"


def test_a_reused_pid_with_another_start_time_is_a_stray() -> None:
    reused = ProcessIdentity(pid=_SLEEP.pid, start_ticks=999)
    assert check_processes(frozenset({_SLEEP}), frozenset({reused})) == "strays"


@pytest.mark.parametrize(
    ("baseline", "now"), [(None, frozenset({_SLEEP})), (frozenset({_SLEEP}), None), (None, None)]
)
def test_a_failed_scan_leaves_the_processes_unknown(
    baseline: frozenset[ProcessIdentity] | None, now: frozenset[ProcessIdentity] | None
) -> None:
    assert check_processes(baseline, now) == "unknown"
