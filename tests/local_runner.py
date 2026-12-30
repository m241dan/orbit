"""A stand-in runner for the web app's full-stack test, answering through :class:`LocalRuntime`. Run
it as ``uv run python -m tests.local_runner <socket>``; it prints :data:`LISTENING` and the socket's
path once it answers, and runs until interrupted."""

import asyncio
import contextlib
import sys
from collections.abc import AsyncIterator, Mapping, Sequence
from pathlib import Path

from orbit.agent.application.ports import ContainerInfo, StartedContainer, StartedPod
from orbit.agent.domain.cgroup_memory import ProcessEnding
from orbit.agent.domain.containers import BuildSpec, ContainerSpec
from orbit.agent.domain.memory import Memory
from orbit.agent.domain.runner_checks import Removal
from orbit.agent.domain.runner_networks import GatewayTarget
from orbit.agent.domain.stray_processes import ProcessIdentity
from orbit.agent.external.podman_runner import OutputSink, PodmanRunner, WatchedProcess
from orbit.agent.external.runner_server import RemoteRegistries, serve_runner
from orbit.execution import ignore_change
from tests.local_runtime import LOCAL_CAPACITY, LocalRuntime
from tests.spawner_fakes import HereProcess

LISTENING = "Stand-in runner listening on"
"""What the stand-in prints, before its socket's path, once it answers."""


class LocalPodmanRunner(PodmanRunner):
    def __init__(self, runtime: LocalRuntime) -> None:
        super().__init__(("podman",), "local", ())
        self._runtime = runtime

    async def remove_leftovers(self) -> None: ...

    async def start(self, spec: ContainerSpec) -> StartedContainer:
        return await self._runtime.start(spec)

    async def start_pod(
        self, specs: Sequence[ContainerSpec], labels: Mapping[str, str]
    ) -> StartedPod:
        return await self._runtime.start_pod(specs, labels)

    async def stop_pod(self, pod_id: str) -> None:
        await self._runtime.stop_pod(pod_id)

    @contextlib.asynccontextmanager
    async def exec(
        self, container_id: str, command: Sequence[str], cwd: str, env: Mapping[str, str]
    ) -> AsyncIterator[asyncio.subprocess.Process]:
        async with self._runtime.spawn(container_id, command, cwd, env) as process:
            assert isinstance(process, HereProcess)
            yield process.process

    @contextlib.asynccontextmanager
    async def watch_exec(
        self, container_id: str, command: Sequence[str], cwd: str, env: Mapping[str, str]
    ) -> AsyncIterator[WatchedProcess]:
        async with self.exec(container_id, command, cwd, env) as process:
            yield WatchedProcess(process, read_exited)

    async def stop(self, container_id: str) -> None:
        await self._runtime.stop(container_id)

    async def list_containers(self, labels: Mapping[str, str]) -> list[ContainerInfo]:
        return await self._runtime.list_containers(labels)

    async def list_processes(self, container_id: str) -> frozenset[ProcessIdentity]:
        return await self._runtime.list_processes(container_id)

    async def prune(self, labels: Mapping[str, str]) -> None:
        await self._runtime.prune(labels)

    async def build(self, spec: BuildSpec, on_output: OutputSink) -> str:
        return await self._runtime.build(spec, ignore_change)

    async def add_slice(
        self,
        habitat_image: str,
        tools_image: str,
        labels: Mapping[str, str],
        on_output: OutputSink,
    ) -> str:
        return await self._runtime.add_slice(habitat_image, tools_image, labels, ignore_change)

    async def remove_images(self, workspace_id: str, keep: Sequence[str]) -> tuple[str, ...]:
        return tuple(sorted(await self._runtime.remove_images(workspace_id, keep)))

    async def ensure_gateway(self, request: GatewayTarget) -> str:
        return await self._runtime.ensure_gateway(request)

    async def remove_network(self, workspace_id: str) -> Removal:
        await self._runtime.remove_network(workspace_id)
        return Removal.REMOVED


async def read_exited() -> ProcessEnding:
    return "exited"


def find_local_capacity() -> Memory:
    return LOCAL_CAPACITY


def announce(socket_path: str) -> None:
    print(f"{LISTENING} {socket_path}", flush=True)


async def serve_local_runner(socket_path: Path) -> None:
    podman_runner = LocalPodmanRunner(LocalRuntime())
    await serve_runner(
        socket_path, podman_runner, announce, find_local_capacity, RemoteRegistries()
    )


if __name__ == "__main__":
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(serve_local_runner(Path(sys.argv[1])))
