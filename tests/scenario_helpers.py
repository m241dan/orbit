import asyncio
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from functools import partial

from opentelemetry.sdk.trace import ReadableSpan

from orbit.agent.application.check_slots import BACKGROUND, CheckSeat, CheckSlots
from orbit.agent.application.container_steps import ContainerSite, StepImages
from orbit.agent.application.egress_refusals import RunAddresses
from orbit.agent.application.ports import ContainerPlace, DrawSeed
from orbit.agent.application.run_site import RunSite
from orbit.agent.application.scenario_judging import JudgingParts, ScenarioJudging
from orbit.agent.application.scenario_runs import ScenarioRunParts, ScenarioRuns
from orbit.agent.application.scenario_tools import record_queued, save_stopped
from orbit.agent.application.scenario_writing import ScenarioRepairs, ScenarioWriting
from orbit.agent.application.scenarios import Scenarios
from orbit.agent.application.set_runs import SetResult, SetRuns, SetSite
from orbit.agent.application.set_trace import SetTracing
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.roles import Role
from orbit.agent.domain.scenarios import (
    Scenario,
    ScenarioFiles,
    ScenarioStatus,
    StoredScenario,
    UnrecordedRuns,
)
from orbit.agent.domain.triggers import SetOutcome
from orbit.agent.domain.verification import CheckSet, StepOutcome, StepPassed, VerificationStep
from orbit.execution import ignore_change
from orbit.protocol import (
    WRITER_SCENARIO_AUTHOR,
    AgentExited,
    Event,
    ScenarioChanged,
    TaskSpec,
    TaskState,
)
from orbit.protocol.scenarios import REWRITE_QUEUED_STEP
from orbit.tracing import SpanName
from tests.agent_fakes import ROLES, FakeStore, FakeTree, Ticks, count_seeds
from tests.habitat_fakes import FakeCheckouts, FakeSpecCopies
from tests.habitat_path import LOCAL_MIRROR, prove_habitat
from tests.local_runtime import LocalRuntime
from tests.task_clocks import NOW
from tests.telemetry_helpers import Traced
from tests.waiting import eventually

MARKER = "zircon-walrus-7731"
SCENARIO = Scenario(
    session_id="s1",
    title="A late login is refused",
    sentence="Given an expired token, when a user logs in, then the login is refused.",
    interface="the login endpoint",
    needs=("1",),
    author=WRITER_SCENARIO_AUTHOR,
    at=datetime(2026, 12, 27, 9, 30, tzinfo=UTC),
)
FILES = ScenarioFiles(
    {"test_x.py": "def test_x(): assert 1\n"}, ("pytest", ".orbit-hidden/test_x.py")
)
OTHER_FILES = ScenarioFiles({"test_x.py": "def test_x(): assert 2\n"}, ("pytest",))
LANDED = TaskState(id="1", task=TaskSpec(prompt="Do it."), status="completed", commit="abc123")


async def add_scenario(scenarios: Scenarios, scenario: Scenario) -> StoredScenario:
    added = await scenarios.add(scenario)
    assert isinstance(added, StoredScenario)
    return added


async def add_written_scenario(
    scenarios: Scenarios, scenario: Scenario, written: ScenarioFiles
) -> StoredScenario:
    """Add ``scenario`` to ``scenarios`` and save ``written`` as its files and command."""
    added = await add_scenario(scenarios, scenario)
    saved = await scenarios.save_files(added.id, written)
    assert isinstance(saved, StoredScenario)
    return saved


class RecordingSetRuns(SetRuns):
    """Set runs noting the name of each set run in :attr:`fired`, and each set given in
    :attr:`given`."""

    def __init__(self, site: SetSite, tracing: SetTracing) -> None:
        super().__init__((), site, tracing)
        self.fired: list[str] = []
        self.given: list[CheckSet] = []

    def use_sets(self, sets: Sequence[CheckSet]) -> None:
        self.given.extend(sets)
        super().use_sets(sets)

    def run(self, name: str, trigger: str) -> None:
        self.fired.append(name)
        super().run(name, trigger)

    def list_given_steps(self) -> list[list[str]]:
        return [[step.name for step in given.steps] for given in self.given]


class ScenarioSetRun[S: FakeStore]:
    """The ``scenarios`` set run through :class:`ScenarioRuns` over the scenarios in ``store``,
    with ``tasks`` on the board. Each step waits for :attr:`gate` while it's set, then comes out
    as the next of its :attr:`series` says by name, each taken once, else as :attr:`outcomes`
    say, else passing with :data:`MARKER`; a run without a result is counted at :attr:`now`,
    which moves on by :attr:`tick` each time it's read; each result ended is noted
    in :attr:`results`. Reading the files of a step :attr:`no_room_for` names leaves no room for
    that step's workroom alone. A scenario sent to repair gets a writer's task on :attr:`board`,
    and each confirmation of failures heard is noted in :attr:`confirmed` and goes to
    :attr:`judging`, which queues the arbiter's and the fixes' tasks there, up to
    :attr:`fallback_fixes`, each in its role of :attr:`roles`. Each step's seed is drawn from
    :attr:`draw_seed`, and each container started is noted by :attr:`runtime`. Sets fired while
    :attr:`halted` is set stay due until :attr:`firing` restarts them."""

    def __init__(self, store: S, tasks: tuple[TaskState, ...] = (LANDED,)) -> None:
        self.events: list[Event] = []
        self.store = store
        self.traced = Traced()
        self.tasks = tasks
        self.outcomes: dict[str, StepOutcome] = {}
        self.series: dict[str, list[StepOutcome]] = {}
        self.ran: list[str] = []
        self.commands: list[tuple[str, ...]] = []
        self.gate: asyncio.Event | None = None
        self.halted = False
        self.no_room_for: set[str] = set()
        self.copies = FakeSpecCopies()
        self.runtime = LocalRuntime()
        self.checkouts = FakeCheckouts()
        self.results: list[SetResult] = []
        self.scenarios = Scenarios(self.store, self.publish)
        self.board = TaskBoard()
        self.confirmed: list[tuple[int, ...]] = []
        self.fallback_fixes = 3
        self.scenarios.fix_limit = lambda: self.fallback_fixes
        self.roles: Mapping[str, Role] = ROLES
        board_tasks = Tasks(self.board, self.publish)
        self.writing = ScenarioWriting(
            board_tasks,
            lambda: self.roles,
            ignore_change,
            lambda: self.scenarios.stored,
        )
        self.writing.repair_queued = partial(
            record_queued, self.scenarios, board_tasks.now, REWRITE_QUEUED_STEP
        )
        repairs = ScenarioRepairs(self.writing, self.publish)
        repairs.stop = partial(save_stopped, self.scenarios, board_tasks.now)
        self.judging = ScenarioJudging(
            JudgingParts(
                board_tasks,
                self.scenarios,
                lambda: self.roles,
                ignore_change,
                repairs,
                self.publish,
                lambda: self.fallback_fixes,
            )
        )
        self.scenarios.changed = self.judging.hear_changed
        self.scenarios.changed_together = self.judging.hear_changed
        self.draw_seed: DrawSeed = count_seeds()
        self.now = NOW
        self.tick = timedelta()
        self.runs = ScenarioRuns(
            ScenarioRunParts(
                self.scenarios,
                lambda: self.tasks,
                lambda: self.sets,
                repairs.repair,
                self.confirm,
                lambda: self.draw_seed(),
                self.read_now,
            )
        )
        slots = CheckSlots()
        site = SetSite(
            FakeTree(),
            self.run_step,
            self.publish,
            lambda: self.halted,
            self.ignore,
            self.finish,
            CheckSeat(lambda: slots, "ws", lambda: BACKGROUND),
            self.images(),
            self.read_hidden_files,
            self.hear,
            self.runs.read_hidden_variables,
            clock=Ticks(),
        )
        self.firing = RecordingSetRuns(site, SetTracing(self.traced.telemetry, "ws"))
        self.sets: SetRuns | None = self.firing

    def images(self) -> StepImages:
        record = prove_habitat("ws", None, ("Dockerfile",))
        run = RunSite(self.runtime, addresses=RunAddresses())
        site = ContainerSite(
            run, "ws", LOCAL_MIRROR, lambda: record, self.checkouts, spec_copies=self.copies
        )
        return StepImages(site)

    async def add(self, scenario: Scenario = SCENARIO, written: ScenarioFiles = FILES) -> int:
        stored = await add_written_scenario(self.scenarios, scenario, written)
        return stored.id

    def read_now(self) -> datetime:
        now = self.now
        self.now = now + self.tick
        return now

    async def confirm(self, scenario_ids: Sequence[int]) -> None:
        self.confirmed.append(tuple(scenario_ids))
        await self.judging.hear_confirmed(scenario_ids)

    async def publish(self, event: Event) -> None:
        self.events.append(event)

    async def ignore(self, result: SetResult) -> None:
        pass

    async def finish(self, outcome: SetOutcome) -> bool:
        return False

    async def hear(self, result: SetResult) -> None:
        self.results.append(result)
        self.checkouts.make_failure = None
        await self.runs.hear(result)

    async def read_hidden_files(self, set_name: str, step: VerificationStep) -> Mapping[str, str]:
        files = await self.runs.read_hidden_files(set_name, step)
        self.checkouts.make_failure = "disk full" if step.name in self.no_room_for else None
        return files

    async def run_step(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        self.ran.append(step.name)
        self.commands.append(step.command)
        if self.gate is not None:
            await asyncio.wait_for(self.gate.wait(), 5)
        series = self.series.get(step.name)
        if series:
            return series.pop(0)
        return self.outcomes.get(step.name, StepPassed(MARKER))

    async def fired(self, count: int) -> None:
        await eventually(lambda: len(self.firing.fired) == count)

    async def ended(self, count: int = 1) -> None:
        await eventually(lambda: len(self.exits()) >= count)

    def exits(self) -> list[AgentExited]:
        return [event for event in self.events if isinstance(event, AgentExited)]

    def status(self, scenario_id: int) -> ScenarioStatus | None:
        stored = self.scenarios.find(scenario_id)
        return None if stored is None else stored.scenario.status

    def counted(self, scenario_id: int) -> UnrecordedRuns | None:
        stored = self.scenarios.find(scenario_id)
        return None if stored is None else stored.scenario.unrecorded

    def changes(self) -> list[ScenarioChanged]:
        return [event for event in self.events if isinstance(event, ScenarioChanged)]

    def set_span(self) -> ReadableSpan:
        [span] = self.traced.spans(SpanName.CHECK_SET)
        return span
