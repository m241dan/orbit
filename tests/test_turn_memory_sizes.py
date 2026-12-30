import pytest

from orbit.agent.domain.agent_task import FINISHED, Phase, choose_after_memory_kill
from orbit.agent.domain.memory import (
    Memory,
    MemorySizes,
    choose_turn_memory,
    convert_megabytes,
    name_memory_setting,
    word_memory_kill,
    word_memory_restart,
    word_resume_failure,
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


@pytest.mark.parametrize(
    ("level", "words"),
    [
        ("read", "its 700 MB of memory and was stopped. Raise reader_memory_mb under"),
        ("write", "its 1500 MB of memory and was stopped. Raise agent_memory_mb under"),
        ("shell", "its 3000 MB of memory and was stopped. Raise memory_mb under"),
    ],
)
def test_a_memory_kill_names_the_turns_size_and_the_setting_it_came_from(
    level: WorkspaceLevel, words: str
) -> None:
    worded = word_memory_kill(level, SIZES)

    assert worded.startswith("The agent ran out of ")
    assert words in worded
    assert worded.endswith(" [habitats] in Orbit's config.toml to give it more.")


def test_a_memory_kill_without_a_limit_blames_the_machine_and_names_no_setting() -> None:
    sizes = MemorySizes(pod=None, agent=SIZES.agent, reader=SIZES.reader)

    worded = word_memory_kill("shell", sizes)

    assert worded == "The machine ran out of memory, and the agent was stopped."


@pytest.mark.parametrize(("kills", "after"), [(1, "resume"), (2, "fail"), (3, "fail")])
@pytest.mark.parametrize("phase", ["working", "verifying"])
def test_an_unfinished_run_resumes_after_its_first_memory_kill_and_fails_after_any_later(
    phase: Phase, kills: int, after: str
) -> None:
    assert choose_after_memory_kill(phase, kills) == after


@pytest.mark.parametrize("phase", sorted(FINISHED))
def test_a_finished_or_settled_run_killed_for_memory_is_never_resumed(phase: Phase) -> None:
    assert choose_after_memory_kill(phase, 1) == "fail"


def test_a_failed_resume_says_why_after_naming_the_setting_to_raise() -> None:
    worded = word_resume_failure("write", SIZES, "No conversation found")

    assert worded == (
        f"{word_memory_kill('write', SIZES)} Orbit couldn't resume it after it ran out of memory:"
        " No conversation found"
    )
    assert "agent_memory_mb" in worded


def test_a_memory_restart_names_the_agent_and_what_it_kept() -> None:
    assert word_memory_restart("agent-4") == (
        "agent-4 ran out of memory and was restarted, its conversation and files kept."
    )
