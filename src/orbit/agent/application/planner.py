import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import (
    AbstractContextManager,
    AsyncExitStack,
    aclosing,
    asynccontextmanager,
    nullcontext,
)
from dataclasses import dataclass
from typing import Any

from orbit.agent.application.agent_trace import AgentProcess
from orbit.agent.application.command_answers import (
    answer_command,
    find_habitat_asking,
    read_command_call,
)
from orbit.agent.application.desk import (
    AgentDesk,
    RunCommands,
    dispatch,
    refuse_arguments,
    report_progress,
)
from orbit.agent.application.planner_trace import turn_ended
from orbit.agent.application.ports import KilledForMemory, Reply, ResumeFailed, Tool, TreeFailed
from orbit.agent.application.role_workspace import RunTask, catch_up_place, place_for
from orbit.agent.application.run_mounts import RunPlace
from orbit.agent.application.scenario_tools import ScenarioProposals
from orbit.agent.application.tasks import IdMaker, Tasks, make_id
from orbit.agent.application.turn_containers import MemoryLineWatch
from orbit.agent.application.turn_deadlines import TurnDeadline
from orbit.agent.domain.agents import Agent
from orbit.agent.domain.appeals import NO_APPEALS
from orbit.agent.domain.autopilot import (
    read_goal_summary,
    refuse_finish_goal,
    word_waiting_work,
)
from orbit.agent.domain.background_tests import read_background_ask
from orbit.agent.domain.board import (
    TaskBoard,
    draft_line,
    draft_text,
    read_draft_move,
    read_task_id,
)
from orbit.agent.domain.command_places import COMMAND_INTERRUPTED
from orbit.agent.domain.consultations import CANCELLED, failed, read_consultation
from orbit.agent.domain.depth_notes import (
    NO_PLANNER_NOTES,
    NOTHING_HEARD,
    DepthNotes,
    PlannerNotes,
    change_depth,
    drop_depth_notes,
    hear_depth,
    place_depth_note,
    restore_depth_notes,
)
from orbit.agent.domain.endings import TurnFailure, timeout_ending
from orbit.agent.domain.machine import append_machine_line
from orbit.agent.domain.mounts import UPLOADS_TARGET, MountsFor, word_stale_checkout
from orbit.agent.domain.pair_proposals import word_pair_proposed
from orbit.agent.domain.refusals import ArgumentsRefused, Refused
from orbit.agent.domain.runtimes import Failure
from orbit.agent.domain.skills import read_proposed_skills
from orbit.agent.domain.suggestions import (
    read_task_suggestion,
    suggested_task,
    suggestion_refusal,
)
from orbit.agent.domain.tools import (
    ANSWER_APPEAL,
    CONSULT,
    EDIT_DRAFT,
    FINISH_GOAL,
    LIST_DRAFTS,
    MOVE_DRAFT,
    PROPOSE_PAIRED_TASK,
    PROPOSE_SCENARIO,
    PROPOSE_TASK,
    READ_DRAFT,
    REMOVE_DRAFT,
    REPORT_PROGRESS,
    REVISE_CONTRACT,
    RUN_BACKGROUND_TESTS,
    RUN_COMMAND,
    mark_container,
    mark_orbit_tool,
)
from orbit.agent.domain.uploads import AttachedPath, move_attached, word_attached_note
from orbit.agent.domain.usage_limits import RuntimeStop, outage_note
from orbit.agent.domain.verification import steps_note
from orbit.execution import ignore_awaited, ignore_change
from orbit.execution.cancelling import cancelling
from orbit.execution.crew import Crew
from orbit.execution.racing import expire_when
from orbit.protocol import (
    AGENT_FAILED,
    CODER,
    PLAN_TASK,
    PLANNER,
    AgentExited,
    AgentStarted,
    AssistantMessage,
    ErrorOccurred,
    Event,
    Notice,
    PlannerDepth,
    Settings,
    TurnEndReason,
    TurnFinished,
    TurnStarted,
    Usage,
)
from orbit.tracing import NoSpan, Span, current_span

Consult = Callable[[str, str, str, Span], Awaitable[Reply]]


async def _no_consultants(asker: str, consultant: str, message: str, cause: Span) -> Reply:
    return Reply(f"The {asker} has no one to consult.", is_error=True)


def resume_failed_note(role: str) -> str:
    return f"Couldn't resume the {role}'s conversation; starting fresh."


RESUME_FAILED_NOTE = resume_failed_note(PLANNER)


@dataclass(frozen=True)
class _LineWatch:
    begin_wait: Callable[[], None]
    end_wait: Callable[[], None]


UNWATCHED_LINE: MemoryLineWatch = _LineWatch(ignore_change, ignore_change)


class PlannerChat:
    def __init__(
        self,
        desk: AgentDesk,
        tasks: Tasks,
        step_names: Callable[[], tuple[str, ...]],
        role: str = PLANNER,
        new_id: IdMaker = make_id,
    ) -> None:
        self._desk = desk
        self._new_id = new_id
        self.consult: Consult = _no_consultants
        self._role = role
        self._tasks = tasks
        self._board = tasks.board
        self._step_names = step_names
        self._agent: Agent | None = None
        self._steps_heard: tuple[str, ...] | None = None
        self._undelivered_notes: list[str] = []
        self._attached: tuple[AttachedPath, ...] = ()
        self._depth_notes = NOTHING_HEARD
        self._saved_conversation: str | None = None
        self._place: RunPlace | None = None
        self._place_cleanup = AsyncExitStack()
        self._usage = Usage()
        self._proposed: list[str] = []
        self._scenario_proposals = ScenarioProposals()
        self._done_summary: str | None = None
        self._last_message = ""
        self._error: str | None = None
        self._runtime_error: str | None = None
        self._turn_span: Span = NoSpan("none")
        self._process: AgentProcess | None = None
        self._commands: RunCommands | None = None
        self._command_lock = asyncio.Lock()
        self._commands_in_flight = Crew()
        self._tools: dict[str, Tool] = {
            PROPOSE_TASK: self._propose_task,
            PROPOSE_SCENARIO: self._propose_scenario,
            REPORT_PROGRESS: self._report_progress,
            CONSULT: self._consult,
            LIST_DRAFTS: self._list_drafts,
            READ_DRAFT: self._read_draft,
            EDIT_DRAFT: self._edit_draft,
            REMOVE_DRAFT: self._remove_draft,
            MOVE_DRAFT: self._move_draft,
            FINISH_GOAL: self._finish_goal,
            RUN_COMMAND: self._run_command,
        }
        if role == PLANNER:
            self._tools[PROPOSE_PAIRED_TASK] = self._propose_paired_task
            self._tools[REVISE_CONTRACT] = self._revise_contract
            self._tools[ANSWER_APPEAL] = self._answer_appeal
            self._tools[RUN_BACKGROUND_TESTS] = self._run_background_tests

    @property
    def agent_id(self) -> str | None:
        return self._agent.id if self._agent else None

    @property
    def conversation_id(self) -> str | None:
        """The handle of the planner's conversation, which may change after each turn."""
        if self._agent is None:
            return self._saved_conversation
        return self._desk.agents.launcher(self._role).conversation(self._agent.id)

    @property
    def runtime(self) -> str:
        return self._desk.agents.roles[self._role].runtime

    @property
    def reply(self) -> str:
        return self._last_message if self._error is None else self._error

    @property
    def proposed(self) -> tuple[str, ...]:
        return tuple(self._proposed)

    @property
    def done(self) -> str | None:
        return self._done_summary

    def interruption(self, reason: TurnEndReason) -> str | None:
        if reason == "cancelled":
            return CANCELLED
        if reason != "error":
            return None
        return failed(self.error, self._failure(), self._word_runtime())

    @property
    def error(self) -> str:
        return self._runtime_error or ""

    def find_stop(self, reason: TurnEndReason) -> RuntimeStop | None:
        failure = self._failure() if reason == "error" else None
        return None if failure is None else RuntimeStop(self.runtime, failure, self._word_runtime())

    def _word_runtime(self) -> str:
        return self._desk.agents.word_runtime(self.runtime)

    def _failure(self) -> Failure | None:
        return self._desk.agents.launcher(self._role).failure(self.error)

    @property
    def started(self) -> bool:
        return self._agent is not None or self._saved_conversation is not None

    def restore(self, conversation_id: str, notes: PlannerNotes = NO_PLANNER_NOTES) -> None:
        """Carry on the saved conversation ``conversation_id`` from the first turn on, which
        starts a fresh one instead if it can't be resumed, still to hear ``notes``."""
        self._saved_conversation = conversation_id
        self._undelivered_notes = [*self._undelivered_notes, *notes.notes]
        if self._role == PLANNER:
            in_effect = self._desk.planner_depth_in_effect()
            self._depth_notes = restore_depth_notes(notes.depth, in_effect)

    @property
    def notes(self) -> tuple[str, ...]:
        return tuple(self._undelivered_notes)

    @property
    def depth_notes(self) -> DepthNotes:
        return self._depth_notes

    def tell(self, note: str) -> None:
        self._undelivered_notes.append(note)

    def change_depth(self, depth: PlannerDepth) -> None:
        changed = change_depth(self._depth_notes, depth)
        self._undelivered_notes = list(
            place_depth_note(self._undelivered_notes, self._depth_notes, changed)
        )
        self._depth_notes = changed

    def model(self, settings: Settings) -> str | None:
        return settings.model or self._desk.agents.roles[self._role].model

    async def answer(
        self, text: str, settings: Settings, attached: tuple[AttachedPath, ...] = ()
    ) -> TurnEndReason:
        """Run a turn of the planner's on ``text``, publishing its events; returns how it ended.

        A cancelled turn ends as cancelled rather than raising, and a failed or timed-out one ends
        in error, unless its TurnFinished is already out, whose reason it returns; a TurnFinished
        saying cancelled, as a runtime reports what a turn it was stopped in spent, keeps the
        failure's error.
        """
        self._usage, self._proposed, self._done_summary = Usage(), [], None
        self._scenario_proposals = ScenarioProposals()
        self._last_message, self._error, self._turn_span = "", None, current_span()
        self._runtime_error, self._attached = None, attached
        reason: TurnEndReason = "cancelled"
        try:
            reason = await self._answer(text, settings)
        finally:
            turn_ended(current_span(), reason, self._usage, len(self._proposed))
        return reason

    async def _answer(self, text: str, settings: Settings) -> TurnEndReason:
        turn_id = self._new_id()
        finished: TurnEndReason | None = None
        agents = self._desk.agents
        role = agents.roles[self._role]
        limit = TurnDeadline(role.timeout_minutes, agents.deadline_clock)
        limit.start()
        try:
            async with expire_when(limit.wait_out()) as deadline:
                async for event in self.run_turn(turn_id, text, settings, limit):
                    finished = await self._publish(event, finished)
        except asyncio.CancelledError:
            return await self._end(turn_id, finished, "cancelled")
        except TimeoutError as exc:
            minutes = role.timeout_minutes
            ending = timeout_ending(deadline.expired(), minutes, f"The {self._role}", exc)
            return await self._fail(turn_id, finished, exc, ending)
        except Exception as exc:
            return await self._fail(turn_id, finished, exc, self._word_failure(exc))
        return finished or "completed"

    def _word_failure(self, failure: Exception) -> TurnFailure:
        if isinstance(failure, KilledForMemory):
            return TurnFailure(AGENT_FAILED, self._desk.word_memory_kill(self.agent_id))
        return TurnFailure(AGENT_FAILED, str(failure))

    async def _publish(self, event: Event, finished: TurnEndReason | None) -> TurnEndReason | None:
        heard = self._heard(event) if isinstance(event, ErrorOccurred) else event
        with self._in_process(event):
            await self._desk.publish(heard)
        if isinstance(event, AssistantMessage):
            self._last_message = event.text
        if isinstance(event, ErrorOccurred):
            self._error, self._runtime_error = self._heard(event).message, event.message
            current_span().error(event.message)
        if not isinstance(event, TurnFinished):
            return finished
        self._usage += event.usage or Usage()
        return event.reason

    def _in_process(self, event: Event) -> AbstractContextManager[object]:
        return nullcontext() if self._process is None else self._process.trace_publishing(event)

    async def _fail(
        self,
        turn_id: str,
        finished: TurnEndReason | None,
        failure: Exception,
        ending: TurnFailure,
    ) -> TurnEndReason:
        message = ending.message
        current_span().error(message, failure)
        error = ErrorOccurred(
            turn_id=turn_id, agent_id=self.agent_id, code=ending.code, message=message
        )
        heard = self._heard(error)
        self._error, self._runtime_error = heard.message, message
        await self._desk.publish(heard)
        return await self._end(turn_id, finished, "error")

    async def _end(
        self, turn_id: str, finished: TurnEndReason | None, reason: TurnEndReason
    ) -> TurnEndReason:
        if finished == "cancelled":
            return reason
        if finished is not None:
            return finished
        await self._desk.publish(
            TurnFinished(turn_id=turn_id, agent_id=self.agent_id, reason=reason)
        )
        return reason

    async def run_turn(
        self,
        turn_id: str,
        prompt: str,
        settings: Settings,
        line: MemoryLineWatch = UNWATCHED_LINE,
    ) -> AsyncIterator[Event]:
        """Tell the planner ``prompt`` and yield what it does, ``line``, if given, told of its
        turns' waits for memory; if it can't resume a saved conversation, the prompt goes to a
        fresh one, with a Notice; a kept checkout that can't be brought up to date is read as it
        was, with a Notice."""
        await self._open()
        stale = await self._catch_up_place()
        if stale is not None:
            yield stale
        async for event in self._resume(turn_id, prompt, settings, line):
            yield event

    async def _resume(
        self, turn_id: str, prompt: str, settings: Settings, line: MemoryLineWatch
    ) -> AsyncIterator[Event]:
        saved, self._saved_conversation = self._saved_conversation, None
        unheard = self._depth_notes
        try:
            async for event in self._converse(turn_id, prompt, settings, line):
                yield event
        except ResumeFailed:
            if saved is None:
                raise
            async for event in self._start_fresh(turn_id, prompt, settings, unheard, line):
                yield event
        except asyncio.CancelledError:
            self._saved_conversation = saved
            raise

    async def _open(self) -> None:
        if self._agent is not None:
            return
        self._agent = self._desk.open(self, self._role, PLAN_TASK)
        if self._saved_conversation is not None:
            self._desk.agents.launcher(self._role).set_conversation(
                self._agent.id, self._saved_conversation
            )
        await self._desk.publish(
            AgentStarted(agent_id=self._agent.id, role=self._role, task_id=PLAN_TASK)
        )

    async def _start_fresh(
        self,
        turn_id: str,
        prompt: str,
        settings: Settings,
        unheard: DepthNotes,
        line: MemoryLineWatch,
    ) -> AsyncIterator[Event]:
        assert self._agent is not None
        self._desk.agents.launcher(self._role).set_conversation(self._agent.id, None)
        self._steps_heard = None
        self._undelivered_notes = list(
            drop_depth_notes(self._undelivered_notes, unheard, self._depth_notes)
        )
        self._depth_notes = NOTHING_HEARD
        yield Notice(message=resume_failed_note(self._role))
        async for event in self._converse(turn_id, prompt, settings, line):
            if not isinstance(event, TurnStarted):
                yield event
            else:
                assert self._process is not None
                self._process.start_turn(event.turn_id)

    async def _converse(
        self, turn_id: str, prompt: str, settings: Settings, line: MemoryLineWatch
    ) -> AsyncIterator[Event]:
        assert self._agent is not None
        place = await self._enter_place()
        role = self._desk.agents.roles[self._role]
        own = Settings(
            model=self.model(settings),
            workspace_level=role.workspace_level,
            web=role.web,
            effort=settings.effort,
        )
        steps, notes = self._step_names(), tuple(self._undelivered_notes)
        self._prompted()
        launch = await self._desk.launch(
            self._agent, self._compose_prompt(prompt, steps, notes, place), own, place.root
        )
        launcher = self._desk.agents.launcher(self._role)
        async with (
            self._enter_commands(own, place),
            self._desk.enter_container(launch, place, turn_id, line) as (contained, container),
        ):
            with self._desk.traced(self._agent, current_span()) as process:
                self._process = process
                conversing = launcher.converse(turn_id, self._desk.give_launch(contained, process))
                try:
                    async with aclosing(
                        self._desk.measure_turn_cpu(conversing, container, process)
                    ) as reports:
                        async for reported in reports:
                            marked = mark_orbit_tool(reported, launcher.orbit_tools)
                            event = mark_container(marked, container)
                            process.saw(event)
                            if isinstance(event, TurnFinished) and event.reason == "completed":
                                self._steps_heard = steps
                                del self._undelivered_notes[: len(notes)]
                            yield event
                finally:
                    self._process = None

    @asynccontextmanager
    async def _enter_commands(self, settings: Settings, place: RunPlace) -> AsyncIterator[None]:
        assert self._agent is not None
        async with self._desk.enter_commands(self._agent, settings, place, None) as commands:
            self._commands = commands
            try:
                yield
            finally:
                self._commands = None
                await self._commands_in_flight.stop()

    def _prompted(self) -> None:
        if self._role == PLANNER:
            self._depth_notes = hear_depth(self._depth_notes, self._desk.planner_depth_in_effect())

    async def _enter_place(self) -> RunPlace:
        """The place the planner's conversation runs in, made on its first turn and kept until
        :meth:`close`; making it raises as :func:`place_for` does, leaving the next turn to try
        again."""
        if self._place is None:
            role = self._desk.agents.roles[self._role]
            mounts_for: MountsFor = (
                "conversational-planner" if self._role == PLANNER else "other-run"
            )
            task = RunTask(self._role, shape="conversation")
            where = place_for(role.workspace, self._desk, mounts_for=mounts_for, task=task)
            self._place = await self._place_cleanup.enter_async_context(where)
        return self._place

    async def _catch_up_place(self) -> Notice | None:
        if self._place is None:
            return None
        workspace = self._desk.agents.roles[self._role].workspace
        try:
            self._place = await catch_up_place(self._desk, workspace, self._place)
        except TreeFailed as exc:
            return Notice(message=word_stale_checkout(self._role, str(exc)))
        return None

    def _compose_prompt(
        self, prompt: str, steps: tuple[str, ...], notes: tuple[str, ...], place: RunPlace
    ) -> str:
        files = (
            self._attached
            if place.uploads is None
            else move_attached(self._attached, UPLOADS_TARGET)
        )
        attached = (word_attached_note(files),) if files else ()
        heard = () if steps == self._steps_heard else (self._word_steps_and_machine(steps),)
        said = (prompt,) if prompt else ()
        waiting = self._word_waiting(place)
        return "\n\n".join((*attached, *heard, *notes, *waiting, *said))

    def _word_waiting(self, place: RunPlace) -> tuple[str, ...]:
        found = (self._board.find(task_id) for task_id in place.waiting)
        waiting = tuple(task for task in found if task is not None)
        return (word_waiting_work(waiting),) if waiting else ()

    def _word_steps_and_machine(self, steps: tuple[str, ...]) -> str:
        return append_machine_line(steps_note(steps), self._desk.agents.machine)

    async def handle(self, tool: str, arguments: dict[str, Any]) -> Reply:
        tools = {**self._tools, **self._desk.tools(self._role, self.agent_id)}
        return await dispatch(self._role, self._grant_tools(), tools, tool, arguments)

    def _grant_tools(self) -> tuple[str, ...]:
        return self._desk.grant_tools(self._desk.agents.roles[self._role], self.agent_id)

    async def _run_command(self, arguments: dict[str, Any]) -> Reply:
        """The answer to a ``run_command`` call, given once the command ends, the turn ends
        first, or :data:`RUN_COMMAND_ANSWER_LIMIT` passes."""
        call = read_command_call(arguments, self._commands)
        if isinstance(call, Reply):
            return call
        asking = find_habitat_asking(self._grant_tools())
        try:
            answer = await self._commands_in_flight.run(
                answer_command(call, asking, self._command_lock)
            )
        except asyncio.CancelledError:
            if cancelling():
                raise
            return Reply(COMMAND_INTERRUPTED, is_error=True)
        return Reply(answer.text, is_error=answer.is_error)

    async def close(self) -> None:
        """End the planner's conversation, removing the place it ran in, if one was made, even
        if ending it fails; its handle stays in :attr:`conversation_id`, to save."""
        workspace, self._place_cleanup, self._place = self._place_cleanup, AsyncExitStack(), None
        async with workspace:
            if self._agent is not None:
                agent, self._saved_conversation = self._agent, self.conversation_id
                self._agent = None
                self._desk.close(agent)
                await self._desk.publish(AgentExited(agent_id=agent.id, reason="finished"))

    async def _propose_task(self, arguments: dict[str, Any]) -> Reply:
        suggestion = read_task_suggestion(arguments)
        if isinstance(suggestion, ArgumentsRefused):
            return refuse_arguments(suggestion)
        skills = read_proposed_skills(arguments, self._desk.agents.skill_library)
        if isinstance(skills, ArgumentsRefused):
            return refuse_arguments(skills)
        roles = self._desk.agents.roles
        refusal = suggestion_refusal(roles)
        if refusal is not None:
            return Reply(refusal, is_error=True)
        title, prompt = suggestion
        task = suggested_task(roles[CODER], title, prompt, skills)
        task_id = await self._tasks.change(lambda board: board.add_draft(task, self._role))
        self._proposed.append(task_id)
        return Reply(f"Added draft task {task_id}; the user will accept or drop it.")

    async def _propose_scenario(self, arguments: dict[str, Any]) -> Reply:
        tasks = [state.id for state in self._board.tasks]
        return await self._scenario_proposals.propose(
            self._desk.scenario_tools, arguments, tasks, self._role, ignore_awaited
        )

    async def _propose_paired_task(self, arguments: dict[str, Any]) -> Reply:
        proposed = await self._desk.pairs.propose(self._role, arguments)
        if isinstance(proposed, ArgumentsRefused):
            return refuse_arguments(proposed)
        self._proposed.append(proposed.this_task)
        return Reply(word_pair_proposed(proposed))

    async def _revise_contract(self, arguments: dict[str, Any]) -> Reply:
        revised = await self._desk.pairs.revise(self._role, arguments)
        if isinstance(revised, ArgumentsRefused):
            return refuse_arguments(revised)
        return Reply(revised)

    async def _answer_appeal(self, arguments: dict[str, Any]) -> Reply:
        answer = self._desk.answer_appeal
        if answer is None:
            return Reply(NO_APPEALS, is_error=True)
        return await answer(arguments)

    async def _finish_goal(self, arguments: dict[str, Any]) -> Reply:
        refusal = refuse_finish_goal(self._role, self._desk.planner_depth_in_effect())
        if refusal is not None:
            return Reply(refusal, is_error=True)
        answer = self._desk.answer_finish_goal()
        if answer.outcome == "refused":
            return Reply(answer.message, is_error=True)
        self._done_summary = read_goal_summary(arguments)
        return Reply(answer.message)

    async def _run_background_tests(self, arguments: dict[str, Any]) -> Reply:
        asked = read_background_ask(arguments)
        answer = self._desk.ask_background_tests(asked.names, asked.length)
        return Reply(answer.message, is_error=answer.outcome == "refused")

    async def _list_drafts(self, arguments: dict[str, Any]) -> Reply:
        drafts = self._tasks.board.drafts_of(self._role)
        return Reply("\n".join(draft_line(state) for state in drafts) or "You have no drafts.")

    async def _read_draft(self, arguments: dict[str, Any]) -> Reply:
        task_id = read_task_id(arguments)
        try:
            state = self._tasks.board.draft_of(task_id, self._role)
        except Refused as exc:
            return Reply(exc.message, is_error=True)
        return Reply(draft_text(state))

    async def _edit_draft(self, arguments: dict[str, Any]) -> Reply:
        task_id = read_task_id(arguments)
        suggestion = read_task_suggestion(arguments)
        if isinstance(suggestion, ArgumentsRefused):
            return refuse_arguments(suggestion)
        task = suggested_task(self._desk.agents.roles[CODER], *suggestion)

        def edit(board: TaskBoard) -> Reply:
            board.edit_draft(task_id, task, self._role)
            return Reply(f"Edited draft task {task_id}.")

        return await self._tasks.change_task(task_id, edit, _refusal)

    async def _remove_draft(self, arguments: dict[str, Any]) -> Reply:
        task_id = read_task_id(arguments)

        def remove(board: TaskBoard) -> Reply | None:
            board.remove_draft(task_id, self._role)
            return None

        refusal = await self._tasks.change(remove, _refusal)
        if refusal is not None:
            return refusal
        await self._desk.pairs.note_removed(task_id)
        return Reply(f"Removed draft task {task_id}.")

    async def _move_draft(self, arguments: dict[str, Any]) -> Reply:
        task_id, before = read_draft_move(arguments)

        def move(board: TaskBoard) -> Reply:
            board.move_draft(task_id, before, self._role)
            if before is None:
                return Reply(f"Moved draft task {task_id} to the end.")
            return Reply(f"Moved draft task {task_id} before {before}.")

        return await self._tasks.change(move, _refusal)

    async def _consult(self, arguments: dict[str, Any]) -> Reply:
        role, message = read_consultation(arguments)
        return await self.consult(self._role, role, message, self._turn_span)

    async def _report_progress(self, arguments: dict[str, Any]) -> Reply:
        assert self._agent is not None
        return await report_progress(self._desk.publish, self._agent.id, PLAN_TASK, arguments)

    def _heard(self, error: ErrorOccurred) -> ErrorOccurred:
        failure = self._desk.agents.launcher(self._role).failure(error.message)
        if failure is None or failure.kind != "api_unavailable":
            return error
        return error.model_copy(update={"message": outage_note(self._role, self._word_runtime())})


async def _refusal(exc: Refused) -> Reply:
    return Reply(exc.message, is_error=True)
