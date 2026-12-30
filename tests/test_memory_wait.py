import asyncio
from contextlib import AbstractAsyncContextManager
from dataclasses import replace

import pytest

from orbit.agent.application.check_slots import BACKGROUND
from orbit.agent.application.connection import SessionConnection
from orbit.agent.application.control_plane import ControlPlane, PlaneParts
from orbit.agent.application.habitat_parts import LockHold, build_habitat_parts
from orbit.agent.application.pod_commands import hold_command_memory
from orbit.agent.application.verifier import Verification
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.habitat_settings import HabitatSettings
from orbit.agent.domain.memory import NO_MEMORY, Memory, MemoryWait, convert_megabytes
from orbit.agent.domain.registries_conf import RegistryPlan
from orbit.protocol import COMMAND_WORK, Activity, NewSession, RemoveWorkspace, SessionStateChanged
from tests.agent_fakes import ROOMY_HABITAT, STEP, Steps, build_host
from tests.connection_helpers import joined, say, taken
from tests.local_runtime import LocalRuntime
from tests.memory_fakes import as_pod, as_turn, wait_in_bytes
from tests.plane_fakes import FakeSource, payloads, welcomed
from tests.waiting import eventually

LIMIT = convert_megabytes(4096)


def workspace(steps: Steps, name: str = "a") -> WorkspaceHost:
    ids = iter(range(1, 10))
    parts = {
        "workspace": f"/src/{name}",
        "workspace_id": name,
        "new_id": lambda: f"{name}-{next(ids)}",
        "verification": Verification(steps),
    }
    host, _ = build_host(
        root=f"/src/{name}", tokens=f"{name}-token", task_checks=(STEP,), parts=parts
    )
    return host


def told_activity(connection: SessionConnection) -> tuple[Activity, ...]:
    events = payloads(taken(connection))
    return [event for event in events if isinstance(event, SessionStateChanged)][-1].activity


async def capacity_of_4096() -> Memory:
    return LIMIT


async def test_a_containers_wait_for_its_limit_is_told_in_its_sessions_activity() -> None:
    host = workspace(Steps())
    plane = ControlPlane(
        [host],
        parts=PlaneParts(habitat=replace(ROOMY_HABITAT, container_capacity=capacity_of_4096)),
    )
    connection = await joined(plane, host=host)
    taken(connection)
    other = host.container_memory.hold("b", "b-1", "t9", LIMIT, as_pod("ahead"))
    await other.__aenter__()
    waiting = host.container_memory.hold("a", host.saved_session.id, "t1", LIMIT, as_pod("ahead"))
    entering = asyncio.create_task(waiting.__aenter__())
    await eventually(lambda: host.activity.waiting_for_memory != ())

    needed = 4096 * 1024 * 1024
    assert host.activity.waiting_for_memory == (wait_in_bytes("t1", 0, needed),)
    wait = Activity(kind="waiting_for_memory", task_id="t1", free_bytes=0, needed_bytes=needed)
    assert wait in told_activity(connection)
    await other.__aexit__(None, None, None)
    await asyncio.wait_for(entering, 5)
    assert not host.activity.waiting_for_memory
    await waiting.__aexit__(None, None, None)
    await plane.close()


def memory_capped(*hosts: WorkspaceHost, source: FakeSource | None = None) -> ControlPlane:
    habitat = replace(ROOMY_HABITAT, container_capacity=capacity_of_4096)
    return ControlPlane(hosts, workspaces=source, parts=PlaneParts(habitat=habitat))


async def waiting_for_memory(host: WorkspaceHost, group: str, member: str) -> asyncio.Task[None]:
    waiting = asyncio.create_task(
        enter(host.container_memory.hold(group, member, "t1", LIMIT, as_pod("ahead")))
    )
    await eventually(lambda: host.container_memory.find_waits(group, member) != ())
    return waiting


async def enter(held: AbstractAsyncContextManager[None]) -> None:
    async with held:
        await asyncio.Event().wait()


async def test_switching_sessions_ends_the_memory_waits_of_the_session_left() -> None:
    host = workspace(Steps())
    plane = memory_capped(host)
    connection = await joined(plane, host=host)
    full = host.container_memory.hold("b", "b-1", "t9", LIMIT, as_pod("ahead"))
    await full.__aenter__()
    waiting = await waiting_for_memory(host, "a", host.saved_session.id)

    await say(connection, "new", NewSession())

    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(waiting, 5)
    assert host.activity.waiting_for_memory == ()
    await full.__aexit__(None, None, None)
    await plane.close()


async def test_removing_a_workspace_ends_its_memory_waits() -> None:
    host, other = workspace(Steps()), workspace(Steps(), "c")
    plane = memory_capped(host, other, source=FakeSource())
    connection = await welcomed(plane)
    full = host.container_memory.hold("a", "a-1", "t9", LIMIT, as_pod("ahead"))
    await full.__aenter__()
    waiting = await waiting_for_memory(other, "c", BACKGROUND)

    await say(connection, "remove", RemoveWorkspace(workspace="c"))

    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(waiting, 5)
    assert host.container_memory.find_waits("c", BACKGROUND) == ()
    await full.__aexit__(None, None, None)
    await plane.close()


async def capacity_of_8192() -> Memory:
    return LIMIT + LIMIT


@pytest.mark.parametrize(("pod_commands", "waits"), [((), False), (("no-such-workspace",), True)])
async def test_pod_commands_keep_a_pods_room_in_the_planes_memory_line(
    pod_commands: tuple[str, ...], waits: bool
) -> None:
    host = workspace(Steps())
    settings = HabitatSettings(pod_commands=pod_commands)
    built = build_habitat_parts(LocalRuntime(), settings, RegistryPlan(), LockHold.READ)
    habitat = replace(built, container_capacity=capacity_of_8192)
    plane = ControlPlane([host], parts=PlaneParts(habitat=habitat))
    other = host.container_memory.hold("b", "b-1", "t9", LIMIT, as_turn("ahead"))
    await other.__aenter__()
    second = host.container_memory.hold("a", "a-1", "t1", convert_megabytes(1024), as_turn("ahead"))
    entering = asyncio.create_task(second.__aenter__())
    await eventually(lambda: entering.done() or host.container_memory.find_waits("a", "a-1") != ())

    assert (not entering.done()) is waits
    await other.__aexit__(None, None, None)
    await asyncio.wait_for(entering, 5)
    await second.__aexit__(None, None, None)
    await plane.close()


@pytest.mark.parametrize(("local_pods", "waits"), [(None, False), (1, True)])
async def test_local_pods_limit_the_pods_in_the_planes_memory_line(
    local_pods: int | None, waits: bool
) -> None:
    host = workspace(Steps())
    settings = HabitatSettings(local_pods=local_pods)
    built = build_habitat_parts(LocalRuntime(), settings, RegistryPlan(), LockHold.READ)
    habitat = replace(built, container_capacity=capacity_of_8192)
    plane = ControlPlane([host], parts=PlaneParts(habitat=habitat))
    other = host.container_memory.hold("b", "b-1", None, LIMIT, as_pod("ahead"))
    await other.__aenter__()
    second = host.container_memory.hold("a", "a-1", None, LIMIT, as_pod("ahead"))
    entering = asyncio.create_task(second.__aenter__())
    await eventually(lambda: entering.done() or host.container_memory.find_waits("a", "a-1") != ())

    assert (not entering.done()) is waits
    await other.__aexit__(None, None, None)
    await asyncio.wait_for(entering, 5)
    await second.__aexit__(None, None, None)
    await plane.close()


async def test_a_command_waiting_for_memory_is_told_as_a_command_until_it_starts() -> None:
    host = workspace(Steps())
    plane = memory_capped(host)
    connection = await joined(plane, host=host)
    taken(connection)
    full = host.container_memory.hold("b", "b-1", "t9", LIMIT, as_pod("ahead"))
    await full.__aenter__()
    hold = hold_command_memory(host.container_memory, "a", host.saved_session.id, "t1")
    held = hold(LIMIT)
    entering = asyncio.create_task(held.__aenter__())
    await eventually(lambda: host.activity.waiting_for_memory != ())

    needed = LIMIT.bytes
    assert host.activity.waiting_for_memory == (MemoryWait("t1", NO_MEMORY, LIMIT, COMMAND_WORK),)
    wait = Activity(
        kind="waiting_for_memory", task_id="t1", free_bytes=0, needed_bytes=needed, work="command"
    )
    assert wait in told_activity(connection)
    await full.__aexit__(None, None, None)
    await asyncio.wait_for(entering, 5)
    assert not host.activity.waiting_for_memory
    assert all(each.kind != "waiting_for_memory" for each in told_activity(connection))
    await held.__aexit__(None, None, None)
    await plane.close()
