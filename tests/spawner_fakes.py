import asyncio
import contextlib
from collections.abc import AsyncIterator, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, replace

from orbit.agent.application.ports import (
    ContainerPlace,
    ProcessInput,
    RunningProcess,
    SpawnOptions,
)
from orbit.agent.domain.cgroup_memory import ProcessEnding
from orbit.agent.external.processes import Reach, spawned


def spawn_here(
    command: Sequence[str], options: SpawnOptions
) -> AbstractAsyncContextManager[asyncio.subprocess.Process]:
    """``command`` started on the machine running the tests as ``options`` say, in a session of
    its own, stopping everything it started as the block is left."""
    return spawned(
        command,
        reach=Reach.EVERYTHING_STARTED,
        tag=options.process_tag,
        env=options.env,
        cwd=options.cwd,
        stdin=options.stdin,
        stdout=options.stdout,
        stderr=options.stderr,
        limit=options.limit,
    )


class HereProcess:
    """A ``process`` started here, as a runner's would be, which ended as ``ending`` says."""

    def __init__(self, process: asyncio.subprocess.Process, ending: ProcessEnding) -> None:
        self.process = process
        self.ending: ProcessEnding = ending

    @property
    def stdin(self) -> ProcessInput | None:
        return self.process.stdin

    @property
    def stdout(self) -> asyncio.StreamReader | None:
        return self.process.stdout

    @property
    def stderr(self) -> asyncio.StreamReader | None:
        return self.process.stderr

    @property
    def returncode(self) -> int | None:
        return self.process.returncode

    async def wait(self) -> int:
        return await self.process.wait()

    async def communicate(self) -> tuple[bytes, bytes]:
        return await self.process.communicate()

    def send_signal(self, signal: int) -> None:
        self.process.send_signal(signal)


@contextlib.asynccontextmanager
async def spawn_running_here(
    command: Sequence[str], options: SpawnOptions, ending: ProcessEnding = "exited"
) -> AsyncIterator[HereProcess]:
    """:func:`spawn_here`'s process, ending as ``ending`` says."""
    async with spawn_here(command, options) as process:
        yield HereProcess(process, ending)


@dataclass(frozen=True)
class Spawn:
    command: tuple[str, ...]
    place: ContainerPlace
    options: SpawnOptions


class RecordingSpawner:
    """Records each command it's asked to start in :attr:`spawns`, then refuses to start it,
    raising ``OSError`` as a program that can't start does."""

    def __init__(self) -> None:
        self.spawns: list[Spawn] = []

    def spawn(
        self, command: Sequence[str], place: ContainerPlace, options: SpawnOptions
    ) -> AbstractAsyncContextManager[RunningProcess]:
        self.spawns.append(Spawn(tuple(command), place, options))
        raise OSError("the recording spawner starts nothing")


class PassingSpawner:
    """Records each command it's asked to start in :attr:`spawns`, then starts ``true`` here in its
    stead, so every command passes with no output."""

    def __init__(self) -> None:
        self.spawns: list[Spawn] = []

    def spawn(
        self, command: Sequence[str], place: ContainerPlace, options: SpawnOptions
    ) -> AbstractAsyncContextManager[RunningProcess]:
        self.spawns.append(Spawn(tuple(command), place, options))
        return spawn_running_here(("true",), replace(options, cwd="."))


class HereSpawner:
    def spawn(
        self, command: Sequence[str], place: ContainerPlace, options: SpawnOptions
    ) -> AbstractAsyncContextManager[RunningProcess]:
        return spawn_running_here(command, options)


class MovedSpawner:
    """Starts each command here in ``cwd``, whatever directory it's asked for, as a fake tree's
    checkouts don't exist on the machine running the tests."""

    def __init__(self, cwd: str) -> None:
        self.cwd = cwd

    def spawn(
        self, command: Sequence[str], place: ContainerPlace, options: SpawnOptions
    ) -> AbstractAsyncContextManager[RunningProcess]:
        return spawn_running_here(command, replace(options, cwd=self.cwd))


class TrackingSpawner:
    """Starts each command here, as :class:`HereSpawner` does, recording it in :attr:`spawns` as
    it's asked to start and in :attr:`stopped` once its block is left and it's stopped."""

    def __init__(self) -> None:
        self.spawns: list[Spawn] = []
        self.stopped: list[tuple[str, ...]] = []

    def spawn(
        self, command: Sequence[str], place: ContainerPlace, options: SpawnOptions
    ) -> AbstractAsyncContextManager[RunningProcess]:
        self.spawns.append(Spawn(tuple(command), place, options))
        return self._spawn(command, options)

    @contextlib.asynccontextmanager
    async def _spawn(
        self, command: Sequence[str], options: SpawnOptions
    ) -> AsyncIterator[RunningProcess]:
        try:
            async with spawn_running_here(command, options) as process:
                yield process
        finally:
            self.stopped.append(tuple(command))
