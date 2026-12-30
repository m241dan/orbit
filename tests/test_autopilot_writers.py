from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace

from orbit.agent.application.autopilot import Autopilot
from orbit.agent.domain.autopilot import EndedTurn
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.refusals import Refused
from orbit.execution import ignore_awaited, ignore_change
from orbit.protocol import (
    HANDLED,
    INVALID,
    PLANNER,
    AcceptTask,
    Disposition,
    PlannerDepth,
    RunTasks,
    TaskSpec,
)
from tests.autopilot_fakes import autopilot_parts
from tests.task_clocks import NOW


@dataclass
class FakeLane:
    running: bool = False
    paused: None = None


@dataclass
class Queued:
    """Each phase told to the autopilot's ``phase_queued``: its task ids, the goal's armed tasks
    and the phase number as it was told; and in ``told``, in order, each accept, each opening
    phase told to ``phase_opening`` and each phase queued."""

    phases: list[tuple[list[str], tuple[str, ...], int]] = field(default_factory=list)
    told: list[str] = field(default_factory=list)


def autopilot(
    board: TaskBoard,
    queued: Queued,
    check: Callable[[], None] = ignore_change,
    depth: PlannerDepth = "auto",
) -> Autopilot:
    async def handle(command: AcceptTask | RunTasks, command_id: str) -> Disposition:
        if isinstance(command, AcceptTask):
            board.accept(command.task_id)
            queued.told.append(f"accept {command.task_id}")
        return HANDLED

    async def phase_queued(task_ids: Sequence[str]) -> None:
        queued.phases.append((list(task_ids), made.state.goal.armed, made.phase))
        queued.told.append(f"queued {' '.join(task_ids)}")

    def phase_opening(task_ids: Sequence[str]) -> None:
        queued.told.append(f"opening {' '.join(task_ids)}".rstrip())

    parts = replace(
        autopilot_parts(board, handle, FakeLane(), ignore_awaited),
        check=check,
        depth=lambda: depth,
        phase_queued=phase_queued,
        phase_opening=phase_opening,
    )
    made = Autopilot(parts)
    return made


def drafts(board: TaskBoard, count: int) -> list[str]:
    return [
        board.add_draft(TaskSpec(prompt=f"Task {number}\n\nDo it."), PLANNER)
        for number in range(1, count + 1)
    ]


async def end_turn(made: Autopilot, *proposed: str) -> None:
    await made.turn_ended(EndedTurn(PLANNER, "completed", proposed))


async def test_accepting_a_phase_tells_its_task_ids_once_the_goal_is_armed_with_them() -> None:
    board, queued = TaskBoard(), Queued()
    made = autopilot(board, queued)
    await end_turn(made, *drafts(board, 2))
    assert queued.phases == [(["1", "2"], ("1", "2"), 1)]


async def test_the_next_phase_is_told_with_its_own_tasks_and_number() -> None:
    board, queued = TaskBoard(), Queued()
    made = autopilot(board, queued)
    await end_turn(made, *drafts(board, 2))
    for task_id in ("1", "2"):
        board.finish(task_id, "completed", NOW, "")
    made.note_idle()
    third = board.add_draft(TaskSpec(prompt="More\n\nDo it."), PLANNER)
    await end_turn(made, third)
    assert queued.phases[1] == (["3"], ("3",), 2)


async def test_drafts_removed_before_they_are_accepted_tell_no_phase() -> None:
    board, queued = TaskBoard(), Queued()
    proposed = drafts(board, 2)

    def remove_drafts() -> None:
        for task_id in proposed:
            board.remove(task_id)

    await end_turn(autopilot(board, queued, remove_drafts), *proposed)
    assert queued.phases == []


async def test_a_turn_off_the_auto_depth_tells_no_phase() -> None:
    board, queued = TaskBoard(), Queued()
    made = autopilot(board, queued, depth="technical")
    await end_turn(made, *drafts(board, 2))
    assert queued.phases == []
    assert {state.status for state in board.tasks} == {"draft"}


async def test_an_accept_opening_a_phase_holds_its_drafts_until_the_phase_is_queued() -> None:
    board, queued = TaskBoard(), Queued()
    made = autopilot(board, queued)
    await end_turn(made, *drafts(board, 2))
    assert queued.told == ["opening 1 2", "accept 1", "accept 2", "queued 1 2", "opening"]


async def test_an_accept_joining_an_open_phase_holds_nothing() -> None:
    board, queued = TaskBoard(), Queued()
    made = autopilot(board, queued)
    await end_turn(made, *drafts(board, 1))
    later = board.add_draft(TaskSpec(prompt="More\n\nDo it."), PLANNER)
    queued.told.clear()
    await end_turn(made, later)
    assert queued.told == ["accept 2", "opening"]


async def test_an_opening_accept_refused_lets_its_drafts_go() -> None:
    board, queued = TaskBoard(), Queued()

    def refuse() -> None:
        raise Refused(INVALID, "halted")

    await end_turn(autopilot(board, queued, refuse), *drafts(board, 1))
    assert queued.told == ["opening 1", "opening"]
