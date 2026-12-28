import sys
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from orbit.agent.application.autopilot import Autopilot
from orbit.agent.application.scenario_writing import ScenarioWriting
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.autopilot import EndedTurn
from orbit.agent.domain.board import TaskBoard
from orbit.execution import ignore_awaited, ignore_change
from orbit.protocol import (
    HANDLED,
    PLANNER,
    SCENARIO_WRITER,
    AcceptTask,
    Disposition,
    RunTasks,
    TaskSpec,
)
from tests.agent_fakes import ROLES
from tests.autopilot_fakes import autopilot_parts


@dataclass
class FakeLane:
    running: bool = True
    paused: None = None


def autopilot(board: TaskBoard) -> Autopilot:
    writing = ScenarioWriting(Tasks(board, ignore_awaited), lambda: ROLES, ignore_change, tuple)

    async def handle(command: AcceptTask | RunTasks, command_id: str) -> Disposition:
        if isinstance(command, AcceptTask):
            board.accept(command.task_id)
        return HANDLED

    async def phase_queued(task_ids: Sequence[str]) -> None:
        await writing.queue_phase(task_ids, made.phase)

    parts = autopilot_parts(board, handle, FakeLane(), ignore_awaited)
    made = Autopilot(replace(parts, depth=lambda: "auto", phase_queued=phase_queued))
    return made


def draft(board: TaskBoard, title: str) -> str:
    prompt = f"{title}\n\nWhere: docs/plans/00113-feature-x.md"
    return board.add_draft(TaskSpec(prompt=prompt), PLANNER)


async def test_a_second_accept_in_the_same_phase_leaves_one_writer_task() -> None:
    board = TaskBoard()
    made = autopilot(board)
    first = (draft(board, "Add the flag"), draft(board, "Document it"))
    await made.turn_ended(EndedTurn(PLANNER, "completed", first))
    phase_after_first = made.phase
    steered = draft(board, "Cover the edge case")
    await made.turn_ended(EndedTurn(PLANNER, "completed", (steered,)))
    writers = [state for state in board.tasks if state.task.role == SCENARIO_WRITER]
    assert made.phase == phase_after_first
    assert len(writers) == 1, [state.task.prompt.splitlines()[0] for state in writers]
