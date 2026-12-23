from collections.abc import Mapping
from contextlib import AbstractAsyncContextManager

from orbit.agent.application.fresh_checkouts import enter_fresh_checkout
from orbit.agent.application.ports import Checkouts, CopyChanges
from orbit.agent.domain.mounts import name_checkout


class NumberedCheckouts:
    def __init__(self, checkouts: Checkouts, workspace_id: str) -> None:
        self._checkouts = checkouts
        self._workspace_id = workspace_id
        self._made = 0

    def enter(self, base: str, kind: str) -> AbstractAsyncContextManager[str]:
        """The path of a fresh checkout at ``base`` named for ``kind``, dropped on the way out as
        :func:`enter_fresh_checkout` drops it. Raises :class:`TreeFailed` when git fails."""
        return enter_fresh_checkout(self._checkouts, self._workspace_id, base, self.number(kind))

    def number(self, kind: str) -> str:
        self._made += 1
        return name_checkout(kind, self._made)

    async def read_changes(self, checkout: str, base: str) -> CopyChanges:
        """What ``checkout`` changed since the commit it shares with ``base``. Raises
        :class:`TreeFailed` when git fails."""
        return await self._checkouts.read_changes(checkout, base)

    async def write_files(self, checkout: str, files: Mapping[str, str | None]) -> None:
        """Write ``files`` into ``checkout``. Raises :class:`TreeFailed` when git fails."""
        await self._checkouts.write_files(checkout, files)

    async def collect(self, checkout: str, message: str) -> str | None:
        """The commit of everything in ``checkout``, none when there was nothing to commit. Raises
        :class:`TreeFailed` when git fails."""
        return await self._checkouts.collect(checkout, message)
