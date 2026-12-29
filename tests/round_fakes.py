import asyncio
from datetime import timedelta

from orbit.agent.application.ports import ContainerPlace, RoundStart
from orbit.agent.domain.verification import StepOutcome, StepPassed, VerificationStep
from tests.agent_fakes import FakeTree


class FakeSleep:
    """A sleep noting each length it's asked for in :attr:`lengths`, ending only once
    :attr:`released` is set."""

    def __init__(self) -> None:
        self.lengths: list[timedelta] = []
        self.released = asyncio.Event()

    async def __call__(self, length: timedelta) -> None:
        self.lengths.append(length)
        await self.released.wait()


class Starts:
    """The round starts heard, in :attr:`heard`."""

    def __init__(self) -> None:
        self.heard: list[RoundStart] = []

    def __call__(self, start: RoundStart) -> None:
        self.heard.append(start)


class CountingTree(FakeTree):
    """A tree counting each read of its base commit in :attr:`base_reads`."""

    def __init__(self) -> None:
        super().__init__()
        self.base_reads = 0

    async def base_commit(self) -> str:
        self.base_reads += 1
        return await super().base_commit()


class HeldSteps:
    """A step runner whose runs wait until :attr:`released` is set, then pass; :attr:`started`
    is set as one starts, and each cancelled run is noted in :attr:`cancelled`."""

    def __init__(self) -> None:
        self.started = asyncio.Event()
        self.released = asyncio.Event()
        self.cancelled: list[str] = []

    async def __call__(
        self, step: VerificationStep, root: str, place: ContainerPlace
    ) -> StepOutcome:
        self.started.set()
        try:
            await self.released.wait()
        except asyncio.CancelledError:
            self.cancelled.append(step.name)
            raise
        return StepPassed("done")
