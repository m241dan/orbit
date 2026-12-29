import asyncio
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from functools import partial
from typing import Literal, Protocol, assert_never

from orbit.agent.application.background_reports import (
    FindingsReporter,
    ReportEnd,
    count_report,
)
from orbit.agent.application.keeper import Clock
from orbit.agent.application.ports import (
    FindingsUnread,
    RoundEnd,
    RoundRequest,
    RoundStart,
    TreeFailed,
)
from orbit.agent.application.set_trace import RoundTrace, RoundTraces
from orbit.agent.domain.background_findings import FindingsRead, find_skipped_notice
from orbit.agent.domain.background_tests import (
    BACKGROUND_OFF_ANSWER,
    ROUND_LENGTH,
    AskAnswer,
    Asked,
    AskedLength,
    AskedRun,
    AskEnd,
    AskRefused,
    AskStopped,
    BackgroundEnabled,
    BackgroundTest,
    CancelledBy,
    DueChange,
    DueInputs,
    Readiness,
    RoundCancelled,
    RoundEnded,
    RoundOutcome,
    RoundRaised,
    RoundShown,
    Serving,
    SetStateInputs,
    Standing,
    StartAsk,
    StopAsk,
    TaskMark,
    UseState,
    Waiting,
    ask_run,
    can_be_due,
    choose_starts,
    close_round,
    decide_background_ask,
    end_ask_on,
    find_ask_end,
    find_due_change,
    find_restart_at,
    find_task_change,
    find_waiting,
    find_wake_at,
    has_any_review_settled,
    is_due,
    is_look_stale,
    is_round_unwanted,
    mark_task,
    name_background_agent,
    note_due,
    show_background_set,
    start_round,
    word_ask_accepted,
    word_asked_ended,
    word_asked_started,
)
from orbit.agent.domain.checker_agents import CHECKER_ROLE
from orbit.agent.domain.verification import CheckSet
from orbit.execution import ignore_awaited
from orbit.execution.cancelling import stop_all
from orbit.execution.keyed_jobs import KeyedJobs
from orbit.execution.racing import run_unless
from orbit.execution.sleeping import Sleep
from orbit.protocol import (
    STARTUP_TASK,
    AgentExited,
    AgentStarted,
    BackgroundSetEntry,
    BackgroundSettings,
    Event,
    RunningAgent,
    TaskChanged,
    TaskListChanged,
)
from orbit.tracing import (
    AttributeKey,
    SpanName,
    Telemetry,
    current_span,
    no_span,
)


class BackgroundWorkspace(Protocol):
    """A served workspace as background rounds see it."""

    @property
    def workspace_id(self) -> str: ...

    def find_background_sets(self) -> tuple[CheckSet, ...]: ...

    def find_background_readiness(self) -> Readiness: ...

    def find_use_state(self) -> UseState: ...

    async def find_branch_commit(self) -> str:
        """The latest commit of the workspace's branch. Raises :class:`TreeFailed` when it can't
        be read."""
        ...

    async def run_background_round(
        self, request: RoundRequest, started: Callable[[RoundStart], None]
    ) -> RoundEnd: ...

    async def read_findings(self, set_name: str) -> FindingsRead:
        """Read the findings folder of the background set ``set_name``. Raises
        :class:`FindingsUnread` when it can't be listed."""
        ...

    @property
    def findings_reporter(self) -> FindingsReporter: ...

    def note(self, message: str) -> None: ...

    def publish(self, event: Event) -> None: ...


class BackgroundTests(Protocol):
    """The background rounds a workspace host reaches, each call naming the host's own
    workspace."""

    def kick_for(self, workspace_id: str) -> None: ...

    def find_agents(self, workspace_id: str) -> tuple[RunningAgent, ...]: ...

    def cancel(self, workspace_id: str, agent_id: str) -> bool: ...

    def ask(
        self, workspace: BackgroundWorkspace, names: Sequence[str], length: AskedLength
    ) -> AskAnswer: ...


class NoBackgroundTests:
    """Background tests for a host no control plane serves: none run, and every ask is refused
    as when they're turned off."""

    def kick_for(self, workspace_id: str) -> None:
        pass

    def find_agents(self, workspace_id: str) -> tuple[RunningAgent, ...]:
        return ()

    def cancel(self, workspace_id: str, agent_id: str) -> bool:
        return False

    def ask(self, workspace: object, names: Sequence[str], length: AskedLength) -> AskAnswer:
        return BACKGROUND_OFF_ANSWER


@dataclass(frozen=True)
class _Round:
    task: asyncio.Task[None]
    commit: str
    trace: RoundTrace
    start: RoundStart | None = None
    cancelled_by: CancelledBy = "orbit"


def _name_tests(workspace_id: str, names: Sequence[str]) -> tuple[BackgroundTest, ...]:
    return tuple(BackgroundTest(workspace_id, name) for name in names)


def _show_agent(test: BackgroundTest) -> RunningAgent:
    return RunningAgent(
        agent_id=name_background_agent(test.set_name), role=CHECKER_ROLE, task_id=STARTUP_TASK
    )


def _is_running_agent(test: BackgroundTest, round_: _Round, workspace_id: str) -> bool:
    return test.workspace_id == workspace_id and round_.start is not None and not round_.task.done()


@dataclass(frozen=True)
class _Look:
    workspace: BackgroundWorkspace
    sets: tuple[CheckSet, ...]
    readiness: Readiness
    use: UseState
    at: datetime


def _look_at(workspace: BackgroundWorkspace, now: datetime) -> _Look:
    return _Look(
        workspace,
        workspace.find_background_sets(),
        workspace.find_background_readiness(),
        workspace.find_use_state(),
        now,
    )


_LookScope = Literal["all", "named"]

_ReadWhy = Literal["round", "retry"]


@dataclass(frozen=True)
class _Read:
    workspace: BackgroundWorkspace
    commit: str
    trace: RoundTrace | None


@dataclass(frozen=True)
class _LookAgain:
    scope: _LookScope
    named: frozenset[str] = frozenset()


def _is_named(look: _Look, again: _LookAgain) -> bool:
    return again.scope == "all" or look.workspace.workspace_id in again.named


def _note_listed(marks: dict[str, TaskMark], event: TaskListChanged) -> None:
    for task in event.changed:
        marks[task.id] = mark_task(task)
    for task_id in event.removed:
        marks.pop(task_id, None)


def _is_unwanted(
    test: BackgroundTest,
    round_: _Round,
    due: Mapping[BackgroundTest, object],
    readiness: Readiness | None,
) -> bool:
    return is_round_unwanted(
        "waiting" if round_.start is None else "started",
        "due" if test in due else "not_due",
        readiness,
    )


async def _read_commit(workspace: BackgroundWorkspace) -> str | None:
    try:
        return await workspace.find_branch_commit()
    except TreeFailed:
        return None


async def _read_fresh(stale: Iterable[BackgroundWorkspace]) -> dict[str, str]:
    workspaces = tuple(stale)
    read = await asyncio.gather(*(_read_commit(each) for each in workspaces))
    return {
        workspace.workspace_id: commit
        for workspace, commit in zip(workspaces, read, strict=True)
        if commit is not None
    }


def _has_review_settled(marks: Mapping[str, TaskMark], event: Event) -> bool:
    match event:
        case TaskChanged(task=task):
            return has_any_review_settled(marks, (task,), ())
        case TaskListChanged(changed=changed, removed=removed):
            return has_any_review_settled(marks, changed, removed)
    return False


def _drop_workspace[T](
    items: Mapping[BackgroundTest, T], workspace_id: str
) -> dict[BackgroundTest, T]:
    return {test: item for test, item in items.items() if test.workspace_id != workspace_id}


class BackgroundRuns:
    """Keeps the due background tests of every workspace ``workspaces`` lists running, up to the
    number :meth:`cap` allows, one round per test at a time. One owner task, started by
    :meth:`start`, looks again whenever :meth:`kick`, :meth:`kick_for` or :meth:`hear` is called
    and when a test may start again, a run :meth:`ask` took ends or a workspace stops being in
    use, which ``sleep`` waits for; what it knows of each test, the runs asked for, each
    workspace's branch commit and its last look are kept in memory, a known commit read again
    only once :meth:`kick_for` names its workspace or :meth:`hear` hears an event of it that may
    have moved its branch, and a workspace looked at again only once :meth:`kick` names none,
    :meth:`kick_for` or :meth:`hear` names it, or its time came. After every started round it reads
    the set's findings and reports the new ones, one read at a time per test, each in a span of its
    own on ``telemetry``, where each round has a span from its request to the end of its report; a
    report no trigger took is tried again after the next round or once
    :meth:`hear` hears a review's task settle. After every look, and once a round starts, it
    awaits ``changed``, whose errors end the owner task, so the sets' entries can be shown
    afresh."""

    def __init__(
        self,
        workspaces: Callable[[], Iterable[BackgroundWorkspace]],
        clock: Clock,
        sleep: Sleep,
        telemetry: Telemetry,
        *,
        changed: Callable[[], Awaitable[None]] = ignore_awaited,
    ) -> None:
        self._workspaces = workspaces
        self._changed = changed
        self._clock = clock
        self._sleep = sleep
        self._telemetry = telemetry
        self._traces = RoundTraces(telemetry)
        self._limit = 0
        self._enabled: BackgroundEnabled = "on"
        self._standings: dict[BackgroundTest, Standing] = {}
        self._asks: dict[BackgroundTest, AskedRun] = {}
        self._rounds: dict[BackgroundTest, _Round] = {}
        self._commits: dict[str, str] = {}
        self._moved: frozenset[str] = frozenset()
        self._look_again = _LookAgain("all")
        self._looks: dict[str, _Look] = {}
        self._marks: dict[str, dict[str, TaskMark]] = {}
        self._dropping: frozenset[str] = frozenset()
        self._kicked = asyncio.Event()
        self._owner: asyncio.Task[None] | None = None
        self._reads: KeyedJobs[BackgroundTest, None] = KeyedJobs(self._end_read)
        self._read_again: dict[BackgroundTest, _Read] = {}
        self._held: dict[BackgroundTest, str] = {}
        self._findings: dict[BackgroundTest, FindingsRead] = {}
        self._skipped_noted: dict[BackgroundTest, tuple[str, ...]] = {}
        self._closed = False

    @property
    def enabled(self) -> BackgroundEnabled:
        return self._enabled

    def start(self) -> None:
        """Start looking for due tests; once closed, nothing starts."""
        if self._closed or self._owner is not None:
            return
        with no_span():
            self._owner = asyncio.create_task(self._run())
        self.kick()

    def kick(self) -> None:
        """Look again at every workspace."""
        self._look_again = _LookAgain("all")
        self._kicked.set()

    def kick_for(self, workspace_id: str) -> None:
        """Look again at the workspace ``workspace_id``, reading its branch commit afresh."""
        self._moved = self._moved | {workspace_id}
        self._name_look(workspace_id)

    def hear(self, workspace_id: str, event: Event) -> None:
        """Look again at the workspace ``workspace_id`` after its ``event`` if it can change
        which tests are due, reading its branch commit afresh only if it may have moved the
        branch; a review's task settling there, or removed before it settled, retries the findings
        reports guards held back."""
        settled = _has_review_settled(self._marks.get(workspace_id, {}), event)
        match self._find_change(workspace_id, event):
            case "branch":
                self.kick_for(workspace_id)
            case "due":
                self._name_look(workspace_id)
            case "none":
                pass
            case unexpected:
                assert_never(unexpected)
        if settled:
            self._retry_held(workspace_id)

    def _retry_held(self, workspace_id: str) -> None:
        _, workspace = self._find_serving(workspace_id)
        if workspace is None:
            return
        for test, commit in tuple(self._held.items()):
            if test.workspace_id == workspace_id:
                self._start_findings_read(test, _Read(workspace, commit, None), "retry")

    def _find_change(self, workspace_id: str, event: Event) -> DueChange:
        marks = self._marks.setdefault(workspace_id, {})
        match event:
            case TaskChanged(task=task):
                previous = marks.get(task.id)
                marks[task.id] = mark_task(task)
                return find_task_change(previous, task)
            case TaskListChanged():
                _note_listed(marks, event)
        return find_due_change(event)

    def _name_look(self, workspace_id: str) -> None:
        again = self._look_again
        self._look_again = replace(again, named=again.named | {workspace_id})
        self._kicked.set()

    def _kick_moved(self, workspace_id: str) -> None:
        self._moved = self._moved | {workspace_id}
        self.kick()

    def cap(self, limit: int) -> None:
        """Run at most ``limit`` tests at once, or any number if it's 0."""
        self._limit = limit
        self.kick()

    def turn_off(self) -> None:
        """Start no more rounds, dropping those still waiting; rounds going finish."""
        self._enabled = "off"
        self.kick()

    def ask(
        self, workspace: BackgroundWorkspace, names: Sequence[str], length: AskedLength
    ) -> AskAnswer:
        """Run the background sets ``names`` of ``workspace`` for ``length``, whether or not it's
        in use or they're switched on, replacing the time of a run already asked for; no time
        stops their runs and their rounds going. Refused while turned off, once closed, for a
        workspace ``workspaces`` no longer lists or being dropped, and for a length or names
        :func:`decide_background_ask` refuses."""
        decision = decide_background_ask(
            names,
            workspace.find_background_sets(),
            length,
            self._enabled,
            self._find_serving(workspace.workspace_id)[0],
        )
        match decision:
            case AskRefused(reason):
                return AskAnswer(reason, "refused")
            case StopAsk(asked):
                self._stop_asks(workspace, _name_tests(workspace.workspace_id, asked))
            case StartAsk(asked, asked_length):
                self._start_asks(
                    workspace, _name_tests(workspace.workspace_id, asked), asked_length
                )
            case unexpected:
                assert_never(unexpected)
        self._kick_moved(workspace.workspace_id)
        return AskAnswer(word_ask_accepted(decision), "accepted")

    def _find_serving(self, workspace_id: str) -> tuple[Serving, BackgroundWorkspace | None]:
        if self._closed:
            return "closing", None
        served = next(
            (each for each in self._workspaces() if each.workspace_id == workspace_id), None
        )
        if workspace_id in self._dropping or served is None:
            return "removed", None
        return "served", served

    def _start_asks(
        self, workspace: BackgroundWorkspace, tests: Sequence[BackgroundTest], length: timedelta
    ) -> None:
        asked = ask_run(length, self._clock())
        self._asks = self._asks | dict.fromkeys(tests, asked)
        workspace.note(word_asked_started([test.set_name for test in tests], length))

    def _stop_asks(self, workspace: BackgroundWorkspace, tests: Sequence[BackgroundTest]) -> None:
        for test in tests:
            self._end_ask(test, workspace, AskStopped())
            running = self._rounds.get(test)
            if running is not None:
                running.task.cancel()

    def _end_ask(self, test: BackgroundTest, workspace: BackgroundWorkspace, why: AskEnd) -> None:
        if self._asks.pop(test, None) is not None:
            workspace.note(word_asked_ended(test.set_name, why))

    def find_settings(self) -> BackgroundSettings:
        return BackgroundSettings(enabled=self._enabled == "on", max_at_once=self._limit)

    def find_set_entries(self, workspace_id: str) -> tuple[BackgroundSetEntry, ...]:
        """The entries of the background sets of the workspace ``workspace_id`` as its last look
        found them, none before its first."""
        look = self._looks.get(workspace_id)
        if look is None:
            return ()
        now = self._clock()
        return tuple(self._show_set(look, each, now) for each in look.sets)

    def _show_set(self, look: _Look, check_set: CheckSet, now: datetime) -> BackgroundSetEntry:
        test = BackgroundTest(look.workspace.workspace_id, check_set.name)
        inputs = SetStateInputs(
            self._find_due_inputs(test, look, check_set, self._commits.get(test.workspace_id)),
            self._find_round_shown(test),
            find_restart_at(self._find_standing(test).last_started_at),
            now,
        )
        return show_background_set(check_set, inputs, self._asks.get(test))

    def _find_round_shown(self, test: BackgroundTest) -> RoundShown:
        running = self._rounds.get(test)
        if running is None or running.task.done():
            return "none"
        return "waiting" if running.start is None else "started"

    def find_agents(self, workspace_id: str) -> tuple[RunningAgent, ...]:
        """The agents the started rounds of the workspace ``workspace_id`` show as."""
        return tuple(
            _show_agent(test)
            for test, each in self._rounds.items()
            if _is_running_agent(test, each, workspace_id)
        )

    def cancel(self, workspace_id: str, agent_id: str) -> bool:
        """Cancel the started round of the workspace ``workspace_id`` showing as ``agent_id``,
        its test then waiting until the branch moves, and return whether there was one."""
        found = next(
            (
                test
                for test, each in self._rounds.items()
                if _is_running_agent(test, each, workspace_id)
                and name_background_agent(test.set_name) == agent_id
            ),
            None,
        )
        if found is None:
            return False
        cancelled = replace(self._rounds[found], cancelled_by="user")
        self._rounds[found] = cancelled
        cancelled.task.cancel()
        return True

    async def drop(self, workspace_id: str) -> None:
        """Stop the rounds of the workspace ``workspace_id`` and forget its tests."""
        dropped = [
            each.task for test, each in self._rounds.items() if test.workspace_id == workspace_id
        ]
        self._asks = _drop_workspace(self._asks, workspace_id)
        self._dropping = self._dropping | {workspace_id}
        try:
            await stop_all(dropped)
        finally:
            self._dropping = self._dropping - {workspace_id}
            self._rounds = _drop_workspace(self._rounds, workspace_id)
            self._standings = _drop_workspace(self._standings, workspace_id)
            self._findings = _drop_workspace(self._findings, workspace_id)
            self._skipped_noted = _drop_workspace(self._skipped_noted, workspace_id)
            self._held = _drop_workspace(self._held, workspace_id)
            self._read_again = _drop_workspace(self._read_again, workspace_id)
            self._cancel_reads(workspace_id)
            self._traces.end_workspace(workspace_id)
            self._marks.pop(workspace_id, None)
        self._kick_moved(workspace_id)

    def _cancel_reads(self, workspace_id: str) -> None:
        for test in tuple(self._reads.running_keys):
            if test.workspace_id == workspace_id:
                self._reads.cancel(test)

    def find_findings(self, test: BackgroundTest) -> FindingsRead | None:
        """The latest findings read for ``test``, none before its first read."""
        return self._findings.get(test)

    async def close(self) -> None:
        """Stop the owner task, every round, each round's place stopping what it runs, and then
        every findings read still pending, ending the rounds' spans."""
        self._closed = True
        owner = () if self._owner is None else (self._owner,)
        try:
            await stop_all((*owner, *(each.task for each in self._rounds.values())))
            await self._reads.close()
        finally:
            self._traces.end_every()

    async def _run(self) -> None:
        while True:
            self._kicked.clear()
            wake_at = await self._fill()
            await self._changed()
            await self._wait_until(wake_at)

    async def _wait_until(self, wake_at: datetime | None) -> None:
        if wake_at is None:
            await self._kicked.wait()
            return
        await run_unless(self._kicked.wait(), self._sleep_until(wake_at))

    async def _sleep_until(self, wake_at: datetime) -> None:
        await self._sleep(wake_at - self._clock())

    async def _fill(self) -> datetime | None:
        moved = self._moved
        self._moved = frozenset()
        again = self._choose_looks(self._take_look_again())
        commits = await self._read_commits(self._look(again), moved)
        looks = self._look(again)
        now = self._clock()
        self._end_asks(looks, commits, now)
        due = self._find_due(looks, commits)
        self._cancel_unwanted(looks, due)
        self._note_waiting(due, now)
        self._start_chosen(due, now)
        return self._find_wake_at(due, looks, now)

    def _take_look_again(self) -> _LookAgain:
        again = self._look_again
        self._look_again = _LookAgain("named")
        return again

    def _choose_looks(self, again: _LookAgain) -> _LookAgain:
        now = self._clock()
        timed = frozenset(
            workspace_id
            for workspace_id, look in self._looks.items()
            if is_look_stale(look.at, now, look.use, self._find_times(workspace_id))
        )
        return replace(again, named=again.named | timed)

    def _find_times(self, workspace_id: str) -> tuple[datetime | None, ...]:
        restarts = (
            find_restart_at(standing.last_started_at)
            for test, standing in self._standings.items()
            if test.workspace_id == workspace_id
        )
        deadlines = (
            asked.until for test, asked in self._asks.items() if test.workspace_id == workspace_id
        )
        return (*restarts, *deadlines)

    def _look(self, again: _LookAgain) -> tuple[_Look, ...]:
        now = self._clock()
        looks = tuple(self._look_or_keep(each, again, now) for each in self._workspaces())
        self._looks = {look.workspace.workspace_id: look for look in looks}
        return looks

    def _look_or_keep(
        self, workspace: BackgroundWorkspace, again: _LookAgain, now: datetime
    ) -> _Look:
        kept = self._looks.get(workspace.workspace_id)
        if kept is None or kept.workspace is not workspace or _is_named(kept, again):
            return _look_at(workspace, now)
        return kept

    def _end_asks(self, looks: Iterable[_Look], commits: Mapping[str, str], now: datetime) -> None:
        workspaces = {look.workspace.workspace_id: look.workspace for look in looks}
        self._asks = {
            test: asked for test, asked in self._asks.items() if test.workspace_id in workspaces
        }
        for test, asked in tuple(self._asks.items()):
            settled = self._find_standing(test).settled
            why = find_ask_end(asked, settled, commits.get(test.workspace_id), now)
            if why is not None:
                self._end_ask(test, workspaces[test.workspace_id], why)

    def _find_wake_at(
        self, due: Iterable[BackgroundTest], looks: Iterable[_Look], now: datetime
    ) -> datetime | None:
        waiting = (test for test in due if test not in self._rounds)
        restarts = (find_restart_at(self._find_standing(test).last_started_at) for test in waiting)
        deadlines = (asked.until for asked in self._asks.values())
        return find_wake_at(now, (*restarts, *deadlines), (look.use for look in looks))

    async def _read_commits(self, looks: Iterable[_Look], moved: frozenset[str]) -> dict[str, str]:
        wanted = tuple(look.workspace for look in looks if self._can_any_be_due(look))
        known = self._find_known(wanted, moved)
        fresh = await _read_fresh(each for each in wanted if each.workspace_id not in known)
        self._commits = known | fresh
        return self._commits

    def _can_any_be_due(self, look: _Look) -> bool:
        return any(self._can_be_due(look, each) for each in look.sets)

    def _find_asked(self, workspace_id: str, set_name: str) -> Asked:
        return "asked" if BackgroundTest(workspace_id, set_name) in self._asks else "not_asked"

    def _find_known(
        self, wanted: Iterable[BackgroundWorkspace], moved: frozenset[str]
    ) -> dict[str, str]:
        return {
            each.workspace_id: self._commits[each.workspace_id]
            for each in wanted
            if each.workspace_id in self._commits and each.workspace_id not in moved
        }

    def _can_be_due(self, look: _Look, check_set: CheckSet) -> bool:
        asked = self._find_asked(look.workspace.workspace_id, check_set.name)
        return can_be_due(check_set.background, asked, look.readiness, look.use, self._enabled)

    def _find_due(
        self, looks: Iterable[_Look], commits: Mapping[str, str]
    ) -> dict[BackgroundTest, tuple[_Look, CheckSet, str]]:
        found = (
            (BackgroundTest(look.workspace.workspace_id, each.name), look, each)
            for look in looks
            for each in look.sets
        )
        return {
            test: (look, each, commits[test.workspace_id])
            for test, look, each in found
            if test.workspace_id in commits and self._is_due(test, look, each, commits)
        }

    def _is_due(
        self, test: BackgroundTest, look: _Look, check_set: CheckSet, commits: Mapping[str, str]
    ) -> bool:
        return is_due(self._find_due_inputs(test, look, check_set, commits[test.workspace_id]))

    def _find_due_inputs(
        self, test: BackgroundTest, look: _Look, check_set: CheckSet, commit: str | None
    ) -> DueInputs:
        return DueInputs(
            check_set.background,
            self._find_asked(test.workspace_id, test.set_name),
            look.readiness,
            look.use,
            self._find_standing(test).settled,
            commit,
            self._enabled,
        )

    def _cancel_unwanted(
        self, looks: Iterable[_Look], due: Mapping[BackgroundTest, object]
    ) -> None:
        readiness = {look.workspace.workspace_id: look.readiness for look in looks}
        for test, each in self._rounds.items():
            if _is_unwanted(test, each, due, readiness.get(test.workspace_id)):
                each.task.cancel()

    def _note_waiting(self, due: Mapping[BackgroundTest, object], now: datetime) -> None:
        self._standings = {
            test: note_due(
                self._find_standing(test),
                "running" if test in self._rounds else "not_running",
                "due" if test in due else "not_due",
                now,
            )
            for test in (*self._standings, *due)
        }

    def _start_chosen(
        self, due: Mapping[BackgroundTest, tuple[_Look, CheckSet, str]], now: datetime
    ) -> None:
        for test in choose_starts(self._find_waiting(due), tuple(self._rounds), self._limit, now):
            look, check_set, commit = due[test]
            self._start_round(test, look.workspace, check_set, commit)

    def _find_waiting(self, due: Iterable[BackgroundTest]) -> tuple[Waiting, ...]:
        found = (find_waiting(test, self._find_standing(test)) for test in due)
        return tuple(each for each in found if each is not None and each.test not in self._rounds)

    def _start_round(
        self, test: BackgroundTest, workspace: BackgroundWorkspace, check_set: CheckSet, commit: str
    ) -> None:
        request = RoundRequest(test.workspace_id, test.set_name, check_set.steps, ROUND_LENGTH)
        asked = self._find_asked(test.workspace_id, test.set_name)
        trace = self._traces.start(test, asked, self._clock())
        with trace.span.use():
            task = asyncio.create_task(self._run_round(test, workspace, request, commit))
        self._rounds[test] = _Round(task, commit, trace)
        task.add_done_callback(partial(self._forget_round, test))

    async def _run_round(
        self,
        test: BackgroundTest,
        workspace: BackgroundWorkspace,
        request: RoundRequest,
        commit: str,
    ) -> None:
        started = partial(self._hear_start, test, workspace)
        try:
            end = await workspace.run_background_round(request, started)
        except asyncio.CancelledError:
            self._close_round(test, workspace, RoundCancelled(self._rounds[test].cancelled_by))
            raise
        except Exception as error:
            self._traces.record_raise(self._rounds[test].trace, error)
            self._close_round(test, workspace, RoundRaised())
            raise
        self._close_round(test, workspace, RoundEnded(end.ending, end.commit or commit, end.reason))

    def _close_round(
        self, test: BackgroundTest, workspace: BackgroundWorkspace, outcome: RoundOutcome
    ) -> None:
        closed = self._rounds[test]
        start = closed.start
        started_on = None if start is None else start.commit
        now = self._clock()
        self._traces.close_round(closed.trace, outcome, start, now)
        closing = close_round(self._find_standing(test), outcome, started_on, test.set_name, now)
        self._standings[test] = closing.standing
        if closing.exit_reason is not None:
            agent_id = name_background_agent(test.set_name)
            workspace.publish(AgentExited(agent_id=agent_id, reason=closing.exit_reason))
        if closing.note is not None:
            workspace.note(closing.note)
        ask_end = end_ask_on(outcome, started_on)
        if ask_end is not None:
            self._end_ask(test, workspace, ask_end)
        if start is None:
            self._traces.end(closed.trace, 0)
        else:
            self._start_findings_read(test, _Read(workspace, start.commit, closed.trace), "round")

    def _start_findings_read(self, test: BackgroundTest, read: _Read, why: _ReadWhy) -> None:
        if test.workspace_id in self._dropping:
            self._end_trace(read, 0)
            return
        if not self._reads.start(test, partial(self._read_findings, test, read)):
            self._queue_read(test, read, why)

    def _queue_read(self, test: BackgroundTest, read: _Read, why: _ReadWhy) -> None:
        replaced = self._read_again.get(test)
        if why == "retry" and replaced is not None:
            return
        if replaced is not None:
            self._end_trace(replaced, 0)
        self._read_again[test] = read

    def _end_trace(self, read: _Read, new_findings: int) -> None:
        if read.trace is not None:
            self._traces.end(read.trace, new_findings)

    def _end_read(self, test: BackgroundTest, _result: None) -> None:
        again = self._read_again.pop(test, None)
        if again is not None:
            self._start_findings_read(test, again, "round")

    async def _read_findings(self, test: BackgroundTest, read: _Read) -> None:
        attributes = {
            AttributeKey.WORKSPACE_ID: test.workspace_id,
            AttributeKey.VERIFY_SET: test.set_name,
        }
        try:
            with no_span(), self._telemetry.span(SpanName.BACKGROUND_FINDINGS, attributes):
                new_findings = await self._read_and_report(test, read.workspace, read.commit)
        except BaseException:
            self._end_trace(read, 0)
            raise
        self._end_trace(read, new_findings)

    async def _read_and_report(
        self, test: BackgroundTest, workspace: BackgroundWorkspace, commit: str
    ) -> int:
        try:
            read = await workspace.read_findings(test.set_name)
        except FindingsUnread as error:
            current_span().error(f"Couldn't read the findings of {test.set_name}: {error}", error)
            return 0
        self._findings[test] = read
        last_noted = self._skipped_noted.get(test, ())
        notice = find_skipped_notice(test.set_name, read.skipped, last_noted)
        self._skipped_noted[test] = read.skipped
        if notice is not None:
            workspace.note(notice)
        done = await count_report(workspace.findings_reporter, test, read, commit, self._clock)
        self._note_report_end(test, commit, done.end)
        return done.new_findings

    def _note_report_end(self, test: BackgroundTest, commit: str, end: ReportEnd) -> None:
        if end == "held":
            self._held[test] = commit
        else:
            self._held.pop(test, None)

    def _hear_start(
        self, test: BackgroundTest, workspace: BackgroundWorkspace, start: RoundStart
    ) -> None:
        self._rounds[test] = replace(self._rounds[test], start=start)
        self._standings[test] = start_round(self._find_standing(test), start.at)
        self._kicked.set()
        agent = _show_agent(test)
        workspace.publish(
            AgentStarted(agent_id=agent.agent_id, role=agent.role, task_id=agent.task_id)
        )

    def _forget_round(self, test: BackgroundTest, task: asyncio.Task[None]) -> None:
        gone = self._rounds.pop(test, None)
        if gone is not None and gone.start is None:
            self._traces.end_unrun(gone.trace, gone.cancelled_by, self._clock())
        error = None if task.cancelled() else task.exception()
        if error is not None:
            context = {"message": "A background round failed", "exception": error, "task": task}
            task.get_loop().call_exception_handler(context)
        self._kick_moved(test.workspace_id)

    def _find_standing(self, test: BackgroundTest) -> Standing:
        return self._standings.get(test, Standing())
