import asyncio
from dataclasses import replace

from opentelemetry.sdk.trace import ReadableSpan

from orbit.agent.domain.scenario_tools import word_scenario
from orbit.agent.domain.scenarios import LastRun, Scenario, approve_scenario
from orbit.agent.domain.verification import StepFailed, StepPassed
from orbit.protocol import SCENARIO_ORIGIN, SCENARIO_WRITER, Notice, TaskState
from orbit.tracing import AttributeKey, SpanEventName, SpanName
from tests.agent_fakes import FakeStore
from tests.scenario_helpers import MARKER, OTHER_FILES, SCENARIO, ScenarioSetRun
from tests.waiting import eventually

FAILED = StepFailed(f"E   AssertionError: {MARKER}", 1)
UNSTARTED = StepFailed(f"podman: no such image {MARKER}")


async def add_approved(run: ScenarioSetRun[FakeStore], scenario: Scenario = SCENARIO) -> int:
    scenario_id = await run.add(scenario)
    await run.scenarios.change(scenario_id, approve_scenario)
    return scenario_id


def recorded_text(span: ReadableSpan) -> str:
    events = [(event.name, dict(event.attributes or {})) for event in span.events]
    return repr((dict(span.attributes or {}), events, span.status.description))


def flaky_ids(run: ScenarioSetRun[FakeStore]) -> list[object]:
    return [
        dict(event.attributes or {})[AttributeKey.SCENARIO_ID]
        for span in run.traced.spans(SpanName.CHECK_SET)
        for event in span.events
        if event.name == SpanEventName.SCENARIO_FLAKY
    ]


def writer_tasks(run: ScenarioSetRun[FakeStore]) -> list[TaskState]:
    return [state for state in run.board.tasks if state.task.role == SCENARIO_WRITER]


def capped_notices(run: ScenarioSetRun[FakeStore]) -> list[str]:
    return [
        event.message
        for event in run.events
        if isinstance(event, Notice) and "tries to write it" in event.message
    ]


def marked_spans(run: ScenarioSetRun[FakeStore]) -> list[ReadableSpan]:
    spans = [*run.traced.spans(SpanName.CHECK_SET), *run.traced.spans(SpanName.VERIFY_STEP)]
    return [span for span in spans if MARKER in recorded_text(span)]


def assert_no_marker_leaves(run: ScenarioSetRun[FakeStore]) -> None:
    assert [event for event in run.events if MARKER in repr(event)] == []
    assert marked_spans(run) == []
    assert [state for state in run.board.tasks if MARKER in state.task.prompt] == []


async def test_a_first_failure_isnt_recorded_and_runs_that_scenario_alone_once_more() -> None:
    run = ScenarioSetRun(FakeStore())
    passing = await add_approved(run)
    failing = await add_approved(run, SCENARIO)
    run.series = {f"S{failing}": [FAILED, StepPassed("ok")]}

    run.runs.fire("scenarios")
    await run.ended(2)

    assert run.firing.list_given_steps() == [[f"S{passing}", f"S{failing}"], [f"S{failing}"]]
    assert [result.verdicts for result in run.results] == [
        ((f"S{passing}", "passed"), (f"S{failing}", "failed")),
        ((f"S{failing}", "passed"),),
    ]
    assert [(change.scenario_id, change.status) for change in run.changes()[-3:]] == [
        (passing, "passing"),
        (failing, "waiting"),
        (failing, "passing"),
    ]


async def test_a_confirmed_failure_is_recorded_with_its_output_and_heard() -> None:
    run = ScenarioSetRun(FakeStore())
    scenario_id = await add_approved(run)
    run.outcomes = {f"S{scenario_id}": FAILED}

    run.runs.fire("scenarios")
    await run.ended(2)

    loaded = await run.scenarios.load(scenario_id)
    assert loaded is not None
    assert run.status(scenario_id) == "failing"
    assert loaded.last_output == FAILED.output
    assert run.confirmed == [(scenario_id,)]
    assert f"Last output:\n\n{FAILED.output}" in word_scenario(loaded)
    assert_no_marker_leaves(run)


async def test_a_confirmation_that_passes_records_passing_flaky_and_hears_nothing() -> None:
    run = ScenarioSetRun(FakeStore())
    scenario_id = await add_approved(run)
    run.series = {f"S{scenario_id}": [FAILED]}

    run.runs.fire("scenarios")
    await run.ended(2)

    loaded = await run.scenarios.load(scenario_id)
    assert loaded is not None
    assert run.status(scenario_id) == "passing"
    assert loaded.last_output is None
    assert flaky_ids(run) == [scenario_id]
    assert run.confirmed == []


async def test_a_drafts_confirmed_failure_is_recorded_failing_but_not_heard() -> None:
    run = ScenarioSetRun(FakeStore())
    scenario_id = await run.add()
    run.outcomes = {f"S{scenario_id}": FAILED}

    run.runs.fire("scenarios")
    await run.ended(2)

    assert run.status(scenario_id) == "failing"
    assert run.confirmed == []
    assert writer_tasks(run) == []


async def test_a_failing_scenarios_failure_is_recorded_and_heard_without_a_second_run() -> None:
    run = ScenarioSetRun(FakeStore())
    scenario_id = await add_approved(run)
    run.outcomes = {f"S{scenario_id}": FAILED}
    run.runs.fire("scenarios")
    await run.ended(2)

    run.runs.fire("scenarios")
    await run.ended(3)

    assert len(run.firing.given) == 3
    assert run.status(scenario_id) == "failing"
    assert run.confirmed == [(scenario_id,), (scenario_id,)]


async def test_an_approved_scenario_whose_step_cant_start_gets_one_writer_to_repair_it() -> None:
    run = ScenarioSetRun(FakeStore())
    scenario_id = await add_approved(run)
    run.outcomes = {f"S{scenario_id}": UNSTARTED}

    run.runs.fire("scenarios")
    await run.ended()
    run.runs.fire("scenarios")
    await run.ended(2)

    [writer] = writer_tasks(run)
    loaded = await run.scenarios.load(scenario_id)
    assert loaded is not None
    assert writer.task.prompt.startswith(
        f"Repair hidden scenario S{scenario_id}: {SCENARIO.title}\n"
    )
    assert (writer.origin, writer.status) == (SCENARIO_ORIGIN, "pending")
    assert run.status(scenario_id) == "waiting"
    assert loaded.last_output == UNSTARTED.output
    assert len(run.firing.given) == 2
    assert run.confirmed == []
    assert_no_marker_leaves(run)


async def test_a_draft_whose_step_cant_start_gets_no_writer() -> None:
    run = ScenarioSetRun(FakeStore())
    scenario_id = await run.add()
    run.outcomes = {f"S{scenario_id}": UNSTARTED}

    run.runs.fire("scenarios")
    await run.ended()

    assert writer_tasks(run) == []
    assert run.status(scenario_id) == "waiting"


async def test_a_scenario_written_three_times_that_cant_start_is_given_up_with_one_notice() -> None:
    run = ScenarioSetRun(FakeStore())
    scenario_id = await add_approved(run, replace(SCENARIO, write_attempts=2))
    run.outcomes = {f"S{scenario_id}": UNSTARTED}

    for count in (1, 2):
        run.runs.fire("scenarios")
        await run.ended(count)

    assert writer_tasks(run) == []
    assert capped_notices(run) == [
        f"S{scenario_id} couldn't run after 3 tries to write it, so Orbit has stopped"
        f" repairing it: {SCENARIO.title}."
    ]


async def test_a_pass_clears_the_output_a_failure_stored() -> None:
    run = ScenarioSetRun(FakeStore())
    scenario_id = await add_approved(run)
    run.outcomes = {f"S{scenario_id}": FAILED}
    run.runs.fire("scenarios")
    await run.ended(2)

    run.outcomes = {}
    run.runs.fire("scenarios")
    await run.ended(3)

    assert run.status(scenario_id) == "passing"
    assert run.store.scenario_outputs == {}


def unsaved_ids(run: ScenarioSetRun[FakeStore]) -> list[object]:
    return [
        dict(event.attributes or {})[AttributeKey.SCENARIO_ID]
        for span in run.traced.spans(SpanName.CHECK_SET)
        for event in span.events
        if event.name == SpanEventName.SCENARIO_UNSAVED
    ]


async def test_a_run_whose_scenarios_all_pass_without_output_writes_no_output() -> None:
    run = ScenarioSetRun(FakeStore())
    first = await add_approved(run)
    second = await add_approved(run)

    run.runs.fire("scenarios")
    await run.ended()

    assert (run.status(first), run.status(second)) == ("passing", "passing")
    assert run.store.scenario_output_writes == [{}]


async def test_a_runs_outputs_are_saved_in_one_call_setting_failures_and_clearing_passes() -> None:
    run = ScenarioSetRun(FakeStore())
    passing = await add_approved(run)
    failing = await add_approved(run)
    await run.store.save_scenario_outputs({passing: LastRun("E   old", 7)})
    run.store.scenario_output_writes.clear()
    run.series = {f"S{failing}": [FAILED, FAILED]}

    run.runs.fire("scenarios")
    await run.ended(2)

    failed = LastRun(FAILED.output, 2)
    assert run.store.scenario_output_writes == [{passing: None, failing: failed}, {}]
    assert run.store.scenario_outputs == {failing: failed}


async def test_an_output_that_cant_be_saved_is_noted_and_the_failure_still_confirmed() -> None:
    run = ScenarioSetRun(FakeStore())
    scenario_id = await add_approved(run)
    run.outcomes = {f"S{scenario_id}": FAILED}
    run.store.scenario_output_failure = "disk full"

    run.runs.fire("scenarios")
    await run.ended(2)

    assert len(run.firing.given) == 2
    assert unsaved_ids(run) == [scenario_id, scenario_id]
    assert run.status(scenario_id) == "failing"
    assert run.confirmed == [(scenario_id,)]
    assert run.store.scenario_outputs == {}


async def test_a_scenario_whose_step_cant_start_is_repaired_though_its_output_isnt_saved() -> None:
    run = ScenarioSetRun(FakeStore())
    scenario_id = await add_approved(run)
    run.outcomes = {f"S{scenario_id}": UNSTARTED}
    run.store.scenario_output_failure = "disk full"

    run.runs.fire("scenarios")
    await run.ended()

    [writer] = writer_tasks(run)
    assert writer.task.prompt.startswith(
        f"Repair hidden scenario S{scenario_id}: {SCENARIO.title}\n"
    )
    assert unsaved_ids(run) == [scenario_id]


async def test_a_result_that_cant_be_saved_is_noted_and_the_failure_isnt_confirmed() -> None:
    run = ScenarioSetRun(FakeStore())
    scenario_id = await add_approved(run)
    run.outcomes = {f"S{scenario_id}": FAILED}
    run.store.scenario_failure = "disk full"

    run.runs.fire("scenarios")
    await run.ended(2)

    assert len(run.firing.given) == 2
    assert unsaved_ids(run) == [scenario_id, scenario_id, scenario_id]
    assert run.status(scenario_id) == "waiting"
    assert run.confirmed == []


async def test_a_scenario_rewritten_before_its_failure_is_heard_isnt_confirmed() -> None:
    run = ScenarioSetRun(FakeStore())
    scenario_id = await add_approved(run)
    run.outcomes = {f"S{scenario_id}": FAILED}
    run.gate = asyncio.Event()
    run.runs.fire("scenarios")
    await eventually(lambda: run.ran != [])

    await run.scenarios.save_files(scenario_id, OTHER_FILES)
    run.gate.set()
    await run.ended()

    assert len(run.firing.given) == 1
    assert run.status(scenario_id) == "waiting"


async def test_a_verdict_of_a_scenario_no_longer_held_is_noted_unknown_and_not_confirmed() -> None:
    run = ScenarioSetRun(FakeStore())
    failing = await add_approved(run)
    unstarted = await add_approved(run, SCENARIO)
    run.outcomes = {f"S{failing}": FAILED, f"S{unstarted}": UNSTARTED}
    run.gate = asyncio.Event()
    run.runs.fire("scenarios")
    await eventually(lambda: run.ran != [])

    await run.scenarios.open("another session")
    run.gate.set()
    await run.ended()

    unrecorded = [
        dict(event.attributes or {})
        for event in run.set_span().events
        if event.name == SpanEventName.SCENARIO_UNRECORDED
    ]
    assert unrecorded == [
        {AttributeKey.SCENARIO_ID: failing, AttributeKey.SCENARIO_REASON: "unknown"}
    ]
    assert len(run.firing.given) == 1
    assert writer_tasks(run) == []
