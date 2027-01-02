from datetime import timedelta

import pytest

from orbit.agent.domain.cgroup_cpu import (
    CPU_STAT,
    CpuReading,
    CpuUnread,
    measure_cpu_use,
    parse_cpu_stat,
)

REAL_CPU_STAT = (
    "usage_usec 1843217\nuser_usec 1204511\nsystem_usec 638706\ncore_sched.force_idle_usec 0\n"
    "nr_periods 0\nnr_throttled 0\nthrottled_usec 0\nnr_bursts 0\nburst_usec 0\n"
)

NOT_A_COUNT = f"{CPU_STAT}'s usage_usec isn't a count of at most 18 digits"


@pytest.mark.parametrize(
    ("text", "reading"),
    [
        (REAL_CPU_STAT, timedelta(microseconds=1843217)),
        ("usage_usec 0\n", timedelta()),
        ("user_usec 5\nusage_usec\t42 \n", timedelta(microseconds=42)),
        ("", CpuUnread(f"{CPU_STAT} has no usage_usec line")),
        (
            "user_usec 1204511\nsystem_usec 638706\n",
            CpuUnread(f"{CPU_STAT} has no usage_usec line"),
        ),
        ("usage_usecs 5\n", CpuUnread(f"{CPU_STAT} has no usage_usec line")),
        ("usage_usec 5\nusage_usec 6\n", CpuUnread(f"{CPU_STAT} has 2 usage_usec lines")),
        ("usage_usec -5\n", CpuUnread(NOT_A_COUNT)),
        ("usage_usec 1.5\n", CpuUnread(NOT_A_COUNT)),
        ("usage_usec many\n", CpuUnread(NOT_A_COUNT)),
        ("usage_usec \n", CpuUnread(NOT_A_COUNT)),
        ("usage_usec 1 2\n", CpuUnread(NOT_A_COUNT)),
        (f"usage_usec {'9' * 19}\n", CpuUnread(NOT_A_COUNT)),
    ],
)
def test_a_cpu_stat_gives_its_usage_or_why_it_cant(text: str, reading: CpuReading) -> None:
    assert parse_cpu_stat(text) == reading


SECOND = timedelta(seconds=1)

UNREAD = CpuUnread("the runner refused")


@pytest.mark.parametrize(
    ("start", "end", "used"),
    [
        (2 * SECOND, 5 * SECOND, 3 * SECOND),
        (2 * SECOND, 2 * SECOND, timedelta()),
        (UNREAD, 5 * SECOND, UNREAD),
        (2 * SECOND, UNREAD, UNREAD),
        (
            5 * SECOND,
            2 * SECOND,
            CpuUnread(
                "the CPU use read at the end, 2000000 microseconds, is below the 5000000 read at"
                " the start"
            ),
        ),
    ],
)
def test_the_cpu_used_is_the_rise_between_two_readings_unless_one_is_unread_or_it_fell(
    start: CpuReading, end: CpuReading, used: CpuReading
) -> None:
    assert measure_cpu_use(start, end) == used
