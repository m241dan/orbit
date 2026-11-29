"""The batches the server keeps: starting one, its paths confined to the browsable root and
checked by what's at them, and listing them, each change told to every connection."""

import asyncio
from collections.abc import Callable
from pathlib import PurePath

from orbit.agent.application.browsing import Browsing
from orbit.agent.application.ports import BatchStore
from orbit.agent.application.workspace_source import WorkspaceSource
from orbit.agent.domain.batch_file import PathFacts, list_named_paths
from orbit.agent.domain.batches import check_batch_path, put_batch, start_batch
from orbit.protocol import BatchesChanged, Event
from orbit.protocol.batches import BatchSpec, BatchSummary


class Batches:
    """The batches kept in ``store``, read from it once first asked for, each change told with
    ``changed`` as a ``BatchesChanged`` holding them all; the paths a batch names are confined
    by ``browsing``, if given, and read by ``workspaces``. One is started at a time, as each
    reads the others across the store's awaits."""

    def __init__(
        self,
        store: BatchStore,
        workspaces: WorkspaceSource,
        browsing: Browsing | None,
        changed: Callable[[Event], None],
    ) -> None:
        self._store = store
        self._workspaces = workspaces
        self._browsing = browsing
        self._changed = changed
        self._kept: tuple[BatchSummary, ...] | None = None
        self._reading = asyncio.Lock()
        self._starting = asyncio.Lock()

    async def list_batches(self) -> tuple[BatchSummary, ...]:
        """Every batch kept, in the order they were started; raises :class:`ReadFailed` when
        the store can't read them."""
        async with self._reading:  # Read once, so a start meanwhile isn't read over.
            if self._kept is None:
                self._kept = tuple(await self._store.list_batches())
            return self._kept

    async def start(self, spec: BatchSpec) -> None:
        """Keep the batch ``spec`` starts, as :func:`start_batch` says, given what's at the
        paths it names, then tell every batch.

        Raises :class:`Refused` as :func:`start_batch` does, and as ``invalid`` for a path that
        isn't absolute or, with its symlinks followed, or its repository's top level, is
        outside the browsable root; and :class:`StoreFailed` when the store can't read or keep
        them.
        """
        facts = await self._read_facts(spec)
        async with self._starting:
            batch = start_batch(spec, await self.list_batches(), facts)
            await self._store.save_batch(batch)
            kept = put_batch(await self.list_batches(), batch)
            self._kept = kept
        self._changed(BatchesChanged(batches=kept))

    async def _read_facts(self, spec: BatchSpec) -> dict[str, PathFacts]:
        """What's at each path ``spec`` names, by the path as it names it, each confined first,
        as :meth:`start` says."""
        paths = list_named_paths(spec)
        for path in paths:
            check_batch_path(path, absolute=PurePath(path).is_absolute())
            await self._confine(path)
        facts = {path: await self._workspaces.read_path_facts(path) for path in paths}
        for found in facts.values():
            if found.kind == "repository":
                await self._confine(found.resolved)  # Its work tree may reach above the root.
        return facts

    async def _confine(self, path: str) -> None:
        """Refuse a batch naming ``path`` as ``invalid`` when it's outside the browsable root,
        if there is one, with its symlinks followed."""
        if self._browsing is not None:
            await self._browsing.confined(path)
