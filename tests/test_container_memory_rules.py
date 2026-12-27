import pytest

from orbit.agent.domain.memory import (
    Memory,
    can_take_memory,
    convert_megabytes,
    count_borrowed,
    count_passing,
    count_pod_memory,
    is_passing_at_once,
)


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
    needs = [_mb(each) for each in line]
    assert is_passing_at_once(_mb(capacity), _mb(reserved), needs, _mb(4096), _mb(held)) is passes


def test_two_turns_each_asking_a_check_above_their_own_limit_both_pass() -> None:
    turns = _mb(8192)
    first = is_passing_at_once(_mb(8192), turns, [], _mb(6144), _mb(4096))
    second = is_passing_at_once(_mb(8192), turns + _mb(2048), [], _mb(6144), _mb(4096))

    assert (first, second) == (True, True)


def test_a_container_needing_no_memory_passes_at_once_even_past_the_capacity() -> None:
    assert is_passing_at_once(_mb(4096), _mb(6144), [_mb(4096)], _mb(0), _mb(0))


def _mb(megabytes: int) -> Memory:
    return convert_megabytes(megabytes)
