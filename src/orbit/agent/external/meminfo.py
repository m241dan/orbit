"""Reading the memory available from Linux's ``/proc/meminfo``."""

from pathlib import Path

from orbit.agent.domain.memory import parse_available_memory

MEMINFO = Path("/proc/meminfo")
"""Where Linux says how its memory is used."""


def read_available_memory(path: Path = MEMINFO) -> int | None:
    """The bytes of memory available, as the ``MemAvailable`` line of ``path`` says; none where
    there's no such file or line, as off Linux, or it can't be read."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    return parse_available_memory(text)
