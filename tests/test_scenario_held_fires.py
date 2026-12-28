import asyncio
from typing import Any

import pytest
from opentelemetry.sdk.trace import ReadableSpan

from orbit.agent.application.ports import HiddenFilesUnread
from orbit.agent.domain.scenario_runs import MAX_HELD_FIRES
from orbit.agent.domain.verification import CheckSet
from orbit.tracing import SpanEventName, SpanName
from tests.agent_fakes import FakeStore
from tests.scenario_helpers import FILES, OTHER_FILES, ScenarioSetRun
from tests.waiting import eventually


def start_run() -> ScenarioSetRun[FakeStore]:
    return ScenarioSetRun(FakeStore())


async def hold_step(run: ScenarioSetRun[FakeStore], count: int) -> None:
    run.gate = asyncio.Event()
    assert run.runs.fire("scenarios") is True
    await eventually(lambda: len(run.ran) == count)


async def cancel_held_run(run: ScenarioSetRun[FakeStore], count: int) -> CheckSet:
    await hold_step(run, count)
    assert run.firing.cancel("set-scenarios") is True
    await run.ended(count)
    return run.firing.given[-1]


def unrecorded_events(span: ReadableSpan) -> list[dict[str, Any]]:
    return [
        dict(event.attributes or {})
        for event in span.events
        if event.name in (SpanEventName.SCENARIO_UNRECORDED, SpanEventName.SCENARIO_UNRUN)
    ]


async def test_a_run_held_mid_step_keeps_its_fire_however_often_scenarios_fire_meanwhile() -> None:
    run = start_run()
    first, second = await run.add(), await run.add(written=OTHER_FILES)
    await hold_step(run, 1)

    for count in range(3 * MAX_HELD_FIRES):
        assert run.runs.fire("scenarios") is True
        await run.fired(count + 2)
    assert run.gate is not None
    run.gate.set()
    await run.ended(2)

    first_run = run.traced.spans(SpanName.CHECK_SET)[0]
    assert run.ran[:2] == [f"S{first}", f"S{second}"]
    assert run.commands[:2] == [FILES.command, OTHER_FILES.command]
    assert unrecorded_events(first_run) == []
    assert (run.status(first), run.status(second)) == ("passing", "passing")


async def test_a_cancelled_runs_steps_are_not_held_once_a_later_run_is_heard() -> None:
    run = start_run()
    await run.add()
    cancelled = await cancel_held_run(run, 1)

    run.gate = None
    assert run.runs.fire("scenarios") is True
    await run.ended(2)

    with pytest.raises(HiddenFilesUnread, match="to run is held"):
        await run.runs.read_hidden_files("scenarios", cancelled.steps[0])


async def test_the_fires_of_cancelled_runs_held_stay_within_the_bound() -> None:
    run = start_run()
    await run.add()
    cancelled = [await cancel_held_run(run, count + 1) for count in range(MAX_HELD_FIRES + 1)]

    with pytest.raises(HiddenFilesUnread, match="to run is held"):
        await run.runs.read_hidden_files("scenarios", cancelled[0].steps[0])
    assert await run.runs.read_hidden_files("scenarios", cancelled[-1].steps[0]) == FILES.files
