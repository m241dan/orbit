import contextlib
from asyncio import StreamReader
from collections.abc import AsyncIterator, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass

from orbit.agent.application.ports import (
    ASYNCIO_STREAM_LIMIT,
    ContainerInfo,
    ProcessInput,
    RunningProcess,
    RuntimeFailed,
    SpawnOptions,
    StartedContainer,
    StartedPod,
)
from orbit.agent.domain.containers import BuildSpec, ContainerSpec
from orbit.agent.domain.memory import Memory
from orbit.agent.domain.registries_conf import RegistryPlan
from orbit.agent.domain.runner_networks import GatewayTarget
from orbit.agent.domain.stray_processes import ProcessIdentity, ProcessScan, is_scanned
from tests.spawner_fakes import spawn_here


@dataclass(frozen=True)
class ContainerSpawn:
    container_id: str
    command: tuple[str, ...]
    cwd: str
    env: Mapping[str, str]
    limit: int


class FailingProcess:
    """A started ``process`` whose runtime refuses it once it's waited on: waiting on it or
    talking to it raises :class:`RuntimeFailed` with ``failure``, as a runner refusing an exec
    after accepting the request does."""

    def __init__(self, process: RunningProcess, failure: str) -> None:
        self.process = process
        self.failure = failure

    @property
    def stdin(self) -> ProcessInput | None:
        return self.process.stdin

    @property
    def stdout(self) -> StreamReader | None:
        return self.process.stdout

    @property
    def stderr(self) -> StreamReader | None:
        return self.process.stderr

    @property
    def returncode(self) -> int | None:
        return self.process.returncode

    async def wait(self) -> int:
        raise RuntimeFailed(self.failure)

    async def communicate(self) -> tuple[bytes, bytes]:
        raise RuntimeFailed(self.failure)

    def send_signal(self, signal: int) -> None:
        self.process.send_signal(signal)


class FakeHabitatRuntime:
    """Records each command it's asked to start in :attr:`spawns`, then starts it here, or, given a
    ``failure``, raises :class:`RuntimeFailed`; given a ``running_failure``, the process it yields
    is a :class:`FailingProcess`. Each container's processes are listed as the next of its ``scans``
    says, raising for :data:`UNSCANNED` and for a container it has no scans for, and it refuses
    every other operation."""

    def __init__(
        self,
        failure: str | None = None,
        running_failure: str | None = None,
        scans: Mapping[str, Sequence[ProcessScan]] | None = None,
    ) -> None:
        self.failure = failure
        self.running_failure = running_failure
        self.spawns: list[ContainerSpawn] = []
        self.started: list[RunningProcess] = []
        self.scans = {container_id: list(each) for container_id, each in (scans or {}).items()}
        self.scanned: list[str] = []

    @contextlib.asynccontextmanager
    async def spawn(
        self,
        container_id: str,
        command: Sequence[str],
        cwd: str,
        env: Mapping[str, str],
        limit: int = ASYNCIO_STREAM_LIMIT,
    ) -> AsyncIterator[RunningProcess]:
        self.spawns.append(ContainerSpawn(container_id, tuple(command), cwd, env, limit))
        if self.failure is not None:
            raise RuntimeFailed(self.failure)
        options = SpawnOptions(cwd=".", env=env, stdin=-1, stdout=-1, stderr=-1, limit=limit)
        async with spawn_here(command, options) as process:
            yielded = (
                process
                if self.running_failure is None
                else FailingProcess(process, self.running_failure)
            )
            self.started.append(yielded)
            yield yielded

    async def start(self, spec: ContainerSpec) -> StartedContainer:
        raise RuntimeFailed("the fake runtime starts no containers")

    async def stop(self, container_id: str) -> None:
        raise RuntimeFailed("the fake runtime stops no containers")

    async def start_pod(
        self, specs: Sequence[ContainerSpec], labels: Mapping[str, str]
    ) -> StartedPod:
        raise RuntimeFailed("the fake runtime starts no pods")

    async def stop_pod(self, pod_id: str) -> None:
        raise RuntimeFailed("the fake runtime stops no pods")

    async def list_containers(self, labels: Mapping[str, str]) -> list[ContainerInfo]:
        return []

    async def prune(self, labels: Mapping[str, str]) -> None:
        raise RuntimeFailed("the fake runtime prunes no containers")

    async def list_processes(self, container_id: str) -> frozenset[ProcessIdentity]:
        self.scanned.append(container_id)
        scans = self.scans.get(container_id)
        if not scans:
            raise RuntimeFailed(f"no container {container_id}")
        scan = scans.pop(0)
        if not is_scanned(scan):
            raise RuntimeFailed("the runner couldn't list the processes")
        return scan

    async def build(self, spec: BuildSpec, on_line: Callable[[str], None]) -> str:
        raise RuntimeFailed("the fake runtime builds no images")

    async def add_slice(
        self,
        habitat_image: str,
        tools_image: str,
        labels: Mapping[str, str],
        on_line: Callable[[str], None],
    ) -> str:
        raise RuntimeFailed("the fake runtime adds no slices")

    async def remove_images(self, workspace_id: str, keep: Collection[str]) -> frozenset[str]:
        raise RuntimeFailed("the fake runtime removes no images")

    async def remove_network(self, workspace_id: str) -> None:
        raise RuntimeFailed("the fake runtime removes no networks")

    async def find_capacity(self) -> Memory:
        raise RuntimeFailed("the fake runtime has no memory to give")

    async def ensure_gateway(self, target: GatewayTarget) -> str:
        raise RuntimeFailed("the fake runtime runs no gateway")

    async def configure_registries(self, plan: RegistryPlan) -> None:
        raise RuntimeFailed("the fake runtime sets no registries")
