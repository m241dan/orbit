from dataclasses import replace
from datetime import UTC, datetime

import pytest

from orbit.agent.domain.scenario_runs import (
    MAX_HELD_FIRES,
    FiredRun,
    HeardFire,
    ScenarioUnrecorded,
    ScenarioVersion,
    add_fire,
    build_scenario_set,
    can_run_scenario,
    capture_version,
    capture_versions,
    find_ready_scenarios,
    find_step_version,
    is_same_state,
    is_same_version,
    list_landed_tasks,
    list_removed_needs,
    list_unrun_scenarios,
    read_scenario_verdicts,
    record_scenario_version,
    take_heard_fire,
)
from orbit.agent.domain.scenarios import (
    LoadedScenario,
    Scenario,
    ScenarioCommand,
    ScenarioFiles,
    ScenarioStatus,
    StoredScenario,
)
from orbit.agent.domain.verification import (
    SCENARIO_SET,
    CheckSet,
    StepVerdict,
    VerificationStep,
)
from orbit.protocol import WRITER_SCENARIO_AUTHOR, TaskSpec, TaskState, TaskStatus
from orbit.protocol.scenarios import parse_scenario_name

SCENARIO = Scenario(
    session_id="s1",
    title="A late login is refused",
    sentence="Given an expired token, when a user logs in, then the login is refused.",
    interface="the login endpoint",
    needs=("3", "4"),
    author=WRITER_SCENARIO_AUTHOR,
    at=datetime(2026, 12, 27, 9, 30, tzinfo=UTC),
    writing="written",
)
WRITTEN = ScenarioFiles(
    {"test_login.py": "def test_login(): ...\n"}, ("pytest", ".orbit-hidden/test_login.py")
)


def ready(scenario: Scenario, landed: tuple[str, ...], removed: tuple[str, ...] = ()) -> bool:
    return find_ready_scenarios((StoredScenario(7, scenario),), landed, removed) != ()


@pytest.mark.parametrize(
    ("scenario", "landed", "removed", "is_ready"),
    [
        (SCENARIO, ("3",), (), False),
        (SCENARIO, ("3", "4"), (), True),
        (replace(SCENARIO, writing="unwritten"), ("3", "4"), (), False),
        (replace(SCENARIO, status="disputed"), ("3", "4"), (), False),
        (replace(SCENARIO, status="retired"), ("3", "4"), (), False),
        (replace(SCENARIO, status="failing"), ("3", "4"), (), True),
        (replace(SCENARIO, approval="approved"), ("3", "4"), (), True),
        (SCENARIO, ("4",), ("3",), True),
        (SCENARIO, (), ("3", "4"), False),
        (replace(SCENARIO, needs=()), (), (), False),
    ],
    ids=[
        "one need landed of two",
        "both landed",
        "unwritten",
        "disputed",
        "retired",
        "failing",
        "approved",
        "one removed and the other landed",
        "all needs removed",
        "no needs",
    ],
)
def test_a_scenario_is_ready_once_it_is_written_and_its_needs_left_have_landed(
    scenario: Scenario, landed: tuple[str, ...], removed: tuple[str, ...], is_ready: bool
) -> None:
    assert ready(scenario, landed, removed) is is_ready


def test_ready_scenarios_keep_their_order() -> None:
    held = tuple(StoredScenario(n, SCENARIO) for n in (2, 1, 5))
    unready = StoredScenario(4, replace(SCENARIO, writing="unwritten"))

    found = find_ready_scenarios((*held, unready), ("3", "4"), ())

    assert [stored.id for stored in found] == [2, 1, 5]


def task(task_id: str, status: TaskStatus, commit: str | None = None) -> TaskState:
    spec = TaskSpec(prompt="Do it.")
    return TaskState(id=task_id, task=spec, status=status, commit=commit)


def test_landed_tasks_are_those_completed_with_a_commit() -> None:
    tasks = (
        task("1", "completed", "abc123"),
        task("2", "completed"),
        task("3", "running"),
        task("4", "gave_up", "def456"),
    )
    assert list_landed_tasks(tasks) == {"1"}


def test_the_needs_naming_no_task_on_the_board_were_removed() -> None:
    held = (StoredScenario(1, SCENARIO), StoredScenario(2, replace(SCENARIO, needs=("5",))))
    assert list_removed_needs(held, (task("3", "pending"),)) == {"4", "5"}


def test_the_scenario_set_is_hidden_and_reports_with_a_step_per_scenario() -> None:
    other = replace(WRITTEN, command=("pytest", ".orbit-hidden/test_other.py"))

    built = build_scenario_set(
        (
            ScenarioCommand(StoredScenario(1, SCENARIO), WRITTEN.command),
            ScenarioCommand(StoredScenario(12, SCENARIO), other.command),
        )
    )

    assert built == CheckSet(
        "scenarios",
        (
            VerificationStep("S1", WRITTEN.command, SCENARIO_SET),
            VerificationStep("S12", other.command, SCENARIO_SET),
        ),
        "reports",
        "hidden",
    )


def test_only_passed_and_failed_steps_give_a_scenario_result() -> None:
    verdicts: tuple[tuple[str, StepVerdict], ...] = (
        ("S1", "passed"),
        ("S2", "failed"),
        ("S3", "killed"),
        ("S4", "unstarted"),
        ("setup", "failed"),
    )
    assert read_scenario_verdicts(verdicts) == ((1, "passed"), (2, "failed"))
    assert list_unrun_scenarios(verdicts) == ((3, "killed"), (4, "unstarted"))


@pytest.mark.parametrize(
    ("name", "scenario_id"),
    [("S1", 1), ("S42", 42), ("S", None), ("1", None), ("Sx", None), ("S٣", None), ("T1", None)],
)
def test_a_scenario_step_name_gives_back_its_id(name: str, scenario_id: int | None) -> None:
    assert parse_scenario_name(name) == scenario_id


STATUSES: tuple[ScenarioStatus, ...] = ("waiting", "failing", "passing")


@pytest.mark.parametrize("status", STATUSES)
def test_an_unsettled_scenario_of_any_status_runs(status: ScenarioStatus) -> None:
    assert ready(replace(SCENARIO, status=status), ("3", "4"))


@pytest.mark.parametrize(
    ("stored", "can_run"),
    [
        (StoredScenario(7, SCENARIO), True),
        (StoredScenario(7, replace(SCENARIO, status="failing")), True),
        (StoredScenario(7, replace(SCENARIO, status="passing")), True),
        (StoredScenario(7, replace(SCENARIO, status="disputed")), False),
        (StoredScenario(7, replace(SCENARIO, status="retired")), False),
        (StoredScenario(7, replace(SCENARIO, writing="unwritten")), False),
        (None, False),
    ],
    ids=["waiting", "failing", "passing", "disputed", "retired", "unwritten", "none"],
)
def test_a_step_may_run_a_scenario_only_while_it_is_unsettled_and_written(
    stored: StoredScenario | None, can_run: bool
) -> None:
    assert can_run_scenario(stored) is can_run


FIRED = LoadedScenario(StoredScenario(7, SCENARIO), WRITTEN)
FIRED_COMMAND = ScenarioCommand(FIRED.stored, WRITTEN.command)


def rewrite(scenario: Scenario, command: tuple[str, ...] = WRITTEN.command) -> LoadedScenario:
    return LoadedScenario(StoredScenario(7, scenario), replace(WRITTEN, command=command))


@pytest.mark.parametrize(
    ("loaded", "is_same"),
    [
        (FIRED, True),
        (rewrite(replace(SCENARIO, write_attempts=1)), False),
        (rewrite(replace(SCENARIO, title="An early login is refused")), False),
        (rewrite(replace(SCENARIO, sentence="Given a token, then it's refused.")), False),
        (rewrite(SCENARIO, ("pytest",)), False),
        (rewrite(replace(SCENARIO, status="passing")), True),
        (rewrite(replace(SCENARIO, approval="approved")), True),
        (LoadedScenario(StoredScenario(7, SCENARIO), replace(WRITTEN, files={})), True),
    ],
    ids=[
        "unchanged",
        "write attempts",
        "title",
        "sentence",
        "command",
        "status alone",
        "approval alone",
        "files alone",
    ],
)
def test_a_scenario_is_the_version_fired_until_its_writes_title_sentence_or_command_change(
    loaded: LoadedScenario, is_same: bool
) -> None:
    assert is_same_version(capture_version(FIRED_COMMAND), loaded) is is_same


def test_a_fired_versions_repr_leaves_out_its_command() -> None:
    assert WRITTEN.command[1] not in repr(capture_version(FIRED_COMMAND))


def test_the_versions_fired_are_keyed_by_step_name() -> None:
    other = ScenarioCommand(StoredScenario(9, SCENARIO), WRITTEN.command)

    assert capture_versions((FIRED_COMMAND, other)) == {
        "S7": capture_version(FIRED_COMMAND),
        "S9": capture_version(other),
    }


@pytest.mark.parametrize(
    ("scenario", "is_same"),
    [
        (SCENARIO, True),
        (replace(SCENARIO, write_attempts=1), False),
        (replace(SCENARIO, title="An early login is refused"), False),
        (replace(SCENARIO, sentence="Given a token, then it's refused."), False),
        (replace(SCENARIO, status="passing"), True),
        (replace(SCENARIO, approval="approved"), True),
    ],
    ids=["unchanged", "write attempts", "title", "sentence", "status alone", "approval alone"],
)
def test_a_scenarios_state_is_the_version_fired_until_its_writes_title_or_sentence_change(
    scenario: Scenario, is_same: bool
) -> None:
    assert is_same_state(capture_version(FIRED_COMMAND), StoredScenario(7, scenario)) is is_same


def test_a_verdict_is_recorded_on_the_version_fired_and_left_changed_on_another() -> None:
    fired = capture_version(FIRED_COMMAND)
    rewritten = StoredScenario(7, replace(SCENARIO, write_attempts=2))

    recorded = record_scenario_version(FIRED.stored, fired, "passed")
    assert isinstance(recorded, StoredScenario) and recorded.scenario.status == "passing"
    assert record_scenario_version(rewritten, fired, "passed") == ScenarioUnrecorded("changed")


def fire_of(title: str, *names: str) -> FiredRun:
    steps = tuple(VerificationStep(name, ("pytest",), SCENARIO_SET) for name in names)
    return FiredRun(steps, {name: ScenarioVersion(1, title, "", ("pytest",)) for name in names})


FIRST, SECOND, THIRD = fire_of("first", "S1"), fire_of("second", "S1", "S2"), fire_of("third", "S2")


@pytest.mark.parametrize(
    ("held", "going", "kept"),
    [
        ((), None, (THIRD,)),
        ((FIRST, SECOND), None, (THIRD,)),
        ((FIRST, SECOND), FIRST.steps, (FIRST, THIRD)),
        ((FIRST, SECOND), SECOND.steps, (SECOND, THIRD)),
        ((FIRST,), fire_of("first", "S1").steps, (THIRD,)),
    ],
    ids=[
        "none held",
        "none going drops every fire none took",
        "the run going keeps its fire and drops the one it replaces",
        "the latest taken is kept",
        "equal steps of another fire are not the run going",
    ],
)
def test_a_fire_added_keeps_only_the_run_going_before_it(
    held: tuple[FiredRun, ...],
    going: tuple[VerificationStep, ...] | None,
    kept: tuple[FiredRun, ...],
) -> None:
    assert add_fire(held, THIRD, going) == kept


def test_the_fires_held_never_pass_the_bound() -> None:
    going = fire_of("first", "S1")
    held = (going,) * MAX_HELD_FIRES

    assert add_fire(held, THIRD, going.steps) == (*held[1:], THIRD)


@pytest.mark.parametrize(
    ("steps", "heard"),
    [
        (FIRST.steps, HeardFire(FIRST.versions, (SECOND, THIRD))),
        (SECOND.steps, HeardFire(SECOND.versions, (THIRD,))),
        (THIRD.steps, HeardFire(THIRD.versions, ())),
        (fire_of("first", "S1").steps, HeardFire({}, (FIRST, SECOND, THIRD))),
    ],
    ids=["the first", "a middle one drops those before it", "the last", "one not held"],
)
def test_hearing_a_run_drops_it_and_every_run_fired_before_it(
    steps: tuple[VerificationStep, ...], heard: HeardFire
) -> None:
    assert take_heard_fire((FIRST, SECOND, THIRD), steps) == heard


@pytest.mark.parametrize(
    ("step", "found"),
    [
        (SECOND.steps[1], SECOND.versions["S2"]),
        (FIRST.steps[0], FIRST.versions["S1"]),
        (VerificationStep("S1", ("pytest",), SCENARIO_SET), None),
    ],
    ids=["a step of a held run", "the same name in another run", "an equal step of no run held"],
)
def test_a_steps_version_is_the_one_its_own_run_fired(
    step: VerificationStep, found: ScenarioVersion | None
) -> None:
    assert find_step_version((FIRST, SECOND), step) == found


def test_a_step_named_for_no_version_of_its_run_has_none() -> None:
    fired = FiredRun(fire_of("first", "S1").steps, {})

    assert find_step_version((fired,), fired.steps[0]) is None
