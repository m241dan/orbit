import asyncio
from collections.abc import AsyncIterator, Callable

import pytest

from orbit.agent.application.batches import Batches, BatchRunner, RunnerParts
from orbit.agent.domain.batches import DEPTH_CHANGED, word_outcome
from orbit.execution import ignore_awaited
from orbit.protocol import (
    AUTO_PHASE_CAP,
    AutoEnded,
    BusyChanged,
    Catalog,
    CommandAccepted,
    CommandEnvelope,
    Event,
    EventEnvelope,
    Hello,
    PlannerDepthChanged,
    SessionStateChanged,
    SessionSummary,
    WorkspaceEntry,
)
from orbit.protocol.batches import BatchSummary, RepoProgress, RepoState, name_batch_session
from orbit.tracing import NoTelemetry
from tests.batch_fakes import FakeBatchStore, progress, summary
from tests.loop_quiet import quiet_within
from tests.plane_fakes import FakeSource

CAPPED = word_outcome(AUTO_PHASE_CAP)
WORKSPACES = (
    WorkspaceEntry(
        id="one",
        label="one",
        sessions=(
            SessionSummary(id="sweep-one", name=name_batch_session("bug-sweep")),
            SessionSummary(id="nightly-one", name=name_batch_session("nightly")),
        ),
    ),
    WorkspaceEntry(
        id="two",
        label="two",
        sessions=(SessionSummary(id="sweep-two", name=name_batch_session("bug-sweep")),),
    ),
)


class ListedBatches(Batches):
    """:class:`Batches` counting in ``read`` how often they're read, and in ``listed`` how often
    other than to update one."""

    read = 0
    listed = 0
    _updating = 0

    async def list_batches(self) -> tuple[BatchSummary, ...]:
        self.read += 1
        self.listed += self._updating == 0
        return await super().list_batches()

    async def update(self, name: str, change: Callable[[BatchSummary], BatchSummary]) -> None:
        self._updating += 1
        try:
            await super().update(name, change)
        finally:
            self._updating -= 1


class CatalogFrontend:
    """A connection greeted with a catalog of :data:`WORKSPACES`, ignoring every other command."""

    def __init__(self) -> None:
        self._events: asyncio.Queue[EventEnvelope | None] = asyncio.Queue()
        self._seq = 0

    async def send(self, envelope: CommandEnvelope, /) -> None:
        if isinstance(envelope.payload, Hello):
            self._tell(CommandAccepted(command_id=envelope.command_id))
            self._tell(Catalog(workspaces=WORKSPACES, agents=(), triggers=(), lanes=()))

    async def events(self) -> AsyncIterator[EventEnvelope]:
        while (envelope := await self._events.get()) is not None:
            yield envelope

    async def close(self) -> None:
        self._events.put_nowait(None)

    def _tell(self, event: Event) -> None:
        self._seq += 1
        self._events.put_nowait(EventEnvelope(seq=self._seq, payload=event))


class CountedHosts:
    """Hosts with no session open, counting how often they're asked which are in ``listed``."""

    def __init__(self) -> None:
        self.listed = 0

    def list_open_sessions(self) -> dict[str, str]:
        self.listed += 1
        return {}

    def find_path(self, workspace_id: str) -> str | None:
        return None

    async def hold_auto(self, workspace_id: str, session: str) -> None:
        pass


def held(repo: str, workspace_id: str, state: RepoState, reason: str = "") -> RepoProgress:
    return progress(repo, state, reason).model_copy(update={"workspace_id": workspace_id})


def stopped_batches(state: RepoState, reason: str = "") -> FakeBatchStore:
    sweep = summary(
        "bug-sweep",
        held("/code/one", "one", state, reason),
        held("/code/two", "two", state, reason),
    )
    nightly = summary("nightly", held("/code/three", "one", state, reason))
    return FakeBatchStore(
        *(batch.model_copy(update={"state": "stopped"}) for batch in (sweep, nightly))
    )


def built(
    store: FakeBatchStore, hosts: CountedHosts | None = None
) -> tuple[BatchRunner, ListedBatches]:
    batches = ListedBatches(store, FakeSource(), None, ignore_awaited)
    runner = BatchRunner(
        batches,
        CatalogFrontend,
        FakeSource(),
        hosts or CountedHosts(),
        RunnerParts(telemetry=NoTelemetry()),
    )
    return runner, batches


async def started_idle(hosts: CountedHosts) -> tuple[BatchRunner, ListedBatches]:
    finished = summary("nightly", progress("/code/one", "done"))
    stopped = summary("bug-sweep", progress("/code/two"))
    store = FakeBatchStore(
        finished.model_copy(update={"state": "finished"}),
        stopped.model_copy(update={"state": "stopped"}),
    )
    runner, batches = built(store, hosts)
    runner.start()
    assert await quiet_within(5)
    batches.read = 0
    return runner, batches


async def read_per_turn(runner: BatchRunner, batches: ListedBatches) -> int:
    runner.start()
    assert await quiet_within(5)
    batches.listed = 0
    runner.wake()
    assert await quiet_within(5)
    turn = batches.listed
    batches.listed = 0
    return turn


async def heard(store: FakeBatchStore, event: Event) -> tuple[list[RepoProgress], int]:
    runner, batches = built(store)
    turn = await read_per_turn(runner, batches)

    runner.observe("one", EventEnvelope(seq=1, session="sweep-one", payload=event))
    assert await quiet_within(5)
    await runner.close()
    read = batches.listed - turn

    kept = await batches.list_batches()
    return [repo for batch in kept for repo in batch.repos], read


@pytest.mark.parametrize(
    ("event", "state", "reason", "moved", "reads"),
    [
        (
            BusyChanged(busy=True),
            "stuck",
            CAPPED,
            {"state": "running"},
            0,
        ),
        (
            PlannerDepthChanged(in_effect="behaviour"),
            "running",
            "",
            {"state": "stuck", "reason": DEPTH_CHANGED},
            1,
        ),
        (
            AutoEnded(outcome="done", phases=1, summary=""),
            "stuck",
            CAPPED,
            {"state": "queued", "reason": "", "stage": 1},
            1,
        ),
    ],
    ids=["work changing", "depth lost", "an ending"],
)
async def test_an_event_moves_only_the_repository_of_its_session_reading_no_other_batch(
    event: Event, state: RepoState, reason: str, moved: dict[str, object], reads: int
) -> None:
    store = stopped_batches(state, reason)
    before = [repo for batch in await store.list_batches() for repo in batch.repos]

    repos, read = await heard(store, event)

    assert repos == [before[0].model_copy(update=moved), *before[1:]]
    assert read == reads


async def test_an_ending_heard_before_recovery_moves_only_the_repository_of_its_session() -> None:
    runner, batches = built(stopped_batches("stuck", CAPPED))
    ended = AutoEnded(outcome="done", phases=1, summary="")

    runner.start()
    runner.observe("one", EventEnvelope(seq=1, session="nightly-one", payload=ended))
    assert await quiet_within(5)
    await runner.close()

    kept = await batches.list_batches()
    assert [(repo.state, repo.stage) for batch in kept for repo in batch.repos] == [
        ("stuck", 0),
        ("stuck", 0),
        ("queued", 1),
    ]


@pytest.mark.parametrize(
    "event",
    [
        BusyChanged(busy=True),
        AutoEnded(outcome="done", phases=1, summary=""),
        PlannerDepthChanged(in_effect="behaviour"),
        SessionStateChanged(session="today", active=True, state="running", viewers=1),
    ],
)
async def test_an_event_of_a_session_no_batch_drives_gives_the_runner_nothing_to_do(
    event: Event,
) -> None:
    hosts = CountedHosts()
    runner, batches = await started_idle(hosts)
    session = None if isinstance(event, SessionStateChanged) else "today"

    runner.observe("one", EventEnvelope(seq=1, session=session, payload=event))
    assert await quiet_within(5)
    await runner.close()

    assert (batches.read, hosts.listed) == (0, 0)


async def test_a_check_asked_for_is_made_even_with_no_repository_running() -> None:
    hosts = CountedHosts()
    runner, _ = await started_idle(hosts)

    runner.check()
    assert await quiet_within(5)
    await runner.close()

    assert hosts.listed == 1
