"""The work commands: prompts to the conversational roles, tasks and the board, and the agents'
work."""

from collections.abc import Awaitable, Callable, Collection, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Protocol, assert_never

from orbit.agent.application.conversation_seats import ConversationSeats
from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.failures import command_failure
from orbit.agent.application.lane_runner import Lanes, is_always_ready
from orbit.agent.application.lanes import OPEN_GATE, SessionGate
from orbit.agent.application.merge_holds import MergeHolds
from orbit.agent.application.message_files import MessageFiles, decode_message
from orbit.agent.application.outbox import EventSink
from orbit.agent.application.review_lane import ReviewLane
from orbit.agent.application.set_runs import SetRuns
from orbit.agent.application.settings import SessionSettings
from orbit.agent.application.startup_check import AGENT_ID as STARTUP_AGENT
from orbit.agent.application.startup_check import StartupCheck
from orbit.agent.application.tasks import Tasks, read_utc_clock
from orbit.agent.application.tool_call_approvals import ToolCallApprovals
from orbit.agent.application.triggers import TriggerEngine
from orbit.agent.application.work_turns import WorkTurns
from orbit.agent.application.workspace_pairs import NO_WORKSPACE_PAIRS, WorkspacePairs
from orbit.agent.domain.agents import Agent
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.catalog import BUILT_IN_LABELS, check_trigger_roles, trigger_names
from orbit.agent.domain.merge_holds import NOT_HELD
from orbit.agent.domain.refusals import Refused, unknown
from orbit.agent.domain.role_runtimes import check_model, check_settings
from orbit.agent.domain.roles import Role
from orbit.agent.domain.run_images import check_role_work, is_exempt_trigger, refuse_unready
from orbit.agent.domain.skills import check_task_skills
from orbit.agent.domain.triggers import Trigger, is_review_trigger
from orbit.protocol import (
    HANDLED,
    INVALID,
    NOT_CONFIGURED,
    PLANNER,
    QUEUED_UNTIL_OWNED,
    SUPER_REVIEW,
    UNKNOWN,
    AcceptTask,
    AddTask,
    CancelAgent,
    CancelTurn,
    DecideApproval,
    DecideToolCall,
    Disposition,
    EditTask,
    ErrorOccurred,
    FireTrigger,
    MessageSent,
    PlannerDepth,
    ReleaseHold,
    RemoveTask,
    ResetConversation,
    RunTasks,
    SendMessage,
    SetPlannerDepth,
    Settings,
    TaskSpec,
    TaskState,
    UpdateSettings,
)
from orbit.tracing import Span, current_span, use_span

WorkCommand = (
    SendMessage
    | CancelTurn
    | UpdateSettings
    | SetPlannerDepth
    | ResetConversation
    | AddTask
    | RunTasks
    | ReleaseHold
    | EditTask
    | AcceptTask
    | RemoveTask
    | FireTrigger
    | CancelAgent
    | DecideApproval
    | DecideToolCall
)

QueuedWork = RunTasks | FireTrigger | ReleaseHold
"""The work commands that start work, which a read-only orbit queues rather than runs."""


class PlannerWait(Protocol):
    """The planner's wait to carry on a turn a usage limit or an outage cut off, as the work
    commands tell it what the user did: messaged a role, stopped the work, cancelled the turns
    of some roles, changed the planner's depth, reset a role's conversation, or ran the tasks."""

    def hear_message(self, role: str) -> None: ...

    def reset(self, role: str) -> None: ...

    async def hold(self) -> None: ...

    async def note_cancelled(self, roles: Collection[str]) -> None: ...

    def depth_changed(self) -> None: ...

    def note_run(self) -> None: ...


class _NoPlannerWait:
    """A planner that never waits to carry on."""

    def hear_message(self, role: str) -> None:
        """Do nothing."""

    def reset(self, role: str) -> None:
        """Do nothing."""

    async def hold(self) -> None:
        """Do nothing."""

    async def note_cancelled(self, roles: Collection[str]) -> None:
        """Do nothing."""

    def depth_changed(self) -> None:
        """Do nothing."""

    def note_run(self) -> None:
        """Do nothing."""


@dataclass(frozen=True)
class CommandParts:
    """What the work commands act on: the session's ``settings``, the ``events`` it publishes
    into, its ``tasks``, its conversational roles' ``seats``, the work lane's ``turns``, its
    review ``lane``, if any, the ``desk`` running its
    agents and the ``startup`` check, if any; ``save`` saves the session and ``reviews_changed``
    saves its review state; the agents' calls held for approval are in ``tool_calls``; the
    session's ``gate`` says whether another orbit owns the
    repository; its ``lanes`` are the lanes work runs in, by name; the named ``sets``' runs,
    if any, are cancelled as agents are; the ``holds`` on merges, if any, are released by
    hand; the ``triggers`` engine, if any, fires a trigger on ``manual`` by hand; the
    planner's ``wait`` to carry on a cut-off turn hears what the user did; the ``clock``
    dates the files messages carry, by the UTC day they arrive; ``ready`` says whether
    work of a role, or of every role but those exempt when none is named, may start, as the
    repository's habitat allows; and the ``pairs`` are told of each draft accepted or
    removed."""

    settings: SessionSettings
    events: EventSink
    tasks: Tasks
    seats: ConversationSeats
    turns: WorkTurns
    lane: ReviewLane | None
    desk: AgentDesk | None
    startup: StartupCheck | None
    save: Callable[[], Awaitable[None]]
    reviews_changed: Callable[[], Awaitable[None]]
    tool_calls: ToolCallApprovals
    gate: SessionGate = OPEN_GATE
    lanes: Lanes = field(default_factory=Lanes)
    sets: SetRuns | None = None
    holds: MergeHolds | None = None
    triggers: TriggerEngine | None = None
    wait: PlannerWait = field(default_factory=_NoPlannerWait)
    clock: Callable[[], datetime] = read_utc_clock
    ready: Callable[[str | None], bool] = is_always_ready
    pairs: WorkspacePairs = NO_WORKSPACE_PAIRS


class WorkCommands:
    """Handles the work commands on the session held in ``parts``; while it's read-only, or
    taking ownership, those that start work are queued, in order, rather than run, each later
    run in the span current as it was queued, its own command's, so what it starts links
    there. A task added, accepted or edited starts at once if its lane starts by itself; one
    added, accepted or edited into a disabled role is refused, as is a trigger whose role is
    disabled, one added or edited with a model its role's runtime doesn't take, as are a
    conversational role's settings, and one added or edited naming a skill that isn't one. Work
    the repository's habitat isn't ready for is refused: a task added or accepted, a run of the
    tasks, a trigger fired, or a message to a conversational role, but for the exempt roles'."""

    def __init__(self, parts: CommandParts) -> None:
        self._parts = parts
        self._queued: list[tuple[QueuedWork, Span]] = []  # With the span current as queued.
        self._owning = False  # Taking ownership: queued work hasn't all run yet.

    @property
    def queued(self) -> tuple[QueuedWork, ...]:
        """The commands queued while read-only, oldest first."""
        return tuple(command for command, _ in self._queued)

    def drop_queued(self) -> int:
        """Drop the commands queued while read-only, as the session they were asked in was
        left; returns how many there were."""
        dropped = len(self._queued)
        self._queued.clear()
        return dropped

    async def handle(self, command: WorkCommand, command_id: str) -> Disposition:
        """Handle ``command``, sent as ``command_id``, or queue it if it starts work while
        read-only or taking ownership, and return which it was; work that couldn't run once this
        orbit owns the repository is refused. Work left queued by a takeover that stopped early
        runs first."""
        queueing = self._owning or self._parts.gate.read_only()
        if queueing and isinstance(command, QueuedWork):
            self._check(command)
            self._queued.append((command, current_span()))
            return QUEUED_UNTIL_OWNED
        if self._queued:
            self.taking()  # Work sent meanwhile queues behind what's left.
            await self.own(command_id)
        await self._dispatch(command, command_id)
        return HANDLED

    def taking(self) -> None:
        """Keep queueing work, as this orbit is taking ownership of the repository, until
        :meth:`own` has run what's queued or :meth:`taken` says the takeover stopped."""
        self._owning = True

    def taken(self) -> None:
        """Stop queueing work for the takeover: it's over."""
        self._owning = False

    async def own(self, command_id: str) -> None:
        """Run the commands queued while read-only or taking ownership, in order, for
        ``command_id``, as this orbit owns the repository now, those queued meanwhile included;
        one that fails is reported as an error, and the rest still run. Each is taken off the
        queue as it's run, so those not yet run stay queued if this stops early, until the
        next command once owning runs them."""
        try:
            while self._queued:
                command, cause = self._queued.pop(0)
                with use_span(cause):
                    await self._run_queued(command, command_id)
        finally:
            self.taken()

    async def _run_queued(self, command: QueuedWork, command_id: str) -> None:
        """Run the queued ``command`` for ``command_id``, reporting a refusal, or any other
        failure, as an error, as nothing waits on its answer now."""
        try:
            await self._dispatch(command, command_id)
            return
        except Exception as exc:
            code, message = command_failure(command, exc)
        await self._parts.events.put(ErrorOccurred(code=code, message=message))

    def _check(self, command: QueuedWork) -> None:
        """Refuse ``command`` as running it would, for what doesn't change with ownership: a
        ``ReleaseHold`` only without sets that hold merges, as the holds on are the owner's to
        start and lift until this orbit takes over and reads them again."""
        match command:
            case RunTasks():
                self._parts.turns.check_run_tasks()
            case FireTrigger():
                self._check_trigger(command)
            case ReleaseHold():
                self._holding()
            case _:
                assert_never(command)

    async def _dispatch(self, command: WorkCommand, command_id: str) -> None:
        match command:
            case (
                SendMessage()
                | CancelTurn()
                | UpdateSettings()
                | SetPlannerDepth()
                | DecideApproval()
                | DecideToolCall()
            ):
                await self._handle_prompts(command, command_id)
            case AddTask() | RunTasks() | ReleaseHold():
                await self._handle_tasks(command)
            case EditTask() | AcceptTask() | RemoveTask():
                await self._handle_board(command)
            case FireTrigger() | CancelAgent() | ResetConversation():
                await self._handle_agents(command)
            case _:
                assert_never(command)

    async def _handle_prompts(
        self,
        command: SendMessage
        | CancelTurn
        | UpdateSettings
        | SetPlannerDepth
        | DecideApproval
        | DecideToolCall,
        command_id: str,
    ) -> None:
        match command:
            case DecideApproval() | DecideToolCall():
                await self._decide_held(command)
            case SendMessage():
                await self._send_message(command, command_id)
            case CancelTurn(lane=lane):
                await self._cancel_turn(lane)
            case UpdateSettings() | SetPlannerDepth():
                await self._change_settings(command)
            case _:
                assert_never(command)

    async def _decide_held(self, command: DecideApproval | DecideToolCall) -> None:
        """Settle the consultation, or the agent's call, held for approval that ``command``
        decides on; refused for one that isn't held."""
        if isinstance(command, DecideToolCall):
            self._parts.tool_calls.decide(command)
        else:
            await self._parts.seats.decide(command)

    async def _change_settings(self, command: UpdateSettings | SetPlannerDepth) -> None:
        """Change what ``command`` changes: a conversational role's settings, or the depth the
        planner asks at."""
        if isinstance(command, SetPlannerDepth):
            await self._set_planner_depth(command.depth)
        else:
            await self._update_settings(command.settings, command.role)

    async def _update_settings(self, settings: Settings, role: str) -> None:
        """Have the conversational role ``role`` use ``settings``, publishing them, then save;
        refused for a role without a seat, or with a model or levels its runtime doesn't
        take."""
        problem = f"Role {role!r} has no settings of its own"
        self._parts.seats.seat(role, problem, "the roles with them are")
        self._check_model(role, settings)
        self._parts.settings.update(settings, role)
        await self._parts.events.put(self._parts.settings.changed(role))
        await self._parts.save()

    async def _set_planner_depth(self, depth: PlannerDepth | None) -> None:
        """Have the planner ask at ``depth``, or at its role's without one, from its next prompt,
        publishing the change, then save; the planner hears of a change to the depth it asks
        at with its next prompt. Like its settings, it's set while the planner is disabled."""
        settings = self._parts.settings
        settings.pick_depth(depth)
        await self._parts.events.put(settings.depth_changed())
        self._parts.seats.planner.change_depth(settings.depth_in_effect)
        self._parts.wait.depth_changed()
        await self._parts.save()

    async def _send_message(self, command: SendMessage, command_id: str) -> None:
        """Start a turn of the conversational role the message names with its text, with that
        role's settings, its files stored first, publishing the message, with the files as
        stored, once accepted; refused for any other agent, and for files as
        :func:`~orbit.agent.application.message_files.decode_message` and
        :meth:`MessageFiles.store` refuse them; every refusal leaves nothing stored."""
        problem = f"Agent {command.agent!r} can't be messaged"
        seat = self._parts.seats.seat(command.agent, problem, "the agents you can message are")
        self._check_ready(command.agent)
        decoded = decode_message(command)
        desk = self._parts.desk
        day = self._parts.clock().astimezone(UTC).date()
        files = MessageFiles(decoded, desk.agents if desk else None, command.agent, day)
        await seat.submit(command.text, self._parts.settings.of(command.agent), files)
        self._parts.wait.hear_message(command.agent)
        # Put at once, before the turn just started runs, so the log has it ahead of the answer.
        self._parts.events.put_nowait(
            MessageSent(
                command_id=command_id,
                agent=command.agent,
                text=command.text,
                attachments=files.sent,
            )
        )

    def _roles(self) -> Mapping[str, Role]:
        """The session's roles; none without agents."""
        desk = self._parts.desk
        return desk.agents.roles if desk else {}

    def _triggers(self) -> Mapping[str, Trigger]:
        """The session's triggers, by name; none without agents."""
        desk = self._parts.desk
        return desk.agents.triggers if desk else {}

    def _check_model(self, role: str, settings: Settings) -> None:
        """Refuse ``settings`` for role ``role`` unless its runtime takes their model, as
        :func:`~orbit.agent.domain.role_runtimes.check_model` says; nothing is refused without
        agents."""
        desk = self._parts.desk
        check_model(role, settings.model, desk.agents.model_aliases(role) if desk else None)
        self._check_capabilities(role, settings)

    def _check_capabilities(self, role: str, settings: Settings) -> None:
        """Refuse ``settings`` for role ``role`` if they ask for more than its runtime's
        launcher can do, as :func:`~orbit.agent.domain.role_runtimes.check_settings` says;
        nothing is refused without agents, for a role they don't have or on a runtime without a
        launcher."""
        desk = self._parts.desk
        runtime = desk.agents.runtime(role) if desk else None
        if desk is None or runtime is None or runtime not in desk.agents.launchers:
            return
        check_settings(role, runtime, settings, desk.agents.launcher(role).capabilities)

    def _check_skills(self, task: TaskSpec) -> None:
        """Refuse ``task`` unless each of its skills is one of the agents' skills, as
        :func:`~orbit.agent.domain.skills.check_task_skills` says; nothing is refused without
        agents."""
        desk = self._parts.desk
        if desk is not None:
            check_task_skills(task.skills, desk.agents.skill_library)

    async def _handle_tasks(self, command: AddTask | RunTasks | ReleaseHold) -> None:
        match command:
            case AddTask(task=task):
                check_role_work(self._roles(), task.role, self._parts.ready)
                self._check_model(task.role, task.settings)
                self._check_skills(task)
                await self._parts.tasks.change(lambda board: board.add(task))
                self._parts.lanes.kick_for(task.role)
            case RunTasks():
                self._check_ready(None)
                await self._parts.turns.run_tasks()
                self._parts.wait.note_run()
            case ReleaseHold():
                await self._held().release()
            case _:
                assert_never(command)

    def _held(self) -> MergeHolds:
        """The holds on merges, refused while none is on."""
        holds = self._holding()
        if not holds.held:
            raise Refused(INVALID, NOT_HELD)
        return holds

    def _holding(self) -> MergeHolds:
        """The holds on merges, refused without sets that hold them."""
        holds = self._parts.holds
        if holds is None:
            raise Refused(INVALID, NOT_HELD)
        return holds

    async def _handle_board(self, command: EditTask | AcceptTask | RemoveTask) -> None:
        match command:
            case EditTask(task_id=task_id, task=task):
                await self._edit(task_id, task)
            case AcceptTask(task_id=task_id):
                await self._accept(task_id)
            case RemoveTask(task_id=task_id):
                await self._remove(task_id)
            case _:
                assert_never(command)

    async def _accept(self, task_id: str) -> None:
        """Accept a draft, if it is one, its role isn't disabled and the habitat is ready for
        it, and start it if its lane starts by itself; a side of a pair has the other side
        accepted too, and is refused, changing neither, if the other side would be."""
        draft = self._parts.tasks.board.find(task_id)
        if draft is not None and draft.status == "draft":
            check_role_work(self._roles(), draft.task.role, self._parts.ready)
            await self._parts.pairs.check_accept(task_id)

        def accept(board: TaskBoard) -> TaskState:
            board.accept(task_id)
            return board.get(task_id)

        state = await self._parts.tasks.change_task(task_id, accept)
        self._parts.lanes.kick_for(state.task.role)
        await self._parts.pairs.note_accepted(task_id)

    async def _edit(self, task_id: str, task: TaskSpec) -> None:
        """Edit a task, if the board allows it, its new role isn't disabled and the habitat is
        ready for it, that role's runtime takes its model and each of its skills is one, and
        start it if its lane starts by itself. An edited task in a review batch has to finish
        again before the batch does."""
        check_role_work(self._roles(), task.role, self._parts.ready)
        self._check_model(task.role, task.settings)
        self._check_skills(task)
        lane = self._parts.lane

        def edit(board: TaskBoard) -> TaskState:
            board.edit(task_id, task)
            return board.get(task_id)

        # The edited task is taken from the change: it may be removed while the save is awaited.
        state = await self._parts.tasks.change_task(task_id, edit)
        self._parts.lanes.kick_for(state.task.role)
        if lane is not None:
            lane.edited(state)
            await self._parts.reviews_changed()

    async def _remove(self, task_id: str) -> None:
        """Remove a task, and take it out of its review batch, if any, and drop its wait for
        the habitat, if it waited, lifting the work lane's pause; a draft side of a pair has the
        other side removed too."""
        state = self._parts.tasks.board.find(task_id)
        await self._parts.tasks.change(lambda board: board.remove(task_id))
        assert state is not None  # The board removed it, so it was there.
        if self._parts.lane is not None:
            await self._parts.lane.removed(task_id, state)
        await self._parts.turns.drop_task(task_id)
        if state.status == "draft":
            await self._parts.pairs.note_removed(task_id)

    async def _cancel_turn(self, lane: str) -> None:
        """Stop the work in ``lane``: the work lane's run, holding it; every task running in a lane
        that starts by itself, which carries on with those waiting; or the turn of the
        conversational role answering in it, or the planner's wait to carry on a cut-off turn.
        Refused for a lane there's none of."""
        lanes = self._parts.lanes
        if lane not in lanes.names:
            raise unknown(f"No lane {lane!r}", "the lanes are", lanes.names)
        runner = lanes.runner(lane)
        if lane == lanes.work:
            self._parts.turns.hold()
            await self._parts.wait.hold()
        elif runner is not None:
            runner.cancel()
        else:
            await self._parts.wait.note_cancelled(self._parts.seats.cancel(lane))

    async def _handle_agents(self, command: FireTrigger | CancelAgent | ResetConversation) -> None:
        match command:
            case CancelAgent(agent_id=agent_id):
                await self._cancel_agent(agent_id)
            case FireTrigger():
                await self._fire_trigger(command)
            case ResetConversation():
                await self._reset_conversation(command)
            case _:
                assert_never(command)

    async def _reset_conversation(self, command: ResetConversation) -> None:
        """Reset the conversation of the conversational role the command names, publishing
        the depth the planner asks at once its conversation is reset, as its role is read again,
        and dropping the planner's wait to carry on a cut-off turn; refused for any other
        agent."""
        problem = f"Agent {command.agent!r} has no conversation to reset"
        seat = self._parts.seats.seat(command.agent, problem, "the agents with one are")
        rereads = command.agent == PLANNER and seat.has_conversation
        await seat.reset()
        self._parts.wait.reset(command.agent)
        if rereads:  # The planner's role was read again, and the depth it gives with it.
            await self._parts.events.put(self._parts.settings.depth_changed())

    async def _fire_trigger(self, command: FireTrigger) -> None:
        """Run the trigger ``command`` names, built in or with ``manual = true``, by its name,
        whatever its configured event: the super review, or a knowledge review, such as the
        knowledge sweep, through the review lane, or any other, such as the overview or a
        project's own, raising ``manual`` for it and running the tasks it queued; refused for any
        other name, one that wouldn't fire by hand, or any input, since they take none."""
        self._check_trigger(command)
        if not is_exempt_trigger(command.trigger, self._triggers().get(command.trigger)):
            self._check_ready(None)
        if not is_review_trigger(command.trigger):
            await self._raise_manual(command.trigger)
            return
        lane = self._parts.lane
        assert lane is not None  # _check_trigger refuses a review without reviews.
        if command.trigger == SUPER_REVIEW:
            await lane.super_review()
        else:
            await lane.knowledge_review(command.trigger)

    async def _raise_manual(self, name: str) -> None:
        """Raise ``manual`` for the trigger ``name``, fired by hand, whatever its configured
        event, and run the tasks it queued, each in its role's lane if that starts by itself."""
        engine = self._parts.triggers
        assert engine is not None  # Agents' triggers, which fire by hand, come with an engine.
        engine.run(await engine.fire_by_hand(name))

    def _check_ready(self, role: str | None) -> None:
        """Refuse work of ``role``, or of every role but those exempt when none is named, while
        the repository's habitat isn't ready for it."""
        if not self._parts.ready(role):
            raise refuse_unready()

    def _check_trigger(self, command: FireTrigger) -> None:
        """Refuse a trigger that isn't built in or set ``manual = true``, or whose configured
        trigger wouldn't fire by hand, being disabled or its roles, as configured, disabled, as
        there's none of it, but one raising ``manual``, not a review's, whose roles are disabled,
        which is refused as not configured; one given input; or a review's that couldn't run
        here."""
        triggers = self._triggers()
        names = trigger_names(triggers, self._roles())
        if command.trigger not in names:
            check_trigger_roles(triggers, self._roles(), command.trigger)
            raise unknown(f"No trigger {command.trigger!r}", "the triggers are", names)
        if command.input:
            raise Refused(INVALID, f"The {command.trigger} trigger takes no input.")
        if is_review_trigger(command.trigger):
            self._check_reviews(command.trigger)

    async def _cancel_agent(self, agent_id: str) -> None:
        """Stop the startup check, a set's run, or the task of an agent in a lane that starts by
        itself, on its own; any other agent's work, like ctrl+s."""
        sets = self._parts.sets
        if self._cancel_startup(agent_id) or (sets is not None and sets.cancel(agent_id)):
            return
        desk = self._parts.desk
        agent = desk.find(agent_id) if desk else None
        if agent is None:
            raise Refused(UNKNOWN, f"No running agent {agent_id!r}.")
        self._cancel_work_of(agent)

    def _cancel_work_of(self, agent: Agent) -> None:
        """Stop the task of an agent in a lane that starts by itself, such as a reviewer's review,
        or a conversational role's turn, on its own; else the work lane's."""
        runner = self._parts.lanes.of_role(agent.role)
        seat = self._parts.seats.get(agent.role)
        if runner is not None:
            runner.cancel(agent.task_id)
        elif seat is not None:
            seat.cancel()
        else:
            self._parts.turns.hold()

    def _cancel_startup(self, agent_id: str) -> bool:
        """Cancel the startup check if it's agent ``agent_id`` and still running; returns
        whether it was."""
        startup = self._parts.startup
        if agent_id != STARTUP_AGENT or startup is None or not startup.running:
            return False
        startup.cancel()
        return True

    def _check_reviews(self, trigger: str) -> None:
        """Refuse the built-in ``trigger``, a review, without reviews."""
        if self._parts.lane is None:
            reviews = f"{BUILT_IN_LABELS[trigger]}s"
            message = f"{reviews} need reviews turned on, inside a git repository."
            raise Refused(NOT_CONFIGURED, message)
