import signal

import pytest

from orbit.agent.domain.cgroup_memory import (
    SIGKILLED_STATUS,
    MemoryEvents,
    ProcessEnding,
    parse_memory_events,
    tell_ending,
)

REAL_MEMORY_EVENTS = "low 0\nhigh 0\nmax 1712\noom 3\noom_kill 2\noom_group_kill 0\n"


def test_a_real_memory_events_file_gives_each_count() -> None:
    assert parse_memory_events(REAL_MEMORY_EVENTS) == MemoryEvents(
        low=0, high=0, max=1712, oom=3, oom_kill=2
    )


@pytest.mark.parametrize(
    "text",
    [
        "",
        "max\noom_kill\n",
        "max\n5\noom_kill\n6\n",
        "max many\noom_kill -1\n",
        "max 1 2\noom_kill 1.5\n",
        f"max {'9' * 21}\n",
    ],
)
def test_missing_or_malformed_lines_count_zero(text: str) -> None:
    assert parse_memory_events(text) == MemoryEvents()


def test_a_malformed_line_leaves_the_others_counted() -> None:
    assert parse_memory_events("max lots\noom_kill 4\n") == MemoryEvents(oom_kill=4)


@pytest.mark.parametrize(
    ("before", "after", "status", "ending"),
    [
        (MemoryEvents(oom_kill=0), MemoryEvents(oom_kill=1), SIGKILLED_STATUS, "killed_for_memory"),
        (MemoryEvents(oom_kill=2), MemoryEvents(oom_kill=5), SIGKILLED_STATUS, "killed_for_memory"),
        (MemoryEvents(oom_kill=0), MemoryEvents(oom_kill=1), 1, "exited"),
        (MemoryEvents(oom_kill=2), MemoryEvents(oom_kill=3), 0, "exited"),
        (MemoryEvents(oom_kill=1), MemoryEvents(oom_kill=1), SIGKILLED_STATUS, "exited"),
        (MemoryEvents(max=0), MemoryEvents(max=9), SIGKILLED_STATUS, "exited"),
        (MemoryEvents(oom_kill=3), MemoryEvents(oom_kill=0), SIGKILLED_STATUS, "exited"),
        (None, MemoryEvents(oom_kill=1), SIGKILLED_STATUS, "exited"),
        (MemoryEvents(oom_kill=0), None, SIGKILLED_STATUS, "exited"),
        (None, None, SIGKILLED_STATUS, "exited"),
    ],
)
def test_a_process_was_killed_for_memory_only_when_sigkilled_as_the_oom_kill_count_rose(
    before: MemoryEvents | None, after: MemoryEvents | None, status: int, ending: ProcessEnding
) -> None:
    assert tell_ending(before, after, status) == ending


def test_the_sigkilled_status_is_the_one_a_shell_gives_a_command_killed_with_sigkill() -> None:
    assert SIGKILLED_STATUS == 128 + signal.SIGKILL
