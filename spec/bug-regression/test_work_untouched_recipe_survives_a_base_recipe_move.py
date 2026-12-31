from collections.abc import Collection
from dataclasses import replace

from orbit.agent.application.ports import CopyChanges, FilesTooLarge
from orbit.agent.application.recipe_images import RecipeImages, WorkRecipes
from orbit.agent.domain.habitats import HabitatOrigin, start_habitat
from orbit.agent.domain.recipes import UNPROVEN_RECIPE
from orbit.agent.domain.step_images import StepsRefused
from tests.agent_fakes import FakeStore, FakeTree
from tests.habitat_fakes import FakeCheckouts

ROOT = "/state/checkouts/w1/coder"
START = "start"
PROVEN = replace(
    start_habitat("w1", HabitatOrigin("repository", "Dockerfile", None), ()),
    state="proven",
    slice_digest="sha256:slice",
)


class CheckoutsStartingBehindTheBase(FakeCheckouts):
    async def read_files(
        self, path: str, base: str, names: Collection[str], max_bytes: int
    ) -> CopyChanges | FilesTooLarge:
        changes = await super().read_files(path, base, names, max_bytes)
        return changes if isinstance(changes, FilesTooLarge) else replace(changes, start=START)


def tree_whose_base_moved_its_recipe() -> FakeTree:
    tree = FakeTree()
    tree.tracked[START] = ["Dockerfile"]
    tree.files[START, "Dockerfile"] = "FROM wolfi-base\n"
    tree.tracked[tree.base] = ["Dockerfile"]
    tree.files[tree.base, "Dockerfile"] = "FROM wolfi-base\nRUN apk add protoc\n"
    return tree


async def test_work_that_never_touched_the_recipe_isnt_refused_after_the_base_changes_it() -> None:
    recipes = WorkRecipes(
        RecipeImages(FakeStore()),
        tree_whose_base_moved_its_recipe(),
        CheckoutsStartingBehindTheBase(),
    )

    chosen = await recipes.choose(ROOT, PROVEN)

    assert chosen != StepsRefused(UNPROVEN_RECIPE)
