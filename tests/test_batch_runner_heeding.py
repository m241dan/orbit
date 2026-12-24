import pytest

from orbit.agent.application.batch_frontend import Frontend
from orbit.agent.application.batches import Batches, BatchRunner, RunnerParts
from orbit.protocol import (
    AutoEnded,
    BusyChanged,
    Event,
    EventEnvelope,
    PlannerDepthChanged,
    SessionStateChanged,
)
from orbit.protocol.batches import BatchSummary
from orbit.tracing import NoTelemetry
from tests.batch_fakes import FakeBatchStore, progress, summary
from tests.loop_quiet import quiet_within
from tests.plane_fakes import FakeSource

FINISHED = summary("nightly", progress("/code/one", "done")).model_copy(
    update={"state": "finished"}
)
STOPPED = summary("bug-sweep", progress("/code/two")).model_copy(update={"state": "stopped"})


class CountedBatches(Batches):
    """:class:`Batches` counting how often the runner reads them in ``read``."""

    read = 0

    async def list_batches(self) -> tuple[BatchSummary, ...]:
        self.read += 1
        return await super().list_batches()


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


def unconnected() -> Frontend:
    raise AssertionError("Nothing here needs a connection.")


async def told(event: Event) -> None:
    pass


async def started(hosts: CountedHosts) -> tuple[BatchRunner, CountedBatches]:
    batches = CountedBatches(FakeBatchStore(FINISHED, STOPPED), FakeSource(), None, told)
    runner = BatchRunner(
        batches, unconnected, FakeSource(), hosts, RunnerParts(telemetry=NoTelemetry())
    )
    runner.start()
    assert await quiet_within(5)
    batches.read = 0
    return runner, batches


@pytest.mark.parametrize(
    "event",
    [
        BusyChanged(busy=True),
        AutoEnded(outcome="done", phases=1, summary=""),
        PlannerDepthChanged(in_effect="behaviour"),
    ],
)
async def test_an_event_of_a_session_no_batch_drives_gives_the_runner_nothing_to_do(
    event: Event,
) -> None:
    hosts = CountedHosts()
    runner, batches = await started(hosts)

    runner.observe("one", EventEnvelope(seq=1, session="today", payload=event))
    assert await quiet_within(5)
    await runner.close()

    assert (batches.read, hosts.listed) == (0, 0)


async def test_a_session_opening_with_no_repository_running_checks_for_no_lost_ones() -> None:
    hosts = CountedHosts()
    runner, batches = await started(hosts)
    opened = SessionStateChanged(session="today", active=True, state="running", viewers=1)

    runner.observe("one", EventEnvelope(seq=1, payload=opened))
    assert await quiet_within(5)
    await runner.close()

    assert (batches.read, hosts.listed) == (0, 0)


async def test_a_check_asked_for_is_made_even_with_no_repository_running() -> None:
    hosts = CountedHosts()
    runner, _ = await started(hosts)

    runner.check()
    assert await quiet_within(5)
    await runner.close()

    assert hosts.listed == 1
