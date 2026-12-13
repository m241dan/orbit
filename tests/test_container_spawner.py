"""Tests of starting commands in containers through the habitat runtime, and on the host
otherwise."""

import asyncio

import pytest

from orbit.agent.application.ports import ContainerPlace, HostPlace, SpawnOptions
from orbit.agent.external.container_spawner import ContainerSpawner
from tests.runtime_fakes import ContainerSpawn, FakeHabitatRuntime
from tests.spawner_fakes import RecordingSpawner, Spawn

OPTIONS = SpawnOptions(cwd="/host/x", env={"NO_COLOR": "1"}, stdout=asyncio.subprocess.PIPE)


async def test_a_command_in_a_container_starts_through_the_runtime_and_yields_its_process() -> None:
    runtime = FakeHabitatRuntime()
    spawner = ContainerSpawner(runtime, RecordingSpawner())

    async with spawner.spawn(("echo", "hi"), ContainerPlace("c1", "/work/x"), OPTIONS) as process:
        output, _ = await process.communicate()

    assert runtime.spawns == [ContainerSpawn("c1", ("echo", "hi"), "/work/x", {"NO_COLOR": "1"})]
    assert runtime.processes == [process]
    assert output == b"hi\n"


async def test_a_command_on_the_host_starts_through_the_host_spawner() -> None:
    runtime = FakeHabitatRuntime()
    host = RecordingSpawner()
    spawner = ContainerSpawner(runtime, host)

    with pytest.raises(OSError, match="the recording spawner starts nothing"):
        spawner.spawn(("true",), HostPlace(), OPTIONS)

    assert host.spawns == [Spawn(("true",), HostPlace(), OPTIONS)]
    assert runtime.spawns == []


async def test_a_runtime_failing_to_start_the_command_raises_os_error_with_its_message() -> None:
    spawner = ContainerSpawner(FakeHabitatRuntime("no runner at /run/x.sock"), RecordingSpawner())

    with pytest.raises(OSError, match=r"^no runner at /run/x\.sock$"):
        async with spawner.spawn(("true",), ContainerPlace("c1", "/work/x"), OPTIONS):
            pass


async def test_a_runtime_failing_the_running_command_raises_os_error_with_its_message() -> None:
    runtime = FakeHabitatRuntime(running_failure="no container c1")
    spawner = ContainerSpawner(runtime, RecordingSpawner())

    with pytest.raises(OSError, match=r"^no container c1$"):
        async with spawner.spawn(("true",), ContainerPlace("c1", "/work/x"), OPTIONS) as process:
            await process.wait()
