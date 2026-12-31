import asyncio

from orbit.agent.domain.habitat_waits import NEED_WAIT_LIMIT
from orbit.agent.domain.merge_holds import Hold
from orbit.agent.domain.recipes import RecipeImage, name_recipe, read_recipe
from orbit.protocol import AddTask, RunTasks, TurnEndReason
from tests.agent_fakes import Call, FakeStore, FakeTree, Script, claims_done, counted_on, send
from tests.habitat_fakes import FakeBuildRuntime, PlacedSteps, WrittenCheckouts
from tests.habitat_hosts import builder_tasks, built, opening
from tests.held_calls import LengthSleep
from tests.merge_hold_helpers import NO_REVIEW, STRESS, parts_of
from tests.recipe_hosts import (
    BASE_FILES,
    CODEC,
    LISTED,
    NEW_HABITAT,
    NEW_SLICE,
    PROTOC,
    asks,
)
from tests.recipe_trees import CommittingTree
from tests.waiting import eventually

HELD_BY_STRESS = Hold("stress", "base", "Stress tests", "2 stress tests failed", 1)
MOVED_DOCKERFILE = "FROM wolfi-base:2\n"


def proven_for(session_id: str, task_id: str) -> RecipeImage:
    files: dict[str, str | None] = {"Dockerfile": PROTOC}
    return RecipeImage(
        name_recipe(read_recipe(files)),
        NEW_HABITAT,
        NEW_SLICE,
        (),
        None,
        session_id,
        task_id,
        files,
        name_recipe(read_recipe(dict(BASE_FILES))),
        "Dockerfile",
        None,
    )


def waits_on(gate: asyncio.Event) -> Script:
    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        await gate.wait()
        return "completed"

    return script


async def test_held_works_rebase_ask_keeps_another_tasks_paused_habitat_wait() -> None:
    store, tree = FakeStore(), CommittingTree(WrittenCheckouts(), BASE_FILES)
    store.holds = (HELD_BY_STRESS,)
    tree.checkouts.copy_changes[FakeTree.path] = {"Dockerfile": PROTOC}
    gate = asyncio.Event()
    host, _, _ = opening(
        FakeBuildRuntime(),
        PlacedSteps(),
        tree=tree,
        store=store,
        checkouts=tree.checkouts,
        scripts=(claims_done, asks(), waits_on(gate), waits_on(gate)),
        habitats=LISTED,
        sets=(STRESS,),
        triggers=NO_REVIEW,
        sleep=LengthSleep(NEED_WAIT_LIMIT),
    )
    await built(host)
    await counted_on(host)
    await eventually(lambda: parts_of(host)[1].held)
    await send(host, AddTask(task=CODEC))
    await host._recipe_images.keep(proven_for(host._keeper.id, "1"))
    await send(host, RunTasks())
    await eventually(lambda: host._work.waiting_to_merge == ("1",))

    await send(host, AddTask(task=CODEC))
    await send(host, RunTasks())
    await eventually(lambda: host._waits.needs is not None and host._waits.has_wait("2"))
    await eventually(lambda: len(builder_tasks(host)) == 1)
    tree.move_base({"Dockerfile": MOVED_DOCKERFILE})
    parts_of(host)[0].run("stress", "nightly")
    await eventually(lambda: not parts_of(host)[1].held)
    host._work.release()
    await eventually(lambda: not host._work._releasing.running)

    try:
        wait = host._waits.wait
        assert wait is not None
        assert (wait.task_id, wait.state) == ("2", "paused")
        assert host._board.get("2").status == "pending"
        assert host._board.get("1").status == "completed"
        assert host._work.waiting_to_merge == ("1",)
        assert await host._recipe_images.find_task_image(host._keeper.id, "1") is not None
    finally:
        gate.set()
        await host.close()
