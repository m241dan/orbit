import asyncio
from collections.abc import Callable, Sequence
from pathlib import PurePath
from typing import Any

from orbit.agent.application.connection import SessionConnection
from orbit.agent.application.control_plane import ControlPlane
from orbit.agent.application.ports import CloneFailed, RepositoryLock, UsageLedger
from orbit.agent.application.workspace_host import HostParts, WorkspaceHost
from orbit.agent.application.workspace_source import WorkspaceUnavailable
from orbit.agent.domain.batch_file import PathFacts
from orbit.agent.domain.ownership import WorkspaceOwner
from orbit.agent.domain.purging import Purged, PurgeLosses
from orbit.agent.domain.workspaces import PathKind, RegisteredWorkspace
from orbit.protocol import (
    INTERNAL,
    INVALID,
    WORK_LANE,
    Activity,
    BusyChanged,
    Catalog,
    CommandRefused,
    Event,
    EventEnvelope,
    OwnershipOffered,
    SessionStateChanged,
    TurnEndReason,
    WorkspaceCloning,
)
from tests.agent_fakes import (
    HELLO,
    LOCK_RETRY,
    PLANE_PARTS,
    Call,
    Script,
    ScriptedLauncher,
    agents_for,
    host_for,
    split_on_habitat_path,
)
from tests.connection_helpers import say, taken


def workspace(
    name: str,
    *,
    owner: WorkspaceOwner | None = None,
    lock: RepositoryLock | None = None,
    managed: bool = False,
) -> WorkspaceHost:
    return host_for(
        workspace=f"/src/{name}",
        workspace_id=name,
        new_id=lambda: f"{name}-1",
        owner=owner,
        lock=lock,
        lock_retry=LOCK_RETRY,
        managed=managed,
    )


def payloads(envelopes: Sequence[EventEnvelope]) -> list[Event]:
    return [envelope.payload for envelope in envelopes]


def told_activity(connection: SessionConnection) -> tuple[Activity, ...]:
    """The activity of the last session state ``connection`` was told since it was last taken."""
    events = payloads(taken(connection))
    return [event for event in events if isinstance(event, SessionStateChanged)][-1].activity


def working(name: str, gate: asyncio.Event, started: list[str]) -> WorkspaceHost:
    """The host of the workspace ``name`` whose task's agent notes it in ``started`` and then
    waits for ``gate`` before giving up."""

    async def waits(call: Call) -> TurnEndReason:
        started.append(name)
        await gate.wait()
        await call("give_up", reason="Done waiting.")
        return "completed"

    host, _ = agent_workspace(name, waits)
    return host


def agent_workspace(
    name: str,
    *scripts: Script,
    reviewers: Sequence[Script] = (),
    ledger: UsageLedger | None = None,
    **options: Any,
) -> tuple[WorkspaceHost, ScriptedLauncher]:
    given = {"root": f"/src/{name}", **options, "workspace_id": name, "ledger": ledger}
    agent_options, host_options = split_on_habitat_path(given)
    agents, launcher = agents_for(
        *scripts, reviewers=reviewers, tokens=f"{name}-token", **agent_options
    )
    host = WorkspaceHost(
        HostParts(
            agents=agents,
            workspace=f"/src/{name}",
            new_id=lambda: f"{name}-1",
            **host_options,
        )
    )
    return host, launcher


async def idle(connection: SessionConnection, lane: str = WORK_LANE) -> None:
    async for envelope in connection.events():
        event = envelope.payload
        if isinstance(event, BusyChanged) and event.lane == lane and not event.busy:
            return


async def offered(connection: SessionConnection) -> None:
    async for envelope in connection.events():
        if isinstance(envelope.payload, OwnershipOffered):
            return


class FakeSource:
    """Workspaces for a control plane to serve, each path a directory standing for itself unless
    ``kinds``, ``tops`` or ``facts`` say otherwise, noting in its lists what it opens, closes,
    flags, restores, clones, removes and purges, each close and purge in ``steps`` too, in order.
    Each ``_gate``, if given, holds its operation, and each ``_fails`` or ``_fail``, if set, is how
    it fails."""

    def __init__(
        self,
        kinds: dict[str, PathKind] | None = None,
        tops: dict[str, str] | None = None,
    ) -> None:
        self.cloning: list[str] = []
        self.clone_gate: asyncio.Event | None = None
        self.clone_fails: str | None = None
        self.removed: list[str] = []
        self.managed: list[str] = []
        self.kinds = kinds or {}
        self.tops = tops or {}
        self.facts: dict[str, PathFacts] = {}
        self.opened: list[str] = []
        self.closed: list[str] = []
        self.hosts: list[WorkspaceHost] = []
        self.gate: asyncio.Event | None = None
        self.unavailable: str | None = None
        self.unavailable_code = INVALID
        self.flags: list[tuple[str, bool]] = []
        self.restored: list[str] = []
        self.flag_gate: asyncio.Event | None = None
        self.unflag_fails: str | None = None
        self.lost: dict[str, PurgeLosses] = {}
        self.losses_fail: str | None = None
        self.losses_asked = 0
        self.purging: Callable[[], None] | None = None
        self.purged: list[str] = []
        self.purge_fails: str | None = None
        self.steps: list[str] = []
        self.latest: str | None = None
        self.latest_fails: str | None = None

    async def kind(self, path: str) -> PathKind:
        return self.kinds.get(path, PathKind.DIRECTORY)

    async def top_level(self, path: str) -> str:
        return self.tops.get(path, path)

    async def read_path_facts(self, path: str) -> PathFacts:
        return self.facts.get(path, PathFacts(kind="repository", resolved=path))

    async def clone(self, url: str, progress: Callable[[WorkspaceCloning], None]) -> str:
        self.cloning.append(url)
        progress(WorkspaceCloning(url=url, phase="Receiving objects", percent=50))
        if self.clone_gate is not None:
            await self.clone_gate.wait()
        if self.clone_fails is not None:
            raise CloneFailed(self.clone_fails)
        return f"/clones/{PurePath(url).name}"

    async def remove(self, path: str) -> None:
        self.removed.append(path)

    async def open(self, root: str, *, managed: bool = False) -> WorkspaceHost:
        self.opened.append(root)
        if managed:
            self.managed.append(root)
        if self.gate is not None:
            await self.gate.wait()
        if self.unavailable is not None:
            raise WorkspaceUnavailable(self.unavailable, self.unavailable_code)
        host = self.make(PurePath(root).name)
        self.hosts.append(host)
        return host

    def make(self, name: str) -> WorkspaceHost:
        return workspace(name)

    async def set_served(self, workspace_id: str, served: bool) -> None:
        if self.flag_gate is not None:
            await self.flag_gate.wait()
        if not served and self.unflag_fails is not None:
            raise WorkspaceUnavailable(self.unflag_fails, INTERNAL)
        self.flags.append((workspace_id, served))

    async def restore_served(self, workspace_id: str) -> None:
        if self.flag_gate is not None:
            await self.flag_gate.wait()
        self.restored.append(workspace_id)

    async def latest_added(self) -> str | None:
        if self.latest_fails is not None:
            raise WorkspaceUnavailable(self.latest_fails, INTERNAL)
        return self.latest

    async def close(self, workspace_id: str) -> None:
        assert (workspace_id, False) in self.flags
        self.steps.append(f"close {workspace_id}")
        self.closed.append(workspace_id)

    async def losses(self, workspace_id: str) -> PurgeLosses:
        self.losses_asked += 1
        if self.losses_fail is not None:
            raise WorkspaceUnavailable(self.losses_fail, INTERNAL)
        return self.lost.get(workspace_id, PurgeLosses())

    async def purge(self, workspace_id: str) -> Purged:
        if self.purging is not None:
            self.purging()
        assert (workspace_id, False) in self.flags
        self.steps.append(f"purge {workspace_id}")
        if self.purge_fails is not None:
            raise WorkspaceUnavailable(self.purge_fails, INTERNAL)
        self.purged.append(workspace_id)
        workspace = RegisteredWorkspace(workspace_id, f"/src/{workspace_id}", False, False)
        return Purged(workspace, sessions=0, fallback_files=0, uploads=0, clone=None)


async def welcomed(plane: ControlPlane) -> SessionConnection:
    connection = plane.connect()
    await say(connection, "hello", HELLO)
    taken(connection)
    return connection


def coders_running(plane: ControlPlane) -> int:
    return plane._coders.taken


def checks_running(plane: ControlPlane) -> int:
    return plane._checks.taken


def ids(catalog: Event) -> list[str]:
    assert isinstance(catalog, Catalog)
    return [entry.id for entry in catalog.workspaces]


def refused(command_id: str, code: str, message: str) -> CommandRefused:
    return CommandRefused(command_id=command_id, code=code, message=message)


async def read_catalog(host: WorkspaceHost) -> Catalog:
    plane = ControlPlane([host], parts=PLANE_PARTS)
    connection = plane.connect()
    await say(connection, "hello", HELLO)
    _, listed = payloads(taken(connection))
    await plane.close()
    assert isinstance(listed, Catalog)
    return listed


def take_session_states(connection: SessionConnection, session: str) -> list[SessionStateChanged]:
    return [
        event
        for event in payloads(taken(connection))
        if isinstance(event, SessionStateChanged) and event.session == session
    ]
