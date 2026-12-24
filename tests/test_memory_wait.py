import asyncio
from dataclasses import replace

from orbit.agent.application.connection import SessionConnection
from orbit.agent.application.control_plane import ControlPlane, PlaneParts
from orbit.agent.application.verifier import Verification
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.memory import Memory, convert_megabytes
from orbit.protocol import Activity, SessionStateChanged
from tests.agent_fakes import ROOMY_HABITAT, STEP, Steps, build_host
from tests.connection_helpers import joined, taken
from tests.memory_fakes import wait_in_bytes
from tests.plane_fakes import payloads
from tests.waiting import eventually

LIMIT = convert_megabytes(4096)


def workspace(steps: Steps) -> WorkspaceHost:
    ids = iter(range(1, 10))
    parts = {
        "workspace": "/src/a",
        "workspace_id": "a",
        "new_id": lambda: f"a-{next(ids)}",
        "verification": Verification(steps),
    }
    host, _ = build_host(root="/src/a", tokens="a-token", task_checks=(STEP,), parts=parts)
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
    other = host.container_memory.hold("b", "b-1", "t9", LIMIT)
    await other.__aenter__()
    waiting = host.container_memory.hold("a", host.saved_session.id, "t1", LIMIT)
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
