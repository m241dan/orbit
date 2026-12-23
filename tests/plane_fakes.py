"""Fakes for a control plane serving several workspaces."""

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
    BusyChanged,
    Catalog,
    CommandRefused,
    Event,
    EventEnvelope,
    OwnershipOffered,
    TurnEndReason,
    WorkspaceCloning,
)
from tests.agent_fakes import (
    HELLO,
    LOCK_RETRY,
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
    """The host of the workspace ``name``, at ``/src/<name>``, its id ``name``, read-only if
    another ``owner`` owns it, trying the repository's ``lock``, if given, to take it over, and
    a clone orbit made if ``managed``."""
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
    """The host of the workspace ``name``, at ``/src/<name>``, its id ``name``, whose tasks run
    through agents playing ``scripts`` and reviews through ``reviewers``, one per launch, with
    the launcher that plays them; its turns' usage is recorded in ``ledger``, if given.
    ``options`` go to :func:`agents_for`, the agents working in the workspace unless they name
    another ``root``, on the habitat path, as :func:`~tests.agent_fakes.session_for`'s do."""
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
    """Wait until ``lane``, the work lane unless given, of ``connection``'s workspace goes
    idle."""
    async for envelope in connection.events():
        event = envelope.payload
        if isinstance(event, BusyChanged) and event.lane == lane and not event.busy:
            return


async def offered(connection: SessionConnection) -> None:
    """Wait until ``connection``'s workspace offers it the repository."""
    async for envelope in connection.events():
        if isinstance(envelope.payload, OwnershipOffered):
            return


class FakeSource:
    """Workspaces for a control plane to serve: each path is a directory, but for those
    ``kinds`` says otherwise, standing for itself, but for those ``tops`` names the top level
    of, and a repository standing for itself to a batch, but for those ``facts`` says
    otherwise; noting the workspaces ``opened``, by path, those opened ``managed``,
    ``closed``, by id, the ``flags`` set and the workspaces ``restored`` served, by id, each
    waiting for ``flag_gate``, if given, and failing as ``unflag_fails`` says, if it does, when it's
    cleared. Each URL ``cloning`` is cloned to
    ``/clones/<its last part>``, reporting one step of progress, then waiting for
    ``clone_gate``, if given, and failing as ``clone_fails`` says, if it does; the clones
    ``removed`` are noted, by path. Purging a workspace would lose what ``lost`` says, by id,
    failing as ``losses_fail`` says, if it does, counting how often it's ``losses_asked``;
    each purge calls ``purging``, if given, as it begins, and those ``purged`` are noted,
    failing as ``purge_fails`` says, if it does. Each workspace
    closed or purged, even if that fails, is noted in ``steps``, in order. The workspace added
    last is at ``latest``, if any, unless finding it fails as ``latest_fails`` says."""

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
        """The host of the workspace ``name``."""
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
    """A new connection to ``plane`` that has said Hello, with nothing queued."""
    connection = plane.connect()
    await say(connection, "hello", HELLO)
    taken(connection)
    return connection


def coders_running(plane: ControlPlane) -> int:
    """How many coders' slots are taken across the workspaces ``plane`` serves."""
    return plane._coders.taken


def checks_running(plane: ControlPlane) -> int:
    """How many check runs' slots are taken across the workspaces ``plane`` serves."""
    return plane._checks.taken


def ids(catalog: Event) -> list[str]:
    """The ids of the workspaces ``catalog`` lists."""
    assert isinstance(catalog, Catalog)
    return [entry.id for entry in catalog.workspaces]


def refused(command_id: str, code: str, message: str) -> CommandRefused:
    return CommandRefused(command_id=command_id, code=code, message=message)
