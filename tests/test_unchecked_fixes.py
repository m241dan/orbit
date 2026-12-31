from orbit.agent.application.ports import ContainerPlace
from orbit.agent.application.set_runs import SetResult
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.agent_task import Limits
from orbit.agent.domain.usage_limits import FIX_ERROR_NOTE
from orbit.agent.domain.verification import StepFailure, StepOutcome, VerificationStep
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
from tests.merge_hold_helpers import NO_REVIEW, STRESS, LandingTree, SetSteps, parts_of
from tests.waiting import eventually

FULL_DISK = "No space left on device"
FIX = TaskSpec(prompt="Fix parsing.")
FLAG = TaskSpec(prompt="Add a flag.")


class FailsThenCantCheck:
    """A step runner failing the work its first two runs, then making a checkout of its own in
    :attr:`checkouts` on every run, failing as its make fails."""

    def __init__(self, checkouts: FakeCheckouts) -> None:
        self.checkouts = checkouts
        self.failing = 2

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        if self.failing:
            self.failing -= 1
            return step_outcome(False, "1 failed")
        await self.checkouts.make("ws", "c1", "fails-before-1")
        return step_outcome(True, "all good")


class HeldSteps(SetSteps):
    """:class:`SetSteps` whose task checks first make a checkout of their own in
    :attr:`checkouts`, failing as its make fails; the stress set passes once."""

    def __init__(self, checkouts: FakeCheckouts) -> None:
        super().__init__(stress=[True])
        self.checkouts = checkouts

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        if step.set is None:
            await self.checkouts.make("ws", "c1", "fails-before-1")
        return await super().__call__(step, root, place)


def claims_into(prompts: list[str]) -> Script:
    async def script(call: Call) -> TurnEndReason:
        prompts.append((await call("get_task")).text)
        await call("complete_task", summary="Fix parsing")
        return "completed"

    return script


async def run_twice(session: WorkspaceHost) -> None:
    for _ in range(2):
        await send(session, RunTasks())
        await eventually(lambda: not session._turns.running)


async def notes_of(session: WorkspaceHost) -> list[str]:
    return [event.message for event in await quiet(payloads(session)) if isinstance(event, Notice)]


async def test_a_fix_whose_rerun_orbit_cant_check_either_goes_on_to_the_next_task() -> None:
    prompts: list[str] = []
    session, _, _ = session_for(
        *(claims_into(prompts) for _ in range(6)),
        verification=checking((STEP,), FailsThenCantCheck(FakeCheckouts(make_failure=FULL_DISK))),
        tree=FakeTree(),
        limits=Limits(max_attempts=1),
    )
    await send(session, AddTask(task=FIX))
    await send(session, AddTask(task=FLAG))
    await run_twice(session)

    fixes = [state.status for state in board_of(session).tasks if state.fixes is not None]
    assert fixes == ["error"]
    assert FIX_ERROR_NOTE not in await notes_of(session)
    assert prompts[-1].startswith(FLAG.prompt)
    await session.close()


async def test_a_held_sets_fix_whose_rerun_orbit_cant_check_either_is_heard_unlanded() -> None:
    checkouts = FakeCheckouts(make_failure=FULL_DISK)
    prompts: list[str] = []
    session, _, _ = session_for(
        *(claims_into(prompts) for _ in range(4)),
        verification=checking((STEP,), HeldSteps(checkouts)),
        sets=(STRESS,),
        tree=LandingTree(),
        triggers=NO_REVIEW,
    )
    _, holds = parts_of(session)
    failure = StepFailure(STRESS.steps[0], "2 stress tests failed")
    await holds.heard(SetResult(STRESS, "base", "nightly", failures=(failure,)))
    await run_twice(session)

    assert board_of(session).get("1").status == "error"
    assert prompts[2].startswith(board_of(session).get("2").task.prompt) and holds.held
    checkouts.make_failure = None
    await send(session, RunTasks())
    await eventually(lambda: not holds.held)

    assert [state.status for state in board_of(session).tasks] == ["completed", "error"]
    await session.close()
