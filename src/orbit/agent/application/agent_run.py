"""Running a task through an agent: start it, answer its calls, verify its work, stop it.

The agent is a separate process that reaches orbit through the :class:`AgentHost`. Its calls
arrive at the :class:`~orbit.agent.application.desk.AgentDesk`, which passes each to the
:class:`AgentRun` for that agent.
Verification runs in the run's own task, not in a call's, so it carries on if the agent
disconnects while waiting for the result.
"""

import asyncio
from contextlib import AbstractContextManager, nullcontext, suppress
from dataclasses import dataclass
from typing import Any, Literal, assert_never

from orbit.agent.application.desk import AgentDesk, dispatch, refuse_arguments, report_progress
from orbit.agent.application.outcomes import Outcome, ended
from orbit.agent.application.ports import (
    AgentLaunch,
    ProposalTaken,
    Reply,
    Tool,
)
from orbit.agent.application.run_mounts import RunPlace
from orbit.agent.application.run_window import RunWindow
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.verifier import Claim, Failure, Verifier
from orbit.agent.domain.agent_task import (
    FINISHED,
    NO_DISMISSALS,
    NO_FINDINGS,
    NO_STEPS,
    NO_SUGGESTIONS,
    STOP,
    AgentTask,
    CallAccepted,
    CallRefused,
    choose_task_end,
    read_give_up_reason,
    unknown_step,
    visible_steps,
)
from orbit.agent.domain.agents import Agent, bootstrap_prompt
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.check_reuse import (
    CheckRun,
    CheckTicket,
    CompletionTicket,
    Reuse,
    read_check_step,
    read_summary,
)
from orbit.agent.domain.endings import (
    Ending,
    error,
    explain_unlanded,
    task_ending,
    timeout_ending,
)
from orbit.agent.domain.habitat_proposals import (
    HabitatProposal,
    ProposalBroke,
    ProposalEnded,
    ProposalFailed,
    ProposalLanded,
    ProposalLandedUnsaved,
    ProposalRefused,
    ProposalVerdict,
    read_habitat_proposal,
    word_invalid_proposal,
)
from orbit.agent.domain.habitat_waits import (
    HabitatNeed,
    MissingTool,
    make_tool_need,
    read_habitat_need,
    word_need_reply,
    word_tool_reply,
    word_waiting_reason,
)
from orbit.agent.domain.merge_pass import read_dismissal, read_review_suggestion
from orbit.agent.domain.mounts import find_contract_binds
from orbit.agent.domain.refusals import ArgumentsRefused, Refused
from orbit.agent.domain.reviews import read_finding_report
from orbit.agent.domain.roles import Role
from orbit.agent.domain.step_images import (
    NOT_READY_MESSAGE,
    StepImage,
    StepsRefused,
    add_step_binds,
    find_environment,
)
from orbit.agent.domain.tools import (
    COMPLETE_TASK,
    DISMISS_FINDING,
    GET_TASK,
    GIVE_UP,
    NEEDS_HABITAT,
    PROPOSE_HABITAT,
    REPORT_FINDING,
    REPORT_PROGRESS,
    RUN_CHECK,
    SUGGEST_TASK,
    mark_container,
    mark_orbit_tool,
)
from orbit.agent.domain.triggers import trigger_tab
from orbit.agent.domain.verification import (
    FixTarget,
    Killed,
    StepKilled,
    StepOutcome,
    StepPassed,
    VerificationStep,
    check_reply,
    describe_kill,
)
from orbit.execution.cancelling import cancelling, stop, stop_all
from orbit.protocol import (
    AGENT_FAILED,
    NOT_CONFIGURED,
    AgentContainer,
    AgentExited,
    AgentExitReason,
    AgentStarted,
    ErrorOccurred,
    Event,
    TaskGaveUp,
    TurnFinished,
    Usage,
)
from orbit.tracing import AttributeKey, Span, SpanEventName, current_span

Wake = Literal["gave_up", "proposed", "habitat"]
"""Why the run loop wakes up, other than a claim that the task is done or the agent's exit."""


@dataclass(frozen=True)
class _Claim:
    """A claim that the task is done: the call waiting for orbit's verdict, its span, and its
    ``ticket``, which pairs it with its start among those the stream reports."""

    answer: asyncio.Future[Reply]
    request: Span
    ticket: CompletionTicket


@dataclass(frozen=True)
class _Proposed:
    """A habitat proposed, its ``proposal``, and the call waiting for how orbit took it."""

    answer: asyncio.Future[Reply]
    proposal: HabitatProposal


@dataclass(frozen=True)
class _Checked:
    """How a step the agent asked for came out, its ``outcome``, with the fingerprints of the
    tree before and after it ran, ``tree_before`` and ``tree_after``."""

    outcome: StepOutcome
    tree_before: object
    tree_after: object


def _check_run(step: VerificationStep, checked: _Checked, image: StepImage) -> CheckRun:
    """The run of ``step`` as ``image`` says, recorded in its environment, that came out as
    ``checked``: passed only if it passed, so a step killed every time failed."""
    return CheckRun(
        step=step.name,
        command=step.command,
        result="passed" if isinstance(checked.outcome, StepPassed) else "failed",
        tree_before=checked.tree_before,
        tree_after=checked.tree_after,
        environment=find_environment(image),
    )


@dataclass(frozen=True)
class _Exit:
    """The agent's process ended, as ``reason`` says."""

    reason: AgentExitReason


def _answer(claim: asyncio.Future[Reply] | None, reply: Reply) -> None:
    """Answer ``claim`` with ``reply``, unless there's no claim or it was answered already."""
    if claim is not None and not claim.done():
        claim.set_result(reply)


def _cancel(claim: asyncio.Future[Reply] | None) -> None:
    """Answer ``claim``, if it's still waiting, with the reply that the task was cancelled."""
    _answer(claim, Reply("The task was cancelled.", is_error=True))


def _fail(claim: asyncio.Future[Reply] | None, exc: BaseException) -> None:
    """Answer ``claim``, if it's still waiting, with why orbit stopped checking: it was
    cancelled, or ``exc`` went wrong."""
    if isinstance(exc, asyncio.CancelledError):
        _cancel(claim)
    else:
        _answer(claim, Reply(f"Orbit couldn't check your work: {exc}", is_error=True))


class AgentRun:
    """One agent working on task ``task_id`` of ``tasks``, from launch until it exits.

    Its check runs, fixes asked and giving up are recorded on the span current as it's made,
    which the agent's calls, arriving from elsewhere, don't see as current. The agent's process
    is traced under that span too, unless the run is told another. ``fixing``, for a fix task, is
    what it fixes, if known, which picks the steps that verify it. Its steps, its
    verification's and its agent's ``run_check`` calls, run as the verifier said they would as it
    started, from the habitat's slice digest then, if habitats are on."""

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
        self._within = self._span  # The span the agent's process is traced under.
        self._check_runs = 0
        self._run_window = RunWindow()  # This run's alone.
        self._publish = self._noting
        self._error: str | None = None  # The first error published while the agent ran.
        self._given_up = ""  # Why the agent gave up, if it did.
        self._proposal: HabitatProposal | None = None  # The habitat it proposed, if it did.
        self._landing: Ending | None = None  # Why its proposal ended the task unlanded, if so.
        self._need: HabitatNeed | None = None  # What it asked the habitat for, if it did.
        state = self._board.get(task_id)
        self._role: Role | None = desk.agents.roles.get(state.task.role)
        granted = () if self._role is None else self._role.granted_tools
        self._work = AgentTask(state.task, desk.agents.limits, choose_task_end(granted))
        # Its trigger's tab, if any, and if that trigger queues its role.
        self._tab = trigger_tab(desk.agents.triggers, state.origin, state.task.role)
        self._stream_task: asyncio.Task[None] | None = None  # The agent's process, once launched.
        self._inbox: asyncio.Queue[_Claim | _Proposed | _Exit | Wake] = asyncio.Queue()
        self._checking = asyncio.Lock()  # One verification step at a time.
        self._checks: set[asyncio.Task[_Checked]] = set()  # The agent's, in flight.
        self._failure: Failure | None = None
        self._killed: Killed | None = None  # The step killed every time, which failed the task.
        self._failed_state: object = None  # The tree when verification last failed.
        self._agent: Agent | None = None
        self._root = desk.agents.root
        self._place: RunPlace | None = None  # Where it works, in a container, if it can.
        # Where its steps run, chosen as it starts; none run before.
        self._image: StepImage = StepsRefused(NOT_READY_MESSAGE)
        self._tools: dict[str, Tool] = {
            GET_TASK: self._get_task,
            COMPLETE_TASK: self._complete_task,
            RUN_CHECK: self._run_check,
            REPORT_PROGRESS: self._report_progress,
            GIVE_UP: self._give_up,
            SUGGEST_TASK: self._suggest_task,
            REPORT_FINDING: self._report_finding,
            DISMISS_FINDING: self._dismiss_finding,
            PROPOSE_HABITAT: self._propose_habitat,
            NEEDS_HABITAT: self._ask_habitat,
        }

    @property
    def agent(self) -> Agent:
        assert self._agent is not None  # Set when the run starts.
        return self._agent

    @property
    def role(self) -> Role:
        assert self._role is not None  # A run without its role ends before the agent starts.
        return self._role

    @property
    def proposal(self) -> HabitatProposal | None:
        """The habitat the agent proposed, if it did, for orbit to build, prove and land."""
        return self._proposal

    def replace_prompt(self, prompt: str) -> None:
        """Have the agent get ``prompt`` as its task in place of the one on the board, as a
        review of commits gets the diff its stored prompt leaves out."""
        task = self._work.task.model_copy(update={"prompt": prompt})
        self._work = AgentTask(task, self._work.limits, self._work.end)

    async def run(
        self,
        before: object,
        root: str,
        within: Span | None = None,
        place: RunPlace | None = None,
    ) -> Outcome:
        """Launch the agent in ``root`` and see the task through; ``before`` is the tree's
        state there beforehand, and ``within``, if given, the span the agent's process is traced
        under. Given its ``place``, the agent runs in a container of its own while the desk runs
        turns in containers, as :meth:`AgentDesk.enter_container` says."""
        self._place = place
        if within is not None:
            self._within = within
        task = self._work.task
        if self._role is None:
            message = f"No role named {task.role!r}."
            await self._publish(ErrorOccurred(code=NOT_CONFIGURED, message=message))
            return ended("error", error(message))
        self._root = root
        if self._verifier is not None:
            # A paired task's steps read its contract where its agent does.
            binds = () if place is None else find_contract_binds(place.binds)
            self._image = add_step_binds(self._verifier.images.choose_image(), binds)
        with self._hold_image():
            self._agent = self._desk.open(self, task.role, self._task_id, task.skills, self._tab)
            try:
                await self._see_through(before)
            finally:
                self._desk.close(self.agent)  # Even if the agent never got as far as starting.
                self._drain()
                await self._end_checks()
        return self._make_outcome()

    def _hold_image(self) -> AbstractContextManager[None]:
        """Hold the digest the run's steps start from, if they start from one, while the run
        lasts, as each step starts a fresh container from it."""
        if self._verifier is None:
            return nullcontext()
        return self._verifier.images.hold_image(self._image)

    def _make_outcome(self) -> Outcome:
        """How the task ended, as the agent's run left its work: its status, the failure to
        hand a fresh agent, the agent's summaries, why it ended badly, and what it asked the
        habitat for, if it did."""
        status, ending = task_ending(
            self._work.phase, self._killed or self._failure, self._given_up, self._error
        )
        reason, detail = self._landing or self._word_waiting() or ending
        summaries = tuple(self._work.summaries)
        return Outcome(status, self._failure, summaries, reason, detail, self._need)

    def _word_waiting(self) -> Ending | None:
        """Why the task waits for the habitat, if the agent asked it for what it lacks; none
        if it didn't."""
        return None if self._need is None else word_waiting_reason(self._need)

    async def _noting(self, event: Event) -> None:
        """Publish ``event``, keeping the first error's message to say why the run ended."""
        if isinstance(event, ErrorOccurred) and self._error is None:
            self._error = event.message
        await self._desk.publish(event)

    async def _see_through(self, before: object) -> None:
        """Launch the agent and serve it until the task is finished, then stop it."""
        stream = self._stream_task = await self._launch()
        try:
            await self._serve_in_time(before)
            if self._work.phase in FINISHED:
                await self._await_exit(stream)
        finally:
            await stop(stream)

    async def _launch(self) -> asyncio.Task[None]:
        await self._desk.url()  # Started before the agent is announced.
        role = self._work.task.role
        agent = self.agent
        started = AgentStarted(agent_id=agent.id, role=role, task_id=self._task_id, tab=agent.tab)
        await self._publish(started)
        return asyncio.create_task(self._stream())

    async def _serve_in_time(self, before: object) -> None:
        """Serve the agent until it's done, its role's time runs out, or serving raises a
        TimeoutError of its own."""
        minutes = self.role.timeout_minutes
        try:
            async with asyncio.timeout(self.role.timeout_seconds) as deadline:
                await self._serve(before)
        except TimeoutError as exc:
            code, message = timeout_ending(deadline.expired(), minutes, self.agent.id, exc)
            await self._publish(ErrorOccurred(agent_id=self.agent.id, code=code, message=message))

    async def handle(self, tool: str, arguments: dict[str, Any]) -> Reply:
        name = self._work.task.role
        tools = {**self._tools, **self._desk.tools(name, self.agent.id)}
        await self._run_window.see_orbit_call()
        return await dispatch(name, self.role, tools, tool, arguments)

    def start_turn(self, container_id: str) -> None:
        """Have check reuse scan the container ``container_id``, that of a turn starting in one
        of its own, from now on: every process in it, its baseline taken afresh at the turn's
        first tool call; without the desk's container scanner, they can't be told."""
        scanner = self._desk.agents.container_scanner
        self._run_window.start_turn(None if scanner is None else scanner(container_id))

    # The agent's process

    async def _stream(self) -> None:
        """Publish what the agent does until its process ends, then wake the run loop."""
        reason: AgentExitReason = "crashed"
        try:
            reason = await self._follow()
        except asyncio.CancelledError:
            reason = "killed"
            raise
        except Exception as exc:
            await self._publish(
                ErrorOccurred(agent_id=self.agent.id, code=AGENT_FAILED, message=str(exc))
            )
        finally:
            await self._publish(AgentExited(agent_id=self.agent.id, reason=reason))
            self._inbox.put_nowait(_Exit(reason))

    async def _follow(self) -> AgentExitReason:
        """Launch the agent's process and publish what it does, traced, each event under its
        turn's span, or its process's outside a turn, each call to Orbit's tools marked as one,
        until it ends; returns how it exited, unless that's by raising. In a container of its
        own, its turn's start is marked with it, check reuse scans it, and it's removed once the
        process ends, however it ends."""
        launch = await self._desk.launch(
            self.agent, bootstrap_prompt(self.agent), self._work.task.settings, self._root
        )
        async with self._desk.enter_container(launch, self._place, self.agent.id) as (
            contained,
            container,
        ):
            if container is not None:
                self.start_turn(container.container_id)
            return await self._follow_launched(contained, container)

    async def _follow_launched(
        self, launch: AgentLaunch, container: AgentContainer | None
    ) -> AgentExitReason:
        """Run ``launch``'s agent, in ``container`` if it runs in one, and publish what it does
        as :meth:`_follow` says; returns how it exited, unless that's by raising."""
        launcher = self._desk.agents.launcher(self.agent.role)
        with self._desk.traced(self.agent, self._within) as process:
            async for reported in launcher.run_agent(self._desk.give_launch(launch, process)):
                event = mark_container(mark_orbit_tool(reported, launcher.orbit_tools), container)
                process.saw(event)
                self._run_window.see(event)
                with process.trace_publishing(event):
                    await self._publish(event)
                if isinstance(event, TurnFinished) and event.usage is not None:
                    await self._count(event.usage)
        return process.reason

    async def _count(self, usage: Usage) -> None:
        """Add what one of the agent's turns cost to its task's total, saved with the task's next
        change, unless the task was removed once it finished: its last turn's usage arrives
        after it's completed."""
        await self._tasks.add_usage(self._task_id, usage, self._uncounted)

    async def _uncounted(self, error: Refused) -> None:
        """Act on a turn's usage the board refused for a removed task: what the session spent
        still changed."""
        await self._tasks.changed_elsewhere()

    async def _await_exit(self, stream: asyncio.Task[None]) -> None:
        """Give a finished agent ``exit_grace`` seconds to exit on its own."""
        with suppress(TimeoutError):
            await asyncio.wait_for(asyncio.shield(stream), self._desk.agents.exit_grace)

    # The run loop

    async def _serve(self, before: object) -> None:
        """Handle claims until the work is finished or the agent has gone."""
        while self._work.phase not in FINISHED:
            item = await self._inbox.get()
            if isinstance(item, _Exit):
                await self._exited(before, item.reason)
                return
            if isinstance(item, _Claim):
                await self._verify(before, item)
            if isinstance(item, _Proposed):
                await self._take_proposal(item)

    async def _end_checks(self) -> None:
        """Stop the checks the agent's calls are still running: once the run is over, its tree
        is the next task's."""
        await stop_all(self._checks)

    def _drain(self) -> None:
        """Answer the calls left in the inbox once the run loop has stopped taking them, a
        proposal left untaken dropped so the run ends as it would have without it."""
        while not self._inbox.empty():
            item = self._inbox.get_nowait()
            if isinstance(item, _Claim | _Proposed):
                _cancel(item.answer)
            if isinstance(item, _Proposed):
                self._work.drop_proposal()
                self._proposal = None

    async def _exited(self, before: object, reason: AgentExitReason) -> None:
        """Act on the agent's process ending as ``reason`` says: verify its work if it was
        working and didn't crash; a crash ends the task in error with the error kept, as does
        stopping without the proposal it was to end with, and an agent that never fetched its
        task fails it."""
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

    async def _verify_exit(self, before: object) -> None:
        """Verify the work of an agent that exited without claiming done, unless it stopped
        after a failed verification without changing anything, which falls back."""
        if await self._unchanged_since_failure():
            assert self._verifier is not None and self._failure is not None
            await self._verifier.skip_unchanged(self._task_id)
            self._work.failed(*self._failure)  # The agent is gone, so this falls back.
        else:
            await self._verify(before, None)

    async def _unchanged_since_failure(self) -> bool:
        """Whether the agent stopped after a failed verification without changing anything."""
        if self._failed_state is None:
            return False
        assert self._verifier is not None  # Only a verification failure records a state.
        return await self._verifier.fingerprint(self._root) == self._failed_state

    async def _verify(self, before: object, claim: _Claim | None) -> None:
        """Check the work, then answer ``claim``, if the agent made one, with the verdict; passes
        may be reused only for a claim."""
        answer = None if claim is None else claim.answer
        try:
            reuse = await self._find_reuse(claim)
            request = None if claim is None else claim.request
            failure = await self._check(before, request, reuse)
            reply = self._work.passed() if failure is None else await self._failed(failure)
        except BaseException as exc:
            _fail(answer, exc)
            raise
        _answer(answer, Reply(reply))

    async def _check(
        self, before: object, request: Span | None, reuse: Reuse | None
    ) -> Failure | Killed | MissingTool | None:
        if self._verifier is None or not self.role.verify:
            return None
        async with self._checking:
            return await self._verifier.check(
                self._task_id,
                before,
                self._root,
                Claim(request, reuse, self._image),
                self._fixing,
            )

    async def _find_reuse(self, claim: _Claim | None) -> Reuse | None:
        """What the verification of ``claim`` may count passes from: none without a claim, or
        when the verification won't check the work."""
        checks = self._verifier is not None and self.role.verify
        if claim is None or not checks:
            return None
        return await self._run_window.find_reuse(claim.ticket, find_environment(self._image))

    async def _failed(self, failure: Failure | Killed | MissingTool) -> str:
        """The reply to verification failing as ``failure`` says: the task fails for a step
        killed every time, waits for the habitat for a program a step lacked if the agent may
        ask the habitat for it, or else asks for a fix."""
        match failure:
            case Killed():
                return self._end_killed(failure)
            case MissingTool() if NEEDS_HABITAT in self._desk.grant_tools(self.role):
                return self._end_lacking(failure)
            case MissingTool(step=step, output=output):
                return await self._ask_fix((step, output))
            case _:
                return await self._ask_fix(failure)

    async def _ask_fix(self, failure: Failure) -> str:
        """The reply asking for a fix of ``failure``, or falling back if no fix is left."""
        reply = self._work.failed(*failure, can_check=self.role.runs_checks)
        self._failure = failure
        if self._work.phase == "working":
            assert self._verifier is not None  # Only verification fails.
            self._span.set_attributes({AttributeKey.FIX_ATTEMPTS: self._work.attempt})
            self._failed_state = await self._verifier.fingerprint(self._root)
            await self._tasks.change_task(self._task_id, self._retry)
        return reply

    def _end_lacking(self, missing: MissingTool) -> str:
        """The task waits for the habitat to gain the program ``missing``'s step lacked, as if
        the agent had asked for it with needs_habitat, in place of a fix."""
        self._need = make_tool_need(missing)
        self._span.event(SpanEventName.HABITAT_NEEDED)
        return self._work.wait_for_tool(word_tool_reply(missing))

    def _end_killed(self, killed: Killed) -> str:
        """The task fails, as ``killed``'s step was killed every time it ran; no fix is asked
        for, and none queued once it ends."""
        self._killed = killed
        self._failure = None
        return self._work.fail_killed(killed.step)

    def _retry(self, board: TaskBoard) -> None:
        """Have the task running again on ``board``, on its next attempt."""
        board.set_attempt(self._task_id, self._work.attempt, self._work.limits.max_attempts)
        board.set_status(self._task_id, "running", self._tasks.now())

    # Tools

    def _visible_steps(self) -> tuple[VerificationStep, ...]:
        """The steps this agent is told of and may run."""
        if self._verifier is None:
            return ()
        return visible_steps(self._verifier.task_checks, verify=self.role.verify)

    async def _get_task(self, arguments: dict[str, Any]) -> Reply:
        await self._run_window.take_baseline()
        steps = [step.name for step in self._visible_steps()]
        pairing = self._desk.find_pairing(self.agent.id)
        return Reply(self._work.get_task(steps, self.role.runs_checks, pairing))

    async def _complete_task(self, arguments: dict[str, Any]) -> Reply:
        # Admitted before any refusal: the stream reports every call's start, refused or not.
        summary = read_summary(arguments)
        ticket = self._run_window.admit_completion(summary)
        refusal = self._desk.completion_refusal(self._task_id)
        if refusal is not None:
            return Reply(refusal, is_error=True)
        claim = self._work.claim_done(summary or "")
        if not claim.verify:
            return Reply(claim.reply or "", is_error=True)
        answer: asyncio.Future[Reply] = asyncio.get_running_loop().create_future()
        self._inbox.put_nowait(_Claim(answer, current_span(), ticket))
        # Shielded: if the agent disconnects, the claim is still verified.
        return await asyncio.shield(answer)

    async def _run_check(self, arguments: dict[str, Any]) -> Reply:
        step_name = read_check_step(arguments)
        ticket = self._run_window.admit_check(step_name)
        steps = {step.name: step for step in self._visible_steps()}
        if not steps:
            return self._refuse_check(ticket, NO_STEPS)
        step = steps.get(step_name)
        if step is None:
            return self._refuse_check(ticket, unknown_step(tuple(steps)))
        refusal = self._work.request_check()
        if refusal is not None:
            return self._refuse_check(ticket, refusal)
        self._check_runs += 1
        self._span.set_attributes({AttributeKey.CHECK_RUNS: self._check_runs})
        return await self._checked(step, ticket)

    async def _checked(self, step: VerificationStep, ticket: CheckTicket) -> Reply:
        """The result of running ``step`` for the agent's call with ``ticket``, in a task the run
        stops if it ends first, timed under the span of the agent's call, the current one."""
        check = asyncio.create_task(self._run_one(step, current_span()))
        self._checks.add(check)
        # Kept until it has ended, not just the call, so the run's end waits for it.
        check.add_done_callback(self._checks.discard)
        try:
            checked = await check
        except asyncio.CancelledError:
            if cancelling():  # The call was cancelled, not the run ended.
                self._run_window.retire(ticket)
                raise
            return self._refuse_check(ticket, "The run ended before the check finished.")
        outcome = checked.outcome
        self._run_window.record(ticket, _check_run(step, checked, self._image))
        if isinstance(outcome, StepKilled):
            return Reply(describe_kill(step))
        return Reply(check_reply(step, isinstance(outcome, StepPassed), outcome.output))

    def _refuse_check(self, ticket: CheckTicket, message: str) -> Reply:
        """The error ``message`` for the ``run_check`` with ``ticket`` that won't run its step,
        its entry retired from the check window so no later run of the step attaches to it."""
        self._run_window.retire(ticket)
        return Reply(message, is_error=True)

    async def _run_one(self, step: VerificationStep, request: Span) -> _Checked:
        assert self._verifier is not None  # Checks are refused without one.
        async with self._checking:
            before = await self._verifier.fingerprint(self._root)
            outcome = await self._verifier.run_one(
                step, self._root, self._task_id, request, self._image
            )
            # After run_one has git ignore the files the step created.
            after = await self._verifier.fingerprint(self._root)
        return _Checked(outcome, before, after)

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
        """Give the task up for ``reason`` as orbit decides, not the agent, its work kept and
        the agent stopped as its own ``give_up`` would; nothing once orbit is verifying its
        work or it has finished. Returns whether it was given up."""
        if not self._work.end_given_up():
            return False
        await self._end_given_up(reason, "")
        return True

    async def _end_given_up(self, reason: str, reply: str) -> Reply:
        """The ``reply`` to a give_up orbit accepted for ``reason``, the task ended so."""
        self._given_up = reason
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
        match self._work.ask_habitat(word_need_reply()):
            case CallRefused(text=refusal):
                return Reply(refusal, is_error=True)
            case CallAccepted(text=reply):
                self._need = need
                self._span.event(SpanEventName.HABITAT_NEEDED)
                self._inbox.put_nowait("habitat")
                return Reply(reply)
            case unexpected:
                assert_never(unexpected)

    async def _propose_habitat(self, arguments: dict[str, Any]) -> Reply:
        # Taken by the run loop, as a claim is, while the call waits for how it went; where
        # habitats can't be built, one ends the task unverified, the proposal held on the run.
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
        """The answer to an accepted ``proposal``, held on the run: ``reply`` where habitats
        can't be built, else how orbit's taking it went."""
        self._proposal = proposal
        if self._desk.take_proposal is None:
            self._inbox.put_nowait("proposed")
            return Reply(reply)
        answer: asyncio.Future[Reply] = asyncio.get_running_loop().create_future()
        self._inbox.put_nowait(_Proposed(answer, proposal))
        # Shielded: if the agent disconnects, the proposal is still seen through.
        return await asyncio.shield(answer)

    async def _take_proposal(self, proposed: _Proposed) -> None:
        """Have orbit take ``proposed``'s habitat, then answer its call with how it went."""
        take = self._desk.take_proposal
        assert take is not None  # Only proposals to take are queued.
        last = self._work.last_proposal
        try:
            taken = ProposalTaken(self._task_id, self._root, proposed.proposal, last)
            reply = self._settle_proposal(await take(taken))
        except BaseException as exc:
            _fail(proposed.answer, exc)
            raise
        _answer(proposed.answer, Reply(reply))

    def _settle_proposal(self, verdict: ProposalVerdict) -> str:
        """The reply to a proposal that went as ``verdict`` says, its work moved on so."""
        match verdict:
            case ProposalLanded() | ProposalLandedUnsaved():
                return self._work.land_proposal(verdict)
            case ProposalFailed(failure=failure):
                return self._work.retry_proposal(failure)
            case ProposalBroke(failure=failure):
                self._given_up = failure
                return self._work.break_proposal(failure)
            case ProposalEnded(reason=reason):
                self._landing = explain_unlanded(reason)
                return f"{reason} {STOP}"
            case unexpected:
                assert_never(unexpected)
