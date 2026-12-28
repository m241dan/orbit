import asyncio
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest
from opentelemetry.sdk.trace import ReadableSpan

from orbit.agent.application.check_slots import BACKGROUND, CheckSeat, CheckSlots
from orbit.agent.application.container_steps import ContainerSite, StepImages
from orbit.agent.application.egress_refusals import RunAddresses
from orbit.agent.application.habitat_builder import HabitatCheckouts
from orbit.agent.application.ports import ContainerPlace, HiddenFilesUnread, StorageFailed
from orbit.agent.application.run_site import RunSite
from orbit.agent.application.scenario_runs import ScenarioRuns
from orbit.agent.application.scenarios import Scenarios
from orbit.agent.application.set_runs import SetResult, SetRuns, SetSite
from orbit.agent.application.set_trace import SetTracing
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.scenario_runs import SCENARIO_SET
from orbit.agent.domain.scenarios import (
    WRITER_AUTHOR,
    Scenario,
    ScenarioStatus,
    StoredScenario,
)
from orbit.agent.domain.storage_halt import StorageErrorKind
from orbit.agent.domain.triggers import SetOutcome
from orbit.agent.domain.verification import (
    CheckSet,
    StepFailed,
    StepKilled,
    StepOutcome,
    StepPassed,
    VerificationStep,
)
from orbit.protocol import (
    AgentExited,
    Event,
    ScenarioChanged,
    TaskSpec,
    TaskState,
)
from orbit.tracing import AttributeKey, SpanEventName, SpanName
from tests.agent_fakes import (
    LINT,
    FakeStore,
    FakeTree,
    Steps,
    agent_exited,
    board,
    checking,
    claims_done,
    events_until,
    session_for,
    settle,
    start,
)
from tests.habitat_fakes import FakeCheckouts, FakeSpecCopies
from tests.habitat_path import LOCAL_MIRROR, prove_habitat
from tests.local_runtime import LocalRuntime
from tests.telemetry_helpers import Traced
from tests.waiting import eventually

SESSION = "s1"
MARKER = "zircon-walrus-7731"
SCENARIO = Scenario(
    session_id=SESSION,
    title="A late login is refused",
    sentence="Given an expired token, when a user logs in, then the login is refused.",
    interface="the login endpoint",
    needs=("1",),
    author=WRITER_AUTHOR,
    at=datetime(2026, 12, 27, 9, 30, tzinfo=UTC),
    files={"test_x.py": "def test_x(): assert 1\n"},
    command=("pytest", ".orbit-hidden/test_x.py"),
)
OTHER = replace(SCENARIO, files={"test_x.py": "def test_x(): assert 2\n"}, command=("pytest",))
LANDED = TaskState(id="1", task=TaskSpec(prompt="Do it."), status="completed", commit="abc123")


class SavingFails(FakeStore):
    """A store whose saves of the scenarios named in :attr:`refused` fail."""

    def __init__(self) -> None:
        super().__init__()
        self.refused: set[int] = set()

    async def update_scenario(self, stored: StoredScenario) -> bool:
        if stored.id in self.refused:
            raise StorageFailed("disk full", "orbit.db", "disk full", StorageErrorKind.UNKNOWN)
        return await super().update_scenario(stored)


class Run:
    """The ``scenarios`` set run through :class:`ScenarioRuns` over scenarios in :attr:`store`,
    its steps coming out as :attr:`outcomes` say by name, each printing :data:`MARKER`."""

    def __init__(self, tasks: tuple[TaskState, ...] = (LANDED,)) -> None:
        self.events: list[Event] = []
        self.store = SavingFails()
        self.traced = Traced()
        self.tasks = tasks
        self.outcomes: dict[str, StepOutcome] = {}
        self.ran: list[str] = []
        self.gate: asyncio.Event | None = None
        self.copies = FakeSpecCopies()
        self.scenarios = Scenarios(self.store, self.publish)
        self.runs = ScenarioRuns(self.scenarios, lambda: self.tasks, lambda: self.sets)
        slots = CheckSlots()
        site = SetSite(
            FakeTree(),
            self.run_step,
            self.publish,
            lambda: False,
            self.ignore,
            self.finish,
            CheckSeat(lambda: slots, "ws", lambda: BACKGROUND),
            self.images(),
            self.runs.read_hidden_files,
            self.runs.hear,
        )
        self.sets: SetRuns | None = SetRuns((), site, SetTracing(self.traced.telemetry, "ws"))

    def images(self) -> StepImages:
        record = prove_habitat("ws", None, ("Dockerfile",))
        run = RunSite(LocalRuntime(), addresses=RunAddresses())
        site = ContainerSite(
            run, "ws", LOCAL_MIRROR, lambda: record, FakeCheckouts(), spec_copies=self.copies
        )
        return StepImages(site)

    async def add(self, scenario: Scenario) -> int:
        stored = await self.scenarios.add(scenario)
        return stored.id

    async def publish(self, event: Event) -> None:
        self.events.append(event)

    async def ignore(self, result: SetResult) -> None:
        pass

    async def finish(self, outcome: SetOutcome) -> bool:
        return False

    async def run_step(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        self.ran.append(step.name)
        if self.gate is not None:
            await asyncio.wait_for(self.gate.wait(), 5)
        return self.outcomes.get(step.name, StepPassed(MARKER))

    async def ended(self, count: int = 1) -> None:
        await eventually(lambda: len(self.exits()) >= count)

    def exits(self) -> list[AgentExited]:
        return [event for event in self.events if isinstance(event, AgentExited)]

    def status(self, scenario_id: int) -> ScenarioStatus | None:
        stored = self.scenarios.find(scenario_id)
        return None if stored is None else stored.scenario.status

    def changes(self) -> list[ScenarioChanged]:
        return [event for event in self.events if isinstance(event, ScenarioChanged)]

    def set_span(self) -> ReadableSpan:
        [span] = self.traced.spans(SpanName.CHECK_SET)
        return span


def recorded_text(span: ReadableSpan) -> str:
    events = [(event.name, dict(event.attributes or {})) for event in span.events]
    return repr((dict(span.attributes or {}), events, span.status.description))


def unrun_events(span: ReadableSpan) -> list[dict[str, Any]]:
    return [
        dict(event.attributes or {})
        for event in span.events
        if event.name == SpanEventName.SCENARIO_UNRUN
    ]


async def test_firing_with_no_scenario_ready_runs_nothing() -> None:
    run = Run(tasks=())
    await run.add(SCENARIO)

    assert run.runs.fire("scenarios") is False
    assert run.events[1:] == [] and run.ran == []


async def test_firing_without_set_runs_runs_nothing() -> None:
    run = Run()
    await run.add(SCENARIO)
    run.sets = None

    assert run.runs.fire("scenarios") is False


async def test_firing_with_two_ready_runs_one_run_of_their_two_steps() -> None:
    run = Run()
    first, second = await run.add(SCENARIO), await run.add(OTHER)

    assert run.runs.fire("scenarios") is True
    await run.ended()

    assert run.ran == [f"S{first}", f"S{second}"]
    assert [files for _, files in run.copies.hidden] == [SCENARIO.files, OTHER.files]
    assert len(run.exits()) == 1


async def test_a_run_records_each_scenario_as_passing_or_failing_without_its_output() -> None:
    run = Run()
    first, second = await run.add(SCENARIO), await run.add(OTHER)
    run.outcomes = {f"S{second}": StepFailed(MARKER, 1)}
    before = len(run.changes())

    run.runs.fire("scenarios")
    await run.ended()

    assert (run.status(first), run.status(second)) == ("passing", "failing")
    assert [(c.scenario_id, c.status) for c in run.changes()[before:]] == [
        (first, "passing"),
        (second, "failing"),
    ]
    assert [event for event in run.events if MARKER in repr(event)] == []
    assert [s for s in run.traced.spans(SpanName.VERIFY_STEP) if MARKER in recorded_text(s)] == []
    assert MARKER not in recorded_text(run.set_span())


async def test_a_draft_scenario_runs_and_stays_a_draft() -> None:
    run = Run()
    scenario_id = await run.add(SCENARIO)
    run.outcomes = {f"S{scenario_id}": StepFailed(MARKER, 1)}

    run.runs.fire("scenarios")
    await run.ended()

    stored = run.scenarios.find(scenario_id)
    assert stored is not None
    assert (stored.scenario.approval, stored.scenario.status) == ("draft", "failing")


async def test_a_killed_step_leaves_its_scenario_as_it_was_and_notes_its_verdict() -> None:
    run = Run()
    scenario_id = await run.add(SCENARIO)
    run.outcomes = {f"S{scenario_id}": StepKilled(MARKER)}

    run.runs.fire("scenarios")
    await run.ended()

    span = run.set_span()
    assert run.status(scenario_id) == "waiting"
    assert unrun_events(span) == [
        {AttributeKey.SCENARIO_ID: scenario_id, AttributeKey.SCENARIO_VERDICT: "killed"}
    ]
    assert MARKER not in recorded_text(span)


async def test_a_step_that_cant_start_leaves_its_scenario_as_it_was() -> None:
    run = Run()
    scenario_id = await run.add(SCENARIO)
    run.outcomes = {f"S{scenario_id}": StepFailed("no podman")}

    run.runs.fire("scenarios")
    await run.ended()

    assert run.status(scenario_id) == "waiting"
    assert unrun_events(run.set_span()) == [
        {AttributeKey.SCENARIO_ID: scenario_id, AttributeKey.SCENARIO_VERDICT: "unstarted"}
    ]


async def test_a_failed_save_skips_its_scenario_and_records_the_others() -> None:
    run = Run()
    first, second = await run.add(SCENARIO), await run.add(OTHER)
    run.store.refused = {first}

    run.runs.fire("scenarios")
    await run.ended()

    unsaved = [e for e in run.set_span().events if e.name == SpanEventName.SCENARIO_UNSAVED]
    assert (run.status(first), run.status(second)) == ("waiting", "passing")
    assert [dict(e.attributes or {})[AttributeKey.SCENARIO_ID] for e in unsaved] == [first]


async def test_a_scenario_retired_after_its_run_started_fails_its_step_unstarted() -> None:
    run = Run()
    scenario_id = await run.add(SCENARIO)
    await run.scenarios.change(
        scenario_id, lambda s: replace(s, scenario=replace(s.scenario, status="retired"))
    )
    step = VerificationStep(f"S{scenario_id}", ("x",))
    assert run.sets is not None
    run.sets.use_sets((CheckSet(SCENARIO_SET, (step,), visibility="hidden"),))
    run.sets.run(SCENARIO_SET, "scenarios")
    await run.ended()

    assert run.ran == []
    assert run.status(scenario_id) == "retired"


async def test_a_run_going_finishes_as_it_started_and_runs_once_more_with_those_ready_then() -> (
    None
):
    run = Run()
    first = await run.add(SCENARIO)
    run.gate = asyncio.Event()
    run.runs.fire("scenarios")
    await eventually(lambda: run.ran)
    second = await run.add(OTHER)

    assert run.runs.fire("scenarios") is True
    run.gate.set()
    await run.ended(2)

    assert run.ran == [f"S{first}", f"S{first}", f"S{second}"]


async def test_another_sets_steps_read_no_files() -> None:
    run = Run()
    assert await run.runs.read_hidden_files("other", "x") == {}


@pytest.mark.parametrize("step", ["S9", "S1", "setup"])
async def test_files_of_a_scenario_unknown_or_retired_cant_be_read(step: str) -> None:
    run = Run()
    retired = replace(SCENARIO, status="retired")
    await run.add(retired)

    with pytest.raises(HiddenFilesUnread):
        await run.runs.read_hidden_files("scenarios", step)


async def test_a_held_scenarios_files_are_read_for_its_step() -> None:
    run = Run()
    scenario_id = await run.add(SCENARIO)

    assert await run.runs.read_hidden_files("scenarios", f"S{scenario_id}") == SCENARIO.files


async def test_another_sets_run_records_no_scenario() -> None:
    run = Run()
    scenario_id = await run.add(SCENARIO)
    other = CheckSet("other", (VerificationStep(f"S{scenario_id}", ("x",)),), visibility="hidden")

    await run.runs.hear(SetResult(other, "base", "x", verdicts=((f"S{scenario_id}", "passed"),)))

    assert run.status(scenario_id) == "waiting"


def hosted(steps: Steps, copies: FakeSpecCopies) -> WorkspaceHost:
    session, _, _ = session_for(
        claims_done,
        verification=checking((LINT,), steps),
        tree=FakeTree(),
        habitat_checkouts=HabitatCheckouts(FakeCheckouts(), LOCAL_MIRROR, copies),
    )
    return session


async def landed_task(session: WorkspaceHost) -> TaskState:
    await start(session)
    events = await asyncio.wait_for(settle(session), 10)
    [state] = board(events)
    assert state.commit is not None
    return state


async def seed(session: WorkspaceHost, state: TaskState) -> StoredScenario:
    scenario = replace(SCENARIO, session_id=session._keeper.id, needs=(state.id,))
    return await session._scenarios.add(scenario)


async def test_a_hosts_scenario_run_mounts_a_seeded_scenarios_files_in_its_step() -> None:
    copies = FakeSpecCopies()
    steps = Steps(True, True)
    session = hosted(steps, copies)
    stored = await seed(session, await landed_task(session))

    assert session._scenario_runs.fire("scenarios") is True
    await events_until(session, agent_exited("set-scenarios"))
    found = session._scenarios.find(stored.id)
    await session.close()

    assert steps.runs == [LINT.name, f"S{stored.id}"]
    assert [files for _, files in copies.hidden] == [SCENARIO.files]
    assert found is not None and found.scenario.status == "passing"


async def test_a_scenario_run_cut_short_by_closing_the_host_leaves_its_status() -> None:
    steps = Steps(True, True)
    session = hosted(steps, FakeSpecCopies())
    stored = await seed(session, await landed_task(session))
    steps.gate = asyncio.Event()

    session._scenario_runs.fire("scenarios")
    await eventually(lambda: len(steps.runs) == 2)
    await session.close()

    found = session._scenarios.find(stored.id)
    assert found is not None and found.scenario.status == "waiting"
