import asyncio
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from opentelemetry.sdk.trace import ReadableSpan

from orbit.agent.domain.scenario_runs import MAX_HELD_FIRES
from orbit.tracing import SpanEventName, SpanName
from tests.agent_fakes import FakeStore
from tests.conftest import orbit_directories, tmp_path  # noqa: F401
from tests.scenario_helpers import FILES, SCENARIO, ScenarioSetRun, add_written_scenario
from tests.waiting import eventually


def unrecorded_events(span: ReadableSpan) -> list[dict[str, Any]]:
    return [
        dict(event.attributes or {})
        for event in span.events
        if event.name in (SpanEventName.SCENARIO_UNRECORDED, SpanEventName.SCENARIO_UNRUN)
    ]


async def test_a_scenarios_run_going_keeps_its_steps_and_verdicts_past_the_held_fires_cap() -> None:
    run = ScenarioSetRun(FakeStore())
    first = (await add_written_scenario(run.scenarios, SCENARIO, FILES)).id
    second = (await add_written_scenario(run.scenarios, SCENARIO, FILES)).id
    run.gate = asyncio.Event()
    assert run.runs.fire("scenarios") is True
    await eventually(lambda: len(run.ran) == 1)

    for count in range(MAX_HELD_FIRES):
        assert run.runs.fire("scenarios") is True
        await run.fired(count + 2)
    run.gate.set()
    await run.ended(2)

    first_run = run.traced.spans(SpanName.CHECK_SET)[0]
    assert run.ran[:2] == [f"S{first}", f"S{second}"]
    assert unrecorded_events(first_run) == []
