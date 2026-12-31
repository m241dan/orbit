from dataclasses import replace

from orbit.agent.application.recipe_images import RecipeImages, WorkRecipes
from orbit.agent.domain.habitats import HabitatOrigin, start_habitat
from orbit.agent.domain.recipes import UNPROVEN_RECIPE, RecipeImage, name_recipe, read_recipe
from orbit.agent.domain.step_images import DigestSteps, StepsRefused
from tests.agent_fakes import FakeStore, FakeTree
from tests.habitat_fakes import FakeCheckouts

ROOT = "/state/checkouts/w1/coder"
START = "start"
PROTOC = "FROM wolfi-base\nRUN apk add protoc\n"
PROVEN = replace(
    start_habitat("w1", HabitatOrigin("repository", "Dockerfile", None), ()),
    state="proven",
    slice_digest="sha256:slice",
)
IMAGE = RecipeImage(
    name_recipe(read_recipe({"Dockerfile": PROTOC})),
    "sha256:habitat-protoc",
    "sha256:slice-protoc",
    (),
    1,
    "s1",
    "3",
    {"Dockerfile": PROTOC},
    name_recipe(read_recipe({})),
    "Dockerfile",
    None,
)


def recipes_over(store: FakeStore, tree: FakeTree, checkouts: FakeCheckouts) -> WorkRecipes:
    return WorkRecipes(RecipeImages(store), tree, checkouts)


def tree_whose_base_moved_its_recipe() -> FakeTree:
    tree = FakeTree()
    tree.tracked[tree.base] = ["Dockerfile"]
    tree.tracked[START] = ["Dockerfile"]
    tree.files[START, "Dockerfile"] = "FROM wolfi-base\n"
    tree.files[tree.base, "Dockerfile"] = "FROM wolfi-base\nRUN apk add go\n"
    return tree


def checkouts_started_behind(changes: dict[str, str | None]) -> FakeCheckouts:
    checkouts = FakeCheckouts()
    checkouts.starts[ROOT] = START
    checkouts.copy_changes[ROOT] = changes
    return checkouts


async def test_untouched_recipe_runs_on_the_records_image_after_the_base_moves_it() -> None:
    recipes = recipes_over(
        FakeStore(), tree_whose_base_moved_its_recipe(), checkouts_started_behind({})
    )

    chosen = await recipes.choose(ROOT, PROVEN)

    assert chosen == DigestSteps("sha256:slice")


async def test_work_that_changed_its_recipe_behind_a_moved_base_is_refused_without_its_image() -> (
    None
):
    checkouts = checkouts_started_behind({".dockerignore": ".venv\n"})
    recipes = recipes_over(FakeStore(), tree_whose_base_moved_its_recipe(), checkouts)

    chosen = await recipes.choose(ROOT, PROVEN)

    assert chosen == StepsRefused(UNPROVEN_RECIPE)


async def test_work_carrying_a_proven_recipe_behind_a_moved_base_runs_on_its_image() -> None:
    store = FakeStore()
    store.recipe_images = (IMAGE,)
    checkouts = checkouts_started_behind({"Dockerfile": PROTOC})

    chosen = await recipes_over(store, tree_whose_base_moved_its_recipe(), checkouts).choose(
        ROOT, PROVEN
    )

    assert chosen == DigestSteps("sha256:slice-protoc")
