import asyncio
from datetime import UTC, datetime, timedelta

from orbit.agent.application.connection import SessionConnection
from orbit.agent.application.control_plane import ControlPlane, PlaneParts
from orbit.agent.application.ports import ReadFailed
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.purging import Purged
from orbit.agent.domain.usage_totals import SessionKey, UsageRow, UsageTotalsData, usage_totals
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
    Usage,
    UsageTotal,
    UsageTotals,
    Watch,
    WorkspaceUsage,
)
from tests.agent_fakes import ROOMY_HABITAT, FakeLedger, board_of, claims_done, settled
from tests.connection_helpers import joined, say, taken
from tests.plane_fakes import FakeSource, agent_workspace, idle, payloads, welcomed

NOW = datetime(2026, 10, 22, 15, 0, tzinfo=UTC)

MIDNIGHT = datetime(2026, 10, 22, tzinfo=UTC)

TURN = Usage(input_tokens=10, output_tokens=20, cost_usd=0.5, turns=1, duration_ms=900)
COUNTED = Usage(input_tokens=10, output_tokens=20, cost_usd=0.5)

NO_TOTALS = UsageTotals(workspaces=(), total=UsageTotal(today=Usage(), lifetime=Usage()))
WATCH = Watch(streams=(CONTROL_PLANE_STREAM,))


class TotalingLedger(FakeLedger):
    """A ledger in memory adding up its rows as they were when asked, every one today's, and
    the ``spent`` of sessions saved before their rows, noting each day's start it's asked the
    totals from in ``asked``; while ``gate`` is set, adding up waits for it, and while
    ``unreadable`` is, it fails with it."""

    def __init__(self) -> None:
        super().__init__()
        self.asked: list[datetime] = []
        self.gate: asyncio.Event | None = None
        self.reading = asyncio.Event()
        self.unreadable: str | None = None
        self.spent: dict[SessionKey, Usage] = {}

    async def read_usage_totals(self, today_start: datetime) -> UsageTotalsData:
        self.asked.append(today_start)
        rows = list(self.rows)
        if self.gate is not None:
            self.reading.set()
            await self.gate.wait()
        if self.unreadable is not None:
            raise ReadFailed(self.unreadable)
        today: dict[str, Usage] = {}
        for row in rows:
            today[row.workspace_id] = today.get(row.workspace_id, Usage()) + row.usage
        recorded = {(row.workspace_id, row.session_id): row.usage for row in rows}
        return usage_totals(today, recorded, self.spent)


class Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


def workspace(name: str, ledger: FakeLedger | None = None, *usages: Usage) -> WorkspaceHost:
    claims = (claims_done for _ in range(3))
    host, launcher = agent_workspace(name, *claims, ledger=ledger, root=".")
    launcher.usages = [(usage,) for usage in usages]
    return host


def plane_of(*hosts: WorkspaceHost, ledger: FakeLedger | None = None) -> ControlPlane:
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
    ledger.spent = {("a", "old"): Usage(cost_usd=2.0)}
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
        parts=PlaneParts(ledger=ledger, habitat=ROOMY_HABITAT),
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
