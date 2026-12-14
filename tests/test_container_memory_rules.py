"""Whether containers waiting at the gate on containers' memory limits may start: while what the
runner can give, less what the containers started hold, is enough, first come, first served, and
one too big for the runner alone once nothing is held."""

import pytest

from orbit.agent.domain.memory import MEGABYTE, can_take_memory, convert_megabytes, count_passing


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
    assert can_take_memory(capacity, reserved, needed) is may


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
    assert count_passing(8192, reserved, line) == passing


def test_megabytes_are_counted_in_mebibytes() -> None:
    assert convert_megabytes(4096) == 4096 * 1024 * 1024 == 4096 * MEGABYTE
