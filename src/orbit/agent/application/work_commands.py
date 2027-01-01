from collections.abc import Awaitable, Callable, Collection, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol, assert_never

from orbit.agent.application.conversation_seats import ConversationSeats
from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.failures import command_failure
from orbit.agent.application.lane_runner import Lanes
from orbit.agent.application.lanes import SessionGate
from orbit.agent.application.merge_holds import MergeHolds
from orbit.agent.application.message_files import MessageFiles, decode_message
from orbit.agent.application.outbox import EventSink
from orbit.agent.application.review_lane import ReviewLane
from orbit.agent.application.scenarios import Scenarios
from orbit.agent.application.set_runs import SetRuns
from orbit.agent.application.settings import SessionSettings
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.tool_call_approvals import ToolCallApprovals
from orbit.agent.application.triggers import TriggerEngine
from orbit.agent.application.work_turns import WorkTurns
from orbit.agent.application.workspace_pairs import WorkspacePairs
from orbit.agent.domain.agents import Agent
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.catalog import check_trigger_roles, trigger_names, word_reviews_needed
from orbit.agent.domain.merge_holds import NOT_HELD
from orbit.agent.domain.refusals import Refused, unknown
from orbit.agent.domain.role_runtimes import check_model, check_settings
from orbit.agent.domain.roles import Role
from orbit.agent.domain.run_images import (
    check_role_work,
    is_exempt_trigger,
    refuse_work,
)
from orbit.agent.domain.scenario_history import build_step, take_step_if_changed
from orbit.agent.domain.scenarios import (
    ScenarioRefused,
    StoredScenario,
    check_approval,
    check_retirement,
    name_approver,
    retire_scenario,
)
from orbit.agent.domain.skills import check_task_skills
from orbit.agent.domain.triggers import Trigger, is_review_trigger
from orbit.protocol import (
    ARBITER,
    HANDLED,
    INVALID,
    NOT_CONFIGURED,
    PLANNER,
    QUEUED_UNTIL_OWNED,
    UNKNOWN,
    AcceptTask,
    AddTask,
    AnswerScenario,
    ApproveScenarios,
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
    RetireScenarios,
    RunTasks,
    ScenarioApprover,
    SendMessage,
    SetPlannerDepth,
    Settings,
    TaskSpec,
    TaskState,
    UpdateSettings,
)
from orbit.protocol.habitats import WorkRefusal
from orbit.protocol.scenarios import APPROVED_STEP, RETIRED_STEP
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
    | ApproveScenarios
    | RetireScenarios
    | AnswerScenario
    | RemoveTask
    | FireTrigger
    | CancelAgent
    | DecideApproval
    | DecideToolCall
)

QueuedWork = RunTasks | FireTrigger | ReleaseHold


class PlannerWait(Protocol):
    """The planner's wait to carry on a turn a usage limit or an outage cut off, which hears from
    the work commands what the user did."""

    def hear_message(self, role: str) -> None: ...

    def reset(self, role: str) -> None: ...

    async def hold(self) -> None: ...

    async def note_cancelled(self, roles: Collection[str]) -> None: ...

    def depth_changed(self) -> None: ...

    def note_run(self) -> None: ...


@dataclass(frozen=True)
class CommandParts:
    settings: SessionSettings
    events: EventSink
    tasks: Tasks
    seats: ConversationSeats
    turns: WorkTurns
    lane: ReviewLane | None
    desk: AgentDesk
    save: Callable[[], Awaitable[None]]
    reviews_changed: Callable[[], Awaitable[None]]
    tool_calls: ToolCallApprovals
    triggers: TriggerEngine
    gate: SessionGate
    lanes: Lanes
    sets: SetRuns | None
    holds: MergeHolds | None
    wait: PlannerWait
    clock: Callable[[], datetime]
    refuse_work: Callable[[str | None], WorkRefusal | None]
    pairs: WorkspacePairs
    scenarios: Scenarios
    approve_line: Callable[[StoredScenario, ScenarioApprover], StoredScenario | ScenarioRefused]
    scenario_approved: Callable[[StoredScenario], Awaitable[None]]
    scenario_retired: Callable[[int], Awaitable[tuple[TaskState, ...]]]
    answer_scenario: Callable[[int, str, Role], Awaitable[ScenarioRefused | None]]
    message_heard: Callable[[datetime], None]
    cancel_background_test: Callable[[str], bool]


class WorkCommands:
    """Handles the work commands on the session held in ``parts``; while it's read-only, or taking
    ownership, those that start work are queued, in order, rather than run, each later run in the
    span current as it was queued."""

    def __init__(self, parts: CommandParts) -> None:
        self._parts = parts
        self._queued: list[tuple[QueuedWork, Span]] = []
        self._owning = False

    @property
    def queued(self) -> tuple[QueuedWork, ...]:
        return tuple(command for command, _ in self._queued)

    def drop_queued(self) -> int:
        dropped = len(self._queued)
        self._queued.clear()
        return dropped

    async def handle(self, command: WorkCommand, command_id: str) -> Disposition:
        """Handle ``command``, or queue it if it starts work while read-only or taking ownership,
        and return which it was. Work left queued by a takeover that stopped early runs first."""
        queueing = self._owning or self._parts.gate.read_only()
        if queueing and isinstance(command, QueuedWork):
            self._check(command)
            self._queued.append((command, current_span()))
            return QUEUED_UNTIL_OWNED
        if self._queued:
            self.taking()
            await self.own(command_id)
        await self._dispatch(command, command_id)
        return HANDLED

    def taking(self) -> None:
        """Keep queueing work, as this orbit is taking ownership of the repository, until
        :meth:`own` has run what's queued or :meth:`taken` says the takeover stopped."""
        self._owning = True

    def taken(self) -> None:
        self._owning = False

    async def own(self, command_id: str) -> None:
        """Run the commands queued, in order, those queued meanwhile included; one that fails is
        reported as an error, and the rest still run. Each leaves the queue as it's run, so those
        not yet run stay queued if this stops early."""
        try:
            while self._queued:
                command, cause = self._queued.pop(0)
                with use_span(cause):
                    await self._run_queued(command, command_id)
        finally:
            self.taken()

    async def _run_queued(self, command: QueuedWork, command_id: str) -> None:
        try:
            await self._dispatch(command, command_id)
            return
        except Exception as exc:
            code, message = command_failure(command, exc)
        await self._parts.events.put(ErrorOccurred(code=code, message=message))

    def _check(self, command: QueuedWork) -> None:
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
            case (
                EditTask()
                | AcceptTask()
                | ApproveScenarios()
                | RetireScenarios()
                | AnswerScenario()
                | RemoveTask()
            ):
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
        if isinstance(command, DecideToolCall):
            self._parts.tool_calls.decide(command)
        else:
            await self._parts.seats.decide(command)

    async def _change_settings(self, command: UpdateSettings | SetPlannerDepth) -> None:
        if isinstance(command, SetPlannerDepth):
            await self._set_planner_depth(command.depth)
        else:
            await self._update_settings(command.settings, command.role)

    async def _update_settings(self, settings: Settings, role: str) -> None:
        problem = f"Role {role!r} has no settings of its own"
        self._parts.seats.seat(role, problem, "the roles with them are")
        self._check_model(role, settings)
        self._parts.settings.update(settings, role)
        await self._parts.events.put(self._parts.settings.changed(role))
        await self._parts.save()

    async def _set_planner_depth(self, depth: PlannerDepth | None) -> None:
        settings = self._parts.settings
        settings.pick_depth(depth)
        await self._parts.events.put(settings.depth_changed())
        self._parts.seats.planner.change_depth(settings.depth_in_effect)
        self._parts.wait.depth_changed()
        await self._parts.save()

    async def _send_message(self, command: SendMessage, command_id: str) -> None:
        problem = f"Agent {command.agent!r} can't be messaged"
        seat = self._parts.seats.seat(command.agent, problem, "the agents you can message are")
        self._check_ready(command.agent)
        decoded = decode_message(command)
        day = self._parts.clock().astimezone(UTC).date()
        files = MessageFiles(decoded, self._parts.desk.agents, command.agent, day)
        await seat.submit(command.text, self._parts.settings.of(command.agent), files)
        self._parts.wait.hear_message(command.agent)
        self._parts.message_heard(self._parts.clock())
        self._parts.events.put_nowait(
            MessageSent(
                command_id=command_id,
                agent=command.agent,
                text=command.text,
                attachments=files.sent,
            )
        )

    def _roles(self) -> Mapping[str, Role]:
        return self._parts.desk.agents.roles

    def _triggers(self) -> Mapping[str, Trigger]:
        return self._parts.desk.agents.triggers

    def _check_model(self, role: str, settings: Settings) -> None:
        check_model(role, settings.model, self._parts.desk.agents.model_aliases(role))
        self._check_capabilities(role, settings)

    def _check_capabilities(self, role: str, settings: Settings) -> None:
        desk = self._parts.desk
        runtime = desk.agents.runtime(role)
        if runtime is None or runtime not in desk.agents.launchers:
            return
        check_settings(role, runtime, settings, desk.agents.launcher(role).capabilities)

    def _check_skills(self, task: TaskSpec) -> None:
        check_task_skills(task.skills, self._parts.desk.agents.skill_library)

    async def _handle_tasks(self, command: AddTask | RunTasks | ReleaseHold) -> None:
        match command:
            case AddTask(task=task):
                check_role_work(self._roles(), task.role, self._parts.refuse_work)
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
        holds = self._holding()
        if not holds.held:
            raise Refused(INVALID, NOT_HELD)
        return holds

    def _holding(self) -> MergeHolds:
        holds = self._parts.holds
        if holds is None:
            raise Refused(INVALID, NOT_HELD)
        return holds

    async def _handle_board(
        self,
        command: EditTask
        | AcceptTask
        | ApproveScenarios
        | RetireScenarios
        | AnswerScenario
        | RemoveTask,
    ) -> None:
        match command:
            case EditTask(task_id=task_id, task=task):
                await self._edit(task_id, task)
            case AcceptTask(task_id=task_id):
                await self._accept(task_id)
            case ApproveScenarios() | RetireScenarios() | AnswerScenario():
                await self._handle_scenarios(command)
            case RemoveTask(task_id=task_id):
                await self._remove(task_id)
            case _:
                assert_never(command)

    async def _handle_scenarios(
        self, command: ApproveScenarios | RetireScenarios | AnswerScenario
    ) -> None:
        match command:
            case ApproveScenarios(scenario_ids=scenario_ids, standing=standing):
                await self._approve_scenarios(scenario_ids, name_approver(standing))
            case RetireScenarios(scenario_ids=scenario_ids):
                await self._retire_scenarios(scenario_ids)
            case AnswerScenario(scenario_id=scenario_id, answer=answer):
                await self._answer_scenario(scenario_id, answer)
            case _:
                assert_never(command)

    async def _approve_scenarios(
        self, scenario_ids: tuple[int, ...], approved_by: ScenarioApprover
    ) -> None:
        scenarios = self._parts.scenarios
        _refuse_scenario(check_approval(scenarios.stored, scenario_ids))
        approve_line = self._parts.approve_line
        step = build_step(self._parts.clock(), APPROVED_STEP, words=approved_by)

        def approve(stored: StoredScenario) -> StoredScenario | ScenarioRefused:
            return take_step_if_changed(stored, approve_line(stored, approved_by), step)

        for scenario_id in scenario_ids:
            held = scenarios.find(scenario_id)
            approved = await scenarios.change(scenario_id, approve)
            _refuse_scenario(approved)
            if isinstance(approved, StoredScenario) and approved != held:
                await self._parts.scenario_approved(approved)

    async def _retire_scenarios(self, scenario_ids: tuple[int, ...]) -> None:
        scenarios = self._parts.scenarios
        _refuse_scenario(check_retirement(scenarios.stored, scenario_ids))
        cancelled: list[TaskState] = []
        try:
            for scenario_id in scenario_ids:
                cancelled.extend(await self._retire_scenario(scenario_id))
        finally:
            for state in cancelled:
                await self._end_cancelled(state)

    async def _retire_scenario(self, scenario_id: int) -> tuple[TaskState, ...]:
        step = build_step(self._parts.clock(), RETIRED_STEP)

        def retire(stored: StoredScenario) -> StoredScenario:
            return take_step_if_changed(stored, retire_scenario(stored), step)

        _refuse_scenario(await self._parts.scenarios.change(scenario_id, retire))
        return await self._parts.scenario_retired(scenario_id)

    async def _answer_scenario(self, scenario_id: int, answer: str) -> None:
        check_role_work(self._roles(), ARBITER, self._parts.refuse_work)
        arbiter = self._roles()[ARBITER]
        _refuse_scenario(await self._parts.answer_scenario(scenario_id, answer, arbiter))

    async def _accept(self, task_id: str) -> None:
        draft = self._parts.tasks.board.find(task_id)
        if draft is not None and draft.status == "draft":
            check_role_work(self._roles(), draft.task.role, self._parts.refuse_work)
            await self._parts.pairs.check_accept(task_id)

        def accept(board: TaskBoard) -> TaskState:
            board.accept(task_id)
            return board.get(task_id)

        state = await self._parts.tasks.change_task(task_id, accept)
        self._parts.lanes.kick_for(state.task.role)
        await self._parts.pairs.note_accepted(task_id)

    async def _edit(self, task_id: str, task: TaskSpec) -> None:
        check_role_work(self._roles(), task.role, self._parts.refuse_work)
        self._check_model(task.role, task.settings)
        self._check_skills(task)
        lane = self._parts.lane

        def edit(board: TaskBoard) -> TaskState:
            board.edit(task_id, task)
            return board.get(task_id)

        state = await self._parts.tasks.change_task(task_id, edit)
        self._parts.lanes.kick_for(state.task.role)
        if lane is not None:
            await lane.edited(state)
            await self._parts.reviews_changed()

    async def _remove(self, task_id: str) -> None:
        state = self._parts.tasks.board.find(task_id)
        await self._parts.tasks.change(lambda board: board.remove(task_id))
        assert state is not None
        await self._end_pending(task_id, lambda lane: lane.removed(task_id, state))
        if state.status == "draft":
            await self._parts.pairs.note_removed(task_id)

    async def _end_cancelled(self, state: TaskState) -> None:
        await self._end_pending(state.id, lambda lane: lane.ended(state))

    async def _end_pending(
        self, task_id: str, tell_lane: Callable[[ReviewLane], Awaitable[None]]
    ) -> None:
        if self._parts.lane is not None:
            await tell_lane(self._parts.lane)
        await self._parts.turns.drop_task(task_id)

    async def _cancel_turn(self, lane: str) -> None:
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
        problem = f"Agent {command.agent!r} has no conversation to reset"
        seat = self._parts.seats.seat(command.agent, problem, "the agents with one are")
        rereads = command.agent == PLANNER and seat.has_conversation
        await seat.reset()
        self._parts.wait.reset(command.agent)
        if rereads:
            await self._parts.events.put(self._parts.settings.depth_changed())

    async def _fire_trigger(self, command: FireTrigger) -> None:
        self._check_trigger(command)
        if not is_exempt_trigger(command.trigger, self._triggers().get(command.trigger)):
            self._check_ready(None)
        if not is_review_trigger(command.trigger):
            await self._raise_manual(command.trigger)
            return
        lane = self._parts.lane
        assert lane is not None
        await lane.fire_review(command.trigger)

    async def _raise_manual(self, name: str) -> None:
        engine = self._parts.triggers
        engine.run(await engine.fire_by_hand(name))

    def _check_ready(self, role: str | None) -> None:
        reason = self._parts.refuse_work(role)
        if reason is not None:
            raise refuse_work(reason)

    def _check_trigger(self, command: FireTrigger) -> None:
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
        sets = self._parts.sets
        if sets is not None and sets.cancel(agent_id):
            return
        if self._parts.cancel_background_test(agent_id):
            return
        agent = self._parts.desk.find(agent_id)
        if agent is None:
            raise Refused(UNKNOWN, f"No running agent {agent_id!r}.")
        self._cancel_work_of(agent)

    def _cancel_work_of(self, agent: Agent) -> None:
        runner = self._parts.lanes.of_role(agent.role)
        seat = self._parts.seats.get(agent.role)
        if runner is not None:
            runner.cancel(agent.task_id)
        elif seat is not None:
            seat.cancel()
        else:
            self._parts.turns.hold()

    def _check_reviews(self, trigger: str) -> None:
        if self._parts.lane is None:
            raise Refused(NOT_CONFIGURED, word_reviews_needed(trigger))


def _refuse_scenario(outcome: StoredScenario | ScenarioRefused | None) -> None:
    if isinstance(outcome, ScenarioRefused):
        raise Refused(INVALID, outcome.reason)
