"""The batches the server keeps: starting one, and listing them, each change told to every
connection."""

import asyncio
from collections.abc import Callable

from orbit.agent.application.ports import BatchStore
from orbit.agent.domain.batches import start_batch
from orbit.protocol import BatchesChanged, Event
from orbit.protocol.batches import BatchSpec, BatchSummary


class Batches:
    """The batches kept in ``store``, read from it once first asked for, each change told with
    ``changed`` as a ``BatchesChanged`` holding them all; one is started at a time, as each
    reads the others across the store's awaits."""

    def __init__(self, store: BatchStore, changed: Callable[[Event], None]) -> None:
        self._store = store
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
        """Keep the batch ``spec`` starts, as :func:`start_batch` says, then tell every batch.

        Raises :class:`Refused` as :func:`start_batch` does, and :class:`StoreFailed` when the
        store can't read or keep them.
        """
        async with self._starting:
            batch = start_batch(spec, await self.list_batches())
            await self._store.save_batch(batch)
            kept = (*await self.list_batches(), batch)
            self._kept = kept
        self._changed(BatchesChanged(batches=kept))
