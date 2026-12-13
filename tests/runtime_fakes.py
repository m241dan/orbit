"""A habitat runtime that records the commands it's asked to start in containers, starting each
on the host in its stead, or refusing to start any."""

import contextlib
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from dataclasses import dataclass

from orbit.agent.application.ports import (
    ContainerInfo,
    HostPlace,
    RunningProcess,
    RuntimeFailed,
    SpawnOptions,
)
from orbit.agent.domain.containers import BuildSpec, ContainerSpec
from orbit.agent.external.processes import HostSpawner


@dataclass(frozen=True)
class ContainerSpawn:
    """A command the runtime was asked to start: ``command`` in the container ``container_id``,
    in its directory ``cwd``, with the variables ``env``."""

    container_id: str
    command: tuple[str, ...]
    cwd: str
    env: Mapping[str, str]


class FakeHabitatRuntime:
    """Records each command it's asked to start in :attr:`spawns`, then starts it on the host in
    this process's directory, or, given a ``failure``, raises :class:`RuntimeFailed` with it as
    it starts. It starts, stops, lists and builds nothing else."""

    def __init__(self, failure: str | None = None) -> None:
        self.failure = failure
        self.spawns: list[ContainerSpawn] = []
        self.processes: list[RunningProcess] = []

    @contextlib.asynccontextmanager
    async def spawn(
        self, container_id: str, command: Sequence[str], cwd: str, env: Mapping[str, str]
    ) -> AsyncIterator[RunningProcess]:
        """Record the command, then start it on the host, or fail to start it."""
        self.spawns.append(ContainerSpawn(container_id, tuple(command), cwd, env))
        if self.failure is not None:
            raise RuntimeFailed(self.failure)
        options = SpawnOptions(cwd=".", env=env, stdout=-1, stderr=-1)
        async with HostSpawner().spawn(command, HostPlace(), options) as process:
            self.processes.append(process)
            yield process

    async def start(self, spec: ContainerSpec) -> str:
        """Refuse to start a container."""
        raise RuntimeFailed("the fake runtime starts no containers")

    async def stop(self, container_id: str) -> None:
        """Refuse to stop a container."""
        raise RuntimeFailed("the fake runtime stops no containers")

    async def list_containers(self, labels: Mapping[str, str]) -> list[ContainerInfo]:
        """No containers."""
        return []

    async def build(self, spec: BuildSpec, on_line: Callable[[str], None]) -> str:
        """Refuse to build an image."""
        raise RuntimeFailed("the fake runtime builds no images")

    async def add_slice(
        self,
        habitat_image: str,
        tools_image: str,
        labels: Mapping[str, str],
        on_line: Callable[[str], None],
    ) -> str:
        """Refuse to add a slice."""
        raise RuntimeFailed("the fake runtime adds no slices")
