"""The control plane over one workspace host: connections, the shared usage monitor, routing."""

import asyncio
from typing import Any

import pytest

from orbit import __version__
from orbit.agent.api import ControlPlane, HostParts, WorkspaceHost, WorkspaceOwner
from orbit.agent.application.clones import Clones
from orbit.agent.application.connection import SessionConnection
from orbit.agent.application.outbox import SEQ_BLOCK
from orbit.agent.application.work_turns import WorkTurns
from orbit.agent.domain.usage import UsageReport
from orbit.protocol import (
    AddTask,
    Catalog,
    CommandAccepted,
    CommandEnvelope,
    Event,
    Notice,
    Snapshot,
    TasksChanged,
    TaskSpec,
    UsageChanged,
    Welcome,
)
from tests.agent_fakes import HELLO, LIMITS, FakeStore, Source, of_type, place_on_habitat_path
from tests.connection_helpers import joined, until

NOTE = Notice(message="From the host.")


async def drained(connection: SessionConnection) -> list[Event]:
    """What's left to reach ``connection``, once its stream ends."""
    return [envelope.payload async for envelope in connection.events()]


async def test_a_connection_is_welcomed_with_the_catalog_and_snapshot_of_the_host() -> None:
    plane = ControlPlane([WorkspaceHost()])
    connection = await joined(plane, "first")
    events = await until(connection, of_type(Snapshot))
    await plane.close()

    assert events[0] == Welcome(command_id="first", server_version=__version__)
    assert [type(event) for event in events[1:]] == [Catalog, Snapshot]


async def test_the_hosts_events_reach_every_connection() -> None:
    host = WorkspaceHost()
    plane = ControlPlane([host])
    first, second = await joined(plane, "first"), await joined(plane, "second")
    await until(first, of_type(Notice))  # The greeting's, saying there are no steps.
    await until(second, of_type(Notice))

    await host.outbox.put(NOTE)

    assert (await until(first, of_type(Notice)))[-1] == NOTE
    assert (await until(second, of_type(Notice)))[-1] == NOTE
    await plane.close()


def in_repository(**parts: Any) -> WorkspaceHost:
    """A host built from ``parts`` on the habitat path, as a git repository's is, so it takes
    the work a plain directory's refuses."""
    return WorkspaceHost(HostParts(**{**parts, **place_on_habitat_path(parts)}))


async def test_a_command_is_routed_to_the_host_and_answered() -> None:
    plane = ControlPlane([in_repository()])
    connection = await joined(plane, "first")
    await until(connection, of_type(CommandAccepted))  # The Attach's.

    add = AddTask(task=TaskSpec(prompt="Add a flag."))
    await connection.send(CommandEnvelope(command_id="add", payload=add))

    events = await until(connection, of_type(CommandAccepted))
    assert events[-1] == CommandAccepted(command_id="add")
    assert any(isinstance(event, TasksChanged) for event in events)
    await plane.close()


async def test_the_usage_monitor_runs_once_however_many_connect() -> None:
    source = Source(UsageReport(LIMITS))
    plane = ControlPlane([WorkspaceHost()], source)
    first, second = await joined(plane, "first"), await joined(plane, "second")

    assert (await until(first, of_type(UsageChanged)))[-1] == UsageChanged(limits=LIMITS)
    assert (await until(second, of_type(UsageChanged)))[-1] == UsageChanged(limits=LIMITS)
    assert source.calls == 1
    await plane.close()


async def test_closing_stops_the_usage_monitor_and_ends_every_stream() -> None:
    source = Source(UsageReport(LIMITS))
    plane = ControlPlane([WorkspaceHost()], source)
    connection = await joined(plane, "first")
    await until(connection, of_type(UsageChanged))

    await plane.close()

    assert [event async for event in connection.events()] == []
    assert source.calls == 1


async def test_a_connection_after_closing_starts_no_usage_monitor() -> None:
    source = Source(UsageReport(LIMITS))
    plane = ControlPlane([WorkspaceHost()], source)
    await plane.close()

    connection = plane.connect()
    await connection.send(CommandEnvelope(command_id="late", payload=HELLO))

    assert source.calls == 0


def test_it_reads_the_hosts_ownership_and_storage() -> None:
    host = WorkspaceHost(HostParts(owner=WorkspaceOwner(pid=1)))
    plane = ControlPlane([host])

    assert plane.hosts == (host,)
    assert plane.read_only
    assert not plane.storage_halted


async def test_the_seqs_stamped_are_reserved_in_the_log_of_every_workspace_served() -> None:
    first, second = FakeStore(), FakeStore()
    hosts = [
        WorkspaceHost(HostParts(workspace_id=name, store=store))
        for name, store in [("a", first), ("b", second)]
    ]
    plane = ControlPlane(hosts)
    connection = plane.connect()
    await connection.send(CommandEnvelope(command_id="hello", payload=HELLO))
    await plane.close()

    assert first.reservations == second.reservations == [SEQ_BLOCK]


async def test_a_host_whose_close_is_cancelled_still_lets_go_of_its_lock_and_ends_streams(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = FakeStore()
    host = in_repository(workspace_id="a", store=store)
    plane = ControlPlane([host])
    connection = await joined(plane, "first")
    add = AddTask(task=TaskSpec(prompt="Add a flag."))
    await connection.send(CommandEnvelope(command_id="add", payload=add))
    await until(connection, of_type(CommandAccepted))
    await until(connection, of_type(CommandAccepted))  # The AddTask's, saving the session, locked.
    [session] = store.locked
    stopping = asyncio.Event()

    async def blocked(self: WorkTurns) -> None:
        stopping.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(WorkTurns, "close", blocked)
    closing = asyncio.create_task(host.close())
    await stopping.wait()
    closing.cancel()

    with pytest.raises(asyncio.CancelledError):
        await closing
    assert store.released == [session]
    await asyncio.wait_for(drained(connection), 5)  # Its stream ended.


def two_hosts() -> list[WorkspaceHost]:
    """Hosts of two workspaces, ``a`` and ``b``."""
    return [WorkspaceHost(HostParts(workspace_id=name, store=FakeStore())) for name in "ab"]


async def test_a_failing_stop_of_the_clones_still_closes_every_host(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hosts = two_hosts()
    plane = ControlPlane(hosts)

    async def failing(self: Clones) -> None:
        raise RuntimeError("The clones didn't stop.")

    monkeypatch.setattr(Clones, "close", failing)

    with pytest.raises(RuntimeError, match="The clones didn't stop"):
        await plane.close()
    assert all(host.closing for host in hosts)


async def test_a_close_cancelled_as_the_clones_stop_still_closes_every_host(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hosts = two_hosts()
    plane = ControlPlane(hosts)
    stopping = asyncio.Event()

    async def blocked(self: Clones) -> None:
        stopping.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(Clones, "close", blocked)
    closing = asyncio.create_task(plane.close())
    await stopping.wait()
    closing.cancel()

    with pytest.raises(asyncio.CancelledError):
        await closing
    assert all(host.closing for host in hosts)
