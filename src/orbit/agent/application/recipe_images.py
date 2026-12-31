import asyncio
from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from functools import partial

from orbit.agent.application.ports import (
    Checkouts,
    CoderTree,
    CopyChanges,
    FilesTooLarge,
    ReadFailed,
    RecipeImageStore,
    TreeFailed,
)
from orbit.agent.domain.checks import CONFIG_PATH
from orbit.agent.domain.habitats import HabitatRecord
from orbit.agent.domain.recipes import (
    MAX_RECIPE_BYTES,
    RecipeImage,
    carry_recipe_files,
    choose_work_image,
    drop_recipe_images,
    find_task_image,
    keep_recipe_image,
    list_recipe_digests,
    list_recipe_paths,
    read_recipe,
)
from orbit.agent.domain.step_images import DigestSteps, StepsRefused

ReadPaths = Callable[[Sequence[str]], Awaitable[Mapping[str, str | None]]]
"""The text of each of the paths given in a tree, or ``None`` for one it doesn't hold."""


async def read_recipe_files(read: ReadPaths) -> Mapping[str, str | None]:
    """The files a tree's recipe is read from, as ``read`` reads them: its config first, then
    every path :func:`list_recipe_paths` names under it."""
    config = (await read((CONFIG_PATH,))).get(CONFIG_PATH)
    return await read(list_recipe_paths(config))


async def read_commit_paths(
    tree: CoderTree, commit: str, paths: Sequence[str]
) -> Mapping[str, str | None]:
    found = await tree.read_blobs(commit, paths)
    return {path: found.get(path) for path in paths}


class RecipeImages:
    """The workspace's images proven for a task's own recipe, read from ``store`` as the
    workspace opens, or on the first ask before that, and kept there as each is proven."""

    def __init__(self, store: RecipeImageStore) -> None:
        self._store = store
        self._images: tuple[RecipeImage, ...] | None = None
        self._reading = asyncio.Lock()

    @property
    def known(self) -> tuple[RecipeImage, ...] | None:
        """The images kept, as last read; none before they've been read."""
        return self._images

    async def open(self) -> None:
        """Read the images kept. Raises :class:`ReadFailed` when they can't be read."""
        await self.list()

    async def list(self) -> tuple[RecipeImage, ...]:
        """The images kept, oldest first, read once. Raises :class:`ReadFailed` when they
        can't be read, on this call and each later one until a read succeeds."""
        async with self._reading:
            if self._images is None:
                self._images = tuple(await self._store.list_recipe_images())
            return self._images

    async def keep(self, image: RecipeImage) -> None:
        """Keep ``image``, newest. Raises :class:`StoreFailed` when it can't be kept, keeping
        nothing."""
        known = await self.list()
        await self._store.save_recipe_image(image)
        self._images = keep_recipe_image(known, image)

    async def drop(self, names: Collection[str]) -> None:
        """Delete the images of the recipes ``names``. Raises :class:`StoreFailed` when they
        can't be deleted, deleting none, and :class:`ReadFailed` when the images kept can't be
        read."""
        known = await self.list()
        await self._store.delete_recipe_images(names)
        self._images = drop_recipe_images(known, names)

    async def find_task_image(self, session_id: str, task_id: str) -> RecipeImage | None:
        return find_task_image(await self.list(), session_id, task_id)

    async def list_digests(self) -> frozenset[str]:
        return list_recipe_digests(await self.list())


@dataclass(frozen=True)
class WorkRecipes:
    """Reads the recipe of work in one of ``checkouts`` from its own files, against the commit it
    shares with the base of ``tree``, and chooses the image it runs on among ``images``."""

    images: RecipeImages
    tree: CoderTree
    checkouts: Checkouts

    async def choose(self, root: str, record: HabitatRecord | None) -> DigestSteps | StepsRefused:
        """The image the work in the checkout at ``root`` runs on, as :func:`choose_work_image`
        chooses it against the recipe of the commit the work shares with the base, so a base
        whose recipe moved since leaves work that didn't change its recipe on ``record``'s
        image; refused, saying why, when its files or the images kept can't be read."""
        try:
            base = await self.tree.base_commit()
            start, work_files = await self.read_work_recipe(root, base)
            base_files = await read_recipe_files(partial(read_commit_paths, self.tree, start))
            images = await self.images.list()
        except (TreeFailed, ReadFailed) as error:
            return StepsRefused(f"Orbit couldn't read the habitat recipe of the work: {error}")
        chosen = choose_work_image(read_recipe(work_files), read_recipe(base_files), record, images)
        return DigestSteps(chosen) if isinstance(chosen, str) else chosen

    async def write_task_recipe(self, session_id: str, task_id: str, root: str) -> tuple[str, ...]:
        """Write the recipe proven for the task ``task_id`` of the session ``session_id``, if
        any, into the checkout at ``root``, returning the paths written. Raises
        :class:`TreeFailed` when it can't be written, and :class:`ReadFailed` when the images
        kept can't be read."""
        image = await self.images.find_task_image(session_id, task_id)
        return () if image is None else await self.write_into(root, image)

    async def write_into(self, root: str, image: RecipeImage) -> tuple[str, ...]:
        """Write ``image``'s recipe files into the checkout at ``root``, its config keeping the
        work's own keys but the recipe's, returning the paths written. Raises :class:`TreeFailed`
        when they can't be read or written."""
        base = await self.tree.base_commit()
        work = await self.read_work_paths(root, base, (CONFIG_PATH,))
        files = carry_recipe_files(image.files, work[CONFIG_PATH])
        await self.checkouts.write_files(root, files)
        return tuple(sorted(files))

    async def read_work_paths(
        self, root: str, base: str, paths: Sequence[str]
    ) -> Mapping[str, str | None]:
        """The text of each of ``paths`` in the checkout at ``root``, committed or not, as the
        commit it shares with ``base`` has those it didn't change. Raises :class:`TreeFailed`
        when they can't be read, or hold more than :data:`MAX_RECIPE_BYTES`."""
        changes = _check_recipe_size(
            await self.checkouts.read_files(root, base, paths, MAX_RECIPE_BYTES)
        )
        return await self._keep_unchanged(changes, paths)

    async def read_work_recipe(self, root: str, base: str) -> tuple[str, Mapping[str, str | None]]:
        """The commit the work in the checkout at ``root`` shares with ``base``, and the files its
        recipe is read from, as :meth:`read_work_paths` reads them, the mirror caught up once.
        Raises :class:`TreeFailed` when they can't be read."""
        changes = _check_recipe_size(
            await self.checkouts.read_files(root, base, (CONFIG_PATH,), MAX_RECIPE_BYTES)
        )
        config = await self._keep_unchanged(changes, (CONFIG_PATH,))
        paths = list_recipe_paths(config[CONFIG_PATH])
        recipe = _check_recipe_size(
            await self.checkouts.read_files_since(root, changes.start, paths, MAX_RECIPE_BYTES)
        )
        return changes.start, await self._keep_unchanged(recipe, paths)

    async def _keep_unchanged(
        self, changes: CopyChanges, paths: Sequence[str]
    ) -> Mapping[str, str | None]:
        changed = {path: changes.files[path] for path in paths if path in changes.files}
        unchanged = [path for path in paths if path not in changed]
        kept = await read_commit_paths(self.tree, changes.start, unchanged) if unchanged else {}
        return {**kept, **changed}


def _check_recipe_size(changes: CopyChanges | FilesTooLarge) -> CopyChanges:
    if isinstance(changes, FilesTooLarge):
        raise TreeFailed(f"the recipe's files hold {changes.size} bytes, past {MAX_RECIPE_BYTES}")
    return changes
