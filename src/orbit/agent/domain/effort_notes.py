from dataclasses import dataclass
from typing import Literal

from orbit.protocol import Effort, Notice

type EffortTold = frozenset[tuple[str, str]]

ModelEffort = Literal["takes effort", "ignores effort"]


@dataclass(frozen=True)
class EffortUse:
    session_id: str
    role: str
    model: str
    effort: Effort | None
    model_effort: ModelEffort


@dataclass(frozen=True)
class EffortNotes:
    notices: tuple[Notice, ...]
    told: EffortTold


def note_ignored_effort(told: EffortTold, use: EffortUse) -> EffortNotes:
    pair = (use.session_id, use.role)
    if not use.effort or use.model_effort == "takes effort" or pair in told:
        return EffortNotes((), told)
    message = f"kiro's model {use.model} ignores effort; {use.role} runs without it."
    return EffortNotes((Notice(message=message),), told | {pair})
