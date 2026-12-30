from orbit.agent.application.ports import ContainerPlace
from orbit.agent.domain.verification import StepOutcome, VerificationStep
from orbit.protocol import AddTask, RunTasks, TaskSpec, TurnEndReason
from tests.agent_fakes import (
    STEP,
    Call,
    FakeTree,
    Script,
    board_of,
    checking,
    send,
    session_for,
    step_outcome,
)
from tests.habitat_fakes import FakeCheckouts
from tests.waiting import eventually

FULL_DISK = "No space left on device"
RUNS = 5


class FailingCheckoutSteps:
    def __init__(self, checkouts: FakeCheckouts) -> None:
        self.checkouts = checkouts

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        await self.checkouts.make("ws", "c1", "fails-before-1")
        return step_outcome(True, "all good")


def claims_into(prompts: list[str]) -> Script:
    async def script(call: Call) -> TurnEndReason:
        prompts.append((await call("get_task")).text)
        await call("complete_task", summary="Fix parsing")
        return "completed"

    return script


async def test_a_checkout_failure_that_never_clears_doesnt_hold_the_lane_on_one_task() -> None:
    prompts: list[str] = []
    checkouts = FakeCheckouts(make_failure=FULL_DISK)
    session, _, _ = session_for(
        *(claims_into(prompts) for _ in range(RUNS + 2)),
        verification=checking((STEP,), FailingCheckoutSteps(checkouts)),
        tree=FakeTree(),
    )
    await send(session, AddTask(task=TaskSpec(prompt="Fix parsing.")))
    await send(session, AddTask(task=TaskSpec(prompt="Add a flag.")))
    for _ in range(RUNS):
        await send(session, RunTasks())
        await eventually(lambda: not session._turns.running)

    statuses = [state.status for state in board_of(session).tasks]
    fix_runs = sum("Fix parsing." in prompt for prompt in prompts)
    await session.close()

    assert fix_runs < RUNS, f"the same unchecked task ran {fix_runs} times, statuses {statuses}"
    assert statuses[1] != "pending", f"the task queued behind it never ran: {statuses}"
