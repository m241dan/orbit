import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from orbit.agent.domain.scenarios import ScenarioFiles, approve_scenario
from orbit.agent.domain.verification import StepFailed
from orbit.protocol import ARBITER, Notice
from tests.agent_fakes import FakeStore
from tests.conftest import orbit_directories, tmp_path  # noqa: F401
from tests.scenario_helpers import MARKER, SCENARIO, ScenarioSetRun

WRITTEN = ScenarioFiles(
    {"test_login.py": f"def test_login():\n    assert login(expired) == '{MARKER}'\n"},
    ("pytest",),
)
FAILED = StepFailed(f"E   AssertionError: {MARKER} was let in", 1)


async def test_a_scenario_still_failing_after_its_arbiter_gave_up_is_judged_again_or_told() -> None:
    run = ScenarioSetRun(FakeStore())
    scenario_id = await run.add(SCENARIO, WRITTEN)
    await run.scenarios.change(scenario_id, approve_scenario)
    run.outcomes = {"S1": FAILED}
    run.runs.fire("scenarios")
    await run.ended(2)
    [arbiter] = [state for state in run.board.tasks if state.task.role == ARBITER]
    run.board.finish(arbiter.id, "gave_up", SCENARIO.at, "gave up")

    run.runs.fire("scenarios")
    await run.ended(3)

    arbiters = [state for state in run.board.tasks if state.task.role == ARBITER]
    pending = [state for state in arbiters if state.status == "pending"]
    told = [
        event
        for event in run.events
        if isinstance(event, Notice) and SCENARIO.sentence in event.message
    ]
    assert run.status(scenario_id) == "failing"
    assert (len(pending), len(told)) != (0, 0)
