import asyncio
from dataclasses import dataclass, replace

from orbit.agent.application.autopilot import Autopilot
from orbit.agent.domain.autopilot import AutoState, Goal
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.scenarios import StoredScenario
from orbit.agent.domain.verification import StepFailed, StepKilled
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
from tests.agent_fakes import FakeStore
from tests.autopilot_fakes import autopilot_parts
from tests.scenario_helpers import MARKER, SCENARIO, ScenarioSetRun
from tests.waiting import eventually


@dataclass
class FakeLane:
    running: bool = False
    paused: None = None


class HeldRun:
    """The ``scenarios`` set run through :class:`ScenarioRuns` for a goal marked done, whose
    autopilot reads the run's scenarios, those it runs and those whose run came out unfinished,
    and hears each scenario changed; :attr:`announced` holds what it announced."""

    def __init__(self) -> None:
        self.run = ScenarioSetRun(FakeStore())
        self.announced: list[Event] = []
        self.autopilot = Autopilot(
            replace(
                autopilot_parts(TaskBoard(), self.handle, FakeLane(), self.post),
                announce=self.announced.append,
                scenarios=lambda: self.run.scenarios.stored,
                running=lambda: self.run.runs.running,
                unfinished=lambda: self.run.runs.unfinished,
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

    def ended(self) -> list[AutoEnded]:
        return [event for event in self.announced if isinstance(event, AutoEnded)]

    def notices(self) -> list[str]:
        return [event.message for event in self.announced if isinstance(event, Notice)]


async def test_a_held_goals_scenario_whose_run_is_killed_stops_auto_naming_it() -> None:
    held = HeldRun()
    scenario_id = await held.add()
    held.run.outcomes = {f"S{scenario_id}": StepKilled(MARKER)}

    await held.run_once()

    assert held.run.runs.unfinished == {scenario_id: "killed"}
    assert held.ended() == [AutoEnded(outcome="scenarios_stuck", phases=1, summary="")]
    assert held.notices()[-1] == (
        f"Auto stopped: approved scenarios can't pass: S{scenario_id} (A late login is refused)"
        " had its run killed, with no run going or due. Send a message to carry on."
    )


async def test_a_held_goals_scenario_whose_run_cant_be_prepared_stops_auto_naming_it() -> None:
    held = HeldRun()
    scenario_id = await held.add()
    held.run.no_room_for = {f"S{scenario_id}"}

    await held.run_once()

    assert held.run.runs.unfinished == {scenario_id: "unprepared"}
    assert held.ended() == [AutoEnded(outcome="scenarios_stuck", phases=1, summary="")]
    assert "couldn't have its run prepared" in held.notices()[-1]


async def test_firing_a_killed_scenario_again_holds_the_goal_open_until_that_run_passes() -> None:
    held = HeldRun()
    scenario_id = await held.add()
    held.run.outcomes = {f"S{scenario_id}": StepKilled(MARKER)}
    assert held.run.runs.fire("scenarios") is True
    await eventually(lambda: held.run.runs.unfinished == {scenario_id: "killed"})
    ran = len(held.run.ran)
    held.run.outcomes = {}
    held.run.gate = asyncio.Event()

    assert held.run.runs.fire("scenarios") is True
    await eventually(lambda: len(held.run.ran) == ran + 1)
    held.autopilot.note_scenarios()

    assert held.run.runs.unfinished == {}
    assert held.ended() == []
    held.run.gate.set()
    await eventually(lambda: len(held.run.results) == 2)
    held.autopilot.note_scenarios()
    assert held.ended() == [AutoEnded(outcome="done", phases=1, summary="Built.")]


async def test_a_confirmed_failure_heard_from_a_run_doesnt_stop_auto() -> None:
    held = HeldRun()
    scenario_id = await held.add()
    held.run.outcomes = {f"S{scenario_id}": StepFailed("assert 1 == 2", 1)}

    await held.run_once(2)

    assert held.run.status(scenario_id) == "failing"
    assert held.run.runs.unfinished == {}
    assert held.ended() == []
