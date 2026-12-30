import asyncio
import functools
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, replace
from typing import Literal

from orbit.agent.application.background_runs import BackgroundRuns
from orbit.agent.application.batches import Batches, BatchRunner, RunnerParts
from orbit.agent.application.browsing import Browsing
from orbit.agent.application.check_slots import CheckSlots
from orbit.agent.application.clones import Clones
from orbit.agent.application.closing import close_all
from orbit.agent.application.coder_slots import CoderSlots
from orbit.agent.application.command_trace import (
    ACCEPTED,
    CommandScope,
    RefusedOutcome,
    command_span,
    record_outcome,
)
from orbit.agent.application.connection import (
    ConnectionParts,
    Connections,
    Place,
    Publish,
    SessionConnection,
)
from orbit.agent.application.connection_trace import attached, detached, heard
from orbit.agent.application.container_memory import ContainerMemory
from orbit.agent.application.content_trace import (
    find_no_agent,
    record_command,
    record_event,
)
from orbit.agent.application.control_stream import ControlStream
from orbit.agent.application.failures import command_failure, log_unexpected, outcome
from orbit.agent.application.habitat_parts import HabitatParts
from orbit.agent.application.handshake import HandshakeParts
from orbit.agent.application.keeper import Clock, local_now
from orbit.agent.application.outbox import Seqs
from orbit.agent.application.pair_landings import LandingParts
from orbit.agent.application.plane_gauges import PlaneGauges
from orbit.agent.application.ports import (
    BatchStore,
    IdentityStateFailed,
    IdentityStates,
    PairStore,
    RuntimeFailed,
    SeqMark,
    StoreFailed,
    UsageLedger,
    UsageSource,
)
from orbit.agent.application.seq_mark import MarkReservations
from orbit.agent.application.served_set import ServedParts, ServedSet
from orbit.agent.application.task_pairs import NoOpenSession, PairSide, TaskPairs
from orbit.agent.application.usage_monitor import UsageMonitor
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.application.workspace_source import WorkspaceSource, WorkspaceUnavailable
from orbit.agent.domain.background_tests import BackgroundEnabled
from orbit.agent.domain.batches import LOCAL_BATCHES
from orbit.agent.domain.catalog import (
    BackgroundView,
    catalog,
    find_shown_background,
    has_background_changed,
    show_background,
)
from orbit.agent.domain.command_targets import find_named_task
from orbit.agent.domain.containers import UNNAMED_ORBIT, label_run
from orbit.agent.domain.listings import LOCAL_BROWSING
from orbit.agent.domain.mounts import AGENT_IDENTITY
from orbit.agent.domain.previous_version import ProtocolSupport
from orbit.agent.domain.refusals import Refused
from orbit.agent.domain.workspaces import LOCAL_ONLY, addressed_workspace, served_workspace
from orbit.execution import ignore_awaited, ignore_change
from orbit.execution.sleeping import Sleep, sleep_for
from orbit.protocol import (
    HANDLED,
    INVALID,
    AddWorkspace,
    Attach,
    BuildHabitat,
    Catalog,
    Command,
    CommandAccepted,
    CommandEnvelope,
    CommandRefused,
    ConfirmHabitat,
    DeleteBatch,
    Disposition,
    EditContract,
    Event,
    EventEnvelope,
    Hello,
    ListDirectory,
    ReadMemoryUse,
    RemoveWorkspace,
    ResumeBatch,
    StartBatch,
    StopBatch,
    TaskStatus,
    TurnFinished,
    UsageChanged,
    Watch,
    WorkspaceEntry,
)
from orbit.protocol.batches import BatchSummary, BatchUpdate
from orbit.protocol.pairs import (
    UNKNOWN_PAIR,
    find_contract_edit_refusal_code,
    word_contract_edit_refusal,
)
from orbit.tracing import Gauges, NoGauges, NoTelemetry, Span, SpanName, Telemetry, no_span

_NO_TELEMETRY = NoTelemetry()
_NO_GAUGES = NoGauges()
_THIS_PROTOCOL = ProtocolSupport()

type _BatchBase = Literal["listed", "owed"]

_OwnCommand = (
    AddWorkspace
    | RemoveWorkspace
    | Attach
    | Watch
    | ListDirectory
    | BuildHabitat
    | ConfirmHabitat
    | ReadMemoryUse
    | EditContract
)

type _Taken = Disposition | BatchUpdate


def _last_seq(hosts: Iterable[WorkspaceHost], mark: SeqMark | None) -> int:
    marked = 0 if mark is None else mark.max_seq()
    return max([marked, *(host.outbox.last_seq for host in hosts)])


def _across[T](
    hosts: Iterable[WorkspaceHost], items: Callable[[WorkspaceHost], Iterable[T]]
) -> list[T]:
    return [item for host in hosts for item in items(host)]


class _ControlEvents:
    def __init__(
        self,
        seqs: Seqs,
        everywhere: Callable[[], Iterable[Connections]],
        telemetry: Telemetry,
    ) -> None:
        self._seqs = seqs
        self._everywhere = everywhere
        self._telemetry = telemetry

    def stamp(
        self, item: Event, viewed: str | None = None, *, logged: bool = True
    ) -> EventEnvelope:
        envelope = self._telemetry.carry(EventEnvelope(seq=self._seqs.next(), payload=item))
        if viewed is None and logged:
            record_event(self._telemetry, envelope, find_no_agent)
        return envelope

    def put_nowait(self, item: Event) -> None:
        envelope = self.stamp(item)
        for connections in self._everywhere():
            connections.broadcast(envelope)

    async def put(self, item: Event) -> None:
        self.put_nowait(item)

    def announce(self, item: Event) -> None:
        envelope = self.stamp(item)
        for connections in self._everywhere():
            connections.announce(envelope)


async def _change_batch(
    runner: BatchRunner, command: StopBatch | ResumeBatch | DeleteBatch
) -> None:
    if isinstance(command, StopBatch):
        await runner.stop(command.name, command.mode)
    elif isinstance(command, ResumeBatch):
        await runner.resume(command.name)
    else:
        await runner.delete(command.name)


class _ServedHosts:
    def __init__(self, hosts: dict[str, WorkspaceHost]) -> None:
        self._hosts = hosts

    def list_open_sessions(self) -> dict[str, str]:
        return {workspace_id: host.saved_session.id for workspace_id, host in self._hosts.items()}

    def find_pair_side(self, workspace: str) -> PairSide | NoOpenSession | None:
        host = self._hosts.get(workspace) or next(
            (host for host in self._hosts.values() if host.path == workspace), None
        )
        return None if host is None else host.make_pair_side()

    def find_path(self, workspace_id: str) -> str | None:
        host = self._hosts.get(workspace_id)
        return None if host is None else host.path

    async def hold_auto(self, workspace_id: str, session: str) -> None:
        host = self._hosts.get(workspace_id)
        if host is not None:
            await host.hold_auto(session)


@dataclass(frozen=True, kw_only=True)
class PlaneParts:
    habitat: HabitatParts
    mark: SeqMark | None = None
    ledger: UsageLedger | None = None
    batches: BatchStore | None = None
    pairs: PairStore | None = None
    clock: Clock = local_now
    sleep: Sleep = sleep_for
    orbit_id: str = UNNAMED_ORBIT
    telemetry: Telemetry = _NO_TELEMETRY
    gauges: Gauges = _NO_GAUGES
    protocol: ProtocolSupport = _THIS_PROTOCOL


async def _record_start_up(
    name: str, action: Callable[[], Awaitable[None]] | None, telemetry: Telemetry
) -> None:
    """Run ``action``, if any, on a span of its own; a runtime or identity state failure marks the
    span failed rather than raising, so start-up goes on."""
    if action is None:
        return
    with no_span(), telemetry.span(name) as span:
        try:
            await action()
        except (RuntimeFailed, IdentityStateFailed) as error:
            span.error(str(error), error)


async def _remove_run_conversations(identities: Iterable[IdentityStates], orbit_id: str) -> None:
    for each in identities:
        await each.remove_run_conversations(AGENT_IDENTITY, orbit_id)
        await each.remove_dead_run_conversations(AGENT_IDENTITY)


class ControlPlane:
    """Routes every command to the host of the workspace it's for, passing each host's events
    to the connections attached to its workspace; :meth:`close` stops what :meth:`start` and the
    connections started."""

    def __init__(
        self,
        hosts: Iterable[WorkspaceHost] = (),
        usage: UsageSource | None = None,
        workspaces: WorkspaceSource | None = None,
        browsing: Browsing | None = None,
        *,
        parts: PlaneParts,
    ) -> None:
        self._telemetry = parts.telemetry
        self._gauges = parts.gauges
        self._hosts = {host.workspace_id: host for host in hosts}
        self._workspaces = workspaces
        self._browsing = browsing
        self._changing = asyncio.Lock()
        self._reservations = None if parts.mark is None else MarkReservations(parts.mark)
        self._seqs = Seqs(_last_seq(self._hosts.values(), parts.mark), self._reserve)
        self._lobby = Connections(ignore_change, lambda: "")
        self._events = _ControlEvents(self._seqs, self._everywhere, parts.telemetry)
        self._place = Place(self._events, self._events.stamp, self._lobby)
        self._usage = UsageMonitor(usage, self._events.put) if usage else None
        self._clones = Clones(self._events.announce)
        self._coders = CoderSlots(changed=self._check_states)
        self._checks = CheckSlots(changed=self._check_states)
        self._containers = ContainerMemory(
            parts.habitat.memory_gate, parts.habitat.container_capacity, self._check_states
        )
        self._background_tests = BackgroundRuns(
            lambda: self._hosts.values(),
            parts.clock,
            parts.sleep,
            parts.telemetry,
            changed=self._tell_background,
        )
        self._background_shown = self._find_background_view()
        self._shown: Catalog | None = None
        self._pairs = self._make_pairs(parts)
        self._habitat = parts.habitat
        self._orbit_id = parts.orbit_id
        self._protocol = parts.protocol
        self._stream = ControlStream(self._events, self._everywhere, parts.ledger, parts.clock)
        PlaneGauges(
            lambda: self.hosts, lambda: self._stream.agents, self._coders, self._lobby
        ).register(parts.gauges)
        for host in self._hosts.values():
            self._serve(host)
        self._started = False
        self._closing = False
        self._served_set = None if workspaces is None else ServedSet(self._served_parts(workspaces))
        self._batch_base: _BatchBase = "listed"
        self._batches = self._make_batches(workspaces, parts.batches)
        self._runner = self._make_runner(workspaces, parts)

    def _make_pairs(self, parts: PlaneParts) -> TaskPairs | None:
        if parts.pairs is None:
            return None
        landing_parts = LandingParts(sleep=parts.sleep, telemetry=parts.telemetry)
        find_side = _ServedHosts(self._hosts).find_pair_side
        return TaskPairs(parts.pairs, find_side, parts=landing_parts)

    def _make_batches(
        self, workspaces: WorkspaceSource | None, store: BatchStore | None
    ) -> Batches | None:
        if workspaces is None or store is None:
            return None
        return Batches(store, workspaces, self._browsing, self._tell_batches)

    def _make_runner(
        self, workspaces: WorkspaceSource | None, parts: PlaneParts
    ) -> BatchRunner | None:
        if self._batches is None or workspaces is None:
            return None
        hosts = _ServedHosts(self._hosts)
        runner_parts = RunnerParts(telemetry=parts.telemetry, sleep=parts.sleep)
        return BatchRunner(self._batches, self.connect, workspaces, hosts, runner_parts)

    def _served_parts(self, workspaces: WorkspaceSource) -> ServedParts:
        return ServedParts(
            hosts=self._hosts,
            workspaces=workspaces,
            changing=self._changing,
            closing=lambda: self._closing,
            coders=self._coders,
            checks=self._checks,
            containers=self._containers,
            drop_background_tests=self._background_tests.drop,
            clones=self._clones,
            browsing=self._browsing,
            serve=self._serve,
            begin=self._begin,
            detach=self._detach,
            changed=self._changed,
            reread_totals=self._stream.reread_totals,
        )

    def _serve(self, host: WorkspaceHost) -> None:
        if self._reservations is None and self._seqs.reserved > host.outbox.last_seq:
            host.outbox.reserve(self._seqs.reserved)
        self._seqs.catch_up(host.outbox.last_seq)
        host.outbox.seqs = self._seqs
        host.outbox.deliver = lambda envelope: self._deliver(host, envelope)
        host.catalog_changed = self._publish_catalog
        host.latest_usage = self._latest_usage
        host.coder_slots = self._coders
        host.check_slots = self._checks
        host.container_memory = self._containers
        host.usage_recorded = self._stream.add_usage
        host.background_tests = self._background_tests
        host.task_pairs = self._pairs

    def _reserve(self, seq: int) -> None:
        if self._reservations is not None:
            self._reservations.reserve(seq)
            return
        for host in self._hosts.values():
            host.outbox.reserve(seq)

    @property
    def telemetry(self) -> Telemetry:
        return self._telemetry

    @property
    def gauges(self) -> Gauges:
        return self._gauges

    def cap_coders(self, limit: int) -> None:
        """Run at most ``limit`` coders at once across the workspaces served, or any number if
        it's 0."""
        self._coders.cap(limit)

    def cap_checks(self, limit: int) -> None:
        """Run at most ``limit`` check runs at once across the workspaces served, or any number
        if it's 0."""
        self._checks.cap(limit)

    def cap_background_tests(self, limit: int) -> None:
        """Run at most ``limit`` background tests at once across the workspaces served, or any
        number if it's 0."""
        self._background_tests.cap(limit)

    def turn_off_background_tests(self) -> None:
        """Start no background round in any workspace; rounds going finish."""
        self._background_tests.turn_off()

    @property
    def background_tests(self) -> BackgroundEnabled:
        return self._background_tests.enabled

    def _check_states(self) -> None:
        for host in self._hosts.values():
            host.check_state()

    @property
    def hosts(self) -> tuple[WorkspaceHost, ...]:
        return tuple(self._hosts.values())

    @property
    def read_only(self) -> bool:
        return any(host.read_only for host in self._hosts.values())

    @property
    def storage_halted(self) -> bool:
        return any(host.storage_halted for host in self._hosts.values())

    def connect(self) -> SessionConnection:
        handshake = HandshakeParts(
            self._catalog,
            self._latest_usage,
            lambda: self._seqs.last,
            self._protocol.current_version,
        )
        parts = ConnectionParts(handshake, self._place, self._answer, self._protocol.convert)
        return SessionConnection(parts)

    @property
    def _served(self) -> tuple[str, ...]:
        return tuple(self._hosts)

    def _everywhere(self) -> list[Connections]:
        return [self._lobby, *(host.connections for host in self._hosts.values())]

    async def _catalog(self, changed: WorkspaceEntry | None = None) -> Catalog:
        hosts = tuple(self._hosts.values())
        entries = [self._add_background_sets(await self._entry(host, changed)) for host in hosts]
        roles = _across(hosts, lambda host: host.listed_roles)
        triggers = _across(hosts, lambda host: host.triggers)
        lanes = _across(hosts, lambda host: host.lanes)
        conversational = _across(hosts, lambda host: host.conversational)
        batches = await self._list_batches()
        listed = catalog(entries, roles, triggers, lanes, conversational)
        background = self._background_tests.find_settings()
        return listed.model_copy(update={"batches": batches, "background": background})

    async def _build_shown_catalog(self, changed: WorkspaceEntry | None = None) -> Catalog:
        return self._keep_shown(await self._catalog(changed))

    async def _show_background(self) -> Catalog:
        if self._shown is None:
            return await self._build_shown_catalog()
        batches = await self._list_batches()
        listed = show_background(self._shown, self._find_background_view())
        return self._keep_shown(listed.model_copy(update={"batches": batches}))

    def _keep_shown(self, listed: Catalog) -> Catalog:
        self._shown = listed
        self._background_shown = find_shown_background(listed)
        return listed

    def _add_background_sets(self, entry: WorkspaceEntry) -> WorkspaceEntry:
        background_sets = self._background_tests.find_set_entries(entry.id)
        return entry.model_copy(update={"background_sets": background_sets})

    def _find_background_view(self) -> BackgroundView:
        entries = {
            workspace_id: self._background_tests.find_set_entries(workspace_id)
            for workspace_id in self._hosts
        }
        return BackgroundView(self._background_tests.find_settings(), entries)

    async def _tell_background(self) -> None:
        if not has_background_changed(self._background_shown, self._find_background_view()):
            return
        await self._events.put(await self._show_background())

    async def _list_batches(self) -> tuple[BatchSummary, ...]:
        if self._batches is None:
            return ()
        batches = await outcome(self._batches.list_batches())
        if isinstance(batches, StoreFailed):
            log_unexpected("Couldn't list the batches for the catalog", batches)
            self._batch_base = "owed"
            return ()
        return batches

    async def _tell_batches(self, changed: Event) -> None:
        self._events.announce(changed)
        if self._batch_base == "listed":
            return
        self._batch_base = "listed"
        self._events.announce(await self._build_shown_catalog())

    @staticmethod
    async def _entry(host: WorkspaceHost, changed: WorkspaceEntry | None) -> WorkspaceEntry:
        if changed is not None and changed.id == host.workspace_id:
            return changed
        return await host.entry()

    async def _publish_catalog(self, changed: WorkspaceEntry) -> None:
        await self._events.put(await self._build_shown_catalog(changed))

    async def _answer(
        self, envelope: CommandEnvelope, connection: SessionConnection, publish: Publish
    ) -> None:
        """Handle the command in ``envelope`` and ``publish`` its one outcome; only cancellation
        escapes, with no outcome."""
        scope = self._scope(envelope, connection)
        status = self._find_task_status(envelope.payload, scope)
        with command_span(self._telemetry, envelope, scope, status) as span:
            outcome = await self._outcome(envelope, connection, scope, span)
            if outcome is not None:
                await publish(outcome)

    @staticmethod
    def _scope(envelope: CommandEnvelope, connection: SessionConnection) -> CommandScope:
        command = envelope.payload
        client = command.client if isinstance(command, Hello) else connection.handshake.client
        if isinstance(command, Attach):
            return CommandScope(client=client, workspace=command.workspace, session=command.session)
        return CommandScope(
            client=client,
            workspace=envelope.workspace or connection.workspace,
            session=envelope.session or connection.viewed_id,
        )

    def _find_task_status(self, command: Command, scope: CommandScope) -> TaskStatus | None:
        task_id = find_named_task(command)
        host = None if scope.workspace is None else self._hosts.get(scope.workspace)
        if task_id is None or host is None:
            return None
        return host.find_task_status(task_id, scope.session)

    async def _outcome(
        self,
        envelope: CommandEnvelope,
        connection: SessionConnection,
        scope: CommandScope,
        span: Span,
    ) -> CommandAccepted | CommandRefused | None:
        command_id = envelope.command_id
        command = envelope.payload
        try:
            taken = await self._take(envelope, connection)
        except Exception as exc:
            code, message = command_failure(command, exc)
            refused = RefusedOutcome(code, message, exc)
            record_outcome(span, refused)
            record_command(self._telemetry, envelope, scope, refused, span)
            return CommandRefused(command_id=command_id, code=code, message=message)
        record_outcome(span, ACCEPTED)
        record_command(self._telemetry, envelope, scope, ACCEPTED, span)
        if isinstance(command, Hello):
            return None
        if isinstance(taken, BatchUpdate):
            return CommandAccepted(command_id=command_id, batch_update=taken)
        return CommandAccepted(command_id=command_id, disposition=taken)

    async def _take(self, envelope: CommandEnvelope, connection: SessionConnection) -> _Taken:
        command = envelope.payload
        if isinstance(command, Hello):
            self._heard(command, connection)
            await connection.handshake.hello(command, envelope.command_id)
            return HANDLED
        connection.handshake.admit()
        return await self._route(envelope, connection)

    def _heard(self, hello: Hello, connection: SessionConnection) -> None:
        if not connection.handshake.welcomed:
            heard(connection.trace, hello, self._seqs.last)

    async def _route(self, envelope: CommandEnvelope, connection: SessionConnection) -> _Taken:
        command = envelope.payload
        assert not isinstance(command, Hello)
        if isinstance(command, StartBatch | StopBatch | ResumeBatch | DeleteBatch):
            return await self._batch_command(command)
        if isinstance(command, _OwnCommand):
            await self._handle_own(command, envelope.command_id, connection)
            return HANDLED
        host = self._addressed(envelope.workspace, envelope.session, connection)
        return await host.handle(command, envelope.command_id, connection)

    async def _handle_own(
        self, command: _OwnCommand, command_id: str, connection: SessionConnection
    ) -> None:
        if isinstance(command, AddWorkspace | RemoveWorkspace):
            await self._change(command, connection)
        elif isinstance(command, Attach):
            await self._attach(command, command_id, connection)
        elif isinstance(command, Watch):
            await self._stream.watch(connection, command.streams)
        elif isinstance(command, ListDirectory):
            await self._list(command, connection)
        elif isinstance(command, EditContract):
            await self._edit_contract(command)
        else:
            await self._handle_habitat(command, connection)

    async def _edit_contract(self, command: EditContract) -> None:
        if self._pairs is None:
            raise Refused(
                find_contract_edit_refusal_code(UNKNOWN_PAIR),
                word_contract_edit_refusal(UNKNOWN_PAIR),
            )
        await self._pairs.edit_contract(command)

    async def _handle_habitat(
        self, command: BuildHabitat | ConfirmHabitat | ReadMemoryUse, connection: SessionConnection
    ) -> None:
        host = self._hosts[served_workspace(command.workspace_id, self._served)]
        if isinstance(command, BuildHabitat):
            host.build_habitat()
        elif isinstance(command, ConfirmHabitat):
            await host.confirm_habitat(command)
        else:
            await connection.publish_here(await host.read_memory_use())

    async def _change(
        self, command: AddWorkspace | RemoveWorkspace, connection: SessionConnection
    ) -> None:
        if self._served_set is None:
            raise Refused(INVALID, LOCAL_ONLY)
        await self._served_set.change(command, connection)

    async def _batch_command(
        self, command: StartBatch | StopBatch | ResumeBatch | DeleteBatch
    ) -> _Taken:
        if self._batches is None or self._runner is None:
            raise Refused(INVALID, LOCAL_BATCHES)
        if not isinstance(command, StartBatch):
            await _change_batch(self._runner, command)
            return HANDLED
        update = await self._batches.start(command.spec, self._runner.list_starting)
        self._runner.wake()
        return HANDLED if update is None else update

    async def _list(self, command: ListDirectory, connection: SessionConnection) -> None:
        if self._browsing is None:
            raise Refused(INVALID, LOCAL_BROWSING)
        served = {host.path: host.workspace_id for host in self._hosts.values() if host.path}
        latest = None if command.path is not None else await self._latest_added()
        listing = await self._browsing.listing(command.path, served, latest)
        await connection.publish_here(listing)

    async def _latest_added(self) -> str | None:
        if self._workspaces is None:
            return None
        try:
            return await self._workspaces.latest_added()
        except WorkspaceUnavailable as exc:
            raise Refused(exc.code, f"Can't find where to start listing: {exc}") from None

    async def start(self) -> None:
        """Raises what opening a session raises, such as :class:`RuntimeError` when a store
        fails."""
        prune = self._habitat.prune_containers
        leftovers = None if prune is None else functools.partial(prune, label_run(self._orbit_id))
        await _record_start_up(SpanName.HABITAT_PRUNE, leftovers, self._telemetry)
        conversations = self._find_run_conversations_removal()
        await _record_start_up(SpanName.HABITAT_RUN_CONVERSATIONS, conversations, self._telemetry)
        registries = self._habitat.configure_registries
        await _record_start_up(SpanName.HABITAT_REGISTRIES, registries, self._telemetry)
        for host in self.hosts:
            await self._begin(host)
        if self._pairs is not None:
            await self._pairs.reopen(self._hosts)
        if self._runner is not None:
            self._runner.start()
        self._background_tests.start()

    def _find_run_conversations_removal(self) -> Callable[[], Awaitable[None]] | None:
        identities = {id(each): each for host in self.hosts if (each := host.identities)}
        if self._habitat.prune_containers is None or not identities:
            return None
        return functools.partial(
            _remove_run_conversations, tuple(identities.values()), self._orbit_id
        )

    async def _begin(self, host: WorkspaceHost) -> None:
        await self._open_latest(host)
        self._hosts[host.workspace_id] = host
        self._start_background(host)
        self._background_tests.kick_for(host.workspace_id)

    async def _open_latest(self, host: WorkspaceHost) -> None:
        host.catalog_changed = ignore_awaited
        try:
            await host.open_latest()
        finally:
            host.catalog_changed = self._publish_catalog

    async def _changed(self, connection: SessionConnection | None) -> None:
        if self._runner is not None:
            self._runner.check()
        catalog = await self._build_shown_catalog()
        if connection is None:
            self._events.announce(catalog)
            return
        await self._events.put(catalog)
        if not connection.listening:
            await connection.publish_here(catalog)

    def _detach(self, connection: SessionConnection) -> None:
        connection.move(self._place)
        connection.workspace = None
        connection.handshake.leave()
        detached(connection.trace)

    def _addressed(
        self, workspace: str | None, session: str | None, connection: SessionConnection
    ) -> WorkspaceHost:
        attached = addressed_workspace(workspace, connection.workspace, self._served)
        host = self._hosts[attached]
        host.check_addressed(connection, session)
        return host

    async def _attach(self, attach: Attach, command_id: str, connection: SessionConnection) -> None:
        workspace = served_workspace(attach.workspace, self._served)
        left = connection.workspace
        if left is not None and left != workspace:
            self._detach(connection)
            self._hosts[left].check_state()
        if connection.workspace is None:
            await self._join(self._hosts[workspace], attach.session, connection)
        else:
            host = self._addressed(workspace, None, connection)
            await host.handle(attach, command_id, connection)
        attached(connection.trace, workspace, attach.session)

    async def _join(self, host: WorkspaceHost, session: str, connection: SessionConnection) -> None:
        connection.move(host.place)
        connection.workspace = host.workspace_id
        greeting = replace(
            host.greeting,
            start=lambda: self._start_background(host),
            closing=lambda: self._closing or host.closing,
        )
        try:
            await connection.handshake.join(
                greeting, session, lambda viewed: host.attach(connection, viewed)
            )
        except BaseException:
            if not connection.greeted:
                connection.workspace = None
                connection.move(self._place)
            raise

    def _deliver(self, host: WorkspaceHost, envelope: EventEnvelope) -> None:
        self._nudge_usage(envelope.payload)
        host.connections.deliver(envelope)
        self._stream.observe(host.workspace_id, envelope)
        if self._runner is not None:
            self._runner.observe(host.workspace_id, envelope)
        self._background_tests.hear(host.workspace_id, envelope.payload)
        host.check_state()

    def _start_background(self, host: WorkspaceHost) -> None:
        host.start_background()
        if self._started:
            return
        self._started = True
        if self._usage is not None:
            self._usage.start()

    def _nudge_usage(self, event: Event) -> None:
        if self._usage is not None and isinstance(event, TurnFinished) and event.agent_id:
            self._usage.nudge()

    def _latest_usage(self) -> UsageChanged | None:
        return self._usage.latest if self._usage else None

    async def close(self) -> None:
        """Stop and close everything, in order, each even if stopping one before it fails or the
        close is cancelled."""
        self._closing = True
        await close_all(
            [
                self._close_runner,
                self._background_tests.close,
                self._clones.close,
                self._close_served,
            ]
        )

    async def _close_runner(self) -> None:
        if self._runner is not None:
            await self._runner.close()

    async def _close_served(self) -> None:
        async with self._changing:
            await close_all(self._stops())

    def _stops(self) -> list[Callable[[], Awaitable[None]]]:
        stops: list[Callable[[], Awaitable[None]]] = (
            [] if self._usage is None else [self._usage.close]
        )
        stops.append(self._stream.close)
        if self._pairs is not None:
            stops.append(self._pairs.close)
        stops += [host.close for host in self._hosts.values()]
        stops.append(self._end_lobby)
        if self._reservations is not None:
            stops.append(self._reservations.close)
        return stops

    async def _end_lobby(self) -> None:
        self._lobby.end()
