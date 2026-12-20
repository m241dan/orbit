"""Spawners that record the commands they're asked to start: one starts none, the other starts
``true`` in their stead; and starting a command on the machine running the tests, as they and the
runtimes standing in for the runner do."""

import asyncio
from collections.abc import Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, replace

from orbit.agent.application.ports import ContainerPlace, SpawnOptions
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


@dataclass(frozen=True)
class Spawn:
    """A command a spawner was asked to start: ``command``, in ``place``, as ``options`` say."""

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
    ) -> AbstractAsyncContextManager[asyncio.subprocess.Process]:
        """Record ``command``, ``place`` and ``options``, and refuse to start it."""
        self.spawns.append(Spawn(tuple(command), place, options))
        raise OSError("the recording spawner starts nothing")


class PassingSpawner:
    """Records each command it's asked to start in :attr:`spawns`, then starts ``true`` on the
    machine running the tests, in this process's directory, in its stead, so every command passes
    with no output wherever it was asked to run."""

    def __init__(self) -> None:
        self.spawns: list[Spawn] = []

    def spawn(
        self, command: Sequence[str], place: ContainerPlace, options: SpawnOptions
    ) -> AbstractAsyncContextManager[asyncio.subprocess.Process]:
        """Record ``command``, ``place`` and ``options``, and start ``true`` instead."""
        self.spawns.append(Spawn(tuple(command), place, options))
        return spawn_here(("true",), replace(options, cwd="."))
