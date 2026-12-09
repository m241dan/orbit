"""The auto depth's phases carried out: the session going idle with the tasks an auto turn
accepted ended wakes the planner once, with what landed and what failed, until it marks the goal
done or auto stops a runaway run, with fakes for the work commands, the work lane and the
planner."""

from dataclasses import dataclass, field, replace
from datetime import timedelta
from typing import get_args

from orbit.agent.application.autopilot import Autopilot
from orbit.agent.application.limit_pause import LimitPause
from orbit.agent.domain.autopilot import (
    NO_CARRIED,
    AutoState,
    CarriedTurns,
    EndedTurn,
    Goal,
    StopOutcome,
    carry_on_note,
    reopen_auto,
)
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.runtimes import Failure
from orbit.agent.domain.usage_limits import RuntimeStop
from orbit.protocol import (
    AUTO_DONE,
    AUTO_NOTHING_LANDED,
    AUTO_PHASE_CAP,
    AUTO_PLANNED_NOTHING,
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
from tests.autopilot_fakes import autopilot_parts
from tests.loop_quiet import quiet_within
from tests.task_clocks import NOW

LIMITED = RuntimeStop("claude", Failure("usage_limit"), "Claude")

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
class FakeSeat:
    """The planner's seat: the notes it was woken with, in ``woken``, the turn hearing the last
    one ``pending`` until a planner turn ends."""

    woken: list[str] = field(default_factory=list)
    pending: bool = False

    def carry_on(self, note: str) -> None:
        self.woken.append(note)
        self.pending = True

    def carrying_on(self) -> bool:
        return self.pending


@dataclass
class Phases:
    """An autopilot on ``board``, the planner at the last of ``depth``, the events it ``posted``
    and ``announced``, and the notes the planner was woken with, in ``woken``, by its
    ``seat``."""

    autopilot: Autopilot
    board: TaskBoard
    depth: list[PlannerDepth]
    posted: list[Event]
    announced: list[Event]
    woken: list[str]
    seat: FakeSeat

    async def end(self, *proposed: str, done: str | None = None) -> None:
        """End a completed planner turn that proposed the drafts ``proposed``, marking the goal
        done with ``done`` if given."""
        await self.autopilot.turn_ended(EndedTurn(PLANNER, "completed", proposed, done=done))
        self.seat.pending = False

    async def cut_off(self, *proposed: str, done: str | None = None) -> None:
        """End a planner turn that proposed the drafts ``proposed``, marking the goal done with
        ``done`` if given, cut off by the usage limit, so it waits to carry on."""
        turn = EndedTurn(PLANNER, "error", proposed, stop=LIMITED, done=done)
        await self.autopilot.turn_ended(turn)
        self.seat.pending = False

    def finish(self, *task_ids: str, status: TaskStatus = "completed", reason: str = "") -> None:
        """End the tasks ``task_ids`` at ``status`` for ``reason``."""
        for task_id in task_ids:
            self.board.finish(task_id, status, NOW, reason)

    async def run_phase(self, status: TaskStatus = "completed") -> None:
        """Have a completed planner turn propose a new draft, end its task at ``status``, and
        note the session idle."""
        task_id = self.board.add_draft(TaskSpec(prompt="More\n\nDo it."), PLANNER)
        await self.end(task_id)
        self.finish(task_id, status=status)
        self.autopilot.note_idle()

    def ended(self) -> list[Event]:
        """The ``AutoEnded`` events announced."""
        return [event for event in self.announced if isinstance(event, AutoEnded)]

    def notices(self) -> list[str]:
        """The notices announced."""
        return [event.message for event in self.announced if isinstance(event, Notice)]

    def posted_ends(self) -> list[Event]:
        """The ``AutoEnded`` events posted."""
        return [event for event in self.posted if isinstance(event, AutoEnded)]


async def no_wait(duration: timedelta) -> None:
    """Waits no time at all."""


def phases(
    depth: PlannerDepth = "auto", pause: LimitPause | None = None, saves: list[None] | None = None
) -> Phases:
    """An autopilot with the planner at ``depth``, on a board with five of its drafts, titled
    ``Task <n>``, its waits timed by ``pause``, or by the real clock if none is given, noting
    each save of the session in ``saves``."""
    board = TaskBoard()
    for number in range(1, 6):
        board.add_draft(TaskSpec(prompt=f"Task {number}\n\nDo it."), PLANNER)
    depths: list[PlannerDepth] = [depth]
    posted: list[Event] = []
    announced: list[Event] = []
    seat = FakeSeat()

    async def handle(command: AcceptTask | RunTasks, command_id: str) -> Disposition:
        if isinstance(command, AcceptTask):
            board.accept(command.task_id)
        return HANDLED

    async def post(event: Event) -> None:
        posted.append(event)

    async def save() -> None:
        if saves is not None:
            saves.append(None)

    parts = replace(
        autopilot_parts(board, handle, FakeLane(), post),
        depth=lambda: depths[-1],
        carry_on=seat.carry_on,
        carrying_on=seat.carrying_on,
        pause=pause or LimitPause(),
        announce=announced.append,
        save=save,
    )
    return Phases(Autopilot(parts), board, depths, posted, announced, seat.woken, seat)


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


async def test_closing_keeps_the_goal_to_save_but_wakes_nothing() -> None:
    run = phases()
    await run.end("1", done="Built.")
    await run.autopilot.close()
    run.finish("1")
    run.autopilot.note_idle()
    assert (run.woken, run.announced) == ([], [])
    assert run.autopilot.state.goal.armed == ("1",)
    assert run.autopilot.state.goal.summary == "Built."


async def test_an_auto_turn_ending_saves_the_session() -> None:
    saves: list[None] = []
    run = phases(saves=saves)
    await run.end("1")
    assert saves == [None]


async def test_a_turn_ending_at_another_depth_doesnt_save_the_session() -> None:
    saves: list[None] = []
    run = phases("behaviour", saves=saves)
    await run.end("1")
    assert saves == []


async def test_an_idle_decision_saves_the_session_with_the_goal_changed() -> None:
    saves: list[None] = []
    run = phases(saves=saves)
    await run.end("1")
    run.finish("1")
    run.autopilot.note_idle()
    assert await quiet_within(1.0)
    assert saves == [None, None]


async def test_an_idle_check_deciding_nothing_doesnt_save_the_session() -> None:
    saves: list[None] = []
    run = phases(saves=saves)
    await run.end("1")
    run.autopilot.note_idle()
    assert await quiet_within(1.0)
    assert saves == [None]


async def test_stopping_the_work_saves_the_session() -> None:
    saves: list[None] = []
    run = phases(saves=saves)
    await run.autopilot.hold()
    assert saves == [None]


def reopened(goal: Goal, carried: CarriedTurns = NO_CARRIED) -> Phases:
    """An autopilot whose session reopened with ``goal`` and ``carried`` saved, the tasks it
    armed that are on its board accepted and pending."""
    run = phases()
    for task_id in goal.armed:
        if task_id in {state.id for state in run.board.tasks}:
            run.board.accept(task_id)
    run.autopilot.restore(reopen_auto(AutoState(goal, carried)))
    return run


async def test_a_reopened_phase_wakes_nothing_until_the_session_runs_and_its_tasks_end() -> None:
    run = reopened(Goal(1, 1, armed=("3", "4")))
    run.finish("3", "4")
    run.autopilot.note_idle()
    assert run.woken == []
    run.autopilot.note_run()
    run.autopilot.note_idle()
    assert len(run.woken) == 1
    assert run.woken[0].startswith("Phase 2 has finished. Landed: Task 3; Task 4.")


async def test_a_session_reopened_after_finish_goal_doesnt_wake_on_opening() -> None:
    run = reopened(Goal(1, 1, summary="Built."))
    run.autopilot.note_idle()
    assert (run.woken, run.announced) == ([], [])


async def test_a_reopened_armed_task_since_removed_counts_as_ended() -> None:
    run = reopened(Goal(1, 1, armed=("9",)))
    run.autopilot.note_run()
    run.autopilot.note_idle()
    assert len(run.woken) == 1 and run.woken[0].startswith("Phase 2 has finished.")


async def test_a_turns_drafts_accepted_after_reopening_release_the_held_wake_up() -> None:
    run = reopened(Goal(1, 1, armed=("3",)))
    await run.end("1")
    run.finish("1", "3")
    run.autopilot.note_idle()
    assert len(run.woken) == 1 and run.woken[0].startswith("Phase 2 has finished.")


async def test_a_reopened_sessions_carried_drafts_are_accepted_by_the_next_completed_turn() -> None:
    run = reopened(Goal(1, 1), CarriedTurns(("1",)))
    await run.end("2")
    assert run.autopilot.state.goal.armed == ("1", "2")


PHASE_CAP_NOTICE = "Auto stopped after 10 phases without a message from you; send one to carry on."


async def test_the_tenth_phase_in_a_row_stops_auto_instead_of_waking() -> None:
    run = phases()
    for _ in range(10):
        await run.run_phase()
    assert len(run.woken) == 9
    assert run.notices() == [PHASE_CAP_NOTICE]
    assert run.ended() == [AutoEnded(outcome="phase_cap", phases=10, summary="")]


async def test_a_message_resets_the_count_so_the_cap_comes_ten_phases_after_it() -> None:
    run = phases()
    for _ in range(6):
        await run.run_phase()
    run.autopilot.hear_message(PLANNER)
    for _ in range(9):
        await run.run_phase()
    assert (len(run.woken), run.ended()) == (15, [])
    await run.run_phase()
    assert run.ended() == [AutoEnded(outcome="phase_cap", phases=16, summary="")]


async def test_a_phase_whose_only_task_gave_up_stops_auto() -> None:
    run = phases()
    await run.run_phase()
    await run.run_phase(status="gave_up")
    assert len(run.woken) == 1
    assert run.notices() == ["Auto stopped: phase 2 landed nothing; send a message to carry on."]
    assert run.ended() == [AutoEnded(outcome="nothing_landed", phases=2, summary="")]


async def test_a_phase_with_one_task_landed_and_one_failed_wakes_as_usual() -> None:
    run = phases()
    await run.end("1", "2")
    run.finish("1")
    run.finish("2", status="unverified", reason="Tests failed.")
    run.autopilot.note_idle()
    expected = "Phase 1 has finished. Landed: Task 1. Failed: Task 2 (Tests failed.)."
    assert (run.woken, run.ended()) == ([f"{expected} {CHECK}"], [])


async def test_a_wake_up_turn_planning_nothing_without_finish_goal_stops_auto() -> None:
    run = phases()
    await run.run_phase()
    await run.end()
    run.autopilot.note_idle()
    stopped = "Auto stopped: the planner planned nothing more without saying the goal is done."
    assert [event.message for event in run.posted if isinstance(event, Notice)][-1] == stopped
    assert run.posted_ends() == [AutoEnded(outcome="planned_nothing", phases=1, summary="")]
    assert len(run.woken) == 1


async def test_a_turn_that_isnt_a_wake_up_planning_nothing_doesnt_stop() -> None:
    run = phases()
    await run.run_phase()
    run.autopilot.hear_message(PLANNER)
    await run.end()
    assert run.posted_ends() == []


async def test_a_wake_up_turn_marking_the_goal_done_with_no_drafts_ends_it_as_done() -> None:
    run = phases()
    await run.run_phase()
    await run.end(done="Built.")
    run.autopilot.note_idle()
    assert run.posted_ends() == []
    assert run.ended() == [AutoEnded(outcome="done", phases=1, summary="Built.")]


async def test_after_planning_nothing_a_messages_drafts_run_and_arm_the_wake_up() -> None:
    run = phases()
    await run.run_phase()
    await run.end()
    run.autopilot.hear_message(PLANNER)
    await run.run_phase()
    assert run.woken[-1] == f"Phase 2 has finished. Landed: More. {CHECK}"


async def test_after_a_phase_landing_nothing_a_messages_drafts_arm_the_wake_up() -> None:
    run = phases()
    await run.run_phase(status="gave_up")
    run.autopilot.hear_message(PLANNER)
    await run.run_phase()
    assert len(run.ended()) == 1
    assert run.woken == [f"Phase 2 has finished. Landed: More. {CHECK}"]


async def test_after_the_cap_a_message_carries_on_counting_afresh_toward_it() -> None:
    run = phases()
    for _ in range(10):
        await run.run_phase()
    run.autopilot.hear_message(PLANNER)
    for _ in range(9):
        await run.run_phase()
    assert run.woken[-1] == f"Phase 19 has finished. Landed: More. {CHECK}"
    await run.run_phase()
    assert run.ended()[-1] == AutoEnded(outcome="phase_cap", phases=20, summary="")


async def test_a_done_turn_cut_off_ends_the_goal_once_after_the_carried_on_turn() -> None:
    run = phases()
    await run.end("1")
    run.finish("1")
    run.autopilot.note_idle()
    await run.cut_off("2", done="Built.")
    run.autopilot.note_idle()
    assert (run.ended(), run.notices()) == ([], [])
    await run.end()
    run.autopilot.note_idle()
    assert run.ended() == []
    run.finish("2")
    run.autopilot.note_idle()
    run.autopilot.note_idle()
    assert run.ended() == [AutoEnded(outcome="done", phases=2, summary="Built.")]
    assert len(run.woken) == 1


async def test_a_message_keeps_a_cut_off_done_turns_summary_with_its_drafts() -> None:
    run = phases()
    await run.end("1")
    run.finish("1")
    run.autopilot.note_idle()
    await run.cut_off("2", done="Built.")
    run.autopilot.hear_message(PLANNER)
    await run.end()
    run.finish("2")
    run.autopilot.note_idle()
    assert run.ended() == [AutoEnded(outcome="done", phases=2, summary="Built.")]


async def test_stopping_the_work_keeps_a_cut_off_done_turns_summary_with_its_drafts() -> None:
    run = phases()
    await run.end("1")
    run.finish("1")
    run.autopilot.note_idle()
    await run.cut_off("2", done="Built.")
    await run.autopilot.hold()
    await run.end()
    run.finish("2")
    run.autopilot.note_idle()
    assert run.ended() == [AutoEnded(outcome="done", phases=2, summary="Built.")]


async def test_a_done_turn_that_was_cancelled_doesnt_mark_the_goal_done() -> None:
    run = phases()
    await run.end("1")
    run.finish("1")
    run.autopilot.note_idle()
    await run.autopilot.turn_ended(EndedTurn(PLANNER, "cancelled", (), done="Built."))
    run.autopilot.note_idle()
    assert run.ended() == []


async def test_a_done_turn_cut_off_then_cancelled_doesnt_mark_the_goal_done() -> None:
    run = phases()
    await run.end("1")
    run.finish("1")
    run.autopilot.note_idle()
    await run.cut_off("2", done="Built.")
    await run.autopilot.note_cancelled([PLANNER])
    run.autopilot.note_idle()
    assert run.ended() == []


async def test_a_phase_ending_while_a_carry_on_waits_wakes_after_the_carried_on_turn() -> None:
    run = phases()
    await run.end("1")
    await run.cut_off("2")
    run.finish("1")
    run.autopilot.note_idle()
    assert run.woken == []
    await run.end()
    run.autopilot.note_idle()
    assert run.woken == []
    run.finish("2")
    run.autopilot.note_idle()
    assert run.woken == [f"Phase 1 has finished. Landed: Task 1; Task 2. {CHECK}"]


async def test_the_wake_up_held_by_a_carry_on_comes_at_the_first_idle_after_its_turn() -> None:
    run = phases()
    await run.end("1")
    await run.cut_off()
    run.finish("1")
    run.autopilot.note_idle()
    assert run.woken == []
    await run.end()
    run.autopilot.note_idle()
    assert run.woken == [f"Phase 1 has finished. Landed: Task 1. {CHECK}"]


CARRIED_ON = carry_on_note(LIMITED)


async def test_a_carry_on_with_no_drafts_holds_the_wake_up_until_its_turn_ends() -> None:
    run = phases(pause=LimitPause(sleep=no_wait))
    await run.end("1")
    await run.cut_off()
    assert await quiet_within(1.0)
    assert run.woken == [CARRIED_ON]
    run.finish("1")
    run.autopilot.note_idle()
    assert (run.woken, run.ended()) == ([CARRIED_ON], [])
    await run.end()
    run.autopilot.note_idle()
    assert run.woken == [CARRIED_ON, f"Phase 1 has finished. Landed: Task 1. {CHECK}"]


async def test_a_done_turn_carried_on_after_its_wait_ends_the_goal_once_its_drafts_end() -> None:
    run = phases(pause=LimitPause(sleep=no_wait))
    await run.end("1")
    await run.cut_off("2", done="Built.")
    assert await quiet_within(1.0)
    run.finish("1")
    run.autopilot.note_idle()
    assert (run.woken, run.ended(), run.posted_ends()) == ([CARRIED_ON], [], [])
    await run.end()
    assert [state.id for state in run.board.drafts_of(PLANNER)] == ["3", "4", "5"]
    run.autopilot.note_idle()
    assert run.ended() == []
    run.finish("2")
    run.autopilot.note_idle()
    run.autopilot.note_idle()
    assert run.ended() == [AutoEnded(outcome="done", phases=1, summary="Built.")]
    assert (run.woken, run.posted_ends()) == ([CARRIED_ON], [])


def test_the_auto_outcomes_name_the_wire_strings() -> None:
    names = (AUTO_DONE, AUTO_PHASE_CAP, AUTO_NOTHING_LANDED, AUTO_PLANNED_NOTHING)

    assert names == ("done", "phase_cap", "nothing_landed", "planned_nothing")


def test_every_stop_outcome_is_a_known_auto_outcome() -> None:
    known = {AUTO_PHASE_CAP, AUTO_NOTHING_LANDED, AUTO_PLANNED_NOTHING}

    assert set(get_args(StopOutcome)) == known
