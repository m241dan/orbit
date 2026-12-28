import asyncio
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from opentelemetry.sdk.trace import ReadableSpan

from orbit.agent.application.check_slots import BACKGROUND, CheckSeat, CheckSlots
from orbit.agent.application.container_steps import ContainerSite, StepImages
from orbit.agent.application.egress_refusals import RunAddresses
from orbit.agent.application.run_site import RunSite
from orbit.agent.application.scenario_runs import ScenarioRuns
from orbit.agent.application.scenarios import Scenarios
from orbit.agent.application.set_runs import SetResult, SetRuns, SetSite
from orbit.agent.application.set_trace import SetTracing
from orbit.agent.domain.scenario_runs import MAX_HELD_FIRES
from orbit.agent.domain.scenarios import Scenario, ScenarioFiles
from orbit.agent.domain.triggers import SetOutcome
from orbit.agent.domain.verification import StepOutcome, StepPassed, VerificationStep
from orbit.protocol import (
    WRITER_SCENARIO_AUTHOR,
    AgentExited,
    Event,
    TaskSpec,
    TaskState,
)
from orbit.tracing import SpanEventName, SpanName
from tests.agent_fakes import FakeStore, FakeTree
from tests.conftest import orbit_directories, tmp_path  # noqa: F401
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
LANDED = TaskState(id="1", task=TaskSpec(prompt="Do it."), status="completed", commit="abc123")


class FiringSetRuns(SetRuns):
    def __init__(self, site: SetSite, tracing: SetTracing) -> None:
        super().__init__((), site, tracing)
        self.fired: list[str] = []

    def run(self, name: str, trigger: str) -> None:
        self.fired.append(name)
        super().run(name, trigger)


class Run:
    def __init__(self) -> None:
        self.events: list[Event] = []
        self.traced = Traced()
        self.ran: list[str] = []
        self.gate: asyncio.Event | None = None
        self.scenarios = Scenarios(FakeStore(), self.publish)
        self.runs = ScenarioRuns(self.scenarios, lambda: (LANDED,), lambda: self.firing)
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
        self.firing = FiringSetRuns(site, SetTracing(self.traced.telemetry, "ws"))

    def images(self) -> StepImages:
        record = prove_habitat("ws", None, ("Dockerfile",))
        run = RunSite(LocalRuntime(), addresses=RunAddresses())
        site = ContainerSite(
            run, "ws", LOCAL_MIRROR, lambda: record, FakeCheckouts(), spec_copies=FakeSpecCopies()
        )
        return StepImages(site)

    async def publish(self, event: Event) -> None:
        self.events.append(event)

    async def ignore(self, result: SetResult) -> None:
        pass

    async def finish(self, outcome: SetOutcome) -> bool:
        return False

    async def run_step(self, step: VerificationStep, root: str, place: object) -> StepOutcome:
        self.ran.append(step.name)
        if self.gate is not None:
            await asyncio.wait_for(self.gate.wait(), 5)
        return StepPassed("ok")

    async def fired(self, count: int) -> None:
        await eventually(lambda: len(self.firing.fired) == count)

    async def ended(self, count: int) -> None:
        await eventually(
            lambda: len([e for e in self.events if isinstance(e, AgentExited)]) >= count
        )


def unrecorded_events(span: ReadableSpan) -> list[dict[str, Any]]:
    return [
        dict(event.attributes or {})
        for event in span.events
        if event.name in (SpanEventName.SCENARIO_UNRECORDED, SpanEventName.SCENARIO_UNRUN)
    ]


async def test_a_scenarios_run_going_keeps_its_steps_and_verdicts_past_the_held_fires_cap() -> None:
    run = Run()
    first = (await add_written_scenario(run.scenarios, SCENARIO, FILES)).id
    second = (await add_written_scenario(run.scenarios, SCENARIO, FILES)).id
    run.gate = asyncio.Event()
    assert run.runs.fire("scenarios") is True
    await eventually(lambda: len(run.ran) == 1)

    for count in range(MAX_HELD_FIRES):
        assert run.runs.fire("scenarios") is True
        await run.fired(count + 2)
    run.gate.set()
    await run.ended(2)

    first_run = run.traced.spans(SpanName.CHECK_SET)[0]
    assert run.ran[:2] == [f"S{first}", f"S{second}"]
    assert unrecorded_events(first_run) == []
