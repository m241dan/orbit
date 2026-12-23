from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from orbit.agent.application.cleanups import clean_up
from orbit.agent.application.ports import Checkouts


async def make_fresh_checkout(
    checkouts: Checkouts, workspace_id: str, commit: str, name: str
) -> str:
    """The path of a fresh checkout ``name`` at ``commit``, one an earlier orbit left under its name
    dropped first. Raises :class:`TreeFailed` when git fails, dropping it included."""
    left = await checkouts.find(workspace_id, name)
    if left is not None:
        await checkouts.drop(left)
    return await checkouts.make(workspace_id, commit, name)


@asynccontextmanager
async def enter_fresh_checkout(
    checkouts: Checkouts, workspace_id: str, commit: str, name: str
) -> AsyncIterator[str]:
    """The path of a fresh checkout, dropped however the body ends, cancellation included, a failure
    to drop it recorded on the span current rather than raised. Raises :class:`TreeFailed` when git
    fails making it."""
    path = await make_fresh_checkout(checkouts, workspace_id, commit, name)
    try:
        yield path
    finally:
        await clean_up(checkouts.drop(path))
