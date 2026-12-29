import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from orbit.agent.domain.scenario_judging import ScenarioJudgement
from orbit.agent.domain.scenarios import ScenarioFiles, approve_scenario
from orbit.agent.domain.verification import StepFailed
from orbit.protocol import ARBITER, DISPUTED_SCENARIO, SCENARIO_WRITER, Notice
from tests.agent_fakes import ROLES, FakeStore
from tests.conftest import orbit_directories, tmp_path  # noqa: F401
from tests.scenario_helpers import MARKER, SCENARIO, ScenarioSetRun

WRITTEN = ScenarioFiles(
    {"test_login.py": f"def test_login():\n    assert login(expired) == '{MARKER}'\n"},
    ("pytest",),
)
FAILED = StepFailed(f"E   AssertionError: {MARKER} was let in", 1)
WORDS = "The scenario expects an expired token to be let in; the spec says it is refused."


async def test_a_scenario_verdict_with_the_writer_disabled_leaves_no_scenario_stranded() -> None:
    run = ScenarioSetRun(FakeStore())
    run.roles = {
        **ROLES,
        SCENARIO_WRITER: ROLES[SCENARIO_WRITER].model_copy(update={"enabled": False}),
    }
    scenario_id = await run.add(SCENARIO, WRITTEN)
    await run.scenarios.change(scenario_id, approve_scenario)
    run.outcomes = {"S1": FAILED}
    run.runs.fire("scenarios")
    await run.ended(2)
    assert [state for state in run.board.tasks if state.task.role == ARBITER]
    notices_before = len([event for event in run.events if isinstance(event, Notice)])

    await run.judging.judge(ScenarioJudgement(scenario_id, "scenario", WORDS))

    found = run.scenarios.find(scenario_id)
    assert found is not None
    writers = [state for state in run.board.tasks if state.task.role == SCENARIO_WRITER]
    notices = [event for event in run.events if isinstance(event, Notice)][notices_before:]
    stranded = found.scenario.status == DISPUTED_SCENARIO and not writers and not notices
    assert not stranded, "scenario left disputed with no writer queued and no notice to the owner"
