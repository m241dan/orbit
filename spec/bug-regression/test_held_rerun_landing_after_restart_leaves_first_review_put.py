import asyncio

from orbit.agent.application.workspace_host import WorkspaceHost
from tests.agent_fakes import FakeStore, claims_done, counted_on
from tests.habitat_fakes import FakeBuildRuntime, WrittenCheckouts
from tests.habitat_hosts import built
from tests.loop_quiet import quiet_within
from tests.merge_hold_helpers import parts_of, reviews, waits_for
from tests.recipe_hosts import BASE_FILES, rebases
from tests.recipe_trees import CommittingTree
from tests.telemetry_helpers import close_every_traced
from tests.test_rerun_held_reviews import (
    held_and_booked,
    holds_again,
    lift_over_a_moved_recipe,
    review_commits,
    reviewed_host,
    saved_waiting,
)
from tests.waiting import eventually


async def test_a_rerun_booked_before_a_restart_landing_after_it_leaves_the_first_review_put() -> (
    None
):
    close_every_traced()
    store, checkouts, runtime = FakeStore(), WrittenCheckouts(), FakeBuildRuntime()
    tree, reviewing = CommittingTree(checkouts, BASE_FILES), asyncio.Event()
    made: list[WorkspaceHost] = []
    scripts = (claims_done, rebases(runtime, checkouts), holds_again(made))
    first = await held_and_booked(
        store,
        tree,
        1,
        *scripts,
        runtime=runtime,
        reviewers=(waits_for(reviewing), waits_for(reviewing)),
    )
    made.append(first)
    [first_review] = reviews(first)
    held = review_commits(store)[first_review.id]
    await lift_over_a_moved_recipe(first, tree)
    await eventually(lambda: first._work.waiting_to_merge == ("1",) and len(reviews(first)) == 2)
    await eventually(lambda: saved_waiting(store) == [("1", "booked")])
    await first.close()

    second = reviewed_host(
        store,
        tree,
        runtime=runtime,
        reviewers=(waits_for(reviewing),) * 4,
        new_id=lambda: "session-2",
    )
    await second.open_latest()
    await built(second)
    await counted_on(second)
    await eventually(lambda: second._work.waiting_to_merge == ("1",))
    await parts_of(second)[1].release()
    await eventually(lambda: second._board.get("1").merge == "merged")
    assert await quiet_within(1)
    commits = review_commits(store)
    reviewing.set()
    await second.close()

    assert commits[first_review.id] == held
