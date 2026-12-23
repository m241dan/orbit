from collections import Counter
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    ValidationInfo,
    field_validator,
)
from pydantic_core import from_json

from orbit.agent.domain.autopilot import AutoState, CarriedTurns, Goal, reopen_auto
from orbit.agent.domain.consultations import RESTARTED
from orbit.agent.domain.depth_notes import NOTHING_HEARD, DepthNotes, PlannerNotes
from orbit.agent.domain.endings import (
    CANCELLED_AT_UPGRADE,
    QUEUED_FOR_RETIRED_ROLE,
)
from orbit.agent.domain.habitat_waits import HabitatWait
from orbit.agent.domain.refusals import Refused
from orbit.agent.domain.reviews import LaneSnapshot
from orbit.agent.domain.roles import RETIRED_ROLES
from orbit.protocol import (
    BUSY,
    INVALID,
    LOCKED,
    WRONG_SESSION,
    PlannerDepth,
    SessionSummary,
    Settings,
    TaskState,
    Usage,
)
from orbit.wording import noun, shorten_commit

FORMAT_VERSION = 44

OLDEST_READABLE_VERSION = 44

REMOVED_ROLE = "configurator"

DROPPED_TASKS_NOTE = (
    "Dropped a configurator task saved with this session: set up verification with the planner."
)

_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _cancelled(task: dict[str, Any], reason: str) -> dict[str, Any]:
    return task | {"status": "cancelled", "reason": reason, "reason_detail": ""}


def _to_start(task: dict[str, Any]) -> bool:
    status: object = task.get("status", "pending")
    return status == "pending"


def _retired_cancelled(rows: list[Any]) -> list[Any]:
    return [_cancelled_if_retired(task) for task in rows]


def _cancelled_if_retired(task: object) -> object:
    if not isinstance(task, dict) or not _to_start(task) or _role_of(task) not in RETIRED_ROLES:
        return task
    return _cancelled(task, QUEUED_FOR_RETIRED_ROLE)


def _role_of(task: dict[str, Any]) -> object:
    spec = task.get("task")
    return spec.get("role") if isinstance(spec, dict) else None


EMPTY_NAME = "A session needs a name."
OPEN_UNDELETABLE = "Can't delete the open session."
OPEN_UNRENAMABLE = "Can't rename the session as a saved one: it was opened meanwhile."


class SavedConversation(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    runtime: str = Field(min_length=1)
    handle: str


class SavedCopy(BaseModel):
    """Orbit records none now, and reads those an earlier orbit recorded so that their sessions
    still open."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    path: str = Field(min_length=1)
    last_turn: AwareDatetime


class SavedConsultation(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    number: int
    asker: str = Field(min_length=1)
    consultant: str = Field(min_length=1)
    title: str
    why: str = RESTARTED


class SavedWaiting(BaseModel):
    """``subjects`` are oldest first, and find the commits after a rebase; none if they aren't
    known."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    state: TaskState
    count: int = Field(ge=1)
    subjects: tuple[str, ...] = ()


class SavedParked(BaseModel):
    """``subjects`` are oldest first, and ``ref`` is empty when there are no commits."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    task_id: str = Field(min_length=1)
    pair_id: str = Field(min_length=1)
    state: TaskState
    start: str
    tip: str
    base: str
    subjects: tuple[str, ...] = ()
    ref: str = ""


class SavedAutopilot(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    finished: int = Field(default=0, ge=0)
    in_a_row: int = Field(default=0, ge=0)
    armed: tuple[str, ...] = ()
    summary: str | None = None
    carried: tuple[str, ...] = ()
    carried_summary: str | None = None


class SessionRecord(BaseModel):
    """``last_task`` is the highest id handed out, removed tasks included; ``waiting`` is in the
    order it lands, ``parked`` in the order it parked, and ``copies`` is read but saved empty."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    version: int = FORMAT_VERSION
    id: str = Field(min_length=1)
    name: str
    created: AwareDatetime
    last_active: AwareDatetime
    role_settings: dict[str, Settings] = Field(default={})
    conversations: dict[str, SavedConversation] = Field(default={})
    copies: dict[str, SavedCopy] = Field(default={})
    consultations: tuple[SavedConsultation, ...] = ()
    last_consultation: int = Field(default=0, ge=0)
    last_tool_call: int = Field(default=0, ge=0)
    last_task: int = Field(default=0, ge=0)
    planner_notes: tuple[str, ...] = ()
    planner_depth_notes: DepthNotes = NOTHING_HEARD
    planner_depth: PlannerDepth | None = None
    autopilot: SavedAutopilot | None = None
    tasks: tuple[TaskState, ...] = ()
    waiting: tuple[SavedWaiting, ...] = ()
    parked: tuple[SavedParked, ...] = ()
    habitat_wait: HabitatWait | None = None
    reviews: LaneSnapshot | None = None
    spent: Usage = Usage()
    role_spent: dict[str, Usage] = Field(default={})
    caused_spent: dict[str, dict[str, Usage]] = Field(default={})

    @field_validator("planner_depth_notes")
    @classmethod
    def _check_pending_note(cls, depth_notes: DepthNotes, info: ValidationInfo) -> DepthNotes:
        pending = depth_notes.pending
        if pending is not None and depth_notes.heard is None:
            raise ValueError("a pending depth note needs the depth heard")
        if pending is not None and pending not in info.data.get("planner_notes", ()):
            raise ValueError("the planner's pending depth note isn't among its notes")
        return depth_notes


def load_planner_notes(record: SessionRecord) -> PlannerNotes:
    return PlannerNotes(record.planner_notes, record.planner_depth_notes)


def load_autopilot(record: SessionRecord) -> AutoState:
    saved = record.autopilot or SavedAutopilot()
    goal = Goal(saved.finished, saved.in_a_row, saved.armed, saved.summary)
    return reopen_auto(AutoState(goal, CarriedTurns(saved.carried, saved.carried_summary)))


def save_autopilot(state: AutoState) -> SavedAutopilot | None:
    goal, carried = state.goal, state.carried
    saved = SavedAutopilot(
        finished=goal.finished,
        in_a_row=goal.in_a_row,
        armed=goal.armed,
        summary=goal.summary,
        carried=carried.drafts,
        carried_summary=carried.summary,
    )
    return None if saved == SavedAutopilot() else saved


@dataclass(frozen=True)
class Unreadable:
    reason: str


def short_time(when: datetime) -> str:
    return f"{_MONTHS[when.month - 1]} {when.day} {when:%H:%M}"


def default_name(when: datetime) -> str:
    return short_time(when)


def record_json(record: SessionRecord) -> str:
    """``record`` as JSON text without its tasks, which :func:`parse_record` reads back from their
    own rows."""
    return record.model_dump_json(indent=2, exclude={"tasks"})


def task_json(state: TaskState) -> str:
    return state.model_dump_json()


def parse_record(text: str, tasks: Sequence[str] = ()) -> SessionRecord | Unreadable:
    """The record in JSON ``text``, with ``tasks`` the JSON rows of its tasks in run order, or why
    it's unreadable."""
    try:
        data = from_json(text)
    except ValueError as error:
        return Unreadable(f"it isn't JSON: {error}")
    if not isinstance(data, dict):
        return Unreadable("it isn't a JSON object")
    rows = _parsed_rows(tasks)
    if isinstance(rows, Unreadable):
        return rows
    upgraded = _upgraded(data, rows)
    if isinstance(upgraded, Unreadable):
        return upgraded
    try:
        return SessionRecord.model_validate(upgraded)
    except ValidationError as error:
        return Unreadable(_first_problem(error))


def _parsed_rows(tasks: Sequence[str]) -> list[Any] | Unreadable:
    try:
        return [from_json(task) for task in tasks]
    except ValueError as error:
        return Unreadable(f"a task's row isn't JSON: {error}")


def _upgraded(data: dict[str, Any], rows: list[Any]) -> dict[str, Any] | Unreadable:
    version = data.get("version")
    if type(version) is not int:
        return Unreadable(f"its version isn't a whole number: {version!r}")
    if version > FORMAT_VERSION:
        return Unreadable(
            f"it was written by a newer orbit (format {version}; "
            f"this one reads up to {FORMAT_VERSION})"
        )
    if version < 1:
        return Unreadable(f"its version is unknown: {version}")
    if version < OLDEST_READABLE_VERSION:
        return Unreadable(
            f"it was written by an older orbit (format {version}; this one reads from "
            f"{OLDEST_READABLE_VERSION}): an orbit from before 2026-12-21 upgrades it by "
            "opening it"
        )
    return data | {"version": FORMAT_VERSION, "tasks": _retired_cancelled(rows)}


def _first_problem(error: ValidationError) -> str:
    first = error.errors()[0]
    where = ".".join(str(part) for part in first["loc"])
    return f"{where}: {first['msg']}"


def summarize(record: SessionRecord, current: bool = False, locked: bool = False) -> SessionSummary:
    summary = tasks_summary(record.id, record.name, record.tasks, record.spent)
    return summary.model_copy(
        update={"last_active": record.last_active, "current": current, "locked": locked}
    )


def tasks_summary(
    session_id: str, name: str, tasks: Sequence[TaskState], spent: Usage
) -> SessionSummary:
    return SessionSummary(
        id=session_id, name=name, counts=dict(Counter(task.status for task in tasks)), usage=spent
    )


def stored_summary(
    session_id: str, record: SessionRecord | Unreadable, current: bool, locked: bool
) -> SessionSummary:
    if isinstance(record, SessionRecord):
        return summarize(record, current, locked)
    return SessionSummary(
        id=session_id, name=session_id, current=current, locked=locked, unreadable=record.reason
    )


def newest_first(summaries: Iterable[SessionSummary]) -> tuple[SessionSummary, ...]:
    """``summaries``, the latest active first; those with no time come last."""
    return tuple(sorted(summaries, key=_activity, reverse=True))


def _activity(summary: SessionSummary) -> tuple[bool, float]:
    last = summary.last_active
    return last is not None, last.timestamp() if last else 0.0


def openable(
    session_id: str, record: SessionRecord | Unreadable, locked: bool
) -> SessionRecord | Refused:
    return _usable("open", session_id, record, locked)


def renamable(
    session_id: str, record: SessionRecord | Unreadable, locked: bool
) -> SessionRecord | Refused:
    return _usable("rename", session_id, record, locked)


def viewable(
    session_id: str, record: SessionRecord | Unreadable, locked: bool
) -> SessionRecord | Refused:
    return _usable("view", session_id, record, locked=False)


def _usable(
    action: str, session_id: str, record: SessionRecord | Unreadable, locked: bool
) -> SessionRecord | Refused:
    if isinstance(record, Unreadable):
        return Refused(INVALID, f"Can't {action} the session {session_id}: {record.reason}.")
    if locked:
        return Refused(LOCKED, locked_message(record.name, action))
    return record


def deletion_refusal(
    session_id: str, record: SessionRecord | Unreadable, locked: bool
) -> Refused | None:
    """Why the saved session ``session_id`` can't be deleted, if it can't; the caller refuses the
    open session itself, with :data:`OPEN_UNDELETABLE`."""
    if locked:
        return Refused(LOCKED, locked_message(record_name(session_id, record), "delete"))
    return None


def viewed_refusal(name: str, viewers: int) -> Refused:
    frontends = "1 other frontend views" if viewers == 1 else f"{viewers} other frontends view"
    return Refused(BUSY, f'Can\'t delete "{name}": {frontends} it.')


def not_active_message(viewed: str, open_name: str) -> str:
    return (
        f"Session {viewed!r} isn't the active session; {open_name!r} is. Activate it to work in it."
    )


def check_addressed_session(addressed: str | None, viewing_id: str | None, open_id: str) -> None:
    """Raises :class:`Refused`, coded ``wrong_session``, unless ``addressed`` is none or the session
    the connection views: ``viewing_id``, or ``open_id`` when that's none."""
    viewed = open_id if viewing_id is None else viewing_id
    if addressed is None or addressed == viewed:
        return
    if viewing_id is None:
        message = f"Session {addressed!r} isn't open; the open session is {viewed}."
    else:
        message = f"Session {addressed!r} isn't the one viewed; this connection views {viewed}."
    raise Refused(WRONG_SESSION, message)


def record_name(session_id: str, record: SessionRecord | Unreadable) -> str:
    return record.name if isinstance(record, SessionRecord) else session_id


def session_name(name: str | None) -> str | None:
    return (name or "").strip() or None


def locked_message(name: str, action: str = "open") -> str:
    return f"Can't {action} \"{name}\": it's open in another orbit."


def missing_message(session_id: str) -> str:
    return f"There's no saved session {session_id!r}."


def resumed_notes(record: SessionRecord, interrupted: int) -> tuple[str, ...]:
    resumed = f'Resumed "{record.name}" (last active {short_time(record.last_active)})'
    if interrupted == 0:
        return (resumed,)
    if interrupted == 1:
        return resumed, "1 task was interrupted and is cancelled."
    return resumed, f"{interrupted} tasks were interrupted and are cancelled."


def drop_removed_tasks(record: SessionRecord) -> SessionRecord:
    kept = tuple(state for state in record.tasks if state.task.role != REMOVED_ROLE)
    return record.model_copy(update={"tasks": kept})


def dropped_notes(record: SessionRecord) -> tuple[str, ...]:
    dropped = any(state.task.role == REMOVED_ROLE for state in record.tasks)
    return (DROPPED_TASKS_NOTE,) if dropped else ()


def reviews_cancelled_at_upgrade(record: SessionRecord) -> tuple[str, ...]:
    """The ids of ``record``'s reviews an upgrade cancelled whose batches are still open, which the
    opened session must end as if they suggested nothing."""
    reviews = record.reviews
    if reviews is None:
        return ()
    return tuple(
        state.id
        for state in record.tasks
        if state.reason in CANCELLED_AT_UPGRADE
        and reviews.batches.get(state.id) in reviews.planner.batches
    )


def unreviewed_notes(record: SessionRecord, cancelled: Sequence[str]) -> tuple[str, ...]:
    if not cancelled or record.reviews is None:
        return ()
    jobs = record.reviews.jobs
    commits = dict.fromkeys(
        shorten_commit(commit) for task in cancelled for commit in jobs[task].commits
    )
    return (
        f"Reviews queued before lens reviewers were cancelled; unreviewed: {', '.join(commits)}.",
    )


def runtime_changed(conversation: SavedConversation | None, runtime: str) -> bool:
    return conversation is not None and conversation.runtime != runtime


def runtime_changed_message(role: str, saved: str, runtime: str) -> str:
    return (
        f"The {role}'s saved conversation is from {saved}, and it now runs on {runtime}; "
        f"reset the {role} to start one on {runtime}."
    )


def resumed_settings(saved: Settings, given: Settings, pinned: Collection[str]) -> Settings:
    return saved.updated({name: getattr(given, name) for name in pinned})


def imported_note(count: int, sessions: str, folder: str) -> str:
    return (
        f"Imported {count} saved {noun(count, 'session')} from {sessions}; "
        f"the old folder is now {folder}."
    )
