"""Saved sessions: stretches of work the user can come back to.

A saved session keeps its task list, its review state, the verified work waiting in the coder's
tree for merges to resume, its paired work parked until its pairs pass their integration checks,
the task waiting for the habitat, if any, and each conversational
role's conversation, with the runtime it ran on, and the settings it ran with. It is unrelated
to the backend's connection, :class:`WorkspaceHost`. The caller reads and writes the store and
the clock; these rules only shape what's in them.
"""

from collections import Counter
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    ValidationInfo,
    field_validator,
    model_validator,
)
from pydantic_core import from_json

from orbit.agent.domain.autopilot import AutoState, CarriedTurns, Goal, reopen_auto
from orbit.agent.domain.consultations import RESTARTED
from orbit.agent.domain.depth_notes import DepthNotes, PlannerNotes
from orbit.agent.domain.endings import (
    CANCELLED_AT_UPGRADE,
    QUEUED_FOR_RETIRED_ROLE,
)
from orbit.agent.domain.habitat_waits import HabitatWait, WaitState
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
"""The version of the record format this orbit writes, and the newest it reads."""

OLDEST_READABLE_VERSION = 44
"""The oldest version of the record format this orbit reads. A record of a version before it is
unreadable here; an orbit from before 2026-12-21, which read every version up to 44, upgrades
it by opening it. The history of the formats before it is in git's log and ``docs/log.md``."""

REMOVED_ROLE = "configurator"
"""The built-in role orbit no longer ships whose saved tasks a session drops as it opens, queued,
running or finished: setting up verification with the planner replaced it."""

DROPPED_TASKS_NOTE = (
    "Dropped a configurator task saved with this session: set up verification with the planner."
)
"""What the user is told on opening a session that saved tasks for :data:`REMOVED_ROLE`, once
however many it saved."""

_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _cancelled(task: dict[str, Any], reason: str) -> dict[str, Any]:
    """``task``, a saved task, cancelled for ``reason``."""
    return task | {"status": "cancelled", "reason": reason, "reason_detail": ""}


def _to_start(task: dict[str, Any]) -> bool:
    """Whether ``task``, a saved task, hasn't started."""
    status: object = task.get("status", "pending")
    return status == "pending"


def _retired_cancelled(rows: list[Any]) -> list[Any]:
    """``rows``, a record's tasks as saved, with each still to start for a role of
    :data:`~orbit.agent.domain.roles.RETIRED_ROLES` cancelled, for
    :data:`~orbit.agent.domain.endings.QUEUED_FOR_RETIRED_ROLE`: no agent can take it. A record
    of the current version may hold such a task, so it's done whatever version saved it. A task
    that isn't an object is left for the record's validation to say why."""
    return [_cancelled_if_retired(task) for task in rows]


def _cancelled_if_retired(task: object) -> object:
    """``task``, a saved task, cancelled if it's still to start for a retired role."""
    if not isinstance(task, dict) or not _to_start(task) or _role_of(task) not in RETIRED_ROLES:
        return task
    return _cancelled(task, QUEUED_FOR_RETIRED_ROLE)


def _role_of(task: dict[str, Any]) -> object:
    """The role of ``task``, a saved task, as it was saved; none if it can't be read."""
    spec = task.get("task")
    return spec.get("role") if isinstance(spec, dict) else None


EMPTY_NAME = "A session needs a name."
OPEN_UNDELETABLE = "Can't delete the open session."
OPEN_UNRENAMABLE = "Can't rename the session as a saved one: it was opened meanwhile."


class SavedConversation(BaseModel):
    """A conversational role's conversation as a session saves it: the ``runtime`` it ran on, by
    name, and the ``handle`` that runtime's launcher carries it on by."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    runtime: str = Field(min_length=1)
    handle: str


class SavedCopy(BaseModel):
    """The copy a conversational role works in, as a session saves it: its ``path``, and when
    the role's conversation last took a turn there (``last_turn``)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    path: str = Field(min_length=1)
    last_turn: AwareDatetime


class SavedConsultation(BaseModel):
    """A consultation pending as a session saves it: consultation ``number``, the role ``asker``
    asking ``consultant`` the message titled ``title``, and why it's interrupted as the session
    opens again (``why``): orbit restarted, unless it was left for another session."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    number: int
    asker: str = Field(min_length=1)
    consultant: str = Field(min_length=1)
    title: str
    why: str = RESTARTED


class SavedWaiting(BaseModel):
    """Verified work waiting in the coder's tree for merges to resume, as a session saves it:
    the ``count`` of commits of the task that ended as ``state``, whose id it goes by, and
    their ``subjects``, oldest first, which find them after a rebase; none if they aren't
    known."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    state: TaskState
    count: int = Field(ge=1)
    subjects: tuple[str, ...] = ()


class SavedParked(BaseModel):
    """A paired task's verified work parked off the coder's tree until its pair passes its
    integration check, as a session saves it: task ``task_id``'s, a side of the pair
    ``pair_id``, the work of the task that ended as ``state``, its commits after ``start`` up
    to ``tip``, by their ``subjects``, oldest first, kept on the ref ``ref``, none if there are
    none, parked as the base was at ``base``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    task_id: str = Field(min_length=1)
    pair_id: str = Field(min_length=1)
    state: TaskState
    start: str
    tip: str
    base: str
    subjects: tuple[str, ...] = ()
    ref: str = ""


class SavedHabitatWait(BaseModel):
    """A task's wait for the habitat as a session saves it: task ``task_id``, waiting for the
    habitat to gain its ``needs``, which it asked for ``asks`` times, the habitat's slice
    ``digest`` as it last asked, if any, standing as ``state`` says, and when the habitat was
    last proven as it last asked (``proven_at``), if ever."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    task_id: str = Field(min_length=1)
    needs: tuple[str, ...] = Field(min_length=1)
    asks: int = Field(ge=1)
    digest: str | None = None
    state: WaitState = "paused"
    proven_at: AwareDatetime | None = None


class SavedDepthNotes(BaseModel):
    """What the planner had heard of its depth as a session saves it: ``heard``, the depth it was
    last prompted at, none before its conversation's first prompt or where it isn't known, and
    ``pending``, the note of a change from it among the planner's notes that no prompt has carried
    yet, if there's one, which only a planner that heard a depth has."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    heard: PlannerDepth | None = None
    pending: str | None = None

    @model_validator(mode="after")
    def _check_heard_before_pending(self) -> Self:
        """Refuse a pending note without a depth heard for it to change from."""
        if self.pending is not None and self.heard is None:
            raise ValueError("a pending depth note needs the depth heard")
        return self


class SavedAutopilot(BaseModel):
    """The auto depth's state as a session saves it: how many phases ``finished`` with a
    wake-up, how many of them ``in_a_row`` toward the cap, the tasks the next wake-up waits for
    (``armed``), the ``summary`` the planner marked the goal done with, if it did, and the drafts
    the cut-off planner turns proposed (``carried``), with the summary one of them marked the
    goal done with (``carried_summary``), if one did."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    finished: int = Field(default=0, ge=0)
    in_a_row: int = Field(default=0, ge=0)
    armed: tuple[str, ...] = ()
    summary: str | None = None
    carried: tuple[str, ...] = ()
    carried_summary: str | None = None


class SessionRecord(BaseModel):
    """A saved session ``id``, ``name``d by the user, with the settings each conversational role
    uses, by role (``role_settings``), the planner's for new tasks too, each one's conversation
    (``conversations``), the copies those working in one work in (``copies``), the consultations
    pending (``consultations``) and the number of the last asked
    (``last_consultation``), the number of the last agent's call held for approval
    (``last_tool_call``), the ``planner_notes`` the planner is still to hear and what it has
    heard of its depth (``planner_depth_notes``), whose pending note is among them, the depth it
    picks for the planner (``planner_depth``; none for its role's), its
    ``tasks`` and the highest id handed out to one, those since removed included
    (``last_task``), the work of theirs ``waiting`` in the coder's tree for merges to resume, in the
    order it lands, the paired work of theirs ``parked`` off the tree until its pairs pass their
    integration checks, in the order it parked, the task's wait for the habitat
    (``habitat_wait``), if one waits, and, when
    reviews are on, its ``reviews``' state, and what its agents have
    ``spent`` in all, the planner and tasks since removed included: by role (``role_spent``),
    and what each role caused its consultants to spend, by asker then consultant
    (``caused_spent``)."""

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
    planner_depth_notes: SavedDepthNotes = SavedDepthNotes()
    planner_depth: PlannerDepth | None = None
    autopilot: SavedAutopilot | None = None
    tasks: tuple[TaskState, ...] = ()
    waiting: tuple[SavedWaiting, ...] = ()
    parked: tuple[SavedParked, ...] = ()
    habitat_wait: SavedHabitatWait | None = None
    reviews: LaneSnapshot | None = None
    spent: Usage = Usage()
    role_spent: dict[str, Usage] = Field(default={})
    caused_spent: dict[str, dict[str, Usage]] = Field(default={})

    @field_validator("planner_depth_notes")
    @classmethod
    def _check_pending_among_notes(
        cls, depth_notes: SavedDepthNotes, info: ValidationInfo
    ) -> SavedDepthNotes:
        """Refuse ``depth_notes`` whose pending note isn't among the planner's notes."""
        pending = depth_notes.pending
        if pending is not None and pending not in info.data.get("planner_notes", ()):
            raise ValueError("the planner's pending depth note isn't among its notes")
        return depth_notes


def load_planner_notes(record: SessionRecord) -> PlannerNotes:
    """What ``record``'s planner is still to hear, with what it had heard of its depth."""
    saved = record.planner_depth_notes
    return PlannerNotes(record.planner_notes, DepthNotes(saved.heard, saved.pending))


def save_depth_notes(depth_notes: DepthNotes) -> SavedDepthNotes:
    """``depth_notes``, what the planner has heard of its depth, as a session saves it."""
    return SavedDepthNotes(heard=depth_notes.heard, pending=depth_notes.pending)


def load_habitat_wait(record: SessionRecord) -> HabitatWait | None:
    """The task's wait for the habitat ``record`` saved; none if it saved none."""
    saved = record.habitat_wait
    if saved is None:
        return None
    return HabitatWait(
        saved.task_id, saved.needs, saved.asks, saved.digest, saved.state, saved.proven_at
    )


def save_habitat_wait(wait: HabitatWait | None) -> SavedHabitatWait | None:
    """The task's ``wait`` for the habitat, if any, as a session saves it."""
    if wait is None:
        return None
    return SavedHabitatWait(
        task_id=wait.task_id,
        needs=wait.needs,
        asks=wait.asks,
        digest=wait.digest,
        state=wait.state,
        proven_at=wait.proven_at,
    )


def load_autopilot(record: SessionRecord) -> AutoState:
    """The auto depth's state ``record`` saved, as its session reopens: its goal's wake-up held
    until the session runs again."""
    saved = record.autopilot or SavedAutopilot()
    goal = Goal(saved.finished, saved.in_a_row, saved.armed, saved.summary)
    return reopen_auto(AutoState(goal, CarriedTurns(saved.carried, saved.carried_summary)))


def save_autopilot(state: AutoState) -> SavedAutopilot | None:
    """The auto depth's ``state`` as a session saves it; none without a goal nor cut-off turns
    carried, as at any depth but ``auto``."""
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
    """A record that can't be read, for ``reason``."""

    reason: str


def short_time(when: datetime) -> str:
    """``when`` as the user reads it, such as ``Oct 17 14:30``."""
    return f"{_MONTHS[when.month - 1]} {when.day} {when:%H:%M}"


def default_name(when: datetime) -> str:
    """The name of a session started at ``when``, such as ``Oct 17 14:30``."""
    return short_time(when)


def record_json(record: SessionRecord) -> str:
    """``record`` but its tasks as JSON text, for :func:`parse_record` to read back with the
    tasks' own rows."""
    return record.model_dump_json(indent=2, exclude={"tasks"})


def task_json(state: TaskState) -> str:
    """``state``, one of a record's tasks, as the JSON text of its row, for :func:`parse_record`
    to read back with the record."""
    return state.model_dump_json()


def parse_record(text: str, tasks: Sequence[str] = ()) -> SessionRecord | Unreadable:
    """The record in JSON ``text``, holding the tasks whose rows are the JSON ``tasks``, in run
    order, upgraded from an older format still read (:data:`OLDEST_READABLE_VERSION`) if need
    be, its tasks still to start for a retired role cancelled, or why it's unreadable."""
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
    """The tasks' rows, the JSON ``tasks``, as read, or why one is unreadable."""
    try:
        return [from_json(task) for task in tasks]
    except ValueError as error:
        return Unreadable(f"a task's row isn't JSON: {error}")


def _upgraded(data: dict[str, Any], rows: list[Any]) -> dict[str, Any] | Unreadable:
    """``data``, a record, in the current format, holding the tasks read from their own
    ``rows``, those still to start for a retired role cancelled, or why its version can't be
    read. Every version still read has the current one's fields, so the upgrade only stamps the
    version; a version whose records need changing gets its step here."""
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
    """The first thing wrong with a record, such as ``tasks.0.task: Field required``."""
    first = error.errors()[0]
    where = ".".join(str(part) for part in first["loc"])
    return f"{where}: {first['msg']}"


def summarize(record: SessionRecord, current: bool = False, locked: bool = False) -> SessionSummary:
    """``record`` as the list of sessions shows it; ``current`` if it's the session open here,
    ``locked`` if another orbit has it open."""
    summary = tasks_summary(record.id, record.name, record.tasks, record.spent)
    return summary.model_copy(
        update={"last_active": record.last_active, "current": current, "locked": locked}
    )


def tasks_summary(
    session_id: str, name: str, tasks: Sequence[TaskState], spent: Usage
) -> SessionSummary:
    """The session ``session_id``, ``name``d so, holding ``tasks`` and having ``spent`` so much,
    as the list of sessions shows it, without a last active time."""
    return SessionSummary(
        id=session_id, name=name, counts=dict(Counter(task.status for task in tasks)), usage=spent
    )


def stored_summary(
    session_id: str, record: SessionRecord | Unreadable, current: bool, locked: bool
) -> SessionSummary:
    """The session ``session_id`` saved as ``record`` (or unreadable), as the list of sessions
    shows it; see :func:`summarize`. An unreadable one goes by its id."""
    if isinstance(record, SessionRecord):
        return summarize(record, current, locked)
    return SessionSummary(
        id=session_id, name=session_id, current=current, locked=locked, unreadable=record.reason
    )


def newest_first(summaries: Iterable[SessionSummary]) -> tuple[SessionSummary, ...]:
    """``summaries`` by when they were last active, the latest first; those with no time come
    last."""
    return tuple(sorted(summaries, key=_activity, reverse=True))


def _activity(summary: SessionSummary) -> tuple[bool, float]:
    last = summary.last_active
    return last is not None, last.timestamp() if last else 0.0


def openable(
    session_id: str, record: SessionRecord | Unreadable, locked: bool
) -> SessionRecord | Refused:
    """The record of saved session ``session_id`` to open, or why it can't be opened: it's
    unreadable, or ``locked`` by another orbit."""
    return _usable("open", session_id, record, locked)


def renamable(
    session_id: str, record: SessionRecord | Unreadable, locked: bool
) -> SessionRecord | Refused:
    """The record of saved session ``session_id`` to rename, or why it can't be renamed: it's
    unreadable, or ``locked`` by another orbit."""
    return _usable("rename", session_id, record, locked)


def viewable(
    session_id: str, record: SessionRecord | Unreadable, locked: bool
) -> SessionRecord | Refused:
    """The record of saved session ``session_id`` to view, or why it can't be viewed: it's
    unreadable. One another orbit has open, ``locked``, can be viewed as it was saved."""
    return _usable("view", session_id, record, locked=False)


def _usable(
    action: str, session_id: str, record: SessionRecord | Unreadable, locked: bool
) -> SessionRecord | Refused:
    """The record of saved session ``session_id``, or why the user can't ``action`` it."""
    if isinstance(record, Unreadable):
        return Refused(INVALID, f"Can't {action} the session {session_id}: {record.reason}.")
    if locked:
        return Refused(LOCKED, locked_message(record.name, action))
    return record


def deletion_refusal(
    session_id: str, record: SessionRecord | Unreadable, locked: bool
) -> Refused | None:
    """Why the saved session ``session_id``, not the one open here, can't be deleted, if it
    can't: it's ``locked`` by another orbit. An unreadable one can be. The open session can't
    be deleted either (:data:`OPEN_UNDELETABLE`)."""
    if locked:
        return Refused(LOCKED, locked_message(record_name(session_id, record), "delete"))
    return None


def viewed_refusal(name: str, viewers: int) -> Refused:
    """Why the session ``name`` can't be deleted while ``viewers`` other frontends view it."""
    frontends = "1 other frontend views" if viewers == 1 else f"{viewers} other frontends view"
    return Refused(BUSY, f'Can\'t delete "{name}": {frontends} it.')


def not_active_message(viewed: str, open_name: str) -> str:
    """Why a command that would change or run something can't be done in the session named
    ``viewed`` while the workspace's open session is the one named ``open_name``."""
    return (
        f"Session {viewed!r} isn't the active session; {open_name!r} is. Activate it to work in it."
    )


def check_addressed_session(addressed: str | None, viewing_id: str | None, open_id: str) -> None:
    """Refuse a command for the session ``addressed`` as ``wrong_session`` unless that's none or
    the one its connection views: ``viewing_id``, or the workspace's open session ``open_id``
    when that's none."""
    viewed = open_id if viewing_id is None else viewing_id
    if addressed is None or addressed == viewed:
        return
    if viewing_id is None:
        message = f"Session {addressed!r} isn't open; the open session is {viewed}."
    else:
        message = f"Session {addressed!r} isn't the one viewed; this connection views {viewed}."
    raise Refused(WRONG_SESSION, message)


def record_name(session_id: str, record: SessionRecord | Unreadable) -> str:
    """The name of the session ``session_id`` saved as ``record``; an unreadable one goes by its
    id."""
    return record.name if isinstance(record, SessionRecord) else session_id


def session_name(name: str | None) -> str | None:
    """``name`` as a session is named, without the spaces around it; none when it's none or
    empty."""
    return (name or "").strip() or None


def locked_message(name: str, action: str = "open") -> str:
    """Why the user can't ``action`` the session ``name`` while another orbit has it open."""
    return f"Can't {action} \"{name}\": it's open in another orbit."


def missing_message(session_id: str) -> str:
    """Why the session ``session_id``, which isn't saved, can't be opened."""
    return f"There's no saved session {session_id!r}."


def resumed_notes(record: SessionRecord, interrupted: int) -> tuple[str, ...]:
    """What to tell the user on opening ``record``, in which ``interrupted`` tasks were
    cancelled because they were running when it was last saved."""
    resumed = f'Resumed "{record.name}" (last active {short_time(record.last_active)})'
    if interrupted == 0:
        return (resumed,)
    if interrupted == 1:
        return resumed, "1 task was interrupted and is cancelled."
    return resumed, f"{interrupted} tasks were interrupted and are cancelled."


def drop_removed_tasks(record: SessionRecord) -> SessionRecord:
    """``record`` without its tasks for :data:`REMOVED_ROLE`, whatever their status."""
    kept = tuple(state for state in record.tasks if state.task.role != REMOVED_ROLE)
    return record.model_copy(update={"tasks": kept})


def dropped_notes(record: SessionRecord) -> tuple[str, ...]:
    """What to tell the user on opening ``record`` of the tasks :func:`drop_removed_tasks`
    drops from it: :data:`DROPPED_TASKS_NOTE` once if it drops any, nothing otherwise."""
    dropped = any(state.task.role == REMOVED_ROLE for state in record.tasks)
    return (DROPPED_TASKS_NOTE,) if dropped else ()


def reviews_cancelled_at_upgrade(record: SessionRecord) -> tuple[str, ...]:
    """The ids of ``record``'s reviews that an upgrade cancelled, to lens reviewers or past a
    retired role such as the super-reviewer, and that haven't ended in its review lane yet, as
    their batches are still open: those the session opened still has to end, as if they
    suggested nothing."""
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
    """What to tell the user of ``record``'s reviews ``cancelled`` at the upgrade to lens
    reviewers: the commits they leave unreviewed, abbreviated, each once; nothing if none were
    cancelled."""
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
    """Whether a role's saved ``conversation``, if it has one, ran on another runtime than
    ``runtime``, the one its role runs on now, so it can't be carried on."""
    return conversation is not None and conversation.runtime != runtime


def runtime_changed_message(role: str, saved: str, runtime: str) -> str:
    """Why the conversational role ``role`` can't be messaged: its saved conversation is from the
    runtime ``saved``, and it now runs on ``runtime``."""
    return (
        f"The {role}'s saved conversation is from {saved}, and it now runs on {runtime}; "
        f"reset it (ctrl+n on its tab) to start one on {runtime}."
    )


def resumed_settings(saved: Settings, given: Settings, pinned: Collection[str]) -> Settings:
    """The settings to resume a session ``saved`` with: those settings, except the ones
    ``pinned``, by field name, which are as ``given``."""
    return saved.updated({name: getattr(given, name) for name in pinned})


def imported_note(count: int, sessions: str, folder: str) -> str:
    """The note that ``count`` sessions saved as files in the folder ``sessions`` were imported,
    and that the folder is now named ``folder``."""
    return (
        f"Imported {count} saved {noun(count, 'session')} from {sessions}; "
        f"the old folder is now {folder}."
    )
