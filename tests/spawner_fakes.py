"""A spawner that records the commands it's asked to start and starts none."""

import asyncio
from collections.abc import Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass

from orbit.agent.application.ports import Place, SpawnOptions


@dataclass(frozen=True)
class Spawn:
    """A command a spawner was asked to start: ``command``, in ``place``, as ``options`` say."""

    command: tuple[str, ...]
    place: Place
    options: SpawnOptions


class RecordingSpawner:
    """Records each command it's asked to start in :attr:`spawns`, then refuses to start it,
    raising ``OSError`` as a program that can't start does."""

    def __init__(self) -> None:
        self.spawns: list[Spawn] = []

    def spawn(
        self, command: Sequence[str], place: Place, options: SpawnOptions
    ) -> AbstractAsyncContextManager[asyncio.subprocess.Process]:
        """Record ``command``, ``place`` and ``options``, and refuse to start it."""
        self.spawns.append(Spawn(tuple(command), place, options))
        raise OSError("the recording spawner starts nothing")
