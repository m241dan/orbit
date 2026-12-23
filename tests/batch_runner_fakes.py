"""A control plane running batches over workspaces a fake source serves, each with agents whose
planner answers every message, and the helpers that watch the batches move."""

import asyncio
import itertools
from collections.abc import AsyncIterator, Callable, Collection, Sequence
from dataclasses import dataclass, field
from datetime import timedelta

import pytest

from orbit.agent.application.batch_frontend import Frontend
from orbit.agent.application.batches import BatchRunner
from orbit.agent.application.connection import SessionConnection
from orbit.agent.application.control_plane import ControlPlane, PlaneParts
from orbit.agent.application.ports import RepositoryLock
from orbit.agent.application.workspace_host import HostParts, WorkspaceHost
from orbit.agent.domain.ownership import WorkspaceOwner
from orbit.agent.domain.sessions import SessionRecord
from orbit.execution.sleeping import Sleep
from orbit.protocol import (
    CODER,
    AutoEnded,
    BatchChanged,
    BatchFinished,
    Catalog,
    Command,
    CommandAccepted,
    CommandEnvelope,
    CommandRefused,
    Event,
    EventEnvelope,
    Snapshot,
    StartBatch,
    TurnEndReason,
    WorkspaceEntry,
)
from orbit.protocol.batches import BatchSpec, BatchSummary
from orbit.tracing import Attributes, AttributeValue, NoSpan, NoTelemetry, Span, Telemetry
from tests.agent_fakes import (
    HELLO,
    LOCK_RETRY,
    ROLES,
    Call,
    FakeStore,
    ScriptedLauncher,
    Ticks,
    agents_for,
    attach_to,
    chats,
    split_on_habitat_path,
)
from tests.batch_fakes import FakeBatchStore
from tests.connection_helpers import say, taken
from tests.plane_fakes import FakeSource, payloads, welcomed
from tests.waiting import pause_for

TURNS = 10
"""How many planner turns each workspace's planner answers."""


def batch_host(
    name: str,
    owner: WorkspaceOwner | None = None,
    saved: tuple[SessionRecord, ...] = (),
    elsewhere: frozenset[str] = frozenset(),
    lock: RepositoryLock | None = None,
) -> tuple[WorkspaceHost, ScriptedLauncher]:
    """The host of the workspace ``name``, at ``/src/<name>``, its id ``name``, with agents
    whose planner answers :data:`TURNS` messages, its sessions numbered ``<name>-1``,
    ``<name>-2`` and so on and kept in a store of its own holding the sessions ``saved``,
    those ``elsewhere`` open in another orbit, read-only if another ``owner`` owns it, its
    repository's ``lock`` tried every :data:`LOCK_RETRY` to take it over, and its launcher."""
    store = FakeStore(workspace_id=name)
    store.saved.extend(saved)
    store.elsewhere.update(elsewhere)
    agent_options, host_options = split_on_habitat_path(
        {"root": f"/src/{name}", "workspace_id": name, "store": store}
    )
    agents, launcher = agents_for(tokens=f"{name}-token", **agent_options)
    launcher.planner_turns = [chats] * TURNS
    numbers = itertools.count(1)
    host = WorkspaceHost(
        HostParts(
            agents=agents,
            workspace=f"/src/{name}",
            new_id=lambda: f"{name}-{next(numbers)}",
            owner=owner,
            lock=lock,
            lock_retry=LOCK_RETRY,
            clock=Ticks(),
            **host_options,
        )
    )
    return host, launcher


def coderless_host(name: str) -> WorkspaceHost:
    """The host of the workspace ``name``, at ``/src/<name>``, its id ``name``, whose coder role
    is disabled, so it refuses every task for it."""
    roles = {**ROLES, CODER: ROLES[CODER].model_copy(update={"enabled": False})}
    agent_options, host_options = split_on_habitat_path(
        {"root": f"/src/{name}", "workspace_id": name, "roles": roles}
    )
    agents, _ = agents_for(tokens=f"{name}-token", **agent_options)
    numbers = itertools.count(1)
    return WorkspaceHost(
        HostParts(
            agents=agents,
            workspace=f"/src/{name}",
            new_id=lambda: f"{name}-{next(numbers)}",
            clock=Ticks(),
            **host_options,
        )
    )


class AgentSource(FakeSource):
    """A :class:`FakeSource` whose workspaces are :func:`batch_host`\\ s, each launcher noted by
    its workspace id in ``launchers``."""

    def __init__(self) -> None:
        super().__init__()
        self.launchers: dict[str, ScriptedLauncher] = {}

    def make(self, name: str) -> WorkspaceHost:
        host, launcher = batch_host(name)
        self.launchers[name] = launcher
        return host


class GatedSource(AgentSource):
    """An :class:`AgentSource` whose planners' first turns each wait for ``gate``, so their
    sessions run work until ``planned`` is set: those of the workspaces ``gated``, or of every
    one."""

    def __init__(self, gated: Collection[str] | None = None) -> None:
        super().__init__()
        self.planned = asyncio.Event()
        self._gated = gated

    def make(self, name: str) -> WorkspaceHost:
        host = super().make(name)
        launcher = self.launchers[name]
        if self._gated is None or name in self._gated:
            launcher.planner_turns = [self._wait, *launcher.planner_turns]
        return host

    async def _wait(self, call: Call) -> TurnEndReason:
        await self.planned.wait()
        return "completed"


class CutFrontend:
    """The connection ``inner``, whose events end once the first command of the type ``after``
    sent on it is accepted, as if the control plane had gone."""

    def __init__(self, inner: Frontend, after: type[Command]) -> None:
        self._inner = inner
        self._after = after
        self._cut: str | None = None

    async def send(self, envelope: CommandEnvelope, /) -> None:
        if self._cut is None and isinstance(envelope.payload, self._after):
            self._cut = envelope.command_id
        await self._inner.send(envelope)

    async def events(self) -> AsyncIterator[EventEnvelope]:
        async for envelope in self._inner.events():
            yield envelope
            event = envelope.payload
            if isinstance(event, CommandAccepted) and event.command_id == self._cut:
                return

    async def close(self) -> None:
        await self._inner.close()


class EndedFrontend:
    """A connection whose events end before anything is answered, its greeting included, as if
    the control plane had gone."""

    async def send(self, envelope: CommandEnvelope, /) -> None:
        pass

    async def events(self) -> AsyncIterator[EventEnvelope]:
        ended: tuple[EventEnvelope, ...] = ()
        for envelope in ended:
            yield envelope

    async def close(self) -> None:
        pass


class HeldFrontend:
    """The connection ``inner``, whose events, once a command of the type ``after`` is sent on
    it, setting ``sent``, wait for ``release``, as if the control plane were slow to answer."""

    def __init__(self, inner: Frontend, after: type[Command]) -> None:
        self._inner = inner
        self._after = after
        self.sent = asyncio.Event()
        self.release = asyncio.Event()

    async def send(self, envelope: CommandEnvelope, /) -> None:
        if isinstance(envelope.payload, self._after):
            self.sent.set()
        await self._inner.send(envelope)

    async def events(self) -> AsyncIterator[EventEnvelope]:
        async for envelope in self._inner.events():
            if self.sent.is_set():
                await self.release.wait()
            yield envelope

    async def close(self) -> None:
        await self._inner.close()


class HeldCloseFrontend:
    """The connection ``inner``, whose closing sets ``closing`` and waits for ``release``, as
    if the control plane were slow to let it go."""

    def __init__(self, inner: Frontend) -> None:
        self._inner = inner
        self.closing = asyncio.Event()
        self.release = asyncio.Event()

    async def send(self, envelope: CommandEnvelope, /) -> None:
        await self._inner.send(envelope)

    def events(self) -> AsyncIterator[EventEnvelope]:
        return self._inner.events()

    async def close(self) -> None:
        self.closing.set()
        await self.release.wait()
        await self._inner.close()


@dataclass(frozen=True, eq=False)
class NotedSpan(NoSpan):
    """A span called ``name`` noting the ``attributes`` set on it, which it adds to ``ended``,
    with its name, as it ends."""

    ended: list[tuple[str, dict[str, AttributeValue]]]
    attributes: dict[str, AttributeValue] = field(default_factory=dict)

    def set(self, **attributes: AttributeValue) -> None:
        self.attributes.update(attributes)

    def set_attributes(self, attributes: Attributes) -> None:
        self.attributes.update(attributes)

    def end(self) -> None:
        self.ended.append((self.name, dict(self.attributes)))


class EndedSpans(NoTelemetry):
    """Telemetry noting each span it starts in ``ended`` as soon as it ends, with the attributes
    set on it, where a test can see it while the spans of others still run."""

    def __init__(self) -> None:
        self.ended: list[tuple[str, dict[str, AttributeValue]]] = []

    def start(
        self, name: str, attributes: Attributes | None = None, links: Sequence[Span] = ()
    ) -> NotedSpan:
        """A span called ``name``, with ``attributes``, noted as it ends."""
        return NotedSpan(name, self.ended, dict(attributes or {}))

    def outcomes(self, name: str) -> list[AttributeValue | None]:
        """The ``orbit.batch.outcome`` of each span called ``name`` ended so far, in order."""
        return [
            attributes.get("orbit.batch.outcome")
            for ended, attributes in self.ended
            if ended == name
        ]


class HeldSleeps:
    """Sleeps that each wait until a test wakes them, every length of time asked for noted in
    ``slept``, and ``asleep`` set while one waits."""

    def __init__(self) -> None:
        self.slept: list[timedelta] = []
        self.asleep = asyncio.Event()
        self._woken = asyncio.Event()

    async def sleep(self, duration: timedelta) -> None:
        """Note ``duration``, then wait until :meth:`wake` is called."""
        self.slept.append(duration)
        self.asleep.set()
        await self._woken.wait()

    async def wake(self) -> None:
        """End the sleeps waiting, once one does, within five seconds."""
        await asyncio.wait_for(self.asleep.wait(), 5)
        woken = self._woken
        self._woken = asyncio.Event()
        self.asleep.clear()
        woken.set()


class Running:
    """A control plane keeping batches in ``store``, serving ``hosts`` and the workspaces
    ``source`` adds, traced with ``telemetry``, if given, with a connection, once begun, that
    hears every change to the batches, each noted in ``seen``, and every batch finishing, each
    noted in ``finished``, as :meth:`until` reads them; the batch runner sleeps with
    ``sleep``, if given, or else through ``sleeps``, never on the event loop's clock."""

    def __init__(
        self,
        source: FakeSource,
        store: FakeBatchStore | None = None,
        hosts: tuple[WorkspaceHost, ...] = (),
        telemetry: Telemetry | None = None,
        sleep: Sleep | None = None,
    ) -> None:
        self.source = source
        self.store = store or FakeBatchStore()
        self.sleeps = HeldSleeps()
        parts = PlaneParts(
            batches=self.store,
            sleep=sleep or self.sleeps.sleep,
            telemetry=telemetry or NoTelemetry(),
        )
        self.plane = ControlPlane(hosts, workspaces=source, parts=parts)
        self._watcher: SessionConnection | None = None
        self.seen: list[BatchSummary] = []
        self.finished: list[BatchFinished] = []

    async def begin(self) -> None:
        """Start the control plane, running the batches kept, and greet the watcher."""
        await self.plane.start()
        self._watcher = await welcomed(self.plane)

    @property
    def runner(self) -> BatchRunner:
        """What runs the batches kept."""
        runner = self.plane._runner
        assert runner is not None, "A plane keeping batches runs them."
        return runner

    @property
    def watcher(self) -> SessionConnection:
        assert self._watcher is not None, "Begun first."
        return self._watcher

    async def start(self, spec: BatchSpec) -> None:
        """Start the batch ``spec``."""
        await say(self.watcher, "start", StartBatch(spec=spec))

    async def ask(self, command: Command) -> CommandAccepted | CommandRefused:
        """The outcome of ``command``, sent on a connection of its own."""
        connection = await welcomed(self.plane)
        await say(connection, "ask", command)
        outcome = next(
            event
            for event in payloads(taken(connection))
            if isinstance(event, CommandAccepted | CommandRefused)
        )
        await connection.close()
        return outcome

    async def until(
        self, done: Callable[[BatchSummary], bool], name: str = "bug-sweep"
    ) -> BatchSummary:
        """The batch ``name`` once a change to it is ``done``, each change within five
        seconds."""
        stream = self.watcher.events()
        while True:
            envelope = await asyncio.wait_for(anext(stream), 5)
            batch = self._note(envelope.payload, name)
            if batch is not None and done(batch):
                return batch

    def _note(self, event: Event, name: str) -> BatchSummary | None:
        """The batch ``name`` as ``event`` changes it, noted in ``seen``, if it's a
        ``BatchChanged`` holding it; a ``BatchFinished`` is noted in ``finished``."""
        if isinstance(event, BatchFinished):
            self.finished.append(event)
        if not isinstance(event, BatchChanged) or event.batch.name != name:
            return None
        self.seen.append(event.batch)
        return event.batch

    def hear_finished(self) -> list[BatchFinished]:
        """Every batch finishing the watcher has heard of: those :meth:`until` read, then those
        queued for it since, which are taken."""
        queued = payloads(taken(self.watcher))
        return [*self.finished, *(event for event in queued if isinstance(event, BatchFinished))]

    def cut_after(self, command: type[Command]) -> None:
        """Have the next connection the batch runner makes end its events once a ``command`` it
        sends is accepted, as :class:`CutFrontend` does."""
        runner = self.plane._runner
        assert runner is not None, "A plane keeping batches runs them."
        connect = runner._connect

        def cut_once() -> Frontend:
            runner._connect = connect
            return CutFrontend(connect(), command)

        runner._connect = cut_once

    def end_next(self) -> None:
        """Have the next connection the batch runner makes end before anything is answered, as
        :class:`EndedFrontend` does."""
        runner = self.runner
        connect = runner._connect

        def end_once() -> Frontend:
            runner._connect = connect
            return EndedFrontend()

        runner._connect = end_once

    def hold_after(self, command: type[Command]) -> HeldFrontend:
        """The next connection the batch runner makes, its events held once a ``command`` it
        sends is sent, as :class:`HeldFrontend` does."""
        runner = self.plane._runner
        assert runner is not None, "A plane keeping batches runs them."
        connect = runner._connect
        held = HeldFrontend(connect(), command)

        def hold_once() -> Frontend:
            runner._connect = connect
            return held

        runner._connect = hold_once
        return held

    def hold_hub_after(self, command: type[Command]) -> HeldFrontend:
        """The next connection the batch runner's hub makes, its events held once a ``command``
        it sends is sent, as :class:`HeldFrontend` does."""
        hub = self.runner._hub
        connect = hub._connect
        held = HeldFrontend(connect(), command)

        def hold_once() -> Frontend:
            hub._connect = connect
            return held

        hub._connect = hold_once
        return held

    def hold_close(self) -> HeldCloseFrontend:
        """The next connection the batch runner makes, its closing held, as
        :class:`HeldCloseFrontend` does."""
        runner = self.runner
        connect = runner._connect
        held = HeldCloseFrontend(connect())

        def hold_once() -> Frontend:
            runner._connect = connect
            return held

        runner._connect = hold_once
        return held

    def host(self, workspace_id: str) -> WorkspaceHost:
        """The host serving ``workspace_id``."""
        return next(host for host in self.plane.hosts if host.workspace_id == workspace_id)

    async def end_auto(
        self, workspace_id: str, outcome: str = "done", phases: int = 1, summary: str = ""
    ) -> None:
        """Have the open session of ``workspace_id`` say auto ended its goal with ``outcome``
        after ``phases`` phases, as ``summary`` says."""
        event = AutoEnded(outcome=outcome, phases=phases, summary=summary)
        await self.host(workspace_id).outbox.put(event)

    async def entry(self, workspace_id: str) -> WorkspaceEntry:
        """The catalog's entry for ``workspace_id``, as a new connection is greeted with."""
        connection = self.plane.connect()
        await say(connection, "hello", HELLO)
        catalog = payloads(taken(connection))[-1]
        await connection.close()
        assert isinstance(catalog, Catalog)
        return next(entry for entry in catalog.workspaces if entry.id == workspace_id)

    async def snapshot(self, workspace_id: str) -> Snapshot:
        """The snapshot of the open session of ``workspace_id``, as a new connection attaching
        is greeted with."""
        connection = self.plane.connect()
        await say(connection, "hello", HELLO)
        await say(connection, "attach", attach_to(self.host(workspace_id)))
        snapshot = next(
            event for event in payloads(taken(connection)) if isinstance(event, Snapshot)
        )
        await connection.close()
        return snapshot

    async def close(self) -> None:
        await self.plane.close()


async def runs_work(host: WorkspaceHost) -> bool:
    """Whether the open session of ``host`` runs work."""
    entry = await host.entry()
    return any(session.active and session.state == "running" for session in entry.sessions)


async def launched(launcher: ScriptedLauncher, count: int = 1) -> None:
    """Wait until ``launcher`` launched ``count`` agents."""
    while len(launcher.launches) < count:
        await pause_for(0.01, why="polls the launcher, which tells no one")


async def logged(caplog: pytest.LogCaptureFixture, message: str) -> None:
    """Wait until ``message`` is logged."""
    while message not in caplog.messages:
        await pause_for(0.01, why="polls the log, which tells no one")
