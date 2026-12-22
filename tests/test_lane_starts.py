"""A lane cancelled as it starts a task still ends the task, which can then be run or removed."""

import asyncio
from collections.abc import Awaitable, Callable

import pytest

from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.lanes import SessionGate
from orbit.agent.application.review_lane import ReviewLane
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.verifier import Verifier
from orbit.agent.application.work_lane import RunEnd, WorkLane
from orbit.agent.application.work_turns import WorkTurns
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.endings import CANCELLED, STOPPED_BY_YOU
from orbit.agent.domain.reviews import ReviewLimits, ReviewPlanner
from orbit.protocol import (
    REVIEWER,
    TaskSpec,
    TaskStarted,
    VerificationChanged,
)
from tests.agent_fakes import (
    FakeTree,
    Steps,
    beside_for,
    desk_for,
    review_hooks_for,
    verified,
    verifier_of,
    work_parts_for,
)
from tests.lane_fakes import Gate, Hearing, running


def gated(read_only: bool = False, halted: Callable[[], bool] = lambda: False) -> SessionGate:
    """A session's gate, ``read_only`` or not, halted as ``halted`` says."""
    return SessionGate(halted, lambda: read_only)


def ended_and_free(tasks: Tasks, task_id: str, reason: str) -> None:
    """Assert task ``task_id`` was cancelled for ``reason``, and can run again and be removed."""
    state = tasks.board.get(task_id)
    assert (state.status, state.reason, state.reason_detail) == ("cancelled", reason, "")
    assert tasks.board.next_runnable() == task_id
    tasks.board.remove(task_id)


async def cancel_work(
    gate: Gate, stopped: bool = False, review: Hearing | None = None
) -> tuple[Tasks, str]:
    """Run a work lane publishing through ``gate``, beside ``review`` if any, and cancel its run
    once ``gate`` holds, or, if ``stopped``, stop it as the user does and let ``gate`` go;
    returns its tasks and the task it ran."""
    tasks = review.tasks if review is not None else Tasks(TaskBoard(), gate)
    task_id = tasks.board.add(TaskSpec(prompt="a"))
    desk, verifier = desk_for(gate, tree=FakeTree()), verifier_of(verified(Steps()), tasks, gate)
    lane = WorkLane(desk, tasks, verifier, beside_for(desk, tasks, review=review))
    run = asyncio.create_task(lane.run())
    await gate.reached.wait()
    if stopped:
        assert lane.stopped_by_user()
        gate.released.set()
        assert await run == "cancelled"  # The user's stop ends the run, not its task.
    else:
        run.cancel()
        await asyncio.gather(run, return_exceptions=True)
        assert run.cancelled()
    return tasks, task_id


async def test_a_work_lane_cancelled_while_starting_a_task_cancels_it() -> None:
    tasks, task_id = await cancel_work(Gate(running))
    ended_and_free(tasks, task_id, CANCELLED)


async def test_a_work_lane_the_user_stops_while_starting_a_task_says_so() -> None:
    tasks, task_id = await cancel_work(Gate(running), stopped=True)
    ended_and_free(tasks, task_id, STOPPED_BY_YOU)


async def test_a_work_lane_cancelled_while_resetting_verification_cancels_the_task() -> None:
    gate = Gate(lambda event: isinstance(event, VerificationChanged))
    tasks, task_id = await cancel_work(gate)
    assert running(gate.events[0])
    ended_and_free(tasks, task_id, CANCELLED)


async def test_a_review_lane_cancelled_while_starting_a_review_cancels_it() -> None:
    gate = Gate(running)
    tasks = Tasks(TaskBoard(), gate)
    task_id = tasks.board.add(TaskSpec(prompt="Review it.", role=REVIEWER))
    desk = desk_for(gate, tree=FakeTree())
    lane = ReviewLane(desk, tasks, ReviewPlanner(ReviewLimits()), review_hooks_for(desk, tasks))
    lane.kick()
    await gate.reached.wait()
    await lane.close()
    ended_and_free(tasks, task_id, CANCELLED)


def review_lane_for(gate: Gate, built: SessionGate) -> ReviewLane:
    """A review lane behind the session's gate ``built`` with a review waiting, publishing
    through ``gate``."""
    tasks = Tasks(TaskBoard(), gate)
    tasks.board.add(TaskSpec(prompt="Review it.", role=REVIEWER))
    desk = desk_for(gate, tree=FakeTree())
    hooks = review_hooks_for(desk, tasks, gate=built)
    return ReviewLane(desk, tasks, ReviewPlanner(ReviewLimits()), hooks)


@pytest.mark.parametrize("built", [gated(read_only=True), gated(halted=lambda: True)])
async def test_a_review_lane_built_read_only_or_halted_starts_no_review(
    built: SessionGate,
) -> None:
    lane = review_lane_for(Gate(running), built)
    lane.kick()
    assert not lane.running


async def test_a_halted_review_lane_starts_its_review_once_the_halt_lifts() -> None:
    halted = [True]
    gate = Gate(running)
    lane = review_lane_for(gate, gated(halted=lambda: halted[0]))
    lane.kick()
    halted[0] = False
    lane.kick()
    await gate.reached.wait()
    assert lane.running
    await lane.close()


async def test_a_work_lane_cancelled_again_as_it_cancels_a_task_just_cancels_it() -> None:
    gate = Gate(running)
    tasks = Tasks(TaskBoard(), gate)
    task_id = tasks.board.add(TaskSpec(prompt="a"))
    desk, verifier = desk_for(gate, tree=FakeTree()), verifier_of(verified(Steps()), tasks, gate)
    lane = WorkLane(desk, tasks, verifier, beside_for(desk, tasks))
    run = asyncio.create_task(lane.run())
    await gate.reached.wait()
    gate.reached.clear()  # Hold again as the verification is marked cancelled.
    gate.holds = lambda event: isinstance(event, VerificationChanged)
    run.cancel()
    await gate.reached.wait()
    run.cancel()
    await asyncio.gather(run, return_exceptions=True)
    ended_and_free(tasks, task_id, CANCELLED)


def hearing(gate: Gate) -> Hearing:
    """A review lane hearing of the tasks on a new board publishing through ``gate``."""
    return Hearing(desk_for(gate, tree=FakeTree()), Tasks(TaskBoard(), gate))


async def test_a_work_lane_closed_while_running_a_task_tells_the_review_lane_nothing() -> None:
    gate = Gate(lambda event: isinstance(event, TaskStarted))
    review = hearing(gate)
    tasks, task_id = await cancel_work(gate, review=review)
    ended_and_free(tasks, task_id, CANCELLED)
    assert review.heard == []


async def test_a_task_the_user_stops_is_still_reported_to_the_review_lane() -> None:
    gate = Gate(lambda event: isinstance(event, TaskStarted))
    review = hearing(gate)
    tasks, task_id = await cancel_work(gate, stopped=True, review=review)
    ended_and_free(tasks, task_id, STOPPED_BY_YOU)
    assert review.heard == [("ended", task_id, "cancelled")]


async def test_a_work_lane_the_user_stops_as_it_closes_still_just_closes() -> None:
    gate = Gate(lambda event: isinstance(event, TaskStarted))
    review = hearing(gate)
    task_id = review.tasks.board.add(TaskSpec(prompt="a"))
    verifier = verifier_of(verified(Steps()), review.tasks, gate)
    desk = desk_for(gate, tree=FakeTree())
    lane = WorkLane(desk, review.tasks, verifier, beside_for(desk, review.tasks, review=review))
    run = asyncio.create_task(lane.run())
    await gate.reached.wait()
    gate.reached.clear()  # Hold again as the verification is marked cancelled.
    gate.holds = lambda event: isinstance(event, VerificationChanged)
    run.cancel()
    await gate.reached.wait()
    lane.stopped_by_user()
    gate.released.set()
    await asyncio.gather(run, return_exceptions=True)
    assert run.cancelled()
    ended_and_free(review.tasks, task_id, CANCELLED)
    assert review.heard == []


class Watched(WorkLane):
    """A work lane that keeps the turn each of its runs runs as."""

    def __init__(self, desk: AgentDesk, tasks: Tasks, verifier: Verifier, review: Hearing) -> None:
        super().__init__(desk, tasks, verifier, beside_for(desk, tasks, review=review))
        self.turns: list[asyncio.Task[object]] = []

    async def run(self, held: Callable[[str], bool] = lambda _: False) -> RunEnd:
        turn = asyncio.current_task()
        assert turn is not None
        self.turns.append(turn)
        return await super().run(held)


async def stop_turns_mid_run(stop: Callable[[WorkTurns], Awaitable[None]]) -> None:
    """Start a work lane's turn beside a review lane, ``stop`` the turns once its task has
    started, and assert the turn ended cancelled, its task too, telling the review lane
    nothing."""
    gate = Gate(lambda event: isinstance(event, TaskStarted))
    review = hearing(gate)
    tasks = review.tasks
    task_id = tasks.board.add(TaskSpec(prompt="a"))
    desk, verifier = desk_for(gate, tree=FakeTree()), verifier_of(verified(Steps()), tasks, gate)
    work = Watched(desk, tasks, verifier, review)
    turns = WorkTurns(work_parts_for(work, tasks, desk, lanes=review))
    await turns.run_tasks()
    await gate.reached.wait()
    await stop(turns)
    [turn] = work.turns
    assert turn.cancelled()
    ended_and_free(tasks, task_id, CANCELLED)
    assert review.heard == []


async def test_closing_the_turns_mid_run_ends_the_turn_cancelled_telling_review_nothing() -> None:
    await stop_turns_mid_run(WorkTurns.close)


async def test_a_halt_mid_run_ends_the_turn_cancelled_telling_review_nothing() -> None:
    await stop_turns_mid_run(WorkTurns.stop_turn)
