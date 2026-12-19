"""A paired side's work parked across a restart: the session saves it, the control plane
reopened on the same stores parks it again, and once the other side parks the pair integrates
and both sides land; and a plane reopening pairs its store can't read records it on its span."""

from opentelemetry.trace import StatusCode

from orbit.agent.application.ports import ReadFailed
from orbit.agent.domain.pair_integration import word_pairs_not_reopened
from orbit.protocol import AcceptTask, RunTasks
from orbit.tracing import SpanName
from tests.agent_fakes import board_of, work_lane_of
from tests.connection_helpers import joined
from tests.habitat_fakes import FakeBuildRuntime, PlacedSteps
from tests.pair_fakes import WAIT, FakePairStore, Serves, outcome_of, pairing, serving, side
from tests.pair_pods import answering, finishes, no_wait, pod_side, pod_side_on
from tests.telemetry_helpers import Traced
from tests.waiting import eventually


async def test_work_parked_before_a_restart_is_parked_again_and_lands_once_the_pair_parks() -> None:
    runtime, steps, landings = FakeBuildRuntime(), PlacedSteps(), list[str]()
    runtime.answers = answering()
    api, client = (
        pod_side("api", runtime, steps, landings),
        pod_side("client", runtime, steps, landings),
    )
    api.side.launcher.scripts = [finishes("Served the items.")]
    paired = await pairing(api=api.side, client=client.side, serves=Serves(sleep=no_wait))
    [theirs] = board_of(client.side.host).tasks
    await outcome_of(paired.client_connection, AcceptTask(task_id=theirs.id))
    await eventually(lambda: paired.pair.state == "working")
    await outcome_of(paired.api_connection, RunTasks())
    provider = paired.pair.provider.task_id
    lane = work_lane_of(api.side.host)
    assert lane is not None
    await eventually(lambda: lane.is_parked(provider), timeout=WAIT)
    await paired.close()

    api_again = pod_side_on(api.tree, api.store, runtime, steps, new_id=lambda: "api-2")
    client_again = pod_side_on(client.tree, client.store, runtime, steps, new_id=lambda: "client-2")
    client_again.side.launcher.scripts = [finishes("Listed the items.")]
    plane = await serving(paired.store, api_again.side, client_again.side, sleep=no_wait)

    lane_again = work_lane_of(api_again.side.host)
    assert lane_again is not None and lane_again.is_parked(provider)
    assert landings == []
    connection = await joined(plane, host=client_again.side.host, read=True)
    await outcome_of(connection, RunTasks())
    await eventually(lambda: paired.pair.state == "landed", timeout=WAIT)
    assert landings == ["api", "client"]
    await plane.close()


async def test_a_plane_reopening_pairs_its_store_cant_read_records_the_failure_on_its_span() -> (
    None
):
    traced = Traced()
    store = FakePairStore()
    store.read_failure = ReadFailed("database is locked")

    plane = await serving(store, side("api"), telemetry=traced.telemetry)
    await plane.close()

    [span] = traced.spans(SpanName.PAIR_REOPEN)
    assert span.status.status_code is StatusCode.ERROR
    assert span.status.description == word_pairs_not_reopened("database is locked")
