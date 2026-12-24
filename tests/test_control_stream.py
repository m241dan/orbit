import asyncio
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from orbit.agent.application.connection import SessionConnection
from orbit.agent.application.control_plane import ControlPlane, PlaneParts
from orbit.agent.application.ports import LaunchPlan, ReadFailed, StoreFailed, UsageLedger
from orbit.agent.application.usage_accounting import AccountParts, UsageAccounting
from orbit.agent.application.usage_recorder import UsageRecorder
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.purging import Purged
from orbit.agent.domain.role_spend import RoleSpend
from orbit.agent.domain.sessions import SessionRecord
from orbit.agent.domain.usage_totals import (
    NO_ROLE,
    SpendFill,
    UsageRow,
    UsageTotalsData,
    totals_event,
    usage_totals,
)
from orbit.agent.external.sqlite_store import SqliteStore
from orbit.agent.external.workspace_registry import WorkspaceRegistry
from orbit.protocol import (
    CONTROL_PLANE_STREAM,
    INTERNAL,
    UNKNOWN,
    AddTask,
    AgentExited,
    AgentRef,
    AgentsChanged,
    AgentStarted,
    CommandAccepted,
    CommandRefused,
    ErrorOccurred,
    Event,
    EventEnvelope,
    RemoveWorkspace,
    RunTasks,
    TaskSpec,
    TurnFinished,
    Usage,
    UsageTotal,
    UsageTotals,
    Watch,
    WorkspaceUsage,
)
from tests.agent_fakes import (
    ROOMY_HABITAT,
    FakeHalt,
    FakeLedger,
    board_of,
    claims_done,
    settled,
)
from tests.connection_helpers import joined, say, taken
from tests.plane_fakes import FakeSource, agent_workspace, idle, payloads, welcomed
from tests.store_views import Opener, OwnView, record

NOW = datetime(2026, 10, 22, 15, 0, tzinfo=UTC)

MIDNIGHT = datetime(2026, 10, 22, tzinfo=UTC)

EPOCH = datetime(1970, 1, 1, tzinfo=UTC)

HOUR = timedelta(hours=1)

TURN = Usage(input_tokens=10, output_tokens=20, cost_usd=0.5, turns=1, duration_ms=900)
COUNTED = Usage(input_tokens=10, output_tokens=20, cost_usd=0.5)

NO_TOTALS = UsageTotals(workspaces=(), total=UsageTotal(today=Usage(), lifetime=Usage()))
WATCH = Watch(streams=(CONTROL_PLANE_STREAM,))


class TotalingLedger(FakeLedger):
    """A ledger in memory adding up its rows as they were when asked, noting each day's start
    it's asked the totals from in ``asked``; while ``gate`` is set, adding up waits for it, and
    while ``unreadable`` is, it fails with it."""

    def __init__(self) -> None:
        super().__init__()
        self.asked: list[datetime] = []
        self.gate: asyncio.Event | None = None
        self.reading = asyncio.Event()
        self.unreadable: str | None = None

    async def read_usage_totals(self, today_start: datetime) -> UsageTotalsData:
        self.asked.append(today_start)
        rows = list(self.rows)
        if self.gate is not None:
            self.reading.set()
            await self.gate.wait()
        if self.unreadable is not None:
            raise ReadFailed(self.unreadable)
        today = add_up_rows(row for row in rows if row.at >= today_start)
        return usage_totals(today, add_up_rows(rows))


def add_up_rows(rows: Iterable[UsageRow]) -> dict[str, Usage]:
    totals: dict[str, Usage] = {}
    for row in rows:
        totals[row.workspace_id] = totals.get(row.workspace_id, Usage()) + row.usage
    return totals


class Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


def workspace(name: str, ledger: UsageLedger | None = None, *usages: Usage) -> WorkspaceHost:
    claims = (claims_done for _ in range(3))
    host, launcher = agent_workspace(name, *claims, ledger=ledger, root=".")
    launcher.usages = [(usage,) for usage in usages]
    return host


def plane_of(*hosts: WorkspaceHost, ledger: UsageLedger | None = None) -> ControlPlane:
    return ControlPlane(
        hosts, parts=PlaneParts(ledger=ledger, clock=lambda: NOW, habitat=ROOMY_HABITAT)
    )


async def run_task(connection: SessionConnection) -> None:
    await say(connection, "add", AddTask(task=TaskSpec(prompt="Add a flag.")))
    await say(connection, "run", RunTasks())
    await asyncio.wait_for(idle(connection), 5)
    await settled()


def told[T](connection: SessionConnection, kind: type[T]) -> list[T]:
    return [event for event in payloads(taken(connection)) if isinstance(event, kind)]


def stream_envelopes(envelopes: list[EventEnvelope]) -> list[EventEnvelope]:
    return [e for e in envelopes if isinstance(e.payload, AgentsChanged | UsageTotals)]


async def test_watching_tells_the_agents_running_and_the_totals_at_once() -> None:
    plane = plane_of(workspace("a"))
    connection = await welcomed(plane)

    await say(connection, "watch", WATCH)

    assert payloads(taken(connection)) == [
        AgentsChanged(agents=()),
        NO_TOTALS,
        CommandAccepted(command_id="watch"),
    ]
    await plane.close()


async def test_the_streams_events_belong_to_no_workspace_and_no_session() -> None:
    a = workspace("a")
    plane = plane_of(a)
    connection = await joined(plane, host=a)
    taken(connection)

    await say(connection, "watch", WATCH)

    envelopes = stream_envelopes(taken(connection))
    assert [(e.workspace, e.session) for e in envelopes] == [(None, None), (None, None)]
    await plane.close()


async def test_a_coder_starting_in_another_workspace_is_told_to_watchers_alone() -> None:
    a, b = workspace("a"), workspace("b")
    plane = plane_of(a, b)
    watcher, other, in_b = (
        await welcomed(plane),
        await joined(plane, host=a),
        await joined(plane, host=b),
    )
    await say(watcher, "watch", WATCH)
    taken(watcher)
    taken(other)

    await run_task(in_b)

    started, exited = told(watcher, AgentsChanged)
    (coder,) = started.agents
    assert (coder.workspace, coder.session, coder.role) == ("b", "b-1", "coder")
    assert coder.task_id == board_of(b).tasks[0].id
    assert exited == AgentsChanged(agents=())
    assert told(other, AgentsChanged) == []
    await plane.close()


async def test_an_attached_watcher_is_told_the_agents_of_another_workspace() -> None:
    a, b = workspace("a"), workspace("b")
    plane = plane_of(a, b)
    watcher, in_b = await joined(plane, host=a), await joined(plane, host=b)
    await say(watcher, "watch", WATCH)
    taken(watcher)

    await run_task(in_b)

    assert [len(event.agents) for event in told(watcher, AgentsChanged)] == [1, 0]
    await plane.close()


async def test_watchers_are_told_the_agents_already_running_as_they_start_watching() -> None:
    a = workspace("a")
    plane = plane_of(a)
    in_a = await joined(plane, host=a)
    await a.outbox.put(AgentStarted(agent_id="agent-7", role="planner", task_id="plan"))
    watcher = await welcomed(plane)

    await say(watcher, "watch", WATCH)

    planner = AgentRef(
        workspace="a", session="a-1", agent_id="agent-7", role="planner", task_id="plan"
    )
    assert told(watcher, AgentsChanged) == [AgentsChanged(agents=(planner,))]
    taken(in_a)
    await plane.close()


async def test_an_exit_of_an_agent_never_started_tells_nothing() -> None:
    a = workspace("a")
    plane = plane_of(a)
    watcher = await welcomed(plane)
    await say(watcher, "watch", WATCH)
    taken(watcher)

    await a.outbox.put(AgentExited(agent_id="agent-9", reason="finished"))

    assert told(watcher, AgentsChanged) == []
    await plane.close()


async def test_a_finished_turn_tells_watchers_the_totals_with_it_counted() -> None:
    ledger = TotalingLedger()
    a, b = workspace("a", ledger, TURN), workspace("b", ledger)
    plane = plane_of(a, b, ledger=ledger)
    watcher, other, in_a = (
        await welcomed(plane),
        await joined(plane, host=b),
        await joined(plane, host=a),
    )
    await say(watcher, "watch", WATCH)
    taken(watcher)
    taken(other)

    await run_task(in_a)

    spent = UsageTotal(today=COUNTED, lifetime=COUNTED)
    assert told(watcher, UsageTotals) == [
        UsageTotals(
            workspaces=(WorkspaceUsage(workspace="a", today=COUNTED, lifetime=COUNTED),),
            total=spent,
        )
    ]
    assert told(other, UsageTotals) == []
    assert ledger.asked == [MIDNIGHT]
    await plane.close()


async def test_totals_are_not_read_while_no_one_watches() -> None:
    ledger = TotalingLedger()
    a = workspace("a", ledger, TURN)
    plane = plane_of(a, ledger=ledger)

    await run_task(await joined(plane, host=a))

    assert len(ledger.rows) == 1
    assert ledger.asked == []
    await plane.close()


async def test_totals_that_cant_be_read_are_told_as_an_internal_error() -> None:
    ledger = TotalingLedger()
    ledger.unreadable = "Couldn't add up the usage in orbit.db: disk I/O error"
    plane = plane_of(workspace("a"), ledger=ledger)
    watcher = await welcomed(plane)

    await say(watcher, "watch", WATCH)

    assert payloads(taken(watcher))[1:] == [
        ErrorOccurred(code=INTERNAL, message=ledger.unreadable),
        CommandAccepted(command_id="watch"),
    ]
    await plane.close()


async def test_a_turn_recorded_while_the_totals_are_read_has_them_read_again() -> None:
    ledger = TotalingLedger()
    a = workspace("a", ledger)
    plane = plane_of(a, ledger=ledger)
    watcher = await welcomed(plane)
    ledger.gate = asyncio.Event()
    watching = asyncio.create_task(say(watcher, "watch", WATCH))
    await ledger.reading.wait()

    a.usage_recorded(row("a"))
    ledger.gate.set()
    await watching
    await settled()

    assert len(told(watcher, UsageTotals)) == 2
    assert len(ledger.asked) == 2
    await plane.close()


async def test_watching_again_tells_nothing_more() -> None:
    plane = plane_of(workspace("a"))
    watcher = await welcomed(plane)
    await say(watcher, "watch", WATCH)
    taken(watcher)

    await say(watcher, "again", WATCH)

    assert payloads(taken(watcher)) == [CommandAccepted(command_id="again")]
    await plane.close()


async def test_watching_nothing_stops_the_stream() -> None:
    ledger = TotalingLedger()
    a = workspace("a", ledger, TURN)
    plane = plane_of(a, ledger=ledger)
    watcher, in_a = await welcomed(plane), await joined(plane, host=a)
    await say(watcher, "watch", WATCH)
    await say(watcher, "unwatch", Watch(streams=()))
    taken(watcher)

    await run_task(in_a)

    events: list[Event] = payloads(taken(watcher))
    assert [e for e in events if isinstance(e, AgentsChanged | UsageTotals)] == []
    assert len(ledger.asked) == 1
    await plane.close()


async def test_an_unknown_stream_is_refused_naming_the_streams_there_are() -> None:
    plane = plane_of(workspace("a"))
    watcher = await welcomed(plane)
    await say(watcher, "watch", WATCH)
    taken(watcher)

    await say(watcher, "nope", Watch(streams=(CONTROL_PLANE_STREAM, "nope")))

    assert payloads(taken(watcher)) == [
        CommandRefused(
            command_id="nope",
            code=UNKNOWN,
            message="No stream 'nope'; the stream is control_plane.",
        )
    ]
    assert watcher.streams == {CONTROL_PLANE_STREAM}
    await plane.close()


def totals_of(*workspaces: WorkspaceUsage) -> UsageTotals:
    today = sum((usage.today for usage in workspaces), Usage())
    lifetime = sum((usage.lifetime for usage in workspaces), Usage())
    return UsageTotals(workspaces=workspaces, total=UsageTotal(today=today, lifetime=lifetime))


async def watching_totals(
    ledger: TotalingLedger, clock: Clock | None = None
) -> tuple[ControlPlane, WorkspaceHost, SessionConnection]:
    a, b = workspace("a", ledger), workspace("b", ledger)
    plane = ControlPlane(
        [a, b], parts=PlaneParts(ledger=ledger, clock=clock or Clock(), habitat=ROOMY_HABITAT)
    )
    watcher = await welcomed(plane)
    await say(watcher, "watch", WATCH)
    return plane, a, watcher


async def test_a_recorded_row_adds_to_its_workspace_and_the_total_without_reading_again() -> None:
    ledger = TotalingLedger()
    ledger.rows = [row("a"), row("b")]
    plane, a, watcher = await watching_totals(ledger)
    taken(watcher)

    a.usage_recorded(row("a", Usage(output_tokens=5)))

    added = Usage(input_tokens=20, output_tokens=45, cost_usd=1.0)
    assert told(watcher, UsageTotals) == [
        totals_of(
            WorkspaceUsage(workspace="a", today=added, lifetime=added),
            WorkspaceUsage(workspace="b", today=COUNTED, lifetime=COUNTED),
        )
    ]
    assert ledger.asked == [MIDNIGHT]
    await plane.close()


async def test_the_first_watcher_is_told_old_sessions_spend_and_rows_add_to_it() -> None:
    ledger = TotalingLedger()
    ledger.rows = [UsageRow("a", "old", NO_ROLE, None, Usage(cost_usd=2.0), EPOCH)]
    plane, a, watcher = await watching_totals(ledger)
    first = told(watcher, UsageTotals)

    a.usage_recorded(row("a"))

    old = WorkspaceUsage(workspace="a", today=Usage(), lifetime=Usage(cost_usd=2.0))
    lifetime = Usage(input_tokens=10, output_tokens=20, cost_usd=2.5)
    assert first == [totals_of(old)]
    assert told(watcher, UsageTotals) == [
        totals_of(WorkspaceUsage(workspace="a", today=COUNTED, lifetime=lifetime))
    ]
    await plane.close()


async def test_a_row_recorded_after_midnight_rolls_today_over_before_adding() -> None:
    ledger = TotalingLedger()
    ledger.rows = [row("a"), row("b")]
    clock = Clock()
    plane, a, watcher = await watching_totals(ledger, clock)
    taken(watcher)
    clock.now = NOW + timedelta(days=1)

    a.usage_recorded(row("a", at=clock.now))

    doubled = Usage(input_tokens=20, output_tokens=40, cost_usd=1.0)
    assert told(watcher, UsageTotals) == [
        totals_of(
            WorkspaceUsage(workspace="a", today=COUNTED, lifetime=doubled),
            WorkspaceUsage(workspace="b", today=Usage(), lifetime=COUNTED),
        )
    ]
    assert ledger.asked == [MIDNIGHT]
    await plane.close()


async def test_a_watcher_arriving_the_next_day_is_told_today_empty_without_a_read() -> None:
    ledger = TotalingLedger()
    ledger.rows = [row("a")]
    clock = Clock()
    plane, _, _ = await watching_totals(ledger, clock)
    clock.now = NOW + timedelta(days=1)
    later = await welcomed(plane)

    await say(later, "watch", WATCH)

    assert told(later, UsageTotals) == [
        totals_of(WorkspaceUsage(workspace="a", today=Usage(), lifetime=COUNTED))
    ]
    assert ledger.asked == [MIDNIGHT]
    await plane.close()


async def test_a_row_recorded_after_a_failed_read_has_the_totals_read_again() -> None:
    ledger = TotalingLedger()
    ledger.unreadable = "Couldn't add up the usage in orbit.db: disk I/O error"
    plane, a, watcher = await watching_totals(ledger)
    taken(watcher)
    ledger.unreadable = None
    ledger.rows = [row("a")]

    a.usage_recorded(row("a"))
    await settled()

    assert told(watcher, UsageTotals) == [
        totals_of(WorkspaceUsage(workspace="a", today=COUNTED, lifetime=COUNTED))
    ]
    assert len(ledger.asked) == 2
    await plane.close()


async def test_a_watcher_whose_read_overlaps_a_row_is_told_the_running_totals() -> None:
    ledger = TotalingLedger()
    a = workspace("a")
    plane = plane_of(a, ledger=ledger)
    first, second = await welcomed(plane), await welcomed(plane)
    first_gate = ledger.gate = asyncio.Event()
    first_watching = asyncio.create_task(say(first, "watch", WATCH))
    await ledger.reading.wait()
    ledger.reading.clear()
    ledger.gate = asyncio.Event()
    second_watching = asyncio.create_task(say(second, "watch", WATCH))
    await ledger.reading.wait()
    first_gate.set()
    await first_watching

    a.usage_recorded(row("a"))
    ledger.rows = [row("a")]
    ledger.gate.set()
    await second_watching
    await settled()

    running = totals_of(WorkspaceUsage(workspace="a", today=COUNTED, lifetime=COUNTED))
    assert told(first, UsageTotals) == [NO_TOTALS, running, running]
    assert told(second, UsageTotals) == [running, running]
    await plane.close()


class LedgerSource(FakeSource):
    """Workspaces whose purging deletes their rows from the ``ledger``, even if it then
    fails."""

    def __init__(self, ledger: FakeLedger) -> None:
        super().__init__()
        self.ledger = ledger

    async def purge(self, workspace_id: str) -> Purged:
        self.ledger.rows = [row for row in self.ledger.rows if row.workspace_id != workspace_id]
        return await super().purge(workspace_id)


def row(workspace_id: str, extra: Usage | None = None, at: datetime = NOW) -> UsageRow:
    usage = COUNTED + extra if extra is not None else COUNTED
    return UsageRow(workspace_id, f"{workspace_id}-1", "coder", None, usage, at)


async def removing(
    remove: RemoveWorkspace, *, watching: bool = True
) -> tuple[list[UsageTotals], TotalingLedger, FakeSource]:
    ledger = TotalingLedger()
    ledger.rows = [row("a"), row("b")]
    source = LedgerSource(ledger)
    plane = ControlPlane(
        [workspace("a"), workspace("b")],
        workspaces=source,
        parts=PlaneParts(ledger=ledger, clock=lambda: NOW, habitat=ROOMY_HABITAT),
    )
    watcher, remover = await welcomed(plane), await welcomed(plane)
    if watching:
        await say(watcher, "watch", WATCH)
    taken(watcher)
    ledger.asked.clear()
    await say(remover, "remove", remove)
    await settled()
    totals = told(watcher, UsageTotals)
    await plane.close()
    return totals, ledger, source


async def test_purging_a_workspace_tells_watchers_the_totals_without_it() -> None:
    totals, ledger, _ = await removing(RemoveWorkspace(workspace="a", purge=True))

    spent = UsageTotal(today=COUNTED, lifetime=COUNTED)
    assert totals == [
        UsageTotals(
            workspaces=(WorkspaceUsage(workspace="b", today=COUNTED, lifetime=COUNTED),),
            total=spent,
        )
    ]
    assert len(ledger.asked) == 1


async def test_a_purge_that_fails_still_tells_watchers_the_totals_read_afresh() -> None:
    ledger = TotalingLedger()
    ledger.rows = [row("a")]
    source = LedgerSource(ledger)
    source.purge_fails = "The store failed."
    plane = ControlPlane(
        [workspace("a")], workspaces=source, parts=PlaneParts(ledger=ledger, habitat=ROOMY_HABITAT)
    )
    watcher, remover = await welcomed(plane), await welcomed(plane)
    await say(watcher, "watch", WATCH)
    taken(watcher)

    await say(remover, "purge", RemoveWorkspace(workspace="a", purge=True))
    await settled()

    assert told(watcher, UsageTotals) == [NO_TOTALS]
    await plane.close()


async def test_removing_without_purge_tells_no_totals() -> None:
    totals, ledger, source = await removing(RemoveWorkspace(workspace="a"))

    assert source.closed == ["a"]
    assert totals == [] and ledger.asked == []


async def test_purging_with_no_one_watching_reads_no_totals() -> None:
    _, ledger, source = await removing(RemoveWorkspace(workspace="a", purge=True), watching=False)

    assert source.purged == ["a"] and ledger.asked == []


async def test_a_watcher_arriving_after_a_purge_no_one_watched_is_told_totals_read_afresh() -> None:
    ledger = TotalingLedger()
    ledger.rows = [row("a"), row("b")]
    plane = ControlPlane(
        [workspace("a"), workspace("b")],
        workspaces=LedgerSource(ledger),
        parts=PlaneParts(ledger=ledger, clock=lambda: NOW, habitat=ROOMY_HABITAT),
    )
    first, remover, later = await welcomed(plane), await welcomed(plane), await welcomed(plane)
    await say(first, "watch", WATCH)
    await say(first, "unwatch", Watch(streams=()))
    await say(remover, "purge", RemoveWorkspace(workspace="a", purge=True))
    await settled()

    await say(later, "watch", WATCH)

    assert told(later, UsageTotals) == [
        totals_of(WorkspaceUsage(workspace="b", today=COUNTED, lifetime=COUNTED))
    ]
    assert len(ledger.asked) == 2
    await plane.close()


async def test_a_row_recorded_while_no_one_watches_counts_for_the_next_watcher() -> None:
    ledger = TotalingLedger()
    plane, a, watcher = await watching_totals(ledger)
    await say(watcher, "unwatch", Watch(streams=()))
    a.usage_recorded(row("a"))
    later = await welcomed(plane)

    await say(later, "watch", WATCH)

    assert told(later, UsageTotals) == [
        totals_of(WorkspaceUsage(workspace="a", today=COUNTED, lifetime=COUNTED))
    ]
    assert ledger.asked == [MIDNIGHT]
    await plane.close()


async def told_totals_and_fresh_read(
    store: SqliteStore, watcher: SessionConnection
) -> tuple[UsageTotals, UsageTotals]:
    running = told(watcher, UsageTotals)[-1]
    return running, totals_event(await store.read_usage_totals(MIDNIGHT))


async def test_a_turn_spent_before_its_row_is_written_counts_once_in_lifetime(
    open_store: Opener, workspace: Path
) -> None:
    view = await open_store(workspace)
    await view.save(record("abc").model_copy(update={"spent": TURN}))
    a = workspace_of(view)
    plane = plane_of(a, ledger=view.store)
    watcher = await welcomed(plane)
    await say(watcher, "watch", WATCH)
    pending = UsageRow(view.workspace_id, "abc", "coder", None, COUNTED, NOW)

    await view.ledger.record(pending)
    a.usage_recorded(pending)

    once = totals_of(WorkspaceUsage(workspace=view.workspace_id, today=COUNTED, lifetime=COUNTED))
    assert told(watcher, UsageTotals) == [NO_TOTALS, once]
    assert totals_event(await view.store.read_usage_totals(MIDNIGHT)) == once
    await plane.close()


def workspace_of(view: OwnView) -> WorkspaceHost:
    return workspace(view.workspace_id, view.store)


@dataclass
class Unlaunched:
    spent: Usage = field(default_factory=Usage)
    spend: RoleSpend = field(default_factory=RoleSpend)

    def launched(self, agent_id: str | None) -> LaunchPlan | None:
        return None


async def unpublished(event: Event) -> None: ...


def charging(view: OwnView, host: WorkspaceHost) -> tuple[UsageAccounting, UsageRecorder]:
    recorder = UsageRecorder(view.store, FakeHalt(), unpublished, lambda: NOW)
    recorder.recorded = host.usage_recorded
    books = Unlaunched()
    parts = AccountParts(
        books,
        books,
        lambda role: None,
        recorder,
        view.workspace_id,
        lambda: "abc",
        unpublished,
        lambda: None,
    )
    return UsageAccounting(parts), recorder


async def test_a_turn_charged_with_no_launch_counts_alike_running_and_read_afresh(
    open_store: Opener, workspace: Path
) -> None:
    view = await open_store(workspace)
    a = workspace_of(view)
    plane = plane_of(a, ledger=view.store)
    watcher = await welcomed(plane)
    await say(watcher, "watch", WATCH)
    accounting, recorder = charging(view, a)

    await accounting.publish(
        TurnFinished(turn_id="t", agent_id=None, reason="completed", usage=TURN)
    )
    assert await recorder.retry() is None

    counted = totals_of(
        WorkspaceUsage(workspace=view.workspace_id, today=COUNTED, lifetime=COUNTED)
    )
    assert await told_totals_and_fresh_read(view.store, watcher) == (counted, counted)
    await recorder.close()
    await plane.close()


async def test_a_read_after_many_rows_agrees_with_the_running_totals(
    open_store: Opener, tmp_path: Path
) -> None:
    project, other = tmp_path / "project", tmp_path / "other"
    project.mkdir()
    other.mkdir()
    view = await open_store(project)
    other_id = (await WorkspaceRegistry(view.store).find_or_register(str(other))).workspace_id
    a, b = workspace_of(view), workspace(other_id, view.store)
    plane = plane_of(a, b, ledger=view.store)
    watcher = await welcomed(plane)
    await say(watcher, "watch", WATCH)

    for step in range(40):
        host, workspace_id = (a, view.workspace_id) if step % 3 else (b, other_id)
        usage = Usage(input_tokens=step, output_tokens=2 * step, cost_usd=0.25, credits=0.5)
        added = UsageRow(workspace_id, f"s{step % 4}", "coder", None, usage, NOW - step * HOUR)
        await view.ledger.record(added)
        host.usage_recorded(added)

    running, read = await told_totals_and_fresh_read(view.store, watcher)
    assert running == read
    assert running.total.lifetime == Usage(
        input_tokens=780, output_tokens=1560, cost_usd=10.0, credits=20.0
    )
    await plane.close()


class FailingLedger:
    """``ledger``, but for recording while ``failure`` is set, which fails with it."""

    def __init__(self, ledger: UsageLedger) -> None:
        self._ledger = ledger
        self.failure: str | None = None

    async def record(self, row: UsageRow) -> None:
        if self.failure is not None:
            raise StoreFailed(self.failure)
        await self._ledger.record(row)

    async def fill_spend(self, fill: SpendFill) -> UsageRow | None:
        return await self._ledger.fill_spend(fill)

    async def read_usage_totals(self, today_start: datetime) -> UsageTotalsData:
        return await self._ledger.read_usage_totals(today_start)


async def charge_and_save(view: OwnView, ledger: UsageLedger, halt: FakeHalt) -> None:
    recorder = UsageRecorder(ledger, halt, unpublished, lambda: NOW)
    recorder.record(view.workspace_id, "abc", None, TURN)
    await settled()
    await view.save(record("abc").model_copy(update={"spent": TURN}))
    await recorder.close()


async def reopen_and_fill(opener: Opener, workspace: Path) -> tuple[OwnView, list[UsageRow]]:
    view = await opener(workspace)
    recorder = UsageRecorder(view.store, FakeHalt(), unpublished, lambda: NOW)
    filled: list[UsageRow] = []
    recorder.recorded = filled.append
    saved = await view.load("abc")
    assert isinstance(saved, SessionRecord)
    recorder.fill(view.workspace_id, "abc", saved.spent)
    await recorder.close()
    return view, filled


def lifetime_of(view: OwnView, usage: Usage) -> UsageTotals:
    return totals_of(WorkspaceUsage(workspace=view.workspace_id, today=Usage(), lifetime=usage))


async def test_a_turn_left_pending_on_a_halted_close_counts_once_the_session_opens_again(
    open_store: Opener, workspace: Path
) -> None:
    view = await open_store(workspace)
    failing, halt = FailingLedger(view.store), FakeHalt()
    failing.failure = "disk full"
    await charge_and_save(view, failing, halt)
    assert halt.halted
    await view.close()

    reopened, filled = await reopen_and_fill(open_store, workspace)

    totals = totals_event(await reopened.store.read_usage_totals(MIDNIGHT))
    assert totals == lifetime_of(reopened, COUNTED)
    assert [row.usage for row in filled] == [COUNTED]


async def test_a_turn_pending_at_a_normal_close_counts_after_a_restart(
    open_store: Opener, workspace: Path
) -> None:
    view = await open_store(workspace)
    recorder = UsageRecorder(view.store, FakeHalt(), unpublished, lambda: NOW)
    recorder.record(view.workspace_id, "abc", None, TURN)
    await recorder.close()
    await view.close()

    reopened = await open_store(workspace)

    today = totals_of(WorkspaceUsage(workspace=view.workspace_id, today=COUNTED, lifetime=COUNTED))
    assert totals_event(await reopened.store.read_usage_totals(MIDNIGHT)) == today


async def test_a_filled_turn_counts_once_when_its_row_lands_too(
    open_store: Opener, workspace: Path
) -> None:
    view = await open_store(workspace)
    await view.save(record("abc").model_copy(update={"spent": TURN}))
    await view.ledger.record(UsageRow(view.workspace_id, "abc", "coder", None, COUNTED, NOW))
    await view.close()

    first, filled = await reopen_and_fill(open_store, workspace)
    await first.close()
    again, filled_again = await reopen_and_fill(open_store, workspace)

    today = totals_of(WorkspaceUsage(workspace=again.workspace_id, today=COUNTED, lifetime=COUNTED))
    assert totals_event(await again.store.read_usage_totals(MIDNIGHT)) == today
    assert filled == filled_again == []
