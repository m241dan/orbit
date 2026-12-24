import asyncio
from collections.abc import AsyncIterator, Callable

from orbit.agent.application.batches import Batches, BatchRunner, RunnerParts
from orbit.agent.domain.batches import DEPTH_CHANGED, word_outcome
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
    """:class:`Batches` counting in ``listed`` how often they're read other than to update one."""

    listed = 0
    _updating = 0

    async def list_batches(self) -> tuple[BatchSummary, ...]:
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


class NoHosts:
    def list_open_sessions(self) -> dict[str, str]:
        return {}

    def find_path(self, workspace_id: str) -> str | None:
        return None

    async def hold_auto(self, workspace_id: str, session: str) -> None:
        pass


async def told(event: Event) -> None:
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


def built(store: FakeBatchStore) -> tuple[BatchRunner, ListedBatches]:
    batches = ListedBatches(store, FakeSource(), None, told)
    runner = BatchRunner(
        batches, CatalogFrontend, FakeSource(), NoHosts(), RunnerParts(telemetry=NoTelemetry())
    )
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


async def test_work_changing_moves_only_the_repository_of_its_session_reading_no_batches() -> None:
    repos, read = await heard(stopped_batches("stuck", CAPPED), BusyChanged(busy=True))

    assert [repo.state for repo in repos] == ["running", "stuck", "stuck"]
    assert read == 0


async def test_depth_lost_marks_only_the_repository_of_its_session_reading_it_alone() -> None:
    repos, read = await heard(
        stopped_batches("running"), PlannerDepthChanged(in_effect="behaviour")
    )

    assert [(repo.state, repo.reason) for repo in repos] == [
        ("stuck", DEPTH_CHANGED),
        ("running", ""),
        ("running", ""),
    ]
    assert read == 1


async def test_an_ending_moves_only_the_repository_of_its_session_reading_it_alone() -> None:
    repos, read = await heard(
        stopped_batches("stuck", CAPPED), AutoEnded(outcome="done", phases=1, summary="")
    )

    assert [(repo.state, repo.stage) for repo in repos] == [
        ("queued", 1),
        ("stuck", 0),
        ("stuck", 0),
    ]
    assert read == 1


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
