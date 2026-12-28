from orbit.agent.domain.roles import Role
from orbit.agent.domain.scenario_judging import ScenarioJudgement
from orbit.agent.domain.scenarios import ScenarioFiles, approve_scenario, edit_scenario
from orbit.agent.domain.verification import StepFailed
from orbit.protocol import ARBITER, CODER, Notice, TaskState
from tests.agent_fakes import ROLES, FakeStore
from tests.scenario_helpers import MARKER, SCENARIO, ScenarioSetRun

WRITTEN = ScenarioFiles(
    {"test_login.py": f"def test_login():\n    assert login(expired) == '{MARKER}'\n"},
    ("pytest",),
)
FAILED = StepFailed(f"E   AssertionError: {MARKER} was let in", 1)
WORDS = "An expired token's login is let in; the login should be refused."


async def add_failing(run: ScenarioSetRun[FakeStore]) -> None:
    scenario_id = await run.add(SCENARIO, WRITTEN)
    await run.scenarios.change(scenario_id, approve_scenario)
    run.outcomes = {"S1": FAILED}
    run.runs.fire("scenarios")
    await run.ended(2)


async def fail_again(run: ScenarioSetRun[FakeStore], runs: int) -> None:
    run.runs.fire("scenarios")
    await run.ended(runs)


def tasks_of(run: ScenarioSetRun[FakeStore], role: str) -> list[TaskState]:
    return [state for state in run.board.tasks if state.task.role == role]


def notices(run: ScenarioSetRun[FakeStore]) -> list[str]:
    return [event.message for event in run.events if isinstance(event, Notice)]


UNSTAFFED: dict[str, Role] = {**ROLES, CODER: ROLES[CODER].model_copy(update={"enabled": False})}


async def judge_code(run: ScenarioSetRun[FakeStore]) -> None:
    [arbiter] = [state for state in tasks_of(run, ARBITER) if state.status == "pending"]
    await run.judging.judge(ScenarioJudgement(1, "code", WORDS))
    run.board.finish(arbiter.id, "completed", SCENARIO.at)


UNSTAFFED_NOTICE = f"S1 still fails, and no coder is enabled to fix it: {SCENARIO.sentence}"


async def hold_code(run: ScenarioSetRun[FakeStore]) -> None:
    run.roles = UNSTAFFED
    await add_failing(run)
    await judge_code(run)


async def fail_afresh(run: ScenarioSetRun[FakeStore], runs: int) -> None:
    run.outcomes = {"S1": FAILED}
    await fail_again(run, runs)


async def test_a_held_code_verdict_is_forgotten_once_its_scenario_passes() -> None:
    run = ScenarioSetRun(FakeStore())
    await hold_code(run)
    run.outcomes = {}
    await fail_again(run, 3)

    await fail_afresh(run, 5)

    assert [state.status for state in tasks_of(run, ARBITER)] == ["completed", "pending"]


async def test_a_held_code_verdict_is_forgotten_once_its_scenario_is_disputed() -> None:
    run = ScenarioSetRun(FakeStore())
    await hold_code(run)
    await run.judging.judge(ScenarioJudgement(1, "scenario", WORDS))
    await run.scenarios.save_files(1, WRITTEN)

    await fail_afresh(run, 4)

    assert [state.status for state in tasks_of(run, ARBITER)] == ["completed", "pending"]


async def test_a_held_code_verdict_is_forgotten_once_its_scenario_is_edited() -> None:
    run = ScenarioSetRun(FakeStore())
    await hold_code(run)
    await run.scenarios.change(1, lambda stored: edit_scenario(stored, "A new title", WORDS))
    await run.scenarios.change(1, approve_scenario)

    await fail_afresh(run, 4)

    assert [state.status for state in tasks_of(run, ARBITER)] == ["completed", "pending"]


async def test_a_new_failure_judged_code_unstaffed_tells_the_owner_again() -> None:
    run = ScenarioSetRun(FakeStore())
    await hold_code(run)
    run.outcomes = {}
    await fail_again(run, 3)
    await fail_afresh(run, 5)

    await run.judging.judge(ScenarioJudgement(1, "code", WORDS))

    assert notices(run).count(UNSTAFFED_NOTICE) == 2
