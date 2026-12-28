from collections.abc import Sequence
from dataclasses import dataclass, replace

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


def autopilot(board: TaskBoard, phases: list[tuple[list[str], int]]) -> Autopilot:
    async def handle(command: AcceptTask | RunTasks, command_id: str) -> Disposition:
        if isinstance(command, AcceptTask):
            board.accept(command.task_id)
        return HANDLED

    async def phase_queued(task_ids: Sequence[str]) -> None:
        phases.append((list(task_ids), made.phase))

    parts = autopilot_parts(board, handle, FakeLane(), ignore_awaited)
    made = Autopilot(replace(parts, phase_queued=phase_queued))
    return made


def draft(board: TaskBoard, title: str) -> str:
    return board.add_draft(TaskSpec(prompt=f"{title}\n\nDo it."), PLANNER)


async def end_turn(made: Autopilot, *proposed: str) -> None:
    await made.turn_ended(EndedTurn(PLANNER, "completed", proposed))


async def test_a_second_accept_in_the_same_phase_tells_no_phase() -> None:
    board, phases = TaskBoard(), list[tuple[list[str], int]]()
    made = autopilot(board, phases)
    await end_turn(made, draft(board, "Add it"), draft(board, "Document it"))
    await end_turn(made, draft(board, "Steered"))
    assert phases == [(["1", "2"], 1)]
    assert made.state.goal.armed == ("1", "2", "3")


async def test_drafts_accepted_after_auto_is_stopped_tell_no_phase() -> None:
    board, phases = TaskBoard(), list[tuple[list[str], int]]()
    made = autopilot(board, phases)
    proposed = (draft(board, "Add it"), draft(board, "Document it"))
    await made.stop()
    await end_turn(made, *proposed)
    assert phases == []
    assert {state.status for state in board.tasks} == {"pending"}
