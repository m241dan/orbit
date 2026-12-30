from dataclasses import dataclass

from orbit.agent.application.ports import ContainerPlace
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.verification import StepOutcome, VerificationStep
from orbit.protocol import AddTask, EditTask, RunTasks, TaskSpec, TurnEndReason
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
    work_lane_of,
)
from tests.habitat_fakes import FakeCheckouts
from tests.waiting import eventually

FULL_DISK = "No space left on device"
CHECKED_AGAIN = "Orbit couldn't make a checkout of its own to check the work again"
RERUN = "Your earlier attempt's work is kept in the checkout"
FIX = TaskSpec(prompt="Fix parsing.")
FLAG = TaskSpec(prompt="Add a flag.")


class CheckoutSteps:
    """A step runner whose every run first makes a checkout of its own in :attr:`checkouts`,
    failing as its make fails."""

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


@dataclass
class Lane:
    session: WorkspaceHost
    tree: FakeTree
    checkouts: FakeCheckouts
    prompts: list[str]

    def status(self, task_id: str) -> str:
        return board_of(self.session).get(task_id).status

    async def run_tasks(self) -> None:
        await send(self.session, RunTasks())
        await eventually(lambda: not self.session._turns.running)


async def failing_lane(agents: int) -> Lane:
    """A host whose checkouts of its own fail with :data:`FULL_DISK`, its ``agents`` agents each
    claiming at once, with :data:`FIX` and :data:`FLAG` queued and not yet run."""
    checkouts = FakeCheckouts(make_failure=FULL_DISK)
    tree = FakeTree()
    prompts: list[str] = []
    session, _, _ = session_for(
        *(claims_into(prompts) for _ in range(agents)),
        verification=checking((STEP,), CheckoutSteps(checkouts)),
        tree=tree,
    )
    await send(session, AddTask(task=FIX))
    await send(session, AddTask(task=FLAG))
    return Lane(session, tree, checkouts, prompts)


async def test_a_rerun_orbit_cant_check_either_ends_in_error_and_the_lane_goes_on() -> None:
    lane = await failing_lane(agents=4)

    await lane.run_tasks()
    await lane.run_tasks()

    state = board_of(lane.session).get("1")
    assert state.status == "error"
    assert state.reason == f"Error: {CHECKED_AGAIN}: {FULL_DISK}"
    assert "git stash list" in state.reason_detail
    assert lane.prompts[1].startswith(RERUN)
    assert lane.prompts[2].startswith(FLAG.prompt)
    assert lane.status("2") == "pending"
    assert lane.tree.prepared == [False, True, False]
    work = work_lane_of(lane.session)
    assert work is not None and work.unchecked == ("2",)
    await lane.session.close()


async def test_a_checkout_failure_that_never_clears_runs_each_task_twice_and_no_more() -> None:
    lane = await failing_lane(agents=8)

    for _ in range(5):
        await lane.run_tasks()

    assert sum(FIX.prompt in prompt for prompt in lane.prompts) == 2
    assert len(lane.prompts) == 4
    assert (lane.status("1"), lane.status("2")) == ("error", "error")
    await lane.session.close()


async def test_editing_a_task_left_unchecked_runs_it_afresh() -> None:
    lane = await failing_lane(agents=6)
    await lane.run_tasks()
    await lane.run_tasks()
    assert lane.status("1") == "error"
    lane.checkouts.make_failure = None

    await send(lane.session, EditTask(task_id="1", task=FIX))
    await send(lane.session, RunTasks())
    await eventually(lambda: lane.status("1") == "completed")

    assert lane.prompts[-1].startswith(FIX.prompt)
    assert lane.tree.prepared[-1] is False
    await lane.session.close()
