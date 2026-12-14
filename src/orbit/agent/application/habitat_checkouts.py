"""The checkouts a workspace's habitat workflows build, prove and land in: one owner per
workspace, shared by the builder and its proposals, so each checkout it makes has a name of its
own for this orbit's life, and each is dropped the same way."""

from collections.abc import Mapping

from orbit.agent.application.container_steps import clean_up
from orbit.agent.application.ports import Checkouts


class NumberedCheckouts:
    """Makes and drops the workspace ``workspace_id``'s habitat checkouts through
    ``checkouts``, each named for its kind and numbered from one count: the owner of that
    count."""

    def __init__(self, checkouts: Checkouts, workspace_id: str) -> None:
        self._checkouts = checkouts
        self._workspace_id = workspace_id
        self._made = 0

    async def make(self, base: str, kind: str) -> str:
        """The path of a fresh checkout at ``base``, named ``<kind>-<n>``, one left by an
        earlier orbit under its name dropped first. Raises :class:`TreeFailed` when git
        fails."""
        self._made += 1
        name = f"{kind}-{self._made}"
        left = await self._checkouts.find(self._workspace_id, name)
        if left is not None:
            await self._checkouts.drop(left)
        return await self._checkouts.make(self._workspace_id, base, name)

    async def drop(self, checkout: str) -> None:
        """Drop ``checkout``, waited out however often this is cancelled meanwhile, a git
        failure recorded on the span current rather than raised, so the outcome of the work
        done in it stands."""
        await clean_up(self._checkouts.drop(checkout))

    async def write_files(self, checkout: str, files: Mapping[str, str | None]) -> None:
        """Write ``files`` into ``checkout``, as :meth:`Checkouts.write_files` does. Raises
        :class:`TreeFailed` when git fails."""
        await self._checkouts.write_files(checkout, files)

    async def collect(self, checkout: str, message: str) -> str | None:
        """The commit of everything in ``checkout`` with ``message``, as
        :meth:`Checkouts.collect` makes it; none when there was nothing to commit. Raises
        :class:`TreeFailed` when git fails."""
        return await self._checkouts.collect(checkout, message)
