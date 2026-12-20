"""The checkouts a workspace's habitat workflows build, prove and land in: one owner per
workspace, shared by the builder and its proposals, so each checkout it makes has a name of its
own for this orbit's life, and each is dropped the same way."""

from collections.abc import Mapping
from contextlib import AbstractAsyncContextManager

from orbit.agent.application.fresh_checkouts import enter_fresh_checkout
from orbit.agent.application.ports import Checkouts, CopyChanges
from orbit.agent.domain.mounts import name_checkout


class NumberedCheckouts:
    """Makes and drops the workspace ``workspace_id``'s habitat checkouts through
    ``checkouts``, each named for its kind and numbered from one count: the owner of that
    count."""

    def __init__(self, checkouts: Checkouts, workspace_id: str) -> None:
        self._checkouts = checkouts
        self._workspace_id = workspace_id
        self._made = 0

    def enter(self, base: str, kind: str) -> AbstractAsyncContextManager[str]:
        """The path of a fresh checkout at ``base``, named ``<kind>-<n>``, made and dropped as
        :func:`enter_fresh_checkout` makes and drops it: one left by an earlier orbit under its
        name dropped first, and this one dropped on the way out, a failure to drop it recorded
        on the span current rather than raised, so the outcome of the work done in it stands.
        Raises :class:`TreeFailed` when git fails making it."""
        return enter_fresh_checkout(self._checkouts, self._workspace_id, base, self.number(kind))

    def number(self, kind: str) -> str:
        """The name of the next checkout of ``kind``, ``<kind>-<n>``, as :func:`name_checkout`
        numbers it from this owner's count, so no two names it gives are alike."""
        self._made += 1
        return name_checkout(kind, self._made)

    async def read_changes(self, checkout: str, base: str) -> CopyChanges:
        """What ``checkout`` changed since the commit it shares with ``base``, as
        :meth:`Checkouts.read_changes` reads it. Raises :class:`TreeFailed` when git fails."""
        return await self._checkouts.read_changes(checkout, base)

    async def write_files(self, checkout: str, files: Mapping[str, str | None]) -> None:
        """Write ``files`` into ``checkout``, as :meth:`Checkouts.write_files` does. Raises
        :class:`TreeFailed` when git fails."""
        await self._checkouts.write_files(checkout, files)

    async def collect(self, checkout: str, message: str) -> str | None:
        """The commit of everything in ``checkout`` with ``message``, as
        :meth:`Checkouts.collect` makes it; none when there was nothing to commit. Raises
        :class:`TreeFailed` when git fails."""
        return await self._checkouts.collect(checkout, message)
