import asyncio
from dataclasses import replace
from typing import Any, Literal

from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.habitat_waits import NEED_WAIT_LIMIT
from orbit.agent.domain.merge_holds import BlockingTask, FindingFix
from orbit.agent.domain.recipes import RecipeImage, name_recipe, read_recipe
from orbit.execution import ignore_awaited
from orbit.protocol import BUGS_REVIEWER, AddTask, RemoveTask, RunTasks, TurnEndReason
from tests.agent_fakes import (
    TRIGGERS,
    Call,
    FakeStore,
    FakeTree,
    Script,
    claims_done,
    counted_on,
    gives_up,
    lane_of,
    send,
)
from tests.habitat_fakes import FakeBuildRuntime, PlacedSteps, WrittenCheckouts
from tests.habitat_hosts import builder_tasks, built, opening
from tests.held_calls import LengthSleep
from tests.lens_sessions import LENS_TRIGGERS, ROLES_WITH_LENSES, Act, Cast, files, finds, titled
from tests.loop_quiet import quiet_within
from tests.merge_hold_helpers import STRESS, parts_of, reviews, waits_for
from tests.recipe_hosts import (
    BASE_DOCKERFILE,
    BASE_FILES,
    CODEC,
    HELD_BY_STRESS,
    LISTED,
    MOVED_DOCKERFILE,
    PROTOC,
    REBASED,
    asks,
    proven_for,
    rebases,
)
from tests.recipe_trees import CommittingTree
from tests.waiting import eventually

RerunTask = Literal["kept", "removed"]
GIVEN_UP = ("Crash on empty input", "given_up")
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


def reviewed(host: WorkspaceHost) -> list[tuple[str, ...]]:
    return [state.reviewed for state in reviews(host)]


def review_commits(store: FakeStore) -> dict[str, tuple[str, ...]]:
    saved = store.saved[-1].reviews
    assert saved is not None
    return {task_id: job.commits for task_id, job in saved.jobs.items()}


def stalls() -> Script:
    async def stall(call: Call) -> TurnEndReason:
        await call("get_task")
        await asyncio.Event().wait()
        return "completed"

    return stall


def rebased_for(session_id: str) -> RecipeImage:
    files: dict[str, str | None] = {"Dockerfile": REBASED}
    moved = {**BASE_FILES, "Dockerfile": MOVED_DOCKERFILE}
    return replace(
        proven_for(session_id, "1"),
        name=name_recipe(read_recipe(files)),
        files=files,
        base_recipe=name_recipe(read_recipe(moved)),
    )


def find_booked_commits(store: FakeStore, task_id: str) -> tuple[str, ...]:
    return next(
        record.reviews.jobs[task_id].commits
        for record in store.saved
        if record.reviews is not None and task_id in record.reviews.jobs
    )


def saved_waiting(store: FakeStore) -> list[tuple[str, str]]:
    return [(each.state.id, each.reviewed) for each in store.saved[-1].waiting]


async def test_of_two_stacked_pieces_only_the_one_run_again_loses_its_booking() -> None:
    store, tree = FakeStore(), CommittingTree(WrittenCheckouts(), BASE_FILES)
    host = await held_and_booked(store, tree, 2, claims_done, claims_done, gives_up)

    await lift_over_a_moved_recipe(host, tree)
    await eventually(lambda: [t.status for t in builder_tasks(host)] == ["gave_up"])
    await host.close()

    assert host._work.waiting_to_merge == ("2",)
    assert saved_waiting(store) == [("2", "booked")]
    assert sorted(reviewed(host)) == [("1",), ("2",)]


async def test_held_work_run_again_over_a_moved_base_has_its_landed_rerun_reviewed_once() -> None:
    store, checkouts, runtime = FakeStore(), WrittenCheckouts(), FakeBuildRuntime()
    tree = CommittingTree(checkouts, BASE_FILES)
    scripts = (claims_done, rebases(runtime, checkouts), claims_done)
    host = await held_and_booked(store, tree, 1, *scripts, runtime=runtime)
    [first] = reviews(host)
    held = find_booked_commits(store, first.id)

    await lift_over_a_moved_recipe(host, tree)
    await eventually(lambda: host._board.get("1").merge == "merged")
    await eventually(lambda: len(reviews(host)) == 2)
    assert await quiet_within(1)
    await host.close()

    [_, rerun] = reviews(host)
    assert reviewed(host) == [("1",), ("1",)]
    assert rerun.task.prompt.startswith(f"Review commit {tree.base[:7]}")
    assert first.task.prompt.startswith(f"Review commit {held[-1][:7]}")


def holds_again(made: list[WorkspaceHost]) -> Script:
    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        await parts_of(made[0])[1].hold_finding(FIX_THE_CRASH, FindingFix("9", "batch-9", "queued"))
        await call("complete_task", summary="Add the protobuf codec")
        return "completed"

    return script


async def test_held_work_run_again_that_waits_again_is_booked_once_and_not_at_its_landing() -> None:
    store, checkouts, runtime = FakeStore(), WrittenCheckouts(), FakeBuildRuntime()
    tree, reviewing = CommittingTree(checkouts, BASE_FILES), asyncio.Event()
    made: list[WorkspaceHost] = []
    scripts = (claims_done, rebases(runtime, checkouts), holds_again(made))
    host = await held_and_booked(
        store, tree, 1, *scripts, runtime=runtime, reviewers=(waits_for(reviewing), claims_done)
    )
    made.append(host)
    [first] = reviews(host)
    held = find_booked_commits(store, first.id)

    await lift_over_a_moved_recipe(host, tree)
    await eventually(lambda: host._work.waiting_to_merge == ("1",) and len(reviews(host)) == 2)
    await eventually(lambda: saved_waiting(store) == [("1", "booked")])
    await parts_of(host)[1].release()
    await eventually(lambda: host._board.get("1").merge == "merged")
    assert await quiet_within(1)
    commits = review_commits(store)
    reviewing.set()
    await host.close()

    [_, rerun] = reviews(host)
    assert reviewed(host) == [("1",), ("1",)]
    assert commits[first.id] == held
    assert not rerun.task.prompt.startswith(f"Review commit {held[-1][:7]}")


async def test_held_work_waiting_only_for_its_turn_to_ask_keeps_its_booking_and_lands_once() -> (
    None
):
    store, tree = FakeStore(), CommittingTree(WrittenCheckouts(), BASE_FILES)
    scripts = (claims_done, asks(), stalls(), stalls())
    host = await held_and_booked(store, tree, 1, *scripts, sleep=LengthSleep(NEED_WAIT_LIMIT))
    await send(host, AddTask(task=CODEC))
    asking = host._board.tasks[-1].id
    await send(host, RunTasks())
    await eventually(lambda: host._waits.needs is not None and host._waits.has_wait(asking))
    tree.move_base({"Dockerfile": MOVED_DOCKERFILE})
    parts_of(host)[0].run("stress", "nightly")
    await eventually(lambda: not parts_of(host)[1].held)
    host._work.release()
    await eventually(lambda: not host._work._releasing.running)
    assert host._board.get("1").status == "completed"
    assert saved_waiting(store) == [("1", "booked")]

    tree.move_base({"Dockerfile": BASE_DOCKERFILE})
    await send(host, RemoveTask(task_id=asking))
    await eventually(lambda: host._board.get("1").merge == "merged")
    assert await quiet_within(1)
    await host.close()

    assert reviewed(host) == [("1",)]


async def test_held_work_run_again_after_a_restart_at_its_wait_is_reviewed_once_as_new_work() -> (
    None
):
    store, checkouts, runtime = FakeStore(), WrittenCheckouts(), FakeBuildRuntime()
    tree = CommittingTree(checkouts, BASE_FILES)
    first = await held_and_booked(store, tree, 1, claims_done, stalls(), runtime=runtime)
    await lift_over_a_moved_recipe(first, tree)
    await eventually(lambda: [t.status for t in builder_tasks(first)] == ["running"])
    await eventually(lambda: store.saved[-1].waiting == ())
    await first.close()

    second = reviewed_host(
        store, tree, gives_up, claims_done, runtime=runtime, new_id=lambda: "session-2"
    )
    await second.open_latest()
    await built(second)
    await counted_on(second)
    image = rebased_for(second._keeper.id)
    await second._recipe_images.keep(image)
    await second._see_recipe(image)
    await eventually(lambda: second._board.get("1").merge == "merged")
    await eventually(lambda: len(reviews(second)) == 2)
    assert await quiet_within(1)
    await second.close()

    assert reviewed(second) == [("1",), ("1",)]


async def test_a_held_review_closes_when_its_tasks_end_while_the_forge_smith_never_answers() -> (
    None
):
    store, tree, reviewing = (
        FakeStore(),
        CommittingTree(WrittenCheckouts(), BASE_FILES),
        asyncio.Event(),
    )
    host = await held_and_booked(
        store, tree, 1, claims_done, stalls(), reviewers=(waits_for(reviewing),)
    )
    await lift_over_a_moved_recipe(host, tree)
    await eventually(lambda: [t.status for t in builder_tasks(host)] == ["running"])

    reviewing.set()
    await eventually(lambda: [state.status for state in reviews(host)] == ["completed"])
    assert await quiet_within(1)
    open_batches = lane_of(host).planner.open_batches
    held = parts_of(host)[1].held
    saved = store.saved[-1]
    await host.close()

    assert open_batches == ()
    assert saved.waiting == ()
    assert not held


def gives_up_fixing() -> Act:
    async def act(call: Call) -> TurnEndReason:
        await call("give_up", reason="Nothing to fix: the work it fixes ran again.")
        return "completed"

    return act


async def fix_from_a_rerun_review(task: RerunTask) -> list[tuple[str, str | None]]:
    store, checkouts, runtime = FakeStore(), WrittenCheckouts(), FakeBuildRuntime()
    tree, reporting = CommittingTree(checkouts, BASE_FILES), asyncio.Event()
    cast = Cast(
        {
            "habitat recipe was proven over": [rebases(runtime, checkouts)],
            "Add the protobuf codec": [ignore_awaited, ignore_awaited],
            "as bugs-reviewer": [
                finds(("Crash on empty input", "normal"), gate=reporting),
                finds(),
            ],
            "as tests-reviewer": [finds(), finds()],
            "Please fix the crash": [gives_up_fixing()],
        }
    )
    host = await held_and_booked(
        store,
        tree,
        1,
        *[cast] * 12,
        runtime=runtime,
        roles=ROLES_WITH_LENSES,
        triggers=LENS_TRIGGERS,
        reviewers=(files(("Fix the crash", "F1", "normal")),),
    )
    await lift_over_a_moved_recipe(host, tree)
    if task == "removed":
        await send(host, RemoveTask(task_id="1"))
    reporting.set()
    await eventually(lambda: [t.status for t in titled(host, "Fix the crash")] == ["gave_up"])
    await host.close()
    return [(f.title, f.outcome) for state in host._board.tasks for f in state.findings]


async def test_a_fix_filed_from_the_first_review_of_work_run_again_gives_up_its_finding() -> None:
    assert await fix_from_a_rerun_review("kept") == [GIVEN_UP]


async def test_a_fix_filed_from_the_first_review_of_work_removed_since_gives_up_its_finding() -> (
    None
):
    assert await fix_from_a_rerun_review("removed") == [GIVEN_UP]
