import asyncio
from collections.abc import Callable, Collection
from dataclasses import dataclass, field, replace

import pytest

from orbit.agent.application.conversation_seats import ConversationSeats
from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.lanes import SessionGate
from orbit.agent.application.outbox import EventSink
from orbit.agent.application.review_lane import ReviewLane
from orbit.agent.application.scenarios import Scenarios
from orbit.agent.application.settings import SessionSettings
from orbit.agent.application.tasks import Tasks, read_utc_clock
from orbit.agent.application.tool_call_approvals import ToolCall, ToolCallApprovals
from orbit.agent.application.work_commands import CommandParts, WorkCommand, WorkCommands
from orbit.agent.application.work_lane import WorkLane
from orbit.agent.application.work_turns import WorkParts, WorkTurns
from orbit.agent.application.workspace_pairs import NO_WORKSPACE_PAIRS
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.refusals import Refused
from orbit.agent.domain.reviews import ReviewLimits, ReviewPlanner
from orbit.agent.domain.scenarios import approve_draft
from orbit.execution import ignore_awaited, ignore_change
from orbit.protocol import (
    HANDLED,
    INTERNAL,
    INVALID,
    NOT_CONFIGURED,
    PLANNER,
    QUEUED_UNTIL_OWNED,
    SUPER_REVIEW,
    UNKNOWN,
    AddTask,
    BusyChanged,
    CancelAgent,
    CancelTurn,
    DecideToolCall,
    EditTask,
    ErrorOccurred,
    Event,
    FireTrigger,
    ReleaseHold,
    RemoveTask,
    RunTasks,
    SendMessage,
    Settings,
    SettingsChanged,
    TaskChanged,
    TaskListChanged,
    TaskSpec,
    TaskState,
    ToolCallDecided,
    UpdateSettings,
)
from orbit.protocol.habitats import NOT_A_REPOSITORY, word_work_refusal
from orbit.tracing import NoSpan, Span, current_span, use_span
from tests.agent_fakes import (
    FakeStore,
    FakeTree,
    beside_for,
    desk_for,
    lanes_for,
    logged_with_traceback,
    refuse_nothing,
    review_hooks_for,
    seat_hooks_for,
    stepless,
    triggers_for,
    work_parts_for,
)
from tests.waiting import eventually

COMMAND_ID = "c1"

TASK = TaskSpec(prompt="Add a flag.", settings=Settings(model="opus"))


@dataclass
class Recorded:
    """``meanwhile``, if set, runs once, as the board is next published, as a command that arrives
    while a change is awaited does."""

    effects: list[Event | str] = field(default_factory=list)
    meanwhile: Callable[[], None] | None = None
    causes: list[Span] = field(default_factory=list)
    tool_calls: ToolCallApprovals = field(init=False)

    def __post_init__(self) -> None:
        self.tool_calls = ToolCallApprovals(self.put_nowait, self.save)

    async def put(self, event: Event) -> None:
        self.effects.append(event)
        if isinstance(event, TaskListChanged | TaskChanged) and self.meanwhile is not None:
            meanwhile, self.meanwhile = self.meanwhile, None
            meanwhile()

    def put_nowait(self, event: Event) -> None:
        self.effects.append(event)

    async def save(self) -> None:
        self.effects.append("saved")

    async def save_reviews(self) -> None:
        self.effects.append("reviews saved")


class NoPlannerWait:
    def hear_message(self, role: str) -> None: ...

    def reset(self, role: str) -> None: ...

    async def hold(self) -> None: ...

    async def note_cancelled(self, roles: Collection[str]) -> None: ...

    def depth_changed(self) -> None: ...

    def note_run(self) -> None: ...


def review_lane_for(tasks: Tasks) -> ReviewLane:
    desk = desk_for(ignore_awaited, tree=FakeTree())
    hooks = review_hooks_for(desk, tasks, gate=SessionGate(read_only=lambda: True))
    return ReviewLane(desk, tasks, ReviewPlanner(ReviewLimits()), hooks)


class ScriptedTurns(WorkTurns):
    """A work lane whose runs take, in turn, the first of ``outcomes``: raising it, or
    succeeding for None, noting in ``causes`` the span current as each is asked for."""

    def __init__(
        self, parts: WorkParts, outcomes: list[BaseException | None], causes: list[Span]
    ) -> None:
        super().__init__(parts)
        self.outcomes = outcomes
        self.causes = causes

    def check_run_tasks(self) -> None:
        return None

    async def run_tasks(self) -> None:
        self.causes.append(current_span())
        outcome = self.outcomes.pop(0)
        if outcome is not None:
            raise outcome


def hold_no_background(_agent_id: str) -> bool:
    return False


@dataclass
class FakeBackground:
    """Background rounds showing as the agents ``held``, each cancelled noted in
    :attr:`cancelled`."""

    held: frozenset[str]
    cancelled: list[str] = field(default_factory=list)

    def cancel(self, agent_id: str) -> bool:
        self.cancelled.append(agent_id)
        return agent_id in self.held


async def cancel_nothing(_: int) -> tuple[TaskState, ...]:
    return ()


def parts_for(
    recorded: Recorded,
    outcomes: list[BaseException | None] | None = None,
    read_only: Callable[[], bool] | None = None,
    review: bool = False,
    desk: AgentDesk | None = None,
) -> CommandParts:
    """Given ``outcomes``, the session is read-only, unless ``read_only`` says otherwise, and its
    runs are scripted by them."""
    events: EventSink = recorded
    tasks = Tasks(TaskBoard(), recorded.put)
    hooks = seat_hooks_for(recorded.save)
    desk = desk or desk_for(ignore_awaited)
    seats = ConversationSeats(desk, tasks, events, hooks)
    lane = WorkLane(desk, tasks, stepless(tasks), beside_for(desk, tasks))
    work = work_parts_for(lane, tasks, desk, post=recorded.put_nowait)
    turns = WorkTurns(work) if outcomes is None else ScriptedTurns(work, outcomes, recorded.causes)
    return CommandParts(
        SessionSettings(Settings()),
        events,
        tasks,
        seats,
        turns,
        review_lane_for(tasks) if review else None,
        desk,
        recorded.save,
        recorded.save_reviews,
        recorded.tool_calls,
        triggers_for(desk, tasks),
        SessionGate(read_only=read_only or (lambda: outcomes is not None)),
        lanes_for(),
        None,
        None,
        NoPlannerWait(),
        read_utc_clock,
        refuse_nothing,
        NO_WORKSPACE_PAIRS,
        Scenarios(FakeStore(), recorded.put),
        approve_draft,
        ignore_awaited,
        cancel_nothing,
        ignore_awaited,
        ignore_change,
        hold_no_background,
    )


def commands_for(
    recorded: Recorded,
    outcomes: list[BaseException | None] | None = None,
    read_only: Callable[[], bool] | None = None,
    review: bool = False,
    desk: AgentDesk | None = None,
) -> tuple[WorkCommands, Tasks]:
    parts = parts_for(recorded, outcomes, read_only, review, desk)
    return WorkCommands(parts), parts.tasks


async def refusal(commands: WorkCommands, command: WorkCommand) -> tuple[str, str]:
    with pytest.raises(Refused) as refused:
        await commands.handle(command, COMMAND_ID)
    return refused.value.code, str(refused.value)


async def test_updating_the_settings_publishes_them_then_saves() -> None:
    recorded = Recorded()
    commands, _ = commands_for(recorded)
    settings = Settings(model="haiku")
    await commands.handle(UpdateSettings(settings=settings), COMMAND_ID)
    assert recorded.effects == [SettingsChanged(settings=settings), "saved"]


async def test_settings_for_a_role_without_a_conversation_are_refused() -> None:
    recorded = Recorded()
    commands, _ = commands_for(recorded)
    update = UpdateSettings(role="architect", settings=Settings(model="haiku"))
    code, message = await refusal(commands, update)
    assert code == UNKNOWN
    assert message == (
        "Role 'architect' has no settings of its own; the roles with them are planner and"
        " experimenter."
    )
    assert recorded.effects == []


async def test_only_the_planner_can_be_messaged() -> None:
    commands, _ = commands_for(Recorded())
    code, message = await refusal(commands, SendMessage(text="hi", agent="coder"))
    assert code == UNKNOWN
    assert message.startswith("Agent 'coder' can't be messaged; the agents you can message are")


async def test_a_message_without_a_planner_is_refused_and_not_published_as_sent() -> None:
    recorded = Recorded()
    commands, _ = commands_for(recorded, desk=desk_for(ignore_awaited, roles={}))
    code, _ = await refusal(commands, SendMessage(text="hi", agent=PLANNER))
    assert code == NOT_CONFIGURED
    assert recorded.effects == [BusyChanged(busy=False, lane="planner")]


async def test_a_decision_on_an_agents_call_held_settles_it() -> None:
    recorded = Recorded()
    commands, _ = commands_for(recorded)
    call = ToolCall("agent-1", "coder", "github", "github__create_issue", {})
    asked = asyncio.ensure_future(recorded.tool_calls.ask(call, ignore_change))
    await eventually(lambda: recorded.tool_calls.waiting)
    await commands.handle(DecideToolCall(call=1, decision="allow"), COMMAND_ID)
    assert await asked == "allowed"
    assert recorded.effects[-1] == ToolCallDecided(call=1, decision="allowed")


async def test_a_decision_on_a_call_not_held_is_refused_as_unknown() -> None:
    commands, _ = commands_for(Recorded())
    assert await refusal(commands, DecideToolCall(call=4, decision="deny")) == (
        UNKNOWN,
        "No tool call 4 is waiting for approval.",
    )


async def test_cancelling_an_unknown_lane_is_refused() -> None:
    commands, _ = commands_for(Recorded())
    code, message = await refusal(commands, CancelTurn(lane="nowhere"))
    assert code == UNKNOWN
    assert message.startswith("No lane 'nowhere'; the lanes are")


async def test_adding_a_task_publishes_the_board() -> None:
    recorded = Recorded()
    commands, tasks = commands_for(recorded)
    await commands.handle(AddTask(task=TASK), COMMAND_ID)
    assert [task.task for task in tasks.board.tasks] == [TASK]
    order = tuple(state.id for state in tasks.board.tasks)
    assert recorded.effects == [TaskListChanged(changed=tasks.board.tasks, order=order)]


async def test_editing_then_removing_a_task_changes_the_board() -> None:
    commands, tasks = commands_for(Recorded())
    await commands.handle(AddTask(task=TASK), COMMAND_ID)
    task_id = tasks.board.tasks[0].id
    edited = TASK.model_copy(update={"prompt": "Add two flags."})
    await commands.handle(EditTask(task_id=task_id, task=edited), COMMAND_ID)
    assert [task.task for task in tasks.board.tasks] == [edited]
    await commands.handle(RemoveTask(task_id=task_id), COMMAND_ID)
    assert tasks.board.tasks == ()


async def test_editing_a_task_removed_as_the_edit_is_awaited_still_saves_the_reviews() -> None:
    recorded = Recorded()
    commands, tasks = commands_for(recorded, review=True)
    await commands.handle(AddTask(task=TASK), COMMAND_ID)
    task_id = tasks.board.tasks[0].id
    recorded.meanwhile = lambda: tasks.board.remove(task_id)
    await commands.handle(EditTask(task_id=task_id, task=TASK), COMMAND_ID)
    assert tasks.board.tasks == ()
    assert recorded.effects[-1] == "reviews saved"


def with_agents(recorded: Recorded) -> WorkCommands:
    commands, _ = commands_for(recorded, desk=desk_for(recorded.put))
    return commands


async def test_an_unknown_trigger_is_refused() -> None:
    commands = with_agents(Recorded())
    code, message = await refusal(commands, FireTrigger(trigger="nope"))
    assert code == UNKNOWN
    assert message.startswith("No trigger 'nope'; the triggers are")


async def test_without_triggers_none_is_offered() -> None:
    commands, _ = commands_for(Recorded(), desk=desk_for(ignore_awaited, triggers={}))
    code, message = await refusal(commands, FireTrigger(trigger=SUPER_REVIEW))
    assert (code, message) == (UNKNOWN, "No trigger 'super-review'; there are none.")


async def test_a_trigger_given_input_is_refused() -> None:
    commands = with_agents(Recorded())
    code, message = await refusal(commands, FireTrigger(trigger=SUPER_REVIEW, input={"a": "b"}))
    assert (code, message) == (INVALID, f"The {SUPER_REVIEW} trigger takes no input.")


async def test_a_super_review_without_reviews_is_refused() -> None:
    commands = with_agents(Recorded())
    code, message = await refusal(commands, FireTrigger(trigger=SUPER_REVIEW))
    assert (code, message) == (
        NOT_CONFIGURED,
        "Super reviews need reviews turned on, inside a git repository.",
    )


async def test_cancelling_an_agent_not_running_is_refused() -> None:
    commands, _ = commands_for(Recorded())
    code, message = await refusal(commands, CancelAgent(agent_id="agent-9"))
    assert (code, message) == (UNKNOWN, "No running agent 'agent-9'.")


async def test_cancelling_a_background_rounds_agent_cancels_the_round() -> None:
    background = FakeBackground(frozenset({"background-fuzz"}))
    parts = replace(parts_for(Recorded()), cancel_background_test=background.cancel)

    await WorkCommands(parts).handle(CancelAgent(agent_id="background-fuzz"), COMMAND_ID)

    assert background.cancelled == ["background-fuzz"]


async def test_cancelling_an_agent_no_background_round_holds_is_refused_as_before() -> None:
    background = FakeBackground(frozenset({"background-fuzz"}))
    parts = replace(parts_for(Recorded()), cancel_background_test=background.cancel)

    code, message = await refusal(WorkCommands(parts), CancelAgent(agent_id="agent-9"))

    assert (code, message) == (UNKNOWN, "No running agent 'agent-9'.")
    assert background.cancelled == ["agent-9"]


async def test_releasing_the_holds_while_read_only_and_none_is_on_is_refused_unqueued() -> None:
    commands, _ = commands_for(Recorded(), [])
    code, message = await refusal(commands, ReleaseHold())
    assert (code, message) == (INVALID, "Merges aren't held.")
    assert commands.queued == ()


async def test_work_asked_while_read_only_is_answered_as_queued_until_owned() -> None:
    commands, _ = commands_for(Recorded(), [None])
    assert await commands.handle(RunTasks(), COMMAND_ID) == QUEUED_UNTIL_OWNED
    assert commands.queued == (RunTasks(),)


async def test_work_asked_while_taking_ownership_is_answered_as_queued_until_owned() -> None:
    commands, _ = commands_for(Recorded(), [None], read_only=lambda: False)
    commands.taking()
    assert await commands.handle(RunTasks(), COMMAND_ID) == QUEUED_UNTIL_OWNED
    assert commands.queued == (RunTasks(),)


async def test_work_asked_while_owning_is_answered_as_handled() -> None:
    recorded = Recorded()
    commands, _ = commands_for(recorded, [None], read_only=lambda: False)
    assert await commands.handle(RunTasks(), COMMAND_ID) == HANDLED
    assert commands.queued == () and len(recorded.causes) == 1


async def test_a_command_that_starts_no_work_while_read_only_is_answered_as_handled() -> None:
    recorded = Recorded()
    commands, _ = commands_for(recorded, [])
    settings = Settings(model="haiku")
    assert await commands.handle(UpdateSettings(settings=settings), COMMAND_ID) == HANDLED
    assert recorded.effects == [SettingsChanged(settings=settings), "saved"]


async def queued_runs(recorded: Recorded, outcomes: list[BaseException | None]) -> WorkCommands:
    commands, _ = commands_for(recorded, outcomes)
    for _ in outcomes:
        await commands.handle(RunTasks(), COMMAND_ID)
    return commands


async def own_queued(recorded: Recorded, outcomes: list[BaseException | None]) -> WorkCommands:
    commands = await queued_runs(recorded, outcomes)
    await commands.own(COMMAND_ID)
    return commands


async def test_a_queued_command_that_fails_reports_an_error_and_the_rest_still_run(
    caplog: pytest.LogCaptureFixture,
) -> None:
    recorded = Recorded()
    outcomes: list[BaseException | None] = [None, RuntimeError("disk gone"), None]
    commands = await own_queued(recorded, outcomes)
    assert outcomes == []
    message = "Orbit failed to handle RunTasks: disk gone"
    assert recorded.effects == [ErrorOccurred(code=INTERNAL, message=message)]
    assert commands.queued == ()
    assert logged_with_traceback(caplog.records, message)


async def test_queued_work_runs_in_the_span_current_as_it_was_queued() -> None:
    recorded = Recorded()
    commands, _ = commands_for(recorded, [None, None])
    queued = [NoSpan("first"), NoSpan("second")]
    for span in queued:
        with use_span(span):
            await commands.handle(RunTasks(), COMMAND_ID)
    with use_span(NoSpan("owning")):
        await commands.own(COMMAND_ID)
    assert recorded.causes == queued


async def test_a_queued_command_refused_reports_its_refusal_and_the_rest_still_run() -> None:
    recorded = Recorded()
    refused = Refused(NOT_CONFIGURED, "No agents.")
    outcomes: list[BaseException | None] = [refused, None]
    commands = await own_queued(recorded, outcomes)
    assert outcomes == []
    assert recorded.effects == [ErrorOccurred(code=NOT_CONFIGURED, message="No agents.")]
    assert commands.queued == ()


async def test_owning_cancelled_midway_keeps_the_commands_not_yet_run_queued() -> None:
    recorded = Recorded()
    outcomes: list[BaseException | None] = [None, asyncio.CancelledError(), None, None]
    commands = await queued_runs(recorded, outcomes)
    with pytest.raises(asyncio.CancelledError):
        await commands.own(COMMAND_ID)
    assert outcomes == [None, None]
    assert commands.queued == (RunTasks(), RunTasks())


async def test_a_queued_command_whose_failure_cant_be_reported_keeps_the_rest_queued() -> None:
    recorded = Recorded()
    outcomes: list[BaseException | None] = [RuntimeError("disk gone"), None]
    commands = await queued_runs(recorded, outcomes)

    async def unreported(event: Event) -> None:
        raise RuntimeError("outbox closed")

    recorded.put = unreported  # type: ignore[method-assign]
    with pytest.raises(RuntimeError, match="outbox closed"):
        await commands.own(COMMAND_ID)
    assert outcomes == [None]
    assert commands.queued == (RunTasks(),)


async def test_work_left_queued_by_owning_cancelled_runs_before_the_next_command() -> None:
    recorded, owned = Recorded(), False
    outcomes: list[BaseException | None] = [asyncio.CancelledError(), None, None]
    commands, _ = commands_for(recorded, outcomes, read_only=lambda: not owned)
    for _ in range(2):
        await commands.handle(RunTasks(), COMMAND_ID)
    owned = True
    with pytest.raises(asyncio.CancelledError):
        await commands.own(COMMAND_ID)

    await commands.handle(RunTasks(), COMMAND_ID)

    assert outcomes == [] and commands.queued == ()


async def test_running_the_tasks_in_a_plain_directory_is_refused_saying_to_run_git_init() -> None:
    parts = replace(parts_for(Recorded()), refuse_work=lambda role: NOT_A_REPOSITORY)
    commands = WorkCommands(parts)
    assert await refusal(commands, RunTasks()) == (
        NOT_CONFIGURED,
        word_work_refusal(NOT_A_REPOSITORY),
    )
