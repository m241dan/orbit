"""The auto depth's phases carried out: the session going idle with the tasks an auto turn
accepted ended wakes the planner once, with what landed and what failed, until it marks the goal
done, with fakes for the work commands, the work lane and the planner."""

from dataclasses import dataclass

from orbit.agent.application.autopilot import Autopilot, AutopilotParts
from orbit.agent.domain.autopilot import EndedTurn
from orbit.agent.domain.board import TaskBoard
from orbit.protocol import (
    HANDLED,
    PLANNER,
    AcceptTask,
    AutoEnded,
    Disposition,
    Event,
    Notice,
    PlannerDepth,
    RunTasks,
    TaskSpec,
    TaskStatus,
)

CHECK = (
    "Check the goal against its definition of done: plan the next phase, or call finish_goal if"
    " it's done."
)


@dataclass
class FakeLane:
    """The work lane, never running nor paused."""

    running: bool = False
    paused: None = None


@dataclass
class Phases:
    """An autopilot on ``board``, the planner at the last of ``depth``, the events it ``posted``
    and ``announced``, and the notes the planner was woken with, in ``woken``."""

    autopilot: Autopilot
    board: TaskBoard
    depth: list[PlannerDepth]
    posted: list[Event]
    announced: list[Event]
    woken: list[str]

    async def end(self, *proposed: str, done: str | None = None) -> None:
        """End a completed planner turn that proposed the drafts ``proposed``, marking the goal
        done with ``done`` if given."""
        await self.autopilot.turn_ended(EndedTurn(PLANNER, "completed", proposed, done=done))

    def finish(self, *task_ids: str, status: TaskStatus = "completed", reason: str = "") -> None:
        """End the tasks ``task_ids`` at ``status`` for ``reason``."""
        for task_id in task_ids:
            self.board.finish(task_id, status, reason)

    def ended(self) -> list[Event]:
        """The ``AutoEnded`` events announced."""
        return [event for event in self.announced if isinstance(event, AutoEnded)]

    def notices(self) -> list[str]:
        """The notices announced."""
        return [event.message for event in self.announced if isinstance(event, Notice)]


def phases(depth: PlannerDepth = "auto") -> Phases:
    """An autopilot with the planner at ``depth``, on a board with five of its drafts, titled
    ``Task <n>``."""
    board = TaskBoard()
    for number in range(1, 6):
        board.add_draft(TaskSpec(prompt=f"Task {number}\n\nDo it."), PLANNER)
    depths: list[PlannerDepth] = [depth]
    posted: list[Event] = []
    announced: list[Event] = []
    woken: list[str] = []

    async def handle(command: AcceptTask | RunTasks, command_id: str) -> Disposition:
        if isinstance(command, AcceptTask):
            board.accept(command.task_id)
        return HANDLED

    async def post(event: Event) -> None:
        posted.append(event)

    parts = AutopilotParts(
        board,
        handle,
        FakeLane(),
        lambda: depths[-1],
        lambda: None,
        post,
        woken.append,
        announce=announced.append,
    )
    return Phases(Autopilot(parts), board, depths, posted, announced, woken)


async def test_the_phases_tasks_ended_wake_the_planner_once_with_what_landed() -> None:
    run = phases()
    await run.end("1", "2")
    run.finish("1", "2")
    run.autopilot.note_idle()
    run.autopilot.note_idle()
    assert run.woken == [f"Phase 1 has finished. Landed: Task 1; Task 2. {CHECK}"]


async def test_a_task_that_gave_up_is_listed_as_failed_with_its_reason() -> None:
    run = phases()
    await run.end("1", "2")
    run.finish("1")
    run.finish("2", status="gave_up", reason="It contradicts itself.")
    run.autopilot.note_idle()
    expected = "Phase 1 has finished. Landed: Task 1. Failed: Task 2 (It contradicts itself.)."
    assert run.woken == [f"{expected} {CHECK}"]


async def test_no_wake_up_comes_while_a_task_still_waits() -> None:
    run = phases()
    await run.end("1", "2")
    run.finish("1")
    run.autopilot.note_idle()
    assert run.woken == []


async def test_stopping_the_work_disarms_the_wake_up() -> None:
    run = phases()
    await run.end("1", "2")
    await run.autopilot.hold()
    run.finish("1", "2", status="cancelled")
    run.autopilot.note_idle()
    assert run.woken == []


async def test_the_next_auto_turn_accepting_drafts_after_a_stop_arms_the_wake_up_again() -> None:
    run = phases()
    await run.end("1")
    await run.autopilot.hold()
    run.finish("1", status="cancelled")
    await run.end("2")
    run.finish("2")
    run.autopilot.note_idle()
    assert run.woken == [f"Phase 1 has finished. Landed: Task 2. {CHECK}"]


async def test_a_steering_messages_drafts_join_the_phase_and_one_wake_up_covers_all() -> None:
    run = phases()
    await run.end("1", "2")
    run.autopilot.hear_message(PLANNER)
    await run.end("3")
    run.finish("1", "2")
    run.autopilot.note_idle()
    assert run.woken == []
    run.finish("3")
    run.autopilot.note_idle()
    assert run.woken == [f"Phase 1 has finished. Landed: Task 1; Task 2; Task 3. {CHECK}"]


async def test_the_wake_up_turns_drafts_make_the_next_phase() -> None:
    run = phases()
    await run.end("1")
    run.finish("1")
    run.autopilot.note_idle()
    await run.end("2")
    run.finish("2")
    run.autopilot.note_idle()
    assert run.woken[-1] == f"Phase 2 has finished. Landed: Task 2. {CHECK}"


async def test_a_turn_with_no_drafts_arms_nothing() -> None:
    run = phases()
    await run.end()
    run.autopilot.note_idle()
    assert (run.woken, run.announced) == ([], [])


async def test_marking_the_goal_done_ends_it_once_idle_instead_of_waking() -> None:
    run = phases()
    await run.end("1")
    run.finish("1")
    run.autopilot.note_idle()
    await run.end("2", done="The flag works.")
    run.autopilot.note_idle()
    assert run.ended() == []
    run.finish("2")
    run.autopilot.note_idle()
    run.autopilot.note_idle()
    assert len(run.woken) == 1
    assert run.notices() == ["Auto: the goal is done after 2 phases. The flag works."]
    assert run.ended() == [AutoEnded(outcome="done", phases=2, summary="The flag works.")]


async def test_a_goal_marked_done_with_no_drafts_ends_after_the_phases_finished() -> None:
    run = phases()
    await run.end("1")
    run.finish("1")
    run.autopilot.note_idle()
    await run.end(done="Built.")
    run.autopilot.note_idle()
    assert run.ended() == [AutoEnded(outcome="done", phases=1, summary="Built.")]


async def test_a_message_after_the_goal_was_marked_done_starts_a_new_goal() -> None:
    run = phases()
    await run.end("1")
    run.finish("1")
    run.autopilot.note_idle()
    await run.end(done="Built.")
    run.autopilot.hear_message(PLANNER)
    await run.end("2")
    run.finish("2")
    run.autopilot.note_idle()
    assert run.ended() == []
    assert run.woken[-1] == f"Phase 1 has finished. Landed: Task 2. {CHECK}"


async def test_a_message_before_the_goal_is_done_keeps_counting_its_phases() -> None:
    run = phases()
    await run.end("1")
    run.finish("1")
    run.autopilot.note_idle()
    run.autopilot.hear_message(PLANNER)
    await run.end("2")
    run.finish("2")
    run.autopilot.note_idle()
    assert run.woken[-1] == f"Phase 2 has finished. Landed: Task 2. {CHECK}"


async def test_a_depth_changed_away_from_auto_disarms_the_wake_up() -> None:
    run = phases()
    await run.end("1")
    run.depth.append("behaviour")
    run.autopilot.depth_changed()
    run.depth.append("auto")
    run.finish("1")
    run.autopilot.note_idle()
    assert run.woken == []


async def test_at_another_depth_the_session_going_idle_does_nothing() -> None:
    run = phases()
    await run.end("1", done="Built.")
    run.finish("1")
    run.depth.append("behaviour")
    run.autopilot.note_idle()
    assert (run.woken, run.announced) == ([], [])


async def test_a_turn_calling_finish_goal_at_another_depth_marks_nothing() -> None:
    run = phases("behaviour")
    await run.end(done="Built.")
    run.depth.append("auto")
    run.autopilot.note_idle()
    assert run.announced == []


async def test_leaving_the_session_forgets_the_goal() -> None:
    run = phases()
    await run.end("1")
    run.autopilot.drop()
    run.finish("1")
    run.autopilot.note_idle()
    assert run.woken == []


async def test_closing_forgets_the_goal() -> None:
    run = phases()
    await run.end("1", done="Built.")
    await run.autopilot.close()
    run.finish("1")
    run.autopilot.note_idle()
    assert (run.woken, run.announced) == ([], [])
