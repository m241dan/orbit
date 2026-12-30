import signal

import pytest

from orbit.agent.domain.cgroup_memory import (
    MEMORY_EVENTS,
    MEMORY_STAT,
    MEMORY_SWAP_CURRENT,
    NO_PEAKS,
    SIGKILLED_STATUS,
    MemoryEvents,
    MemoryPeaks,
    MemorySample,
    ProcessEnding,
    fold_memory_sample,
    parse_memory_events,
    parse_memory_sample,
    parse_memory_stat,
    parse_swap_current,
    tell_ending,
)
from orbit.agent.domain.memory import Memory, convert_megabytes

REAL_MEMORY_EVENTS = "low 0\nhigh 0\nmax 1712\noom 3\noom_kill 2\noom_group_kill 0\n"

REAL_MEMORY_STAT = (
    "anon 209862656\nfile 4096000\nkernel 1830912\nkernel_stack 98304\npagetables 548864\n"
    "shmem 0\nzswap 0\nfile_mapped 1236992\nanon_thp 0\ninactive_anon 0\n"
    "active_anon 209838080\nworkingset_refault_anon 0\npgfault 52021\n"
)

REAL_SWAP_CURRENT = "12582912\n"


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


def test_a_real_memory_stat_file_gives_its_anon_bytes() -> None:
    assert parse_memory_stat(REAL_MEMORY_STAT) == 209862656


@pytest.mark.parametrize(
    "text",
    ["", "file 4096\n", "anon\n", "anon lots\n", "anon -5\n", "inactive_anon 7\n", "anon 1 2\n"],
)
def test_a_memory_stat_without_a_readable_anon_line_counts_zero(text: str) -> None:
    assert parse_memory_stat(text) == 0


def test_a_real_swap_current_file_gives_its_bytes() -> None:
    assert parse_swap_current(REAL_SWAP_CURRENT) == 12582912


@pytest.mark.parametrize("text", ["", "max\n", "-1\n", "1 2\n", f"{'9' * 19}\n"])
def test_a_missing_or_malformed_swap_current_counts_zero(text: str) -> None:
    assert parse_swap_current(text) == 0


def test_a_sample_reads_each_file_under_its_mark() -> None:
    text = (
        f"== {MEMORY_STAT}\n{REAL_MEMORY_STAT}"
        f"== {MEMORY_SWAP_CURRENT}\n{REAL_SWAP_CURRENT}"
        f"== {MEMORY_EVENTS}\n{REAL_MEMORY_EVENTS}"
    )
    assert parse_memory_sample(text) == MemorySample(
        Memory(209862656),
        Memory(12582912),
        MemoryEvents(max=1712, oom=3, oom_kill=2),
    )


def test_a_sample_missing_files_counts_them_empty() -> None:
    text = f"== {MEMORY_STAT}\n{REAL_MEMORY_STAT}== {MEMORY_SWAP_CURRENT}\n== {MEMORY_EVENTS}\n"
    assert parse_memory_sample(text) == MemorySample(Memory(209862656), Memory(0), MemoryEvents())


def test_text_without_marks_is_an_empty_sample() -> None:
    assert parse_memory_sample(REAL_MEMORY_STAT) == MemorySample(
        Memory(0), Memory(0), MemoryEvents()
    )


def sample(anon_mb: int, swap_mb: int, at_limit: int) -> MemorySample:
    return MemorySample(
        convert_megabytes(anon_mb), convert_megabytes(swap_mb), MemoryEvents(max=at_limit)
    )


def peaks(anon_mb: int, swap_mb: int, at_limit: int) -> MemoryPeaks:
    return MemoryPeaks(convert_megabytes(anon_mb), convert_megabytes(swap_mb), at_limit)


@pytest.mark.parametrize(
    ("before", "taken", "after"),
    [
        (NO_PEAKS, sample(200, 0, 0), peaks(200, 0, 0)),
        (peaks(200, 0, 0), sample(150, 10, 0), peaks(200, 10, 0)),
        (peaks(200, 10, 0), sample(300, 5, 2), peaks(300, 10, 2)),
        (peaks(300, 10, 2), sample(100, 0, 7), peaks(300, 10, 7)),
        (peaks(300, 10, 7), sample(0, 0, 0), peaks(300, 10, 7)),
    ],
)
def test_folding_a_sample_keeps_the_highest_use_and_the_most_times_at_the_limit(
    before: MemoryPeaks, taken: MemorySample, after: MemoryPeaks
) -> None:
    assert fold_memory_sample(before, taken) == after
