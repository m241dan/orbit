"""The stray-process rule: an agent's tagged processes beyond its baseline are strays, and a
scan that couldn't be made leaves them unknown; and what each call does to a baseline not yet
taken, on the host and in a turn's container."""

import pytest

from orbit.agent.domain.stray_processes import (
    UNSCANNED,
    BaselineCall,
    BaselineMove,
    ProcessCheck,
    ProcessIdentity,
    ProcessScan,
    ScanMode,
    check_processes,
    find_baseline_move,
    is_scanned,
)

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
    ("baseline", "now", "check"),
    [
        (UNSCANNED, frozenset({_SLEEP}), "unknown"),
        (frozenset({_SLEEP}), UNSCANNED, "unknown"),
        (UNSCANNED, UNSCANNED, "unknown"),
        (frozenset({_SLEEP}), frozenset({_SLEEP}), "clear"),
        (frozenset({_SLEEP, _BUILD}), frozenset({_SLEEP}), "clear"),
        (frozenset(), frozenset(), "clear"),
        (frozenset({_SLEEP}), frozenset({_SLEEP, _BUILD}), "strays"),
        (frozenset(), frozenset({_BUILD}), "strays"),
    ],
    ids=[
        "unscanned baseline",
        "unscanned now",
        "both unscanned",
        "same",
        "fewer now",
        "both empty",
        "stray",
        "stray from none",
    ],
)
def test_the_processes_are_clear_only_when_now_lies_within_a_known_baseline(
    baseline: ProcessScan, now: ProcessScan, check: ProcessCheck
) -> None:
    assert check_processes(baseline, now) == check


@pytest.mark.parametrize(
    ("scan", "scanned"), [(UNSCANNED, False), (frozenset(), True), (frozenset({_SLEEP}), True)]
)
def test_a_scan_is_scanned_unless_it_couldnt_be_made(scan: ProcessScan, scanned: bool) -> None:
    assert is_scanned(scan) == scanned


@pytest.mark.parametrize(
    ("mode", "call", "move"),
    [
        ("host", "get_task", "scan"),
        ("host", "orbit", "wait"),
        ("host", "foreign", "wait"),
        ("turn", "get_task", "scan"),
        ("turn", "orbit", "scan"),
        ("turn", "foreign", "refuse"),
    ],
)
def test_a_host_run_scans_its_baseline_at_get_task_and_a_turn_at_its_first_call(
    mode: ScanMode, call: BaselineCall, move: BaselineMove
) -> None:
    assert find_baseline_move(mode, call) == move
