import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from orbit.protocol import AgentExited
from tests.agent_fakes import FakeStore
from tests.conftest import orbit_directories, tmp_path  # noqa: F401
from tests.scenario_helpers import (
    FILES,
    OTHER_FILES,
    SCENARIO,
    ScenarioSetRun,
    add_written_scenario,
)
from tests.waiting import eventually


async def test_a_second_steps_workroom_failure_keeps_the_first_steps_passed_verdict() -> None:
    run = ScenarioSetRun(FakeStore())
    first = (await add_written_scenario(run.scenarios, SCENARIO, FILES)).id
    second = (await add_written_scenario(run.scenarios, SCENARIO, OTHER_FILES)).id
    run.no_room_for = {f"S{second}"}

    run.runs.fire("scenarios")
    await eventually(lambda: any(isinstance(event, AgentExited) for event in run.events))

    assert run.ran == [f"S{first}"]
    result = run.results[0]
    assert dict(result.verdicts)[f"S{first}"] == "passed"
    assert run.status(first) == "passing"
