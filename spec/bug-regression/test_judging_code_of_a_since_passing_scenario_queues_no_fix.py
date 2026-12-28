import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from orbit.agent.domain.scenario_judging import ScenarioJudgement
from orbit.agent.domain.scenarios import ScenarioFiles, approve_scenario
from orbit.agent.domain.verification import StepFailed
from orbit.protocol import ARBITER, CODER
from tests.agent_fakes import FakeStore
from tests.conftest import orbit_directories, tmp_path  # noqa: F401
from tests.scenario_helpers import MARKER, SCENARIO, ScenarioSetRun

WRITTEN = ScenarioFiles(
    {"test_login.py": "def test_login():\n    assert login(expired) == 'refused'\n"},
    ("pytest",),
)
WORDS = "An expired token's login is let in; the login should be refused."


async def test_judging_the_code_of_a_scenario_passing_since_its_arbiter_queues_no_fix() -> None:
    run = ScenarioSetRun(FakeStore())
    scenario_id = await run.add(SCENARIO, WRITTEN)
    await run.scenarios.change(scenario_id, approve_scenario)
    run.outcomes = {"S1": StepFailed(f"E   AssertionError: {MARKER}", 1)}
    run.runs.fire("scenarios")
    await run.ended(2)
    assert [state.task.role for state in run.board.tasks] == [ARBITER]
    run.outcomes = {}
    run.runs.fire("scenarios")
    await run.ended(3)
    assert run.status(scenario_id) == "passing"

    await run.judging.judge(ScenarioJudgement(scenario_id, "code", WORDS))

    stored = run.scenarios.find(scenario_id)
    assert stored is not None
    coders = [state for state in run.board.tasks if state.task.role == CODER]
    assert (len(coders), stored.scenario.fix_attempts) == (0, 0)
