import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import (
    AbstractContextManager,
    ExitStack,
    aclosing,
    asynccontextmanager,
    nullcontext,
    suppress,
)
from dataclasses import dataclass, replace
from typing import Any, Literal, assert_never

from orbit.agent.application.command_answers import (
    answer_command,
    find_habitat_asking,
    read_command_call,
)
from orbit.agent.application.container_steps import StepImages
from orbit.agent.application.desk import (
    AgentDesk,
    OpenAppeal,
    RunCommands,
    dispatch,
    refuse_arguments,
    report_progress,
)
from orbit.agent.application.outcomes import Outcome, ended
from orbit.agent.application.ports import (
    AgentLaunch,
    AttachProof,
    CheckoutFailed,
    HeldNeed,
    HoldNeed,
    JudgeScenario,
    KilledForMemory,
    LaunchPlan,
    OwnProcessNote,
    ProposalTaken,
    Reply,
    ResumeFailed,
    Tool,
    TreeFailed,
)
from orbit.agent.application.run_mounts import RunPlace
from orbit.agent.application.run_window import RunWindow
from orbit.agent.application.scenario_tools import ScenarioProposals, refuse_scenario_call
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.turn_deadlines import TurnDeadline
from orbit.agent.application.verifier import (
    CheckedStep,
    Claim,
    PassRun,
    StepContext,
    StepStart,
    Verifier,
)
from orbit.agent.domain.added_checks import (
    NO_ADDED_CHECKS,
    WorkChecks,
    add_unloadable_note,
    add_unrun_note,
    list_added_steps,
    list_unrun_set_steps,
    word_set_step_unchecked,
)
from orbit.agent.domain.agent_task import (
    FINISHED,
    NO_DISMISSALS,
    NO_FINDINGS,
    NO_PROOFS,
    NO_STEPS,
    NO_SUGGESTIONS,
    NO_VERDICTS,
    STOP,
    AgentTask,
    CallAccepted,
    CallRefused,
    TaskFinish,
    choose_after_memory_kill,
    choose_proof_job,
    choose_self_check,
    choose_task_end,
    find_scenario_check,
    read_give_up_reason,
    word_unknown_step,
)
from orbit.agent.domain.agents import RESUME_AFTER_KILL, Agent, bootstrap_prompt
from orbit.agent.domain.appeals import (
    NO_APPEALS,
    NOTHING_TO_APPEAL,
    Appeal,
    word_appeal_reply,
    word_appeal_wait,
)
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.check_reuse import (
    CheckRun,
    CheckTicket,
    CompletionTicket,
    Reuse,
    ReuseStop,
    is_pass_asked,
    read_check_step,
    read_summary,
)
from orbit.agent.domain.command_places import (
    COMMAND_INTERRUPTED,
    COMMAND_RESTARTED,
    HabitatAsking,
)
from orbit.agent.domain.endings import (
    Ending,
    error,
    explain_unlanded,
    task_ending,
    timeout_ending,
)
from orbit.agent.domain.finding_verdicts import read_verdict
from orbit.agent.domain.habitat_proposals import (
    HabitatProposal,
    ProposalBroke,
    ProposalEnded,
    ProposalFailed,
    ProposalKept,
    ProposalLanded,
    ProposalLandedUnsaved,
    ProposalRefused,
    ProposalVerdict,
    read_habitat_proposal,
    word_invalid_proposal,
)
from orbit.agent.domain.habitat_waits import (
    NEED_INTERRUPTED,
    NEED_RESTARTED,
    NEED_WAIT_LIMIT,
    HabitatNeed,
    MissingTool,
    NeedEnding,
    NeedPaused,
    NeedProven,
    NeedRefused,
    make_tool_need,
    read_habitat_need,
    word_need_proven,
    word_need_refused,
    word_need_reply,
    word_recipe_unset,
    word_recipe_unwritten,
    word_tool_reply,
    word_waiting_reason,
)
from orbit.agent.domain.memory import word_memory_restart
from orbit.agent.domain.merge_pass import read_dismissal, read_review_suggestion
from orbit.agent.domain.proving import (
    ProofAttachment,
    read_cannot_prove,
    read_proof_attachment,
)
from orbit.agent.domain.refusals import ArgumentsRefused, Refused
from orbit.agent.domain.repairs import (
    NO_REPAIRS,
    NOT_REPAIRING,
    REPAIRING_ONLY,
    RepairRequest,
    read_referral,
    read_repair_request,
)
from orbit.agent.domain.reviews import read_finding_report
from orbit.agent.domain.roles import Role
from orbit.agent.domain.scenario_judging import (
    ScenarioJudgement,
    read_judgement,
    refuse_judging,
)
from orbit.agent.domain.scenario_tools import (
    NO_SCENARIO_TOOLS,
    read_scenario_id,
    read_scenario_save,
    refuse_copyless,
)
from orbit.agent.domain.self_check import (
    NO_LISTING,
    TaskWork,
    WorkUnlisted,
    find_lessons,
    word_self_check,
)
from orbit.agent.domain.step_images import (
    StepImage,
    StepsRefused,
    find_environment,
)
from orbit.agent.domain.tools import (
    APPEAL_SPEC,
    ATTACH_PROOF,
    CANNOT_PROVE,
    CHECK_MY_WORK,
    COMPLETE_TASK,
    DISMISS_FINDING,
    GET_TASK,
    GIVE_UP,
    JUDGE_SCENARIO,
    LIST_SCENARIOS,
    NEEDS_HABITAT,
    PROPOSE_HABITAT,
    PROPOSE_SCENARIO,
    READ_SCENARIO,
    REFER_APPEAL,
    REPAIR_PROOF,
    REPORT_FINDING,
    REPORT_PROGRESS,
    RUN_CHECK,
    RUN_COMMAND,
    SAVE_SCENARIO,
    SUGGEST_TASK,
    VERIFY_FINDING,
    choose_prover_job,
    mark_container,
    mark_orbit_tool,
    withhold_prover_tools,
)
from orbit.agent.domain.trees import GitFailed, NotTaken, Tree
from orbit.agent.domain.triggers import trigger_tab
from orbit.agent.domain.unchecked_work import (
    word_steps_unlisted,
    word_unchecked_reply,
    word_unchecked_wait,
)
from orbit.agent.domain.verification import (
    CHECK_INTERRUPTED,
    CHECK_RESTARTED,
    FixTarget,
    Killed,
    StepFailure,
    StepPassed,
    VerificationStep,
    word_not_called_for,
    word_pass_reply,
    word_step_reply,
)
from orbit.execution import ignore_awaited
from orbit.execution.cancelling import cancelling, stop, waited_out
from orbit.execution.crew import Crew
from orbit.execution.racing import Interrupted, expire_when, run_unless
from orbit.protocol import (
    AGENT_FAILED,
    NOT_CONFIGURED,
    SCENARIO_WRITER,
    AgentContainer,
    AgentExited,
    AgentExitReason,
    AgentStarted,
    ErrorOccurred,
    Event,
    Notice,
    TaskGaveUp,
    TurnFinished,
    Usage,
)
from orbit.protocol.habitats import HABITAT_NOT_READY, word_work_refusal
from orbit.tracing import AttributeKey, Span, SpanEventName, current_span

Wake = Literal["gave_up", "proposed", "habitat", "unproven", "proven", "appealed", "judged"]

StartTurn = Callable[[AgentLaunch], AsyncIterator[Event]]

RunEnding = Literal["running", "ending"]

type _NeedRun = tuple[RunCommands, Verifier]


@dataclass(frozen=True)
class _Claim:
    answer: asyncio.Future[Reply]
    request: Span
    ticket: CompletionTicket
    turn: int


class _Restarted(Exception):
    pass


@dataclass(frozen=True)
class _Proposed:
    answer: asyncio.Future[Reply]
    proposal: HabitatProposal


@dataclass(frozen=True)
class _NotCalledFor:
    pass


@dataclass(frozen=True)
class _VisibleSteps:
    steps: tuple[VerificationStep, ...]
    work: WorkChecks


def _word_unknown_check(name: str, names: tuple[str, ...], work: WorkChecks) -> str:
    if name in list_unrun_set_steps(work):
        return word_set_step_unchecked(name)
    return word_unknown_step(names)


def _check_run(step: VerificationStep, checked: CheckedStep, image: StepImage) -> CheckRun:
    return CheckRun(
        step=step.name,
        command=step.command,
        result="passed" if isinstance(checked.outcome, StepPassed) else "failed",
        tree_before=checked.tree_before,
        tree_after=checked.tree_after,
        environment=find_environment(image),
        scope=checked.scope,
    )


@dataclass(frozen=True)
class _Exit:
    reason: AgentExitReason


async def _wait_out_need(commands: RunCommands) -> None:
    await commands.sleep(NEED_WAIT_LIMIT)


def _answer(claim: asyncio.Future[Reply] | None, reply: Reply) -> None:
    if claim is not None and not claim.done():
        claim.set_result(reply)


def _cancel(claim: asyncio.Future[Reply] | None) -> None:
    _answer(claim, Reply("The task was cancelled.", is_error=True))


def _fail(claim: asyncio.Future[Reply] | None, exc: BaseException) -> None:
    if isinstance(exc, asyncio.CancelledError):
        _cancel(claim)
    else:
        _answer(claim, Reply(f"Orbit couldn't check your work: {exc}", is_error=True))


class AgentRun:
    """One agent working on a task, from launch until it exits; its check runs, fixes asked and
    giving up are recorded on the span current as it's made."""

    def __init__(
        self,
        task_id: str,
        tasks: Tasks,
        verifier: Verifier | None,
        desk: AgentDesk,
        fixing: FixTarget | None = None,
    ) -> None:
        self._task_id = task_id
        self._fixing = fixing
        self._tasks = tasks
        self._board = tasks.board
        self._verifier = verifier
        self._desk = desk
        self._span = current_span()
        self._process_span = self._span
        self._check_runs = 0
        self._run_window = RunWindow()
        self._publish = self._noting
        self._first_error: str | None = None
        self._give_up_reason = ""
        self._proposal: HabitatProposal | None = None
        self._unlanded_ending: Ending | None = None
        self._habitat_need: HabitatNeed | None = None
        self._appeal: Appeal | None = None
        self._unchecked: str | None = None
        self._scenario_proposals = ScenarioProposals()
        state = self._board.get(task_id)
        self._role: Role | None = desk.agents.roles.get(state.task.role)
        minutes = None if self._role is None else self._role.timeout_minutes
        self._deadline = TurnDeadline(minutes, desk.agents.deadline_clock)
        self._job = choose_prover_job(state)
        withheld = withhold_prover_tools(self._job)
        offered = () if self._role is None else self._role.granted_tools
        granted = tuple(tool for tool in offered if tool not in withheld)
        finish = TaskFinish(
            choose_task_end(granted), choose_self_check(granted), choose_proof_job(granted)
        )
        self._work = AgentTask(state.task, desk.agents.limits, finish)
        self._tab = trigger_tab(desk.agents.triggers, state.origin, state.task.role)
        self._stream_task: asyncio.Task[None] | None = None
        self._inbox: asyncio.Queue[_Claim | _Proposed | _Exit | Wake] = asyncio.Queue()
        self._step_lock = asyncio.Lock()
        self._checks_in_flight = Crew()
        self._turn = 0
        self._failure: StepFailure | None = None
        self._fix_asked: str | None = None
        self._always_killed: Killed | None = None
        self._tree_at_start: Tree = NotTaken()
        self._tree_at_last_failure: Tree = NotTaken()
        self._agent: Agent | None = None
        self._root = desk.agents.root
        self._place = RunPlace(self._root, self._root, ())
        self._image: StepImage = StepsRefused(word_work_refusal(HABITAT_NOT_READY))
        self._commands: RunCommands | None = None
        self._held_images = ExitStack()
        self._ending: RunEnding = "running"
        self._tools: dict[str, Tool] = {
            GET_TASK: self._get_task,
            COMPLETE_TASK: self._complete_task,
            RUN_CHECK: self._run_check,
            RUN_COMMAND: self._run_command,
            CHECK_MY_WORK: self._check_my_work,
            REPORT_PROGRESS: self._report_progress,
            GIVE_UP: self._give_up,
            SUGGEST_TASK: self._suggest_task,
            REPORT_FINDING: self._report_finding,
            DISMISS_FINDING: self._dismiss_finding,
            VERIFY_FINDING: self._verify_finding,
            CANNOT_PROVE: self._report_unproven,
            ATTACH_PROOF: self._attach_proof,
            REPAIR_PROOF: self._repair_proof,
            REFER_APPEAL: self._refer_appeal,
            PROPOSE_HABITAT: self._propose_habitat,
            NEEDS_HABITAT: self._ask_habitat,
            APPEAL_SPEC: self._ask_for_appeal,
            PROPOSE_SCENARIO: self._propose_scenario,
            SAVE_SCENARIO: self._save_scenario,
            LIST_SCENARIOS: self._list_scenarios,
            READ_SCENARIO: self._read_scenario,
            JUDGE_SCENARIO: self._judge_scenario,
        }

    @property
    def agent(self) -> Agent:
        assert self._agent is not None
        return self._agent

    @property
    def role(self) -> Role:
        assert self._role is not None
        return self._role

    @property
    def proposal(self) -> HabitatProposal | None:
        return self._proposal

    def replace_prompt(self, prompt: str) -> None:
        task = self._work.task.model_copy(update={"prompt": prompt})
        self._work = AgentTask(task, self._work.limits, self._work.finish)

    async def run(
        self,
        before: Tree,
        root: str,
        within: Span | None = None,
        *,
        place: RunPlace,
    ) -> Outcome:
        self._place = place
        self._tree_at_start = before
        if within is not None:
            self._process_span = within
        task = self._work.task
        if self._role is None:
            message = f"No role named {task.role!r}."
            await self._publish(ErrorOccurred(code=NOT_CONFIGURED, message=message))
            return ended("error", error(message))
        self._root = root
        if self._verifier is not None:
            self._image = await self._choose_image(self._verifier.images, root, place)
        with self._held_images:
            self._held_images.enter_context(self._hold_image())
            self._agent = self._desk.open(self, task.role, self._task_id, task.skills, self._tab)
            try:
                async with self._enter_commands(place):
                    try:
                        await self._see_through(before)
                    finally:
                        self._desk.close(self.agent)
                        self._drain()
                        self._ending = "ending"
                        await self._end_checks()
            finally:
                await self._desk.remove_run_conversation(self.agent)
        return self._make_outcome()

    async def _choose_image(self, images: StepImages, root: str, place: RunPlace) -> StepImage:
        if self._role is not None and self._role.workspace == "worktree":
            return await images.choose_work_check_image(root, place.binds)
        return images.choose_check_image(place.binds)

    @asynccontextmanager
    async def _enter_commands(self, place: RunPlace) -> AsyncIterator[None]:
        settings = self._work.task.settings
        image = None if self._verifier is None else self._image
        async with self._desk.enter_commands(self.agent, settings, place, image) as commands:
            self._commands = commands
            try:
                yield
            finally:
                self._commands = None

    def _hold_image(self) -> AbstractContextManager[None]:
        if self._verifier is None:
            return nullcontext()
        return self._verifier.images.hold_image(self._image)

    def _make_outcome(self) -> Outcome:
        status, ending = task_ending(
            self._work.phase,
            self._always_killed or self._failure,
            self._give_up_reason,
            self._first_error,
        )
        reason, detail = self._unlanded_ending or self._word_waiting() or ending
        summaries = tuple(self._work.summaries)
        appeal = None if self._appeal is None else self._appeal.id
        return Outcome(
            status,
            self._failure,
            summaries,
            reason,
            detail,
            self._habitat_need,
            appeal,
            self._unchecked,
        )

    def _word_waiting(self) -> Ending | None:
        if self._appeal is not None:
            return word_appeal_wait(self._appeal), ""
        if self._unchecked is not None:
            return word_unchecked_wait(self._unchecked)
        return None if self._habitat_need is None else word_waiting_reason(self._habitat_need)

    async def _noting(self, event: Event) -> None:
        if isinstance(event, ErrorOccurred) and self._first_error is None:
            self._first_error = event.message
        await self._desk.publish(event)

    async def _see_through(self, before: Tree) -> None:
        self._deadline.start()
        stream = self._stream_task = await self._launch()
        try:
            await self._serve_in_time(before)
            if self._work.phase in FINISHED:
                await self._await_exit(stream)
        finally:
            await stop(stream)

    async def _launch(self) -> asyncio.Task[None]:
        await self._desk.url()
        role = self._work.task.role
        agent = self.agent
        started = AgentStarted(agent_id=agent.id, role=role, task_id=self._task_id, tab=agent.tab)
        await self._publish(started)
        return asyncio.create_task(self._stream())

    async def _serve_in_time(self, before: Tree) -> None:
        minutes = self.role.timeout_minutes
        try:
            async with expire_when(self._deadline.wait_out()) as deadline:
                await self._serve(before)
        except TimeoutError as exc:
            failure = timeout_ending(deadline.expired(), minutes, self.agent.id, exc)
            await self._publish(
                ErrorOccurred(agent_id=self.agent.id, code=failure.code, message=failure.message)
            )

    async def handle(self, tool: str, arguments: dict[str, Any]) -> Reply:
        name = self._work.task.role
        tools = {**self._tools, **self._desk.tools(name, self.agent.id)}
        granted = (*self.role.granted_tools, *self._desk.grant_launch_tools(self.agent.id))
        await self._run_window.see_orbit_call()
        return await dispatch(name, granted, tools, tool, arguments)

    def start_turn(self, container_id: str) -> OwnProcessNote:
        return self._run_window.start_turn(self._desk.agents.container_scanner(container_id))

    async def _stream(self) -> None:
        reason: AgentExitReason = "crashed"
        try:
            reason = await self._follow()
        except asyncio.CancelledError:
            reason = "killed"
            raise
        except KilledForMemory:
            await self._fail_stream(self._desk.word_memory_kill(self.agent.id))
        except ResumeFailed as exc:
            await self._fail_stream(self._desk.word_resume_failure(self.agent.id, str(exc)))
        except Exception as exc:
            await self._fail_stream(str(exc))
        finally:
            await self._publish(AgentExited(agent_id=self.agent.id, reason=reason))
            self._inbox.put_nowait(_Exit(reason))

    async def _fail_stream(self, message: str) -> None:
        await self._publish(
            ErrorOccurred(agent_id=self.agent.id, code=AGENT_FAILED, message=message)
        )

    async def _follow(self) -> AgentExitReason:
        launch = await self._desk.launch(
            self.agent, bootstrap_prompt(self.agent), self._work.task.settings, self._root
        )
        launcher = self._desk.agents.launcher(self.agent.role)
        return await self._follow_from(launch, launcher.run_agent)

    async def _follow_from(self, launch: LaunchPlan, start: StartTurn) -> AgentExitReason:
        """Follow the agent's turn begun by ``start``, resuming it if it's killed for memory while
        its task is unfinished and the run has restarts left; raises :class:`KilledForMemory`
        otherwise."""
        try:
            return await self._follow_turn(launch, start)
        except KilledForMemory:
            if choose_after_memory_kill(self._work.phase, self._turn + 1) == "fail":
                raise
        await self._restart()
        launcher = self._desk.agents.launcher(self.agent.role)
        resumed = replace(launch, prompt=RESUME_AFTER_KILL)
        return await self._follow_from(resumed, launcher.resume_agent)

    async def _restart(self) -> None:
        """Stop the checks the killed agent was waiting for, their held calls answered, so
        nothing changes its files once its turn starts again."""
        self._turn += 1
        await self._checks_in_flight.stop()
        await self._publish(Notice(message=word_memory_restart(self.agent.id)))

    async def _follow_turn(self, launch: LaunchPlan, start: StartTurn) -> AgentExitReason:
        """Run the agent's process in a container of its own, removed once the process ends,
        however it ends."""
        async with self._desk.enter_container(
            launch, self._place, self.agent.id, self._deadline
        ) as (
            contained,
            container,
        ):
            note = self.start_turn(container.container_id)
            noting = replace(contained, note_own_process=note)
            return await self._follow_launched(start, noting, container)

    async def _follow_launched(
        self, start: StartTurn, launch: AgentLaunch, container: AgentContainer
    ) -> AgentExitReason:
        launcher = self._desk.agents.launcher(self.agent.role)
        with self._desk.traced(self.agent, self._process_span) as process:
            started = start(self._desk.give_launch(launch, process))
            async with aclosing(self._desk.measure_turn_cpu(started, container, process)) as events:
                async for reported in events:
                    marked = mark_orbit_tool(reported, launcher.orbit_tools)
                    event = mark_container(marked, container)
                    process.saw(event)
                    self._run_window.see(event, launcher.read_only_tools)
                    with process.trace_publishing(event):
                        await self._publish(event)
                    if isinstance(event, TurnFinished) and event.usage is not None:
                        await self._count(event.usage)
        return process.reason

    async def _count(self, usage: Usage) -> None:
        await self._tasks.add_usage(self._task_id, usage, self._uncounted)

    async def _uncounted(self, error: Refused) -> None:
        await self._tasks.changed_elsewhere()

    async def _await_exit(self, stream: asyncio.Task[None]) -> None:
        with suppress(TimeoutError):
            await asyncio.wait_for(asyncio.shield(stream), self._desk.agents.exit_grace)

    async def _serve(self, before: Tree) -> None:
        while self._work.phase not in FINISHED:
            item = await self._inbox.get()
            if isinstance(item, _Exit):
                await self._exited(before, item.reason)
                return
            if isinstance(item, _Claim):
                await self._verify_claim(before, item)
            if isinstance(item, _Proposed):
                await self._take_proposal(item)

    async def _end_checks(self) -> None:
        await self._checks_in_flight.close()

    def _drain(self) -> None:
        while not self._inbox.empty():
            item = self._inbox.get_nowait()
            if isinstance(item, _Claim | _Proposed):
                _cancel(item.answer)
            if isinstance(item, _Proposed):
                self._work.drop_proposal()
                self._proposal = None

    async def _exited(self, before: Tree, reason: AgentExitReason) -> None:
        match self._work.exited(reason):
            case "verify":
                await self._verify_exit(before)
            case "unfetched":
                message = f"{self.agent.id} exited without calling get_task."
                await self._publish(
                    ErrorOccurred(agent_id=self.agent.id, code=AGENT_FAILED, message=message)
                )
            case "crashed" | "settled" | "unproposed":
                pass
            case unexpected:
                assert_never(unexpected)

    async def _verify_exit(self, before: Tree) -> None:
        if await self._unchanged_since_failure():
            assert self._verifier is not None and self._failure is not None
            await self._verifier.skip_unchanged(self._task_id)
            self._work.failed(self._failure.step, self._failure.reason)
        else:
            await self._verify(before, None)

    async def _unchanged_since_failure(self) -> bool:
        match self._tree_at_last_failure:
            case str() as tree:
                assert self._verifier is not None
                return await self._verifier.write_tree(self._root) == tree
            case GitFailed() | NotTaken():
                return False
            case _:
                assert_never(self._tree_at_last_failure)

    async def _verify_claim(self, before: Tree, claim: _Claim) -> None:
        """Verify ``claim``, unless the agent that made it was restarted first, or meanwhile;
        then stop, the claim taken back and its call answered."""
        is_current = claim.turn == self._turn
        if not (is_current and await self._verify_unless_restarted(before, claim)):
            await self._take_back(claim)

    async def _verify_unless_restarted(self, before: Tree, claim: _Claim) -> bool:
        """Whether ``claim`` was verified, rather than stopped as its agent restarted."""
        try:
            await self._verify(before, claim)
        except _Restarted:
            return False
        return True

    async def _take_back(self, claim: _Claim) -> None:
        _answer(claim.answer, Reply(self._work.drop_claim(), is_error=True))
        await self._tasks.change_task(self._task_id, self._set_running)

    def _set_running(self, board: TaskBoard) -> None:
        board.set_status(self._task_id, "running", self._tasks.now())

    async def _verify(self, before: Tree, claim: _Claim | None) -> None:
        """Verify the agent's work, as ``claim`` asks or as it exited; raises :class:`_Restarted`,
        ``claim`` unanswered, when the agent is restarted meanwhile before a fix was asked of it."""
        answer = None if claim is None else claim.answer
        turn = self._turn
        self._fix_asked = None
        try:
            reply = await self._checks_in_flight.run(self._judge(before, claim))
        except asyncio.CancelledError as cancelled:
            if cancelling() or turn == self._turn:
                _fail(answer, cancelled)
                raise
            reply = self._find_fix_asked()
        except BaseException as exc:
            _fail(answer, exc)
            raise
        _answer(answer, Reply(reply))

    def _find_fix_asked(self) -> str:
        if self._fix_asked is None:
            raise _Restarted from None
        return self._fix_asked

    def _keep_unchecked(self, failure: CheckoutFailed) -> str:
        self._unchecked = str(failure)
        self._span.event(
            SpanEventName.WORK_UNCHECKED, {AttributeKey.ERROR_MESSAGE: self._unchecked}
        )
        return self._work.keep_unchecked(word_unchecked_reply(self._unchecked))

    async def _judge(self, before: Tree, claim: _Claim | None) -> str:
        reuse = await self._find_reuse(claim)
        request = None if claim is None else claim.request
        try:
            work = await self._read_work_checks()
            failure = await self._check(before, request, reuse, work)
        except CheckoutFailed as exc:
            return self._keep_unchecked(exc)
        reply = self._work.passed() if failure is None else await self._failed(failure, work)
        return add_unrun_note(reply, work)

    async def _read_work_checks(self) -> WorkChecks:
        verifier = self._verifier
        if verifier is None or not self.role.verify or self.role.workspace != "worktree":
            return NO_ADDED_CHECKS
        return await verifier.read_work_checks(self._root)

    async def _check(
        self,
        before: Tree,
        request: Span | None,
        reuse: Reuse | ReuseStop | None,
        work: WorkChecks,
    ) -> StepFailure | Killed | MissingTool | None:
        if self._verifier is None or not self.role.verify:
            return None
        proofs = await self._desk.collect_carried_proofs(self._task_id)
        agreed = self._desk.agreed_changes(self._task_id)
        claim = Claim(
            StepContext(request, self._image),
            reuse,
            proofs,
            self._desk.agents.spec_folder,
            agreed,
            work,
        )
        async with self._step_lock:
            return await self._verifier.check(
                self._task_id, before, self._root, claim, self._fixing
            )

    async def _find_reuse(self, claim: _Claim | None) -> Reuse | ReuseStop | None:
        checks = self._verifier is not None and self.role.verify
        if claim is None or not checks:
            return None
        return await self._run_window.find_reuse(claim.ticket, find_environment(self._image))

    async def _failed(self, failure: StepFailure | Killed | MissingTool, work: WorkChecks) -> str:
        match failure:
            case Killed():
                return self._end_killed(failure)
            case MissingTool() if NEEDS_HABITAT in self._desk.grant_tools(self.role):
                return self._end_lacking(failure)
            case MissingTool(step=step, output=output):
                return await self._ask_fix(StepFailure(step, output), work)
            case _:
                return await self._ask_fix(failure, work)

    async def _ask_fix(self, failure: StepFailure, work: WorkChecks) -> str:
        can_check = self.role.runs_checks and failure.step in await self._list_visible_steps(work)
        reply = self._work.failed(failure.step, failure.reason, can_check=can_check)
        self._failure = failure
        if self._work.phase == "working":
            assert self._verifier is not None
            self._span.set_attributes({AttributeKey.FIX_ATTEMPTS: self._work.attempt})
            self._fix_asked = reply
            await self._record_fix(self._verifier)
        return reply

    async def _record_fix(self, verifier: Verifier) -> None:
        """Note the tree the fix was asked of and the board's attempt; stopped meanwhile, the
        tree is left untaken, but the board still counts the attempt before this is cancelled."""
        self._tree_at_last_failure = NotTaken()
        try:
            self._tree_at_last_failure = await verifier.write_tree(self._root)
        finally:
            await waited_out(self._tasks.change_task(self._task_id, self._retry))

    def _end_lacking(self, missing: MissingTool) -> str:
        self._habitat_need = make_tool_need(missing)
        self._span.event(SpanEventName.HABITAT_NEEDED)
        return self._work.wait_for_tool(word_tool_reply(missing))

    def _end_killed(self, killed: Killed) -> str:
        self._always_killed = killed
        self._failure = None
        return self._work.fail_killed(killed.step)

    def _retry(self, board: TaskBoard) -> None:
        board.set_attempt(self._task_id, self._work.attempt, self._work.limits.max_attempts)
        board.set_status(self._task_id, "running", self._tasks.now())

    async def _list_visible_steps(self, work: WorkChecks) -> tuple[VerificationStep, ...]:
        if self._verifier is None or not self.role.verify:
            return ()
        proofs = await self._desk.collect_carried_proofs(self._task_id)
        return await self._verifier.list_steps(self._task_id, proofs, list_added_steps(work))

    async def _find_visible_steps(self) -> _VisibleSteps:
        """The steps visible now, with the checks the work adds; raises
        :class:`CheckoutFailed` when git can't tell what the work changed."""
        work = await self._read_work_checks()
        return _VisibleSteps(await self._list_visible_steps(work), work)

    async def _get_task(self, arguments: dict[str, Any]) -> Reply:
        await self._run_window.take_baseline()
        try:
            visible = await self._find_visible_steps()
        except CheckoutFailed as exc:
            return Reply(word_steps_unlisted(str(exc)), is_error=True)
        steps = list(dict.fromkeys(step.name for step in visible.steps))
        pairing = self._desk.find_pairing(self.agent.id)
        carried = tuple(
            stored.proof for stored in await self._desk.collect_carried_proofs(self._task_id)
        )
        scenarios = find_scenario_check(self._desk.held_scenarios(), self._task_id)
        return Reply(self._work.get_task(steps, self.role.runs_checks, pairing, carried, scenarios))

    async def _complete_task(self, arguments: dict[str, Any]) -> Reply:
        """The answer to a ``complete_task`` call; the claim is verified even if the agent
        disconnects and the call is cancelled."""
        summary = read_summary(arguments)
        ticket = self._run_window.admit_completion(summary)
        refusal = self._desk.completion_refusal(self._task_id)
        if refusal is not None:
            return Reply(refusal, is_error=True)
        claim = self._work.claim_done(summary or "")
        if not claim.verify:
            return Reply(claim.reply or "", is_error=True)
        answer: asyncio.Future[Reply] = asyncio.get_running_loop().create_future()
        self._inbox.put_nowait(_Claim(answer, current_span(), ticket, self._turn))
        return await asyncio.shield(answer)

    async def _run_check(self, arguments: dict[str, Any]) -> Reply:
        step_name = read_check_step(arguments)
        ticket = self._run_window.admit_check(step_name)
        visible = await self._find_ticketed_steps(ticket)
        if isinstance(visible, Reply):
            return visible
        steps = {step.name: step for step in visible.steps}
        asks_pass = is_pass_asked(arguments)
        refusal = self._refuse_check_request(None if asks_pass else step_name, steps, visible.work)
        if refusal is not None:
            return self._refuse_check(ticket, refusal)
        self._check_runs += 1
        self._span.set_attributes({AttributeKey.CHECK_RUNS: self._check_runs})
        if asks_pass:
            return await self._answer_pass(ticket, visible.work)
        return await self._checked(steps[step_name], ticket, visible.work)

    async def _find_ticketed_steps(self, ticket: CheckTicket) -> _VisibleSteps | Reply:
        """The steps visible to the ``run_check`` call with ``ticket``, or its refusal naming git's
        failure when git can't tell what the work changed; ``ticket`` is retired when they can't
        be listed or listing them is cancelled."""
        try:
            return await self._find_visible_steps()
        except CheckoutFailed as exc:
            return self._refuse_check(ticket, word_steps_unlisted(str(exc)))
        except BaseException:
            self._run_window.retire(ticket)
            raise

    async def _check_my_work(self, arguments: dict[str, Any]) -> Reply:
        lessons = find_lessons(self._desk.agents.skill_library)
        return Reply(word_self_check(lessons, await self._list_work()))

    async def _list_work(self) -> TaskWork:
        if self._verifier is None:
            return WorkUnlisted(NO_LISTING)
        return await self._verifier.list_work(self._root, self._tree_at_start)

    def _refuse_check_request(
        self, step_name: str | None, steps: dict[str, VerificationStep], work: WorkChecks
    ) -> str | None:
        if not steps:
            return NO_STEPS
        if step_name is not None and step_name not in steps:
            return _word_unknown_check(step_name, tuple(steps), work)
        return self._work.request_check()

    async def _answer_pass(self, ticket: CheckTicket, work: WorkChecks) -> Reply:
        """The result of running every step verification would pick now, in order, up to the
        first that doesn't pass; ``ticket`` takes every run made, or is retired if the pass is
        stopped."""
        turn = self._turn
        try:
            passed = await self._checks_in_flight.run(self._run_pass(current_span(), work))
        except asyncio.CancelledError as cancelled:
            return self._answer_interrupted(ticket, cancelled, turn)
        runs = tuple(
            _check_run(step, checked, self._image)
            for step, checked in zip(passed.steps, passed.checked, strict=False)
        )
        self._run_window.record_pass(ticket, runs)
        return Reply(add_unloadable_note(word_pass_reply(passed.steps, passed.outcomes), work))

    async def _run_pass(self, request: Span, work: WorkChecks) -> PassRun:
        assert self._verifier is not None
        async with self._step_lock:
            now = await self._verifier.write_tree(self._root)
            return await self._verifier.run_pass(
                self._task_id,
                self._root,
                (self._tree_at_start, now),
                self._fixing,
                Claim(
                    StepContext(request, self._image),
                    proofs=await self._desk.collect_carried_proofs(self._task_id),
                    work_checks=work,
                ),
            )

    async def _checked(
        self, step: VerificationStep, ticket: CheckTicket, work: WorkChecks
    ) -> Reply:
        """The result of running ``step``, in a task the run stops if it ends first, noting when
        the ``work``'s config doesn't load."""
        turn = self._turn
        try:
            checked = await self._checks_in_flight.run(self._run_one(step, current_span()))
        except asyncio.CancelledError as cancelled:
            return self._answer_interrupted(ticket, cancelled, turn)
        if isinstance(checked, _NotCalledFor):
            self._run_window.retire(ticket)
            return Reply(word_not_called_for(step))
        self._run_window.record(ticket, _check_run(step, checked, self._image))
        return Reply(add_unloadable_note(word_step_reply(step, checked.outcome), work))

    def _answer_interrupted(
        self, ticket: CheckTicket, cancelled: asyncio.CancelledError, turn: int
    ) -> Reply:
        """Retire ``ticket`` of a check ``cancelled`` stopped, asked in ``turn``, re-raising it
        when orbit caused it, else answering that the agent was restarted or the run ended
        first."""
        if cancelling():
            self._run_window.retire(ticket)
            raise cancelled
        return self._refuse_check(
            ticket, CHECK_INTERRUPTED if turn == self._turn else CHECK_RESTARTED
        )

    def _refuse_check(self, ticket: CheckTicket, message: str) -> Reply:
        self._run_window.retire(ticket)
        return Reply(message, is_error=True)

    async def _run_one(self, step: VerificationStep, request: Span) -> CheckedStep | _NotCalledFor:
        assert self._verifier is not None
        async with self._step_lock:
            before = await self._verifier.write_tree(self._root)
            trees = (self._tree_at_start, before)
            if not await self._verifier.is_called_for(
                step, self._task_id, self._root, trees, self._fixing
            ):
                return _NotCalledFor()
            changed_since = self._verifier.find_changed_since(
                step, self._task_id, trees, self._fixing
            )
            return await self._verifier.run_from(
                step,
                self._root,
                self._task_id,
                StepStart(before, changed_since),
                StepContext(request, self._image),
            )

    async def _run_command(self, arguments: dict[str, Any]) -> Reply:
        """The answer to a ``run_command`` call, given once the command ends, the run ends or its
        agent restarts first, or :data:`RUN_COMMAND_ANSWER_LIMIT` passes."""
        call = read_command_call(arguments, self._commands)
        if isinstance(call, Reply):
            return call
        turn = self._turn
        try:
            answer = await self._checks_in_flight.run(
                answer_command(call, self._find_habitat_asking(), self._step_lock)
            )
        except asyncio.CancelledError:
            if cancelling():
                raise
            stopped = COMMAND_INTERRUPTED if turn == self._turn else COMMAND_RESTARTED
            return Reply(stopped, is_error=True)
        return Reply(answer.text, is_error=answer.is_error)

    def _find_habitat_asking(self) -> HabitatAsking:
        return find_habitat_asking(self._desk.grant_tools(self.role, self.agent.id))

    async def _report_progress(self, arguments: dict[str, Any]) -> Reply:
        return await report_progress(self._publish, self.agent.id, self._task_id, arguments)

    async def _suggest_task(self, arguments: dict[str, Any]) -> Reply:
        if self._desk.suggest is None:
            return Reply(NO_SUGGESTIONS, is_error=True)
        suggestion = read_review_suggestion(arguments)
        if isinstance(suggestion, ArgumentsRefused):
            return refuse_arguments(suggestion)
        return await self._desk.suggest(self._task_id, suggestion)

    async def _report_finding(self, arguments: dict[str, Any]) -> Reply:
        if self._desk.report_finding is None:
            return Reply(NO_FINDINGS, is_error=True)
        report = read_finding_report(arguments)
        if isinstance(report, ArgumentsRefused):
            return refuse_arguments(report)
        return await self._desk.report_finding(self._task_id, report)

    async def _dismiss_finding(self, arguments: dict[str, Any]) -> Reply:
        if self._desk.dismiss_finding is None:
            return Reply(NO_DISMISSALS, is_error=True)
        dismissed = read_dismissal(arguments)
        if isinstance(dismissed, ArgumentsRefused):
            return refuse_arguments(dismissed)
        return await self._desk.dismiss_finding(self._task_id, dismissed)

    async def _verify_finding(self, arguments: dict[str, Any]) -> Reply:
        if self._desk.verify_finding is None:
            return Reply(NO_VERDICTS, is_error=True)
        verdict = read_verdict(arguments)
        if isinstance(verdict, ArgumentsRefused):
            return refuse_arguments(verdict)
        return await self._desk.verify_finding(self._task_id, verdict)

    async def _report_unproven(self, arguments: dict[str, Any]) -> Reply:
        if self._job == "repair":
            return Reply(REPAIRING_ONLY, is_error=True)
        unproven = read_cannot_prove(arguments)
        if isinstance(unproven, ArgumentsRefused):
            return refuse_arguments(unproven)
        if self._desk.cannot_prove is None:
            return Reply(NO_PROOFS, is_error=True)
        refusal = self._work.refuse_unproven()
        if refusal is not None:
            return Reply(refusal, is_error=True)
        reply = await self._desk.cannot_prove(self._task_id, unproven)
        if reply.is_error:
            return reply
        return self._end_unproven(reply.text)

    def _end_unproven(self, reply: str) -> Reply:
        match self._work.end_unproven(reply):
            case CallRefused(text=refusal):
                return Reply(refusal, is_error=True)
            case CallAccepted(text=accepted):
                self._inbox.put_nowait("unproven")
                return Reply(accepted)
            case unexpected:
                assert_never(unexpected)

    async def _attach_proof(self, arguments: dict[str, Any]) -> Reply:
        if self._job == "repair":
            return Reply(REPAIRING_ONLY, is_error=True)
        attachment = read_proof_attachment(arguments)
        if isinstance(attachment, ArgumentsRefused):
            return refuse_arguments(attachment)
        attach = self._desk.attach_proof
        if attach is None:
            return Reply(NO_PROOFS, is_error=True)
        refusal = self._work.start_proof()
        if refusal is not None:
            return Reply(refusal, is_error=True)
        reply = await self._confirm_proof(attach, attachment)
        if reply.is_error:
            self._work.drop_proof()
            return reply
        self._inbox.put_nowait("proven")
        return Reply(self._work.confirm_proof(reply.text))

    async def _confirm_proof(self, attach: AttachProof, attachment: ProofAttachment) -> Reply:
        """Orbit's answer to ``attachment``; a cancelled call leaves the task working."""
        try:
            return await attach(self._task_id, attachment, self._place.root)
        except BaseException:
            self._work.drop_proof()
            raise

    async def _repair_proof(self, arguments: dict[str, Any]) -> Reply:
        if self._job != "repair":
            return Reply(NOT_REPAIRING, is_error=True)
        request = read_repair_request(arguments)
        if isinstance(request, ArgumentsRefused):
            return refuse_arguments(request)
        if self._desk.repair_proof is None:
            return Reply(NO_REPAIRS, is_error=True)
        refusal = self._work.start_proof()
        if refusal is not None:
            return Reply(refusal, is_error=True)
        reply = await self._confirm_repair(request)
        if reply.is_error:
            self._work.drop_proof()
            return reply
        self._inbox.put_nowait("proven")
        return Reply(self._work.confirm_proof(reply.text))

    async def _confirm_repair(self, request: RepairRequest) -> Reply:
        """Orbit's answer to the repair ``request``; a cancelled call leaves the task working."""
        repair = self._desk.repair_proof
        assert repair is not None
        try:
            return await repair(self._task_id, request, self._place.root)
        except BaseException:
            self._work.drop_proof()
            raise

    async def _refer_appeal(self, arguments: dict[str, Any]) -> Reply:
        if self._job != "repair":
            return Reply(NOT_REPAIRING, is_error=True)
        referral = read_referral(arguments)
        if isinstance(referral, ArgumentsRefused):
            return refuse_arguments(referral)
        if self._desk.refer_appeal is None:
            return Reply(NO_REPAIRS, is_error=True)
        refusal = self._work.refuse_unproven()
        if refusal is not None:
            return Reply(refusal, is_error=True)
        reply = await self._desk.refer_appeal(self._task_id, referral)
        if reply.is_error:
            return reply
        return self._end_unproven(reply.text)

    async def _propose_scenario(self, arguments: dict[str, Any]) -> Reply:
        tasks = [state.id for state in self._board.tasks]
        role = self._work.task.role
        link = self._link_scenario if role == SCENARIO_WRITER else ignore_awaited
        return await self._scenario_proposals.propose(
            self._desk.scenario_tools, arguments, tasks, role, link
        )

    async def _link_scenario(self, scenario_id: int) -> None:
        task_id = self._task_id
        await self._tasks.change_task(
            task_id, lambda board: board.link_scenario(task_id, scenario_id), ignore_awaited
        )

    async def _save_scenario(self, arguments: dict[str, Any]) -> Reply:
        tools = self._desk.scenario_tools
        if tools is None:
            return refuse_scenario_call(NO_SCENARIO_TOOLS)
        save = read_scenario_save(arguments)
        if isinstance(save, ArgumentsRefused):
            return refuse_scenario_call(save.text)
        copyless = refuse_copyless(self.role.workspace)
        if copyless is not None:
            return refuse_scenario_call(copyless, save.scenario)
        return await tools.save(save, self._place.root, self._task_id)

    async def _list_scenarios(self, arguments: dict[str, Any]) -> Reply:
        tools = self._desk.scenario_tools
        return refuse_scenario_call(NO_SCENARIO_TOOLS) if tools is None else tools.list()

    async def _read_scenario(self, arguments: dict[str, Any]) -> Reply:
        tools = self._desk.scenario_tools
        if tools is None:
            return refuse_scenario_call(NO_SCENARIO_TOOLS)
        wanted = read_scenario_id(arguments)
        if isinstance(wanted, ArgumentsRefused):
            return refuse_scenario_call(wanted.text)
        return await tools.read(wanted)

    async def _judge_scenario(self, arguments: dict[str, Any]) -> Reply:
        judge = self._desk.judge_scenario
        if judge is None:
            return refuse_scenario_call(NO_SCENARIO_TOOLS)
        judgement = read_judgement(arguments)
        if isinstance(judgement, ArgumentsRefused):
            return refuse_scenario_call(judgement.text)
        unjudged = refuse_judging(self._board.find(self._task_id), judgement.scenario)
        if unjudged is not None:
            return refuse_scenario_call(unjudged, judgement.scenario)
        refusal = self._work.start_judgement()
        if refusal is not None:
            return Reply(refusal, is_error=True)
        reply = await self._confirm_judgement(judge, judgement)
        if reply.is_error:
            self._work.drop_judgement()
            return reply
        self._inbox.put_nowait("judged")
        return Reply(self._work.end_judged(reply.text))

    async def _confirm_judgement(self, judge: JudgeScenario, judgement: ScenarioJudgement) -> Reply:
        """Orbit's answer to ``judgement``; a cancelled call leaves the task working."""
        try:
            return await judge(judgement)
        except BaseException:
            self._work.drop_judgement()
            raise

    async def _give_up(self, arguments: dict[str, Any]) -> Reply:
        reason = read_give_up_reason(arguments)
        match self._work.give_up(reason):
            case CallRefused(text=refusal):
                return Reply(refusal, is_error=True)
            case CallAccepted(text=reply):
                return await self._end_given_up(reason, reply)
            case unexpected:
                assert_never(unexpected)

    async def end_given_up(self, reason: str) -> bool:
        """Give the task up for ``reason``, its work kept, unless orbit is verifying its work or
        it has finished; returns whether it was given up."""
        if not self._work.end_given_up():
            return False
        await self._end_given_up(reason, "")
        return True

    async def _end_given_up(self, reason: str, reply: str) -> Reply:
        self._give_up_reason = reason
        self._span.event(SpanEventName.TASK_GAVE_UP)
        await self._publish(
            TaskGaveUp(agent_id=self.agent.id, task_id=self._task_id, reason=reason)
        )
        self._inbox.put_nowait("gave_up")
        return Reply(reply)

    async def _ask_habitat(self, arguments: dict[str, Any]) -> Reply:
        need = read_habitat_need(arguments)
        if isinstance(need, ArgumentsRefused):
            return refuse_arguments(need)
        hold, commands, verifier = self._desk.hold_need, self._commands, self._verifier
        if hold is None or commands is None or verifier is None:
            reply = self._pause_for(need)
            if not reply.is_error:
                self._span.event(SpanEventName.HABITAT_NEEDED)
            return reply
        return await self._hold_need(need, hold, (commands, verifier))

    def _pause_for(self, need: HabitatNeed) -> Reply:
        match self._work.ask_habitat(word_need_reply()):
            case CallRefused(text=refusal):
                return Reply(refusal, is_error=True)
            case CallAccepted(text=reply):
                return self._end_paused(need, reply)
            case unexpected:
                assert_never(unexpected)

    def _end_paused(self, need: HabitatNeed, reply: str) -> Reply:
        self._habitat_need = need
        self._inbox.put_nowait("habitat")
        return Reply(reply)

    async def _hold_need(self, need: HabitatNeed, hold: HoldNeed, run: _NeedRun) -> Reply:
        """The answer to ``need``, given once the forge smith settles it, the run ends or its
        agent restarts first, or :data:`NEED_WAIT_LIMIT` passes."""
        refusal = self._work.start_need()
        if refusal is not None:
            return Reply(refusal, is_error=True)
        self._span.event(SpanEventName.HABITAT_NEEDED)
        turn = self._turn
        try:
            return await self._checks_in_flight.run(self._settle_need(need, hold, run))
        except asyncio.CancelledError:
            if cancelling():
                raise
            return Reply(NEED_INTERRUPTED if turn == self._turn else NEED_RESTARTED, is_error=True)
        finally:
            self._work.end_need()

    async def _settle_need(self, need: HabitatNeed, hold: HoldNeed, run: _NeedRun) -> Reply:
        async with hold(self._task_id, need) as held:
            match await self._end_held(held, run[0]):
                case NeedProven():
                    return await self._take_need(need, held, run)
                case NeedRefused(reason=reason):
                    return Reply(word_need_refused(reason), is_error=True)
                case NeedPaused():
                    return await self._pause_held(need, held)
                case unexpected:
                    assert_never(unexpected)

    async def _end_held(self, held: HeldNeed, commands: RunCommands) -> NeedEnding:
        """How ``held`` ended, or :class:`NeedPaused` once :data:`NEED_WAIT_LIMIT` passes; the
        run ending meanwhile keeps it as the wait the task pauses for, while its agent restarting
        or its call cancelled lets go of it."""
        try:
            raced = await run_unless(held.end(), _wait_out_need(commands))
        except asyncio.CancelledError:
            if self._ending == "ending":
                await waited_out(held.keep())
            raise
        return NeedPaused() if isinstance(raced, Interrupted) else raced.result

    async def _pause_held(self, need: HabitatNeed, held: HeldNeed) -> Reply:
        """End the run into the pause ``held`` keeps, kept before the run can end."""
        match self._work.ask_habitat(word_need_reply()):
            case CallRefused(text=refusal):
                return Reply(refusal, is_error=True)
            case CallAccepted(text=reply):
                await held.keep()
                return self._end_paused(need, reply)
            case unexpected:
                assert_never(unexpected)

    async def _take_need(self, need: HabitatNeed, held: HeldNeed, run: _NeedRun) -> Reply:
        """Write the recipe proven for ``need`` into the run's checkout and run on its image from
        now on, taking turns with the run's checks and commands."""
        async with self._step_lock:
            try:
                paths = await held.write_recipe(self._root)
            except TreeFailed as error:
                return Reply(word_recipe_unwritten(str(error)), is_error=True)
            await self._choose_image_again(run)
            unset = await self._set_up_again()
        if unset is not None:
            return Reply(word_recipe_unset(need.needs, paths, unset), is_error=True)
        return Reply(word_need_proven(need.needs, paths))

    async def _set_up_again(self) -> str | None:
        """Why setting the coder's tree up again on the recipe just written failed, none once
        it's set up or the run isn't in the coder's tree."""
        tree = self._desk.agents.tree
        if tree is None or self.role.workspace != "worktree":
            return None
        try:
            await tree.set_up()
        except TreeFailed as error:
            return str(error)
        return None

    async def _choose_image_again(self, run: _NeedRun) -> None:
        commands, verifier = run
        images = verifier.images
        image = await self._choose_image(images, self._root, self._place)
        self._held_images.enter_context(images.hold_image(image))
        self._image = image
        commands.commands.use_image(image)

    async def _ask_for_appeal(self, arguments: dict[str, Any]) -> Reply:
        appeal = self._desk.appeal_spec
        if appeal is None:
            return Reply(NO_APPEALS, is_error=True)
        if not self._desk.can_appeal(self.agent.id):
            return Reply(NOTHING_TO_APPEAL, is_error=True)
        refusal = self._work.start_appeal()
        if refusal is not None:
            return Reply(refusal, is_error=True)
        opened = await self._open_appeal(appeal, arguments)
        if isinstance(opened, ArgumentsRefused):
            self._work.drop_appeal()
            return refuse_arguments(opened)
        self._appeal = opened
        self._span.event(
            SpanEventName.SPEC_APPEALED,
            {
                AttributeKey.APPEAL_ID: opened.id,
                AttributeKey.APPEAL_KIND: opened.kind,
                AttributeKey.APPEAL_LENS: opened.lens or "",
            },
        )
        self._inbox.put_nowait("appealed")
        return Reply(self._work.end_appealed(word_appeal_reply(opened)))

    async def _open_appeal(
        self, appeal: OpenAppeal, arguments: dict[str, Any]
    ) -> Appeal | ArgumentsRefused:
        """The appeal orbit opens for ``arguments``; a cancelled call leaves the task working."""
        try:
            return await appeal(self._task_id, arguments)
        except BaseException:
            self._work.drop_appeal()
            raise

    async def _propose_habitat(self, arguments: dict[str, Any]) -> Reply:
        proposal = read_habitat_proposal(arguments)
        if isinstance(proposal, ProposalRefused):
            return Reply(word_invalid_proposal(proposal), is_error=True)
        match self._work.propose():
            case CallRefused(text=refusal):
                return Reply(refusal, is_error=True)
            case CallAccepted(text=reply):
                return await self._hold_proposal(proposal, reply)
            case unexpected:
                assert_never(unexpected)

    async def _hold_proposal(self, proposal: HabitatProposal, reply: str) -> Reply:
        """The answer to an accepted ``proposal``, which is seen through even if the agent
        disconnects and the call is cancelled."""
        self._proposal = proposal
        if self._desk.take_proposal is None:
            self._inbox.put_nowait("proposed")
            return Reply(reply)
        answer: asyncio.Future[Reply] = asyncio.get_running_loop().create_future()
        self._inbox.put_nowait(_Proposed(answer, proposal))
        return await asyncio.shield(answer)

    async def _take_proposal(self, proposed: _Proposed) -> None:
        take = self._desk.take_proposal
        assert take is not None
        last = self._work.last_proposal
        try:
            taken = ProposalTaken(self._task_id, self._root, proposed.proposal, last)
            reply = self._settle_proposal(await take(taken))
        except BaseException as exc:
            _fail(proposed.answer, exc)
            raise
        _answer(proposed.answer, Reply(reply))

    def _settle_proposal(self, verdict: ProposalVerdict) -> str:
        match verdict:
            case ProposalLanded() | ProposalLandedUnsaved() | ProposalKept():
                return self._work.land_proposal(verdict)
            case ProposalFailed(failure=failure):
                return self._work.retry_proposal(failure)
            case ProposalBroke(failure=failure):
                self._give_up_reason = failure
                return self._work.break_proposal(failure)
            case ProposalEnded(reason=reason):
                self._unlanded_ending = explain_unlanded(reason)
                return f"{reason} {STOP}"
            case unexpected:
                assert_never(unexpected)
