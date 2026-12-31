import asyncio
from collections.abc import Callable, Collection
from dataclasses import replace
from typing import Any

from orbit.agent.application.ports import ContainerPlace
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.habitats import HABITAT_DOCKERFILE_REFUSAL
from orbit.agent.domain.merge_holds import Hold
from orbit.agent.domain.recipes import REBASE_NEEDS, RecipeImage, name_recipe, read_recipe
from orbit.agent.domain.verification import StepOutcome, VerificationStep
from orbit.protocol import (
    PROVER,
    UNSETTLED_STATUSES,
    AddTask,
    RemoveTask,
    RunTasks,
    TaskSpec,
    TurnEndReason,
)
from orbit.protocol.habitats import word_habitat_pause
from tests.agent_fakes import (
    Call,
    FakeStore,
    FakeTree,
    Script,
    claims_done,
    counted_on,
    gives_up,
    send,
    snapshot_of,
)
from tests.habitat_fakes import (
    HABITAT_ID,
    SLICE_ID,
    FakeBuildRuntime,
    PlacedSteps,
    WrittenCheckouts,
)
from tests.habitat_hosts import builder_tasks, built, detection_of, opening
from tests.merge_hold_helpers import NO_REVIEW, STRESS, parts_of
from tests.recipe_hosts import (
    BASE_FILES,
    CODEC,
    LISTED,
    NEW_HABITAT,
    NEW_SLICE,
    PROTOC,
    Rig,
    asked_and_proven,
    asks,
    commands,
    make_rig,
    proposes,
)
from tests.recipe_trees import CommittingTree
from tests.waiting import eventually

OWN_EDIT = f"{PROTOC}RUN apk add go\n"


def runs_command(replies: list[str]) -> Script:
    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        replies.append((await call("run_command", command="protoc --version")).text)
        await call("complete_task", summary="Use the codec")
        return "completed"

    return script


async def test_a_coders_proven_recipe_lands_with_its_change_and_the_next_coder_runs_on_it() -> None:
    replies: list[str] = []
    rig = await asked_and_proven(LISTED, runs_command(replies))

    assert rig.session._board.get("1").status == "completed"
    assert rig.tree.read_at(rig.tree.base)["Dockerfile"] == PROTOC
    assert (rig.record.habitat_digest, rig.record.slice_digest) == (NEW_HABITAT, NEW_SLICE)
    assert (rig.record.state, rig.record.dockerfile_path) == ("proven", "Dockerfile")
    assert rig.record.built_at_commit == rig.tree.base
    assert len(rig.runtime.builds) == 2
    assert rig.store.habitat_kept is not None
    assert rig.store.habitat_kept.slice_digest == NEW_SLICE
    assert rig.store.recipe_images == ()
    assert {NEW_HABITAT, NEW_SLICE} <= set(rig.runtime.images)
    assert HABITAT_ID not in rig.runtime.images
    await send(rig.session, AddTask(task=CODEC))
    await send(rig.session, RunTasks())
    await eventually(lambda: len(replies) == 1)
    assert rig.images_of("command")[-1] == (FakeTree.path, NEW_SLICE)
    await rig.session.close()


def drops(rig: list[Rig]) -> Script:
    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        rig[0].kept = rig[0].store.recipe_images
        await call("give_up", reason="The codec isn't needed after all.")
        return "completed"

    return script


async def test_a_dropped_change_takes_its_recipe_and_images_with_it() -> None:
    rig = await asked_and_proven(LISTED, rerun=drops)

    assert len(rig.kept) == 1
    assert rig.session._board.get("1").status == "gave_up"
    await eventually(lambda: rig.store.recipe_images == ())
    await eventually(lambda: NEW_SLICE not in rig.runtime.images)
    assert NEW_HABITAT not in rig.runtime.images
    assert (rig.record.habitat_digest, rig.record.slice_digest) == (HABITAT_ID, SLICE_ID)
    assert {HABITAT_ID, SLICE_ID} <= set(rig.runtime.images)
    await rig.session.close()


class EditingSteps(PlacedSteps):
    """:class:`PlacedSteps` that has the coder's checkout edit its Dockerfile once its claim's
    tests ran on the recipe proven for it, as a coder changing the recipe itself would."""

    def __init__(self) -> None:
        super().__init__()
        self.rig: list[Rig] = []

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        outcome = await super().__call__(step, root, place)
        if step.name == "Tests" and root == FakeTree.path and self.rig[0].kept:
            self.rig[0].checkouts.copy_changes[root] = {"Dockerfile": OWN_EDIT}
        return outcome


async def test_a_coders_own_edit_over_its_proven_recipe_is_refused_as_today() -> None:
    steps = EditingSteps()

    def rerun(made: list[Rig]) -> Script:
        steps.rig = made
        return commands(made)

    rig = await asked_and_proven(LISTED, rerun=rerun, steps=steps)

    ended = rig.session._board.get("1")
    assert ended.status == "unverified"
    assert ended.reason == HABITAT_DOCKERFILE_REFUSAL
    assert rig.tree.set_asides != []
    assert rig.tree.read_at(rig.tree.base)["Dockerfile"] != OWN_EDIT
    assert (rig.record.habitat_digest, rig.record.slice_digest) == (HABITAT_ID, SLICE_ID)
    await rig.session.close()


def proves(started: asyncio.Event, landed: asyncio.Event) -> Script:
    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        await call("run_command", command="protoc --version")
        started.set()
        await landed.wait()
        await call("run_command", command="protoc --version")
        return "completed"

    return script


def adds_a_prover(started: asyncio.Event) -> Callable[[list[Rig]], Script]:
    def rerun(rig: list[Rig]) -> Script:
        async def script(call: Call) -> TurnEndReason:
            await call("get_task")
            session = rig[0].session
            task = TaskSpec(prompt="Prove the finding.", role=PROVER, settings=CODEC.settings)
            await send(session, AddTask(task=task))
            await send(session, RunTasks())
            await started.wait()
            await call("complete_task", summary="Add the codec")
            return "completed"

        return script

    return rerun


async def test_a_prover_running_as_the_recipe_lands_stays_on_the_old_image_until_it_ends() -> None:
    started, landed = asyncio.Event(), asyncio.Event()
    rig = await asked_and_proven(LISTED, proves(started, landed), rerun=adds_a_prover(started))

    assert rig.record.slice_digest == NEW_SLICE
    landed.set()
    await eventually(lambda: rig.session._board.get("3").status not in UNSETTLED_STATUSES)
    proving = [image for root, image in rig.images_of("command") if root != FakeTree.path]
    assert proving == [SLICE_ID, SLICE_ID]
    await rig.session.close()


MOVED_DOCKERFILE = "FROM wolfi-base:2\n"


def moves_the_base(rig: list[Rig]) -> Script:
    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        made = rig[0]
        made.kept = made.store.recipe_images
        made.tree.move_base({"Dockerfile": MOVED_DOCKERFILE})
        await call("complete_task", summary="Add the codec")
        return "completed"

    return script


async def test_a_recipe_proven_over_a_base_recipe_that_moved_asks_the_forge_smith_again() -> None:
    made: list[Rig] = []
    rig = make_rig((asks(), proposes(made), moves_the_base(made), gives_up), made)
    await built(rig.session)
    await send(rig.session, AddTask(task=CODEC))
    await send(rig.session, RunTasks())
    statuses = ["completed", "gave_up"]
    await eventually(lambda: sorted(t.status for t in builder_tasks(rig.session)) == statuses)

    ended = rig.session._board.get("1")
    assert ended.status == "pending"
    assert ended.reason == word_habitat_pause(REBASE_NEEDS)
    again = rig.session._board.get("3")
    assert again.task.prompt.startswith(
        "Task 1's habitat recipe was proven over an earlier base, whose recipe has changed since"
    )
    assert f"Dockerfile:\n```\n{PROTOC.rstrip()}\n```" in again.task.prompt
    assert rig.tree.base == "base-moved"
    assert rig.tree.read_at(rig.tree.base)["Dockerfile"] == MOVED_DOCKERFILE
    assert (rig.record.habitat_digest, rig.record.slice_digest) == (HABITAT_ID, SLICE_ID)
    assert rig.store.recipe_images == rig.kept
    await rig.session.close()


def fails_to_save(rig: list[Rig]) -> Script:
    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        rig[0].store.habitat_failure = "disk full"
        await call("complete_task", summary="Add the codec")
        return "completed"

    return script


async def test_a_record_unsaved_after_the_merge_keeps_the_recipe_image_for_a_retry() -> None:
    replies: list[str] = []
    rig = await asked_and_proven(LISTED, runs_command(replies), rerun=fails_to_save)

    assert rig.session._board.get("1").status == "completed"
    assert rig.tree.read_at(rig.tree.base)["Dockerfile"] == PROTOC
    assert rig.record.slice_digest == SLICE_ID
    [kept] = rig.store.recipe_images
    rig.store.habitat_failure = None
    await send(rig.session, AddTask(task=CODEC))
    await eventually(lambda: rig.store.recipe_images == ())
    assert (rig.record.habitat_digest, rig.record.slice_digest) == (NEW_HABITAT, NEW_SLICE)
    assert kept.slice_digest == NEW_SLICE
    await rig.session.close()


HELD_BY_STRESS = Hold("stress", "base", "Stress tests", "2 stress tests failed", 1)


def listed_host(
    store: FakeStore, tree: CommittingTree, *scripts: Script, **options: Any
) -> WorkspaceHost:
    session, _, _ = opening(
        FakeBuildRuntime(),
        PlacedSteps(),
        tree=tree,
        store=store,
        checkouts=tree.checkouts,
        scripts=scripts,
        habitats=LISTED,
        sets=(STRESS,),
        triggers=NO_REVIEW,
        **options,
    )
    return session


async def test_held_work_carrying_its_proven_recipe_lands_on_its_image_after_a_restart() -> None:
    store, checkouts = FakeStore(), WrittenCheckouts()
    store.holds = (HELD_BY_STRESS,)
    tree = CommittingTree(checkouts, BASE_FILES)
    checkouts.copy_changes[FakeTree.path] = {"Dockerfile": PROTOC}
    first = listed_host(store, tree, claims_done)
    await built(first)
    await send(first, AddTask(task=CODEC))
    await first._recipe_images.keep(proven_for(first._keeper.id, "1"))
    await send(first, RunTasks())
    await eventually(lambda: first._board.get("1").status == "completed")
    assert (await snapshot_of(first)).waiting_to_merge == ("1",)
    await first.close()

    second = listed_host(store, tree, new_id=lambda: "session-2")
    await second.open_latest()
    await built(second)
    sets, holds = parts_of(second)
    await eventually(lambda: holds.held)
    await counted_on(second)
    sets.run("stress", "nightly")
    await eventually(lambda: store.recipe_images == ())

    record = detection_of(second).record
    assert record is not None
    assert (record.habitat_digest, record.slice_digest) == (NEW_HABITAT, NEW_SLICE)
    assert tree.read_at(tree.base)["Dockerfile"] == PROTOC
    await second.close()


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


async def test_an_image_whose_task_ended_unlanded_is_deleted_as_the_workspace_opens() -> None:
    store, checkouts = FakeStore(), WrittenCheckouts()
    tree = CommittingTree(checkouts, BASE_FILES)
    first = listed_host(store, tree, gives_up)
    await built(first)
    await send(first, AddTask(task=CODEC))
    await first._recipe_images.keep(proven_for(first._keeper.id, "1"))
    store.recipe_image_delete_failure = "database locked"
    await send(first, RunTasks())
    await eventually(lambda: first._board.get("1").status == "gave_up")
    await first.close()
    assert len(store.recipe_images) == 1
    store.recipe_image_delete_failure = None

    second = listed_host(store, tree, new_id=lambda: "session-2")
    await second.open_latest()
    await built(second)

    await eventually(lambda: store.recipe_images == ())
    await second.close()


class GatedStore(FakeStore):
    """A :class:`FakeStore` whose recipe images, once :attr:`gate` is set, are deleted only
    once it opens, each deletion noted in :attr:`deleting` as it starts."""

    def __init__(self) -> None:
        super().__init__()
        self.gate: asyncio.Event | None = None
        self.deleting: list[frozenset[str]] = []

    async def delete_recipe_images(self, names: Collection[str]) -> None:
        self.deleting.append(frozenset(names))
        if self.gate is not None:
            await self.gate.wait()
        await super().delete_recipe_images(names)


async def test_a_task_ending_while_images_are_deleted_has_its_own_deleted_next() -> None:
    store, checkouts = GatedStore(), WrittenCheckouts()
    host = listed_host(store, CommittingTree(checkouts, BASE_FILES))
    await built(host)
    await send(host, AddTask(task=CODEC))
    await send(host, AddTask(task=CODEC))
    first, second = proven_for(host._keeper.id, "1"), proven_for(host._keeper.id, "2")
    second = replace(second, name="recipe:second")
    await host._recipe_images.keep(first)
    await host._recipe_images.keep(second)
    store.gate = asyncio.Event()

    await send(host, RemoveTask(task_id="1"))
    await eventually(lambda: store.deleting == [{first.name}])
    await send(host, RemoveTask(task_id="2"))
    store.gate.set()

    await eventually(lambda: store.recipe_images == ())
    assert store.deleting == [{first.name}, {second.name}]
    await host.close()
