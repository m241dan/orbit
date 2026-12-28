import sys
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from orbit.agent.application.autopilot import Autopilot
from orbit.agent.domain.autopilot import EndedTurn
from orbit.agent.domain.board import TaskBoard
from orbit.execution import ignore_awaited
from orbit.protocol import HANDLED, PLANNER, AcceptTask, Disposition, RunTasks, TaskSpec
from tests.autopilot_fakes import autopilot_parts


@dataclass
class FakeLane:
    running: bool = False
    paused: None = None


async def test_a_writer_queued_after_auto_is_held_names_no_stale_phase() -> None:
    board = TaskBoard()
    phases: list[int] = []

    async def handle(command: AcceptTask | RunTasks, command_id: str) -> Disposition:
        if isinstance(command, AcceptTask):
            board.accept(command.task_id)
        return HANDLED

    async def phase_queued(task_ids: Sequence[str]) -> None:
        phases.append(made.phase)

    parts = autopilot_parts(board, handle, FakeLane(), ignore_awaited)
    made = Autopilot(replace(parts, depth=lambda: "auto", phase_queued=phase_queued))
    proposed = [
        board.add_draft(TaskSpec(prompt=f"Task {number}\n\nDo it."), PLANNER) for number in (1, 2)
    ]
    await made.stop()
    await made.turn_ended(EndedTurn(PLANNER, "completed", tuple(proposed)))
    assert all(phase >= 1 for phase in phases), f"writer queued for phase {phases}"
