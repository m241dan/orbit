from orbit.agent.domain.scenario_judging import ScenarioJudgement
from orbit.agent.domain.scenarios import ScenarioFiles, approve_scenario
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


async def test_a_scenario_still_failing_after_its_arbiter_gave_up_gets_another() -> None:
    run = ScenarioSetRun(FakeStore())
    await add_failing(run)
    [first] = tasks_of(run, ARBITER)
    run.board.finish(first.id, "gave_up", SCENARIO.at, "gave up")

    await fail_again(run, 3)

    assert [state.status for state in tasks_of(run, ARBITER)] == ["gave_up", "pending"]


async def test_a_scenario_still_failing_after_its_fix_ended_unlanded_is_judged_again() -> None:
    run = ScenarioSetRun(FakeStore())
    await add_failing(run)
    [arbiter] = tasks_of(run, ARBITER)
    await run.judging.judge(ScenarioJudgement(1, "code", WORDS))
    run.board.finish(arbiter.id, "completed", SCENARIO.at)
    [fix] = tasks_of(run, CODER)
    run.board.finish(fix.id, "unverified", SCENARIO.at, "checks failed")

    await fail_again(run, 3)

    assert run.status(1) == "failing"
    assert [state.status for state in tasks_of(run, ARBITER)] == ["completed", "pending"]


async def test_arbiters_ending_without_a_verdict_stop_at_the_cap_and_tell_the_owner_once() -> None:
    run = ScenarioSetRun(FakeStore())
    run.fallback_fixes = 1
    await add_failing(run)
    for runs in range(3, 9):
        for state in tasks_of(run, ARBITER):
            if state.status == "pending":
                run.board.finish(state.id, "gave_up", SCENARIO.at, "gave up")
        await fail_again(run, runs)

    capped = (
        f"S1 still fails after 3 arbiters, so Orbit has stopped judging it: {SCENARIO.sentence}"
    )
    assert len(tasks_of(run, ARBITER)) == 3
    assert notices(run).count(capped) == 1


async def test_a_code_verdict_with_the_coder_disabled_tells_the_owner_the_behaviour() -> None:
    run = ScenarioSetRun(FakeStore())
    run.roles = {**ROLES, CODER: ROLES[CODER].model_copy(update={"enabled": False})}
    await add_failing(run)
    told = len(notices(run))

    reply = await run.judging.judge(ScenarioJudgement(1, "code", WORDS))

    assert (reply.text, tasks_of(run, CODER)) == ("Judged S1: code.", [])
    assert notices(run)[told:] == [
        f"S1 still fails, and no coder is enabled to fix it: {SCENARIO.sentence}"
    ]
