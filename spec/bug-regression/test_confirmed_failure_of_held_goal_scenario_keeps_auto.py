import sys
from dataclasses import dataclass, field, replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from orbit.agent.application.autopilot import Autopilot
from orbit.agent.domain.autopilot import EndedTurn
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.proofs import ALREADY_FIXED
from orbit.agent.domain.scenarios import WRITTEN_SCENARIO, StoredScenario
from orbit.protocol import (
    APPROVED_SCENARIO,
    HANDLED,
    PLANNER,
    AcceptTask,
    AutoEnded,
    Disposition,
    Event,
    RunTasks,
    TaskSpec,
)
from tests.autopilot_fakes import autopilot_parts
from tests.scenario_helpers import SCENARIO
from tests.task_clocks import NOW


@dataclass
class FakeLane:
    running: bool = False
    paused: None = None


@dataclass
class Held:
    board: TaskBoard = field(default_factory=TaskBoard)
    scenarios: list[StoredScenario] = field(default_factory=list)
    running: frozenset[int] = frozenset()
    announced: list[Event] = field(default_factory=list)

    def autopilot(self) -> Autopilot:
        async def handle(command: AcceptTask | RunTasks, command_id: str) -> Disposition:
            if isinstance(command, AcceptTask):
                self.board.accept(command.task_id)
            return HANDLED

        async def post(event: Event) -> None:
            self.announced.append(event)

        parts = replace(
            autopilot_parts(self.board, handle, FakeLane(), post),
            carry_on=lambda _: None,
            announce=self.announced.append,
            scenarios=lambda: self.scenarios,
            fix_cap=lambda: 3,
            running=lambda: self.running,
        )
        return Autopilot(parts)


async def test_a_held_goal_scenarios_confirmed_failure_doesnt_stop_auto_before_its_arbiter() -> (
    None
):
    held = Held()
    autopilot = held.autopilot()
    task_id = held.board.add_draft(TaskSpec(prompt="Task\n\nDo it."), PLANNER)
    await autopilot.turn_ended(EndedTurn(PLANNER, "completed", (task_id,)))
    held.board.finish(task_id, "completed", NOW, ALREADY_FIXED)
    autopilot.note_idle()
    await autopilot.turn_ended(EndedTurn(PLANNER, "completed", (), done="Built."))
    scenario = replace(
        SCENARIO,
        approval=APPROVED_SCENARIO,
        status="waiting",
        writing=WRITTEN_SCENARIO,
        needs=(task_id,),
    )
    held.scenarios = [StoredScenario(1, scenario)]
    held.running = frozenset({1})
    autopilot.note_scenarios()
    held.scenarios = [StoredScenario(1, replace(scenario, status="failing", fix_attempts=0))]
    held.running = frozenset()
    autopilot.note_scenarios()
    ended = [event for event in held.announced if isinstance(event, AutoEnded)]
    assert ended == [], (
        "S1's failure was just confirmed, with no fix tried and its arbiter about to be"
        f" queued, yet auto ended: {ended}"
    )
