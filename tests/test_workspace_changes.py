import asyncio
import logging
from collections.abc import Sequence
from dataclasses import replace

import pytest

from orbit.agent.application.control_plane import ControlPlane
from orbit.agent.application.outbox import SEQ_BLOCK
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.application.workspace_source import WorkspaceUnavailable
from orbit.agent.domain.triggers import Trigger
from orbit.agent.domain.workspaces import LOCAL_ONLY, PathKind
from orbit.protocol import (
    BUSY,
    CODER,
    INTERNAL,
    INVALID,
    UNKNOWN,
    AddTask,
    AddWorkspace,
    Attach,
    Catalog,
    CommandAccepted,
    CommandRefused,
    EventEnvelope,
    Notice,
    RemoveWorkspace,
    RunTasks,
    Snapshot,
    Welcome,
    WorkspaceEntry,
)
from tests.agent_fakes import (
    HELLO,
    NO_TREE,
    PLANE_PARTS,
    FakeStore,
    board_of,
    host_for,
    install_greeting,
    logged_with_traceback,
    parts_for,
)
from tests.connection_helpers import joined, say, taken
from tests.loop_quiet import quiet_within
from tests.plane_fakes import (
    FakeSource,
    idle,
    ids,
    payloads,
    refused,
    welcomed,
    working,
    workspace,
)
from tests.server_fakes import TASK
from tests.session_builders import START_DRAFT
from tests.waiting import eventually


class Slow(WorkspaceHost):
    """The host of the workspace ``name`` that waits for ``gate``, if given, before opening its
    latest session, and then fails to if it ``fails``."""

    def __init__(self, name: str, gate: asyncio.Event | None = None, *, fails: bool) -> None:
        super().__init__(
            parts_for(workspace=f"/src/{name}", workspace_id=name, new_id=lambda: f"{name}-1")
        )
        self.gate = gate
        self.fails = fails

    async def open_latest(self) -> None:
        if self.gate is not None:
            await self.gate.wait()
        if self.fails:
            raise RuntimeError("The store is gone.")
        await super().open_latest()


class Unclosable(WorkspaceHost):
    """The host of the workspace ``name`` that fails once it has closed."""

    def __init__(self, name: str) -> None:
        super().__init__(
            parts_for(workspace=f"/src/{name}", workspace_id=name, new_id=lambda: f"{name}-1")
        )

    async def close(self) -> None:
        await super().close()
        raise OSError("The store won't close.")


class Listing(WorkspaceHost):
    """The host of the workspace ``name`` whose entry in the catalog, once ``gate`` is given,
    sets ``listing`` and waits for ``gate``."""

    def __init__(self, name: str) -> None:
        super().__init__(
            parts_for(workspace=f"/src/{name}", workspace_id=name, new_id=lambda: f"{name}-1")
        )
        self.gate: asyncio.Event | None = None
        self.listing = asyncio.Event()

    async def entry(self) -> WorkspaceEntry:
        if self.gate is not None:
            self.listing.set()
            await self.gate.wait()
        return await super().entry()


class SlowSource(FakeSource):
    """Workspaces whose hosts wait for ``gate``, if given, before opening their latest session,
    and then fail to if they ``fail``."""

    def __init__(self, gate: asyncio.Event | None = None, *, fail: bool = True) -> None:
        super().__init__()
        self.latest_gate = gate
        self.fail = fail

    def make(self, name: str) -> WorkspaceHost:
        return Slow(name, self.latest_gate, fails=self.fail)


async def test_adding_a_workspace_serves_it_and_sends_the_catalog_listing_it() -> None:
    source = FakeSource()
    plane = ControlPlane([workspace("a")], workspaces=source, parts=PLANE_PARTS)
    connection = await welcomed(plane)

    await say(connection, "add", AddWorkspace(path="/src/c"))
    catalog, accepted = payloads(taken(connection))
    await plane.close()

    assert ids(catalog) == ["a", "c"]
    assert accepted == CommandAccepted(command_id="add")
    assert source.opened == ["/src/c"]


async def test_a_workspace_added_opens_its_latest_session_raising_session_started() -> None:
    draft = Trigger(on="session_started", role=CODER, prompt="Fix the setup.", draft=True)
    made: list[WorkspaceHost] = []

    class Opening(FakeSource):
        def make(self, name: str) -> WorkspaceHost:
            host = host_for(
                root=f"/src/{name}",
                triggers={START_DRAFT: draft},
                opens_session=True,
                workspace=f"/src/{name}",
                workspace_id=name,
                tree=NO_TREE,
            )
            made.append(host)
            return host

    plane = ControlPlane(workspaces=Opening(), parts=PLANE_PARTS)
    connection = await welcomed(plane)
    await say(connection, "add", AddWorkspace(path="/src/c"))
    await eventually(lambda: [t.status for t in board_of(made[0]).tasks] == ["draft"])
    await plane.close()


async def test_a_workspace_added_reserves_the_seqs_stamped_while_none_was_served() -> None:
    store = FakeStore()

    class Stored(FakeSource):
        def make(self, name: str) -> WorkspaceHost:
            return host_for(workspace=f"/src/{name}", workspace_id=name, store=store)

    plane = ControlPlane(workspaces=Stored(), parts=PLANE_PARTS)
    connection = await welcomed(plane)
    await say(connection, "add", AddWorkspace(path="/src/c"))
    await plane.close()

    assert store.reservations == [SEQ_BLOCK]


async def test_adding_a_workspace_served_already_is_accepted_changing_nothing() -> None:
    source = FakeSource()
    plane = ControlPlane(workspaces=source, parts=PLANE_PARTS)
    connection = await welcomed(plane)
    await say(connection, "add", AddWorkspace(path="/src/c"))
    taken(connection)

    await say(connection, "again", AddWorkspace(path="/src/c"))
    again = payloads(taken(connection))
    await plane.close()

    assert again == [CommandAccepted(command_id="again")]
    assert source.opened == ["/src/c"]


async def test_a_path_inside_a_repository_adds_its_top_level() -> None:
    source = FakeSource(tops={"/src/c/docs": "/src/c"})
    plane = ControlPlane(workspaces=source, parts=PLANE_PARTS)
    connection = await welcomed(plane)

    await say(connection, "add", AddWorkspace(path="/src/c/docs"))
    catalog, _ = payloads(taken(connection))
    await plane.close()

    assert source.opened == ["/src/c"]
    assert isinstance(catalog, Catalog) and catalog.workspaces[0].path == "/src/c"


async def test_a_relative_path_is_refused_as_invalid() -> None:
    plane = ControlPlane(workspaces=FakeSource(), parts=PLANE_PARTS)
    connection = await welcomed(plane)

    await say(connection, "add", AddWorkspace(path="relative"))
    outcome = payloads(taken(connection))
    await plane.close()

    message = "Can't add relative: give the absolute path to a directory."
    assert outcome == [refused("add", INVALID, message)]


async def test_a_path_with_nothing_there_is_refused_as_unknown() -> None:
    plane = ControlPlane(workspaces=FakeSource({"/src/gone": PathKind.MISSING}), parts=PLANE_PARTS)
    connection = await welcomed(plane)

    await say(connection, "add", AddWorkspace(path="/src/gone"))
    outcome = payloads(taken(connection))
    await plane.close()

    assert outcome == [refused("add", UNKNOWN, "Can't add /src/gone: there's nothing there.")]


async def test_a_path_to_a_file_is_refused_as_invalid() -> None:
    source = FakeSource({"/src/notes.txt": PathKind.FILE})
    plane = ControlPlane(workspaces=source, parts=PLANE_PARTS)
    connection = await welcomed(plane)

    await say(connection, "add", AddWorkspace(path="/src/notes.txt"))
    outcome = payloads(taken(connection))
    await plane.close()

    message = "Can't add /src/notes.txt: it isn't a directory."
    assert outcome == [refused("add", INVALID, message)]
    assert source.opened == []


async def test_a_workspace_that_cant_be_served_is_refused_as_invalid_saying_why() -> None:
    source = FakeSource()
    source.unavailable = "Invalid orbit configuration: no roles."
    plane = ControlPlane(workspaces=source, parts=PLANE_PARTS)
    connection = await welcomed(plane)

    await say(connection, "add", AddWorkspace(path="/src/c"))
    outcome = payloads(taken(connection))
    await plane.close()

    message = "Can't add /src/c: Invalid orbit configuration: no roles."
    assert outcome == [refused("add", INVALID, message)]
    assert plane.hosts == ()


async def test_a_workspace_whose_store_fails_partway_is_refused_as_internal_saying_why() -> None:
    source = FakeSource()
    source.unavailable = "The store failed."
    source.unavailable_code = INTERNAL
    plane = ControlPlane(workspaces=source, parts=PLANE_PARTS)
    connection = await welcomed(plane)

    await say(connection, "add", AddWorkspace(path="/src/c"))
    outcome = payloads(taken(connection))
    await plane.close()

    assert outcome == [refused("add", INTERNAL, "Can't add /src/c: The store failed.")]
    assert plane.hosts == ()


async def test_a_local_orbit_refuses_adding_and_removing_workspaces() -> None:
    plane = ControlPlane([workspace("a")], parts=PLANE_PARTS)
    connection = await welcomed(plane)

    await say(connection, "add", AddWorkspace(path="/src/c"))
    await say(connection, "remove", RemoveWorkspace(workspace="a"))
    outcomes = payloads(taken(connection))
    await plane.close()

    assert outcomes == [refused("add", INVALID, LOCAL_ONLY), refused("remove", INVALID, LOCAL_ONLY)]
    assert [host.workspace_id for host in plane.hosts] == ["a"]


async def test_removing_an_idle_workspace_closes_it_and_leaves_the_others() -> None:
    first, second = workspace("a"), workspace("c")
    source = FakeSource()
    plane = ControlPlane([first, second], workspaces=source, parts=PLANE_PARTS)
    in_a = await joined(plane, host=first)
    connection = await welcomed(plane)
    taken(in_a)

    await say(connection, "remove", RemoveWorkspace(workspace="c"))
    catalog, accepted = payloads(taken(connection))
    seen_in_a = payloads(taken(in_a))
    still_open = not first.closing
    await plane.close()

    assert ids(catalog) == ["a"] and accepted == CommandAccepted(command_id="remove")
    assert [ids(event) for event in seen_in_a] == [["a"]]
    assert source.flags == [("c", False)] and source.closed == ["c"]
    assert second.closing and still_open


async def test_a_workspace_whose_flag_cant_be_cleared_stays_served_and_is_refused() -> None:
    host = workspace("c")
    source = FakeSource()
    source.unflag_fails = "The store failed."
    plane = ControlPlane([host], workspaces=source, parts=PLANE_PARTS)
    in_c = await joined(plane, host=host)
    taken(in_c)

    await say(in_c, "remove", RemoveWorkspace(workspace="c"))
    outcome = payloads(taken(in_c))
    served = [served.workspace_id for served in plane.hosts]
    still_open = not host.closing
    await plane.close()

    message = "Can't remove /src/c, which is still served: The store failed."
    assert outcome == [refused("remove", INTERNAL, message)]
    assert served == ["c"] and still_open and in_c.workspace == "c"
    assert source.closed == []


async def test_a_workspace_viewed_as_its_flag_is_cleared_is_restored_and_refused() -> None:
    host = workspace("c")
    source = FakeSource()
    source.flag_gate = asyncio.Event()
    plane = ControlPlane([host], workspaces=source, parts=PLANE_PARTS)
    connection = await welcomed(plane)
    removing = asyncio.create_task(say(connection, "remove", RemoveWorkspace(workspace="c")))
    await quiet_within(0.01)
    viewer = asyncio.create_task(joined(plane, host=host))
    await quiet_within(0.01)

    source.flag_gate.set()
    await asyncio.gather(removing, viewer)
    outcome = payloads(taken(connection))
    served = [served.workspace_id for served in plane.hosts]
    await plane.close()

    message = "Can't remove /src/c: another frontend views its session c-1."
    assert outcome == [refused("remove", BUSY, message)]
    assert served == ["c"] and source.flags == [("c", False)] and source.restored == ["c"]
    assert source.closed == []


async def test_removing_a_workspace_not_served_is_refused_as_unknown() -> None:
    plane = ControlPlane([workspace("a")], workspaces=FakeSource(), parts=PLANE_PARTS)
    connection = await welcomed(plane)

    await say(connection, "remove", RemoveWorkspace(workspace="c"))
    outcome = payloads(taken(connection))
    await plane.close()

    message = "No workspace 'c'; the workspace served is a."
    assert outcome == [refused("remove", UNKNOWN, message)]


async def test_removing_a_workspace_running_a_task_is_refused_as_busy() -> None:
    gate = asyncio.Event()
    started: list[str] = []
    host = working("c", gate, started)
    plane = ControlPlane([host], workspaces=FakeSource(), parts=PLANE_PARTS)
    in_c = await joined(plane, host=host)
    await say(in_c, "add", AddTask(task=TASK))
    await say(in_c, "run", RunTasks())
    await eventually(lambda: started)
    taken(in_c)
    await say(in_c, "remove", RemoveWorkspace(workspace="c"))
    refusals = [e for e in payloads(taken(in_c)) if isinstance(e, CommandRefused)]
    gate.set()
    await asyncio.wait_for(idle(in_c), 5)
    await plane.close()

    assert refusals == [refused("remove", BUSY, "Can't remove /src/c: tasks are running.")]


async def test_removing_a_workspace_another_frontend_views_is_refused_as_busy() -> None:
    host = workspace("c")
    plane = ControlPlane([host], workspaces=FakeSource(), parts=PLANE_PARTS)
    await joined(plane, host=host)
    connection = await welcomed(plane)

    await say(connection, "remove", RemoveWorkspace(workspace="c"))
    outcome = payloads(taken(connection))
    served = [served.workspace_id for served in plane.hosts]
    await plane.close()

    message = "Can't remove /src/c: another frontend views its session c-1."
    assert outcome == [refused("remove", BUSY, message)]
    assert served == ["c"]


async def test_removing_the_workspace_attached_to_leaves_the_connection_free_to_attach() -> None:
    first, second = workspace("a"), workspace("c")
    plane = ControlPlane([first, second], workspaces=FakeSource(), parts=PLANE_PARTS)
    in_c = await joined(plane, host=second)
    taken(in_c)

    await say(in_c, "remove", RemoveWorkspace(workspace="c"))
    removed = payloads(taken(in_c))
    await say(in_c, "attach", Attach(workspace="a", session="a-1"))
    attached = payloads(taken(in_c))
    await plane.close()

    assert [ids(removed[0]), removed[1:]] == [["a"], [CommandAccepted(command_id="remove")]]
    assert in_c.workspace == "a"
    assert any(isinstance(event, Snapshot) for event in attached)
    assert CommandAccepted(command_id="attach") in attached


async def test_an_attach_after_removing_the_workspace_attached_to_gets_a_snapshot() -> None:
    first, second = workspace("a"), workspace("c")
    stale = EventEnvelope(seq=1, session="a-1", payload=Notice(message="stale"))

    async def missed(since: int) -> Sequence[EventEnvelope] | None:
        return [stale]

    install_greeting(first, replace(first.greeting, missed=missed))
    plane = ControlPlane([first, second], workspaces=FakeSource(), parts=PLANE_PARTS)
    connection = plane.connect()
    await say(connection, "hello", HELLO.model_copy(update={"since": 0}))
    await say(connection, "attach-c", Attach(workspace="c", session="c-1"))
    await say(connection, "remove", RemoveWorkspace(workspace="c"))
    taken(connection)
    await say(connection, "attach-a", Attach(workspace="a", session="a-1"))
    attached = payloads(taken(connection))
    await plane.close()

    assert any(isinstance(event, Snapshot) for event in attached)
    assert stale.payload not in attached


async def test_a_workspace_being_added_as_the_control_plane_closes_is_closed_with_it() -> None:
    source = FakeSource()
    source.gate = asyncio.Event()
    plane = ControlPlane(workspaces=source, parts=PLANE_PARTS)
    connection = await welcomed(plane)
    adding = asyncio.create_task(say(connection, "add", AddWorkspace(path="/src/c")))
    await eventually(lambda: source.opened)

    closing = asyncio.create_task(plane.close())
    await quiet_within(0.01)
    source.gate.set()
    await asyncio.gather(adding, closing)

    [host] = source.hosts
    assert host.closing


async def test_a_change_waiting_its_turn_as_the_control_plane_closes_is_refused() -> None:
    source = FakeSource()
    source.gate = asyncio.Event()
    plane = ControlPlane(workspaces=source, parts=PLANE_PARTS)
    first, second = await welcomed(plane), await welcomed(plane)
    adding = asyncio.create_task(say(first, "add", AddWorkspace(path="/src/c")))
    await eventually(lambda: source.opened)

    waiting = asyncio.create_task(say(second, "again", AddWorkspace(path="/src/d")))
    closing = asyncio.create_task(plane.close())
    source.gate.set()
    await asyncio.gather(adding, waiting, closing)

    assert payloads(taken(second)) == [refused("again", INVALID, "Orbit is stopping.")]
    assert source.opened == ["/src/c"]


async def test_a_workspace_whose_latest_session_fails_to_open_is_let_go() -> None:
    source = SlowSource()
    plane = ControlPlane(workspaces=source, parts=PLANE_PARTS)
    connection = await welcomed(plane)

    await say(connection, "add", AddWorkspace(path="/src/c"))
    outcome = payloads(taken(connection))
    served = plane.hosts
    await say(connection, "again", AddWorkspace(path="/src/c"))
    await plane.close()

    message = "Orbit failed to handle AddWorkspace: The store is gone."
    assert outcome == [refused("add", INTERNAL, message)]
    assert served == ()
    assert source.closed == ["c", "c"] and source.flags == [("c", False), ("c", False)]
    assert source.opened == ["/src/c", "/src/c"]
    assert source.hosts[0].closing


async def test_an_add_cancelled_as_its_latest_session_opens_lets_the_workspace_go() -> None:
    gate = asyncio.Event()
    source = SlowSource(gate)
    plane = ControlPlane(workspaces=source, parts=PLANE_PARTS)
    connection = await welcomed(plane)
    adding = asyncio.create_task(say(connection, "add", AddWorkspace(path="/src/c")))
    await eventually(lambda: source.hosts)
    await quiet_within(0.01)

    adding.cancel()
    await asyncio.gather(adding, return_exceptions=True)
    served = plane.hosts
    await plane.close()

    assert adding.cancelled()
    assert served == ()
    assert source.closed == ["c"] and source.flags == [("c", False)]
    assert source.hosts[0].closing


async def test_a_workspace_added_is_not_served_until_its_latest_session_is_open() -> None:
    gate = asyncio.Event()
    source = SlowSource(gate, fail=False)
    plane = ControlPlane(workspaces=source, parts=PLANE_PARTS)
    connection = await welcomed(plane)
    adding = asyncio.create_task(say(connection, "add", AddWorkspace(path="/src/c")))
    await eventually(lambda: source.hosts)
    await quiet_within(0.01)

    served = plane.hosts
    gate.set()
    await adding
    added = [host.workspace_id for host in plane.hosts]
    await plane.close()

    assert served == () and added == ["c"]


async def test_a_workspace_that_fails_to_close_is_still_removed_from_the_catalog() -> None:
    first, second = workspace("a"), Unclosable("c")
    source = FakeSource()
    plane = ControlPlane([first, second], workspaces=source, parts=PLANE_PARTS)
    in_a = await joined(plane, host=first)
    connection = await welcomed(plane)
    taken(in_a)

    await say(connection, "remove", RemoveWorkspace(workspace="c"))
    catalog, outcome = payloads(taken(connection))
    seen_in_a = payloads(taken(in_a))
    await plane.close()

    assert ids(catalog) == ["a"]
    message = "Orbit failed to handle RemoveWorkspace: The store won't close."
    assert outcome == refused("remove", INTERNAL, message)
    assert [ids(event) for event in seen_in_a] == [["a"]]
    assert source.closed == ["c"]


async def test_a_hello_listing_as_a_workspace_is_added_gets_the_catalog_as_it_began() -> None:
    first = Listing("a")
    plane = ControlPlane([first], workspaces=FakeSource(), parts=PLANE_PARTS)
    adder = await welcomed(plane)
    first.gate = gate = asyncio.Event()
    greeted = plane.connect()
    hello = asyncio.create_task(say(greeted, "hello", HELLO))
    await first.listing.wait()

    adding = asyncio.create_task(say(adder, "add", AddWorkspace(path="/src/c")))
    await eventually(lambda: len(plane.hosts) >= 2)
    gate.set()
    await asyncio.gather(hello, adding)
    welcome, catalog = payloads(taken(greeted))
    await plane.close()

    assert isinstance(welcome, Welcome) and ids(catalog) == ["a"]


class Unflaggable(SlowSource):
    """Workspaces, as :class:`SlowSource` gives, that fail to be flagged as ``failing``."""

    def __init__(
        self, gate: asyncio.Event | None = None, *, fail: bool = True, failing: bool
    ) -> None:
        super().__init__(gate, fail=fail)
        self.failing = failing

    async def set_served(self, workspace_id: str, served: bool) -> None:
        if self.flag_gate is not None:
            await self.flag_gate.wait()
        if served == self.failing:
            raise WorkspaceUnavailable("The store failed.", INTERNAL)
        self.flags.append((workspace_id, served))

    async def restore_served(self, workspace_id: str) -> None:
        await self.set_served(workspace_id, True)

    async def close(self, workspace_id: str) -> None:
        self.closed.append(workspace_id)


async def test_an_add_whose_start_fails_refuses_with_its_own_failure_not_the_unflagging(
    caplog: pytest.LogCaptureFixture,
) -> None:
    source = Unflaggable(failing=False)
    plane = ControlPlane(workspaces=source, parts=PLANE_PARTS)
    connection = await welcomed(plane)

    with caplog.at_level(logging.ERROR):
        await say(connection, "add", AddWorkspace(path="/src/c"))
    outcome = payloads(taken(connection))
    served = plane.hosts
    await plane.close()

    message = "Orbit failed to handle AddWorkspace: The store is gone."
    assert outcome == [refused("add", INTERNAL, message)]
    assert served == () and source.closed == ["c"] and source.hosts[0].closing
    flag_failure = "Orbit failed to flag /src/c not served: The store failed."
    assert logged_with_traceback(caplog.records, flag_failure, reported=False)


async def test_an_add_cancelled_stays_cancelled_when_unflagging_fails(
    caplog: pytest.LogCaptureFixture,
) -> None:
    gate = asyncio.Event()
    source = Unflaggable(gate, failing=False)
    plane = ControlPlane(workspaces=source, parts=PLANE_PARTS)
    connection = await welcomed(plane)
    adding = asyncio.create_task(say(connection, "add", AddWorkspace(path="/src/c")))
    await eventually(lambda: source.hosts)
    await quiet_within(0.01)

    with caplog.at_level(logging.ERROR):
        adding.cancel()
        await asyncio.gather(adding, return_exceptions=True)
    outcome = payloads(taken(connection))
    await plane.close()

    assert adding.cancelled() and outcome == []
    assert source.closed == ["c"] and source.hosts[0].closing
    flag_failure = "Orbit failed to flag /src/c not served: The store failed."
    assert logged_with_traceback(caplog.records, flag_failure, reported=False)


async def test_a_remove_gone_busy_is_refused_as_busy_when_flagging_again_fails(
    caplog: pytest.LogCaptureFixture,
) -> None:
    host = workspace("c")
    source = Unflaggable(failing=True)
    source.flag_gate = asyncio.Event()
    plane = ControlPlane([host], workspaces=source, parts=PLANE_PARTS)
    connection = await welcomed(plane)
    removing = asyncio.create_task(say(connection, "remove", RemoveWorkspace(workspace="c")))
    await quiet_within(0.01)
    viewer = asyncio.create_task(joined(plane, host=host))
    await quiet_within(0.01)

    with caplog.at_level(logging.ERROR):
        source.flag_gate.set()
        await asyncio.gather(removing, viewer)
    outcome = payloads(taken(connection))
    served = [served.workspace_id for served in plane.hosts]
    await plane.close()

    message = "Can't remove /src/c: another frontend views its session c-1."
    assert outcome == [refused("remove", BUSY, message)]
    assert served == ["c"] and source.flags == [("c", False)]
    flag_failure = "Orbit failed to flag /src/c served: The store failed."
    assert logged_with_traceback(caplog.records, flag_failure, reported=False)
