from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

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
from orbit.agent.domain.verification import StepFailed, StepOutcome, StepPassed, VerificationStep
from orbit.protocol import WRITER_SCENARIO_AUTHOR, AgentExited, Event, TaskSpec, TaskState
from orbit.tracing import AttributeKey, SpanEventName, SpanName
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


class Run:
    """The ``scenarios`` set run through :class:`ScenarioRuns`, its steps coming out as
    :attr:`outcomes` say by name, else passing; reading the files of a step :attr:`no_room_for`
    names leaves no room for that step's workroom alone."""

    def __init__(self) -> None:
        self.events: list[Event] = []
        self.traced = Traced()
        self.ran: list[str] = []
        self.results: list[SetResult] = []
        self.outcomes: dict[str, StepOutcome] = {}
        self.no_room_for = ""
        self.checkouts = FakeCheckouts()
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
            self.read_hidden_files,
            self.hear,
        )
        self.sets: SetRuns | None = SetRuns((), site, SetTracing(self.traced.telemetry, "ws"))

    def images(self) -> StepImages:
        record = prove_habitat("ws", None, ("Dockerfile",))
        run = RunSite(LocalRuntime(), addresses=RunAddresses())
        site = ContainerSite(
            run, "ws", LOCAL_MIRROR, lambda: record, self.checkouts, spec_copies=FakeSpecCopies()
        )
        return StepImages(site)

    async def add(self, written: ScenarioFiles) -> int:
        stored = await add_written_scenario(self.scenarios, SCENARIO, written)
        return stored.id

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
        self.checkouts.make_failure = "disk full" if step.name == self.no_room_for else None
        return files

    async def run_step(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        self.ran.append(step.name)
        return self.outcomes.get(step.name, StepPassed("ok"))

    async def run_set(self) -> SetResult:
        self.runs.fire("scenarios")
        await eventually(lambda: any(isinstance(event, AgentExited) for event in self.events))
        [result] = self.results
        return result

    def status(self, scenario_id: int) -> ScenarioStatus | None:
        stored = self.scenarios.find(scenario_id)
        return None if stored is None else stored.scenario.status

    def unrun_events(self) -> list[dict[str, Any]]:
        [span] = self.traced.spans(SpanName.CHECK_SET)
        return [
            dict(event.attributes or {})
            for event in span.events
            if event.name == SpanEventName.SCENARIO_UNRUN
        ]


def list_failed_steps(result: SetResult) -> list[str]:
    return [found.step.name for found in result.failures]


async def test_a_later_steps_workroom_failure_keeps_the_ran_steps_pass() -> None:
    run = Run()
    first, second = await run.add(FILES), await run.add(OTHER_FILES)
    run.no_room_for = f"S{second}"

    result = await run.run_set()

    assert run.ran == [f"S{first}"]
    assert result.verdicts == ((f"S{first}", "passed"), (f"S{second}", "unstarted"))
    assert list_failed_steps(result) == [f"S{second}"]
    assert (run.status(first), run.status(second)) == ("passing", "waiting")
    assert run.unrun_events() == [
        {AttributeKey.SCENARIO_ID: second, AttributeKey.SCENARIO_VERDICT: "unstarted"}
    ]


async def test_a_later_steps_workroom_failure_keeps_the_ran_steps_failure() -> None:
    run = Run()
    first, second = await run.add(FILES), await run.add(OTHER_FILES)
    run.no_room_for = f"S{second}"
    run.outcomes = {f"S{first}": StepFailed("assert 1 == 2", 1)}

    result = await run.run_set()

    assert result.verdicts == ((f"S{first}", "failed"), (f"S{second}", "unstarted"))
    assert list_failed_steps(result) == [f"S{first}", f"S{second}"]


async def test_a_first_steps_workroom_failure_still_runs_the_next_step() -> None:
    run = Run()
    first, second = await run.add(FILES), await run.add(OTHER_FILES)
    run.no_room_for = f"S{first}"

    result = await run.run_set()

    assert run.ran == [f"S{second}"]
    assert result.verdicts == ((f"S{first}", "unstarted"), (f"S{second}", "passed"))
    assert (run.status(first), run.status(second)) == ("waiting", "passing")
