import asyncio

from orbit.agent.application.ports import ContainerPlace
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.recipes import UNPROVEN_RECIPE, RecipeImage, name_recipe, read_recipe
from orbit.agent.domain.verification import StepFailed, StepOutcome, VerificationStep
from orbit.protocol import UNSETTLED_STATUSES, AddTask, RemoveTask, RunTasks, TurnEndReason
from tests.agent_fakes import Call, FakeStore, FakeTree, claims_done, send
from tests.habitat_fakes import FakeBuildRuntime, PlacedSteps, WrittenCheckouts
from tests.habitat_hosts import built, opening
from tests.merge_hold_helpers import NO_REVIEW
from tests.recipe_hosts import BASE_FILES, CODEC, LISTED, NEW_HABITAT, NEW_SLICE, PROTOC
from tests.recipe_trees import CommittingTree
from tests.waiting import eventually

FIXED_MAIN = "x = 2\n"


class LintFailingUntilFixed(PlacedSteps):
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


async def test_removing_a_settled_root_keeps_the_recipe_image_its_running_fix_carries() -> None:
    store, checkouts = FakeStore(), WrittenCheckouts()
    gate, fixing = asyncio.Event(), asyncio.Event()
    replies: list[str] = []

    async def fixes_later(call: Call) -> TurnEndReason:
        await call("get_task")
        fixing.set()
        await gate.wait()
        checkouts.copy_changes[FakeTree.path] = {"Dockerfile": PROTOC, "src/main.py": FIXED_MAIN}
        replies.append((await call("complete_task", summary="Fix lint")).text)
        return "completed"

    checkouts.copy_changes[FakeTree.path] = {"Dockerfile": PROTOC}
    tree = CommittingTree(checkouts, BASE_FILES)
    host: WorkspaceHost
    host, _, _ = opening(
        FakeBuildRuntime(),
        LintFailingUntilFixed(checkouts),
        tree=tree,
        store=store,
        checkouts=checkouts,
        scripts=(claims_done, fixes_later),
        habitats=LISTED,
        triggers=NO_REVIEW,
    )
    await built(host)
    await send(host, AddTask(task=CODEC))
    await host._recipe_images.keep(proven_for(host._keeper.id, "1"))
    await send(host, RunTasks())
    await eventually(fixing.is_set)
    assert host._board.get("1").status == "unverified"
    assert host._board.get("2").fixes == "1"

    await send(host, RemoveTask(task_id="1"))
    await host._save_tasks()
    await eventually(lambda: not host._recipe_cleanup.running)

    assert [image.task_id for image in store.recipe_images] == ["1"]
    gate.set()
    await eventually(lambda: host._board.get("2").status not in UNSETTLED_STATUSES)
    assert UNPROVEN_RECIPE not in replies[0]
    assert host._board.get("2").status == "completed"
    assert tree.read_at(tree.base)["Dockerfile"] == PROTOC
    await host.close()
