"""The stray-process rule: an agent's tagged processes beyond its baseline are strays, and a
scan that couldn't be made leaves them unknown; and what each call does to a baseline not yet
taken, on the host and in a turn's container, and what each reported start does to it."""

import pytest

from orbit.agent.domain.stray_processes import (
    UNSCANNED,
    BaselineCall,
    BaselineMove,
    OwnStart,
    ProcessCheck,
    ProcessIdentity,
    ProcessScan,
    ScanMode,
    StartedCall,
    StartMove,
    check_processes,
    find_baseline_move,
    find_start_move,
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


@pytest.mark.parametrize(
    ("mode", "call", "own_start", "baseline", "move"),
    [
        ("turn", "orbit", "awaited", None, "report"),
        ("turn", "orbit", "awaited", frozenset({_SLEEP}), "report"),
        ("turn", "orbit", "reported", frozenset({_SLEEP}), "keep"),
        ("turn", "foreign", "awaited", None, "refuse"),
        ("turn", "foreign", "awaited", frozenset({_SLEEP}), "refuse"),
        ("turn", "foreign", "reported", None, "refuse"),
        ("turn", "foreign", "reported", frozenset({_SLEEP}), "keep"),
        ("host", "orbit", "reported", None, "keep"),
        ("host", "foreign", "reported", None, "keep"),
        ("host", "foreign", "reported", frozenset({_SLEEP}), "keep"),
    ],
    ids=[
        "own start before the scan lands",
        "own start after the scan lands",
        "a later orbit start",
        "foreign first",
        "foreign before the own start of a landed scan",
        "foreign while the scan runs",
        "foreign after both",
        "host orbit",
        "host foreign before get_task",
        "host foreign after get_task",
    ],
)
def test_a_turns_baseline_is_trusted_only_once_its_own_start_comes_before_any_foreign_one(
    mode: ScanMode,
    call: StartedCall,
    own_start: OwnStart,
    baseline: ProcessScan | None,
    move: StartMove,
) -> None:
    assert find_start_move(mode, call, own_start, baseline) == move
