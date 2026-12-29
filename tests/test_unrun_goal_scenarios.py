from dataclasses import replace

import pytest

from orbit.agent.domain.autopilot import (
    Goal,
    ScenarioFacts,
    StopAuto,
    decide_idle,
    find_stuck_scenarios,
)
from orbit.agent.domain.scenario_runs import (
    ScenarioVerdict,
    ScenarioVersion,
    UnfinishedRun,
    UnfinishedVerdict,
    drop_unfinished_runs,
    find_unfinished_runs,
    note_unfinished_run,
)
from orbit.agent.domain.scenarios import WRITTEN_SCENARIO, ScenarioStatus, StoredScenario
from orbit.protocol import (
    APPROVED_SCENARIO,
    ARBITER,
    CODER,
    SCENARIO_FIX_ORIGIN,
    SCENARIO_ORIGIN,
    SCENARIO_WRITER,
    TaskSpec,
    TaskState,
    TaskStatus,
)
from tests.scenario_helpers import SCENARIO

KILLED = "had its run killed, with no run going or due"

UNPREPARED = "couldn't have its run prepared, with no run going or due"

DONE = Goal(finished=1, summary="Built.", delivered=("1",))


def task(task_id: str, status: TaskStatus = "completed") -> TaskState:
    return TaskState(id=task_id, task=TaskSpec(prompt=f"Task {task_id}\n\nDo it."), status=status)


def side_task(prompt: str, role: str, origin: str, status: TaskStatus) -> TaskState:
    spec = TaskSpec(prompt=prompt, role=role)
    return TaskState(id="9", task=spec, status=status, origin=origin)


def writer(status: TaskStatus) -> TaskState:
    return side_task(
        "Write the hidden scenarios of phase 2", SCENARIO_WRITER, SCENARIO_ORIGIN, status
    )


def approved(status: ScenarioStatus = "waiting", fix_attempts: int = 1) -> StoredScenario:
    scenario = replace(
        SCENARIO,
        approval=APPROVED_SCENARIO,
        status=status,
        writing=WRITTEN_SCENARIO,
        needs=("1",),
        fix_attempts=fix_attempts,
    )
    return StoredScenario(1, scenario)


def version(stored: StoredScenario) -> ScenarioVersion:
    scenario = stored.scenario
    return ScenarioVersion(
        scenario.write_attempts, scenario.title, scenario.sentence, ("pytest",), 7
    )


@pytest.mark.parametrize(("verdict", "reason"), [("killed", KILLED), ("unprepared", UNPREPARED)])
def test_a_done_goals_scenario_whose_last_run_came_out_unfinished_stops_auto_naming_why(
    verdict: UnfinishedVerdict, reason: str
) -> None:
    facts = ScenarioFacts((approved(),), 3, frozenset(), {1: verdict})
    decision = decide_idle(DONE, [task("1")], held=facts)
    assert isinstance(decision, StopAuto)
    assert decision.outcome == "scenarios_stuck"
    assert decision.stuck == f"S1 ({SCENARIO.title}) {reason}"


def test_a_scenario_a_run_is_going_or_due_for_holds_the_goal_open_despite_its_last_run() -> None:
    facts = ScenarioFacts((approved(),), 3, frozenset({1}), {1: "killed"})
    assert decide_idle(DONE, [task("1")], held=facts) is None


@pytest.mark.parametrize("status", ["waiting", "failing"])
def test_a_scenario_without_a_run_whose_last_run_finished_isnt_stuck_with_nothing_unsettled(
    status: ScenarioStatus,
) -> None:
    facts = ScenarioFacts((approved(status, fix_attempts=0),), 3)
    assert decide_idle(DONE, [task("1")], held=facts) is None


def test_a_scenario_without_a_run_isnt_stuck_while_an_ordinary_task_is_pending() -> None:
    assert find_stuck_scenarios([approved()], [task("2", "pending")], 3, ()) == ()


@pytest.mark.parametrize(
    "going",
    [
        writer("pending"),
        writer("running"),
        side_task("Repair hidden scenario S1: A", SCENARIO_WRITER, SCENARIO_ORIGIN, "pending"),
        side_task("Judge hidden scenario S1: A", ARBITER, SCENARIO_ORIGIN, "pending"),
        side_task("Make S1's behaviour hold: A", CODER, SCENARIO_FIX_ORIGIN, "running"),
    ],
)
def test_an_unfinished_run_isnt_stuck_while_a_task_is_going_for_its_scenario(
    going: TaskState,
) -> None:
    assert find_stuck_scenarios([approved()], [going], 3, (), {1: "killed"}) == ()


def test_an_unfinished_run_is_stuck_once_the_writer_settled() -> None:
    found = find_stuck_scenarios([approved()], [writer("completed")], 3, (), {1: "unprepared"})
    assert found == ((1, UNPREPARED),)


@pytest.mark.parametrize("verdict", ["killed", "unprepared"])
def test_a_killed_or_unprepared_step_notes_its_run_unfinished(verdict: UnfinishedVerdict) -> None:
    stored = approved()
    runs = note_unfinished_run({}, stored, verdict, version(stored))
    assert runs == {1: UnfinishedRun(verdict, "waiting", version(stored))}
    assert find_unfinished_runs(runs, [stored]) == {1: verdict}


@pytest.mark.parametrize("verdict", ["passed", "failed", "unstarted"])
def test_any_other_verdict_drops_the_note(verdict: ScenarioVerdict) -> None:
    stored = approved()
    runs = note_unfinished_run({}, stored, "killed", version(stored))
    assert note_unfinished_run(runs, stored, verdict, version(stored)) == {}


def test_a_step_of_an_older_version_or_of_a_settled_scenario_notes_nothing() -> None:
    stored = approved()
    older = replace(version(stored), write_attempts=stored.scenario.write_attempts - 1)
    retired = StoredScenario(1, replace(stored.scenario, status="retired"))
    assert note_unfinished_run({}, stored, "killed", older) == {}
    assert note_unfinished_run({}, retired, "killed", version(retired)) == {}


def test_a_note_lapses_once_its_scenarios_status_or_version_changes() -> None:
    stored = approved()
    runs = note_unfinished_run({}, stored, "killed", version(stored))
    failing = StoredScenario(1, replace(stored.scenario, status="failing"))
    rewritten = StoredScenario(1, replace(stored.scenario, write_attempts=2))
    assert find_unfinished_runs(runs, [failing]) == {}
    assert find_unfinished_runs(runs, [rewritten]) == {}
    assert find_unfinished_runs(runs, []) == {}


def test_dropping_a_scenarios_note_keeps_the_others() -> None:
    first, second = approved(), StoredScenario(2, approved().scenario)
    runs = {
        **note_unfinished_run({}, first, "killed", version(first)),
        **note_unfinished_run({}, second, "unprepared", version(second)),
    }
    assert drop_unfinished_runs(runs, [1]) == {
        2: UnfinishedRun("unprepared", "waiting", version(second))
    }
