from dataclasses import dataclass

from orbit.protocol.codes import BUSY, INVALID
from orbit.protocol.models import ACTIVE_STATUSES, TaskState


@dataclass(frozen=True)
class EditRefusal:
    code: str
    message: str


def is_orbit_review(state: TaskState) -> bool:
    return state.queued_as == "review"


def edit_refusal(state: TaskState) -> EditRefusal | None:
    if state.status in ACTIVE_STATUSES:
        return EditRefusal(BUSY, f"Task {state.id!r} can't be edited while it runs.")
    if is_orbit_review(state):
        return EditRefusal(INVALID, "Reviews can't be edited; remove it instead.")
    return None
