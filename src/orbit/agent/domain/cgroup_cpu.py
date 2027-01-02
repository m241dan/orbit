import re
from dataclasses import dataclass
from datetime import timedelta

CPU_STAT = "/sys/fs/cgroup/cpu.stat"

MAX_CPU_USAGE_DIGITS = 18

MAX_CPU_USAGE_USEC = 10**MAX_CPU_USAGE_DIGITS - 1

MICROSECOND = timedelta(microseconds=1)

_USAGE_LINE = re.compile(r"^usage_usec[ \t]+(.*)$", re.MULTILINE)

_COUNT = re.compile(rf"\d{{1,{MAX_CPU_USAGE_DIGITS}}}")


@dataclass(frozen=True)
class CpuUnread:
    """Why a container's CPU use couldn't be read or measured."""

    reason: str


CpuReading = timedelta | CpuUnread


def parse_cpu_stat(text: str) -> CpuReading:
    """The CPU time a cgroup's ``cpu.stat`` ``text`` says its processes have used, from its one
    ``usage_usec`` line; a missing, repeated or malformed line is unread, never zero."""
    lines = _USAGE_LINE.findall(text)
    if not lines:
        return CpuUnread(f"{CPU_STAT} has no usage_usec line")
    if len(lines) > 1:
        return CpuUnread(f"{CPU_STAT} has {len(lines)} usage_usec lines")
    count = lines[0].rstrip(" \t")
    if _COUNT.fullmatch(count) is None:
        return CpuUnread(
            f"{CPU_STAT}'s usage_usec isn't a count of at most {MAX_CPU_USAGE_DIGITS} digits"
        )
    return int(count) * MICROSECOND


def measure_cpu_use(start: CpuReading, end: CpuReading) -> CpuReading:
    """The CPU time used between the readings ``start`` and ``end``; unread when either is, or
    when ``end`` is below ``start``, as a counter that went back can't be trusted."""
    if isinstance(start, CpuUnread):
        return start
    if isinstance(end, CpuUnread):
        return end
    if end < start:
        return CpuUnread(
            f"the CPU use read at the end, {count_usec(end)} microseconds, is below the"
            f" {count_usec(start)} read at the start"
        )
    return end - start


def count_usec(usage: timedelta) -> int:
    return usage // MICROSECOND
