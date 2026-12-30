import asyncio

from orbit.agent.application.ports import ContainerPlace, KilledForMemory, Reply
from orbit.agent.domain.trees import WrittenTree
from orbit.agent.domain.verification import StepFailed, StepOutcome, StepPassed, VerificationStep
from orbit.protocol import Settings, TaskSpec, TurnEndReason
from tests.agent_fakes import STEP, Call, board, checking, run, session_for
from tests.local_runtime import LocalRuntime

SHELL_TASK = TaskSpec(prompt="Add a flag.", settings=Settings(workspace_level="shell"))


class FailsFirst:
    """A step runner whose first run fails and whose later runs pass."""

    def __init__(self) -> None:
        self.runs = 0
        self.failed = False

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        self.runs += 1
        if self.runs == 1:
            self.failed = True
            return StepFailed("broken", exit_status=1)
        return StepPassed("all good")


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


async def test_a_restart_while_a_failed_claims_fix_is_recorded_lets_the_run_go_on() -> None:
    runtime = LocalRuntime()
    runner = FailsFirst()
    write_tree = HoldsAfterFailure(runner)
    held: list[asyncio.Future[Reply]] = []

    async def killed_while_fix_is_recorded(call: Call) -> TurnEndReason:
        await call("get_task")
        held.append(asyncio.ensure_future(call("complete_task", summary="first")))
        await asyncio.wait_for(write_tree.held.wait(), 5)
        raise KilledForMemory("claude was killed for memory")

    async def claims_done(call: Call) -> TurnEndReason:
        await call("complete_task", summary="added it")
        return "completed"

    session, _, _ = session_for(
        killed_while_fix_is_recorded,
        claims_done,
        habitat_runtime=runtime,
        verification=checking((STEP,), runner, write_tree),
    )

    events = await asyncio.wait_for(run(session, SHELL_TASK), 5)

    assert [task.status for task in board(events)] == ["completed"]
    await session.close()
