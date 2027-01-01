from typing import Any

from orbit.agent.application.set_runs import SetResult
from orbit.agent.domain.verification import StepFailed
from orbit.tracing import AttributeKey, SpanEventName, SpanName
from tests.agent_fakes import FakeStore
from tests.loop_quiet import quiet_within
from tests.scenario_helpers import FILES, OTHER_FILES, ScenarioSetRun


def start_run() -> ScenarioSetRun[FakeStore]:
    return ScenarioSetRun(FakeStore())


async def run_set(run: ScenarioSetRun[FakeStore]) -> SetResult:
    """The result of the first run fired, once it and every run it fired again have ended."""
    run.runs.fire("scenarios")
    await run.ended()
    await quiet_within(1)
    return run.results[0]


def list_unrun_events(run: ScenarioSetRun[FakeStore]) -> list[dict[str, Any]]:
    return [
        dict(event.attributes or {})
        for event in run.traced.spans(SpanName.CHECK_SET)[0].events
        if event.name == SpanEventName.SCENARIO_UNRUN
    ]


def list_failed_steps(result: SetResult) -> list[str]:
    return [found.step.name for found in result.failures]


async def test_a_later_steps_workroom_failure_keeps_the_ran_steps_pass() -> None:
    run = start_run()
    first, second = await run.add(written=FILES), await run.add(written=OTHER_FILES)
    run.no_room_for = {f"S{second}"}

    result = await run_set(run)

    assert run.ran == [f"S{first}"]
    assert result.verdicts == ((f"S{first}", "passed"), (f"S{second}", "unstarted"))
    assert list_failed_steps(result) == [f"S{second}"]
    assert (run.status(first), run.status(second)) == ("passing", "waiting")
    assert list_unrun_events(run) == [
        {AttributeKey.SCENARIO_ID: second, AttributeKey.SCENARIO_VERDICT: "unprepared"}
    ]


async def test_a_later_steps_workroom_failure_keeps_the_ran_steps_failure() -> None:
    run = start_run()
    first, second = await run.add(written=FILES), await run.add(written=OTHER_FILES)
    run.no_room_for = {f"S{second}"}
    run.outcomes = {f"S{first}": StepFailed("assert 1 == 2", 1)}

    result = await run_set(run)

    assert result.verdicts == ((f"S{first}", "failed"), (f"S{second}", "unstarted"))
    assert list_failed_steps(result) == [f"S{first}", f"S{second}"]


async def test_a_first_steps_workroom_failure_still_runs_the_next_step() -> None:
    run = start_run()
    first, second = await run.add(written=FILES), await run.add(written=OTHER_FILES)
    run.no_room_for = {f"S{first}"}

    result = await run_set(run)

    assert run.ran == [f"S{second}"]
    assert result.verdicts == ((f"S{first}", "unstarted"), (f"S{second}", "passed"))
    assert (run.status(first), run.status(second)) == ("waiting", "passing")
