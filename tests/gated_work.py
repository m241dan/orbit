import asyncio
from collections.abc import Sequence


class GatedWork:
    """Work that records its runs and, once started, waits for ``gate``."""

    def __init__(self) -> None:
        self.runs: list[str] = []
        self.gate = asyncio.Event()
        self.started = asyncio.Event()

    async def __call__(self, name: str) -> None:
        self.runs.append(name)
        self.started.set()
        await self.gate.wait()


class BlockedRecovery:
    """Recovers nothing, but only once ``release`` is set; ``started`` is set once it's run."""

    def __init__(self) -> None:
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    async def __call__(self) -> Sequence[str]:
        self.started.set()
        await self.release.wait()
        return ()
