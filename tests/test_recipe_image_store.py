from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import replace
from pathlib import Path

import pytest

from orbit.agent.application.ports import ReadFailed, SessionStore
from orbit.agent.domain.recipes import RecipeImage
from orbit.agent.domain.verification import VerificationStep
from orbit.agent.external.sqlite_store import SqliteStore
from orbit.agent.external.workspace_registry import WorkspaceRegistry
from tests.agent_fakes import FakeStore
from tests.store_views import database, open_view

IMAGE = RecipeImage(
    name="recipe:abc",
    habitat_digest="sha256:habitat-2",
    slice_digest="sha256:slice-2",
    allowed_hosts=("pypi.org",),
    proof_id=4,
    session_id="s1",
    task_id="3",
    files={"Containerfile": "FROM wolfi-base\n", ".dockerignore": None},
    base_recipe="recipe:base",
    dockerfile_path="Containerfile",
    target="test",
)

type MakeStore = Callable[[Path, str], Awaitable[SessionStore]]


@pytest.fixture
async def opened() -> AsyncIterator[list[SqliteStore]]:
    stores: list[SqliteStore] = []
    yield stores
    for store in stores:
        await store.close()


@pytest.fixture(params=["fake", "sqlite"])
def make_store(request: pytest.FixtureRequest, opened: list[SqliteStore]) -> MakeStore:
    async def make_fake(state: Path, workspace: str) -> SessionStore:
        return FakeStore(workspace_id=workspace)

    async def make_sqlite(state: Path, workspace: str) -> SessionStore:
        view = await open_view(state, state.parent / workspace)
        opened.append(view.store)
        return view

    return make_fake if request.param == "fake" else make_sqlite


async def test_a_recipe_image_kept_is_listed_whole(make_store: MakeStore, state: Path) -> None:
    store = await make_store(state, "a")

    await store.save_recipe_image(IMAGE)

    assert await store.list_recipe_images() == [IMAGE]


async def test_a_recipe_image_keeps_its_confirmed_verify_steps(
    make_store: MakeStore, state: Path
) -> None:
    store = await make_store(state, "a")
    step = VerificationStep("Tool", ("tool", "--version"), "nightly", ("src/*",), narrows=True)
    confirmed = replace(IMAGE, verify=(step,))

    await store.save_recipe_image(confirmed)

    assert await store.list_recipe_images() == [confirmed]


async def test_a_store_from_before_verify_steps_were_kept_lists_its_images_with_none(
    state: Path,
) -> None:
    store = await open_view(state, state.parent / "a")
    await store.save_recipe_image(IMAGE)
    await store.close()
    with database(state) as connection:
        connection.execute("ALTER TABLE recipe_images DROP COLUMN verify")
        connection.execute(
            "DELETE FROM schema_version WHERE version = (SELECT max(version) FROM schema_version)"
        )

    reopened = await open_view(state, state.parent / "a")
    try:
        assert await reopened.list_recipe_images() == [IMAGE]
    finally:
        await reopened.close()


async def test_recipe_images_are_listed_oldest_first_one_per_recipe(
    make_store: MakeStore, state: Path
) -> None:
    store = await make_store(state, "a")
    other = replace(IMAGE, name="recipe:other", proof_id=None)
    again = replace(IMAGE, slice_digest="sha256:again")

    for image in (IMAGE, other, again):
        await store.save_recipe_image(image)

    assert await store.list_recipe_images() == [other, again]


async def test_deleted_recipe_images_leave_the_others_and_ignore_those_not_kept(
    make_store: MakeStore, state: Path
) -> None:
    store = await make_store(state, "a")
    other = replace(IMAGE, name="recipe:other")
    for image in (IMAGE, other):
        await store.save_recipe_image(image)

    await store.delete_recipe_images({IMAGE.name, "recipe:never"})

    assert await store.list_recipe_images() == [other]


async def test_a_workspace_deletes_only_its_own_recipe_images(state: Path) -> None:
    first = await open_view(state, state.parent / "a")
    try:
        other = await WorkspaceRegistry(first.store).find_or_register(str(state.parent / "b"))
        second = first.store.workspace_view(other.workspace_id)
        await first.save_recipe_image(IMAGE)
        await second.save_recipe_image(IMAGE)

        await first.delete_recipe_images({IMAGE.name})

        assert await first.list_recipe_images() == []
        assert await second.list_recipe_images() == [IMAGE]
    finally:
        await first.close()


async def test_a_workspaces_recipe_images_arent_anothers(state: Path) -> None:
    first = await open_view(state, state.parent / "a")
    try:
        other = await WorkspaceRegistry(first.store).find_or_register(str(state.parent / "b"))
        second = first.store.workspace_view(other.workspace_id)
        await first.save_recipe_image(IMAGE)
        await second.save_recipe_image(replace(IMAGE, task_id="9"))

        assert await first.list_recipe_images() == [IMAGE]
        assert await second.list_recipe_images() == [replace(IMAGE, task_id="9")]
    finally:
        await first.close()


async def test_a_recipe_image_row_that_isnt_valid_fails_the_read_naming_it(state: Path) -> None:
    store = await open_view(state, state.parent / "a")
    try:
        await store.save_recipe_image(IMAGE)
        with database(state) as connection:
            connection.execute("UPDATE recipe_images SET files = '[1]'")

        with pytest.raises(
            ReadFailed, match="the image of the recipe recipe:abc isn't a valid record"
        ):
            await store.list_recipe_images()
    finally:
        await store.close()
