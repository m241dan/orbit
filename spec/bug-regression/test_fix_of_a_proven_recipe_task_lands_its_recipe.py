from orbit.agent.application.ports import ContainerPlace
from orbit.agent.domain.recipes import UNPROVEN_RECIPE, RecipeImage, name_recipe, read_recipe
from orbit.agent.domain.verification import StepFailed, StepOutcome, VerificationStep
from orbit.protocol import UNSETTLED_STATUSES, AddTask, RunTasks, TurnEndReason
from tests.agent_fakes import Call, FakeStore, FakeTree, claims_done, send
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
