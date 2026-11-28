"""The auto depth carried out: a completed planner turn's drafts are accepted and run, through
the work commands, with fakes for them and the work lane."""

from dataclasses import dataclass, field
from datetime import UTC, datetime

from orbit.agent.application.autopilot import AUTO_COMMAND_ID, Autopilot, AutopilotParts
from orbit.agent.domain.autopilot import EndedTurn
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.refusals import Refused
from orbit.agent.domain.usage_limits import Paused
from orbit.protocol import (
    HANDLED,
    NOT_CONFIGURED,
    PAUSED_FOR_USAGE_LIMIT,
    PLANNER,
    QUEUED_UNTIL_OWNED,
    STORAGE_FAILED,
    AcceptTask,
    Disposition,
    Event,
    Notice,
    PlannerDepth,
    RunTasks,
    TaskSpec,
    TurnEndReason,
)

PROPOSED = ("4", "5")
"""The drafts the turn proposed; draft 3 is from an earlier turn."""

HALTED_MESSAGE = "The session is halted."


@dataclass
class FakeLane:
    """The work lane: whether its run is ``running``, and why it's ``paused``, if it is."""

    running: bool = False
    paused: Paused | None = None


@dataclass
class FakeCommands:
    """The work commands on ``board``: accepting a draft accepts it on the board, and running
    the tasks is noted in ``runs`` and answered with ``disposition``, unless ``refusal`` refuses
    it."""

    board: TaskBoard
    disposition: Disposition = HANDLED
    refusal: Refused | None = None
    runs: int = 0
    ids: list[str] = field(default_factory=list)  # The id each command was handled under.

    async def handle(self, command: AcceptTask | RunTasks, command_id: str) -> Disposition:
        self.ids.append(command_id)
        if isinstance(command, AcceptTask):
            self.board.accept(command.task_id)
            return HANDLED
        if self.refusal is not None:
            raise self.refusal
        self.runs += 1
        return self.disposition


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

    def statuses(self) -> dict[str, str]:
        """Each task's status, by id."""
        return {state.id: state.status for state in self.board.tasks}

    def notices(self) -> list[str]:
        """The notices posted, in order."""
        return [event.message for event in self.posted if isinstance(event, Notice)]

    async def end(self, reason: TurnEndReason = "completed", role: str = PLANNER) -> None:
        """End a turn of ``role``'s for ``reason`` that proposed :data:`PROPOSED`."""
        await self.autopilot.turn_ended(EndedTurn(role, reason, PROPOSED))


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

    async def post(event: Event) -> None:
        posted.append(event)

    def check() -> None:
        if halted[-1]:
            raise Refused(STORAGE_FAILED, HALTED_MESSAGE)

    parts = AutopilotParts(board, commands.handle, work, lambda: depths[-1], check, post)
    return Piloted(Autopilot(parts), board, commands, work, posted, depths, halted)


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


async def test_a_refused_run_is_said_as_its_refusal() -> None:
    pilot = piloted()
    pilot.commands.refusal = Refused(NOT_CONFIGURED, "The coder role is disabled.")
    await pilot.end()
    assert pilot.notices() == ["The coder role is disabled."]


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
