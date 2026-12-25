import asyncio
import os
from pathlib import Path

import pytest

from orbit.agent.application.ports import RuntimeFailed
from orbit.agent.domain.containers import BuildSpec, ContainerSpec
from orbit.agent.domain.runner_networks import GatewayTarget
from orbit.agent.domain.stray_processes import ProcessIdentity
from tests.local_runtime import LOCAL_HABITAT_ID, LOCAL_SLICE_ID, LocalRuntime
from tests.process_checks import wait_until_gone
from tests.waiting import eventually_awaited

SPEC = ContainerSpec(
    image="localhost/w1:slice",
    user="agent",
    binds=(),
    env={"GREETING": "hello", "PATH": "/nowhere"},
    network="none",
    memory=None,
    labels={},
)


async def started(runtime: LocalRuntime) -> str:
    return (await runtime.start(SPEC)).container_id


async def test_a_command_runs_in_its_directory_with_its_containers_variables_and_path(
    tmp_path: Path,
) -> None:
    runtime = LocalRuntime()
    container_id = await started(runtime)
    command = ["sh", "-c", 'echo "$GREETING $NAME $PATH"; pwd']
    async with runtime.spawn(container_id, command, str(tmp_path), {"NAME": "w1"}) as process:
        output, _ = await process.communicate()
    assert output.decode().splitlines() == [f"hello w1 {os.environ['PATH']}", str(tmp_path)]


async def test_a_container_off_any_run_network_has_no_address() -> None:
    assert (await LocalRuntime().start(SPEC)).address is None


async def test_stopping_a_container_kills_what_its_commands_left_running(tmp_path: Path) -> None:
    runtime = LocalRuntime()
    container_id = await started(runtime)
    command = ["sh", "-c", "sleep 60 >/dev/null 2>&1 &"]
    async with runtime.spawn(container_id, command, str(tmp_path), {}) as process:
        await process.wait()
        listings: list[frozenset[ProcessIdentity]] = []

        async def is_sleep_listed() -> bool:
            listing = await runtime.list_processes(container_id)
            listings.append(listing)
            return "sleep 60" in {each.command for each in listing}

        await eventually_awaited(is_sleep_listed)
        live = listings[-1]
        await runtime.stop(container_id)
    assert "sleep 60" in {each.command for each in live}
    for each in live:
        await wait_until_gone(each.pid)


async def test_a_command_still_running_is_killed_as_its_block_is_left(tmp_path: Path) -> None:
    runtime = LocalRuntime()
    container_id = await started(runtime)
    async with runtime.spawn(container_id, ["sleep", "60"], str(tmp_path), {}) as process:
        pass
    assert process.returncode is not None


async def test_a_container_it_doesnt_hold_is_refused(tmp_path: Path) -> None:
    runtime = LocalRuntime()
    with pytest.raises(RuntimeFailed, match="no container local-9"):
        async with runtime.spawn("local-9", ["true"], str(tmp_path), {}):
            pass
    with pytest.raises(RuntimeFailed, match="no container local-9"):
        await runtime.list_processes("local-9")
    with pytest.raises(RuntimeFailed, match="no container local-9"):
        await runtime.stop("local-9")


async def test_a_command_that_cant_start_is_refused(tmp_path: Path) -> None:
    runtime = LocalRuntime()
    container_id = await started(runtime)
    with pytest.raises(RuntimeFailed):
        async with runtime.spawn(container_id, ["true"], str(tmp_path / "gone"), {}):
            pass


async def test_builds_and_slices_give_fixed_ids_and_are_recorded() -> None:
    runtime = LocalRuntime()
    spec = BuildSpec(context="/repo", dockerfile="Dockerfile", target=None, labels={})
    habitat = await runtime.build(spec, print)
    sliced = await runtime.add_slice(habitat, "localhost/tools", {}, print)
    assert (habitat, sliced) == (LOCAL_HABITAT_ID, LOCAL_SLICE_ID)
    assert (runtime.builds, runtime.slices) == ([spec], [LOCAL_HABITAT_ID])


async def test_the_gateway_is_the_mcp_host_it_relays_to() -> None:
    runtime = LocalRuntime()
    target = GatewayTarget("127.0.0.1", 4242, "w1")
    assert await runtime.ensure_gateway(target) == target.upstream
    assert runtime.gateways == [target]


async def test_it_removes_nothing_and_has_room_for_any_test() -> None:
    runtime = LocalRuntime()
    assert await runtime.remove_images("w1", ()) == frozenset()
    await runtime.remove_network("w1")
    assert (await runtime.find_capacity()).megabytes >= 1024 * 1024


async def test_a_pod_is_stopped_only_with_its_own_containers() -> None:
    runtime = LocalRuntime()
    alone = await started(runtime)
    pod = await runtime.start_pod([SPEC], {})
    await runtime.stop_pod(pod.pod_id)
    await asyncio.sleep(0)
    assert list(runtime.containers) == [alone]
