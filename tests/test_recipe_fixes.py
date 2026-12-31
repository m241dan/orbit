import asyncio

from orbit.agent.application.ports import ContainerPlace
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.recipes import UNPROVEN_RECIPE, RecipeImage, name_recipe, read_recipe
from orbit.agent.domain.verification import StepFailed, StepOutcome, VerificationStep
from orbit.protocol import UNSETTLED_STATUSES, AddTask, RemoveTask, RunTasks, TurnEndReason
from tests.agent_fakes import Call, FakeStore, FakeTree, Script, claims_done, send
from tests.habitat_fakes import FakeBuildRuntime, PlacedSteps, WrittenCheckouts
from tests.habitat_hosts import built, detection_of, opening
from tests.merge_hold_helpers import NO_REVIEW
from tests.recipe_hosts import BASE_FILES, CODEC, LISTED, NEW_HABITAT, NEW_SLICE, PROTOC
from tests.recipe_trees import CommittingTree
from tests.waiting import eventually

FIXED_MAIN = "x = 2\n"


class LintFailingUntilFixed(PlacedSteps):
    """:class:`PlacedSteps` whose Lint fails in the coder's checkout until its ``src/main.py``
    is fixed."""

    def __init__(self, checkouts: WrittenCheckouts) -> None:
        super().__init__()
        self.checkouts = checkouts

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        outcome = await super().__call__(step, root, place)
        changes = self.checkouts.copy_changes.get(root, {})
        if step.name == "Lint" and root == FakeTree.path and FIXED_MAIN not in changes.values():
            return StepFailed("src/main.py: E501 line too long", 1)
        return outcome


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


async def test_the_fix_of_a_task_carrying_its_proven_recipe_lands_the_recipe() -> None:
    store, checkouts = FakeStore(), WrittenCheckouts()
    tree = CommittingTree(checkouts, BASE_FILES)
    checkouts.copy_changes[FakeTree.path] = {"Dockerfile": PROTOC}
    replies: list[str] = []

    async def fixes(call: Call) -> TurnEndReason:
        await call("get_task")
        checkouts.copy_changes[FakeTree.path] = {"Dockerfile": PROTOC, "src/main.py": FIXED_MAIN}
        replies.append((await call("complete_task", summary="Fix lint")).text)
        return "completed"

    host, _, _ = opening(
        FakeBuildRuntime(),
        LintFailingUntilFixed(checkouts),
        tree=tree,
        store=store,
        checkouts=checkouts,
        scripts=(claims_done, fixes),
        habitats=LISTED,
        triggers=NO_REVIEW,
    )
    await built(host)
    await send(host, AddTask(task=CODEC))
    await host._recipe_images.keep(proven_for(host._keeper.id, "1"))
    await send(host, RunTasks())
    await eventually(lambda: len(host._board.tasks) > 1 and bool(replies))
    await eventually(lambda: host._board.get("2").status not in UNSETTLED_STATUSES)

    assert host._board.get("1").status == "completed"
    assert host._board.get("2").fixes == "1"
    assert UNPROVEN_RECIPE not in replies[0]
    assert host._board.get("2").status == "completed"
    assert tree.read_at(tree.base)["Dockerfile"] == PROTOC
    record = detection_of(host).record
    assert record is not None
    assert (record.habitat_digest, record.slice_digest) == (NEW_HABITAT, NEW_SLICE)
    await host.close()


def fixes_lint(checkouts: WrittenCheckouts, replies: list[str]) -> Script:
    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        checkouts.copy_changes[FakeTree.path] = {"Dockerfile": PROTOC, "src/main.py": FIXED_MAIN}
        replies.append((await call("complete_task", summary="Fix lint")).text)
        return "completed"

    return script


def failing_host(checkouts: WrittenCheckouts, store: FakeStore, *scripts: Script) -> WorkspaceHost:
    checkouts.copy_changes[FakeTree.path] = {"Dockerfile": PROTOC}
    host, _, _ = opening(
        FakeBuildRuntime(),
        LintFailingUntilFixed(checkouts),
        tree=CommittingTree(checkouts, BASE_FILES),
        store=store,
        checkouts=checkouts,
        scripts=scripts,
        habitats=LISTED,
        triggers=NO_REVIEW,
    )
    return host


async def started_chain(host: WorkspaceHost) -> None:
    await built(host)
    await send(host, AddTask(task=CODEC))
    await host._recipe_images.keep(proven_for(host._keeper.id, "1"))
    await send(host, RunTasks())


async def test_a_fix_of_a_fix_of_a_task_carrying_its_proven_recipe_lands_the_recipe() -> None:
    store, checkouts, replies = FakeStore(), WrittenCheckouts(), list[str]()
    host = failing_host(checkouts, store, claims_done, claims_done, fixes_lint(checkouts, replies))

    await started_chain(host)
    await eventually(lambda: host._board.find("3") is not None)
    await eventually(lambda: host._board.get("3").status not in UNSETTLED_STATUSES)

    assert (host._board.get("2").fixes, host._board.get("3").fixes) == ("1", "2")
    assert UNPROVEN_RECIPE not in replies[0]
    assert host._board.get("3").status == "completed"
    tree = host._desk.agents.tree
    assert isinstance(tree, CommittingTree)
    assert tree.read_at(tree.base)["Dockerfile"] == PROTOC
    record = detection_of(host).record
    assert record is not None
    assert (record.habitat_digest, record.slice_digest) == (NEW_HABITAT, NEW_SLICE)
    await eventually(lambda: store.recipe_images == ())
    await host.close()


async def test_a_root_image_is_kept_while_its_fix_runs_and_deleted_once_the_chain_ends() -> None:
    store, checkouts = FakeStore(), WrittenCheckouts()
    gate, fixing = asyncio.Event(), asyncio.Event()

    async def gives_up_later(call: Call) -> TurnEndReason:
        await call("get_task")
        fixing.set()
        await gate.wait()
        await call("give_up", reason="The lint can't be fixed.")
        return "completed"

    host = failing_host(checkouts, store, claims_done, gives_up_later)
    await started_chain(host)
    await eventually(fixing.is_set)
    await host._save_tasks()
    await eventually(lambda: not host._recipe_cleanup.running)

    assert host._board.get("1").status == "unverified"
    assert len(store.recipe_images) == 1
    gate.set()
    await eventually(lambda: host._board.get("2").status == "gave_up")
    await eventually(lambda: store.recipe_images == ())
    await host.close()


def fixes_lint_once_let(
    checkouts: WrittenCheckouts, replies: list[str], fixing: asyncio.Event, gate: asyncio.Event
) -> Script:
    async def script(call: Call) -> TurnEndReason:
        await call("get_task")
        fixing.set()
        await gate.wait()
        checkouts.copy_changes[FakeTree.path] = {"Dockerfile": PROTOC, "src/main.py": FIXED_MAIN}
        replies.append((await call("complete_task", summary="Fix lint")).text)
        return "completed"

    return script


async def removed_while_fixing(host: WorkspaceHost, task_id: str) -> None:
    await send(host, RemoveTask(task_id=task_id))
    await host._save_tasks()
    await eventually(lambda: not host._recipe_cleanup.running)


async def test_removing_a_root_keeps_its_image_for_the_running_fix_which_lands_it() -> None:
    store, checkouts, replies = FakeStore(), WrittenCheckouts(), list[str]()
    gate, fixing = asyncio.Event(), asyncio.Event()
    fix = fixes_lint_once_let(checkouts, replies, fixing, gate)
    host = failing_host(checkouts, store, claims_done, fix)
    await started_chain(host)
    await eventually(fixing.is_set)

    await removed_while_fixing(host, "1")

    assert [image.task_id for image in store.recipe_images] == ["1"]
    gate.set()
    await eventually(lambda: host._board.get("2").status not in UNSETTLED_STATUSES)
    assert UNPROVEN_RECIPE not in replies[0]
    assert host._board.get("2").status == "completed"
    record = detection_of(host).record
    assert record is not None
    assert (record.habitat_digest, record.slice_digest) == (NEW_HABITAT, NEW_SLICE)
    await eventually(lambda: store.recipe_images == ())
    await host.close()


async def test_a_removed_roots_image_is_deleted_once_its_fix_gives_up() -> None:
    store, checkouts = FakeStore(), WrittenCheckouts()
    gate, fixing = asyncio.Event(), asyncio.Event()

    async def gives_up_later(call: Call) -> TurnEndReason:
        await call("get_task")
        fixing.set()
        await gate.wait()
        await call("give_up", reason="The lint can't be fixed.")
        return "completed"

    host = failing_host(checkouts, store, claims_done, gives_up_later)
    await started_chain(host)
    await eventually(fixing.is_set)
    await removed_while_fixing(host, "1")

    assert len(store.recipe_images) == 1
    gate.set()
    await eventually(lambda: host._board.get("2").status == "gave_up")
    await eventually(lambda: store.recipe_images == ())
    await host.close()


async def test_removing_the_middle_of_a_chain_keeps_the_root_image_for_the_fix_of_a_fix() -> None:
    store, checkouts, replies = FakeStore(), WrittenCheckouts(), list[str]()
    gate, fixing = asyncio.Event(), asyncio.Event()
    fix = fixes_lint_once_let(checkouts, replies, fixing, gate)
    host = failing_host(checkouts, store, claims_done, claims_done, fix)
    await started_chain(host)
    await eventually(fixing.is_set)

    await removed_while_fixing(host, "2")

    assert host._board.get("3").fixes == "1"
    assert [image.task_id for image in store.recipe_images] == ["1"]
    gate.set()
    await eventually(lambda: host._board.get("3").status not in UNSETTLED_STATUSES)
    assert UNPROVEN_RECIPE not in replies[0]
    assert host._board.get("3").status == "completed"
    await eventually(lambda: store.recipe_images == ())
    await host.close()
