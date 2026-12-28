import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from orbit.agent.domain.scenario_judging import ScenarioJudgement
from orbit.agent.domain.scenarios import ScenarioFiles, approve_scenario
from orbit.agent.domain.verification import StepFailed
from orbit.protocol import ARBITER, CODER
from tests.agent_fakes import ROLES, FakeStore
from tests.conftest import orbit_directories, tmp_path  # noqa: F401
from tests.scenario_helpers import MARKER, SCENARIO, ScenarioSetRun

WRITTEN = ScenarioFiles(
    {"test_login.py": f"def test_login():\n    assert login(expired) == '{MARKER}'\n"},
    ("pytest",),
)
FAILED = StepFailed(f"E   AssertionError: {MARKER} was let in", 1)
WORDS = "An expired token's login is let in; the login should be refused."


async def test_a_held_code_verdict_is_forgotten_once_its_scenario_passes() -> None:
    run = ScenarioSetRun(FakeStore())
    run.roles = {**ROLES, CODER: ROLES[CODER].model_copy(update={"enabled": False})}
    scenario_id = await run.add(SCENARIO, WRITTEN)
    await run.scenarios.change(scenario_id, approve_scenario)
    run.outcomes = {"S1": FAILED}
    run.runs.fire("scenarios")
    await run.ended(2)
    [arbiter] = [state for state in run.board.tasks if state.task.role == ARBITER]
    await run.judging.judge(ScenarioJudgement(scenario_id, "code", WORDS))
    run.board.finish(arbiter.id, "completed", SCENARIO.at)

    run.outcomes = {}
    run.runs.fire("scenarios")
    await run.ended(3)

    run.outcomes = {"S1": FAILED}
    run.runs.fire("scenarios")
    await run.ended(5)

    arbiters = [state for state in run.board.tasks if state.task.role == ARBITER]
    assert [state.status for state in arbiters] == ["completed", "pending"]
