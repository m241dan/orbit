import asyncio
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

import pytest
from opentelemetry.sdk.trace import ReadableSpan

from orbit.agent.application.check_slots import BACKGROUND, CheckSeat, CheckSlots
from orbit.agent.application.container_steps import ContainerSite, StepImages
from orbit.agent.application.egress_refusals import RunAddresses
from orbit.agent.application.ports import ContainerPlace, HiddenFilesUnread
from orbit.agent.application.run_site import RunSite
from orbit.agent.application.scenario_runs import ScenarioRuns
from orbit.agent.application.scenarios import Scenarios
from orbit.agent.application.set_runs import SetResult, SetRuns, SetSite
from orbit.agent.application.set_trace import SetTracing
from orbit.agent.domain.scenario_runs import MAX_HELD_FIRES
from orbit.agent.domain.scenarios import Scenario, ScenarioFiles, ScenarioStatus
from orbit.agent.domain.triggers import SetOutcome
from orbit.agent.domain.verification import CheckSet, StepOutcome, StepPassed, VerificationStep
from orbit.protocol import WRITER_SCENARIO_AUTHOR, AgentExited, Event, TaskSpec, TaskState
from orbit.tracing import SpanEventName, SpanName
from tests.agent_fakes import FakeStore, FakeTree
from tests.habitat_fakes import FakeCheckouts, FakeSpecCopies
from tests.habitat_path import LOCAL_MIRROR, prove_habitat
from tests.local_runtime import LocalRuntime
from tests.scenario_helpers import add_written_scenario
from tests.telemetry_helpers import Traced
from tests.waiting import eventually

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


class GivenSetRuns(SetRuns):
    """Set runs noting each set given in :attr:`given` and the name of each set run in
    :attr:`fired`."""

    def __init__(self, site: SetSite, tracing: SetTracing) -> None:
        super().__init__((), site, tracing)
        self.given: list[CheckSet] = []
        self.fired: list[str] = []

    def use_sets(self, sets: Sequence[CheckSet]) -> None:
        self.given.extend(sets)
        super().use_sets(sets)

    def run(self, name: str, trigger: str) -> None:
        self.fired.append(name)
        super().run(name, trigger)


class Run:
    """The ``scenarios`` set run through :class:`ScenarioRuns`, each step passing once
    :attr:`gate`, if set, opens."""

    def __init__(self) -> None:
        self.events: list[Event] = []
        self.traced = Traced()
        self.ran: list[str] = []
        self.commands: list[tuple[str, ...]] = []
        self.gate: asyncio.Event | None = None
        self.scenarios = Scenarios(FakeStore(), self.publish)
        self.runs = ScenarioRuns(self.scenarios, lambda: (LANDED,), lambda: self.sets)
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
        self.sets = GivenSetRuns(site, SetTracing(self.traced.telemetry, "ws"))

    def images(self) -> StepImages:
        record = prove_habitat("ws", None, ("Dockerfile",))
        run = RunSite(LocalRuntime(), addresses=RunAddresses())
        site = ContainerSite(
            run, "ws", LOCAL_MIRROR, lambda: record, FakeCheckouts(), spec_copies=FakeSpecCopies()
        )
        return StepImages(site)

    async def add(self, written: ScenarioFiles = FILES) -> int:
        return (await add_written_scenario(self.scenarios, SCENARIO, written)).id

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
        self.commands.append(step.command)
        if self.gate is not None:
            await asyncio.wait_for(self.gate.wait(), 5)
        return StepPassed("ok")

    async def hold_step(self, count: int) -> None:
        self.gate = asyncio.Event()
        assert self.runs.fire("scenarios") is True
        await eventually(lambda: len(self.ran) == count)

    async def fired(self, count: int) -> None:
        await eventually(lambda: len(self.sets.fired) == count)

    async def ended(self, count: int) -> None:
        await eventually(
            lambda: len([event for event in self.events if isinstance(event, AgentExited)]) >= count
        )

    async def cancel_held_run(self, count: int) -> CheckSet:
        await self.hold_step(count)
        assert self.sets.cancel("set-scenarios") is True
        await self.ended(count)
        return self.sets.given[-1]

    def status(self, scenario_id: int) -> ScenarioStatus | None:
        stored = self.scenarios.find(scenario_id)
        return None if stored is None else stored.scenario.status


def unrecorded_events(span: ReadableSpan) -> list[dict[str, Any]]:
    return [
        dict(event.attributes or {})
        for event in span.events
        if event.name in (SpanEventName.SCENARIO_UNRECORDED, SpanEventName.SCENARIO_UNRUN)
    ]


async def test_a_run_held_mid_step_keeps_its_fire_however_often_scenarios_fire_meanwhile() -> None:
    run = Run()
    first, second = await run.add(), await run.add(OTHER_FILES)
    await run.hold_step(1)

    for count in range(3 * MAX_HELD_FIRES):
        assert run.runs.fire("scenarios") is True
        await run.fired(count + 2)
    assert run.gate is not None
    run.gate.set()
    await run.ended(2)

    first_run = run.traced.spans(SpanName.CHECK_SET)[0]
    assert run.ran[:2] == [f"S{first}", f"S{second}"]
    assert run.commands[:2] == [FILES.command, OTHER_FILES.command]
    assert unrecorded_events(first_run) == []
    assert (run.status(first), run.status(second)) == ("passing", "passing")


async def test_a_cancelled_runs_steps_are_not_held_once_a_later_run_is_heard() -> None:
    run = Run()
    await run.add()
    cancelled = await run.cancel_held_run(1)

    run.gate = None
    assert run.runs.fire("scenarios") is True
    await run.ended(2)

    with pytest.raises(HiddenFilesUnread, match="to run is held"):
        await run.runs.read_hidden_files("scenarios", cancelled.steps[0])


async def test_the_fires_of_cancelled_runs_held_stay_within_the_bound() -> None:
    run = Run()
    await run.add()
    cancelled = [await run.cancel_held_run(count + 1) for count in range(MAX_HELD_FIRES + 1)]

    with pytest.raises(HiddenFilesUnread, match="to run is held"):
        await run.runs.read_hidden_files("scenarios", cancelled[0].steps[0])
    assert await run.runs.read_hidden_files("scenarios", cancelled[-1].steps[0]) == FILES.files
