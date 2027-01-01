import pytest

from orbit.agent.domain.roles import Role
from orbit.agent.domain.scenario_judging import ScenarioJudgement
from orbit.agent.domain.scenarios import (
    ArbiterVerdict,
    ScenarioFiles,
    approve_scenario,
    wait_scenario,
)
from orbit.agent.domain.verification import StepFailed
from orbit.protocol import ARBITER, SCENARIO_WRITER, Notice, TaskState
from orbit.tracing import AttributeKey, SpanEventName
from tests.agent_fakes import ROLES, FakeStore
from tests.scenario_helpers import MARKER, SCENARIO, ScenarioSetRun

WRITTEN = ScenarioFiles(
    {"test_login.py": f"def test_login():\n    assert login(expired) == '{MARKER}'\n"},
    ("pytest",),
)
FAILED = StepFailed(f"E   AssertionError: {MARKER} was let in", 1)
WORDS = "The scenario expects an expired token to be let in; the spec says it is refused."
UNWRITTEN_NOTICE = (
    f"The arbiter found S1 wrong, and no scenario writer is enabled to repair it: {WORDS}"
)
JUDGING = "judging"

DISABLED: dict[str, Role] = {
    **ROLES,
    SCENARIO_WRITER: ROLES[SCENARIO_WRITER].model_copy(update={"enabled": False}),
}
ABSENT: dict[str, Role] = {name: role for name, role in ROLES.items() if name != SCENARIO_WRITER}
UNAVAILABLE = pytest.mark.parametrize("roles", [DISABLED, ABSENT], ids=["disabled", "absent"])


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


def count_unwritten(run: ScenarioSetRun[FakeStore]) -> int:
    told = [event.message for event in run.events if isinstance(event, Notice)]
    return told.count(UNWRITTEN_NOTICE)


async def judge(run: ScenarioSetRun[FakeStore], verdict: ArbiterVerdict = "scenario") -> str:
    [arbiter] = [state for state in tasks_of(run, ARBITER) if state.status == "pending"]
    with run.traced.telemetry.span(JUDGING):
        reply = await run.judging.judge(ScenarioJudgement(1, verdict, WORDS))
    run.board.finish(arbiter.id, "completed", SCENARIO.at)
    return reply.text


@UNAVAILABLE
async def test_a_scenario_verdict_with_no_writer_leaves_it_failing_and_tells_the_owner(
    roles: dict[str, Role],
) -> None:
    run = ScenarioSetRun(FakeStore())
    run.roles = roles
    await add_failing(run)

    reply = await judge(run)

    assert reply == "Judged S1: scenario."
    assert run.status(1) == "failing"
    assert tasks_of(run, SCENARIO_WRITER) == []
    assert count_unwritten(run) == 1


@UNAVAILABLE
async def test_a_held_dispute_queues_no_arbiter_nor_notice_on_later_failing_runs(
    roles: dict[str, Role],
) -> None:
    run = ScenarioSetRun(FakeStore())
    run.roles = roles
    await add_failing(run)
    await judge(run)

    for runs in range(3, 6):
        await fail_again(run, runs)

    assert [state.status for state in tasks_of(run, ARBITER)] == ["completed"]
    assert count_unwritten(run) == 1


async def test_enabling_the_writer_has_the_next_failing_run_judge_the_scenario_afresh() -> None:
    run = ScenarioSetRun(FakeStore())
    run.roles = DISABLED
    await add_failing(run)
    await judge(run)
    run.roles = ROLES

    await fail_again(run, 3)

    assert [state.status for state in tasks_of(run, ARBITER)] == ["completed", "pending"]


async def test_a_held_dispute_whose_failure_is_over_tells_the_owner_again_on_a_new_one() -> None:
    run = ScenarioSetRun(FakeStore())
    run.roles = DISABLED
    await add_failing(run)
    await judge(run)
    await run.scenarios.change(1, wait_scenario)

    await fail_again(run, 4)
    await judge(run)

    assert count_unwritten(run) == 2


async def test_the_skipped_dispute_is_recorded_on_the_judgements_span() -> None:
    run = ScenarioSetRun(FakeStore())
    run.roles = DISABLED
    await add_failing(run)

    await judge(run)

    [span] = run.traced.spans(JUDGING)
    [event] = [event for event in span.events if event.name == SpanEventName.SCENARIO_UNREPAIRED]
    assert (event.attributes or {}).get(AttributeKey.SCENARIO_ID) == 1


async def test_a_scenario_verdict_with_the_writer_enabled_disputes_and_queues_one_writer() -> None:
    run = ScenarioSetRun(FakeStore())
    await add_failing(run)

    await judge(run)

    assert run.status(1) == "disputed"
    assert len(tasks_of(run, SCENARIO_WRITER)) == 1
    assert count_unwritten(run) == 0
