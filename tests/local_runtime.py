"""A habitat runtime that runs everything on the machine running the tests: its containers are
only records, and the commands started in them run here, in the directory they name, so the
paths their binds name work as they are."""

import contextlib
import itertools
import os
import uuid
from asyncio import to_thread
from collections.abc import AsyncIterator, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from orbit.agent.application.ports import (
    ASYNCIO_STREAM_LIMIT,
    ContainerInfo,
    RunningProcess,
    RuntimeFailed,
    StartedContainer,
    StartedPod,
)
from orbit.agent.domain.containers import BuildSpec, ContainerSpec, RunNetwork
from orbit.agent.domain.memory import Memory, convert_megabytes
from orbit.agent.domain.registries_conf import RegistryPlan
from orbit.agent.domain.runner_networks import GatewayTarget
from orbit.agent.domain.stray_processes import ProcessIdentity
from orbit.agent.external import processes
from orbit.agent.external.processes import Reach, find_tagged, kill_tagged, spawned

LOCAL_HABITAT_ID = "local-habitat"
"""The id of every image :class:`LocalRuntime` builds."""

LOCAL_SLICE_ID = "local"
"""The id of every slice :class:`LocalRuntime` adds, the slice digest of a habitat proven to run
here."""

LOCAL_CAPACITY = convert_megabytes(1024 * 1024)
"""The memory :class:`LocalRuntime` says it can give containers: more than any test asks for."""

START_TICKS_FIELD = 22 - 3
"""Where a process's start time, in clock ticks since boot, is among the fields of its
``/proc/<pid>/stat`` that follow its name: the 22nd field of all, the 3rd being the first after
it."""


@dataclass(frozen=True)
class LocalContainer:
    """A container :class:`LocalRuntime` started from ``spec``, its commands carrying the
    process tag ``tag``, its own across every runtime and test process, in the pod ``pod_id``,
    if any."""

    spec: ContainerSpec
    tag: str
    pod_id: str | None = None


class LocalRuntime:
    """Starts containers only as records, numbered ``local-<n>``, at ``127.0.0.1`` on a run
    network, each in :attr:`started` and, until stopped, :attr:`containers`; runs each command
    started in one here, in its directory, with the container's variables, those given and this
    process's ``PATH``, its streams piped, killing it and what it started as its block is left,
    and what's left of a container's commands as it's stopped. Builds and slices give
    :data:`LOCAL_HABITAT_ID` and :data:`LOCAL_SLICE_ID`, each recorded in :attr:`builds` and
    :attr:`slices`; the gateway is orbit's MCP host itself, each target recorded in
    :attr:`gateways`; it removes no images and no networks, gives :data:`LOCAL_CAPACITY` and
    records each registry plan in :attr:`registries`."""

    def __init__(self) -> None:
        self.containers: dict[str, LocalContainer] = {}
        self.started: list[tuple[str, ContainerSpec]] = []
        self.builds: list[BuildSpec] = []
        self.slices: list[str] = []
        self.gateways: list[GatewayTarget] = []
        self.registries: list[RegistryPlan] = []
        self._numbers = itertools.count(1)
        self._ran: set[str] = set()  # The containers commands were started in.

    async def start(self, spec: ContainerSpec) -> StartedContainer:
        """Record a container started from ``spec``."""
        return self._start(spec, None)

    def _start(self, spec: ContainerSpec, pod_id: str | None) -> StartedContainer:
        """Record a container started from ``spec`` in the pod ``pod_id``, if any."""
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
        """Record a container started from each of ``specs``, together as a pod."""
        pod_id = f"pod-{next(self._numbers)}"
        started = [self._start(spec, pod_id).container_id for spec in specs]
        return StartedPod(pod_id, tuple(started))

    async def stop_pod(self, pod_id: str) -> None:
        """Stop each container of the pod ``pod_id``."""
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
        limit: int = ASYNCIO_STREAM_LIMIT,
    ) -> AsyncIterator[RunningProcess]:
        """``command`` running here, in ``cwd``, as the container ``container_id``'s, its
        streams reading lines of up to ``limit`` bytes.

        Raises :class:`RuntimeFailed` for a container it doesn't hold, and for a command that
        can't start."""
        container = self._find(container_id)
        self._ran.add(container_id)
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
            limit=limit,
        )
        async with contextlib.AsyncExitStack() as stack:
            try:
                process = await stack.enter_async_context(started)
            except OSError as error:
                raise RuntimeFailed(str(error)) from None
            yield process

    async def stop(self, container_id: str) -> None:
        """Forget the container ``container_id``, killing what its commands left running.

        Raises :class:`RuntimeFailed` for a container it doesn't hold."""
        container = self._find(container_id)
        del self.containers[container_id]
        if container_id in self._ran:  # Looking through every process takes a while.
            await to_thread(kill_tagged, container.tag)

    def _find(self, container_id: str) -> LocalContainer:
        """The container ``container_id``.

        Raises :class:`RuntimeFailed` for one it doesn't hold."""
        container = self.containers.get(container_id)
        if container is None:
            raise RuntimeFailed(f"no container {container_id}")
        return container

    async def list_containers(self, labels: Mapping[str, str]) -> list[ContainerInfo]:
        """The containers it holds carrying every one of ``labels``."""
        return [
            ContainerInfo(name, container.spec.image, dict(container.spec.labels), "running")
            for name, container in self.containers.items()
            if labels.items() <= container.spec.labels.items()
        ]

    async def prune(self, labels: Mapping[str, str]) -> None:
        """Stop every container it holds carrying every one of ``labels``."""
        for info in await self.list_containers(labels):
            await self.stop(info.id)

    async def list_processes(self, container_id: str) -> frozenset[ProcessIdentity]:
        """The live processes the container ``container_id``'s commands started.

        Raises :class:`RuntimeFailed` for a container it doesn't hold."""
        return await to_thread(_list_tagged, self._find(container_id).tag)

    async def build(self, spec: BuildSpec, on_line: Callable[[str], None]) -> str:
        """Record the build, and give :data:`LOCAL_HABITAT_ID`."""
        self.builds.append(spec)
        return LOCAL_HABITAT_ID

    async def add_slice(
        self,
        habitat_image: str,
        tools_image: str,
        labels: Mapping[str, str],
        on_line: Callable[[str], None],
    ) -> str:
        """Record the image sliced, and give :data:`LOCAL_SLICE_ID`."""
        self.slices.append(habitat_image)
        return LOCAL_SLICE_ID

    async def remove_images(self, workspace_id: str, keep: Collection[str]) -> frozenset[str]:
        """Remove nothing, as it holds no images."""
        return frozenset()

    async def remove_network(self, workspace_id: str) -> None:
        """Remove nothing, as it holds no networks."""

    async def find_capacity(self) -> Memory:
        """:data:`LOCAL_CAPACITY`."""
        return LOCAL_CAPACITY

    async def ensure_gateway(self, target: GatewayTarget) -> str:
        """The URL of orbit's MCP host ``target`` relays to, as runs here reach it directly."""
        self.gateways.append(target)
        return target.upstream

    async def configure_registries(self, plan: RegistryPlan) -> None:
        """Record ``plan``."""
        self.registries.append(plan)


def _list_tagged(tag: str) -> frozenset[ProcessIdentity]:
    """The live processes whose environment carries ``tag``, each by its pid and start time;
    those that vanish or can't be read meanwhile are left out."""
    identities = (_read_identity(processes.PROC / str(pid)) for pid in find_tagged(tag))
    return frozenset(identity for identity in identities if identity is not None)


def _read_identity(process: Path) -> ProcessIdentity | None:
    """The process /proc shows at ``process``, by its pid and start time; none when its stat
    can't be read, as when it's gone."""
    try:
        stat = (process / "stat").read_text()
    except OSError:
        return None
    # The name, in parentheses, may hold spaces and parentheses itself.
    fields = stat.rpartition(")")[2].split()
    try:
        return ProcessIdentity(int(process.name), int(fields[START_TICKS_FIELD]))
    except IndexError, ValueError:
        return None
