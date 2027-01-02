from dataclasses import dataclass, replace

from orbit.agent.application.autopilot import Autopilot
from orbit.agent.domain.autopilot import AutoState, Goal
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.scenarios import StoredScenario, UnrecordedRuns
from orbit.agent.domain.verification import KILL_RETRIES, StepFailed, StepKilled
from orbit.protocol import (
    APPROVED_SCENARIO,
    HANDLED,
    AcceptTask,
    AutoEnded,
    Disposition,
    Event,
    Notice,
    RunTasks,
)
from orbit.protocol.scenarios import STUCK_RUNS
from tests.agent_fakes import FakeStore, list_events_of
from tests.autopilot_fakes import autopilot_parts
from tests.scenario_helpers import MARKER, SCENARIO, ScenarioSetRun
from tests.task_clocks import NOW
from tests.waiting import eventually


@dataclass
class FakeLane:
    running: bool = False
    paused: None = None


class HeldRun:
    """The ``scenarios`` set run through :class:`ScenarioRuns` for a goal marked done, whose
    autopilot reads the run's scenarios and those it runs, and hears each scenario changed;
    :attr:`announced` holds what it announced."""

    def __init__(self) -> None:
        self.run = ScenarioSetRun(FakeStore())
        self.announced: list[Event] = []
        self.autopilot = Autopilot(
            replace(
                autopilot_parts(TaskBoard(), self.handle, FakeLane(), self.post),
                announce=self.announced.append,
                scenarios=lambda: self.run.scenarios.stored,
                running=lambda: self.run.runs.running,
            )
        )
        self.autopilot.restore(AutoState(Goal(finished=1, summary="Built.", delivered=("1",))))
        judging = self.run.judging

        def hear_changed(stored: StoredScenario) -> None:
            judging.hear_changed(stored)
            self.autopilot.note_scenarios()

        self.run.scenarios.changed = hear_changed

    async def handle(self, command: AcceptTask | RunTasks, command_id: str) -> Disposition:
        return HANDLED

    async def post(self, event: Event) -> None:
        self.announced.append(event)

    async def add(self) -> int:
        return await self.run.add(replace(SCENARIO, approval=APPROVED_SCENARIO, needs=("1",)))

    async def run_once(self, count: int = 1) -> None:
        assert self.run.runs.fire("scenarios") is True
        await eventually(lambda: len(self.run.results) >= count)
        self.autopilot.note_scenarios()

    def notices(self) -> list[str]:
        return [event.message for event in list_events_of(Notice, self.announced)]

    def unrecorded(self, scenario_id: int) -> UnrecordedRuns | None:
        stored = self.run.scenarios.find(scenario_id)
        assert stored is not None
        return stored.scenario.unrecorded


async def test_a_held_goals_scenario_whose_runs_are_killed_stops_auto_after_stuck_runs() -> None:
    held = HeldRun()
    scenario_id = await held.add()
    held.run.outcomes = {f"S{scenario_id}": StepKilled(MARKER)}

    await held.run_once(STUCK_RUNS)

    assert held.unrecorded(scenario_id) == UnrecordedRuns(STUCK_RUNS, NOW, "killed")
    assert list_events_of(AutoEnded, held.announced) == [
        AutoEnded(outcome="scenarios_stuck", phases=1, summary="")
    ]
    assert held.notices()[-1] == (
        f"Auto stopped: approved scenarios can't pass: S{scenario_id} (A late login is refused)"
        " gave no result in its last 3 runs. Send a message to carry on."
    )


async def test_a_held_goals_scenario_whose_runs_cant_be_prepared_stops_auto_after_stuck_runs() -> (
    None
):
    held = HeldRun()
    scenario_id = await held.add()
    held.run.no_room_for = {f"S{scenario_id}"}

    await held.run_once(STUCK_RUNS)

    assert held.unrecorded(scenario_id) == UnrecordedRuns(STUCK_RUNS, NOW, "unprepared")
    assert list_events_of(AutoEnded, held.announced) == [
        AutoEnded(outcome="scenarios_stuck", phases=1, summary="")
    ]


async def test_a_killed_run_fires_once_more_and_the_goal_ends_once_that_run_passes() -> None:
    held = HeldRun()
    scenario_id = await held.add()
    held.run.series = {f"S{scenario_id}": [StepKilled(MARKER)] * (KILL_RETRIES + 1)}

    await held.run_once(2)

    assert [result.verdicts for result in held.run.results] == [
        ((f"S{scenario_id}", "killed"),),
        ((f"S{scenario_id}", "passed"),),
    ]
    assert held.run.status(scenario_id) == "passing"
    assert held.unrecorded(scenario_id) is None
    assert list_events_of(AutoEnded, held.announced) == [
        AutoEnded(outcome="done", phases=1, summary="Built.")
    ]


async def test_a_confirmed_failure_heard_from_a_run_doesnt_stop_auto() -> None:
    held = HeldRun()
    scenario_id = await held.add()
    held.run.outcomes = {f"S{scenario_id}": StepFailed("assert 1 == 2", 1)}

    await held.run_once(2)

    assert held.run.status(scenario_id) == "failing"
    assert held.unrecorded(scenario_id) is None
    assert list_events_of(AutoEnded, held.announced) == []
