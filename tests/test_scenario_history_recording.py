from collections.abc import Sequence
from dataclasses import replace
from datetime import timedelta

import pytest

from orbit.agent.application.ports import StorageFailed
from orbit.agent.domain.scenario_history import (
    ScenarioStep,
    build_step,
    take_step,
    take_step_if_changed,
)
from orbit.agent.domain.scenario_judging import NO_CODER_STOPPED, ScenarioJudgement
from orbit.agent.domain.scenario_writing import REPAIRS_STOPPED
from orbit.agent.domain.scenarios import (
    ArbiterVerdict,
    ScenarioFiles,
    ScenarioRefused,
    StoredScenario,
    UnrecordedRuns,
    approve_scenario,
)
from orbit.agent.domain.storage_halt import StorageErrorKind
from orbit.agent.domain.verification import StepFailed
from orbit.protocol import (
    ARBITER,
    CODER,
    OWNER_APPROVAL,
    SCENARIO_WRITER,
    STANDING_APPROVAL,
    ApproveScenarios,
    RetireScenarios,
    ScenarioChanged,
    TaskState,
)
from orbit.protocol.scenarios import STUCK_RUNS
from orbit.tracing import SpanEventName
from tests.agent_fakes import ROLES, START, FakeStore
from tests.attach_fakes import OPEN
from tests.attach_fakes import workspace as host_over
from tests.connection_helpers import joined, received, say
from tests.scenario_helpers import MARKER, SCENARIO, ScenarioSetRun
from tests.task_clocks import NOW
from tests.waiting import eventually

WRITTEN = ScenarioFiles({"test_login.py": f"assert login(expired) == '{MARKER}'\n"}, ("pytest",))
FAILED = StepFailed(f"E   AssertionError: {MARKER} was let in", 1)
WORDS = "An expired token's login is let in; the login should be refused."
QUESTION = "Should a token expire at midnight or a day after it's given?"
PROPOSED = ScenarioStep(SCENARIO.at, "proposed", None, SCENARIO.author)
HOSTED = replace(SCENARIO, session_id=OPEN)


def passed(count: int = 1) -> ScenarioStep:
    return ScenarioStep(NOW, "ran", None, None, count, "passed")


def unrecorded(reason: str) -> ScenarioStep:
    return ScenarioStep(NOW, "ran", None, reason, 1, "unrecorded")


FAILED_STEP = ScenarioStep(NOW, "ran", None, None, 1, "failed")


class StepsUnsaved(FakeStore):
    """A store that fails every write of steps alone, as a full disk would."""

    async def add_scenario_steps(self, scenario_id: int, steps: Sequence[ScenarioStep]) -> bool:
        raise StorageFailed("disk full", "orbit.db", "disk full", StorageErrorKind.UNKNOWN)


def history(store: FakeStore, scenario_id: int = 1) -> tuple[ScenarioStep, ...]:
    return store.scenario_steps.get(scenario_id, ())


def kinds(store: FakeStore, scenario_id: int = 1) -> list[tuple[str, str | None, str | None]]:
    return [(step.kind, step.task_id, step.words) for step in history(store, scenario_id)]


async def run_once(run: ScenarioSetRun[FakeStore], runs: int = 1) -> None:
    """Fire the scenarios and wait for ``runs`` more runs to end, as a first failure's
    confirmation follows it."""
    ended = len(run.exits())
    run.runs.fire("scenarios")
    await run.ended(ended + runs)


async def add_approved(run: ScenarioSetRun[FakeStore]) -> int:
    scenario_id = await run.add(SCENARIO, WRITTEN)
    await run.scenarios.change(scenario_id, approve_scenario)
    return scenario_id


async def fail_confirmed(run: ScenarioSetRun[FakeStore]) -> None:
    run.outcomes = {"S1": FAILED}
    await run_once(run, 2)


async def judge(run: ScenarioSetRun[FakeStore], verdict: ArbiterVerdict, words: str) -> None:
    await run.judging.judge(ScenarioJudgement(1, verdict, words))


def tasks_of(run: ScenarioSetRun[FakeStore], role: str) -> list[TaskState]:
    return [state for state in run.board.tasks if state.task.role == role]


async def test_a_pass_records_a_ran_passed_step_at_the_runs_time() -> None:
    store = FakeStore()
    run = ScenarioSetRun(store)
    await run.add(SCENARIO, WRITTEN)

    await run_once(run)

    assert history(store) == (PROPOSED, passed())


async def test_three_passes_in_a_row_leave_one_step_counting_three_at_the_last_time() -> None:
    store = FakeStore()
    run = ScenarioSetRun(store)
    run.tick = timedelta(minutes=1)
    await run.add(SCENARIO, WRITTEN)

    for _ in range(3):
        await run_once(run)

    assert history(store) == (PROPOSED, replace(passed(3), at=run.now - run.tick))


async def test_a_pass_that_leaves_the_state_as_it_was_records_its_step_publishing_nothing() -> None:
    store = FakeStore()
    run = ScenarioSetRun(store)
    await run.add(SCENARIO, WRITTEN)
    await run_once(run)
    published = len(run.changes())

    await run_once(run)

    assert run.changes()[published:] == []
    assert history(store) == (PROPOSED, passed(2))


async def test_a_confirmed_failure_records_ran_failed_after_the_unconfirmed_run() -> None:
    store = FakeStore()
    run = ScenarioSetRun(store)
    await run.add(SCENARIO, WRITTEN)

    await fail_confirmed(run)

    assert history(store) == (PROPOSED, unrecorded("unconfirmed"), FAILED_STEP)


async def test_a_run_whose_commands_stay_unread_records_one_unsent_step_counting_each() -> None:
    store = FakeStore()
    run = ScenarioSetRun(store)
    scenario_id = await run.add(SCENARIO, WRITTEN)
    store.scenario_read_failure = "database is locked"

    assert run.runs.fire("scenarios") is True
    await eventually(lambda: run.counted(scenario_id) == UnrecordedRuns(STUCK_RUNS, NOW, "unsent"))

    assert history(store, scenario_id) == (
        PROPOSED,
        replace(unrecorded("unsent"), count=STUCK_RUNS),
    )


async def test_a_failure_between_passes_starts_a_new_step() -> None:
    store = FakeStore()
    run = ScenarioSetRun(store)
    await run.add(SCENARIO, WRITTEN)
    await run_once(run)
    await fail_confirmed(run)

    run.outcomes = {}
    await run_once(run)

    assert history(store) == (
        PROPOSED,
        passed(),
        unrecorded("unconfirmed"),
        FAILED_STEP,
        passed(),
    )


async def test_a_run_of_three_scenarios_records_every_step_in_one_store_call() -> None:
    store = FakeStore()
    run = ScenarioSetRun(store)
    for _ in range(3):
        await run.add(SCENARIO, WRITTEN)
    writes = len(store.scenario_state_writes)

    await run_once(run)

    assert len(store.scenario_state_writes) == writes + 1
    assert [history(store, scenario_id)[-1] for scenario_id in (1, 2, 3)] == [passed()] * 3


async def test_a_history_never_holds_the_tests_files_or_output() -> None:
    store = FakeStore()
    run = ScenarioSetRun(store)
    await add_approved(run)
    await fail_confirmed(run)
    await judge(run, "code", WORDS)

    assert MARKER not in repr(store.scenario_steps)
    assert MARKER in repr(store.scenario_outputs[1].output)


async def test_a_verdict_of_wrong_code_records_judged_then_the_fix_queued_with_its_task() -> None:
    store = FakeStore()
    run = ScenarioSetRun(store)
    await add_approved(run)
    await fail_confirmed(run)

    await judge(run, "code", WORDS)

    [fix] = tasks_of(run, CODER)
    assert kinds(store)[-2:] == [("judged", None, f"code: {WORDS}"), ("fix_queued", fix.id, None)]


async def test_a_fix_queued_whose_step_cant_be_saved_stays_queued_noting_it_unsaved() -> None:
    store = StepsUnsaved()
    run = ScenarioSetRun[FakeStore](store)
    await add_approved(run)
    await fail_confirmed(run)

    with run.traced.telemetry.span("judging"):
        await judge(run, "code", WORDS)

    [fix] = tasks_of(run, CODER)
    [span] = run.traced.spans("judging")
    assert fix.status == "pending"
    assert kinds(store)[-1] == ("judged", None, f"code: {WORDS}")
    assert [event.name for event in span.events] == [SpanEventName.SCENARIO_UNSAVED]


async def test_an_unclear_verdict_records_judged_and_asked_and_the_answer_answered() -> None:
    store = FakeStore()
    run = ScenarioSetRun(store)
    await add_approved(run)
    await fail_confirmed(run)

    await judge(run, "unclear", QUESTION)
    await run.judging.answer(1, "Midnight.", ROLES[ARBITER])

    assert kinds(store)[-3:] == [
        ("judged", None, f"unclear: {QUESTION}"),
        ("asked", None, QUESTION),
        ("answered", None, "Midnight."),
    ]


async def test_a_disputed_scenario_records_the_rewrite_queued_with_the_writers_task() -> None:
    store = FakeStore()
    run = ScenarioSetRun(store)
    await add_approved(run)
    await fail_confirmed(run)

    await judge(run, "scenario", WORDS)

    [writer] = tasks_of(run, SCENARIO_WRITER)
    assert kinds(store)[-2:] == [
        ("judged", None, f"scenario: {WORDS}"),
        ("rewrite_queued", writer.id, None),
    ]


async def test_a_fix_no_coder_can_make_records_the_stop_once() -> None:
    store = FakeStore()
    run = ScenarioSetRun(store)
    run.roles = {**ROLES, CODER: ROLES[CODER].model_copy(update={"enabled": False})}
    await add_approved(run)
    await fail_confirmed(run)

    await judge(run, "code", WORDS)
    await judge(run, "code", WORDS)

    stops = [step for step in history(store) if step.kind == "stopped"]
    assert [(step.words, step.count) for step in stops] == [(NO_CODER_STOPPED, 1)]


async def test_a_failed_save_writes_neither_the_change_nor_its_step() -> None:
    store = FakeStore()
    run = ScenarioSetRun(store)
    scenario_id = await run.add(SCENARIO, WRITTEN)
    before = history(store)
    store.scenario_failure = "disk full"
    step = build_step(NOW, "approved", words="owner")

    def approve(stored: StoredScenario) -> StoredScenario | ScenarioRefused:
        return take_step_if_changed(stored, approve_scenario(stored), step)

    with pytest.raises(StorageFailed):
        await run.scenarios.change(scenario_id, approve)

    assert store.scenarios[scenario_id].approval == "draft"
    assert history(store) == before
    assert [c for c in run.changes() if c.approval == "approved"] == []


async def test_a_change_taking_a_step_alone_saves_the_step_publishing_and_telling_nothing() -> None:
    store = FakeStore()
    run = ScenarioSetRun(store)
    scenario_id = await run.add(SCENARIO, WRITTEN)
    told: list[StoredScenario] = []
    run.scenarios.changed = told.append
    published = len(run.changes())
    step = build_step(NOW, "answered", words="Midnight.")

    kept = await run.scenarios.change(scenario_id, lambda stored: take_step(stored, step))

    assert kept == run.scenarios.find(scenario_id)
    assert (run.changes()[published:], told) == ([], [])
    assert history(store)[-1] == step


async def test_steps_for_a_scenario_the_session_doesnt_hold_are_left_unsaved() -> None:
    store = StepsUnsaved()
    run = ScenarioSetRun[FakeStore](store)

    await run.scenarios.add_steps(9, (build_step(NOW, "fix_queued", task_id="4"),))

    assert store.scenario_steps == {}


async def test_approving_records_who_approved_at_the_commands_time() -> None:
    store = FakeStore()
    host = host_over(store)
    await host.scenarios.add(HOSTED)
    await host.scenarios.add(HOSTED)
    connection = await joined(host, "owner", read=True)
    await say(connection, "standing", ApproveScenarios(scenario_ids=(1,), standing=True))
    await received(connection)
    await say(connection, "owner", ApproveScenarios(scenario_ids=(2,)))
    await received(connection)
    await host.close()

    assert [kinds(store, scenario_id)[-1] for scenario_id in (1, 2)] == [
        ("approved", None, STANDING_APPROVAL),
        ("approved", None, OWNER_APPROVAL),
    ]
    assert history(store)[-1].at > START


async def test_retiring_records_a_retired_step() -> None:
    store = FakeStore()
    host = host_over(store)
    await host.scenarios.add(HOSTED)
    connection = await joined(host, "owner", read=True)
    await say(connection, "retire", RetireScenarios(scenario_ids=(1,)))
    await received(connection)
    await host.close()

    assert kinds(store) == [("proposed", None, SCENARIO.author), ("retired", None, None)]


async def test_a_hosts_disputed_scenario_records_its_rewrite_queued_with_the_writers_task() -> None:
    store = FakeStore()
    host = host_over(store)
    await host.scenarios.add(replace(HOSTED, approval="approved", status="failing"))

    await host._judging.judge(ScenarioJudgement(1, "scenario", WORDS))
    writers = [state for state in host._board.tasks if state.task.role == SCENARIO_WRITER]
    await host.close()

    [writer] = writers
    assert kinds(store)[-1] == ("rewrite_queued", writer.id, None)


async def test_a_hosts_scenario_past_its_rewrites_records_the_repairs_stop() -> None:
    store = FakeStore()
    host = host_over(store)
    capped = replace(HOSTED, approval="approved", status="failing", write_attempts=3)
    await host.scenarios.add(capped)

    await host._judging.judge(ScenarioJudgement(1, "scenario", WORDS))
    await host.close()

    assert kinds(store)[-1] == ("stopped", None, REPAIRS_STOPPED)


async def test_a_change_returns_and_publishes_the_state_alone() -> None:
    store = FakeStore()
    run = ScenarioSetRun(store)
    scenario_id = await run.add(SCENARIO, WRITTEN)
    step = build_step(NOW, "approved", words="owner")

    changed = await run.scenarios.change(
        scenario_id, lambda stored: take_step_if_changed(stored, approve_scenario(stored), step)
    )

    assert type(changed) is StoredScenario
    assert type(run.scenarios.find(scenario_id)) is StoredScenario
    assert isinstance(run.changes()[-1], ScenarioChanged)
    assert history(store)[-1] == step
