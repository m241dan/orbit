import asyncio
from dataclasses import replace

import pytest

from orbit.agent.application.ports import MAX_STREAM_BUFFER_BYTES, ContainerPlace, SpawnOptions
from orbit.agent.external.container_spawner import ContainerSpawner
from tests.habitat_fakes import Spawned
from tests.runtime_fakes import FakeHabitatRuntime

OPTIONS = SpawnOptions(cwd="/host/x", env={"NO_COLOR": "1"}, stdout=asyncio.subprocess.PIPE)


async def test_a_command_in_a_container_starts_through_the_runtime_and_yields_its_process() -> None:
    runtime = FakeHabitatRuntime()
    spawner = ContainerSpawner(runtime)

    async with spawner.spawn(("echo", "hi"), ContainerPlace("c1", "/work/x"), OPTIONS) as process:
        output, _ = await process.communicate()

    assert runtime.spawned == [
        Spawned("c1", ("echo", "hi"), "/work/x", {"NO_COLOR": "1"}, MAX_STREAM_BUFFER_BYTES)
    ]
    assert runtime.processes == [process]
    assert output == b"hi\n"


async def test_a_command_in_a_container_reads_lines_up_to_the_limit_its_options_set() -> None:
    runtime = FakeHabitatRuntime()
    spawner = ContainerSpawner(runtime)
    options = replace(OPTIONS, limit=MAX_STREAM_BUFFER_BYTES * 1024)

    async with spawner.spawn(("true",), ContainerPlace("c1", "/work/x"), options) as process:
        await process.wait()

    assert [spawn.limit for spawn in runtime.spawned] == [MAX_STREAM_BUFFER_BYTES * 1024]


async def test_a_command_in_a_container_watches_its_memory_as_its_options_say() -> None:
    runtime = FakeHabitatRuntime()
    spawner = ContainerSpawner(runtime)
    options = replace(OPTIONS, memory_watch="watched")

    async with spawner.spawn(("true",), ContainerPlace("c1", "/work/x"), options) as process:
        await process.wait()

    assert [spawn.memory_watch for spawn in runtime.spawned] == ["watched"]


async def test_a_runtime_failing_to_start_the_command_raises_os_error_with_its_message() -> None:
    spawner = ContainerSpawner(FakeHabitatRuntime("no runner at /run/x.sock"))

    with pytest.raises(OSError, match=r"^no runner at /run/x\.sock$"):
        async with spawner.spawn(("true",), ContainerPlace("c1", "/work/x"), OPTIONS):
            pass


async def test_a_runtime_failing_the_running_command_raises_os_error_with_its_message() -> None:
    runtime = FakeHabitatRuntime(running_failure="no container c1")
    spawner = ContainerSpawner(runtime)

    with pytest.raises(OSError, match=r"^no container c1$"):
        async with spawner.spawn(("true",), ContainerPlace("c1", "/work/x"), OPTIONS) as process:
            await process.wait()
