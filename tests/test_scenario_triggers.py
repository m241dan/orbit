import asyncio
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from orbit.agent.application.habitat_builder import HabitatCheckouts
from orbit.agent.application.ports import ContainerPlace
from orbit.agent.application.scenario_runs import ScenarioRunParts, ScenarioRuns
from orbit.agent.application.scenarios import Scenarios
from orbit.agent.application.set_runs import SetRuns
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.triggers import TriggerEngine, TriggerHooks
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.scenario_tools import ScenarioSave
from orbit.agent.domain.triggers import Trigger
from orbit.agent.domain.verification import CheckSet, StepOutcome, StepPassed, VerificationStep
from orbit.execution import ignore_awaited
from orbit.protocol import (
    CODER,
    AgentStarted,
    Event,
    Notice,
    TaskSpec,
    TaskState,
    TaskStatus,
)
from tests.agent_fakes import (
    LINT,
    SHIPPED_TRIGGERS,
    TRIGGERS,
    FakeStore,
    FakeTree,
    Steps,
    agent_exited,
    board,
    checking,
    claims_done,
    count_seeds,
    desk_for,
    events_until,
    session_for,
    settle,
    start,
)
from tests.habitat_fakes import FakeCheckouts, FakeSpecCopies
from tests.habitat_path import LOCAL_MIRROR
from tests.loop_quiet import quiet_within
from tests.scenario_helpers import FILES, add_scenario, add_written_scenario
from tests.scenario_helpers import SCENARIO as LATE_LOGIN
from tests.waiting import eventually

COPY = "/state/checkouts/ws/copy-1"
TEST_FILE = ".orbit-hidden/test_x.py"
COMMAND = ("pytest", TEST_FILE)
SCENARIO = replace(LATE_LOGIN, session_id="session-1", at=datetime(2026, 12, 28, 9, 30, tzinfo=UTC))
BENCH = VerificationStep("Bench", ("pytest", "benchmarks"), "bench")
SCENARIO_TRIGGERS = {"scenarios": SHIPPED_TRIGGERS["scenarios"]}


def task(task_id: str, commit: str | None = None) -> TaskState:
    status: TaskStatus = "pending" if commit is None else "completed"
    return TaskState(
        id=task_id, task=TaskSpec(prompt=f"Task {task_id}"), status=status, commit=commit
    )


def find_no_set_runs() -> SetRuns | None:
    return None


class Engine:
    """A trigger engine over :attr:`board`, whose ``scenario-ready`` guard counts the scenarios
    of :attr:`scenarios` ready as the board's tasks say, recording the sets it runs."""

    def __init__(self, triggers: dict[str, Trigger]) -> None:
        self.events: list[Event] = []
        self.checks_run: list[str] = []
        self.tasks = Tasks(TaskBoard(), self.publish)
        self.board = self.tasks.board
        self.scenarios = Scenarios(FakeStore(), self.publish)
        runs = ScenarioRuns(
            ScenarioRunParts(
                self.scenarios,
                lambda: self.board.tasks,
                find_no_set_runs,
                ignore_awaited,
                ignore_awaited,
                count_seeds(),
                lambda: SCENARIO.at,
            )
        )
        desk = desk_for(self.publish, tree=FakeTree(), triggers=triggers)
        hooks = TriggerHooks(self.kick, self.run_checks, runs.count_ready, ignore_awaited)
        self.engine = TriggerEngine(desk, self.tasks, hooks)

    async def publish(self, event: Event) -> None:
        self.events.append(event)

    def kick(self, role: str) -> None:
        pass

    def run_checks(self, checks: str, trigger: str) -> None:
        self.checks_run.append(trigger)

    def notices(self) -> list[Notice]:
        return [event for event in self.events if isinstance(event, Notice)]


async def test_a_landing_with_one_of_two_needs_landed_runs_no_scenario_and_says_nothing() -> None:
    engine = Engine(SCENARIO_TRIGGERS)
    await add_written_scenario(engine.scenarios, replace(SCENARIO, needs=("1", "2")), FILES)
    engine.board.restore([task("1", "c1"), task("2")])

    await engine.engine.landed(engine.board.get("1"), "c1")

    assert engine.checks_run == []
    assert engine.notices() == []


async def test_the_landing_of_a_scenarios_last_need_runs_the_scenarios() -> None:
    engine = Engine(SCENARIO_TRIGGERS)
    await add_written_scenario(engine.scenarios, replace(SCENARIO, needs=("1", "2")), FILES)
    engine.board.restore([task("1", "c1"), task("2", "c2")])

    await engine.engine.landed(engine.board.get("2"), "c2")

    assert engine.checks_run == ["scenarios"]


async def test_a_scenario_without_files_holds_the_scenarios_back_on_its_landing() -> None:
    engine = Engine(SCENARIO_TRIGGERS)
    await add_scenario(engine.scenarios, SCENARIO)
    engine.board.restore([task("1", "c1")])

    await engine.engine.landed(engine.board.get("1"), "c1")

    assert engine.checks_run == []


async def test_a_saved_scenario_whose_need_is_running_holds_the_scenarios_back() -> None:
    engine = Engine({"scenario-saved": SHIPPED_TRIGGERS["scenario-saved"]})
    await add_written_scenario(engine.scenarios, SCENARIO, FILES)
    engine.board.restore([task("1")])

    await engine.engine.fire_scenario_saved()

    assert engine.checks_run == []


async def test_a_saved_scenario_whose_needs_landed_runs_the_scenarios() -> None:
    engine = Engine({"scenario-saved": SHIPPED_TRIGGERS["scenario-saved"]})
    await add_written_scenario(engine.scenarios, SCENARIO, FILES)
    engine.board.restore([task("1", "c1")])

    await engine.engine.fire_scenario_saved()

    assert engine.checks_run == ["scenario-saved"]


class GatedScenarios:
    """A step runner passing every step, whose scenario steps wait on :attr:`gate` while it's
    given, recording each run."""

    def __init__(self) -> None:
        self.runs: list[str] = []
        self.gate: asyncio.Event | None = None

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        self.runs.append(step.name)
        if step.set == "scenarios" and self.gate is not None:
            await asyncio.wait_for(self.gate.wait(), 5)
        return StepPassed("all good")


def host(
    runner: Steps | GatedScenarios, checkouts: FakeCheckouts, scripts: int = 1, **options: Any
) -> WorkspaceHost:
    session, _, _ = session_for(
        *([claims_done] * scripts),
        verification=checking((LINT,), runner),
        tree=FakeTree(),
        habitat_checkouts=HabitatCheckouts(checkouts, LOCAL_MIRROR, FakeSpecCopies()),
        **options,
    )
    return session


def hold_test_file() -> FakeCheckouts:
    checkouts = FakeCheckouts()
    checkouts.copy_changes[COPY] = {TEST_FILE: "def test_x(): assert 1\n"}
    return checkouts


async def save(session: WorkspaceHost, scenario_id: int) -> None:
    tools = session._desk.scenario_tools
    assert tools is not None
    reply = await tools.save(ScenarioSave(scenario_id, (TEST_FILE,), COMMAND), COPY, "9")
    assert not reply.is_error, reply.text


def scenario_runs_started(events: list[Event]) -> int:
    return sum(1 for e in events if isinstance(e, AgentStarted) and e.agent_id == "set-scenarios")


async def test_a_scenario_saved_while_its_task_runs_waits_then_runs_once_the_task_lands() -> None:
    steps = Steps(True, True)
    session = host(steps, hold_test_file())
    stored = await add_scenario(session._scenarios, SCENARIO)
    steps.gate = asyncio.Event()
    await start(session)
    await eventually(lambda: steps.runs == [LINT.name])

    await save(session, stored.id)
    await quiet_within(0.2)
    assert steps.runs == [LINT.name]

    steps.gate.set()
    await events_until(session, agent_exited("set-scenarios"))
    await session.close()

    assert steps.runs == [LINT.name, f"S{stored.id}"]


async def test_a_scenario_saved_after_its_task_landed_runs_on_its_save() -> None:
    steps = Steps(True, True)
    session = host(steps, hold_test_file())
    stored = await add_scenario(session._scenarios, SCENARIO)
    await start(session)
    events = await asyncio.wait_for(settle(session), 10)
    [landed] = board(events)
    assert landed.commit is not None
    assert scenario_runs_started(events) == 0

    await save(session, stored.id)
    await events_until(session, agent_exited("set-scenarios"))
    await session.close()

    assert steps.runs == [LINT.name, f"S{stored.id}"]


async def test_a_landing_runs_orbits_scenarios_through_their_runs_and_a_projects_set_its_own() -> (
    None
):
    steps = Steps(True, True, True)
    bench = Trigger(on="task_landed", checks="bench", when={"role": CODER})
    session = host(
        steps,
        FakeCheckouts(),
        sets=(CheckSet("bench", (BENCH,)),),
        triggers={**TRIGGERS, "bench": bench},
    )
    stored = await add_written_scenario(session._scenarios, SCENARIO, FILES)
    await start(session)

    await events_until(
        session, lambda e: agent_exited("set-scenarios")(e) or agent_exited("set-bench")(e)
    )
    await eventually(lambda: len(steps.runs) == 3)
    await session.close()

    assert sorted(steps.runs) == sorted([LINT.name, BENCH.name, f"S{stored.id}"])


async def test_a_task_lands_while_the_scenarios_run_and_they_run_again_with_its_scenario() -> None:
    runner = GatedScenarios()
    session = host(runner, FakeCheckouts(), scripts=2)
    first = await add_written_scenario(session._scenarios, SCENARIO, FILES)
    second = await add_written_scenario(session._scenarios, replace(SCENARIO, needs=("2",)), FILES)
    runner.gate = asyncio.Event()
    await start(session, "First.", "Second.")

    await eventually(lambda: runner.runs.count(LINT.name) == 2 and f"S{first.id}" in runner.runs)
    await eventually(lambda: session._board.get("2").status == "completed")
    assert runner.runs == [LINT.name, f"S{first.id}", LINT.name]

    runner.gate.set()
    await eventually(lambda: len(runner.runs) == 5)
    await session.close()

    assert runner.runs[3:] == [f"S{first.id}", f"S{second.id}"]
