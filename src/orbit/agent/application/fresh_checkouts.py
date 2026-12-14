"""Fresh checkouts made from a workspace's mirror: the one rule the run mounts, the container
steps and the habitat checkouts share, that a checkout made under a name replaces one an earlier
orbit left under it; and the one shape the container steps and the habitat workflows share, a
checkout made for a piece of work and dropped as it ends."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from orbit.agent.application.cleanups import clean_up
from orbit.agent.application.ports import Checkouts


async def make_fresh_checkout(
    checkouts: Checkouts, workspace_id: str, commit: str, name: str
) -> str:
    """The path of a fresh checkout ``name`` of the workspace ``workspace_id`` at ``commit``,
    made through ``checkouts``, one left by an earlier orbit under its name dropped first.
    Raises :class:`TreeFailed` when git fails, dropping the leftover included."""
    left = await checkouts.find(workspace_id, name)
    if left is not None:
        await checkouts.drop(left)
    return await checkouts.make(workspace_id, commit, name)


@asynccontextmanager
async def enter_fresh_checkout(
    checkouts: Checkouts, workspace_id: str, commit: str, name: str
) -> AsyncIterator[str]:
    """The path of a fresh checkout made as :func:`make_fresh_checkout` makes it, dropped on
    the way out, however the body ends, cancellation included, the drop waited out and a
    failure of it recorded on the span current rather than raised. Raises
    :class:`TreeFailed` when git fails making it."""
    path = await make_fresh_checkout(checkouts, workspace_id, commit, name)
    try:
        yield path
    finally:
        await clean_up(checkouts.drop(path))
