from orbit.agent.domain.roles import Role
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


async def test_an_unstaffed_code_verdict_holds_back_arbiters_and_tells_the_owner_once() -> None:
    run = ScenarioSetRun(FakeStore())
    run.roles = UNSTAFFED
    await add_failing(run)
    [arbiter] = tasks_of(run, ARBITER)
    await run.judging.judge(ScenarioJudgement(1, "code", WORDS))
    run.board.finish(arbiter.id, "completed", SCENARIO.at)

    for runs in range(3, 7):
        await fail_again(run, runs)

    unstaffed = f"S1 still fails, and no coder is enabled to fix it: {SCENARIO.sentence}"
    assert [state.status for state in tasks_of(run, ARBITER)] == ["completed"]
    assert notices(run).count(unstaffed) == 1


async def test_enabling_the_coder_again_has_the_next_failing_run_judge_the_scenario() -> None:
    run = ScenarioSetRun(FakeStore())
    run.roles = UNSTAFFED
    await add_failing(run)
    [arbiter] = tasks_of(run, ARBITER)
    await run.judging.judge(ScenarioJudgement(1, "code", WORDS))
    run.board.finish(arbiter.id, "completed", SCENARIO.at)
    await fail_again(run, 3)
    run.roles = ROLES

    await fail_again(run, 4)

    assert [state.status for state in tasks_of(run, ARBITER)] == ["completed", "pending"]


async def test_a_code_verdict_past_the_fixes_holds_back_the_spare_arbiters() -> None:
    run = ScenarioSetRun(FakeStore())
    run.fallback_fixes = 1
    await add_failing(run)
    await judge_code(run)
    [fix] = tasks_of(run, CODER)
    run.board.finish(fix.id, "unverified", SCENARIO.at, "checks failed")
    await fail_again(run, 3)
    await judge_code(run)

    for runs in range(4, 8):
        await fail_again(run, runs)

    fix_capped = (
        f"S1 still fails after 1 fixes, so Orbit has stopped fixing it: {SCENARIO.sentence}"
    )
    assert len(tasks_of(run, ARBITER)) == 2
    assert notices(run).count(fix_capped) == 1
    assert not any("stopped judging" in notice for notice in notices(run))


async def test_one_scenario_past_both_caps_tells_the_owner_of_each_once() -> None:
    run = ScenarioSetRun(FakeStore())
    run.fallback_fixes = 0
    await add_failing(run)
    [first] = tasks_of(run, ARBITER)
    run.board.finish(first.id, "gave_up", SCENARIO.at, "gave up")
    await fail_again(run, 3)
    await judge_code(run)

    for runs in range(4, 7):
        await fail_again(run, runs)

    sentence = SCENARIO.sentence
    fix_capped = f"S1 still fails after 0 fixes, so Orbit has stopped fixing it: {sentence}"
    arbiters_capped = (
        f"S1 still fails after 2 arbiters, so Orbit has stopped judging it: {sentence}"
    )
    assert len(tasks_of(run, ARBITER)) == 2
    assert (notices(run).count(fix_capped), notices(run).count(arbiters_capped)) == (1, 1)


async def test_an_arbiter_queued_again_forgets_the_held_verdict_it_judges_afresh() -> None:
    run = ScenarioSetRun(FakeStore())
    run.roles = UNSTAFFED
    await add_failing(run)
    await judge_code(run)
    run.roles = ROLES
    await fail_again(run, 3)
    [_, second] = tasks_of(run, ARBITER)
    run.board.finish(second.id, "gave_up", SCENARIO.at, "gave up")
    run.roles = UNSTAFFED

    await fail_again(run, 4)

    assert [state.status for state in tasks_of(run, ARBITER)] == ["completed", "gave_up", "pending"]


async def test_a_failure_judged_code_twice_unstaffed_tells_the_owner_once() -> None:
    run = ScenarioSetRun(FakeStore())
    await hold_code(run)
    run.roles = ROLES
    await fail_again(run, 3)
    run.roles = UNSTAFFED

    await judge_code(run)

    assert len(tasks_of(run, ARBITER)) == 2
    assert notices(run).count(UNSTAFFED_NOTICE) == 1
