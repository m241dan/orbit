import asyncio

from orbit.agent.domain.scenarios import approve_scenario
from orbit.agent.domain.verification import StepFailed
from orbit.protocol import ARBITER, TaskState
from orbit.tracing import AttributeKey, SpanEventName, SpanName
from tests.agent_fakes import FakeStore
from tests.loop_quiet import quiet_within
from tests.scenario_helpers import MARKER, ScenarioSetRun
from tests.waiting import eventually

FAILED = StepFailed(f"E   AssertionError: {MARKER}", 1)


async def add_failing(run: ScenarioSetRun[FakeStore]) -> int:
    scenario_id = await run.add()
    await run.scenarios.change(scenario_id, approve_scenario)
    run.outcomes = {f"S{scenario_id}": FAILED}
    return scenario_id


async def fire_twice_in_flight(run: ScenarioSetRun[FakeStore]) -> None:
    run.gate = asyncio.Event()
    run.runs.fire("scenarios")
    await eventually(lambda: run.ran != [])
    run.runs.fire("scenarios")
    await run.fired(2)
    run.gate.set()


def arbiters(run: ScenarioSetRun[FakeStore]) -> list[TaskState]:
    return [state for state in run.board.tasks if state.task.role == ARBITER]


async def test_a_waiting_scenario_failing_every_run_ends_failing_after_its_confirming_run() -> None:
    run = ScenarioSetRun(FakeStore())
    scenario_id = await add_failing(run)
    before = len(run.changes())

    run.runs.fire("scenarios")
    await run.ended(2)

    await quiet_within(1)
    assert run.ran == [f"S{scenario_id}"] * 2
    assert run.status(scenario_id) == "failing"
    assert [change.status for change in run.changes()[before:]] == ["waiting", "failing"]
    assert len(arbiters(run)) == 1


async def test_a_scenario_failing_in_two_runs_in_flight_is_recorded_without_confirming_on() -> None:
    run = ScenarioSetRun(FakeStore())
    scenario_id = await add_failing(run)
    before = len(run.changes())

    await fire_twice_in_flight(run)
    await run.ended(3)

    await quiet_within(1)
    assert run.status(scenario_id) == "failing"
    assert run.ran == [f"S{scenario_id}"] * 4
    assert [change.status for change in run.changes()[before:]] == [
        "waiting",
        "waiting",
        "failing",
    ]
    assert [change.unrecorded for change in run.changes()[before:]][-1] is None
    assert len(arbiters(run)) == 1


def unsaved_ids(run: ScenarioSetRun[FakeStore]) -> list[list[object]]:
    return [
        [
            dict(event.attributes or {})[AttributeKey.SCENARIO_ID]
            for event in span.events
            if event.name == SpanEventName.SCENARIO_UNSAVED
        ]
        for span in run.traced.spans(SpanName.CHECK_SET)
    ]


async def test_a_confirmed_failure_the_store_refuses_isnt_run_again_until_the_next_fire() -> None:
    run = ScenarioSetRun(FakeStore())
    scenario_id = await add_failing(run)
    run.store.scenario_failure = "disk full"

    run.runs.fire("scenarios")
    await run.ended(2)
    await quiet_within(1)

    assert run.ran == [f"S{scenario_id}"] * 2
    assert run.status(scenario_id) == "waiting"
    assert unsaved_ids(run) == [[scenario_id, scenario_id], [scenario_id]]

    run.store.scenario_failure = None
    run.runs.fire("scenarios")
    await run.ended(4)
    await quiet_within(1)

    assert run.ran == [f"S{scenario_id}"] * 4
    assert run.status(scenario_id) == "failing"
    assert len(arbiters(run)) == 1
