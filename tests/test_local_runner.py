"""The stand-in runner the web app's full-stack test starts: the runner's own server answering
through :class:`LocalRuntime`, reached by the runner's real client, as ``orbit serve`` reaches
it, and run as its own process."""

import asyncio
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from orbit.agent.domain.containers import BuildSpec, ContainerSpec, RunNetwork
from orbit.agent.domain.runner_networks import GatewayTarget
from orbit.agent.external.runner_client import RunnerClient
from orbit.execution.cancelling import stop
from tests.local_runner import LISTENING, serve_local_runner
from tests.local_runtime import LOCAL_CAPACITY, LOCAL_HABITAT_ID, LOCAL_SLICE_ID
from tests.waiting import eventually

LABELS = {"orbit.workspace": "w1"}

SPEC = ContainerSpec(
    image="localhost/w1:slice",
    user="agent",
    binds=(),
    env={"GREETING": "hello"},
    network=RunNetwork("w1"),
    memory=None,
    cpus=None,
    labels=LABELS,
)

WAIT = 10
"""Seconds a test waits, at most, for the stand-in to answer."""


@asynccontextmanager
async def client_of_runner(tmp_path: Path) -> AsyncIterator[RunnerClient]:
    """A client of the stand-in runner serving on a socket in ``tmp_path``, once it listens;
    the stand-in stops when the block ends."""
    socket_path = tmp_path / "r.sock"
    task = asyncio.create_task(serve_local_runner(socket_path))
    try:
        await eventually(socket_path.exists, timeout=WAIT)
        yield RunnerClient(socket_path)
    finally:
        await stop(task)


async def test_the_stand_in_answers_with_the_local_capacity(tmp_path: Path) -> None:
    async with client_of_runner(tmp_path) as client:
        assert await client.find_capacity() == LOCAL_CAPACITY


async def test_a_command_runs_here_with_its_containers_variables(tmp_path: Path) -> None:
    async with client_of_runner(tmp_path) as client:
        container_id = (await client.start(SPEC)).container_id
        command = ["sh", "-c", 'echo "$GREETING" && pwd']
        async with client.spawn(container_id, command, str(tmp_path), {}) as process:
            output, _ = await process.communicate()
        processes = await client.list_processes(container_id)
    assert (output.decode().split(), process.returncode) == (["hello", str(tmp_path)], 0)
    assert processes == frozenset()


async def test_a_started_container_is_listed_until_it_is_stopped(tmp_path: Path) -> None:
    async with client_of_runner(tmp_path) as client:
        started = await client.start(SPEC)
        listed = [info.id for info in await client.list_containers(LABELS)]
        await client.stop(started.container_id)
        left = await client.list_containers({})
    assert (listed, started.address, left) == ([started.container_id], "127.0.0.1", [])


async def test_pods_and_pruned_containers_are_stopped(tmp_path: Path) -> None:
    async with client_of_runner(tmp_path) as client:
        pod = await client.start_pod([SPEC, SPEC], LABELS)
        in_pod = [info.id for info in await client.list_containers(LABELS)]
        await client.stop_pod(pod.pod_id)
        await client.start(SPEC)
        await client.prune(LABELS)
        left = await client.list_containers({})
    assert (in_pod, left) == (list(pod.container_ids), [])


async def test_builds_and_slices_give_the_local_images(tmp_path: Path) -> None:
    spec = BuildSpec(str(tmp_path), "Dockerfile", None, LABELS, "none")
    async with client_of_runner(tmp_path) as client:
        image = await client.build(spec, lambda _: None)
        slice_id = await client.add_slice(image, "tools", LABELS, lambda _: None)
    assert (image, slice_id) == (LOCAL_HABITAT_ID, LOCAL_SLICE_ID)


async def test_nothing_is_removed_and_runs_reach_orbit_directly(tmp_path: Path) -> None:
    async with client_of_runner(tmp_path) as client:
        removed = await client.remove_images("w1", ())
        await client.remove_network("w1")
        url = await client.ensure_gateway(GatewayTarget("127.0.0.1", 18779, "w1"))
    assert (removed, url) == (frozenset(), GatewayTarget("127.0.0.1", 18779, "w1").upstream)


async def test_run_as_a_process_it_says_where_it_listens_once_it_answers(
    tmp_path: Path,
) -> None:
    socket_path = tmp_path / "r.sock"
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "tests.local_runner",
        str(socket_path),
        cwd=Path(__file__).parent.parent,
        stdout=asyncio.subprocess.PIPE,
    )
    try:
        assert process.stdout is not None
        line = await asyncio.wait_for(process.stdout.readline(), WAIT)
        capacity = await RunnerClient(socket_path).find_capacity()
    finally:
        process.terminate()
        await asyncio.wait_for(process.wait(), WAIT)
    assert (line.decode().strip(), capacity) == (f"{LISTENING} {socket_path}", LOCAL_CAPACITY)
