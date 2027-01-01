from dataclasses import dataclass, replace

from orbit.agent.application.check_slots import UNCAPPED
from orbit.agent.application.egress_refusals import RunAddresses
from orbit.agent.application.habitat_builder import BuilderParts, BuilderSite, HabitatBuilder
from orbit.agent.application.habitat_checkouts import NumberedCheckouts
from orbit.agent.application.habitat_detection import DetectionParts, HabitatDetection
from orbit.agent.application.ports import TreeFailed
from orbit.agent.application.recipe_images import RecipeImages, WorkRecipes
from orbit.agent.application.recipe_landings import RecipeLandingParts, RecipeLandings
from orbit.agent.application.run_site import RunSite
from orbit.agent.domain.habitats import HabitatOrigin, HabitatRecord, start_habitat
from orbit.agent.domain.recipes import RecipeImage, name_recipe, read_recipe
from orbit.agent.domain.verification import VerificationStep
from orbit.execution import ignore_awaited, ignore_change
from orbit.protocol import TaskSpec, TaskState
from orbit.tracing import NoTelemetry
from tests.agent_fakes import FakeStore
from tests.habitat_fakes import FakeBuildRuntime, FakeCheckouts, PlacedSteps
from tests.habitat_rebuild_helpers import LINT, NOW
from tests.recipe_hosts import BASE_DOCKERFILE, NEW_HABITAT, NEW_SLICE, PROTOC
from tests.recipe_trees import CommittingTree

BASE = {"Dockerfile": BASE_DOCKERFILE}
RECIPE: dict[str, str | None] = {"Dockerfile": PROTOC}
SESSION = "s1"
FIXES = {"1": None, "2": None, "3": "1", "4": "3"}
TASKS = {
    task_id: TaskState(id=task_id, task=TaskSpec(prompt="Add the codec."), fixes=fixes)
    for task_id, fixes in FIXES.items()
}
PROVEN = replace(
    start_habitat("w1", HabitatOrigin("repository", "Dockerfile", None), ()),
    state="proven",
    habitat_digest="sha256:habitat",
    slice_digest="sha256:slice",
)


def image_of(task_id: str, files: dict[str, str | None] = RECIPE) -> RecipeImage:
    return RecipeImage(
        name_recipe(read_recipe(files)),
        NEW_HABITAT,
        NEW_SLICE,
        ("pypi.org",),
        4,
        SESSION,
        task_id,
        files,
        name_recipe(read_recipe(dict(BASE))),
        "Dockerfile",
        None,
    )


@dataclass
class Landings:
    landings: RecipeLandings
    store: FakeStore
    tree: CommittingTree
    checkouts: FakeCheckouts
    detection: HabitatDetection

    @property
    def record(self) -> HabitatRecord:
        record = self.detection.record
        assert record is not None
        return record


async def landings_over(*images: RecipeImage) -> Landings:
    store, checkouts = FakeStore(workspace_id="w1"), FakeCheckouts()
    store.recipe_images = images
    tree = CommittingTree(checkouts, BASE)
    detection = HabitatDetection(DetectionParts("w1", None, tree, store, ignore_awaited))
    await detection.change(PROVEN)
    site = BuilderSite(
        RunSite(FakeBuildRuntime(), addresses=RunAddresses()),
        "tools",
        NumberedCheckouts(checkouts, "w1"),
        "/mirror",
        tree,
        PlacedSteps(),
        UNCAPPED,
    )
    builder = HabitatBuilder(
        BuilderParts(
            "w1",
            site,
            detection,
            None,
            lambda: (LINT,),
            store,
            ignore_change,
            lambda: NOW,
            NoTelemetry(),
        )
    )
    recipes = WorkRecipes(RecipeImages(store), tree, checkouts)
    parts = RecipeLandingParts(
        recipes, detection, builder, None, lambda: SESSION, lambda: NOW, TASKS.get
    )
    return Landings(RecipeLandings(parts), store, tree, checkouts, detection)


def land(made: Landings, files: dict[str, str]) -> None:
    made.tree.move_base(files)


async def test_a_landed_recipe_takes_its_image_as_the_repositorys_and_drops_it() -> None:
    made = await landings_over(image_of("1"))
    land(made, {"Dockerfile": PROTOC})

    await made.landings.take()

    assert (made.record.habitat_digest, made.record.slice_digest) == (NEW_HABITAT, NEW_SLICE)
    assert (made.record.allowed_hosts, made.record.proven_at) == (("pypi.org",), NOW)
    assert made.record.built_at_commit == made.tree.base
    assert made.store.habitat_kept == made.record
    assert made.store.recipe_images == ()


async def test_a_landed_recipe_proves_the_record_with_the_verify_steps_kept_with_it() -> None:
    confirmed = (VerificationStep("Tool", ("protoc", "--version")),)
    made = await landings_over(replace(image_of("1"), verify=confirmed))
    land(made, {"Dockerfile": PROTOC})

    await made.landings.take()

    assert made.record.verify == confirmed
    assert made.store.habitat_kept == made.record


async def test_a_landed_recipe_kept_without_verify_steps_keeps_the_records() -> None:
    made = await landings_over(image_of("1"))
    land(made, {"Dockerfile": PROTOC})

    await made.landings.take()

    assert made.record.verify == PROVEN.verify


async def test_a_landed_recipe_kept_without_steps_and_with_the_records_slice_is_only_dropped() -> (
    None
):
    made = await landings_over(
        replace(
            image_of("1"),
            habitat_digest="sha256:habitat",
            slice_digest="sha256:slice",
            allowed_hosts=PROVEN.allowed_hosts,
        )
    )
    land(made, {"Dockerfile": PROTOC})

    await made.landings.take()

    assert made.record == PROVEN
    assert made.store.recipe_images == ()


async def test_a_base_without_a_proven_recipe_takes_nothing() -> None:
    made = await landings_over(image_of("1"))

    await made.landings.take()

    assert made.record == PROVEN
    assert made.store.recipe_images == (image_of("1"),)


async def test_a_record_unsaved_keeps_the_image_and_the_next_take_finishes() -> None:
    made = await landings_over(image_of("1"))
    land(made, {"Dockerfile": PROTOC})
    made.store.habitat_failure = "disk full"

    await made.landings.take()

    assert made.record == PROVEN
    assert list(made.store.recipe_images) == [image_of("1")]
    made.store.habitat_failure = None
    await made.landings.take()
    assert made.record.slice_digest == NEW_SLICE
    assert made.store.recipe_images == ()


async def test_an_image_undeleted_after_the_record_took_it_is_only_deleted_next() -> None:
    made = await landings_over(image_of("1"))
    land(made, {"Dockerfile": PROTOC})
    made.store.recipe_image_delete_failure = "database locked"

    await made.landings.take()

    taken = made.record
    assert taken.slice_digest == NEW_SLICE
    assert list(made.store.recipe_images) == [image_of("1")]
    made.store.recipe_image_delete_failure = None
    made.store.habitat_failure = "would prove it again"
    await made.landings.take()
    assert made.record == taken
    assert made.store.recipe_images == ()


async def test_a_tasks_landable_recipes_are_those_proven_for_it_over_the_bases() -> None:
    moved = replace(image_of("1", {"Dockerfile": "FROM x\n"}), base_recipe="recipe:earlier")
    made = await landings_over(image_of("1"), moved, image_of("2", {"Dockerfile": "FROM y\n"}))
    made.checkouts.copy_changes[made.tree.path] = dict(RECIPE)
    await made.tree.prepare(True)
    await made.tree.commit("Add protoc")

    head, landable = await made.landings.list_landable(("1",), await made.tree.head())

    assert head == image_of("1").name
    assert landable == {image_of("1").name}


async def test_a_fix_and_a_fix_of_a_fix_may_land_the_recipe_proven_for_their_root() -> None:
    made = await landings_over(image_of("1"))
    made.checkouts.copy_changes[made.tree.path] = dict(RECIPE)
    await made.tree.prepare(True)
    await made.tree.commit("Add protoc")
    head = await made.tree.head()

    assert await made.landings.list_landable(("3",), head) == (
        image_of("1").name,
        frozenset({image_of("1").name}),
    )
    assert (await made.landings.list_landable(("4",), head))[1] == {image_of("1").name}
    assert await made.landings.list_landable(("2",), head) == (None, frozenset())


async def test_a_task_with_no_proven_recipe_reads_no_recipe() -> None:
    made = await landings_over(image_of("2"))

    assert await made.landings.list_landable(("1",), "c1") == (None, frozenset())
    assert made.tree.asked_read == []


async def test_images_unread_land_no_recipe() -> None:
    made = await landings_over(image_of("1"))
    made.store.recipe_image_read_failure = "database locked"

    assert await made.landings.list_landable(("1",), "c1") == (None, frozenset())
    assert await made.landings.find_moved("1", made.tree.path) is None


async def test_a_recipe_proven_over_a_base_recipe_since_changed_has_moved() -> None:
    made = await landings_over(image_of("1"))
    made.checkouts.copy_changes[made.tree.path] = dict(RECIPE)

    assert await made.landings.find_moved("1", made.tree.path) is None
    land(made, {"Dockerfile": "FROM wolfi-base:2\n"})
    moved = await made.landings.find_moved("1", made.tree.path)
    assert moved is not None and moved.rebase is not None
    assert PROTOC.rstrip() in moved.rebase
    assert await made.landings.find_moved("2", made.tree.path) is None
    fixing = await made.landings.find_moved("4", made.tree.path)
    assert fixing is not None and fixing.rebase == moved.rebase


async def test_the_first_held_piece_whose_recipe_moved_is_found_reading_the_work_once() -> None:
    made = await landings_over(image_of("1"), image_of("4"))
    made.checkouts.copy_changes[made.tree.path] = dict(RECIPE)
    land(made, {"Dockerfile": "FROM wolfi-base:2\n"})

    moved = await made.landings.find_first_moved(("2", "4", "1"), made.tree.path)

    assert moved is not None
    assert moved[0] == "4"
    assert moved[1].rebase is not None and PROTOC.rstrip() in moved[1].rebase
    assert made.checkouts.syncs == [made.tree.path]
    assert len(made.checkouts.asked) == 2


async def test_held_pieces_without_a_recipe_image_read_nothing() -> None:
    made = await landings_over(image_of("1"))
    land(made, {"Dockerfile": "FROM wolfi-base:2\n"})

    assert await made.landings.find_first_moved(("2",), made.tree.path) is None
    assert made.checkouts.syncs == []
    assert made.checkouts.asked == []
    assert made.tree.asked_read == []


async def test_held_pieces_none_of_whose_recipes_moved_tell_no_move() -> None:
    made = await landings_over(image_of("1"))
    made.checkouts.copy_changes[made.tree.path] = dict(RECIPE)

    assert await made.landings.find_first_moved(("2", "1", "3"), made.tree.path) is None
    assert made.checkouts.syncs == [made.tree.path]


async def test_recipes_unread_tell_no_move() -> None:
    made = await landings_over(image_of("1"))
    made.tree.failures["base_commit"] = TreeFailed("git failed")

    assert await made.landings.find_moved("1", made.tree.path) is None


async def test_the_ended_tasks_images_are_dropped_and_a_landed_one_taken() -> None:
    other_session = replace(image_of("3", {"Dockerfile": "FROM z\n"}), session_id="s2")
    live = image_of("2", {"Dockerfile": "FROM y\n"})
    dropped = image_of("4", {"Dockerfile": "FROM w\n"})
    made = await landings_over(image_of("1"), live, other_session, dropped)
    land(made, {"Dockerfile": PROTOC})

    await made.landings.clean_up(("2",))

    assert made.record.slice_digest == NEW_SLICE
    assert made.store.recipe_images == (live, other_session)


async def test_a_clean_up_whose_only_ended_image_landed_takes_it_and_leaves_none() -> None:
    made = await landings_over(image_of("1"))
    land(made, {"Dockerfile": PROTOC})

    await made.landings.clean_up(())

    assert made.record.slice_digest == NEW_SLICE
    assert made.store.recipe_images == ()


async def test_a_clean_up_with_every_task_live_changes_nothing() -> None:
    made = await landings_over(image_of("1"))
    land(made, {"Dockerfile": PROTOC})

    await made.landings.clean_up(("1",))

    assert made.record == PROVEN
    assert made.store.recipe_images == (image_of("1"),)


async def test_a_clean_up_that_cant_delete_keeps_the_images() -> None:
    made = await landings_over(image_of("1", {"Dockerfile": "FROM w\n"}))
    made.store.recipe_image_delete_failure = "database locked"

    await made.landings.clean_up(())

    assert len(made.store.recipe_images) == 1
    assert made.landings.known == made.store.recipe_images
