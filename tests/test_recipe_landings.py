import asyncio
from collections.abc import Awaitable, Callable, Collection, Sequence
from dataclasses import replace
from typing import Any

from orbit.agent.application.landing import LandingRead
from orbit.agent.application.ports import ContainerPlace
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.containers import RUNNER_LABEL, WORKSPACE_LABEL
from orbit.agent.domain.habitat_waits import HabitatNeed, word_asked_work_kept
from orbit.agent.domain.habitats import HABITAT_DOCKERFILE_REFUSAL
from orbit.agent.domain.merge_holds import BlockingTask, FindingFix, Hold
from orbit.agent.domain.ownership import WorkspaceOwner
from orbit.agent.domain.pair_integration import LANDING_REBASING
from orbit.agent.domain.recipes import REBASE_NEEDS, RecipeImage, name_recipe, read_recipe
from orbit.agent.domain.verification import StepOutcome, VerificationStep
from orbit.protocol import (
    BUGS_REVIEWER,
    PROVER,
    UNSETTLED_STATUSES,
    AddTask,
    Event,
    Notice,
    RemoveTask,
    RunTasks,
    TaskListChanged,
    TaskSpec,
    TaskState,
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
    events_until,
    gives_up,
    send,
    snapshot_of,
)
from tests.habitat_fakes import (
    FAKE_RUNNER_ID,
    HABITAT_ID,
    SLICE_ID,
    FakeBuildRuntime,
    FakeImage,
    PlacedSteps,
    WrittenCheckouts,
)
from tests.habitat_hosts import builder_tasks, built, detection_of, opening
from tests.loop_quiet import quiet_within
from tests.merge_hold_helpers import NO_REVIEW, STRESS, parts_of
from tests.pair_pods import PairedMail
from tests.recipe_hosts import (
    BASE_FILES,
    CODEC,
    COPY,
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
from tests.recipe_trees import AsideTree, CommittingTree, SubjectReusingTree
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


async def test_a_coders_own_edit_over_its_proven_recipe_is_refused_as_before() -> None:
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
    store: FakeStore,
    tree: CommittingTree,
    *scripts: Script,
    runtime: FakeBuildRuntime | None = None,
    **options: Any,
) -> WorkspaceHost:
    session, _, _ = opening(
        runtime or FakeBuildRuntime(),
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


async def ended_unlanded(
    store: FakeStore, tree: CommittingTree, runtime: FakeBuildRuntime | None = None
) -> None:
    """Leave in ``store`` a closed session whose task gave up, the image proven for it kept."""
    first = listed_host(store, tree, gives_up, runtime=runtime)
    await built(first)
    await send(first, AddTask(task=CODEC))
    await first._recipe_images.keep(proven_for(first._keeper.id, "1"))
    store.recipe_image_delete_failure = "database locked"
    await send(first, RunTasks())
    await eventually(lambda: first._board.get("1").status == "gave_up")
    await first.close()
    assert len(store.recipe_images) == 1
    store.recipe_image_delete_failure = None


async def test_an_image_whose_task_ended_unlanded_is_deleted_as_the_workspace_opens() -> None:
    store, checkouts = FakeStore(), WrittenCheckouts()
    tree = CommittingTree(checkouts, BASE_FILES)
    await ended_unlanded(store, tree)

    second = listed_host(store, tree, new_id=lambda: "session-2")
    await second.open_latest()
    await built(second)

    await eventually(lambda: store.recipe_images == ())
    await second.close()


def assert_unchanged(store: FakeStore, runtime: FakeBuildRuntime) -> Callable[[], Awaitable[None]]:
    kept, record, images = store.recipe_images, store.habitat_kept, dict(runtime.images)
    assert len(kept) == 1

    async def check() -> None:
        await quiet_within(0.05)
        assert (store.recipe_images, store.habitat_kept, runtime.images) == (kept, record, images)

    return check


async def test_a_read_only_host_keeps_the_images_of_ended_tasks() -> None:
    store, checkouts, runtime = FakeStore(), WrittenCheckouts(), FakeBuildRuntime()
    tree = CommittingTree(checkouts, BASE_FILES)
    await ended_unlanded(store, tree, runtime)
    host = listed_host(
        store, tree, runtime=runtime, owner=WorkspaceOwner(pid=42), new_id=lambda: "session-2"
    )
    await host.open_latest()
    await host._recipe_images.open()
    unchanged = assert_unchanged(store, runtime)

    await send(host, AddTask(task=CODEC))

    await unchanged()
    await host.close()


def gives_up_when(gate: asyncio.Event, started: asyncio.Event) -> Script:
    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        started.set()
        await gate.wait()
        await call("give_up", reason="blocked")
        return "completed"

    return script


async def test_a_closing_host_keeps_the_images_of_ended_tasks() -> None:
    store, checkouts, runtime = FakeStore(), WrittenCheckouts(), FakeBuildRuntime()
    tree = CommittingTree(checkouts, BASE_FILES)
    await ended_unlanded(store, tree, runtime)
    gate, started = asyncio.Event(), asyncio.Event()
    host = listed_host(
        store, tree, gives_up_when(gate, started), runtime=runtime, new_id=lambda: "session-2"
    )
    store.recipe_image_delete_failure = "database locked"
    await host.open_latest()
    await built(host)
    await send(host, AddTask(task=CODEC))
    await send(host, RunTasks())
    await started.wait()
    await eventually(lambda: not host._recipe_cleanup.running)
    store.recipe_image_delete_failure = None
    unchanged = assert_unchanged(store, runtime)
    host._closing = True

    gate.set()
    await eventually(lambda: host._board.get("2").status == "gave_up")

    await unchanged()
    await host.close()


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


def seeded(runtime: FakeBuildRuntime, image: RecipeImage) -> RecipeImage:
    labels = {RUNNER_LABEL: FAKE_RUNNER_ID, WORKSPACE_LABEL: "w1"}
    runtime.images[image.habitat_digest] = FakeImage(labels)
    runtime.images[image.slice_digest] = FakeImage(labels, parent=image.habitat_digest)
    return image


async def test_a_removed_tasks_image_is_removed_while_a_pending_tasks_stays_kept() -> None:
    store, checkouts, runtime = FakeStore(), WrittenCheckouts(), FakeBuildRuntime()
    host = listed_host(store, CommittingTree(checkouts, BASE_FILES), runtime=runtime)
    await built(host)
    await send(host, AddTask(task=CODEC))
    await send(host, AddTask(task=CODEC))
    removed = seeded(runtime, proven_for(host._keeper.id, "1"))
    pending = seeded(
        runtime,
        replace(
            proven_for(host._keeper.id, "2"),
            name="recipe:pending",
            habitat_digest="sha256:pending-habitat",
            slice_digest="sha256:pending-slice",
        ),
    )
    await host._recipe_images.keep(removed)
    await host._recipe_images.keep(pending)

    await send(host, RemoveTask(task_id="1"))

    await eventually(lambda: store.recipe_images == (pending,))
    await eventually(lambda: NEW_SLICE not in runtime.images)
    assert NEW_HABITAT not in runtime.images
    assert {pending.habitat_digest, pending.slice_digest} <= set(runtime.images)
    assert await host._recipe_images.list_digests() == {
        pending.habitat_digest,
        pending.slice_digest,
    }
    await host.close()


async def held_with_proven_recipe(
    store: FakeStore, tree: CommittingTree, coders: int, *scripts: Script, **options: Any
) -> WorkspaceHost:
    """A host whose merges a stress hold holds, with ``coders`` tasks whose agents, and then the
    forge smith's, play ``scripts``, the first task's work carrying the recipe proven for it;
    returned once every task's work waits to merge."""
    store.holds = (HELD_BY_STRESS,)
    tree.checkouts.copy_changes[FakeTree.path] = {"Dockerfile": PROTOC}
    host = listed_host(store, tree, *scripts, **options)
    await built(host)
    await counted_on(host)
    await eventually(lambda: parts_of(host)[1].held)
    for _ in range(coders):
        await send(host, AddTask(task=CODEC))
    await host._recipe_images.keep(proven_for(host._keeper.id, "1"))
    await send(host, RunTasks())
    waiting = tuple(str(number) for number in range(1, coders + 1))
    await eventually(lambda: host._work.waiting_to_merge == waiting)
    return host


async def released(host: WorkspaceHost) -> None:
    host._work.release()
    await eventually(lambda: not host._work._releasing.running)


def assert_asks_the_smith_again(host: WorkspaceHost, tree: CommittingTree) -> None:
    held = host._board.get("1")
    assert held.status == "pending"
    assert held.reason == word_habitat_pause(REBASE_NEEDS)
    assert held.merge is None
    [smith] = builder_tasks(host)
    assert smith.task.prompt.startswith(
        "Task 1's habitat recipe was proven over an earlier base, whose recipe has changed since"
    )
    assert tree.set_asides == []
    assert tree.read_at(tree.base)["Dockerfile"] == MOVED_DOCKERFILE


async def test_held_work_whose_base_recipe_moved_waits_for_the_forge_smith_again() -> None:
    store, tree = FakeStore(), CommittingTree(WrittenCheckouts(), BASE_FILES)
    host = await held_with_proven_recipe(store, tree, 1, claims_done, gives_up)
    kept = store.recipe_images
    tree.move_base({"Dockerfile": MOVED_DOCKERFILE})

    parts_of(host)[0].run("stress", "nightly")
    await eventually(lambda: [t.status for t in builder_tasks(host)] == ["gave_up"])

    assert_asks_the_smith_again(host, tree)
    assert host._work.waiting_to_merge == ()
    assert store.recipe_images == kept
    await host.close()


async def test_stacked_work_beneath_which_the_base_recipe_moved_stays_waiting_with_it() -> None:
    store, tree = FakeStore(), CommittingTree(WrittenCheckouts(), BASE_FILES)
    host = await held_with_proven_recipe(store, tree, 2, claims_done, claims_done, gives_up)
    kept = store.recipe_images
    tree.move_base({"Dockerfile": MOVED_DOCKERFILE})

    parts_of(host)[0].run("stress", "nightly")
    await eventually(lambda: [t.status for t in builder_tasks(host)] == ["gave_up"])
    await released(host)

    assert_asks_the_smith_again(host, tree)
    assert host._work.waiting_to_merge == ("2",)
    assert host._board.get("2").merge is None
    assert store.recipe_images == kept
    await host.close()


REBASED = f"{MOVED_DOCKERFILE}RUN apk add protoc\n"


def rebases(runtime: FakeBuildRuntime, checkouts: WrittenCheckouts) -> Script:
    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        runtime.habitat_id, runtime.slice_id = NEW_HABITAT, NEW_SLICE
        checkouts.copy_changes[COPY] = {"Dockerfile": REBASED}
        await call("propose_habitat", dockerfile_path="Dockerfile", notes="Rebases protoc.")
        return "completed"

    return script


async def test_held_work_reruns_on_the_rebased_recipe_and_lands_with_the_work_above_it() -> None:
    store, checkouts, runtime = FakeStore(), WrittenCheckouts(), FakeBuildRuntime()
    tree = CommittingTree(checkouts, BASE_FILES)
    scripts = (claims_done, claims_done, rebases(runtime, checkouts), claims_done)
    host = await held_with_proven_recipe(store, tree, 2, *scripts, runtime=runtime)
    tree.move_base({"Dockerfile": MOVED_DOCKERFILE})

    parts_of(host)[0].run("stress", "nightly")
    landed = ("completed", "merged")
    await eventually(lambda: (host._board.get("1").status, host._board.get("1").merge) == landed)

    assert host._board.get("2").merge == "merged"
    assert host._work.waiting_to_merge == ()
    assert tree.read_at(tree.base)["Dockerfile"] == REBASED
    assert tree.set_asides == []
    await eventually(lambda: store.recipe_images == ())
    await host.close()


def lifts_the_hold(made: list[WorkspaceHost], tree: CommittingTree) -> Script:
    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        tree.move_base({"Dockerfile": MOVED_DOCKERFILE})
        sets, holds = parts_of(made[0])
        sets.run("stress", "nightly")
        await eventually(lambda: not holds.held)
        await call("complete_task", summary="Document the codec")
        return "completed"

    return script


async def test_work_landing_over_held_work_whose_base_recipe_moved_waits_with_it() -> None:
    store, tree = FakeStore(), CommittingTree(WrittenCheckouts(), BASE_FILES)
    made: list[WorkspaceHost] = []
    scripts = (claims_done, lifts_the_hold(made, tree), gives_up, claims_done)
    host = await held_with_proven_recipe(store, tree, 1, *scripts)
    made.append(host)
    kept = store.recipe_images

    await send(host, AddTask(task=CODEC))
    await send(host, RunTasks())
    await eventually(lambda: [t.status for t in builder_tasks(host)] == ["gave_up"])
    await eventually(lambda: not host._turns.running)

    assert_asks_the_smith_again(host, tree)
    assert host._board.get("2").status == "completed"
    assert host._work.waiting_to_merge == ("2",)
    assert host._board.get("2").merge is None
    assert store.recipe_images == kept
    await host.close()


FIX_THE_CRASH = BlockingTask(BUGS_REVIEWER, "1a2b3c4d", "Fix the crash", None)


def moves_the_base_and_lands(tree: CommittingTree) -> Script:
    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        tree.move_base({"Dockerfile": MOVED_DOCKERFILE})
        await call("complete_task", summary="Fix the crash")
        return "completed"

    return script


def waits_on(gate: asyncio.Event) -> Script:
    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        await gate.wait()
        return "completed"

    return script


def find_waiting_for_rebase(event: Event, task_id: str) -> TaskState | None:
    changed = event.changed if isinstance(event, TaskListChanged) else ()
    return next(
        (
            state
            for state in changed
            if (state.id, state.status, state.reason)
            == (task_id, "pending", word_habitat_pause(REBASE_NEEDS))
        ),
        None,
    )


async def test_a_holds_fix_over_held_work_whose_base_recipe_moved_lands_and_asks_the_smith() -> (
    None
):
    store, tree, gate = FakeStore(), AsideTree(WrittenCheckouts(), BASE_FILES), asyncio.Event()
    scripts = (claims_done, moves_the_base_and_lands(tree), waits_on(gate), waits_on(gate))
    host = await held_with_proven_recipe(store, tree, 1, *scripts)
    kept = store.recipe_images
    await parts_of(host)[1].hold_finding(FIX_THE_CRASH, FindingFix("2", "batch-1", "queued"))

    await send(host, AddTask(task=CODEC))
    await send(host, RunTasks())
    events = await events_until(host, lambda event: find_waiting_for_rebase(event, "1") is not None)
    await eventually(lambda: host._board.get("2").merge == "merged")
    await eventually(lambda: [t.status for t in builder_tasks(host)] == ["running"])

    held = find_waiting_for_rebase(events[-1], "1")
    assert held is not None
    assert held.merge is None
    assert host._board.get("1").merge is None
    wait = host._waits.wait
    assert wait is not None
    assert (wait.task_id, wait.needs) == ("1", REBASE_NEEDS)
    assert host._work.waiting_to_merge == ()
    assert store.recipe_images == kept
    [smith] = builder_tasks(host)
    assert smith.task.prompt.startswith("Task 1's habitat recipe was proven over an earlier base")
    gate.set()
    await host.close()


PROTOC_NEED = HabitatNeed(("protoc",), "It compiles .proto files.")


def pauses_another_and_lands(made: list[WorkspaceHost], tree: CommittingTree) -> Script:
    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        await made[0]._waits.ask("3", PROTOC_NEED)
        tree.move_base({"Dockerfile": MOVED_DOCKERFILE})
        await call("complete_task", summary="Fix the crash")
        return "completed"

    return script


async def fix_lands_beside_a_kept_wait(
    store: FakeStore, tree: CommittingTree, gate: asyncio.Event
) -> tuple[WorkspaceHost, str]:
    """A host whose first task's work, carrying its proven recipe, waits under a stress hold, and
    whose hold's fix, the second task, keeps the third task's paused habitat wait, the forge
    smith asked, then moves the base's recipe and lands; returned once the fix merged, with the
    tip of the first task's work."""
    made: list[WorkspaceHost] = []
    scripts = (claims_done, pauses_another_and_lands(made, tree), waits_on(gate), waits_on(gate))
    host = await held_with_proven_recipe(store, tree, 1, *scripts)
    made.append(host)
    held_tip = await tree.head()
    await parts_of(host)[1].hold_finding(FIX_THE_CRASH, FindingFix("2", "batch-1", "queued"))
    await send(host, AddTask(task=CODEC))
    await send(host, AddTask(task=CODEC))
    await send(host, RunTasks())
    await eventually(lambda: host._board.get("2").merge == "merged")
    await eventually(lambda: not host._turns.running)
    return host, held_tip


async def test_a_holds_fix_beside_another_tasks_kept_wait_keeps_the_held_work_beneath() -> None:
    store, tree, gate = FakeStore(), AsideTree(WrittenCheckouts(), BASE_FILES), asyncio.Event()
    host, held_tip = await fix_lands_beside_a_kept_wait(store, tree, gate)
    try:
        await released(host)

        wait = host._waits.wait
        assert wait is not None
        assert (wait.task_id, wait.state) == ("3", "paused")
        assert len(builder_tasks(host)) == 1
        held = host._board.get("1")
        assert (held.status, held.merge) == ("completed", None)
        assert host._work.waiting_to_merge == ("1",)
        assert [image.task_id for image in store.recipe_images] == ["1"]
        assert tree.read_at(tree.base)["Dockerfile"] == MOVED_DOCKERFILE
        assert [tip for _, tip in tree.restored_aside] == [held_tip]
    finally:
        gate.set()
        await host.close()


async def test_held_work_beneath_a_holds_fix_asks_for_its_rebase_once_the_kept_wait_clears() -> (
    None
):
    store, tree, gate = FakeStore(), AsideTree(WrittenCheckouts(), BASE_FILES), asyncio.Event()
    host, _ = await fix_lands_beside_a_kept_wait(store, tree, gate)
    try:
        await send(host, RemoveTask(task_id="3"))
        await eventually(lambda: host._board.get("1").status == "pending")

        assert host._board.get("1").reason == word_habitat_pause(REBASE_NEEDS)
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


FIX_REFUSED = "The fix's own change is refused."


async def refuse_the_fix(states: Sequence[TaskState], change: LandingRead) -> str | None:
    return FIX_REFUSED if states[-1].id == "2" else None


async def test_held_work_that_cant_come_back_after_a_holds_fix_lands_is_told_of() -> None:
    store, checkouts, runtime = FakeStore(), WrittenCheckouts(), FakeBuildRuntime()
    tree = CommittingTree(checkouts, BASE_FILES)
    scripts = (claims_done, moves_the_base_and_lands(tree), waits_on(asyncio.Event()))
    host = await held_with_proven_recipe(store, tree, 1, *scripts, runtime=runtime)
    original = await tree.head()
    tree.restores.append("refused")
    await parts_of(host)[1].hold_finding(FIX_THE_CRASH, FindingFix("2", "batch-1", "queued"))
    told = Notice(message=word_asked_work_kept("1", original))

    await send(host, AddTask(task=CODEC))
    await send(host, RunTasks())
    await events_until(host, lambda event: event == told)

    assert host._board.get("2").merge == "merged"
    assert tree.restored_aside == [("base-moved", original)]
    await host.close()


def commits_moves_the_base_and_lands(tree: CommittingTree) -> Script:
    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        tree.agent_commits += 1
        tree.move_base({"Dockerfile": MOVED_DOCKERFILE})
        await call("complete_task", summary="Fix the crash")
        return "completed"

    return script


async def test_held_work_comes_back_alone_after_a_holds_fix_reusing_its_subject_lands() -> None:
    store, tree = FakeStore(), SubjectReusingTree(WrittenCheckouts(), BASE_FILES)
    scripts = (claims_done, commits_moves_the_base_and_lands(tree), waits_on(asyncio.Event()))
    host = await held_with_proven_recipe(store, tree, 1, *scripts)
    original = await tree.head()
    await parts_of(host)[1].hold_finding(FIX_THE_CRASH, FindingFix("2", "batch-1", "queued"))

    await send(host, AddTask(task=CODEC))
    await send(host, RunTasks())
    await eventually(lambda: host._board.get("2").merge == "merged")
    await eventually(lambda: tree.restored_aside != [])

    assert tree.restored_aside == [("base-moved", original)]
    await host.close()


async def test_a_holds_refused_fix_over_held_work_leaves_its_commits_for_its_rerun() -> None:
    store, checkouts, runtime = FakeStore(), WrittenCheckouts(), FakeBuildRuntime()
    tree = CommittingTree(checkouts, BASE_FILES)
    scripts = (
        claims_done,
        moves_the_base_and_lands(tree),
        rebases(runtime, checkouts),
        claims_done,
    )
    host = await held_with_proven_recipe(store, tree, 1, *scripts, runtime=runtime)
    original = await tree.head()
    host._work._refuse_landing = refuse_the_fix  # type: ignore[method-assign]
    await parts_of(host)[1].hold_finding(FIX_THE_CRASH, FindingFix("2", "batch-1", "queued"))

    await send(host, AddTask(task=CODEC))
    await send(host, RunTasks())
    await eventually(lambda: host._board.get("2").reason == FIX_REFUSED)
    await eventually(lambda: [t.status for t in builder_tasks(host)] == ["completed"])
    await eventually(lambda: host._work.waiting_to_merge == ("1",))

    assert tree.restored_aside == []
    assert tree.set_asides == [(original, "c2")]
    [waiting] = host._work.waiting
    assert f"Subject of {original}" in waiting.subjects
    await host.close()


async def parked_with_proven_recipe(
    store: FakeStore, tree: CommittingTree, *scripts: Script, **options: Any
) -> WorkspaceHost:
    """A host whose first task, paired, has its work, carrying the recipe proven for it, parked
    for its pair, its agents and then the forge smith's playing ``scripts``."""
    tree.checkouts.copy_changes[FakeTree.path] = {"Dockerfile": PROTOC}
    host = listed_host(store, tree, *scripts, **options)
    await built(host)
    await counted_on(host)
    host._work._desk.pairs = PairedMail({"1"}, host._board.find)
    await send(host, AddTask(task=CODEC))
    await host._recipe_images.keep(proven_for(host._keeper.id, "1"))
    await send(host, RunTasks())
    await eventually(lambda: host._work.is_parked("1"))
    await eventually(lambda: not host._turns.running)
    return host


async def test_parked_work_whose_base_recipe_moved_stays_parked_and_asks_the_smith() -> None:
    store, tree = FakeStore(), CommittingTree(WrittenCheckouts(), BASE_FILES)
    host = await parked_with_proven_recipe(store, tree, claims_done, gives_up)
    kept = store.recipe_images
    tree.move_base({"Dockerfile": MOVED_DOCKERFILE})

    assert await host._work.land_parked("1") == LANDING_REBASING
    await eventually(lambda: [t.status for t in builder_tasks(host)] == ["gave_up"])

    parked = host._board.get("1")
    assert parked.status == "pending"
    assert parked.reason == word_habitat_pause(REBASE_NEEDS)
    assert parked.merge is None
    assert host._work.is_parked("1")
    assert store.recipe_images == kept
    [smith] = builder_tasks(host)
    assert smith.task.prompt.startswith("Task 1's habitat recipe was proven over an earlier base")
    assert tree.read_at(tree.base)["Dockerfile"] == MOVED_DOCKERFILE
    await host.close()


async def test_parked_work_carrying_its_proven_recipe_over_the_base_recipe_lands() -> None:
    store, tree = FakeStore(), CommittingTree(WrittenCheckouts(), BASE_FILES)
    host = await parked_with_proven_recipe(store, tree, claims_done)

    assert await host._work.land_parked("1") is None

    assert host._board.get("1").merge == "merged"
    assert not host._work.is_parked("1")
    assert tree.read_at(tree.base)["Dockerfile"] == PROTOC
    assert builder_tasks(host) == []
    await host.close()


async def test_removing_the_task_waiting_for_its_rebase_lets_the_work_waiting_try_to_land() -> None:
    store, tree = FakeStore(), CommittingTree(WrittenCheckouts(), BASE_FILES)
    host = await held_with_proven_recipe(store, tree, 2, claims_done, claims_done, gives_up)
    tree.move_base({"Dockerfile": MOVED_DOCKERFILE})
    parts_of(host)[0].run("stress", "nightly")
    await eventually(lambda: [t.status for t in builder_tasks(host)] == ["gave_up"])

    await send(host, RemoveTask(task_id="1"))
    await released(host)

    assert host._board.get("2").merge == "blocked"
    assert host._work.waiting_to_merge == ()
    await eventually(lambda: store.recipe_images == ())
    await host.close()
