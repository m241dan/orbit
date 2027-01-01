from typing import get_args

import pytest

from orbit.agent.domain.memory import (
    GateRules,
    HeldMemory,
    HolderKind,
    Memory,
    MemoryNeed,
    MemoryRank,
    SeatedWork,
    SharedLine,
    WaitingNeed,
    can_take_memory,
    choose_borrowing,
    choose_set_rank,
    choose_turn_rank,
    choose_work_rank,
    convert_megabytes,
    count_borrowed,
    count_passing,
    count_pod_memory,
    find_gate_passing,
    find_passing,
    is_gate_passing_at_once,
)
from orbit.agent.domain.verification import SetVisibility
from orbit.protocol import ARBITER, CODER, SCENARIO_WRITER


@pytest.mark.parametrize(
    ("capacity", "reserved", "needed", "may"),
    [
        (8192, 0, 4096, True),
        (8192, 4096, 4096, True),
        (8192, 8192, 4096, False),
        (8192, 4097, 4096, False),
        (8192, 0, 9000, True),
        (8192, 1, 9000, False),
    ],
)
def test_a_container_may_start_while_enough_is_left_or_alone_when_too_big(
    capacity: int, reserved: int, needed: int, may: bool
) -> None:
    assert can_take_memory(_mb(capacity), _mb(reserved), _mb(needed)) is may


@pytest.mark.parametrize(
    ("reserved", "line", "passing"),
    [
        (0, [], 0),
        (0, [4096, 4096, 4096], 2),
        (4096, [4096, 1024], 1),
        (8192, [4096, 1024], 0),
        (4096, [8192, 1024], 0),
        (0, [9000, 1024], 1),
    ],
)
def test_the_head_of_the_line_passes_in_order_none_passing_one_that_may_not(
    reserved: int, line: list[int], passing: int
) -> None:
    assert count_passing(_mb(8192), _mb(reserved), [_mb(each) for each in line]) == passing


@pytest.mark.parametrize(
    ("needed", "lent", "borrowed"),
    [(4096, 0, 0), (4096, 4096, 4096), (4096, 8192, 4096), (4096, 1024, 1024), (4096, -4096, 0)],
)
def test_a_container_borrows_what_its_asker_lends_up_to_its_own_limit(
    needed: int, lent: int, borrowed: int
) -> None:
    assert count_borrowed(_mb(needed), _mb(lent)) == _mb(borrowed)


@pytest.mark.parametrize(
    ("limits", "held"),
    [((512, 512), 1024), ((512, None), 512), ((None, None), None)],
)
def test_a_pods_memory_is_the_sum_of_its_sides_limits_or_none_when_none_is_limited(
    limits: tuple[int | None, ...], held: int | None
) -> None:
    sides = [None if each is None else _mb(each) for each in limits]

    assert count_pod_memory(sides) == (None if held is None else _mb(held))


@pytest.mark.parametrize(
    ("capacity", "reserved", "line", "held", "passes"),
    [
        (4096, 4096, [], 4096, True),
        (6144, 4096, [], 4096, True),
        (16384, 16384, [4096], 4096, True),
        (16384, 16384, [4096], 0, False),
        (8192, 4096, [], 0, True),
        (8192, 4096, [8192], 0, False),
        (8192, 8192, [], 1024, True),
        (8192, 8192, [4096], 1024, True),
        (8192, 5120, [], 1024, True),
        (4096, 9000, [], 9000, True),
        (8192, 8192, [4096], -4096, False),
    ],
)
def test_a_container_passes_at_once_when_its_asker_lends_any_memory_else_behind_the_line(
    capacity: int, reserved: int, line: list[int], held: int, passes: bool
) -> None:
    needs = _taking([_ahead(each) for each in line])
    waiting = _waiting(_ahead(4096), held)

    assert is_gate_passing_at_once(_shared(capacity), _turns(reserved), needs, waiting) is passes


def test_two_turns_each_asking_a_check_above_their_own_limit_both_pass() -> None:
    rules, waiting = _shared(8192), _waiting(_ahead(6144), 4096)
    first = is_gate_passing_at_once(rules, _turns(8192), [], waiting)
    second = is_gate_passing_at_once(rules, _turns(8192 + 2048), [], waiting)

    assert (first, second) == (True, True)


def test_a_container_needing_no_memory_passes_at_once_even_past_the_capacity() -> None:
    line = _taking([_ahead(4096)])

    assert is_gate_passing_at_once(_shared(4096), _turns(6144), line, _waiting(_ahead(0), 0))


@pytest.mark.parametrize(
    ("local_pods", "pod_count", "kind", "held", "passes"),
    [
        (None, 1, "pod", 0, True),
        (2, 1, "pod", 0, True),
        (1, 1, "pod", 0, False),
        (1, 1, "pod", 4096, False),
        (1, 2, "pod", 0, False),
        (1, 1, "agent", 0, True),
        (0, 0, "pod", 0, False),
    ],
)
def test_a_pod_memory_alone_would_pass_waits_once_every_local_pod_place_is_taken(
    local_pods: int | None, pod_count: int, kind: HolderKind, held: int, passes: bool
) -> None:
    rules = GateRules(SharedLine(_mb(16384)), local_pods)
    reserved = HeldMemory(pods=_mb(4096), pod_count=pod_count)
    waiting = _waiting(MemoryNeed(_mb(4096), "ahead", kind), held)

    assert is_gate_passing_at_once(rules, reserved, [], waiting) is passes


@pytest.mark.parametrize(
    ("local_pods", "passing"), [(None, (0, 1, 2)), (2, (0, 1, 2)), (1, (0, 2)), (0, (2,))]
)
def test_the_line_passes_only_as_many_pods_as_free_local_pod_places(
    local_pods: int | None, passing: tuple[int, ...]
) -> None:
    rules = GateRules(SharedLine(_mb(16384)), local_pods)
    line = [_ahead(4096), _ahead(4096), MemoryNeed(_mb(4096), "ahead", "agent")]

    assert find_gate_passing(rules, HeldMemory(), _taking(line)) == passing


@pytest.mark.parametrize(
    ("reserved", "line", "passing"),
    [
        (4096, [("ahead", 8192), ("behind", 4096)], ()),
        (4096, [("behind", 4096), ("ahead", 8192)], ()),
        (0, [("behind", 4096), ("behind", 4096), ("behind", 4096)], (0, 1)),
        (4096, [("behind", 4096), ("behind", 1024)], (0,)),
        (4096, [("behind", 8192), ("behind", 1024)], ()),
        (4096, [("behind", 4096), ("behind", 4096), ("ahead", 4096)], (2,)),
        (0, [("behind", 4096), ("behind", 4096), ("ahead", 4096)], (2, 0)),
        (4096, [("ahead", 8192), ("ahead", 1024), ("behind", 1024)], ()),
        (0, [("behind", 4096), ("ahead", 2048), ("ahead", 2048)], (1, 2, 0)),
        (0, [], ()),
        (4096, [("last", 4096), ("ahead", 4096), ("behind", 4096)], (1,)),
        (0, [("last", 4096), ("ahead", 4096), ("behind", 4096)], (1, 2)),
        (8192, [("last", 4096), ("behind", 4096)], ()),
        (4096, [("last", 4096), ("last", 4096)], (0,)),
        (0, [("last", 4096), ("last", 4096), ("last", 4096)], (0, 1)),
        (4096, [("behind", 8192), ("last", 4096)], ()),
        (4096, [("last", 4096)], (0,)),
        (4096, [("last", 8192), ("last", 1024)], ()),
    ],
)
def test_each_rank_passes_in_order_only_once_none_of_a_rank_before_it_waits(
    reserved: int, line: list[tuple[MemoryRank, int]], passing: tuple[int, ...]
) -> None:
    needs = [MemoryNeed(_mb(limit), rank, "pod") for rank, limit in line]

    assert find_passing(_mb(8192), _mb(reserved), needs) == passing


@pytest.mark.parametrize(
    ("reserved", "line", "rank", "held", "passes"),
    [
        (4096, [("ahead", 8192)], "behind", 0, False),
        (4096, [("ahead", 8192)], "behind", 4096, True),
        (4096, [("ahead", 8192)], "ahead", 4096, True),
        (4096, [], "behind", 0, True),
        (8192, [], "behind", 0, False),
        (4096, [("behind", 8192)], "behind", 0, False),
        (4096, [("behind", 8192)], "ahead", 0, True),
        (4096, [("behind", 8192), ("ahead", 8192)], "ahead", 0, False),
        (8192, [("ahead", 4096), ("behind", 4096)], "last", 4096, True),
        (4096, [], "last", 0, True),
        (8192, [], "last", 0, False),
        (4096, [("behind", 8192)], "last", 0, False),
        (4096, [("ahead", 8192)], "last", 0, False),
        (4096, [("last", 8192)], "behind", 0, True),
    ],
)
def test_a_lower_ranked_container_passes_at_once_only_when_its_asker_holds_or_none_above_waits(
    reserved: int, line: list[tuple[MemoryRank, int]], rank: MemoryRank, held: int, passes: bool
) -> None:
    needs = _taking([MemoryNeed(_mb(limit), each, "pod") for each, limit in line])
    waiting = _waiting(MemoryNeed(_mb(4096), rank, "pod"), held)

    assert is_gate_passing_at_once(_shared(8192), _turns(reserved), needs, waiting) is passes


@pytest.mark.parametrize(
    ("role", "rank"), [(SCENARIO_WRITER, "behind"), (ARBITER, "behind"), (CODER, "ahead")]
)
def test_a_scenario_writers_and_arbiters_turn_waits_behind_and_a_coders_ahead(
    role: str, rank: MemoryRank
) -> None:
    assert choose_turn_rank(role) == rank


@pytest.mark.parametrize(("visibility", "rank"), [("hidden", "behind"), ("shown", "ahead")])
def test_a_hidden_sets_run_waits_behind_and_a_shown_sets_ahead(
    visibility: SetVisibility, rank: MemoryRank
) -> None:
    assert choose_set_rank(visibility) == rank


WORK_RANKS: dict[SeatedWork, MemoryRank] = {
    "verify": "ahead",
    "proof": "ahead",
    "proof_variant": "ahead",
    "tree_setup": "ahead",
    "habitat_proof": "ahead",
    "pair_integration": "ahead",
    "command": "ahead",
}


@pytest.mark.parametrize(("work", "rank"), WORK_RANKS.items())
def test_every_seated_work_kind_waits_at_its_rank(work: SeatedWork, rank: MemoryRank) -> None:
    assert choose_work_rank(work) == rank


def test_the_work_rank_table_names_every_seated_work_kind() -> None:
    assert set(WORK_RANKS) == set(get_args(SeatedWork))


def _shared(capacity: int) -> GateRules:
    return GateRules(SharedLine(_mb(capacity)), None)


def _turns(reserved: int) -> HeldMemory:
    return HeldMemory(agents=_mb(reserved))


def _taking(line: list[MemoryNeed]) -> list[WaitingNeed]:
    return [WaitingNeed(each, "takes") for each in line]


def _waiting(need: MemoryNeed, held: int) -> WaitingNeed:
    return WaitingNeed(need, choose_borrowing(need.limit, _mb(held)))


def _ahead(megabytes: int) -> MemoryNeed:
    return MemoryNeed(_mb(megabytes), "ahead", "pod")


def _mb(megabytes: int) -> Memory:
    return convert_megabytes(megabytes)
