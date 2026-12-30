import re
import signal
from dataclasses import dataclass
from datetime import timedelta
from typing import Literal

from orbit.agent.domain.memory import NO_MEMORY, Memory

MEMORY_EVENTS = "/sys/fs/cgroup/memory.events"
MEMORY_STAT = "/sys/fs/cgroup/memory.stat"
MEMORY_SWAP_CURRENT = "/sys/fs/cgroup/memory.swap.current"
MEMORY_SAMPLE_FILES = (MEMORY_STAT, MEMORY_SWAP_CURRENT, MEMORY_EVENTS)
MEMORY_SAMPLE_INTERVAL = timedelta(seconds=10)
SECTION_MARK = "== "
SIGKILLED_STATUS = 128 + signal.SIGKILL

ProcessEnding = Literal["exited", "killed_for_memory"]

MemoryWatch = Literal["unwatched", "watched"]

_EVENT = re.compile(r"^(\w{1,32})[ \t]+(\d{1,20})[ \t]*$", re.MULTILINE)

_ANON = re.compile(r"^anon[ \t]+(\d{1,18})[ \t]*$", re.MULTILINE)

_COUNT = re.compile(r"\s*(\d{1,18})\s*")

_SECTION = re.compile(rf"^{SECTION_MARK}(\S+)\n", re.MULTILINE)


@dataclass(frozen=True)
class MemoryEvents:
    low: int = 0
    high: int = 0
    max: int = 0
    oom: int = 0
    oom_kill: int = 0


@dataclass(frozen=True)
class MemorySample:
    anon: Memory
    swap: Memory
    events: MemoryEvents


@dataclass(frozen=True)
class MemoryPeaks:
    """The highest ``anon`` and ``swap`` a container's samples held, and the most ``max`` events
    one counted: the ``times_at_limit`` it hit its memory limit."""

    anon: Memory = NO_MEMORY
    swap: Memory = NO_MEMORY
    times_at_limit: int = 0


NO_PEAKS = MemoryPeaks()


def parse_memory_events(text: str) -> MemoryEvents:
    counts = {name: int(count) for name, count in _EVENT.findall(text)}
    return MemoryEvents(
        low=counts.get("low", 0),
        high=counts.get("high", 0),
        max=counts.get("max", 0),
        oom=counts.get("oom", 0),
        oom_kill=counts.get("oom_kill", 0),
    )


def parse_memory_stat(text: str) -> int:
    found = _ANON.search(text)
    return 0 if found is None else int(found.group(1))


def parse_swap_current(text: str) -> int:
    found = _COUNT.fullmatch(text)
    return 0 if found is None else int(found.group(1))


def parse_memory_sample(text: str) -> MemorySample:
    """The sample in ``text``, each of :data:`MEMORY_SAMPLE_FILES` under a line of
    :data:`SECTION_MARK` and its path; a file missing counts as empty."""
    pieces = _SECTION.split(text)
    sections = dict(zip(pieces[1::2], pieces[2::2], strict=True))
    return MemorySample(
        anon=Memory(parse_memory_stat(sections.get(MEMORY_STAT, ""))),
        swap=Memory(parse_swap_current(sections.get(MEMORY_SWAP_CURRENT, ""))),
        events=parse_memory_events(sections.get(MEMORY_EVENTS, "")),
    )


def fold_memory_sample(peaks: MemoryPeaks, sample: MemorySample) -> MemoryPeaks:
    return MemoryPeaks(
        anon=max(peaks.anon, sample.anon),
        swap=max(peaks.swap, sample.swap),
        times_at_limit=max(peaks.times_at_limit, sample.events.max),
    )


def tell_ending(
    before: MemoryEvents | None, after: MemoryEvents | None, status: int
) -> ProcessEnding:
    if status != SIGKILLED_STATUS or before is None or after is None:
        return "exited"
    return "killed_for_memory" if after.oom_kill > before.oom_kill else "exited"
