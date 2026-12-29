import math
import string
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any, Literal, assert_never

from orbit.agent.domain.tool_arguments import read_number, read_strings
from orbit.agent.domain.triggers import is_review_task
from orbit.agent.domain.verification import (
    BackgroundSwitch,
    CheckSet,
    StepFailed,
    StepOutcome,
    StepPassed,
)
from orbit.protocol import (
    ACTIVE_STATUSES,
    BACKGROUND_BROKEN,
    BACKGROUND_CANCELLED,
    BACKGROUND_FINISHED,
    BACKGROUND_NOT_IN_USE,
    BACKGROUND_NOT_READY,
    BACKGROUND_OFF,
    BACKGROUND_RESTING,
    BACKGROUND_RUNNING,
    BACKGROUND_WAITING,
    FINAL_STATUSES,
    MANUAL_ORIGIN,
    PLANNER_ORIGIN,
    STORAGE_FAILED,
    AgentExitReason,
    BackgroundSetEntry,
    BackgroundSetState,
    ErrorOccurred,
    Event,
    HabitatChanged,
    MessageSent,
    OwnershipDeclined,
    OwnershipTaken,
    TaskChanged,
    TaskListChanged,
    TaskMerged,
    TaskState,
    TaskStatus,
)
from orbit.protocol.status_words import BACKGROUND_TURNED_OFF
from orbit.wording import shorten_commit

IN_USE_WINDOW = timedelta(hours=1)

ROUND_LENGTH = timedelta(minutes=30)

ROUND_OVERTIME = timedelta(minutes=1)

RESTART_GAP = timedelta(minutes=1)

BACKGROUND_SECONDS_VARIABLE = "ORBIT_BACKGROUND_SECONDS"

FINISHED_EXIT = 0

MORE_EXIT = 75

BACKGROUND_AGENT_PREFIX = "background-"

COUNTED_ORIGINS = frozenset({MANUAL_ORIGIN, PLANNER_ORIGIN})


@dataclass(frozen=True)
class Working:
    pass


@dataclass(frozen=True)
class RecentlyUsed:
    until: datetime


@dataclass(frozen=True)
class NotInUse:
    pass


UseState = Working | RecentlyUsed | NotInUse


def find_use_state(
    now: datetime,
    opened_at: datetime,
    last_message_at: datetime | None,
    tasks: Iterable[TaskState],
) -> UseState:
    """Whether the workspace opened at ``opened_at`` is in use at ``now``, from the person's last
    message to it and its tasks; only those of :data:`COUNTED_ORIGINS` count, and only once
    they ended at or after it opened."""
    counted = tuple(task for task in tasks if task.origin in COUNTED_ORIGINS)
    if any(task.status in ACTIVE_STATUSES for task in counted):
        return Working()
    return find_recent_use(now, find_last_use(opened_at, last_message_at, counted))


def find_recent_use(now: datetime, last_use: datetime | None) -> RecentlyUsed | NotInUse:
    if last_use is None or now >= last_use + IN_USE_WINDOW:
        return NotInUse()
    return RecentlyUsed(until=last_use + IN_USE_WINDOW)


def find_last_use(
    opened_at: datetime, last_message_at: datetime | None, counted: Iterable[TaskState]
) -> datetime | None:
    ends = (task.ended_at for task in counted if task.ended_at is not None)
    messages = () if last_message_at is None else (last_message_at,)
    return max((*(end for end in ends if end >= opened_at), *messages), default=None)


def name_background_agent(set_name: str) -> str:
    return f"{BACKGROUND_AGENT_PREFIX}{set_name}"


@dataclass(frozen=True)
class BackgroundTest:
    workspace_id: str
    set_name: str


def drop_workspace_tests[T](
    items: Mapping[BackgroundTest, T], workspace_id: str
) -> dict[BackgroundTest, T]:
    return {test: item for test, item in items.items() if test.workspace_id != workspace_id}


RoundEnding = Literal["finished", "more", "broken", "overtime", "stopped"]

RoundSetup = Literal["first_is_setup", "no_setup"]

Asked = Literal["asked", "not_asked"]

Readiness = Literal["ready", "read_only", "halted", "no_habitat"]

Writability = Literal["writable", "read_only"]

StorageState = Literal["running", "halted"]

HabitatProof = Literal["proven", "unproven"]

BackgroundEnabled = Literal["on", "off"]

Serving = Literal["served", "removed", "closing"]

SettledWhy = Literal["finished", "broken", "cancelled"]

Running = Literal["running", "not_running"]

Due = Literal["due", "not_due"]

RoundProgress = Literal["waiting", "started"]


def find_readiness(
    writability: Writability, storage: StorageState, habitat: HabitatProof
) -> Readiness:
    if writability == "read_only":
        return "read_only"
    if storage == "halted":
        return "halted"
    if habitat == "unproven":
        return "no_habitat"
    return "ready"


def find_background_sets(sets: Iterable[CheckSet]) -> tuple[CheckSet, ...]:
    return tuple(each for each in sets if each.background != "none")


@dataclass(frozen=True)
class Settled:
    commit: str
    why: SettledWhy


@dataclass(frozen=True)
class RoundJudgement:
    ending: RoundEnding
    reason: str


def judge_round(outcomes: Sequence[StepOutcome], setup: RoundSetup) -> RoundJudgement:
    """How a round whose setup, if ``setup`` says it has one, and steps came out as ``outcomes``,
    in order up to the first that didn't pass, ended, and for a broken one, that outcome's
    output."""
    unpassed = next(
        (
            (index, outcome)
            for index, outcome in enumerate(outcomes)
            if not isinstance(outcome, StepPassed)
        ),
        None,
    )
    if unpassed is None:
        return RoundJudgement("finished", "")
    return judge_unpassed(*unpassed, setup)


def judge_unpassed(index: int, outcome: StepOutcome, setup: RoundSetup) -> RoundJudgement:
    is_setup = setup == "first_is_setup" and index == 0
    if is_more_to_do(outcome) and not is_setup:
        return RoundJudgement("more", "")
    return RoundJudgement("broken", outcome.output)


def is_more_to_do(outcome: StepOutcome) -> bool:
    return isinstance(outcome, StepFailed) and outcome.exit_status == MORE_EXIT


def find_round_variables(length: timedelta) -> Mapping[str, str]:
    return {BACKGROUND_SECONDS_VARIABLE: str(int(length.total_seconds()))}


@dataclass(frozen=True)
class DueInputs:
    switch: BackgroundSwitch
    asked: Asked
    readiness: Readiness
    use: UseState
    settled: Settled | None
    commit: str | None
    enabled: BackgroundEnabled


def is_due(inputs: DueInputs) -> bool:
    """Whether a test wants a round at its branch's ``commit``, never while that isn't known."""
    return (
        inputs.commit is not None
        and can_be_due(inputs.switch, inputs.asked, inputs.readiness, inputs.use, inputs.enabled)
        and not is_settled_at(inputs.settled, inputs.commit)
    )


def can_be_due(
    switch: BackgroundSwitch,
    asked: Asked,
    readiness: Readiness,
    use: UseState,
    enabled: BackgroundEnabled,
) -> bool:
    """Whether a test could be due at some commit: :func:`is_due` without its settlement."""
    return enabled == "on" and readiness == "ready" and is_wanted(switch, asked, use)


def is_settled_at(settled: Settled | None, commit: str | None) -> bool:
    return settled is not None and settled.commit == commit


def is_wanted(switch: BackgroundSwitch, asked: Asked, use: UseState) -> bool:
    if asked == "asked":
        return switch != "none"
    return switch == "on" and not isinstance(use, NotInUse)


RoundShown = Literal["started", "waiting", "none"]


@dataclass(frozen=True)
class SetStateInputs:
    """What :func:`find_set_state` reads of a test: what :func:`is_due` reads, its ``commit``
    none while the branch's isn't known, whether a round is ``started``, ``waiting`` for memory
    or the checkout or ``none``, when it may start again, ``restart_at``, and ``now``."""

    due: DueInputs
    round: RoundShown
    restart_at: datetime | None
    now: datetime


_SETTLED_STATES: Mapping[SettledWhy, BackgroundSetState] = {
    "finished": BACKGROUND_FINISHED,
    "broken": BACKGROUND_BROKEN,
    "cancelled": BACKGROUND_CANCELLED,
}


def find_set_state(inputs: SetStateInputs) -> BackgroundSetState:
    """How a background set stands, as :func:`is_due` and the rounds see it: ``off`` while
    background tests are turned off, ``running`` with a round started, why it isn't wanted or
    ready, how it settled at the branch's commit, and otherwise ``waiting`` for a place, or
    ``resting`` within :data:`RESTART_GAP` of its last start."""
    due = inputs.due
    if due.enabled == "off":
        return BACKGROUND_OFF
    if inputs.round == "started":
        return BACKGROUND_RUNNING
    if not can_be_due(due.switch, due.asked, due.readiness, due.use, due.enabled):
        return find_unwanted_state(due)
    if due.settled is not None and is_settled_at(due.settled, due.commit):
        return _SETTLED_STATES[due.settled.why]
    return find_due_state(inputs)


def show_background_set(
    check_set: CheckSet, inputs: SetStateInputs, asked: AskedRun | None
) -> BackgroundSetEntry:
    """The catalog's entry for the background set ``check_set``, standing as ``inputs`` say,
    with the end of the run ``asked`` for it, if any."""
    return BackgroundSetEntry(
        name=check_set.name,
        switch="on" if check_set.background == "on" else "off",
        state=find_set_state(inputs),
        asked_until=None if asked is None else asked.until,
    )


def find_unwanted_state(due: DueInputs) -> BackgroundSetState:
    if is_wanted(due.switch, due.asked, due.use):
        return BACKGROUND_NOT_READY
    return BACKGROUND_OFF if due.switch == "off" else BACKGROUND_NOT_IN_USE


def find_due_state(inputs: SetStateInputs) -> BackgroundSetState:
    resting = inputs.restart_at is not None and inputs.now < inputs.restart_at
    if inputs.round == "none" and resting:
        return BACKGROUND_RESTING
    return BACKGROUND_WAITING


STOPPING_READINESSES: frozenset[Readiness] = frozenset({"halted", "read_only"})


def is_round_unwanted(progress: RoundProgress, due: Due, readiness: Readiness | None) -> bool:
    """Whether a round at ``progress`` is to be cancelled: one still waiting once its test isn't
    due, one started only once its workspace, if still served at ``readiness``, is halted or
    read-only."""
    if progress == "waiting":
        return due == "not_due"
    return readiness in STOPPING_READINESSES


@dataclass(frozen=True)
class Waiting:
    test: BackgroundTest
    since: datetime
    last_started_at: datetime | None


def find_restart_at(last_started_at: datetime | None) -> datetime | None:
    return None if last_started_at is None else last_started_at + RESTART_GAP


def choose_starts(
    waiting: Sequence[Waiting], running: Collection[BackgroundTest], limit: int, now: datetime
) -> tuple[BackgroundTest, ...]:
    """The tests of ``waiting`` to start at ``now``, oldest first, within ``limit`` tests running
    at once, 0 meaning any number."""
    startable = sorted(
        (each for each in waiting if is_startable(each, running, now)),
        key=lambda each: (each.since, each.test.workspace_id, each.test.set_name),
    )
    places = len(startable) if limit == 0 else max(limit - len(running), 0)
    return tuple(each.test for each in startable[:places])


def is_startable(waiting: Waiting, running: Collection[BackgroundTest], now: datetime) -> bool:
    restart_at = find_restart_at(waiting.last_started_at)
    return waiting.test not in running and (restart_at is None or restart_at <= now)


@dataclass(frozen=True)
class Standing:
    since: datetime | None = None
    last_started_at: datetime | None = None
    settled: Settled | None = None


def note_due(standing: Standing, running: Running, due: Due, now: datetime) -> Standing:
    """The test's standing at ``now``: as it was while its round runs, waiting since it first
    became due, which is ``now`` if it wasn't waiting, and not waiting once not due."""
    if running == "running":
        return standing
    if due == "not_due":
        return replace(standing, since=None)
    return standing if standing.since is not None else replace(standing, since=now)


def find_waiting(test: BackgroundTest, standing: Standing) -> Waiting | None:
    if standing.since is None:
        return None
    return Waiting(test, standing.since, standing.last_started_at)


def start_round(standing: Standing, at: datetime) -> Standing:
    """The test's standing once its round started ``at``, no longer waiting, so its next wait
    counts from when that round ends."""
    return replace(standing, since=None, last_started_at=at)


def end_round(standing: Standing, ending: RoundEnding, commit: str, now: datetime) -> Standing:
    """The test's standing once its round on ``commit`` ended ``ending`` at ``now``: settled at
    that commit and no longer waiting once finished or broken, waiting since ``now`` with more to
    do, as it was once stopped."""
    match ending:
        case "finished" | "broken":
            return replace(standing, since=None, settled=Settled(commit, ending))
        case "more" | "overtime":
            return replace(standing, since=now)
        case "stopped":
            return standing
        case unexpected:
            assert_never(unexpected)


def settle_cancelled(standing: Standing, commit: str) -> Standing:
    return replace(standing, settled=Settled(commit, "cancelled"))


def find_exit_reason(ending: RoundEnding) -> AgentExitReason:
    """How the agent a round shows as exits once the round ended ``ending``."""
    match ending:
        case "finished" | "more" | "overtime":
            return "finished"
        case "broken":
            return "crashed"
        case "stopped":
            return "killed"
        case unexpected:
            assert_never(unexpected)


CancelledBy = Literal["user", "orbit"]


@dataclass(frozen=True)
class RoundEnded:
    ending: RoundEnding
    commit: str
    reason: str


@dataclass(frozen=True)
class RoundCancelled:
    by: CancelledBy


@dataclass(frozen=True)
class RoundRaised:
    pass


RoundOutcome = RoundEnded | RoundCancelled | RoundRaised


@dataclass(frozen=True)
class RoundClosing:
    standing: Standing
    exit_reason: AgentExitReason | None
    note: str | None


def close_round(
    standing: Standing,
    outcome: RoundOutcome,
    started_on: str | None,
    set_name: str,
    now: datetime,
) -> RoundClosing:
    """What the round of ``set_name``'s test, started on the commit ``started_on`` or not
    started, leaves once it came out ``outcome`` at ``now``: the test's standing, how its agent
    exits, if it showed as one, and what the workspace hears, if anything."""
    match outcome:
        case RoundEnded(ending, commit, reason):
            return RoundClosing(
                end_round(standing, ending, commit, now),
                find_started_exit(started_on, find_exit_reason(ending)),
                word_round_broken(set_name, reason) if ending == "broken" else None,
            )
        case RoundCancelled(by):
            return close_cancelled(standing, by, started_on, set_name)
        case RoundRaised():
            return RoundClosing(standing, find_started_exit(started_on, "crashed"), None)
        case unexpected:
            assert_never(unexpected)


def close_cancelled(
    standing: Standing, by: CancelledBy, started_on: str | None, set_name: str
) -> RoundClosing:
    if by == "orbit" or started_on is None:
        return RoundClosing(standing, find_started_exit(started_on, "killed"), None)
    return RoundClosing(
        settle_cancelled(standing, started_on), "killed", word_round_cancelled(set_name)
    )


def find_started_exit(started_on: str | None, reason: AgentExitReason) -> AgentExitReason | None:
    return None if started_on is None else reason


def find_wake_at(
    now: datetime, restarts: Iterable[datetime | None], uses: Iterable[UseState]
) -> datetime | None:
    """The earliest time after ``now`` of ``restarts``, when a test may start again or a run
    asked for ends, or when a workspace stops being in use, if any."""
    ends = (use.until for use in uses if isinstance(use, RecentlyUsed))
    later = [at for at in (*restarts, *ends) if at is not None and at > now]
    return min(later, default=None)


DueChange = Literal["none", "due", "branch"]

TaskRole = Literal["review", "other"]

_DUE_ONLY_CHANGES = (MessageSent, OwnershipTaken, OwnershipDeclined)

_BRANCH_CHANGES = (TaskListChanged, TaskMerged, HabitatChanged)


def find_due_change(event: Event) -> DueChange:
    """What ``event`` can change of the background tests: ``branch`` when it may also have moved
    the workspace's branch, as a landing, a task ending, the task list's change (a landing's
    checks reload included) or the habitat's change (a landed proposal included) may; ``due``
    when it can change only which tests are due, as a task going, a message, the read-only state
    or a storage halt can; ``none`` otherwise."""
    if isinstance(event, TaskChanged):
        return _find_task_due_change(event.task)
    if isinstance(event, _BRANCH_CHANGES):
        return "branch"
    return "due" if is_due_only_change(event) else "none"


def _find_task_due_change(task: TaskState) -> DueChange:
    return "due" if task.status in ACTIVE_STATUSES else "branch"


@dataclass(frozen=True)
class TaskMark:
    status: TaskStatus
    ended_at: datetime | None
    role: TaskRole


def mark_task(task: TaskState) -> TaskMark:
    return TaskMark(task.status, task.ended_at, "review" if is_review_task(task) else "other")


def find_task_change(previous: TaskMark | None, task: TaskState) -> DueChange:
    """What ``task``'s change can change of the background tests: ``none`` when it keeps the
    status and end ``previous`` marked, as a turn's usage does, and otherwise what
    :func:`find_due_change` says of it."""
    if previous == mark_task(task):
        return "none"
    return _find_task_due_change(task)


def has_review_settled(previous: TaskMark | None, task: TaskState) -> bool:
    """Whether ``task`` is a review's task that reached a final status since ``previous``."""
    was_final = previous is not None and previous.status in FINAL_STATUSES
    return is_review_task(task) and task.status in FINAL_STATUSES and not was_final


def is_review_withdrawn(previous: TaskMark | None) -> bool:
    """Whether removing the task ``previous`` marked takes away a review's task that wasn't
    final yet."""
    return (
        previous is not None and previous.role == "review" and previous.status not in FINAL_STATUSES
    )


def has_any_review_settled(
    marks: Mapping[str, TaskMark], changed: Iterable[TaskState], removed: Iterable[str]
) -> bool:
    """Whether a review's task settled among ``changed``, against the ``marks`` noted before,
    or was withdrawn among the ``removed`` ids."""
    return any(has_review_settled(marks.get(task.id), task) for task in changed) or any(
        is_review_withdrawn(marks.get(task_id)) for task_id in removed
    )


def is_look_stale(
    looked_at: datetime, now: datetime, use: UseState, times: Iterable[datetime | None]
) -> bool:
    """Whether a look at a workspace at ``looked_at``, which found ``use``, needs taking again at
    ``now`` without an event: its recent use ran out, or one of ``times``, when one of its tests
    may start again or a run asked for ends, came since."""
    ends = (use.until,) if isinstance(use, RecentlyUsed) else ()
    return any(at is not None and looked_at < at <= now for at in (*ends, *times))


def is_due_only_change(event: Event) -> bool:
    if isinstance(event, ErrorOccurred):
        return event.code == STORAGE_FAILED
    return isinstance(event, _DUE_ONLY_CHANGES)


def word_round_broken(set_name: str, reason: str) -> str:
    sentence = reason.rstrip(string.whitespace + ".")
    return f"Background test {set_name} is broken: {sentence}. It waits until the branch moves."


def word_round_cancelled(set_name: str) -> str:
    return f"Background test {set_name} cancelled; it waits until the branch moves."


ASKED_LENGTH = timedelta(hours=8)

MAX_ASKED_LENGTH = timedelta(weeks=1)

HOUR = timedelta(hours=1)

BACKGROUND_TESTS_OFF = (
    f"{BACKGROUND_TURNED_OFF.removesuffix('.')}: background_tests = false in its config.toml."
)

NO_SETS_NAMED = "Name at least one background set."

WORKSPACE_REMOVED = "This workspace is being removed from Orbit, so it runs no background tests."

ORBIT_CLOSING = "Orbit is closing, so it runs no background tests."

_SERVING_REFUSALS: Mapping[Serving, str] = {
    "removed": WORKSPACE_REMOVED,
    "closing": ORBIT_CLOSING,
}

HOURS_REFUSAL = f"Give between 0 and {MAX_ASKED_LENGTH / HOUR:g} hours."

NO_BACKGROUND_SETS = (
    "This project has no background sets; a set becomes one with background = true or false in"
    " its [verification.sets.<name>] table."
)


@dataclass(frozen=True)
class HoursOutOfRange:
    pass


AskedLength = timedelta | HoursOutOfRange


@dataclass(frozen=True)
class BackgroundAsk:
    names: tuple[str, ...]
    length: AskedLength


def read_background_ask(arguments: Mapping[str, Any]) -> BackgroundAsk:
    """The sets and length a ``run_background_tests`` call's ``arguments`` ask for, each set
    once; hours that aren't a number, or a finite one between 0 and a week, read as
    :class:`HoursOutOfRange`, which :func:`decide_background_ask` refuses."""
    return BackgroundAsk(
        tuple(dict.fromkeys(read_strings(arguments, "sets"))),
        read_ask_length(read_number(arguments, "hours", ASKED_LENGTH / HOUR)),
    )


def read_ask_length(hours: float) -> AskedLength:
    if not (math.isfinite(hours) and 0 <= hours <= MAX_ASKED_LENGTH / HOUR):
        return HoursOutOfRange()
    return timedelta(hours=hours)


@dataclass(frozen=True)
class AskRefused:
    reason: str


@dataclass(frozen=True)
class StartAsk:
    names: tuple[str, ...]
    length: timedelta


@dataclass(frozen=True)
class StopAsk:
    names: tuple[str, ...]


AskDecision = AskRefused | StartAsk | StopAsk


def decide_background_ask(
    names: Sequence[str],
    sets: Sequence[CheckSet],
    length: AskedLength,
    enabled: BackgroundEnabled,
    serving: Serving,
) -> AskDecision:
    """What asking for the background sets ``names`` for ``length`` does: refused when background
    tests are off, the workspace isn't served, no set is named, the hours are out of range or a
    name isn't a background set, in that order; stopping their runs for no time, or starting
    them."""
    refusal = check_ask_preconditions(names, enabled, serving)
    if refusal is not None:
        return AskRefused(refusal)
    match length:
        case HoursOutOfRange():
            return AskRefused(HOURS_REFUSAL)
        case _:
            return decide_named_ask(names, sets, length)


def check_ask_preconditions(
    names: Sequence[str], enabled: BackgroundEnabled, serving: Serving
) -> str | None:
    if enabled == "off":
        return BACKGROUND_TESTS_OFF
    if serving != "served":
        return _SERVING_REFUSALS[serving]
    if not names:
        return NO_SETS_NAMED
    return None


def decide_named_ask(
    names: Sequence[str], sets: Sequence[CheckSet], length: timedelta
) -> AskDecision:
    refusal = check_background_names(names, sets)
    if refusal is not None:
        return AskRefused(refusal)
    if length == timedelta(0):
        return StopAsk(tuple(names))
    return StartAsk(tuple(names), length)


def check_background_names(names: Sequence[str], sets: Sequence[CheckSet]) -> str | None:
    background = tuple(each.name for each in sets)
    unknown = tuple(name for name in names if name not in background)
    if not unknown:
        return None
    if not background:
        return NO_BACKGROUND_SETS
    return f"{word_not_background(unknown)}; the background sets are {', '.join(background)}."


def word_not_background(names: Sequence[str]) -> str:
    if len(names) == 1:
        return f"{names[0]} isn't a background set"
    return f"{', '.join(names)} aren't background sets"


@dataclass(frozen=True)
class AskedRun:
    until: datetime
    length: timedelta


def ask_run(length: timedelta, now: datetime) -> AskedRun:
    return AskedRun(now + length, length)


@dataclass(frozen=True)
class AskFinished:
    commit: str


@dataclass(frozen=True)
class AskTimeUp:
    length: timedelta


@dataclass(frozen=True)
class AskStopped:
    pass


@dataclass(frozen=True)
class AskCancelled:
    pass


@dataclass(frozen=True)
class AskBroken:
    pass


AskEnd = AskFinished | AskTimeUp | AskStopped | AskCancelled | AskBroken


def find_ask_end(
    asked: AskedRun, settled: Settled | None, commit: str | None, now: datetime
) -> AskEnd | None:
    """Why the run asked for as ``asked`` ends at ``now``, with its test standing ``settled`` and
    its branch at ``commit``, if known: settled there, or its time up; or none while it goes on."""
    if settled is not None and settled.commit == commit:
        return find_settled_end(settled)
    if now >= asked.until:
        return AskTimeUp(asked.length)
    return None


def find_settled_end(settled: Settled) -> AskEnd:
    match settled.why:
        case "finished":
            return AskFinished(settled.commit)
        case "broken":
            return AskBroken()
        case "cancelled":
            return AskCancelled()
        case unexpected:
            assert_never(unexpected)


def end_ask_on(outcome: RoundOutcome, started_on: str | None) -> AskEnd | None:
    """Why a round that came out ``outcome``, started on the commit ``started_on`` or not
    started, ends the run asked for its test, whatever the branch's commit: broken, or cancelled
    by the person once started."""
    match outcome:
        case RoundEnded(ending="broken"):
            return AskBroken()
        case RoundCancelled(by="user") if started_on is not None:
            return AskCancelled()
        case _:
            return None


def word_hours(length: timedelta) -> str:
    return f"{length / HOUR:g} hours"


def word_asked_started(names: Sequence[str], length: timedelta) -> str:
    return f"Background tests started: {', '.join(names)}, for {word_hours(length)}."


def word_asked_ended(set_name: str, why: AskEnd) -> str:
    return f"Background test {set_name} ended: {word_ask_end(why)}."


_SETTLED_ASK_ENDS: Mapping[AskEnd, str] = {
    AskStopped(): "it was stopped",
    AskCancelled(): "its round was cancelled",
    AskBroken(): "it's broken",
}


def word_ask_end(why: AskEnd) -> str:
    match why:
        case AskFinished(commit):
            return f"it finished at {shorten_commit(commit)}"
        case AskTimeUp(length):
            return f"its {word_hours(length)} were up"
        case _:
            return _SETTLED_ASK_ENDS[why]


def word_ask_accepted(ask: StartAsk | StopAsk) -> str:
    listed = ", ".join(ask.names)
    match ask:
        case StopAsk():
            return f"Stopped {listed}."
        case StartAsk(length=length):
            return word_ask_started(listed, length)
        case unexpected:
            assert_never(unexpected)


def word_ask_started(listed: str, length: timedelta) -> str:
    minutes = int(ROUND_LENGTH.total_seconds()) // 60
    return (
        f"Running {listed} for {word_hours(length)}. Each round lasts {minutes} minutes; the run"
        " ends when a set has nothing left to test at the branch's latest commit, when the time is"
        " up, or when you stop it with hours = 0. Rounds wait while the workspace is read-only,"
        " halted or has no proven habitat."
    )


AskOutcome = Literal["accepted", "refused"]


@dataclass(frozen=True)
class AskAnswer:
    """The reply to ``run_background_tests``, its ``message``, and whether the ask was taken or
    refused, its ``outcome``."""

    message: str
    outcome: AskOutcome


BACKGROUND_OFF_ANSWER = AskAnswer(BACKGROUND_TESTS_OFF, "refused")
