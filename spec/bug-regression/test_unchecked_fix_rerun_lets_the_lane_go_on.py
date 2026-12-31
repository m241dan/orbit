from orbit.agent.application.ports import ContainerPlace
from orbit.agent.domain.agent_task import Limits
from orbit.agent.domain.usage_limits import FIX_ERROR_NOTE
from orbit.agent.domain.verification import StepOutcome, VerificationStep
from orbit.protocol import AddTask, Notice, RunTasks, TaskSpec, TurnEndReason
from tests.agent_fakes import (
    STEP,
    Call,
    FakeTree,
    Script,
    board_of,
    checking,
    payloads,
    send,
    session_for,
    step_outcome,
)
from tests.connection_helpers import quiet
from tests.habitat_fakes import FakeCheckouts
from tests.waiting import eventually

FULL_DISK = "No space left on device"


class FailsThenCantCheck:
    def __init__(self, checkouts: FakeCheckouts) -> None:
        self.checkouts = checkouts
        self.calls = 0

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        self.calls += 1
        if self.calls <= 2:
            return step_outcome(False, "1 failed")
        await self.checkouts.make("ws", "c1", "fails-before-1")
        return step_outcome(True, "all good")


def claims_into(prompts: list[str]) -> Script:
    async def script(call: Call) -> TurnEndReason:
        prompts.append((await call("get_task")).text)
        await call("complete_task", summary="Done")
        return "completed"

    return script


async def test_a_fix_whose_unchecked_rerun_ends_in_error_lets_the_lane_go_on() -> None:
    prompts: list[str] = []
    session, _, _ = session_for(
        *(claims_into(prompts) for _ in range(8)),
        verification=checking((STEP,), FailsThenCantCheck(FakeCheckouts(make_failure=FULL_DISK))),
        tree=FakeTree(),
        limits=Limits(max_attempts=1),
    )
    await send(session, AddTask(task=TaskSpec(prompt="Fix parsing.")))
    await send(session, AddTask(task=TaskSpec(prompt="Add a flag.")))
    for _ in range(2):
        await send(session, RunTasks())
        await eventually(lambda: not session._turns.running)

    tasks = board_of(session).tasks
    fix = next(state for state in tasks if state.fixes is not None)
    events = await quiet(payloads(session))
    notes = [event.message for event in events if isinstance(event, Notice)]
    await session.close()

    assert fix.status == "error", [(t.id, t.status, t.fixes) for t in tasks]
    assert FIX_ERROR_NOTE not in notes, "the owner is told to rerun a fix Orbit never reruns"
    assert any(prompt.startswith("Add a flag.") for prompt in prompts), (
        f"the lane stopped at the fix instead of going on: {[(t.id, t.status) for t in tasks]}"
    )
