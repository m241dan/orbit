import contextlib
import itertools
import os
import uuid
from asyncio import to_thread
from collections.abc import AsyncIterator, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

from orbit.agent.application.ports import (
    PLAIN_READING,
    ContainerInfo,
    ProcessReading,
    RunningProcess,
    RuntimeFailed,
    StartedContainer,
    StartedPod,
)
from orbit.agent.domain.cgroup_memory import NO_PEAKS, MemoryPeaks
from orbit.agent.domain.containers import BuildSpec, ContainerSpec, RunNetwork
from orbit.agent.domain.memory import Memory, convert_megabytes
from orbit.agent.domain.registries_conf import RegistryPlan
from orbit.agent.domain.runner_networks import GatewayTarget
from orbit.agent.domain.stray_processes import ProcessIdentity
from orbit.agent.external import processes
from orbit.agent.external.processes import Reach, find_tagged, kill_tagged, spawned
from tests.spawner_fakes import HereProcess

LOCAL_HABITAT_ID = "local-habitat"

LOCAL_SLICE_ID = "local"
"""The id of every slice :class:`LocalRuntime` adds, the slice digest of a habitat proven to run
here."""

LOCAL_CAPACITY = convert_megabytes(1024 * 1024)
"""The memory :class:`LocalRuntime` says it can give containers: more than any test asks for."""

START_TICKS_FIELD = 22 - 3
"""Where a process's start time, in clock ticks since boot, is among the fields of its
``/proc/<pid>/stat`` that follow its name: the 22nd field of all, the 3rd being the first after
it."""

PARENT_FIELD = 4 - 3
"""Where a process's parent's pid is among those fields: the 4th field of all."""


@dataclass(frozen=True)
class LocalContainer:
    spec: ContainerSpec
    tag: str
    pod_id: str | None = None


class LocalRuntime:
    """Starts containers only as records, numbered ``local-<n>``, and runs each command started in
    one here, in its directory, with the container's variables and this process's ``PATH``, killing
    what it started as its block is left or its container stops. Builds and slices give
    :data:`LOCAL_HABITAT_ID` and :data:`LOCAL_SLICE_ID`, its gateway is orbit's MCP host itself, and
    it removes no images or networks. Every container's memory use is :attr:`memory_use`, none
    unless a test sets it, and none for a container it doesn't hold; each read is noted in
    :attr:`memory_reads`, and fails with :attr:`memory_failure` while that is set. A container's CPU
    use is what :attr:`cpu_usage` holds for it, none unless a test sets it; reading one it doesn't
    hold fails, and every read fails with :attr:`cpu_failure` while that is set."""

    def __init__(self) -> None:
        self.containers: dict[str, LocalContainer] = {}
        self.started: list[tuple[str, ContainerSpec]] = []
        self.builds: list[BuildSpec] = []
        self.slices: list[str] = []
        self.gateways: list[GatewayTarget] = []
        self.registries: list[RegistryPlan] = []
        self.memory_use: MemoryPeaks = NO_PEAKS
        self.memory_failure: str | None = None
        self.memory_reads: list[str] = []
        self.cpu_usage: dict[str, timedelta] = {}
        self.cpu_failure: str | None = None
        self._numbers = itertools.count(1)
        self._ran_in: set[str] = set()

    async def start(self, spec: ContainerSpec) -> StartedContainer:
        return self._start(spec, None)

    def _start(self, spec: ContainerSpec, pod_id: str | None) -> StartedContainer:
        number = next(self._numbers)
        container_id = f"local-{number}"
        tag = f"orbit-local-{uuid.uuid4().hex}"
        self.containers[container_id] = LocalContainer(spec, tag, pod_id)
        self.started.append((container_id, spec))
        address = "127.0.0.1" if isinstance(spec.network, RunNetwork) else None
        return StartedContainer(container_id, address)

    async def start_pod(
        self, specs: Sequence[ContainerSpec], labels: Mapping[str, str]
    ) -> StartedPod:
        pod_id = f"pod-{next(self._numbers)}"
        started = [self._start(spec, pod_id).container_id for spec in specs]
        return StartedPod(pod_id, tuple(started))

    async def stop_pod(self, pod_id: str) -> None:
        held = [name for name, container in self.containers.items() if container.pod_id == pod_id]
        for container_id in held:
            await self.stop(container_id)

    @contextlib.asynccontextmanager
    async def spawn(
        self,
        container_id: str,
        command: Sequence[str],
        cwd: str,
        env: Mapping[str, str],
        reading: ProcessReading = PLAIN_READING,
    ) -> AsyncIterator[RunningProcess]:
        """``command`` running here as the container ``container_id``'s; raises
        :class:`RuntimeFailed` for a container it doesn't hold, and for a command that can't
        start."""
        container = self._find(container_id)
        self._ran_in.add(container_id)
        merged = {**container.spec.env, **env, "PATH": os.environ.get("PATH", os.defpath)}
        started = spawned(
            command,
            reach=Reach.EVERYTHING_STARTED,
            tag=container.tag,
            env=merged,
            cwd=cwd,
            stdin=-1,
            stdout=-1,
            stderr=-1,
            limit=reading.limit,
        )
        async with contextlib.AsyncExitStack() as stack:
            try:
                process = await stack.enter_async_context(started)
            except OSError as error:
                raise RuntimeFailed(str(error)) from None
            yield HereProcess(process, "exited")

    async def stop(self, container_id: str) -> None:
        container = self._find(container_id)
        del self.containers[container_id]
        if container_id in self._ran_in:
            await to_thread(kill_tagged, container.tag)

    def _find(self, container_id: str) -> LocalContainer:
        container = self.containers.get(container_id)
        if container is None:
            raise RuntimeFailed(f"no container {container_id}")
        return container

    async def list_containers(self, labels: Mapping[str, str]) -> list[ContainerInfo]:
        return [
            ContainerInfo(name, container.spec.image, dict(container.spec.labels), "running")
            for name, container in self.containers.items()
            if labels.items() <= container.spec.labels.items()
        ]

    async def prune(self, labels: Mapping[str, str]) -> None:
        for info in await self.list_containers(labels):
            await self.stop(info.id)

    async def list_processes(self, container_id: str) -> frozenset[ProcessIdentity]:
        return await to_thread(_list_tagged, self._find(container_id).tag)

    async def build(self, spec: BuildSpec, on_line: Callable[[str], None]) -> str:
        self.builds.append(spec)
        return LOCAL_HABITAT_ID

    async def add_slice(
        self,
        habitat_image: str,
        tools_image: str,
        labels: Mapping[str, str],
        on_line: Callable[[str], None],
    ) -> str:
        self.slices.append(habitat_image)
        return LOCAL_SLICE_ID

    async def remove_images(self, workspace_id: str, keep: Collection[str]) -> frozenset[str]:
        return frozenset()

    async def remove_network(self, workspace_id: str) -> None: ...

    async def find_capacity(self) -> Memory:
        return LOCAL_CAPACITY

    async def read_memory_use(self, container_id: str) -> MemoryPeaks:
        self.memory_reads.append(container_id)
        if self.memory_failure is not None:
            raise RuntimeFailed(self.memory_failure)
        return self.memory_use if container_id in self.containers else NO_PEAKS

    async def read_cpu_use(self, container_id: str) -> timedelta:
        if self.cpu_failure is not None:
            raise RuntimeFailed(self.cpu_failure)
        self._find(container_id)
        return self.cpu_usage.get(container_id, timedelta())

    async def ensure_gateway(self, target: GatewayTarget) -> str:
        self.gateways.append(target)
        return target.upstream

    async def configure_registries(self, plan: RegistryPlan) -> None:
        self.registries.append(plan)


def _list_tagged(tag: str) -> frozenset[ProcessIdentity]:
    identities = (_read_identity(processes.PROC / str(pid)) for pid in find_tagged(tag))
    return frozenset(identity for identity in identities if identity is not None)


def _read_identity(process: Path) -> ProcessIdentity | None:
    try:
        stat = (process / "stat").read_text()
        command_line = (process / "cmdline").read_bytes()
    except OSError:
        return None
    fields_after_name = stat.rpartition(")")[2].split()
    command = command_line.replace(b"\0", b" ").decode(errors="replace").rstrip(" ")
    try:
        return ProcessIdentity(
            int(process.name),
            int(fields_after_name[START_TICKS_FIELD]),
            command,
            int(fields_after_name[PARENT_FIELD]),
        )
    except IndexError, ValueError:
        return None
