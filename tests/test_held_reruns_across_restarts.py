import asyncio
from collections.abc import Callable
from typing import Any

from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.merge_holds import BlockingTask, FindingFix
from orbit.execution import ignore_change
from orbit.protocol import BUGS_REVIEWER, AddTask, RunTasks, TurnEndReason
from tests.agent_fakes import (
    TRIGGERS,
    Call,
    FakeStore,
    FakeTree,
    Script,
    claims_done,
    counted_on,
    send,
)
from tests.habitat_fakes import FakeBuildRuntime, PlacedSteps, WrittenCheckouts
from tests.habitat_hosts import builder_tasks, built, opening
from tests.loop_quiet import quiet_within
from tests.merge_hold_helpers import STRESS, parts_of, reviews, waits_for
from tests.recipe_hosts import (
    BASE_FILES,
    CODEC,
    HELD_BY_STRESS,
    LISTED,
    MOVED_DOCKERFILE,
    PROTOC,
    proven_for,
    rebases,
)
from tests.recipe_trees import CommittingTree
from tests.waiting import eventually

type SavedBooking = Callable[[FakeStore], None]
FIX_THE_CRASH = BlockingTask(BUGS_REVIEWER, "1a2b3c4d", "Fix the crash", None)


def reviewed_host(
    store: FakeStore, tree: CommittingTree, *scripts: Script, **options: Any
) -> WorkspaceHost:
    defaults: dict[str, Any] = {
        "reviewers": (claims_done,) * 4,
        "triggers": TRIGGERS,
        "runtime": FakeBuildRuntime(),
    }
    given = defaults | options
    host, _, _ = opening(
        given.pop("runtime"),
        PlacedSteps(),
        tree=tree,
        store=store,
        checkouts=tree.checkouts,
        scripts=scripts,
        habitats=LISTED,
        sets=(STRESS,),
        review=True,
        **given,
    )
    return host


async def held_and_booked(
    store: FakeStore, tree: CommittingTree, coders: int, *scripts: Script, **options: Any
) -> WorkspaceHost:
    """A reviewing host whose merges a stress hold holds, with ``coders`` tasks whose agents, and
    then the others, play ``scripts``, the first task's work carrying the recipe proven for it;
    returned once every task's work waits to merge with its review booked."""
    store.holds = (HELD_BY_STRESS,)
    tree.checkouts.copy_changes[FakeTree.path] = {"Dockerfile": PROTOC}
    host = reviewed_host(store, tree, *scripts, **options)
    await built(host)
    await counted_on(host)
    await eventually(lambda: parts_of(host)[1].held)
    for _ in range(coders):
        await send(host, AddTask(task=CODEC))
    await host._recipe_images.keep(proven_for(host._keeper.id, "1"))
    await send(host, RunTasks())
    waiting = tuple(str(number) for number in range(1, coders + 1))
    await eventually(lambda: host._work.waiting_to_merge == waiting)
    await eventually(lambda: len({state.reviewed for state in host._board.tasks} - {()}) == coders)
    await eventually(lambda: saved_waiting(store) == [(each, "booked") for each in waiting])
    return host


async def lift_over_a_moved_recipe(host: WorkspaceHost, tree: CommittingTree) -> None:
    tree.move_base({"Dockerfile": MOVED_DOCKERFILE})
    parts_of(host)[0].run("stress", "nightly")
    await eventually(lambda: builder_tasks(host) != [])


def review_commits(store: FakeStore) -> dict[str, tuple[str, ...]]:
    saved = store.saved[-1].reviews
    assert saved is not None
    return {task_id: job.commits for task_id, job in saved.jobs.items()}


def saved_waiting(store: FakeStore) -> list[tuple[str, str]]:
    return [(each.state.id, each.reviewed) for each in store.saved[-1].waiting]


def holds_again(made: list[WorkspaceHost]) -> Script:
    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        await parts_of(made[0])[1].hold_finding(FIX_THE_CRASH, FindingFix("9", "batch-9", "queued"))
        await call("complete_task", summary="Add the protobuf codec")
        return "completed"

    return script


def forget_booking_commits(store: FakeStore) -> None:
    saved = store.saved[-1]
    waiting = tuple(each.model_copy(update={"booked_at": None}) for each in saved.waiting)
    store.saved.append(saved.model_copy(update={"waiting": waiting}))


async def land_a_rerun_across_a_restart(
    saved: SavedBooking,
) -> tuple[list[tuple[str, ...]], tuple[str, ...], str]:
    """The commits of the first review and the rerun's, as saved once held work, booked, run
    again over a moved base, waiting again and booked again, lands after a restart, its saved
    record changed first by ``saved``; with the commit the first review was booked at, and the
    landed commit."""
    store, checkouts, runtime = FakeStore(), WrittenCheckouts(), FakeBuildRuntime()
    tree, reviewing = CommittingTree(checkouts, BASE_FILES), asyncio.Event()
    made: list[WorkspaceHost] = []
    scripts = (claims_done, rebases(runtime, checkouts), holds_again(made))
    gated = (waits_for(reviewing),) * 4
    first = await held_and_booked(store, tree, 1, *scripts, runtime=runtime, reviewers=gated)
    made.append(first)
    [first_review] = reviews(first)
    held = review_commits(store)[first_review.id]
    await lift_over_a_moved_recipe(first, tree)
    await eventually(lambda: first._work.waiting_to_merge == ("1",) and len(reviews(first)) == 2)
    await eventually(lambda: saved_waiting(store) == [("1", "booked")])
    await first.close()
    saved(store)

    second = reviewed_host(
        store, tree, runtime=runtime, reviewers=gated, new_id=lambda: "session-2"
    )
    await second.open_latest()
    await built(second)
    await counted_on(second)
    await eventually(lambda: second._work.waiting_to_merge == ("1",))
    await parts_of(second)[1].release()
    await eventually(lambda: second._board.get("1").merge == "merged")
    assert await quiet_within(1)
    commits, landed = review_commits(store), tree.base
    reviewing.set()
    await second.close()
    return [commits[state.id] for state in reviews(second)], held, landed


async def test_a_rerun_booked_before_a_restart_moves_only_its_own_review_as_it_lands_after() -> (
    None
):
    commits, held, landed = await land_a_rerun_across_a_restart(ignore_change)

    assert commits == [held, (landed,)]


async def test_a_rerun_saved_without_its_booking_commit_moves_every_review_of_its_task() -> None:
    commits, _, landed = await land_a_rerun_across_a_restart(forget_booking_commits)

    assert commits == [(landed,), (landed,)]
