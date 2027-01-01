import asyncio
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from datetime import datetime
from functools import partial

from orbit.agent.application.habitat_builder import HabitatBuilder
from orbit.agent.application.habitat_detection import HabitatDetection, read_habitat_inputs
from orbit.agent.application.ports import ReadFailed, StoreFailed, TreeFailed
from orbit.agent.application.recipe_images import (
    WorkRecipes,
    read_commit_paths,
    read_recipe_files,
)
from orbit.agent.domain.habitat_settings import HabitatConfig
from orbit.agent.domain.habitat_waits import HabitatNeed
from orbit.agent.domain.recipes import (
    Recipe,
    RecipeImage,
    find_landed_image,
    find_moved_image,
    is_new_to_record,
    list_ended_images,
    list_landable_recipes,
    list_recipe_carriers,
    list_task_images,
    make_rebase_need,
    name_recipe,
    read_recipe,
    take_recipe_image,
)
from orbit.protocol import TaskState
from orbit.tracing import current_span


@dataclass(frozen=True)
class RecipeLandingParts:
    """What landing work with the recipe Orbit proved for its task uses: the work's ``recipes``,
    the habitat's ``detection`` and ``builder``, its ``config``, the id of the session open,
    ``session``, the ``clock``, and ``find_task``, which finds a task of the board by its id, to
    follow a fix up its chain to the task whose proven recipe it carries."""

    recipes: WorkRecipes
    detection: HabitatDetection
    builder: HabitatBuilder
    config: HabitatConfig | None
    session: Callable[[], str]
    clock: Callable[[], datetime]
    find_task: Callable[[str], TaskState | None]


@dataclass(frozen=True)
class _Base:
    commit: str
    recipe: Recipe


class RecipeLandings:
    """Lets work land with the habitat recipe Orbit proved for its task, or for a task up its
    chain of fixes, and takes that recipe's image as the repository's once it has landed. An
    image is deleted, and the images no one holds removed, once its recipe lands or its task ends
    without landing."""

    def __init__(self, parts: RecipeLandingParts) -> None:
        self._parts = parts
        self._turn = asyncio.Lock()

    @property
    def known(self) -> tuple[RecipeImage, ...] | None:
        return self._parts.recipes.images.known

    async def list_landable(
        self, task_ids: Sequence[str], head: str
    ) -> tuple[str | None, frozenset[str]]:
        """The name of the recipe at ``head`` and those the tasks ``task_ids`` may land with:
        none and no names when Orbit proved none for them or the tasks they fix, or the images
        kept can't be read. Raises :class:`TreeFailed` when the recipes can't be read."""
        images = await self._list_task_images(task_ids)
        if not images:
            return None, frozenset()
        base = await self._read_base()
        at_head = await read_recipe_files(
            partial(read_commit_paths, self._parts.recipes.tree, head)
        )
        return name_recipe(read_recipe(at_head)), list_landable_recipes(images, base.recipe)

    async def find_moved(self, task_id: str, root: str) -> HabitatNeed | None:
        """What the task ``task_id`` waits for when the work in its checkout at ``root`` carries
        the recipe Orbit proved for it, or for a task it fixes, over a base whose recipe has
        changed since; none when it doesn't, or its recipes can't be read, the failure recorded
        on the span current."""
        moved = await self.find_first_moved((task_id,), root)
        return None if moved is None else moved[1]

    async def find_first_moved(
        self, task_ids: Sequence[str], root: str
    ) -> tuple[str, HabitatNeed] | None:
        """The first of the tasks ``task_ids``, all held in the checkout at ``root``, whose work
        carries a recipe Orbit proved for it over a base whose recipe has changed since, and what
        it waits for, as :meth:`find_moved` tells it; the work is read once, and not at all when
        none of them has a recipe image."""
        try:
            held = await self._list_held_images(task_ids)
            return await self._find_first_moved(held, root) if held else None
        except TreeFailed as error:
            current_span().error(str(error), error)
            return None

    async def _find_first_moved(
        self, held: Sequence[tuple[str, tuple[RecipeImage, ...]]], root: str
    ) -> tuple[str, HabitatNeed] | None:
        base = await self._read_base()
        _, files = await self._parts.recipes.read_work_recipe(root, base.commit)
        work = read_recipe(files)
        moved = ((task_id, find_moved_image(images, work, base.recipe)) for task_id, images in held)
        return next(
            ((task_id, make_rebase_need(image)) for task_id, image in moved if image is not None),
            None,
        )

    async def take(self) -> None:
        """Take the image proven for the recipe the base now has, if any, as the repository's,
        then delete it; a failure is recorded on the span current, leaving the image for the next
        landing or check to take."""
        async with self._turn:
            try:
                await self._take(await self._read_base())
            except (TreeFailed, ReadFailed, StoreFailed) as error:
                current_span().error(str(error), error)

    async def clean_up(self, live: Collection[str]) -> None:
        """Delete the open session's images whose task, not among the ``live`` ones, which name
        each task up a live fix's chain too, ended
        without its recipe landing, taking the one whose recipe did, and remove the images no
        one holds; a failure is recorded on the span current."""
        async with self._turn:
            try:
                await self._clean_up(live)
            except (TreeFailed, ReadFailed, StoreFailed) as error:
                current_span().error(str(error), error)

    async def _clean_up(self, live: Collection[str]) -> None:
        if not await self._list_ended(live):
            return
        await self._take(await self._read_base())
        gone = await self._list_ended(live)
        if gone:
            await self._parts.recipes.images.drop({image.name for image in gone})
            await self._parts.builder.remove_superseded()

    async def _list_ended(self, live: Collection[str]) -> tuple[RecipeImage, ...]:
        images = await self._parts.recipes.images.list()
        return list_ended_images(images, self._parts.session(), live)

    async def _take(self, base: _Base) -> None:
        parts = self._parts
        images = parts.recipes.images
        landed = find_landed_image(await images.list(), base.recipe)
        record = parts.detection.record
        if landed is None or record is None:
            return
        if is_new_to_record(record, landed):
            tree = parts.recipes.tree
            inputs = await read_habitat_inputs(
                tree, base.commit, landed.dockerfile_path, parts.config
            )
            taken = take_recipe_image(record, landed, (base.commit, inputs), parts.clock())
            await parts.detection.change(taken)
        await images.drop((landed.name,))
        await parts.builder.remove_superseded()

    async def _list_task_images(self, task_ids: Collection[str]) -> tuple[RecipeImage, ...]:
        return self._pick_task_images(await self._list_images(), task_ids)

    async def _list_held_images(
        self, task_ids: Sequence[str]
    ) -> tuple[tuple[str, tuple[RecipeImage, ...]], ...]:
        images = await self._list_images()
        held = ((task_id, self._pick_task_images(images, (task_id,))) for task_id in task_ids)
        return tuple((task_id, picked) for task_id, picked in held if picked)

    def _pick_task_images(
        self, images: Sequence[RecipeImage], task_ids: Collection[str]
    ) -> tuple[RecipeImage, ...]:
        carriers = list_recipe_carriers(task_ids, self._parts.find_task)
        return list_task_images(images, self._parts.session(), carriers)

    async def _list_images(self) -> tuple[RecipeImage, ...]:
        try:
            return await self._parts.recipes.images.list()
        except ReadFailed as error:
            current_span().error(str(error), error)
            return ()

    async def _read_base(self) -> _Base:
        tree = self._parts.recipes.tree
        commit = await tree.base_commit()
        files = await read_recipe_files(partial(read_commit_paths, tree, commit))
        return _Base(commit, read_recipe(files))
