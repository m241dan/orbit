from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

from orbit.agent.application.tasks import read_utc_clock
from orbit.agent.domain.usage_limits import LimitWaits
from orbit.execution.sleeping import Sleep, sleep_for


@dataclass(frozen=True)
class LimitPause:
    now: Callable[[], datetime] = read_utc_clock
    sleep: Sleep = sleep_for
    waits: LimitWaits = field(default_factory=LimitWaits)
