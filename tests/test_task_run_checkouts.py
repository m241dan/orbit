from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.role_workspace import RunTask, place_for
from orbit.agent.domain.merge_holds import HeldPiece
from orbit.execution import ignore_awaited
from orbit.protocol import PLANNER, REVIEWER
from tests.agent_fakes import FakeTree, desk_for


async def hold_waiting_work(tree: FakeTree) -> AgentDesk:
    desk = desk_for(ignore_awaited, tree=tree)
    await tree.prepare(False)
    await tree.commit("Add A.")
    desk.held_pieces = lambda: (HeldPiece(1, ("Subject of c1",)),)
    desk.waiting_tasks = lambda: ("3",)
    return desk


async def test_a_task_run_in_a_checkout_during_a_hold_starts_at_the_base_with_nothing_waiting() -> (
    None
):
    tree = FakeTree()
    desk = await hold_waiting_work(tree)

    async with place_for("checkout", desk, task=RunTask(REVIEWER)) as place:
        started = (place.start, place.waiting)

    assert started == (await tree.base_commit(), ())


async def test_a_task_run_with_the_planners_mounts_during_a_hold_still_starts_at_the_base() -> None:
    tree = FakeTree()
    desk = await hold_waiting_work(tree)

    async with place_for(
        "checkout", desk, mounts_for="conversational-planner", task=RunTask(PLANNER)
    ) as place:
        started = (place.start, place.waiting)

    assert started == (await tree.base_commit(), ())


async def test_a_conversation_in_a_checkout_during_a_hold_starts_at_the_held_tip() -> None:
    tree = FakeTree()
    desk = await hold_waiting_work(tree)

    async with place_for("checkout", desk, task=RunTask(REVIEWER, shape="conversation")) as place:
        started = (place.start, place.waiting)

    assert started == (await tree.head(), ("3",))
