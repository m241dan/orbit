import sys
from dataclasses import dataclass, field, replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from orbit.agent.application.autopilot import Autopilot
from orbit.agent.domain.autopilot import EndedTurn
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.scenario_runs import Ignore, decide_run
from orbit.agent.domain.scenarios import WRITTEN_SCENARIO, StoredScenario, UnrecordedRuns
from orbit.protocol import (
    APPROVED_SCENARIO,
    HANDLED,
    PLANNER,
    AcceptTask,
    AutoEnded,
    Disposition,
    Event,
    Notice,
    RunTasks,
    TaskSpec,
)
from orbit.protocol.scenarios import STUCK_RUNS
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
    woken: list[str] = field(default_factory=list)

    def autopilot(self) -> Autopilot:
        async def handle(command: AcceptTask | RunTasks, command_id: str) -> Disposition:
            if isinstance(command, AcceptTask):
                self.board.accept(command.task_id)
            return HANDLED

        async def post(event: Event) -> None:
            self.announced.append(event)

        parts = replace(
            autopilot_parts(self.board, handle, FakeLane(), post),
            carry_on=self.woken.append,
            announce=self.announced.append,
            scenarios=lambda: self.scenarios,
            fix_cap=lambda: 3,
            running=lambda: self.running,
        )
        return Autopilot(parts)


async def test_a_goal_scenario_whose_step_is_killed_doesnt_hold_the_goal_open_forever() -> None:
    held = Held()
    autopilot = held.autopilot()
    task_id = held.board.add_draft(TaskSpec(prompt="Task\n\nDo it."), PLANNER)
    await autopilot.turn_ended(EndedTurn(PLANNER, "completed", (task_id,)))
    held.board.finish(task_id, "completed", NOW, "")
    autopilot.note_idle()
    await autopilot.turn_ended(EndedTurn(PLANNER, "completed", (), done="Built."))
    scenario = replace(
        SCENARIO,
        approval=APPROVED_SCENARIO,
        status="waiting",
        writing=WRITTEN_SCENARIO,
        needs=(task_id,),
    )
    stored = StoredScenario(1, scenario)
    held.scenarios = [stored]
    held.running = frozenset({1})
    autopilot.note_scenarios()
    assert decide_run(stored, "killed", confirming=False) == Ignore()
    held.running = frozenset()
    killed = UnrecordedRuns(count=STUCK_RUNS, since=NOW, reason="killed")
    held.scenarios = [StoredScenario(1, replace(scenario, unrecorded=killed))]
    autopilot.note_scenarios()
    autopilot.note_idle()
    ended = [event for event in held.announced if isinstance(event, AutoEnded)]
    assert ended != [], (
        f"S1's last {STUCK_RUNS} runs were killed and nothing pursues it, yet the goal stays"
        " open with no AutoEnded"
    )
    notices = [event.message for event in held.announced if isinstance(event, Notice)]
    assert any("S1" in message for message in notices), notices
