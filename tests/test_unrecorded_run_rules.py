from dataclasses import replace
from datetime import timedelta

import pytest

from orbit.agent.domain.proofs import ALREADY_FIXED
from orbit.agent.domain.scenario_runs import (
    Confirm,
    Ignore,
    Record,
    Repair,
    RunNext,
    RunVerdict,
    ScenarioVersion,
    ask_retried_versions,
    count_unsent_run,
    find_blocking_need,
    find_unrecorded_reason,
    is_retried_run,
    list_retried_scenarios,
    record_or_count_version,
)
from orbit.agent.domain.scenarios import (
    WRITTEN_SCENARIO,
    ScenarioStatus,
    ScenarioWriting,
    StoredScenario,
    UnrecordedRunReason,
    UnrecordedRuns,
)
from orbit.protocol import TaskSpec, TaskState, TaskStatus
from orbit.protocol.scenarios import STUCK_RUNS
from tests.scenario_helpers import SCENARIO
from tests.task_clocks import NOW


def task(task_id: str, status: TaskStatus, **fields: str) -> TaskState:
    state = TaskState(id=task_id, task=TaskSpec(prompt=f"Task {task_id}"), status=status)
    return state.model_copy(update=fields)


def needing(*needs: str) -> StoredScenario:
    return StoredScenario(1, replace(SCENARIO, needs=needs))


def on_board(*tasks: TaskState) -> dict[str, TaskState]:
    return {state.id: state for state in tasks}


@pytest.mark.parametrize(
    "ended",
    [
        task("1", "gave_up"),
        task("1", "error"),
        task("1", "cancelled"),
        task("1", "unverified"),
        task("1", "completed"),
    ],
    ids=["gave up", "error", "cancelled", "unverified", "completed with nothing landed"],
)
def test_a_need_that_ended_without_landing_blocks_its_scenario(ended: TaskState) -> None:
    assert find_blocking_need(needing("1"), on_board(ended)) == "1"


@pytest.mark.parametrize(
    "state",
    [
        task("1", "completed", commit="abc123"),
        task("1", "completed", reason=ALREADY_FIXED),
        task("1", "completed", landed_fix="7"),
        task("1", "running"),
        task("1", "pending"),
        task("1", "draft"),
    ],
    ids=["landed", "already fixed", "landed through a fix", "running", "pending", "draft"],
)
def test_a_need_landed_or_still_going_blocks_nothing(state: TaskState) -> None:
    assert find_blocking_need(needing("1"), on_board(state)) is None


def test_a_need_removed_from_the_board_is_set_aside() -> None:
    assert find_blocking_need(needing("9", "1"), on_board(task("1", "running"))) is None


def test_the_first_need_that_didnt_land_is_named() -> None:
    board = on_board(task("1", "completed", commit="a"), task("2", "gave_up"), task("3", "error"))
    assert find_blocking_need(needing("1", "2", "3"), board) == "2"


def runnable(
    status: ScenarioStatus = "waiting",
    writing: ScenarioWriting = WRITTEN_SCENARIO,
    unrecorded: UnrecordedRuns | None = None,
) -> StoredScenario:
    scenario = replace(SCENARIO, status=status, writing=writing, unrecorded=unrecorded)
    return StoredScenario(1, scenario)


def version_of(stored: StoredScenario) -> ScenarioVersion:
    scenario = stored.scenario
    return ScenarioVersion(
        scenario.write_attempts, scenario.title, scenario.sentence, ("pytest",), 7
    )


@pytest.mark.parametrize(
    ("verdict", "next_step", "reason"),
    [
        ("failed", Confirm(), "unconfirmed"),
        ("unstarted", Repair(), "unstarted"),
        ("unstarted", Ignore(), "unstarted"),
        ("killed", Ignore(), "killed"),
        ("unprepared", Ignore(), "unprepared"),
        ("passed", Record("passed"), None),
        ("failed", Record("failed"), None),
    ],
)
def test_each_step_without_a_result_is_counted_for_why(
    verdict: RunVerdict, next_step: RunNext, reason: UnrecordedRunReason | None
) -> None:
    stored = runnable()
    assert find_unrecorded_reason(stored, version_of(stored), verdict, next_step) == reason


@pytest.mark.parametrize("next_step", [Confirm(), Repair(), Ignore()])
def test_a_step_of_a_version_since_changed_is_counted_as_changed(next_step: RunNext) -> None:
    stored = runnable()
    older = replace(version_of(stored), title="An older title")
    assert find_unrecorded_reason(stored, older, "killed", next_step) == "changed"


@pytest.mark.parametrize(
    "stored",
    [runnable("retired"), runnable("disputed"), runnable(writing="unwritten")],
    ids=["retired", "disputed", "unwritten"],
)
def test_a_step_of_a_scenario_no_step_may_run_counts_nothing(stored: StoredScenario) -> None:
    assert find_unrecorded_reason(stored, version_of(stored), "killed", Ignore()) is None


def counted(count: int, reason: UnrecordedRunReason) -> UnrecordedRuns:
    return UnrecordedRuns(count, NOW, reason)


@pytest.mark.parametrize("reason", ["killed", "unprepared", "unsent"])
def test_a_killed_unprepared_or_unsent_run_below_stuck_runs_runs_again(
    reason: UnrecordedRunReason,
) -> None:
    assert is_retried_run(runnable(unrecorded=counted(STUCK_RUNS - 1, reason)))


@pytest.mark.parametrize(
    "stored",
    [
        runnable(unrecorded=counted(STUCK_RUNS, "killed")),
        runnable(unrecorded=counted(1, "unconfirmed")),
        runnable(unrecorded=counted(1, "changed")),
        runnable(unrecorded=counted(1, "unsaved")),
        runnable(unrecorded=counted(1, "unstarted")),
        runnable("disputed", unrecorded=counted(1, "killed")),
        runnable(),
    ],
    ids=["at stuck runs", "unconfirmed", "changed", "unsaved", "unstarted", "disputed", "none"],
)
def test_no_other_run_without_a_result_runs_again(stored: StoredScenario) -> None:
    assert not is_retried_run(stored)


def test_only_retried_scenarios_no_run_holds_are_listed_to_run_again() -> None:
    killed = runnable(unrecorded=counted(1, "killed"))
    held = StoredScenario(2, killed.scenario)
    stuck = StoredScenario(3, replace(killed.scenario, unrecorded=counted(STUCK_RUNS, "killed")))
    assert list_retried_scenarios([killed, held, stuck, runnable()], {2}) == (killed,)


def test_an_unsent_run_is_counted_after_the_runs_before_it() -> None:
    stored = runnable(unrecorded=counted(1, "killed"))
    later = NOW + timedelta(minutes=5)
    assert count_unsent_run(stored, later).scenario.unrecorded == counted(2, "unsent")


def test_an_unsent_run_of_a_scenario_no_step_may_run_counts_nothing() -> None:
    stored = runnable("disputed", unrecorded=counted(1, "killed"))
    assert count_unsent_run(stored, NOW) == stored


def test_a_retried_scenario_is_asked_again_the_version_last_asked_while_it_still_is() -> None:
    stored = runnable()
    asked = version_of(stored)
    rewritten = StoredScenario(2, replace(stored.scenario, write_attempts=1))
    older = replace(version_of(rewritten), write_attempts=0, seed=3)
    versions = {1: (replace(asked, seed=2), asked), 2: (older,)}
    assert ask_retried_versions(versions, [stored, rewritten, StoredScenario(3, SCENARIO)]) == {
        1: asked
    }


def test_a_result_of_the_version_fired_is_recorded_clearing_the_count() -> None:
    stored = runnable(unrecorded=counted(2, "killed"))
    recorded = record_or_count_version(stored, version_of(stored), "passed", NOW)
    assert (recorded.scenario.status, recorded.scenario.unrecorded) == ("passing", None)


def test_a_result_of_a_version_since_changed_is_counted_as_changed_keeping_the_status() -> None:
    stored = runnable(unrecorded=counted(1, "unconfirmed"))
    older = replace(version_of(stored), write_attempts=stored.scenario.write_attempts - 1)
    later = NOW + timedelta(minutes=5)
    after = record_or_count_version(stored, older, "failed", later)
    assert after == replace(
        stored, scenario=replace(stored.scenario, unrecorded=counted(2, "changed"))
    )
