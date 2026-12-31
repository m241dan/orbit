import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from functools import cached_property

from orbit.agent.application.background_reports import FindingsReporter
from orbit.agent.application.background_runs import BackgroundRuns
from orbit.agent.application.ports import (
    ContainerPlace,
    FindingsUnread,
    RoundEnd,
    RoundRequest,
    RoundStart,
    TreeFailed,
)
from orbit.agent.domain.background_findings import NO_FINDINGS, FindingsRead
from orbit.agent.domain.background_tests import (
    Readiness,
    UseState,
    Working,
    find_background_sets,
)
from orbit.agent.domain.triggers import SetOutcome
from orbit.agent.domain.verification import (
    BackgroundSwitch,
    CheckSet,
    StepOutcome,
    StepPassed,
    VerificationStep,
)
from orbit.execution import ignore_awaited
from orbit.protocol import Event
from orbit.tracing import (
    Attributes,
    AttributeValue,
    NoSpan,
    NoTelemetry,
    Span,
    Telemetry,
    current_span,
)
from tests.agent_fakes import FakeBackgroundFindings
from tests.loop_quiet import quiet_within
from tests.waiting import eventually

START = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)
QUIET = 1


def background_set(name: str, background: BackgroundSwitch = "on") -> CheckSet:
    return CheckSet(name, (VerificationStep(name.title(), (name,)),), background=background)


class FakeClock:
    """A clock standing at :attr:`now` until moved on."""

    def __init__(self, now: datetime = START) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def move_on(self, length: timedelta) -> None:
        self.now += length


class FakeMonotonicClock:
    """A monotonic clock standing at :attr:`now` until moved on."""

    def __init__(self, now: timedelta = timedelta(hours=1)) -> None:
        self.now = now

    def __call__(self) -> timedelta:
        return self.now

    def move_on(self, length: timedelta) -> None:
        self.now += length


class GatedSleep:
    """A sleep noting each length it's asked for in :attr:`lengths`, ending only on :meth:`wake`
    or when cancelled."""

    def __init__(self) -> None:
        self.lengths: list[timedelta] = []
        self._pending: list[asyncio.Future[None]] = []

    async def __call__(self, length: timedelta) -> None:
        self.lengths.append(length)
        woken = asyncio.get_running_loop().create_future()
        self._pending.append(woken)
        try:
            await woken
        finally:
            self._pending.remove(woken)

    @property
    def sleeping(self) -> bool:
        return bool(self._pending)

    def wake(self) -> None:
        for woken in self._pending:
            if not woken.done():
                woken.set_result(None)


@dataclass
class HeldRound:
    """One round asked for, waiting for memory until :meth:`begin`, then running until
    :meth:`end`; :attr:`cancelled` says whether it was cancelled."""

    request: RoundRequest
    started: Callable[[RoundStart], None]
    ended: asyncio.Future[RoundEnd] = field(
        default_factory=lambda: asyncio.get_running_loop().create_future()
    )
    began: bool = False
    cancelled: bool = False
    failure: Exception | None = None

    @property
    def set_name(self) -> str:
        return self.request.set_name

    def begin(self, commit: str, at: datetime) -> None:
        self.began = True
        self.started(RoundStart(commit, at))

    def end(self, end: RoundEnd) -> None:
        self.ended.set_result(end)

    def fail(self, error: Exception) -> None:
        self.ended.set_exception(error)


class FakeRounds:
    """A :data:`~orbit.agent.application.ports.RunRound` for any workspace, holding each round in
    :attr:`rounds` until the test begins and ends it, the span current as each runs noted in
    :attr:`current_spans`."""

    def __init__(self) -> None:
        self.rounds: list[HeldRound] = []
        self.current_spans: list[Span] = []

    async def run(self, request: RoundRequest, started: Callable[[RoundStart], None]) -> RoundEnd:
        self.current_spans.append(current_span())
        held = HeldRound(request, started)
        self.rounds.append(held)
        try:
            return await held.ended
        except asyncio.CancelledError:
            held.cancelled = True
            raise

    @property
    def going(self) -> list[HeldRound]:
        return [each for each in self.rounds if not each.ended.done() and not each.cancelled]

    def find_going(self, workspace_id: str, set_name: str) -> HeldRound:
        [found] = [
            each
            for each in self.going
            if (each.request.workspace_id, each.set_name) == (workspace_id, set_name)
        ]
        return found

    def asked(self) -> list[tuple[str, str]]:
        return [(each.request.workspace_id, each.set_name) for each in self.rounds]


class FakeWorkspace:
    """A served workspace with check sets :attr:`sets`, of which the background ones are those
    :func:`find_background_sets` keeps, :attr:`readiness`, :attr:`use`, each look at it counted
    in :attr:`use_looks`, its branch at :attr:`commit`, read only once :attr:`commit_gate` is
    set if there is one, its rounds run by ``rounds``, a cancelled one stopping only once
    :attr:`stop_gate` is set if there is one, its notices in :attr:`notes` and the events it
    publishes in :attr:`events`. Each findings read is noted by set name in
    :attr:`findings_reads`, answers :attr:`findings`, or raises :attr:`findings_failure` if set,
    once :attr:`findings_gate` is set if there is one, a cancelled one noted in
    :attr:`findings_cancelled`. Its findings are reported through ``store``, each
    ``set_finished`` it raises noted in :attr:`finished` and queuing a task while :attr:`queues`
    says so, once :attr:`finish_gate` is set if there is one, at most :attr:`lens_findings` at
    once."""

    def __init__(
        self,
        workspace_id: str,
        rounds: FakeRounds,
        *sets: CheckSet,
        store: FakeBackgroundFindings | None = None,
    ) -> None:
        self._workspace_id = workspace_id
        self._rounds = rounds
        self.sets = sets
        self.readiness: Readiness = "ready"
        self.use: UseState = Working()
        self.use_looks = 0
        self.commit = "A"
        self.commit_failure: TreeFailed | None = None
        self.commit_reads = 0
        self.commit_gate: asyncio.Event | None = None
        self.stop_gate: asyncio.Event | None = None
        self.notes: list[str] = []
        self.events: list[Event] = []
        self.findings: FindingsRead = NO_FINDINGS
        self.findings_failure: FindingsUnread | None = None
        self.findings_gate: asyncio.Event | None = None
        self.findings_reads: list[str] = []
        self.findings_cancelled: list[str] = []
        self.store = FakeBackgroundFindings() if store is None else store
        self.finished: list[SetOutcome] = []
        self.queues = True
        self.finish_gate: asyncio.Event | None = None
        self.lens_findings = 10

    @property
    def workspace_id(self) -> str:
        return self._workspace_id

    def find_background_sets(self) -> tuple[CheckSet, ...]:
        return find_background_sets(self.sets)

    def find_background_readiness(self) -> Readiness:
        return self.readiness

    def find_use_state(self) -> UseState:
        self.use_looks += 1
        return self.use

    async def find_branch_commit(self) -> str:
        self.commit_reads += 1
        if self.commit_gate is not None:
            await self.commit_gate.wait()
        if self.commit_failure is not None:
            raise self.commit_failure
        return self.commit

    async def run_background_round(
        self, request: RoundRequest, started: Callable[[RoundStart], None]
    ) -> RoundEnd:
        try:
            return await self._rounds.run(request, started)
        except asyncio.CancelledError:
            if self.stop_gate is not None:
                await self.stop_gate.wait()
            raise

    async def read_findings(self, set_name: str) -> FindingsRead:
        self.findings_reads.append(set_name)
        try:
            if self.findings_gate is not None:
                await self.findings_gate.wait()
        except asyncio.CancelledError:
            self.findings_cancelled.append(set_name)
            raise
        if self.findings_failure is not None:
            raise self.findings_failure
        return self.findings

    @cached_property
    def findings_reporter(self) -> FindingsReporter:
        return FindingsReporter(self.store, self.finish_set, lambda: self.lens_findings)

    async def finish_set(self, outcome: SetOutcome) -> bool:
        self.finished.append(outcome)
        if self.finish_gate is not None:
            await self.finish_gate.wait()
        return self.queues

    def note(self, message: str) -> None:
        self.notes.append(message)

    def publish(self, event: Event) -> None:
        self.events.append(event)


class HeldBackground:
    """A step runner holding the steps named ``held`` until :attr:`released` is set, noting each
    as it starts in :attr:`started` and each cancelled in :attr:`cancelled`; every other step
    passes at once, noted in :attr:`passed`."""

    def __init__(self, *held: str) -> None:
        self.held = frozenset(held)
        self.started: list[str] = []
        self.cancelled: list[str] = []
        self.passed: list[str] = []
        self.released = asyncio.Event()

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        if step.name not in self.held:
            self.passed.append(step.name)
            return StepPassed("all good")
        self.started.append(step.name)
        try:
            await self.released.wait()
        except asyncio.CancelledError:
            self.cancelled.append(step.name)
            raise
        return StepPassed("done")


@dataclass(frozen=True, eq=False)
class RecordedSpan(NoSpan):
    """A span called ``name``, started while ``parent`` was current, noting the attributes set on
    it, the message of each error and how many times it ended."""

    parent: Span
    attributes: dict[str, AttributeValue]
    errors: list[str] = field(default_factory=list)
    ends: list[None] = field(default_factory=list)

    def set(self, **attributes: AttributeValue) -> None:
        self.attributes.update(attributes)

    def set_attributes(self, attributes: Attributes) -> None:
        self.attributes.update(attributes)

    def error(self, message: str, exception: BaseException | None = None) -> None:
        self.errors.append(message)

    def end(self) -> None:
        self.ends.append(None)


class RecordingTelemetry(NoTelemetry):
    """Telemetry noting each span it starts in :attr:`started`, as it starts."""

    def __init__(self) -> None:
        self.started: list[RecordedSpan] = []

    def start(
        self, name: str, attributes: Attributes | None = None, links: Sequence[Span] = ()
    ) -> RecordedSpan:
        span = RecordedSpan(name, current_span(), dict(attributes or {}))
        self.started.append(span)
        return span

    def named(self, name: str) -> list[RecordedSpan]:
        return [span for span in self.started if span.name == name]


class Runs:
    """Background runs over :attr:`workspaces`, their rounds held in :attr:`rounds`, on
    :attr:`clock`, sleeping through :attr:`sleep`, the findings reported kept in :attr:`store`,
    recording on ``telemetry``, awaiting ``changed`` after each look."""

    def __init__(
        self,
        telemetry: Telemetry | None = None,
        changed: Callable[[], Awaitable[None]] = ignore_awaited,
    ) -> None:
        self.rounds = FakeRounds()
        self.clock = FakeClock()
        self.sleep = GatedSleep()
        self.workspaces: list[FakeWorkspace] = []
        self.store = FakeBackgroundFindings()
        self.runs = BackgroundRuns(
            lambda: self.workspaces,
            self.clock,
            self.sleep,
            telemetry or NoTelemetry(),
            changed=changed,
        )

    def add(self, workspace_id: str, *sets: CheckSet) -> FakeWorkspace:
        workspace = FakeWorkspace(workspace_id, self.rounds, *sets, store=self.store)
        self.workspaces.append(workspace)
        return workspace

    async def going(self, count: int) -> None:
        await eventually(lambda: len(self.rounds.going) == count)

    async def settle(self) -> None:
        assert await quiet_within(QUIET)

    async def kick(self) -> None:
        self.runs.kick()
        await self.settle()


@asynccontextmanager
async def started(runs: Runs, limit: int = 0) -> AsyncIterator[Runs]:
    runs.runs.cap(limit)
    runs.runs.start()
    try:
        yield runs
    finally:
        await runs.runs.close()
