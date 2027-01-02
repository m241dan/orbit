import asyncio
from functools import partial

from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.habitat_waits import NEED_WAIT_LIMIT
from orbit.agent.domain.merge_holds import Hold
from orbit.agent.domain.pair_integration import LANDING_REBASING
from orbit.agent.domain.recipes import REBASE_NEEDS, RecipeImage, name_recipe, read_recipe
from orbit.agent.domain.summary_notes import SummaryNotes
from orbit.protocol import AddTask, RemoveTask, RunTasks, TurnEndReason
from orbit.protocol.habitats import word_habitat_pause
from tests.agent_fakes import Call, FakeStore, FakeTree, Script, claims_done, counted_on, send
from tests.habitat_fakes import FakeBuildRuntime, PlacedSteps, WrittenCheckouts
from tests.habitat_hosts import builder_tasks, built, opening
from tests.held_calls import LengthSleep
from tests.merge_hold_helpers import NO_REVIEW, STRESS, parts_of
from tests.pair_pods import PairedMail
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


async def held_beside_a_paused_wait(
    store: FakeStore, tree: CommittingTree, gate: asyncio.Event, first: Script = claims_done
) -> WorkspaceHost:
    """A host whose first task's work, carrying its proven recipe, waits under a stress hold,
    while the run pauses for the second task's need with the forge smith asked; returned once
    the base's recipe moved, the hold lifted and the work waiting tried to land."""
    store.holds = (HELD_BY_STRESS,)
    tree.checkouts.copy_changes[FakeTree.path] = {"Dockerfile": PROTOC}
    host, _, _ = opening(
        FakeBuildRuntime(),
        PlacedSteps(),
        tree=tree,
        store=store,
        checkouts=tree.checkouts,
        scripts=(first, asks(), waits_on(gate), waits_on(gate)),
        habitats=LISTED,
        sets=(STRESS,),
        triggers=NO_REVIEW,
        sleep=LengthSleep(NEED_WAIT_LIMIT),
    )
    await built(host)
    await counted_on(host)
    sets, holds = parts_of(host)
    await eventually(lambda: holds.held)
    await send(host, AddTask(task=CODEC))
    await host._recipe_images.keep(proven_for(host._keeper.id, "1"))
    await send(host, RunTasks())
    await eventually(lambda: host._work.waiting_to_merge == ("1",))
    await send(host, AddTask(task=CODEC))
    await send(host, RunTasks())
    await eventually(lambda: host._waits.needs is not None and host._waits.has_wait("2"))
    await eventually(lambda: len(builder_tasks(host)) == 1)
    tree.move_base({"Dockerfile": MOVED_DOCKERFILE})
    sets.run("stress", "nightly")
    await eventually(lambda: not holds.held)
    host._work.release()
    await eventually(lambda: not host._work._releasing.running)
    return host


async def test_held_works_rebase_waits_while_another_tasks_habitat_wait_is_kept() -> None:
    store, tree = FakeStore(), CommittingTree(WrittenCheckouts(), BASE_FILES)
    gate = asyncio.Event()
    host = await held_beside_a_paused_wait(store, tree, gate)
    try:
        wait = host._waits.wait
        assert wait is not None
        assert (wait.task_id, wait.state) == ("2", "paused")
        assert host._board.get("1").status == "completed"
        assert host._work.waiting_to_merge == ("1",)
        assert [image.task_id for image in store.recipe_images] == ["1"]
        assert len(builder_tasks(host)) == 1
    finally:
        gate.set()
        await host.close()


async def test_held_work_asks_for_its_rebase_once_another_tasks_wait_clears() -> None:
    store, tree = FakeStore(), CommittingTree(WrittenCheckouts(), BASE_FILES)
    gate = asyncio.Event()
    host = await held_beside_a_paused_wait(store, tree, gate)
    try:
        await send(host, RemoveTask(task_id="2"))
        await eventually(lambda: host._board.get("1").status == "pending")

        held = host._board.get("1")
        assert held.reason == word_habitat_pause(REBASE_NEEDS)
        wait = host._waits.wait
        assert wait is not None
        assert (wait.task_id, wait.needs) == ("1", REBASE_NEEDS)
        assert host._work.waiting_to_merge == ()
        assert [image.task_id for image in store.recipe_images] == ["1"]
        await eventually(
            lambda: any("Task 1's habitat recipe" in t.task.prompt for t in builder_tasks(host))
        )
    finally:
        gate.set()
        await host.close()


async def test_held_work_asked_for_its_rebase_forgets_its_summary_notes_with_its_piece() -> None:
    store, tree = FakeStore(), CommittingTree(WrittenCheckouts(), BASE_FILES)
    gate = asyncio.Event()
    summary = "Add the codec\nInterface changed: codec takes bytes\nConcern: retries aren't bounded"
    host = await held_beside_a_paused_wait(store, tree, gate, partial(claims_done, summary=summary))
    try:
        assert host._work._summary_notes == {
            "1": SummaryNotes(("codec takes bytes",), ("retries aren't bounded",))
        }
        await send(host, RemoveTask(task_id="2"))
        await eventually(lambda: host._board.get("1").status == "pending")

        assert host._work.waiting_to_merge == ()
        assert host._work._summary_notes == {}
        assert store.saved[-1].waiting == ()
    finally:
        gate.set()
        await host.close()


async def parked_beside_a_paused_wait(
    store: FakeStore, tree: CommittingTree, gate: asyncio.Event
) -> WorkspaceHost:
    """A host whose first task, paired, has its work, carrying its proven recipe, parked for its
    pair, while the run pauses for the second task's need with the forge smith asked; returned
    once the base's recipe moved."""
    tree.checkouts.copy_changes[FakeTree.path] = {"Dockerfile": PROTOC}
    host, _, _ = opening(
        FakeBuildRuntime(),
        PlacedSteps(),
        tree=tree,
        store=store,
        checkouts=tree.checkouts,
        scripts=(claims_done, asks(), waits_on(gate), waits_on(gate)),
        habitats=LISTED,
        triggers=NO_REVIEW,
        sleep=LengthSleep(NEED_WAIT_LIMIT),
    )
    await built(host)
    await counted_on(host)
    host._work._desk.pairs = PairedMail({"1"}, host._board.find)
    await send(host, AddTask(task=CODEC))
    await host._recipe_images.keep(proven_for(host._keeper.id, "1"))
    await send(host, RunTasks())
    await eventually(lambda: host._work.is_parked("1"))
    await send(host, AddTask(task=CODEC))
    await send(host, RunTasks())
    await eventually(lambda: host._waits.needs is not None and host._waits.has_wait("2"))
    await eventually(lambda: len(builder_tasks(host)) == 1)
    tree.move_base({"Dockerfile": MOVED_DOCKERFILE})
    return host


async def test_parked_works_rebase_waits_while_another_tasks_habitat_wait_is_kept() -> None:
    store, tree = FakeStore(), CommittingTree(WrittenCheckouts(), BASE_FILES)
    gate = asyncio.Event()
    host = await parked_beside_a_paused_wait(store, tree, gate)
    try:
        assert await host._work.land_parked("1") == LANDING_REBASING

        wait = host._waits.wait
        assert wait is not None
        assert (wait.task_id, wait.state) == ("2", "paused")
        assert host._board.get("1").status == "completed"
        assert host._work.is_parked("1")
        assert [image.task_id for image in store.recipe_images] == ["1"]
        assert len(builder_tasks(host)) == 1
    finally:
        gate.set()
        await host.close()


async def test_parked_work_asks_for_its_rebase_once_another_tasks_wait_clears() -> None:
    store, tree = FakeStore(), CommittingTree(WrittenCheckouts(), BASE_FILES)
    gate = asyncio.Event()
    host = await parked_beside_a_paused_wait(store, tree, gate)
    try:
        await host._work.land_parked("1")
        mail = host._work._desk.pairs
        assert isinstance(mail, PairedMail)
        notes_before = list(mail.parked)
        await send(host, RemoveTask(task_id="2"))
        await eventually(lambda: host._waits.wait is None)
        await eventually(lambda: mail.parked == [*notes_before, "1"])

        assert await host._work.land_parked("1") == LANDING_REBASING

        assert host._board.get("1").status == "pending"
        assert host._board.get("1").reason == word_habitat_pause(REBASE_NEEDS)
        wait = host._waits.wait
        assert wait is not None
        assert (wait.task_id, wait.needs) == ("1", REBASE_NEEDS)
        assert host._work.is_parked("1")
        assert [image.task_id for image in store.recipe_images] == ["1"]
        await eventually(
            lambda: any("Task 1's habitat recipe" in t.task.prompt for t in builder_tasks(host))
        )
    finally:
        gate.set()
        await host.close()
