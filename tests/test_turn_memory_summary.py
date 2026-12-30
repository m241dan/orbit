from datetime import UTC, datetime, timedelta

import pytest

from orbit.agent.domain.cgroup_memory import MemoryPeaks
from orbit.agent.domain.memory import Memory, convert_megabytes
from orbit.agent.domain.turn_memory import (
    MemoryKill,
    RoleMemory,
    TurnMemory,
    show_memory_use,
    summarize_turn_memory,
)
from orbit.protocol import MemoryUse, RoleMemoryUse

STARTED = datetime(2026, 12, 30, 9, 0, tzinfo=UTC)


def turn(
    role: str,
    anon_mb: int,
    held_mb: int | None = 1024,
    killed: MemoryKill = "not_killed",
) -> TurnMemory:
    return TurnMemory(
        workspace_id="w1",
        role=role,
        started_at=STARTED,
        duration=timedelta(minutes=2),
        held=None if held_mb is None else convert_megabytes(held_mb),
        peaks=MemoryPeaks(convert_megabytes(anon_mb), convert_megabytes(8), 1),
        killed=killed,
    )


def mb(megabytes: int) -> Memory:
    return convert_megabytes(megabytes)


@pytest.mark.parametrize(
    ("turns", "expected"),
    [
        ((), ()),
        ((turn("coder", 300),), (RoleMemory("coder", 1, mb(300), mb(300), mb(1024), 0),)),
        (
            (turn("coder", 500), turn("coder", 100), turn("coder", 300)),
            (RoleMemory("coder", 3, mb(300), mb(500), mb(1024), 0),),
        ),
        (
            (turn("coder", 400), turn("coder", 100), turn("coder", 300), turn("coder", 200)),
            (RoleMemory("coder", 4, mb(250), mb(400), mb(1024), 0),),
        ),
        (
            (
                turn("coder", 900, killed="killed"),
                turn("coder", 200),
                turn("coder", 950, killed="killed"),
            ),
            (RoleMemory("coder", 3, mb(900), mb(950), mb(1024), 2),),
        ),
        (
            (turn("coder", 200, held_mb=1024), turn("coder", 200, held_mb=2048)),
            (RoleMemory("coder", 2, mb(200), mb(200), mb(2048), 0),),
        ),
        (
            (turn("coder", 200, held_mb=2048), turn("coder", 200, held_mb=None)),
            (RoleMemory("coder", 2, mb(200), mb(200), None, 0),),
        ),
        (
            (turn("reviewer", 100, 512), turn("coder", 700), turn("planner", 50, 512)),
            (
                RoleMemory("coder", 1, mb(700), mb(700), mb(1024), 0),
                RoleMemory("planner", 1, mb(50), mb(50), mb(512), 0),
                RoleMemory("reviewer", 1, mb(100), mb(100), mb(512), 0),
            ),
        ),
    ],
    ids=[
        "no turns",
        "one turn",
        "median of an odd count",
        "median of an even count",
        "kills counted",
        "latest size held",
        "latest held without a limit",
        "roles sorted",
    ],
)
def test_each_roles_turns_are_summarized(
    turns: tuple[TurnMemory, ...], expected: tuple[RoleMemory, ...]
) -> None:
    assert summarize_turn_memory(turns) == expected


def test_the_median_of_an_even_count_rounds_down_to_a_byte() -> None:
    turns = [
        TurnMemory("w1", "coder", STARTED, timedelta(), None, MemoryPeaks(Memory(bytes)), "killed")
        for bytes in (1, 2)
    ]

    [summarized] = summarize_turn_memory(turns)

    assert summarized.typical == Memory(1)


def test_memory_use_carries_each_roles_figures_in_whole_megabytes() -> None:
    turns = (
        turn("reviewer", 100, held_mb=None),
        turn("coder", 700, killed="killed"),
        TurnMemory(
            "w1",
            "coder",
            STARTED,
            timedelta(),
            convert_megabytes(1024),
            MemoryPeaks(convert_megabytes(300) + Memory(1)),
            "not_killed",
        ),
    )

    assert show_memory_use("w1", turns) == MemoryUse(
        workspace_id="w1",
        roles=(
            RoleMemoryUse(
                role="coder", turns=2, typical_mb=500, highest_mb=700, held_mb=1024, kills=1
            ),
            RoleMemoryUse(
                role="reviewer", turns=1, typical_mb=100, highest_mb=100, held_mb=None, kills=0
            ),
        ),
    )
