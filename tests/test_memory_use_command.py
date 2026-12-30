from datetime import UTC, datetime, timedelta

import pytest

from orbit.agent.application.control_plane import ControlPlane
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.cgroup_memory import MemoryPeaks
from orbit.agent.domain.memory import convert_megabytes
from orbit.agent.domain.ownership import WorkspaceOwner
from orbit.agent.domain.refusals import STOPPING, Refused
from orbit.agent.domain.turn_memory import TurnMemory
from orbit.protocol import (
    INTERNAL,
    INVALID,
    UNKNOWN,
    CommandAccepted,
    CommandRefused,
    MemoryUse,
    ReadMemoryUse,
    RoleMemoryUse,
)
from tests.agent_fakes import PLANE_PARTS, FakeStore, habitat_detecting_of, host_for
from tests.connection_helpers import joined, say, taken
from tests.plane_fakes import payloads, welcomed
from tests.waiting import eventually

STARTED = datetime(2026, 12, 30, 9, 0, tzinfo=UTC)


def turn(workspace_id: str, role: str, anon_mb: int) -> TurnMemory:
    return TurnMemory(
        workspace_id=workspace_id,
        role=role,
        started_at=STARTED,
        duration=timedelta(minutes=1),
        held=convert_megabytes(1024),
        peaks=MemoryPeaks(convert_megabytes(anon_mb)),
        killed="not_killed",
    )


def storing(*turns: TurnMemory) -> FakeStore:
    store = FakeStore()
    store.turn_memory = turns
    return store


def host_of(store: FakeStore, owner: WorkspaceOwner | None = None) -> WorkspaceHost:
    return host_for(
        workspace="/src/w1", workspace_id="w1", new_id=lambda: "w1-1", store=store, owner=owner
    )


W1_USE = MemoryUse(
    workspace_id="w1",
    roles=(
        RoleMemoryUse(role="coder", turns=1, typical_mb=600, highest_mb=600, held_mb=1024, kills=0),
    ),
)


async def test_only_the_asking_connection_gets_its_workspaces_turns() -> None:
    host = host_of(storing(turn("w1", "coder", 600), turn("w2", "reviewer", 900)))
    plane = ControlPlane([host], parts=PLANE_PARTS)
    asking, other = await joined(plane, host=host), await joined(plane, host=host)
    await eventually(lambda: not habitat_detecting_of(host).running, poll=0)
    taken(asking), taken(other)

    await say(asking, "memory", ReadMemoryUse(workspace_id="w1"))
    answered, seen = taken(asking), taken(other)
    await plane.close()

    assert payloads(answered) == [W1_USE, CommandAccepted(command_id="memory")]
    assert payloads(seen) == [CommandAccepted(command_id="memory")]
    assert (answered[0].workspace, answered[0].session) == (None, None)


async def test_a_connection_not_attached_is_answered_before_any_attach() -> None:
    host = host_of(storing(turn("w1", "coder", 600)))
    plane = ControlPlane([host], parts=PLANE_PARTS)
    connection = await welcomed(plane)

    await say(connection, "memory", ReadMemoryUse(workspace_id="w1"))
    answered = payloads(taken(connection))
    await plane.close()

    assert answered == [W1_USE, CommandAccepted(command_id="memory")]


async def test_a_read_only_orbit_answers_with_the_stored_turns() -> None:
    host = host_of(storing(turn("w1", "coder", 600)), owner=WorkspaceOwner(pid=1))
    plane = ControlPlane([host], parts=PLANE_PARTS)
    connection = await welcomed(plane)

    await say(connection, "memory", ReadMemoryUse(workspace_id="w1"))
    answered = payloads(taken(connection))
    await plane.close()

    assert host.read_only
    assert answered == [W1_USE, CommandAccepted(command_id="memory")]


async def test_a_workspace_with_no_turns_is_answered_with_no_roles() -> None:
    host = host_of(storing(turn("w2", "coder", 600)))
    plane = ControlPlane([host], parts=PLANE_PARTS)
    connection = await welcomed(plane)

    await say(connection, "memory", ReadMemoryUse(workspace_id="w1"))
    answered = payloads(taken(connection))
    await plane.close()

    assert answered == [MemoryUse(workspace_id="w1"), CommandAccepted(command_id="memory")]


async def test_a_workspace_not_served_is_refused_as_unknown() -> None:
    plane = ControlPlane([host_of(storing())], parts=PLANE_PARTS)
    connection = await welcomed(plane)

    await say(connection, "memory", ReadMemoryUse(workspace_id="w9"))
    [answer] = payloads(taken(connection))
    await plane.close()

    assert isinstance(answer, CommandRefused)
    assert answer.code == UNKNOWN


async def test_turns_the_store_cant_read_are_refused_sending_no_memory_use() -> None:
    store = storing(turn("w1", "coder", 600))
    store.turn_memory_read_failure = "The store failed."
    plane = ControlPlane([host_of(store)], parts=PLANE_PARTS)
    connection = await welcomed(plane)

    await say(connection, "memory", ReadMemoryUse(workspace_id="w1"))
    [answer] = payloads(taken(connection))
    await plane.close()

    assert isinstance(answer, CommandRefused)
    assert answer.code == INTERNAL


async def test_a_closing_host_refuses_reading_its_memory_use() -> None:
    host = host_of(storing(turn("w1", "coder", 600)))
    await host.close()

    with pytest.raises(Refused) as refusal:
        await host.read_memory_use()

    assert (refusal.value.code, str(refusal.value)) == (INVALID, STOPPING)
