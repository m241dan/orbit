"""When an agent hears that its runtime's model ignores the effort it was given: only when it has
an effort and the model takes none, and once per role in each session."""

from dataclasses import dataclass
from typing import Literal

from orbit.protocol import Effort, Notice

type EffortTold = frozenset[tuple[str, str]]
"""The session ids and roles already told their model ignores effort."""

ModelEffort = Literal["takes effort", "ignores effort"]
"""Whether a session's model uses the effort it's given."""


@dataclass(frozen=True)
class EffortUse:
    """An agent of ``role`` in session ``session_id``, given ``effort`` if any, on ``model``,
    which ``model_effort`` says takes or ignores it."""

    session_id: str
    role: str
    model: str
    effort: Effort | None
    model_effort: ModelEffort


@dataclass(frozen=True)
class EffortNotes:
    """The ``notices`` to give, and ``told``, the session ids and roles told so far."""

    notices: tuple[Notice, ...]
    told: EffortTold


def note_ignored_effort(told: EffortTold, use: EffortUse) -> EffortNotes:
    """The notice that ``use``'s model ignores its effort, if it has one and the model takes
    none, unless its role was already ``told`` so in its session, with the pair then told."""
    pair = (use.session_id, use.role)
    if not use.effort or use.model_effort == "takes effort" or pair in told:
        return EffortNotes((), told)
    message = f"kiro's model {use.model} ignores effort; {use.role} runs without it."
    return EffortNotes((Notice(message=message),), told | {pair})
