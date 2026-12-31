import asyncio

from orbit.agent.application.ports import ContainerPlace, KilledForMemory, Reply
from orbit.agent.domain.agent_task import CLAIM_RESTARTED
from orbit.agent.domain.trees import WrittenTree
from orbit.agent.domain.verification import StepFailed, StepOutcome, StepPassed, VerificationStep
from orbit.protocol import Settings, TaskSpec, TurnEndReason
from tests.agent_fakes import STEP, Call, board, checking, run, session_for
from tests.local_runtime import LocalRuntime

SHELL_TASK = TaskSpec(prompt="Add a flag.", settings=Settings(workspace_level="shell"))


class FailsFirst:
    """A step runner whose first run fails, noting it in ``failed``, and whose later runs pass."""

    def __init__(self) -> None:
        self.runs = 0
        self.failed = False

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        self.runs += 1
        if self.runs > 1:
            return StepPassed("all good")
        self.failed = True
        return StepFailed("broken", exit_status=1)


class FailsThenHangs:
    """A step runner whose first run fails, whose second run sets ``began`` and hangs until it's
    stopped, and whose later runs pass."""

    def __init__(self) -> None:
        self.began = asyncio.Event()
        self.runs = 0

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        self.runs += 1
        if self.runs == 1:
            return StepFailed("broken", exit_status=1)
        if self.runs > 2:
            return StepPassed("all good")
        self.began.set()
        await asyncio.Event().wait()
        raise AssertionError("unreachable")


class HoldsAfterFailure:
    """Writes trees at once, but holds the first write after ``runner`` failed until stopped."""

    def __init__(self, runner: FailsFirst) -> None:
        self.runner = runner
        self.held = asyncio.Event()
        self.writes = 0

    async def __call__(self, root: str) -> WrittenTree:
        self.writes += 1
        if self.runner.failed and not self.held.is_set():
            self.held.set()
            await asyncio.Event().wait()
        return f"tree-{self.writes}"


async def claims_done(call: Call) -> TurnEndReason:
    reply = await call("complete_task", summary="added it")
    assert "passed" in reply.text
    return "completed"


async def test_a_claim_killed_while_its_fix_is_recorded_is_answered_once_and_counted_once() -> None:
    runner = FailsFirst()
    write_tree = HoldsAfterFailure(runner)
    held: list[asyncio.Future[Reply]] = []

    async def killed_while_fix_is_recorded(call: Call) -> TurnEndReason:
        await call("get_task")
        held.append(asyncio.ensure_future(call("complete_task", summary="first")))
        await asyncio.wait_for(write_tree.held.wait(), 5)
        raise KilledForMemory("claude was killed for memory")

    session, _, _ = session_for(
        killed_while_fix_is_recorded,
        claims_done,
        habitat_runtime=LocalRuntime(),
        verification=checking((STEP,), runner, write_tree),
    )

    events = await asyncio.wait_for(run(session, SHELL_TASK), 5)

    first = await asyncio.wait_for(held[0], 5)
    assert not first.is_error and "(Fix 1 of" in first.text
    [task] = board(events)
    assert (task.status, task.attempt, runner.runs) == ("completed", 1, 2)
    await session.close()


async def test_a_claim_killed_mid_check_after_an_earlier_fix_is_taken_back_and_a_later_lands() -> (
    None
):
    runner = FailsThenHangs()
    held: list[asyncio.Future[Reply]] = []

    async def fixed_then_killed_mid_check(call: Call) -> TurnEndReason:
        await call("get_task")
        fix = await call("complete_task", summary="first")
        assert not fix.is_error and "(Fix 1 of" in fix.text
        held.append(asyncio.ensure_future(call("complete_task", summary="second")))
        await asyncio.wait_for(runner.began.wait(), 5)
        raise KilledForMemory("claude was killed for memory")

    session, _, _ = session_for(
        fixed_then_killed_mid_check,
        claims_done,
        habitat_runtime=LocalRuntime(),
        verification=checking((STEP,), runner),
    )

    events = await asyncio.wait_for(run(session, SHELL_TASK), 5)

    assert await asyncio.wait_for(held[0], 5) == Reply(CLAIM_RESTARTED, is_error=True)
    [task] = board(events)
    assert (task.status, task.attempt, runner.runs) == ("completed", 1, 3)
    await session.close()
