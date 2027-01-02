from orbit.agent.application.role_workspace import RunTask, place_for
from orbit.agent.domain.merge_holds import HeldPiece
from orbit.execution import ignore_awaited
from tests.agent_fakes import FakeTree, desk_for


async def test_a_reviewer_task_run_in_a_checkout_starts_at_the_base_not_the_held_tip() -> None:
    tree = FakeTree()
    desk = desk_for(ignore_awaited, tree=tree)
    await tree.prepare(False)
    await tree.commit("Add A.")
    desk.held_pieces = lambda: (HeldPiece(1, ("Subject of c1",)),)
    desk.waiting_tasks = lambda: ("3",)

    async with place_for("checkout", desk, task=RunTask("reviewer")) as place:
        started = (place.start, place.waiting)

    assert started == (await tree.base_commit(), ())
