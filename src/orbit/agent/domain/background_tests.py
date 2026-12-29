import string
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Literal, assert_never

from orbit.agent.domain.verification import BackgroundSwitch, StepFailed, StepOutcome, StepPassed
from orbit.protocol import (
    ACTIVE_STATUSES,
    MANUAL_ORIGIN,
    PLANNER_ORIGIN,
    STORAGE_FAILED,
    AgentExitReason,
    ErrorOccurred,
    Event,
    HabitatChanged,
    MessageSent,
    OwnershipDeclined,
    OwnershipTaken,
    TaskChanged,
    TaskListChanged,
    TaskState,
)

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


RoundEnding = Literal["finished", "more", "broken", "overtime", "stopped"]

RoundSetup = Literal["first_is_setup", "no_setup"]

Asked = Literal["asked", "not_asked"]

Readiness = Literal["ready", "read_only", "halted", "no_habitat"]

BackgroundEnabled = Literal["on", "off"]

SettledWhy = Literal["finished", "broken", "cancelled"]

Running = Literal["running", "not_running"]

Due = Literal["due", "not_due"]

RoundProgress = Literal["waiting", "started"]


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
    commit: str
    enabled: BackgroundEnabled


def is_due(inputs: DueInputs) -> bool:
    return can_be_due(
        inputs.switch, inputs.asked, inputs.readiness, inputs.use, inputs.enabled
    ) and not is_settled_at(inputs.settled, inputs.commit)


def can_be_due(
    switch: BackgroundSwitch,
    asked: Asked,
    readiness: Readiness,
    use: UseState,
    enabled: BackgroundEnabled,
) -> bool:
    """Whether a test could be due at some commit: :func:`is_due` without its settlement."""
    return enabled == "on" and readiness == "ready" and is_wanted(switch, asked, use)


def is_settled_at(settled: Settled | None, commit: str) -> bool:
    return settled is not None and settled.commit == commit


def is_wanted(switch: BackgroundSwitch, asked: Asked, use: UseState) -> bool:
    if asked == "asked":
        return switch != "none"
    return switch == "on" and not isinstance(use, NotInUse)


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
    """The earliest time after ``now`` that a test may start again or a workspace stops being
    in use, if any."""
    ends = (use.until for use in uses if isinstance(use, RecentlyUsed))
    later = [at for at in (*restarts, *ends) if at is not None and at > now]
    return min(later, default=None)


_DUE_CHANGES = (
    TaskChanged,
    TaskListChanged,
    MessageSent,
    OwnershipTaken,
    OwnershipDeclined,
    HabitatChanged,
)


def can_change_due(event: Event) -> bool:
    """Whether ``event`` can change which background tests are due: a task's or the task list's
    change, a landing's checks reload included, a message, the read-only state, the habitat, or a
    storage halt."""
    if isinstance(event, ErrorOccurred):
        return event.code == STORAGE_FAILED
    return isinstance(event, _DUE_CHANGES)


def word_round_broken(set_name: str, reason: str) -> str:
    sentence = reason.rstrip(string.whitespace + ".")
    return f"Background test {set_name} is broken: {sentence}. It waits until the branch moves."


def word_round_cancelled(set_name: str) -> str:
    return f"Background test {set_name} cancelled; it waits until the branch moves."
