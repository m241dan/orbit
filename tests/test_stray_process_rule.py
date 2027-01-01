import pytest

from orbit.agent.domain.stray_processes import (
    UNSCANNED,
    BaselineCall,
    BaselineMove,
    OwnStart,
    ProcessIdentity,
    ProcessScan,
    StartedCall,
    StartMove,
    Unscanned,
    find_baseline_move,
    find_opening_tool,
    find_start_move,
    find_strays,
    is_scanned,
    word_strays,
)

_SLEEP = ProcessIdentity(pid=41, start_ticks=100)
_BUILD = ProcessIdentity(pid=42, start_ticks=200)


def test_the_baseline_processes_alone_leave_no_strays() -> None:
    assert find_strays(frozenset({_SLEEP}), frozenset({_SLEEP}), frozenset()) == frozenset()


def test_a_process_beyond_the_baseline_is_a_stray() -> None:
    assert find_strays(frozenset({_SLEEP}), frozenset({_SLEEP, _BUILD}), frozenset()) == frozenset(
        {_BUILD}
    )


def test_a_reused_pid_with_another_start_time_is_a_stray() -> None:
    reused = ProcessIdentity(pid=_SLEEP.pid, start_ticks=999)
    assert find_strays(frozenset({_SLEEP}), frozenset({reused}), frozenset()) == frozenset({reused})


def test_processes_differing_in_their_command_alone_are_the_same_process() -> None:
    first = ProcessIdentity(1, 5, "a")
    second = ProcessIdentity(1, 5, "b")

    assert (first == second, hash(first) == hash(second)) == (True, True)


@pytest.mark.parametrize(
    ("baseline", "now", "strays"),
    [
        (UNSCANNED, frozenset({_SLEEP}), UNSCANNED),
        (frozenset({_SLEEP}), UNSCANNED, UNSCANNED),
        (UNSCANNED, UNSCANNED, UNSCANNED),
        (frozenset({_SLEEP}), frozenset({_SLEEP}), frozenset()),
        (frozenset({_SLEEP, _BUILD}), frozenset({_SLEEP}), frozenset()),
        (frozenset(), frozenset(), frozenset()),
        (frozenset({_SLEEP}), frozenset({_SLEEP, _BUILD}), frozenset({_BUILD})),
        (frozenset(), frozenset({_BUILD}), frozenset({_BUILD})),
    ],
    ids=[
        "unscanned baseline",
        "unscanned now",
        "both unscanned",
        "same",
        "subset now",
        "both empty",
        "superset now",
        "stray from none",
    ],
)
def test_the_strays_are_the_processes_now_beyond_a_known_baseline(
    baseline: ProcessScan, now: ProcessScan, strays: frozenset[ProcessIdentity] | Unscanned
) -> None:
    assert find_strays(baseline, now, frozenset()) == strays


_FORWARDER = ProcessIdentity(pid=20, start_ticks=3, parent_pid=1)
_CONNECTION = ProcessIdentity(pid=21, start_ticks=4, parent_pid=20)
_UNDER_CONNECTION = ProcessIdentity(pid=22, start_ticks=5, parent_pid=21)
_ORPHAN = ProcessIdentity(pid=23, start_ticks=6, parent_pid=99)
_AGENT_SHELL = ProcessIdentity(pid=30, start_ticks=2, parent_pid=1)
_AGENTS_NC = ProcessIdentity(pid=31, start_ticks=7, command="busybox nc", parent_pid=30)
_UNKNOWN_PARENT = ProcessIdentity(pid=32, start_ticks=8)
_REUSED_PID = ProcessIdentity(pid=20, start_ticks=9, parent_pid=1)
_UNDER_REUSED = ProcessIdentity(pid=24, start_ticks=10, parent_pid=20)
_LOOP_A = ProcessIdentity(pid=40, start_ticks=11, parent_pid=41)
_LOOP_B = ProcessIdentity(pid=41, start_ticks=12, parent_pid=40)
_BASE = frozenset({_SLEEP, _FORWARDER, _AGENT_SHELL})


@pytest.mark.parametrize(
    ("now", "own", "strays"),
    [
        (_BASE | {_CONNECTION}, {_FORWARDER}, set()),
        (_BASE | {_CONNECTION, _UNDER_CONNECTION}, {_FORWARDER}, set()),
        (_BASE | {_UNDER_CONNECTION}, {_FORWARDER}, {_UNDER_CONNECTION}),
        (_BASE | {_ORPHAN}, {_FORWARDER}, {_ORPHAN}),
        (_BASE | {_CONNECTION}, set(), {_CONNECTION}),
        (_BASE | {_CONNECTION, _AGENTS_NC}, {_FORWARDER}, {_AGENTS_NC}),
        (_BASE | {_UNKNOWN_PARENT}, {_FORWARDER}, {_UNKNOWN_PARENT}),
        (
            {_SLEEP, _AGENT_SHELL, _REUSED_PID, _UNDER_REUSED},
            {_FORWARDER},
            {_REUSED_PID, _UNDER_REUSED},
        ),
        (_BASE | {_LOOP_A, _LOOP_B}, {_FORWARDER}, {_LOOP_A, _LOOP_B}),
        (frozenset({_SLEEP, _CONNECTION}), {_FORWARDER}, {_CONNECTION}),
    ],
    ids=[
        "the forwarder's connection",
        "a descendant two levels under the forwarder",
        "a process whose parent left the scan",
        "a process whose parent was never scanned",
        "no forwarder excludes nothing",
        "an nc the agent started",
        "a process whose parent isn't known",
        "a process under the forwarder's pid reused",
        "a loop of parents",
        "the forwarder gone from the scan",
    ],
)
def test_the_processes_under_those_orbit_started_are_no_strays(
    now: frozenset[ProcessIdentity],
    own: set[ProcessIdentity],
    strays: set[ProcessIdentity],
) -> None:
    assert find_strays(_BASE, frozenset(now), frozenset(own)) == frozenset(strays)


def test_a_process_orbit_started_after_the_baseline_is_no_stray() -> None:
    strays = find_strays(frozenset({_SLEEP}), _BASE, frozenset({_FORWARDER}))

    assert strays == frozenset({_AGENT_SHELL})


def test_a_process_left_out_of_the_strays_keeps_its_parent_out_of_equality() -> None:
    assert ProcessIdentity(1, 5, parent_pid=2) == ProcessIdentity(1, 5, parent_pid=3)


@pytest.mark.parametrize(
    ("commands", "words"),
    [
        (["sleep 100"], "sleep 100"),
        (["make", "cargo build"], "cargo build, make"),
        ([f"job {number}" for number in range(5)], "job 0, job 1, job 2, job 3, job 4"),
        ([f"job {number}" for number in range(6)], "job 0, job 1, job 2, job 3, job 4 and 1 more"),
        (["x" * 100], "x" * 79 + "…"),
        (["x" * 80], "x" * 80),
    ],
    ids=["one", "sorted", "five", "six", "long", "at the limit"],
)
def test_strays_are_worded_by_command_sorted_cut_and_capped(
    commands: list[str], words: str
) -> None:
    strays = [ProcessIdentity(pid, 1, command) for pid, command in enumerate(commands)]

    assert word_strays(strays) == words


def test_strays_without_a_command_are_named_by_pid() -> None:
    assert word_strays({ProcessIdentity(1, 1), ProcessIdentity(2, 2)}) == "pid 1, pid 2"


def test_strays_with_and_without_a_command_are_each_named() -> None:
    strays = {ProcessIdentity(3, 1, "make"), ProcessIdentity(7, 1), ProcessIdentity(5, 1)}

    assert word_strays(strays) == "pid 5, pid 7, make"


def test_strays_without_a_command_are_sorted_by_pid_as_a_number() -> None:
    assert word_strays({ProcessIdentity(10, 1), ProcessIdentity(9, 1)}) == "pid 9, pid 10"


def test_seven_strays_without_a_command_list_five_pids_and_the_rest_as_a_count() -> None:
    strays = {ProcessIdentity(pid, 1) for pid in range(7)}

    assert word_strays(strays) == "pid 0, pid 1, pid 2, pid 3, pid 4 and 2 more"


@pytest.mark.parametrize(
    ("scan", "scanned"), [(UNSCANNED, False), (frozenset(), True), (frozenset({_SLEEP}), True)]
)
def test_a_scan_is_scanned_unless_it_couldnt_be_made(scan: ProcessScan, scanned: bool) -> None:
    assert is_scanned(scan) == scanned


@pytest.mark.parametrize(
    ("call", "move"), [("get_task", "scan"), ("orbit", "scan"), ("foreign", "refuse")]
)
def test_a_turn_scans_its_baseline_at_its_first_call_unless_it_is_foreign(
    call: BaselineCall, move: BaselineMove
) -> None:
    assert find_baseline_move(call) == move


@pytest.mark.parametrize(
    ("call", "own_start", "baseline", "move"),
    [
        ("orbit", "awaited", None, "report"),
        ("orbit", "awaited", frozenset({_SLEEP}), "report"),
        ("orbit", "reported", frozenset({_SLEEP}), "keep"),
        ("foreign", "awaited", None, "refuse"),
        ("foreign", "awaited", frozenset({_SLEEP}), "refuse"),
        ("foreign", "reported", None, "refuse"),
        ("foreign", "reported", frozenset({_SLEEP}), "keep"),
    ],
    ids=[
        "own start before the scan lands",
        "own start after the scan lands",
        "a later orbit start",
        "foreign first",
        "foreign before the own start of a landed scan",
        "foreign while the scan runs",
        "foreign after both",
    ],
)
def test_a_turns_baseline_is_trusted_only_once_its_own_start_comes_before_any_foreign_one(
    call: StartedCall,
    own_start: OwnStart,
    baseline: ProcessScan | None,
    move: StartMove,
) -> None:
    assert find_start_move(call, own_start, baseline) == move


@pytest.mark.parametrize(
    ("opened_with", "tool", "opening"),
    [(None, "Bash", "Bash"), ("Read", "Bash", "Read"), ("", "Bash", "")],
)
def test_a_refused_baseline_keeps_the_first_foreign_tool_of_the_turn(
    opened_with: str | None, tool: str, opening: str
) -> None:
    assert find_opening_tool(opened_with, tool) == opening
