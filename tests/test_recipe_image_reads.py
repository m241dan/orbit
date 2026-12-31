from dataclasses import replace

import pytest

from orbit.agent.application.container_steps import StepImages
from orbit.agent.application.ports import ReadFailed, StoreFailed, TreeFailed
from orbit.agent.application.recipe_images import RecipeImages, WorkRecipes
from orbit.agent.domain.habitats import HabitatOrigin, start_habitat
from orbit.agent.domain.recipes import (
    MAX_RECIPE_BYTES,
    UNPROVEN_RECIPE,
    RecipeImage,
    name_recipe,
    read_recipe,
)
from orbit.agent.domain.step_images import DigestSteps, StepsRefused
from tests.agent_fakes import FakeStore, FakeTree
from tests.habitat_fakes import FakeCheckouts

CONFIG = ".orbit/config.toml"
ROOT = "/state/checkouts/w1/coder"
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


def based_tree(**files: str) -> FakeTree:
    tree = FakeTree()
    tree.tracked[tree.base] = ["Dockerfile", *files]
    tree.files[tree.base, "Dockerfile"] = "FROM wolfi-base\n"
    tree.files.update({(tree.base, path): text for path, text in files.items()})
    return tree


def recipes_over(
    store: FakeStore, tree: FakeTree | None = None, checkouts: FakeCheckouts | None = None
) -> WorkRecipes:
    return WorkRecipes(RecipeImages(store), tree or based_tree(), checkouts or FakeCheckouts())


async def test_recipe_images_are_read_once_and_kept_newest() -> None:
    store = FakeStore()
    store.recipe_images = (IMAGE,)
    images = RecipeImages(store)
    await images.open()
    store.recipe_image_read_failure = "gone"
    again = replace(IMAGE, name="recipe:other")

    await images.keep(again)

    assert await images.list() == (IMAGE, again)
    assert list(store.recipe_images) == [IMAGE, again]
    assert await images.list_digests() == {"sha256:habitat-protoc", "sha256:slice-protoc"}


async def test_a_failed_read_of_the_images_is_tried_again_on_the_next_ask() -> None:
    store = FakeStore()
    store.recipe_image_read_failure = "locked"
    images = RecipeImages(store)

    with pytest.raises(ReadFailed, match="locked"):
        await images.open()
    store.recipe_image_read_failure = None
    store.recipe_images = (IMAGE,)

    assert await images.list() == (IMAGE,)


async def test_an_image_that_cant_be_kept_is_not_kept() -> None:
    store = FakeStore()
    images = RecipeImages(store)
    store.recipe_image_failure = "disk full"

    with pytest.raises(StoreFailed, match="disk full"):
        await images.keep(IMAGE)

    assert await images.list() == ()


async def test_work_carrying_a_proven_recipe_runs_on_its_image() -> None:
    store, checkouts = FakeStore(), FakeCheckouts()
    store.recipe_images = (IMAGE,)
    checkouts.copy_changes[ROOT] = {"Dockerfile": PROTOC}

    chosen = await recipes_over(store, checkouts=checkouts).choose(ROOT, PROVEN)

    assert chosen == DigestSteps("sha256:slice-protoc")
    assert checkouts.asked[-1] == (ROOT, (".dockerignore", CONFIG, "Containerfile", "Dockerfile"))


async def test_choosing_the_works_image_catches_the_mirror_up_once() -> None:
    store, checkouts = FakeStore(), FakeCheckouts()
    store.recipe_images = (IMAGE,)
    checkouts.starts[ROOT] = "start"
    checkouts.copy_changes[ROOT] = {"Dockerfile": PROTOC}

    await recipes_over(store, checkouts=checkouts).choose(ROOT, PROVEN)

    assert checkouts.syncs == [ROOT]
    assert checkouts.read_starts == ["start"]


async def test_work_reads_the_files_it_didnt_change_as_its_start_has_them() -> None:
    store = FakeStore()
    tree = based_tree(**{CONFIG: '[habitat]\ndockerfile = "docker/dev"\n', "docker/dev": PROTOC})

    chosen = await recipes_over(store, tree).choose(ROOT, PROVEN)

    assert chosen == DigestSteps("sha256:slice")


async def test_work_carrying_an_unproven_recipe_is_refused() -> None:
    checkouts = FakeCheckouts()
    checkouts.copy_changes[ROOT] = {".dockerignore": ".venv\n"}

    chosen = await recipes_over(FakeStore(), checkouts=checkouts).choose(ROOT, PROVEN)

    assert chosen == StepsRefused(UNPROVEN_RECIPE)


async def test_work_whose_files_cant_be_read_is_refused_saying_why() -> None:
    checkouts = FakeCheckouts()
    checkouts.read_failure = "no such checkout"

    chosen = await recipes_over(FakeStore(), checkouts=checkouts).choose(ROOT, PROVEN)

    assert chosen == StepsRefused(
        "Orbit couldn't read the habitat recipe of the work: no such checkout"
    )


async def test_work_whose_recipe_files_are_too_large_is_refused() -> None:
    checkouts = FakeCheckouts()
    checkouts.copy_changes[ROOT] = {"Dockerfile": "x" * (MAX_RECIPE_BYTES + 1)}

    chosen = await recipes_over(FakeStore(), checkouts=checkouts).choose(ROOT, PROVEN)

    assert isinstance(chosen, StepsRefused)
    assert f"past {MAX_RECIPE_BYTES}" in chosen.message


async def test_work_is_refused_while_the_images_kept_cant_be_read() -> None:
    store = FakeStore()
    store.recipe_image_read_failure = "locked"

    chosen = await recipes_over(store).choose(ROOT, PROVEN)

    assert chosen == StepsRefused("Orbit couldn't read the habitat recipe of the work: locked")


async def test_the_base_failing_to_read_refuses_the_work() -> None:
    tree = based_tree()
    tree.failures["base_commit"] = TreeFailed("no base")

    chosen = await recipes_over(FakeStore(), tree).choose(ROOT, PROVEN)

    assert chosen == StepsRefused("Orbit couldn't read the habitat recipe of the work: no base")


async def test_a_tasks_recipe_is_written_into_its_checkout_keeping_the_works_config() -> None:
    store, checkouts = FakeStore(), FakeCheckouts()
    recipe_config = '[habitat]\ntarget = "dev"\n'
    store.recipe_images = (replace(IMAGE, files={"Dockerfile": PROTOC, CONFIG: recipe_config}),)
    checkouts.copy_changes[ROOT] = {CONFIG: '[spec]\nfolder = "s"\n'}

    await recipes_over(store, checkouts=checkouts).write_task_recipe("s1", "3", ROOT)

    assert checkouts.written == [
        (
            ROOT,
            {
                "Dockerfile": PROTOC,
                CONFIG: '[spec]\nfolder = "s"\n\n[habitat]\ntarget = "dev"\n',
            },
        )
    ]


async def test_a_task_with_no_recipe_kept_has_nothing_written() -> None:
    store, checkouts = FakeStore(), FakeCheckouts()
    store.recipe_images = (IMAGE,)

    recipes = recipes_over(store, checkouts=checkouts)
    await recipes.write_task_recipe("s2", "3", ROOT)
    await recipes.write_task_recipe("s1", "4", ROOT)

    assert checkouts.written == []


async def test_step_images_without_a_site_choose_the_refused_image_for_work() -> None:
    images = StepImages()

    assert await images.choose_work_image(ROOT) == images.choose_image()
    assert await images.choose_work_check_image(ROOT, ()) == images.choose_image()
