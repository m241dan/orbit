"""A stand-in runner for the web app's full-stack test: the runner's own server, on a socket of
its own, answering through :class:`LocalRuntime`, so ``orbit serve`` finds a runner and runs its
agents' turns here, with this process's ``PATH``.

Run it as ``uv run python -m tests.local_runner <socket>``; it prints :data:`LISTENING` and the
socket's path once it answers, and runs until interrupted."""

import asyncio
import contextlib
import sys
from collections.abc import AsyncIterator, Mapping, Sequence
from pathlib import Path

from orbit.agent.application.ports import ContainerInfo, StartedContainer, StartedPod
from orbit.agent.domain.containers import BuildSpec, ContainerSpec
from orbit.agent.domain.memory import Memory
from orbit.agent.domain.runner_networks import GatewayTarget, NetworkRemoval
from orbit.agent.domain.stray_processes import ProcessIdentity
from orbit.agent.external.podman_runner import OutputSink, PodmanRunner
from orbit.agent.external.runner_server import RemoteRegistries, serve_runner
from tests.local_runtime import LOCAL_CAPACITY, LocalRuntime

LISTENING = "Stand-in runner listening on"
"""What the stand-in prints, before its socket's path, once it answers."""


class LocalPodmanRunner(PodmanRunner):
    """The runner's Podman as ``runtime``, :class:`LocalRuntime`, plays it: containers only
    records, and their commands run here; it leaves nothing behind to remove, and every network
    it's asked to remove is gone already."""

    def __init__(self, runtime: LocalRuntime) -> None:
        super().__init__(("podman",), "local", ())
        self._runtime = runtime

    async def remove_leftovers(self) -> None:
        """Remove nothing, as no earlier run left anything."""

    async def start(self, spec: ContainerSpec) -> StartedContainer:
        """The container ``runtime`` starts from ``spec``."""
        return await self._runtime.start(spec)

    async def start_pod(
        self, specs: Sequence[ContainerSpec], labels: Mapping[str, str]
    ) -> StartedPod:
        """The pod ``runtime`` starts from ``specs``."""
        return await self._runtime.start_pod(specs, labels)

    async def stop_pod(self, pod_id: str) -> None:
        """Stop the pod ``pod_id`` through ``runtime``."""
        await self._runtime.stop_pod(pod_id)

    @contextlib.asynccontextmanager
    async def exec(
        self, container_id: str, command: Sequence[str], cwd: str, env: Mapping[str, str]
    ) -> AsyncIterator[asyncio.subprocess.Process]:
        """``command`` running here as ``runtime`` runs it in the container ``container_id``."""
        async with self._runtime.spawn(container_id, command, cwd, env) as process:
            assert isinstance(process, asyncio.subprocess.Process)
            yield process

    async def stop(self, container_id: str) -> None:
        """Stop the container ``container_id`` through ``runtime``."""
        await self._runtime.stop(container_id)

    async def list_containers(self, labels: Mapping[str, str]) -> list[ContainerInfo]:
        """The containers ``runtime`` holds carrying every one of ``labels``."""
        return await self._runtime.list_containers(labels)

    async def list_processes(self, container_id: str) -> frozenset[ProcessIdentity]:
        """The live processes of the container ``container_id``'s commands."""
        return await self._runtime.list_processes(container_id)

    async def prune(self, labels: Mapping[str, str]) -> None:
        """Stop every container ``runtime`` holds carrying every one of ``labels``."""
        await self._runtime.prune(labels)

    async def build(self, spec: BuildSpec, on_output: OutputSink) -> str:
        """The image ``runtime`` builds from ``spec``, printing nothing."""
        return await self._runtime.build(spec, lambda _: None)

    async def add_slice(
        self,
        habitat_image: str,
        tools_image: str,
        labels: Mapping[str, str],
        on_output: OutputSink,
    ) -> str:
        """The slice ``runtime`` adds onto ``habitat_image``, printing nothing."""
        return await self._runtime.add_slice(habitat_image, tools_image, labels, lambda _: None)

    async def remove_images(self, workspace_id: str, keep: Sequence[str]) -> tuple[str, ...]:
        """The images ``runtime`` removes, in order."""
        return tuple(sorted(await self._runtime.remove_images(workspace_id, keep)))

    async def ensure_gateway(self, request: GatewayTarget) -> str:
        """The URL runs reach orbit at, as ``runtime`` gives it."""
        return await self._runtime.ensure_gateway(request)

    async def remove_network(self, workspace_id: str) -> NetworkRemoval:
        """Removed, as ``runtime`` holds no networks."""
        await self._runtime.remove_network(workspace_id)
        return NetworkRemoval.REMOVED


def find_local_capacity() -> Memory:
    """The memory :class:`LocalRuntime` says it can give containers."""
    return LOCAL_CAPACITY


def announce(socket_path: str) -> None:
    """Say the stand-in answers at ``socket_path``."""
    print(f"{LISTENING} {socket_path}", flush=True)


async def serve_local_runner(socket_path: Path) -> None:
    """Serve the runner's requests on ``socket_path`` through a fresh :class:`LocalRuntime`,
    until cancelled."""
    podman_runner = LocalPodmanRunner(LocalRuntime())
    await serve_runner(
        socket_path, podman_runner, announce, find_local_capacity, RemoteRegistries()
    )


if __name__ == "__main__":
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(serve_local_runner(Path(sys.argv[1])))
