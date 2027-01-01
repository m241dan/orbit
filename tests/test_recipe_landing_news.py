from dataclasses import replace

from orbit.agent.application.check_slots import UNCAPPED
from orbit.agent.application.egress_refusals import RunAddresses
from orbit.agent.application.habitat_builder import BuilderParts, BuilderSite, HabitatBuilder
from orbit.agent.application.habitat_checkouts import NumberedCheckouts
from orbit.agent.application.habitat_detection import DetectionParts, HabitatDetection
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
from tests.recipe_hosts import BASE_DOCKERFILE, PROTOC
from tests.recipe_trees import CommittingTree

BASE = {"Dockerfile": BASE_DOCKERFILE}
RECIPE: dict[str, str | None] = {"Dockerfile": PROTOC}
SESSION = "s1"
TASKS = {"1": TaskState(id="1", task=TaskSpec(prompt="Add the codec."))}
PROVEN = replace(
    start_habitat("w1", HabitatOrigin("repository", "Dockerfile", None), ()),
    state="proven",
    habitat_digest="sha256:habitat",
    slice_digest="sha256:slice",
)
WITH_THE_RECORDS_SLICE = RecipeImage(
    name_recipe(read_recipe(RECIPE)),
    "sha256:habitat",
    "sha256:slice",
    PROVEN.allowed_hosts,
    4,
    SESSION,
    "1",
    RECIPE,
    name_recipe(read_recipe(dict(BASE))),
    "Dockerfile",
    None,
)


async def take_landed(image: RecipeImage) -> tuple[HabitatRecord | None, FakeStore]:
    store, checkouts = FakeStore(workspace_id="w1"), FakeCheckouts()
    store.recipe_images = (image,)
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
    tree.move_base({"Dockerfile": PROTOC})
    await RecipeLandings(parts).take()
    return detection.record, store


async def test_a_landed_recipe_with_the_records_slice_takes_its_new_verify_steps() -> None:
    confirmed = (VerificationStep("Tool", ("protoc", "--version")),)

    record, store = await take_landed(replace(WITH_THE_RECORDS_SLICE, verify=confirmed))

    assert record is not None
    assert record.verify == confirmed
    assert store.habitat_kept == record
    assert store.recipe_images == ()


async def test_a_landed_recipe_with_the_records_slice_and_steps_takes_its_hosts() -> None:
    image = replace(WITH_THE_RECORDS_SLICE, verify=PROVEN.verify, allowed_hosts=("pypi.org",))

    record, store = await take_landed(image)

    assert record is not None
    assert record.allowed_hosts == ("pypi.org",)
    assert store.recipe_images == ()
