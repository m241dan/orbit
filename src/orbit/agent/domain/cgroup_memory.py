import re
from dataclasses import dataclass
from typing import Literal

MEMORY_EVENTS = "/sys/fs/cgroup/memory.events"

ProcessEnding = Literal["exited", "killed_for_memory"]

_EVENT = re.compile(r"^(\w{1,32})[ \t]+(\d{1,20})[ \t]*$", re.MULTILINE)


@dataclass(frozen=True)
class MemoryEvents:
    low: int = 0
    high: int = 0
    max: int = 0
    oom: int = 0
    oom_kill: int = 0


def parse_memory_events(text: str) -> MemoryEvents:
    counts = {name: int(count) for name, count in _EVENT.findall(text)}
    return MemoryEvents(
        low=counts.get("low", 0),
        high=counts.get("high", 0),
        max=counts.get("max", 0),
        oom=counts.get("oom", 0),
        oom_kill=counts.get("oom_kill", 0),
    )


def tell_ending(before: MemoryEvents | None, after: MemoryEvents | None) -> ProcessEnding:
    if before is None or after is None or after.oom_kill <= before.oom_kill:
        return "exited"
    return "killed_for_memory"
