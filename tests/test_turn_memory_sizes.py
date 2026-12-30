import pytest

from orbit.agent.domain.memory import (
    Memory,
    MemorySizes,
    choose_turn_memory,
    convert_megabytes,
    name_memory_setting,
)
from orbit.protocol.models import WorkspaceLevel

SIZES = MemorySizes(
    pod=convert_megabytes(3000), agent=convert_megabytes(1500), reader=convert_megabytes(700)
)


@pytest.mark.parametrize(
    ("level", "memory"),
    [
        ("none", convert_megabytes(700)),
        ("read", convert_megabytes(700)),
        ("write", convert_megabytes(1500)),
        ("shell", convert_megabytes(3000)),
    ],
)
def test_a_turn_holds_the_size_of_its_workspace_level(
    level: WorkspaceLevel, memory: Memory
) -> None:
    assert choose_turn_memory(level, SIZES) == memory


@pytest.mark.parametrize("level", ["none", "read"])
def test_a_readers_turn_has_no_limit_when_the_reader_size_is_unset(level: WorkspaceLevel) -> None:
    sizes = MemorySizes(pod=SIZES.pod, agent=SIZES.agent, reader=None)

    assert choose_turn_memory(level, sizes) is None


@pytest.mark.parametrize(
    ("level", "key"),
    [
        ("none", "reader_memory_mb"),
        ("read", "reader_memory_mb"),
        ("write", "agent_memory_mb"),
        ("shell", "memory_mb"),
    ],
)
def test_each_workspace_level_names_the_setting_its_turns_size_comes_from(
    level: WorkspaceLevel, key: str
) -> None:
    assert name_memory_setting(level) == key
