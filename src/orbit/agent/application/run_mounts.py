"""A run's mounts made real while habitats are enabled: the checkouts of the workspace's mirror
they name, made for the run or the coder's own, each bound at its own path, with the mirror bound
read-only beside them, as their alternates need it, and the uploads folder bound read-only while
it's a real directory in the workspace; the run's own checkouts dropped once it ends, however it
ends."""

from collections.abc import AsyncIterator, Sequence
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass

from orbit.agent.application.ports import (
    Checkouts,
    CoderTree,
    FindUploads,
    Publish,
    TempDirs,
    TreeFailed,
)
from orbit.agent.domain.containers import BindMount
from orbit.agent.domain.mounts import CODER, CheckoutMount, Mount, UploadsMount
from orbit.protocol import GIT_FAILED, ErrorOccurred

NO_CHECKOUT_WORKDIR = "/work"
"""The working directory, inside the container, of a run that mounts no checkout."""


@dataclass(frozen=True)
class RunPlace:
    """Where a run works: in ``root`` on the host, and in ``workdir`` in its container, which
    mounts ``binds``; ``uploads`` is where the run reads the uploads folder, if it mounts it."""

    root: str
    workdir: str
    binds: tuple[BindMount, ...]
    uploads: str | None = None


@dataclass(frozen=True)
class RunSite:
    """What a run's mounts are made with: the coder's ``tree``, readied for the coder's
    checkout, ``temp_dirs``, which make the host directory of a run that mounts no checkout, and
    ``publish``, which tells of a run's checkout that couldn't be dropped."""

    tree: CoderTree
    temp_dirs: TempDirs
    publish: Publish


class RunMounts:
    """Makes the mounts of runs in the workspace ``workspace_id``: its checkouts made by
    ``checkouts`` from its mirror at ``mirror``, and its uploads folder where ``uploads`` finds it
    as each run starts.

    Each run's own checkout is named for its kind and numbered, ``snapshot-3``, one left under
    that name by an earlier orbit dropped first.
    """

    def __init__(
        self, workspace_id: str, checkouts: Checkouts, mirror: str, uploads: FindUploads
    ) -> None:
        self.workspace_id = workspace_id
        self._checkouts = checkouts
        self._mirror = mirror
        self._find_uploads = uploads
        self._runs = 0

    @asynccontextmanager
    async def materialize(
        self, mounts: Sequence[Mount], site: RunSite, keep: bool
    ) -> AsyncIterator[RunPlace]:
        """The place a run with ``mounts`` works, made with ``site``: in its checkout, the
        coder's readied as :meth:`CoderTree.prepare` does with ``keep``, or a run's own made at
        its commit and dropped on the way out; without one, in a new temporary directory on the
        host, removed on the way out, and in :data:`NO_CHECKOUT_WORKDIR` in the container. Each
        checkout is bound at its own path as its mount says, the mirror read-only with them, and
        the uploads folder read-only at its mount's target, the place naming where the run reads
        it; when the folder is missing, a symlink or lies through one, it isn't bound at all.
        Runtime state is bound by whatever knows the runtime.

        Making a checkout raises :class:`TreeFailed` as the tree or the checkouts do, and making
        a temporary directory :class:`TempDirFailed`. A failure to drop a run's checkout is
        published rather than raised, so the run's result, or its exception, stands.
        """
        async with AsyncExitStack() as stack:
            checkouts = await self._enter_checkouts(stack, mounts, site, keep)
            mirror = (BindMount(self._mirror, self._mirror, "read-only"),) if checkouts else ()
            uploads = await self._bind_uploads(mounts)
            binds = (*checkouts, *mirror, *uploads)
            # Runs still run on the host, in ``root``, so they read the uploads where they're
            # stored; once runs start in containers, they read them at the bind's target,
            # UPLOADS_TARGET, and this becomes ``uploads[0].target``.
            read_at = uploads[0].source if uploads else None
            if checkouts:
                yield RunPlace(checkouts[0].source, checkouts[0].target, binds, read_at)
            else:
                root = await stack.enter_async_context(enter_temp_dir(site.temp_dirs))
                yield RunPlace(root, NO_CHECKOUT_WORKDIR, binds, read_at)

    async def _enter_checkouts(
        self, stack: AsyncExitStack, mounts: Sequence[Mount], site: RunSite, keep: bool
    ) -> tuple[BindMount, ...]:
        """The binds of the checkouts ``mounts`` name, each entered on ``stack`` as
        :meth:`_enter` makes it with ``site`` and ``keep``, at its own path."""
        return tuple(
            [
                BindMount(path, path, mount.mode)
                for mount in mounts
                if isinstance(mount, CheckoutMount)
                for path in [await stack.enter_async_context(self._enter(mount, site, keep))]
            ]
        )

    async def _bind_uploads(self, mounts: Sequence[Mount]) -> tuple[BindMount, ...]:
        """The binds of the uploads folder, read-only at the target of each uploads mount in
        ``mounts``; none when there's no such mount, or the folder isn't found."""
        targets = [mount.target for mount in mounts if isinstance(mount, UploadsMount)]
        source = await self._find_uploads() if targets else None
        if source is None:
            return ()
        return tuple(BindMount(source, target, "read-only") for target in targets)

    @asynccontextmanager
    async def _enter(self, mount: CheckoutMount, site: RunSite, keep: bool) -> AsyncIterator[str]:
        """The path of ``mount``'s checkout: the coder's, readied by ``site``'s tree with
        ``keep``; or a run's own, made now and dropped on the way out, publishing with
        ``site`` why it couldn't be."""
        if mount.target == CODER:
            yield await site.tree.prepare(keep)
            return
        path = await self._make(mount)
        try:
            yield path
        finally:
            await self._drop(path, site.publish)

    async def _make(self, mount: CheckoutMount) -> str:
        """A fresh checkout for ``mount``, at its commit, named for its target and numbered, one
        left by an earlier orbit under its name dropped first."""
        self._runs += 1
        name = f"{mount.target}-{self._runs}"
        left = await self._checkouts.find(mount.workspace_id, name)
        if left is not None:
            await self._checkouts.drop(left)
        return await self._checkouts.make(mount.workspace_id, mount.commit, name)

    async def _drop(self, path: str, publish: Publish) -> None:
        """Drop the run's checkout at ``path``, publishing why with ``publish`` if it can't
        be."""
        try:
            await self._checkouts.drop(path)
        except TreeFailed as exc:
            message = f"The checkout at {path} couldn't be dropped and is left over: {exc}"
            await publish(ErrorOccurred(code=GIT_FAILED, message=message))


@asynccontextmanager
async def enter_temp_dir(temp_dirs: TempDirs) -> AsyncIterator[str]:
    """A new empty directory from ``temp_dirs``, removed on the way out, however the body
    ends."""
    path = await temp_dirs.make()
    try:
        yield path
    finally:
        await temp_dirs.remove(path)
