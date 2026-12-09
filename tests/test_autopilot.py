"""The auto depth carried out: a completed planner turn's drafts are accepted and run, through
the work commands, and one a usage limit or an outage cut off carries on once it's waited, with
fakes for the work commands, the work lane, the planner and the clock."""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta

from orbit.agent.application.autopilot import AUTO_COMMAND_ID, Autopilot
from orbit.agent.application.limit_pause import LimitPause
from orbit.agent.domain.autopilot import (
    CARRY_ON_CANCELLED_NOTE,
    CARRY_ON_DROPPED_NOTE,
    CARRYING_ON_NOTE,
    EndedTurn,
    carry_on_note,
    word_waiting,
)
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.refusals import Refused
from orbit.agent.domain.runtimes import CLAUDE, Failure
from orbit.agent.domain.usage_limits import Outages, Paused, RuntimeStop, outage_delay
from orbit.protocol import (
    AUTO_DONE,
    HANDLED,
    NOT_CONFIGURED,
    PAUSED_FOR_USAGE_LIMIT,
    PLANNER,
    QUEUED_UNTIL_OWNED,
    STORAGE_FAILED,
    AcceptTask,
    AutoEnded,
    Disposition,
    Event,
    Notice,
    PlannerDepth,
    RunTasks,
    TaskSpec,
    TurnEndReason,
)
from tests.autopilot_fakes import autopilot_parts
from tests.task_clocks import NOW

PROPOSED = ("4", "5")
"""The drafts the turn proposed; draft 3 is from an earlier turn."""

HALTED_MESSAGE = "The session is halted."

DISABLED_MESSAGE = "The coder role is disabled."

START = datetime(2026, 10, 21, 17, 0, tzinfo=UTC)
"""When the fake clock starts."""

RESET = datetime(2026, 10, 21, 18, 0, tzinfo=UTC)
"""When the usage limit resets."""

LIMITED = RuntimeStop(CLAUDE, Failure("usage_limit", resets_at=RESET), "Claude")
"""Claude's usage limit, which resets at :data:`RESET`."""

DOWN = RuntimeStop(CLAUDE, Failure("api_unavailable"), "Claude")
"""Claude's API not answering."""

OVERLOADED = "API Error: 529 overloaded_error"


class Clock:
    """A clock standing at :data:`START` until moved, whose sleeps, noted in :attr:`sleeps`,
    last until it's moved past their end."""

    def __init__(self) -> None:
        self.now = START
        self.sleeps: list[timedelta] = []
        self._moved = asyncio.Event()

    async def sleep(self, duration: timedelta) -> None:
        self.sleeps.append(duration)
        end = self.now + duration
        while self.now < end:
            await self._moved.wait()

    async def move_to(self, at: datetime) -> None:
        """Move the clock to ``at``, and let the sleeps it ends finish and what follows run."""
        self.now = at
        moved, self._moved = self._moved, asyncio.Event()
        moved.set()
        await settled()

    @property
    def pause(self) -> LimitPause:
        return LimitPause(now=lambda: self.now, sleep=self.sleep)


async def settled() -> None:
    """Yield to the loop a while, so background work gets as far as it can."""
    for _ in range(10):
        await asyncio.sleep(0)


@dataclass
class FakeLane:
    """The work lane: whether its run is ``running``, and why it's ``paused``, if it is."""

    running: bool = False
    paused: Paused | None = None


@dataclass
class FakeCommands:
    """The work commands on ``board``: accepting a draft accepts it on the board, and running
    the tasks is noted in ``runs`` and answered with ``disposition``, unless ``refusal`` refuses
    it; accepting a draft among ``refused`` is refused as it says, and accepting one among
    ``meanwhile`` has the user do what it says as the accept is awaited."""

    board: TaskBoard
    disposition: Disposition = HANDLED
    refusal: Refused | None = None
    refused: dict[str, Refused] = field(default_factory=dict)
    meanwhile: dict[str, Callable[[], None]] = field(default_factory=dict)
    runs: int = 0
    ids: list[str] = field(default_factory=list)  # The id each command was handled under.

    async def handle(self, command: AcceptTask | RunTasks, command_id: str) -> Disposition:
        self.ids.append(command_id)
        if isinstance(command, AcceptTask):
            return self._accept(command.task_id)
        if self.refusal is not None:
            raise self.refusal
        self.runs += 1
        return self.disposition

    def _accept(self, task_id: str) -> Disposition:
        if task_id in self.refused:
            raise self.refused[task_id]
        self.board.accept(task_id)
        self.meanwhile.get(task_id, lambda: None)()
        return HANDLED


@dataclass
class FakeSeat:
    """The planner's seat: the notes it was asked to carry on with, in ``carried_on``, each
    waiting in ``line`` while its lane is ``busy``, and those dropped from the line, in
    ``dropped``; a turn that didn't wait in the line has already ended."""

    busy: bool = False
    carried_on: list[str] = field(default_factory=list)
    line: list[str] = field(default_factory=list)
    dropped: list[str] = field(default_factory=list)

    def carry_on(self, note: str) -> None:
        self.carried_on.append(note)
        if self.busy:
            self.line.append(note)

    def drop_carry_ons(self) -> bool:
        line, self.line = self.line, []
        self.dropped.extend(line)
        return bool(line)

    def carrying_on(self) -> bool:
        return bool(self.line)

    def drop_waiting(self) -> None:
        self.line = []


@dataclass
class Piloted:
    """An autopilot, the fakes it works with, and the events it posted."""

    autopilot: Autopilot
    board: TaskBoard
    commands: FakeCommands
    lane: FakeLane
    posted: list[Event]
    depth: list[PlannerDepth]
    halted: list[bool]
    clock: Clock
    carried_on: list[str]  # The notes the planner was asked to carry on with.
    outages: Outages  # The backoff the planner shares with the runs.
    seat: FakeSeat

    def statuses(self) -> dict[str, str]:
        """Each task's status, by id."""
        return {state.id: state.status for state in self.board.tasks}

    def notices(self) -> list[str]:
        """The notices posted, in order."""
        return [event.message for event in self.posted if isinstance(event, Notice)]

    async def end(self, reason: TurnEndReason = "completed", role: str = PLANNER) -> None:
        """End a turn of ``role``'s on Claude for ``reason`` that proposed :data:`PROPOSED`."""
        await self.autopilot.turn_ended(EndedTurn(role, reason, PROPOSED, runtime=CLAUDE))

    async def cut_off(
        self, stop: RuntimeStop = LIMITED, proposed: tuple[str, ...] = PROPOSED, role: str = PLANNER
    ) -> None:
        """End a turn of ``role``'s that proposed ``proposed`` in error, cut off by ``stop``, and
        let any wait it starts get as far as its sleep."""
        turn = EndedTurn(role, "error", proposed, stop, OVERLOADED)
        await self.autopilot.turn_ended(turn)
        await settled()


def piloted(depth: PlannerDepth = "auto", lane: FakeLane | None = None) -> Piloted:
    """An autopilot with the planner at ``depth`` and the work lane as ``lane`` says, on a board
    with five of the planner's drafts."""
    board = TaskBoard()
    for number in range(1, 6):
        board.add_draft(TaskSpec(prompt=f"Do {number}."), PLANNER)
    commands = FakeCommands(board)
    work = lane or FakeLane()
    posted: list[Event] = []
    depths, halted = [depth], [False]
    clock, seat, outages = Clock(), FakeSeat(), Outages()

    async def post(event: Event) -> None:
        posted.append(event)

    def check() -> None:
        if halted[-1]:
            raise Refused(STORAGE_FAILED, HALTED_MESSAGE)

    parts = replace(
        autopilot_parts(board, commands.handle, work, post),
        depth=lambda: depths[-1],
        check=check,
        carry_on=seat.carry_on,
        drop_carry_ons=seat.drop_carry_ons,
        carrying_on=seat.carrying_on,
        pause=clock.pause,
        outages=outages,
    )
    pilot = Autopilot(parts)
    carried_on = seat.carried_on
    return Piloted(
        pilot, board, commands, work, posted, depths, halted, clock, carried_on, outages, seat
    )


async def test_a_completed_auto_turn_accepts_its_drafts_and_starts_the_run() -> None:
    pilot = piloted()
    await pilot.end()
    assert pilot.statuses() == {"1": "draft", "2": "draft", "3": "draft"} | {
        "4": "pending",
        "5": "pending",
    }
    assert pilot.commands.runs == 1
    assert set(pilot.commands.ids) == {AUTO_COMMAND_ID}
    assert pilot.notices() == ["Accepted 2 tasks and started the run."]


async def test_drafts_accepted_while_a_run_is_going_join_it() -> None:
    pilot = piloted(lane=FakeLane(running=True))
    await pilot.end()
    assert [pilot.statuses()[task_id] for task_id in PROPOSED] == ["pending", "pending"]
    assert pilot.commands.runs == 0
    assert pilot.notices() == ["Accepted 2 tasks; they join the run going."]


async def test_drafts_accepted_while_the_lane_is_paused_wait_for_the_pause_to_end() -> None:
    paused = Paused(datetime(2026, 11, 28, tzinfo=UTC), PAUSED_FOR_USAGE_LIMIT, "claude")
    pilot = piloted(lane=FakeLane(paused=paused))
    await pilot.end()
    assert [pilot.statuses()[task_id] for task_id in PROPOSED] == ["pending", "pending"]
    assert pilot.commands.runs == 0
    assert pilot.notices() == ["Accepted 2 tasks; they run when the pause ends."]


async def test_a_turn_that_didnt_complete_accepts_nothing_and_says_why() -> None:
    for reason in ("error", "cancelled", "max_steps"):
        pilot = piloted()
        await pilot.end(reason)
        assert set(pilot.statuses().values()) == {"draft"}
        assert pilot.commands.runs == 0
        expected = f"The planner's turn ended ({reason}), so its 2 drafts weren't accepted."
        assert pilot.notices() == [expected]


async def test_at_another_depth_nothing_is_accepted() -> None:
    pilot = piloted("behaviour")
    await pilot.end()
    assert set(pilot.statuses().values()) == {"draft"}
    assert (pilot.commands.runs, pilot.posted) == (0, [])


async def test_another_roles_turn_accepts_nothing() -> None:
    pilot = piloted()
    await pilot.end(role="architect")
    assert set(pilot.statuses().values()) == {"draft"}
    assert pilot.posted == []


async def test_drafts_gone_by_the_end_of_the_turn_are_skipped() -> None:
    pilot = piloted()
    pilot.board.accept("4")
    await pilot.end()
    assert pilot.commands.ids == [AUTO_COMMAND_ID, AUTO_COMMAND_ID]  # Accepting 5, then the run.
    assert pilot.notices() == ["Accepted 1 task and started the run."]


async def test_a_completed_turn_whose_drafts_all_went_starts_nothing_and_says_nothing() -> None:
    pilot = piloted()
    pilot.board.remove("4")
    pilot.board.remove("5")
    await pilot.end()
    assert (pilot.commands.runs, pilot.posted) == (0, [])


async def test_a_halted_session_says_its_refusal_and_leaves_the_drafts() -> None:
    pilot = piloted()
    pilot.halted.append(True)
    await pilot.end()
    assert set(pilot.statuses().values()) == {"draft"}
    assert pilot.commands.runs == 0
    assert pilot.notices() == [HALTED_MESSAGE]


async def test_a_refused_run_is_said_with_the_drafts_accepted_before_it() -> None:
    pilot = piloted()
    pilot.commands.refusal = Refused(NOT_CONFIGURED, DISABLED_MESSAGE)
    await pilot.end()
    assert [pilot.statuses()[task_id] for task_id in PROPOSED] == ["pending", "pending"]
    expected = f"Accepted 2 tasks, but the run didn't start: {DISABLED_MESSAGE}"
    assert pilot.notices() == [expected]


async def test_a_draft_removed_while_another_is_accepted_is_skipped() -> None:
    pilot = piloted()
    pilot.commands.meanwhile["4"] = lambda: pilot.board.remove("5")
    await pilot.end()
    assert "5" not in pilot.statuses()
    assert pilot.statuses()["4"] == "pending"
    assert pilot.commands.runs == 1
    assert pilot.notices() == ["Accepted 1 task and started the run."]


async def test_an_accept_refused_partway_says_the_drafts_accepted_and_starts_the_run() -> None:
    pilot = piloted()
    pilot.commands.refused["5"] = Refused(NOT_CONFIGURED, DISABLED_MESSAGE)
    await pilot.end()
    assert [pilot.statuses()[task_id] for task_id in PROPOSED] == ["pending", "draft"]
    assert pilot.commands.runs == 1
    expected = (
        f"Accepted 1 task and started the run. The others weren't accepted: {DISABLED_MESSAGE}"
    )
    assert pilot.notices() == [expected]


async def test_an_accept_refused_partway_joins_the_run_going() -> None:
    pilot = piloted(lane=FakeLane(running=True))
    pilot.commands.refused["5"] = Refused(NOT_CONFIGURED, DISABLED_MESSAGE)
    await pilot.end()
    assert pilot.commands.runs == 0
    expected = (
        f"Accepted 1 task; it joins the run going. The others weren't accepted: {DISABLED_MESSAGE}"
    )
    assert pilot.notices() == [expected]


async def test_the_first_accept_refused_says_only_its_refusal_and_starts_nothing() -> None:
    pilot = piloted()
    pilot.commands.refused["4"] = Refused(NOT_CONFIGURED, DISABLED_MESSAGE)
    await pilot.end()
    assert set(pilot.statuses().values()) == {"draft"}
    assert pilot.commands.runs == 0
    assert pilot.notices() == [DISABLED_MESSAGE]


async def test_a_read_only_orbit_queues_the_run_as_run_tasks_does() -> None:
    pilot = piloted()
    pilot.commands.disposition = QUEUED_UNTIL_OWNED
    await pilot.end()
    assert pilot.commands.runs == 1
    assert pilot.notices() == ["Accepted 2 tasks; they run once this orbit owns the repository."]


async def test_a_depth_changed_away_from_auto_before_the_turn_ends_accepts_nothing() -> None:
    pilot = piloted()
    pilot.depth.append("behaviour")
    await pilot.end()
    assert set(pilot.statuses().values()) == {"draft"}


LIMIT_NOTE = carry_on_note(LIMITED)
"""What the planner hears as it carries on after the usage limit."""


async def test_a_turn_cut_off_by_the_usage_limit_carries_on_at_the_reset() -> None:
    pilot = piloted()
    await pilot.cut_off()
    assert set(pilot.statuses().values()) == {"draft"}
    assert pilot.notices() == [
        "The planner hit Claude's usage limit; it carries on by itself at Wed 21 Oct 18:00 UTC."
    ]
    await pilot.clock.move_to(RESET - timedelta(seconds=1))
    assert pilot.carried_on == []
    await pilot.clock.move_to(RESET)
    assert pilot.carried_on == [
        "Your last turn was cut off by the usage limit; carry on from where you stopped."
    ]
    assert pilot.notices()[-1] == CARRYING_ON_NOTE


async def test_the_turn_carrying_on_accepts_its_drafts_with_the_cut_off_turns() -> None:
    pilot = piloted()
    pilot.board.add_draft(TaskSpec(prompt="Do 6."), PLANNER)
    await pilot.cut_off()
    await pilot.clock.move_to(RESET)
    await pilot.autopilot.turn_ended(EndedTurn(PLANNER, "completed", ("6",)))
    assert [pilot.statuses()[task_id] for task_id in ("4", "5", "6")] == ["pending"] * 3
    assert pilot.commands.runs == 1
    assert pilot.notices()[-1] == "Accepted 3 tasks and started the run."


async def test_an_outage_waits_on_the_runs_backoff_growing_as_it_cuts_off_again() -> None:
    pilot = piloted()
    await pilot.cut_off(DOWN)
    assert pilot.clock.sleeps == [timedelta(minutes=2)]
    assert pilot.notices() == [
        "Claude's API isn't answering; the planner carries on by itself at Wed 21 Oct 17:02 UTC."
    ]
    await pilot.clock.move_to(START + timedelta(minutes=2))
    await pilot.cut_off(DOWN, proposed=())
    assert pilot.clock.sleeps[-1] == timedelta(minutes=5)
    await pilot.clock.move_to(START + timedelta(minutes=7))
    note = "Your last turn was cut off by an API outage; carry on from where you stopped."
    assert pilot.carried_on == [note, note]


async def test_a_completed_carry_on_turn_starts_the_next_outage_low_on_the_backoff() -> None:
    pilot = piloted()
    await pilot.cut_off(DOWN)
    assert pilot.clock.sleeps == [outage_delay(0)]
    await pilot.clock.move_to(START + outage_delay(0))
    await pilot.end()
    await pilot.cut_off(DOWN, proposed=())
    assert pilot.clock.sleeps[-1] == outage_delay(0)


async def test_a_run_outage_after_a_completed_planner_turn_starts_low_on_the_backoff() -> None:
    pilot = piloted()
    await pilot.cut_off(DOWN)
    await pilot.clock.move_to(START + outage_delay(0))
    await pilot.end()
    outage = pilot.outages.stopped(DOWN, OVERLOADED)
    assert outage is not None
    assert outage.level == 0


async def test_a_planner_turn_failing_without_a_stop_leaves_the_backoff() -> None:
    pilot = piloted()
    await pilot.cut_off(DOWN)
    await pilot.clock.move_to(START + outage_delay(0))
    await pilot.end("error")
    await pilot.cut_off(DOWN, proposed=())
    assert pilot.clock.sleeps[-1] == outage_delay(1)


async def test_another_roles_completed_turn_leaves_the_backoff() -> None:
    pilot = piloted()
    await pilot.cut_off(DOWN)
    await pilot.end(role="architect")
    outage = pilot.outages.of(CLAUDE)
    assert outage is not None
    assert outage.level == 0


async def test_a_planner_turn_completing_while_it_waits_ends_the_wait() -> None:
    pilot = piloted()
    pilot.board.add_draft(TaskSpec(prompt="Do 6."), PLANNER)
    await pilot.cut_off(DOWN)
    await pilot.autopilot.turn_ended(EndedTurn(PLANNER, "completed", ("6",)))
    await pilot.clock.move_to(START + outage_delay(0))
    assert pilot.carried_on == []
    assert CARRYING_ON_NOTE not in pilot.notices()
    assert [pilot.statuses()[task_id] for task_id in ("4", "5", "6")] == ["pending"] * 3
    assert pilot.notices()[-1] == "Accepted 3 tasks and started the run."


async def test_a_planner_turn_failing_while_it_waits_ends_the_wait() -> None:
    pilot = piloted()
    await pilot.cut_off(DOWN)
    await pilot.autopilot.turn_ended(EndedTurn(PLANNER, "error", (), error="Boom."))
    await pilot.clock.move_to(START + outage_delay(0))
    assert pilot.carried_on == []
    assert CARRYING_ON_NOTE not in pilot.notices()
    assert set(pilot.statuses().values()) == {"draft"}


async def queue_carry_on(pilot: Piloted) -> None:
    """Cut the planner off with an outage, its drafts 4 and 5, then, as its replies turn runs,
    move the clock past the resume time, so the carry-on turn waits in its line."""
    pilot.board.add_draft(TaskSpec(prompt="Do 6."), PLANNER)
    await pilot.cut_off(DOWN)
    pilot.seat.busy = True
    await pilot.clock.move_to(START + outage_delay(0))
    assert pilot.seat.line == [carry_on_note(DOWN)]


async def test_a_planner_turn_completing_drops_the_carry_on_turn_waiting_in_line() -> None:
    pilot = piloted()
    await queue_carry_on(pilot)
    await pilot.autopilot.turn_ended(EndedTurn(PLANNER, "completed", ("6",)))
    assert pilot.seat.line == []
    assert pilot.seat.dropped == [carry_on_note(DOWN)]
    assert [pilot.statuses()[task_id] for task_id in ("4", "5", "6")] == ["pending"] * 3
    assert pilot.commands.runs == 1
    assert pilot.notices()[-3:] == [
        CARRYING_ON_NOTE,
        CARRY_ON_DROPPED_NOTE,
        "Accepted 3 tasks and started the run.",
    ]


async def test_a_planner_turn_failing_drops_the_carry_on_turn_waiting_in_line() -> None:
    pilot = piloted()
    await queue_carry_on(pilot)
    await pilot.autopilot.turn_ended(EndedTurn(PLANNER, "error", (), error="Boom."))
    assert pilot.seat.dropped == [carry_on_note(DOWN)]
    assert CARRY_ON_DROPPED_NOTE in pilot.notices()
    assert pilot.commands.runs == 0


async def test_a_planner_turn_cut_off_again_keeps_the_carry_on_waiting_and_waits_again() -> None:
    pilot = piloted()
    await queue_carry_on(pilot)
    await pilot.cut_off(DOWN, proposed=())
    assert pilot.seat.line == [carry_on_note(DOWN)]
    assert pilot.seat.dropped == []
    assert pilot.clock.sleeps[-1] == outage_delay(1)
    assert CARRY_ON_DROPPED_NOTE not in pilot.notices()


async def test_a_planner_turn_ending_with_no_carry_on_waiting_says_nothing_of_one() -> None:
    pilot = piloted()
    await pilot.cut_off(DOWN)
    await pilot.clock.move_to(START + outage_delay(0))
    await pilot.end()
    assert pilot.seat.dropped == []
    assert CARRY_ON_DROPPED_NOTE not in pilot.notices()


async def test_another_roles_turn_ending_leaves_the_carry_on_waiting_in_line() -> None:
    pilot = piloted()
    await queue_carry_on(pilot)
    await pilot.end(role="architect")
    assert pilot.seat.line == [carry_on_note(DOWN)]


async def test_a_turn_cut_off_again_while_it_waits_carries_on_once_at_its_own_time() -> None:
    pilot = piloted()
    await pilot.cut_off()
    await pilot.cut_off(DOWN, proposed=())
    await pilot.clock.move_to(START + outage_delay(0))
    await pilot.clock.move_to(RESET)
    assert pilot.carried_on == [carry_on_note(DOWN)]
    assert pilot.notices().count(CARRYING_ON_NOTE) == 1


async def test_a_usage_limit_without_a_reset_waits_as_runs_do() -> None:
    pilot = piloted()
    await pilot.cut_off(RuntimeStop(CLAUDE, Failure("usage_limit"), "Claude"))
    assert pilot.clock.sleeps == [LimitPause().waits.retry]


async def test_a_message_to_the_planner_cancels_the_wait_and_its_turn_accepts_the_drafts() -> None:
    pilot = piloted()
    await pilot.cut_off()
    pilot.autopilot.hear_message(PLANNER)
    await pilot.clock.move_to(RESET)
    assert pilot.carried_on == []
    await pilot.autopilot.turn_ended(EndedTurn(PLANNER, "completed", ()))
    assert pilot.notices()[-1] == "Accepted 2 tasks and started the run."


async def test_a_message_to_another_role_leaves_the_wait() -> None:
    pilot = piloted()
    await pilot.cut_off()
    pilot.autopilot.hear_message("architect")
    await pilot.clock.move_to(RESET)
    assert pilot.carried_on == [LIMIT_NOTE]


async def test_stopping_the_work_cancels_the_wait_saying_so() -> None:
    pilot = piloted()
    await pilot.cut_off()
    await pilot.autopilot.hold()
    await pilot.clock.move_to(RESET)
    assert pilot.carried_on == []
    assert pilot.notices()[-1] == CARRY_ON_CANCELLED_NOTE


async def test_stopping_the_work_with_no_wait_says_nothing() -> None:
    pilot = piloted()
    await pilot.autopilot.hold()
    assert pilot.posted == []


async def test_cancelling_the_planners_turn_while_it_waits_accepts_nothing() -> None:
    pilot = piloted()
    await pilot.cut_off()
    await pilot.autopilot.note_cancelled((PLANNER,))
    await pilot.clock.move_to(RESET)
    assert pilot.carried_on == []
    expected = "The planner's turn ended (cancelled), so its 2 drafts weren't accepted."
    assert pilot.notices()[-1] == expected
    await pilot.autopilot.turn_ended(EndedTurn(PLANNER, "completed", ()))
    assert set(pilot.statuses().values()) == {"draft"}


async def test_cancelling_another_roles_turn_leaves_the_wait() -> None:
    pilot = piloted()
    await pilot.cut_off()
    await pilot.autopilot.note_cancelled(("architect",))
    await pilot.clock.move_to(RESET)
    assert pilot.carried_on == [LIMIT_NOTE]


async def test_leaving_the_session_drops_the_wait_and_the_drafts() -> None:
    pilot = piloted()
    await pilot.cut_off()
    pilot.autopilot.drop()
    await pilot.clock.move_to(RESET)
    assert pilot.carried_on == []
    await pilot.autopilot.turn_ended(EndedTurn(PLANNER, "completed", ()))
    assert set(pilot.statuses().values()) == {"draft"}


async def test_a_depth_changed_away_from_auto_drops_the_wait() -> None:
    pilot = piloted()
    await pilot.cut_off()
    pilot.depth.append("behaviour")
    pilot.autopilot.depth_changed()
    await pilot.clock.move_to(RESET)
    assert pilot.carried_on == []


async def test_a_depth_left_at_auto_keeps_the_wait() -> None:
    pilot = piloted()
    await pilot.cut_off()
    pilot.autopilot.depth_changed()
    await pilot.clock.move_to(RESET)
    assert pilot.carried_on == [LIMIT_NOTE]


async def test_at_another_depth_a_cut_off_turn_doesnt_carry_on() -> None:
    pilot = piloted("behaviour")
    await pilot.cut_off()
    await pilot.clock.move_to(RESET)
    assert (pilot.carried_on, pilot.posted) == ([], [])


async def test_another_roles_turn_ending_leaves_the_planners_wait_and_drafts() -> None:
    pilot = piloted()
    await pilot.cut_off()
    await pilot.end(role="architect")
    await pilot.cut_off(role="architect")
    await pilot.clock.move_to(RESET)
    assert pilot.carried_on == [LIMIT_NOTE]
    await pilot.autopilot.turn_ended(EndedTurn(PLANNER, "completed", ()))
    assert pilot.notices()[-1] == "Accepted 2 tasks and started the run."


async def test_closing_drops_the_wait_and_starts_none_after() -> None:
    pilot = piloted()
    await pilot.cut_off()
    await pilot.autopilot.close()
    await pilot.cut_off()
    await pilot.clock.move_to(RESET)
    assert pilot.carried_on == []
    await pilot.autopilot.hold()
    assert pilot.notices()[-1] == word_waiting(LIMITED, RESET)


async def halt_with_carry_on_queued(pilot: Piloted) -> None:
    """Have a completed planner turn accept task 1, then cut the planner off with drafts 4 and 5
    and, as another turn holds its lane, move the clock past the reset, so the carry-on turn
    waits in its line."""
    await pilot.autopilot.turn_ended(EndedTurn(PLANNER, "completed", ("1",)))
    await pilot.cut_off()
    pilot.seat.busy = True
    await pilot.clock.move_to(RESET)
    assert pilot.seat.line == [LIMIT_NOTE]


async def test_a_carry_on_dropped_from_the_line_by_a_halt_lets_idle_wake_the_planner() -> None:
    pilot = piloted()
    await halt_with_carry_on_queued(pilot)
    pilot.seat.drop_waiting()
    pilot.board.finish("1", "completed", NOW, "")
    pilot.autopilot.note_idle()
    assert pilot.carried_on[-1].startswith("Phase 1 has finished. Landed: Do 1.")


async def test_a_carry_on_waiting_in_the_line_holds_idle() -> None:
    pilot = piloted()
    await halt_with_carry_on_queued(pilot)
    pilot.board.finish("1", "completed", NOW, "")
    pilot.autopilot.note_idle()
    assert pilot.carried_on == [LIMIT_NOTE]


async def test_once_the_wait_ends_stopping_or_cancelling_says_nothing_and_keeps_the_drafts() -> (
    None
):
    pilot = piloted()
    await pilot.cut_off()
    await pilot.clock.move_to(RESET)
    assert pilot.carried_on == [LIMIT_NOTE]
    notices = pilot.notices()
    await pilot.autopilot.hold()
    await pilot.autopilot.note_cancelled((PLANNER,))
    assert pilot.notices() == notices
    await pilot.autopilot.turn_ended(EndedTurn(PLANNER, "completed", ()))
    assert pilot.notices()[-1] == "Accepted 2 tasks and started the run."


async def test_an_autopilot_without_a_seat_ends_its_wait_dropping_nothing() -> None:
    board = TaskBoard()
    posted: list[Event] = []

    async def post(event: Event) -> None:
        posted.append(event)

    parts = autopilot_parts(board, FakeCommands(board).handle, FakeLane(), post)
    await Autopilot(parts).turn_ended(EndedTurn(PLANNER, "error", (), error="Boom."))
    assert posted == []


async def test_an_autopilot_without_a_seat_counts_no_carry_on_turn_as_pending() -> None:
    board = TaskBoard()
    announced: list[Event] = []

    async def post(event: Event) -> None:
        pass

    parts = replace(
        autopilot_parts(board, FakeCommands(board).handle, FakeLane(), post),
        announce=announced.append,
    )
    autopilot = Autopilot(parts)
    await autopilot.turn_ended(EndedTurn(PLANNER, "completed", (), done="Built."))
    autopilot.note_idle()
    assert AutoEnded(outcome=AUTO_DONE, phases=0, summary="Built.") in announced
