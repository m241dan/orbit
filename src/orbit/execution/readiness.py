from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import timedelta

from orbit.execution.sleeping import Sleep


@dataclass(frozen=True)
class Ready:
    pass


@dataclass(frozen=True)
class Exited:
    pass


@dataclass(frozen=True)
class TimedOut:
    pass


type Readiness = Ready | Exited | TimedOut


async def wait_until_ready(
    is_exited: Callable[[], bool],
    is_ready: Callable[[], Awaitable[bool]],
    tries: int,
    interval: timedelta,
    sleep: Sleep,
) -> Readiness:
    """Probe ``is_ready`` up to ``tries`` times, ``interval`` apart through ``sleep``, checking
    ``is_exited`` before each probe. Errors the callbacks raise reach the caller."""
    for _ in range(tries):
        if is_exited():
            return Exited()
        if await is_ready():
            return Ready()
        await sleep(interval)
    return TimedOut()
