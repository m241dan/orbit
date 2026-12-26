import asyncio
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager


class PendingWrites[K]:
    """Keys whose writes are under way: a write, once opened, names each key it writes as it
    learns it, and a reader of a named key waits until the write closes, however it ends,
    cancellation included."""

    def __init__(self) -> None:
        self._writes: dict[K, asyncio.Event] = {}

    @contextmanager
    def open(self) -> Iterator[Callable[[K], None]]:
        closed = asyncio.Event()
        try:
            yield lambda key: self._writes.__setitem__(key, closed)
        finally:
            closed.set()
            self._writes = {
                key: write for key, write in self._writes.items() if write is not closed
            }

    async def wait_for(self, keys: Iterable[K]) -> None:
        for key in keys:
            write = self._writes.get(key)
            if write is not None:
                await write.wait()
