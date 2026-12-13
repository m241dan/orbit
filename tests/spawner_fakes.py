"""Spawners that record the commands they're asked to start: one starts none, the other starts
``true`` in their stead."""

import asyncio
from collections.abc import Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, replace

from orbit.agent.application.ports import HostPlace, Place, SpawnOptions
from orbit.agent.external.processes import HostSpawner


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


class PassingSpawner:
    """Records each command it's asked to start in :attr:`spawns`, then starts ``true`` on the
    host in this process's directory in its stead, so every command passes with no output
    wherever it was asked to run."""

    def __init__(self) -> None:
        self.spawns: list[Spawn] = []

    def spawn(
        self, command: Sequence[str], place: Place, options: SpawnOptions
    ) -> AbstractAsyncContextManager[asyncio.subprocess.Process]:
        """Record ``command``, ``place`` and ``options``, and start ``true`` instead."""
        self.spawns.append(Spawn(tuple(command), place, options))
        return HostSpawner().spawn(("true",), HostPlace(), replace(options, cwd="."))
