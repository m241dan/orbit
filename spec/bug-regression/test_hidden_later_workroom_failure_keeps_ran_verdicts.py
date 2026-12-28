import sys
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from orbit.agent.application.check_slots import BACKGROUND, CheckSeat, CheckSlots
from orbit.agent.application.container_steps import ContainerSite, StepImages
from orbit.agent.application.egress_refusals import RunAddresses
from orbit.agent.application.ports import ContainerPlace
from orbit.agent.application.run_site import RunSite
from orbit.agent.application.scenario_runs import ScenarioRuns
from orbit.agent.application.scenarios import Scenarios
from orbit.agent.application.set_runs import SetResult, SetRuns, SetSite
from orbit.agent.application.set_trace import SetTracing
from orbit.agent.domain.scenarios import Scenario, ScenarioFiles, ScenarioStatus
from orbit.agent.domain.triggers import SetOutcome
from orbit.agent.domain.verification import StepOutcome, StepPassed, VerificationStep
from orbit.protocol import WRITER_SCENARIO_AUTHOR, AgentExited, Event, TaskSpec, TaskState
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
OTHER_FILES = ScenarioFiles({"test_x.py": "def test_x(): assert 2\n"}, ("pytest",))
LANDED = TaskState(id="1", task=TaskSpec(prompt="Do it."), status="completed", commit="abc123")


class Run:
    def __init__(self) -> None:
        self.events: list[Event] = []
        self.traced = Traced()
        self.ran: list[str] = []
        self.results: list[SetResult] = []
        self.checkouts = FakeCheckouts()
        self.no_room_for: str | None = None
        self.scenarios = Scenarios(FakeStore(), self.publish)
        self.runs = ScenarioRuns(self.scenarios, lambda: (LANDED,), lambda: self.sets)
        slots = CheckSlots()
        record = prove_habitat("ws", None, ("Dockerfile",))
        container = ContainerSite(
            RunSite(LocalRuntime(), addresses=RunAddresses()),
            "ws",
            LOCAL_MIRROR,
            lambda: record,
            self.checkouts,
            spec_copies=FakeSpecCopies(),
        )
        site = SetSite(
            FakeTree(),
            self.run_step,
            self.publish,
            lambda: False,
            self.ignore,
            self.finish,
            CheckSeat(lambda: slots, "ws", lambda: BACKGROUND),
            StepImages(container),
            self.read_hidden_files,
            self.hear,
        )
        self.sets: SetRuns | None = SetRuns((), site, SetTracing(self.traced.telemetry, "ws"))

    async def publish(self, event: Event) -> None:
        self.events.append(event)

    async def ignore(self, result: SetResult) -> None:
        pass

    async def finish(self, outcome: SetOutcome) -> bool:
        return False

    async def hear(self, result: SetResult) -> None:
        self.results.append(result)
        await self.runs.hear(result)

    async def read_hidden_files(self, set_name: str, step: VerificationStep) -> Mapping[str, str]:
        files = await self.runs.read_hidden_files(set_name, step)
        if step.name == self.no_room_for:
            self.checkouts.make_failure = "disk full"
        return files

    async def run_step(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        self.ran.append(step.name)
        return StepPassed("ok")

    def status(self, scenario_id: int) -> ScenarioStatus | None:
        stored = self.scenarios.find(scenario_id)
        return None if stored is None else stored.scenario.status


async def test_a_second_steps_workroom_failure_keeps_the_first_steps_passed_verdict() -> None:
    run = Run()
    first = (await add_written_scenario(run.scenarios, SCENARIO, FILES)).id
    second = (await add_written_scenario(run.scenarios, SCENARIO, OTHER_FILES)).id
    run.no_room_for = f"S{second}"

    run.runs.fire("scenarios")
    await eventually(lambda: any(isinstance(event, AgentExited) for event in run.events))

    assert run.ran == [f"S{first}"]
    [result] = run.results
    assert dict(result.verdicts)[f"S{first}"] == "passed"
    assert run.status(first) == "passing"
