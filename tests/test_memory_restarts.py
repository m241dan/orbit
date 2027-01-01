import asyncio
from contextlib import suppress
from typing import Any

import pytest

from orbit.agent.application.agent_run import AgentRun
from orbit.agent.application.ports import ContainerPlace, KilledForMemory, Reply
from orbit.agent.application.tasks import Tasks
from orbit.agent.application.verifier import Verification, Verifier
from orbit.agent.domain.agent_task import CLAIM_RESTARTED
from orbit.agent.domain.agents import RESUME_AFTER_KILL
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.containers import ContainerSpec
from orbit.agent.domain.reviews import CONCERNS_HEADING
from orbit.agent.domain.trees import NotTaken
from orbit.agent.domain.verification import (
    CHECK_RESTARTED,
    StepOutcome,
    StepPassed,
    VerificationStep,
)
from orbit.execution import ignore_awaited
from orbit.protocol import (
    AgentExited,
    AgentStarted,
    ErrorOccurred,
    Event,
    Notice,
    Settings,
    TaskSpec,
    TurnEndReason,
)
from tests.agent_fakes import (
    REVIEW,
    REVIEW_TRIGGER,
    RUN_PLACE,
    STEP,
    TRIGGERS,
    Call,
    ScriptedLauncher,
    board,
    build_desk,
    checking,
    local_step_images,
    run,
    session_for,
)
from tests.agent_fakes import claims_done as reviews_nothing
from tests.habitat_fakes import FakeIdentityStates
from tests.local_runtime import LocalRuntime
from tests.waiting import eventually

SHELL_TASK = TaskSpec(prompt="Add a flag.", settings=Settings(workspace_level="shell"))

RESTART_NOTICE = Notice(
    message="agent-1 ran out of memory and was restarted, its conversation and files kept."
)


async def killed_for_memory(call: Call) -> TurnEndReason:
    await call("get_task")
    raise KilledForMemory("claude was killed for memory")


async def claims_done(call: Call) -> TurnEndReason:
    reply = await call("complete_task", summary="added it")
    assert "passed" in reply.text
    return "completed"


class HangsFirst:
    """A step runner whose first run hangs until it's stopped, noting in ``started_then`` how many
    turn containers ``runtime`` had started by then, and whose later runs pass."""

    def __init__(self, runtime: LocalRuntime) -> None:
        self.runtime = runtime
        self.began = asyncio.Event()
        self.started_then: int | None = None
        self.runs = 0

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        self.runs += 1
        if self.began.is_set():
            return StepPassed("all good")
        self.began.set()
        try:
            await asyncio.Event().wait()
        finally:
            self.started_then = len(find_turns(self.runtime))
        raise AssertionError("unreachable")


def find_turns(runtime: LocalRuntime) -> list[ContainerSpec]:
    return [spec for _, spec in runtime.started if spec.kind == "turn"]


def errors_of(events: list[Event]) -> list[str]:
    return [event.message for event in events if isinstance(event, ErrorOccurred)]


async def test_a_turn_killed_for_memory_once_resumes_in_a_new_container_and_lands() -> None:
    runtime = LocalRuntime()
    session, _, launcher = session_for(killed_for_memory, claims_done, habitat_runtime=runtime)

    events = await asyncio.wait_for(run(session, SHELL_TASK), 5)

    [first] = launcher.launches
    [resumed] = launcher.resumes
    assert resumed.prompt == RESUME_AFTER_KILL
    assert resumed.agent == first.agent
    assert resumed.place.container_id != first.place.container_id
    first_turn, resumed_turn = find_turns(runtime)
    assert (first_turn.binds, first_turn.memory) == (resumed_turn.binds, resumed_turn.memory)
    assert [task.status for task in board(events)] == ["completed"]
    assert RESTART_NOTICE in events
    assert [type(e) for e in events if isinstance(e, AgentStarted | AgentExited)] == [
        AgentStarted,
        AgentExited,
    ]
    await session.close()


async def test_a_check_in_flight_when_killed_is_stopped_before_the_next_container_starts() -> None:
    runtime = LocalRuntime()
    runner = HangsFirst(runtime)
    held: list[asyncio.Future[Reply]] = []
    checked: list[Reply] = []

    async def killed_during_a_check(call: Call) -> TurnEndReason:
        await call("get_task")
        held.append(asyncio.ensure_future(call("run_check", step=STEP.name)))
        await asyncio.wait_for(runner.began.wait(), 5)
        raise KilledForMemory("claude was killed for memory")

    async def checks_then_claims(call: Call) -> TurnEndReason:
        checked.append(await call("run_check", step=STEP.name))
        return await claims_done(call)

    session, _, _ = session_for(
        killed_during_a_check,
        checks_then_claims,
        habitat_runtime=runtime,
        verification=checking((STEP,), runner),
    )

    events = await asyncio.wait_for(run(session, SHELL_TASK), 5)

    assert runner.started_then == 1 and len(find_turns(runtime)) == 2
    assert await asyncio.wait_for(held[0], 5) == Reply(CHECK_RESTARTED, is_error=True)
    [reply] = checked
    assert not reply.is_error and "passed" in reply.text
    assert [task.status for task in board(events)] == ["completed"]
    await session.close()


async def test_a_claim_being_verified_when_killed_is_taken_back_and_a_later_claim_lands() -> None:
    runtime = LocalRuntime()
    runner = HangsFirst(runtime)
    held: list[asyncio.Future[Reply]] = []

    async def killed_while_verified(call: Call) -> TurnEndReason:
        await call("get_task")
        held.append(asyncio.ensure_future(call("complete_task", summary="first")))
        await asyncio.wait_for(runner.began.wait(), 5)
        raise KilledForMemory("claude was killed for memory")

    session, _, _ = session_for(
        killed_while_verified,
        claims_done,
        habitat_runtime=runtime,
        verification=checking((STEP,), runner),
    )

    events = await asyncio.wait_for(run(session, SHELL_TASK), 5)

    assert runner.started_then == 1 and runner.runs == 2
    assert await asyncio.wait_for(held[0], 5) == Reply(CLAIM_RESTARTED, is_error=True)
    [task] = board(events)
    assert task.status == "completed"
    await session.close()


TELLING = {
    **TRIGGERS,
    REVIEW: REVIEW_TRIGGER.model_copy(update={"prompt": "Review {commit}.\n\n{concerns}"}),
}


async def test_a_claim_taken_back_when_killed_drops_its_concerns_from_the_review() -> None:
    runtime = LocalRuntime()
    runner = HangsFirst(runtime)
    held: list[asyncio.Future[Reply]] = []

    async def killed_while_verified(call: Call) -> TurnEndReason:
        await call("get_task")
        claim = call("complete_task", summary="first\nConcern: the flag is unread")
        held.append(asyncio.ensure_future(claim))
        await asyncio.wait_for(runner.began.wait(), 5)
        raise KilledForMemory("claude was killed for memory")

    session, _, _ = session_for(
        killed_while_verified,
        claims_done,
        reviewers=(reviews_nothing,),
        review=True,
        triggers=TELLING,
        habitat_runtime=runtime,
        verification=checking((STEP,), runner),
    )

    await asyncio.wait_for(run(session, SHELL_TASK), 5)
    await eventually(lambda: len(session._board.tasks) == 2)
    await session.close()

    assert await asyncio.wait_for(held[0], 5) == Reply(CLAIM_RESTARTED, is_error=True)
    coder, review = session._board.tasks
    assert coder.status == "completed"
    assert review.task.prompt == "Review c1."
    assert CONCERNS_HEADING not in review.task.prompt


class HeldInbox[T](asyncio.Queue[T]):
    """A run's inbox whose items wait to be taken until ``release`` is set; ``filled`` is set once
    one is put."""

    def __init__(self) -> None:
        super().__init__()
        self.filled = asyncio.Event()
        self.release = asyncio.Event()

    def put_nowait(self, item: T) -> None:
        super().put_nowait(item)
        self.filled.set()

    async def get(self) -> T:
        await asyncio.wait_for(self.release.wait(), 5)
        return await super().get()


class CountsRuns:
    def __init__(self) -> None:
        self.runs = 0

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        self.runs += 1
        return StepPassed("all good")


async def test_a_claim_queued_when_killed_is_taken_back_unverified_and_a_later_claim_lands() -> (
    None
):
    runner = CountsRuns()
    inbox: HeldInbox[Any] = HeldInbox()
    held: list[asyncio.Future[Reply]] = []

    async def released_on_restart(event: Event) -> None:
        if event == RESTART_NOTICE:
            inbox.release.set()

    async def killed_with_a_claim_queued(call: Call) -> TurnEndReason:
        await call("get_task")
        held.append(asyncio.ensure_future(call("complete_task", summary="first")))
        await asyncio.wait_for(inbox.filled.wait(), 5)
        raise KilledForMemory("claude was killed for memory")

    desk, launcher = build_desk(
        released_on_restart, killed_with_a_claim_queued, claims_done, task_checks=(STEP,)
    )
    tasks = TaskBoard()
    task_id = tasks.add(TaskSpec(prompt="a"))
    board_tasks = Tasks(tasks, ignore_awaited)
    verifier = Verifier(Verification(runner), lambda: (STEP,), board_tasks, ignore_awaited)
    verifier.images = local_step_images()
    agent_run = AgentRun(task_id, board_tasks, verifier, desk)
    agent_run._inbox = inbox

    outcome = await asyncio.wait_for(agent_run.run(NotTaken(), ".", place=RUN_PLACE), 5)

    assert await asyncio.wait_for(held[0], 5) == Reply(CLAIM_RESTARTED, is_error=True)
    assert runner.runs == 1
    assert len(launcher.resumes) == 1
    assert outcome.status == "completed"


def resumes_nothing(launcher: ScriptedLauncher) -> None:
    launcher.conversations.clear()


@pytest.mark.parametrize(
    ("reason", "spoil"),
    [
        ("No conversation found with session ID: saved-1", None),
        ("No conversation found for agent-1", resumes_nothing),
    ],
)
async def test_a_turn_that_cant_be_resumed_fails_naming_the_setting_without_a_fresh_start(
    reason: str, spoil: object
) -> None:
    launchers: list[ScriptedLauncher] = []

    async def killed_unresumable(call: Call) -> TurnEndReason:
        await call("get_task")
        if spoil is resumes_nothing:
            resumes_nothing(launchers[0])
        else:
            launchers[0].resume_errors.append(reason)
        raise KilledForMemory("claude was killed for memory")

    session, _, launcher = session_for(killed_unresumable, claims_done)
    launchers.append(launcher)

    events = await asyncio.wait_for(run(session, SHELL_TASK), 5)

    message = (
        "The agent ran out of its 4096 MB of memory and was stopped."
        " Raise memory_mb under [habitats] in Orbit's config.toml to give it more."
        f" Orbit couldn't resume it after it ran out of memory: {reason}"
    )
    assert errors_of(events) == [message]
    [task] = board(events)
    assert task.status == "error"
    assert len(launcher.launches) == 1 and len(launcher.resumes) == 1
    assert launcher.scripts == [claims_done]
    await session.close()


class SlowToStop:
    """A step runner whose step runs until it's stopped, then keeps unwinding until ``release``
    is set; ``began`` and ``unwinding`` say how far it got."""

    def __init__(self) -> None:
        self.began = asyncio.Event()
        self.unwinding = asyncio.Event()
        self.release = asyncio.Event()

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        self.began.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            self.unwinding.set()
            while not self.release.is_set():
                with suppress(asyncio.CancelledError):
                    await self.release.wait()
            raise
        raise AssertionError("unreachable")


async def test_a_run_cancelled_while_restarting_ends_cancelled_leaving_nothing_held() -> None:
    runner = SlowToStop()
    held: list[asyncio.Future[Reply]] = []

    async def killed_during_a_check(call: Call) -> TurnEndReason:
        await call("get_task")
        held.append(asyncio.ensure_future(call("run_check", step=STEP.name)))
        await asyncio.wait_for(runner.began.wait(), 5)
        raise KilledForMemory("claude was killed for memory")

    desk, launcher = build_desk(ignore_awaited, killed_during_a_check, task_checks=(STEP,))
    tasks = TaskBoard()
    task_id = tasks.add(TaskSpec(prompt="a"))
    board_tasks = Tasks(tasks, ignore_awaited)
    verifier = Verifier(Verification(runner), lambda: (STEP,), board_tasks, ignore_awaited)
    verifier.images = local_step_images()
    agent_run = AgentRun(task_id, board_tasks, verifier, desk)
    running = asyncio.create_task(agent_run.run(NotTaken(), ".", place=RUN_PLACE))
    await asyncio.wait_for(runner.unwinding.wait(), 5)

    running.cancel()
    runner.release.set()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(running, 5)

    assert await asyncio.wait_for(held[0], 5) == Reply(CHECK_RESTARTED, is_error=True)
    assert launcher.resumes == []
    assert desk.run_site is not None
    runtime = desk.run_site.runtime
    assert isinstance(runtime, LocalRuntime) and runtime.containers == {}
    containers = desk.agents.containers
    assert containers is not None and isinstance(containers.identities, FakeIdentityStates)
    assert containers.identities.run_folders == set()
