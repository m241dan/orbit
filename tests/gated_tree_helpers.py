import asyncio
from collections.abc import Collection

from tests.agent_fakes import FakeTree


class GatedTree(FakeTree):
    """A tree whose blob reads wait for :attr:`gate`, noting in :attr:`reading` that one began."""

    def __init__(self) -> None:
        super().__init__()
        self.gate = asyncio.Event()
        self.reading = asyncio.Event()

    async def read_blobs(self, commit: str, paths: Collection[str]) -> dict[str, str]:
        self.reading.set()
        await self.gate.wait()
        return await super().read_blobs(commit, paths)
