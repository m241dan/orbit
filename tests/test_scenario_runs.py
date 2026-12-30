from dataclasses import replace
from functools import reduce

import pytest

from orbit.agent.domain.proofs import ALREADY_FIXED, has_landed_work
from orbit.agent.domain.scenario_runs import (
    MAX_ASKED_VERSIONS,
    MAX_HELD_FIRES,
    AskedVersions,
    Confirm,
    Confirmation,
    Confirmations,
    FiredRun,
    HeardFire,
    Ignore,
    Record,
    RecordedRun,
    Repair,
    RunNext,
    RunVerdict,
    ScenarioUnrecorded,
    ScenarioVersion,
    add_fire,
    ask_confirmations,
    ask_due_confirmations,
    ask_versions,
    build_scenario_set,
    can_run_scenario,
    capture_version,
    capture_versions,
    choose_seeds,
    decide_run,
    drop_asked_versions,
    find_ready_scenarios,
    find_step_version,
    hold_confirmations,
    is_confirmed_failure,
    is_confirming,
    is_same_state,
    is_same_version,
    list_landed_tasks,
    list_removed_needs,
    list_seed_variables,
    list_unrun_scenarios,
    merge_due_fire,
    read_recorded_run,
    read_scenario_outputs,
    read_scenario_steps,
    record_scenario_version,
    take_heard_fire,
)
from orbit.agent.domain.scenarios import (
    LoadedScenario,
    Scenario,
    ScenarioCommand,
    ScenarioFiles,
    ScenarioRunResult,
    StoredScenario,
)
from orbit.agent.domain.verification import (
    SCENARIO_SET,
    CheckSet,
    Killed,
    StepFailure,
    StepVerdict,
    VerificationStep,
    trim_output,
)
from orbit.protocol import TaskSpec, TaskState, TaskStatus
from orbit.protocol.scenarios import parse_scenario_name
from tests.scenario_helpers import SCENARIO as LATE_LOGIN

SCENARIO = replace(LATE_LOGIN, needs=("3", "4"), writing="written")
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
        (replace(SCENARIO, status="passing"), ("3", "4"), (), True),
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
        "passing",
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


def task(
    task_id: str,
    status: TaskStatus,
    commit: str | None = None,
    reason: str = "",
    landed_fix: str | None = None,
) -> TaskState:
    spec = TaskSpec(prompt="Do it.")
    return TaskState(
        id=task_id, task=spec, status=status, commit=commit, reason=reason, landed_fix=landed_fix
    )


@pytest.mark.parametrize(
    ("state", "landed"),
    [
        (task("1", "completed", "abc123"), True),
        (task("1", "completed", reason=ALREADY_FIXED), True),
        (task("1", "completed", landed_fix="2"), True),
        (task("1", "unverified", landed_fix="2"), False),
        (task("1", "completed", reason="Nothing to change."), False),
        (task("1", "completed"), False),
        (task("1", "error", reason=ALREADY_FIXED), False),
        (task("1", "unverified", "abc123"), False),
        (task("1", "gave_up", "def456"), False),
        (task("1", "cancelled", "def456"), False),
        (task("1", "pending"), False),
        (task("1", "running"), False),
    ],
)
def test_a_task_has_landed_work_once_completed_with_a_commit_already_fixed_or_by_a_landed_fix(
    state: TaskState, landed: bool
) -> None:
    assert has_landed_work(state) is landed


def test_landed_tasks_are_those_with_landed_work() -> None:
    tasks = (
        task("1", "completed", "abc123"),
        task("2", "completed"),
        task("3", "running"),
        task("4", "gave_up", "def456"),
        task("5", "completed", reason=ALREADY_FIXED),
    )
    assert list_landed_tasks(tasks) == {"1", "5"}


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


def test_only_killed_and_unstarted_steps_are_unrun() -> None:
    verdicts: tuple[tuple[str, StepVerdict], ...] = (
        ("S1", "passed"),
        ("S2", "failed"),
        ("S3", "killed"),
        ("S4", "unstarted"),
        ("S5", "unstarted"),
        ("setup", "failed"),
    )
    assert list_unrun_scenarios(verdicts, {"S5"}) == (
        (3, "killed"),
        (4, "unstarted"),
        (5, "unprepared"),
    )


@pytest.mark.parametrize(
    "name",
    ["S", "1", "Sx", "S٣", "T1"],
)
def test_a_name_not_the_prefix_and_ascii_digits_gives_back_no_id(name: str) -> None:
    assert parse_scenario_name(name) is None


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
        (rewrite(replace(SCENARIO, title="An early login is refused")), False),
        (rewrite(SCENARIO, ("pytest",)), False),
        (LoadedScenario(StoredScenario(7, SCENARIO), replace(WRITTEN, files={})), True),
    ],
    ids=["unchanged", "title", "command", "files alone"],
)
def test_a_scenario_is_the_version_fired_until_its_writes_title_sentence_or_command_change(
    loaded: LoadedScenario, is_same: bool
) -> None:
    assert is_same_version(capture_version(FIRED_COMMAND, 11), loaded) is is_same


def test_a_fired_versions_repr_leaves_out_its_command() -> None:
    assert WRITTEN.command[1] not in repr(capture_version(FIRED_COMMAND, 11))


def test_the_versions_fired_are_keyed_by_step_name() -> None:
    other = ScenarioCommand(StoredScenario(9, SCENARIO), WRITTEN.command)

    assert capture_versions((FIRED_COMMAND, other), {7: 11, 9: 22}) == {
        "S7": capture_version(FIRED_COMMAND, 11),
        "S9": capture_version(other, 22),
    }


def test_a_ready_scenario_is_given_the_next_seed_drawn_and_one_to_confirm_its_runs_seed() -> None:
    other = ScenarioCommand(StoredScenario(9, SCENARIO), WRITTEN.command)
    third = ScenarioCommand(StoredScenario(10, SCENARIO), WRITTEN.command)
    drawn = iter((22, 33))

    seeds = choose_seeds(
        (FIRED_COMMAND, other, third), {7: capture_version(FIRED_COMMAND, 11)}, drawn
    )

    assert seeds == {7: 11, 9: 22, 10: 33}
    assert next(drawn, None) is None


def test_a_seeds_variables_are_the_seed_alone_in_decimal() -> None:
    assert list_seed_variables(2**64 - 1) == {"ORBIT_SCENARIO_SEED": "18446744073709551615"}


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
    assert is_same_state(capture_version(FIRED_COMMAND, 11), StoredScenario(7, scenario)) is is_same


def test_a_verdict_is_recorded_on_the_version_fired_and_left_changed_on_another() -> None:
    fired = capture_version(FIRED_COMMAND, 11)
    rewritten = StoredScenario(7, replace(SCENARIO, write_attempts=2))

    recorded = record_scenario_version(FIRED.stored, fired, "passed")
    assert isinstance(recorded, StoredScenario) and recorded.scenario.status == "passing"
    assert record_scenario_version(rewritten, fired, "passed") == ScenarioUnrecorded("changed")


def fire_of(title: str, *names: str) -> FiredRun:
    steps = tuple(VerificationStep(name, ("pytest",), SCENARIO_SET) for name in names)
    return FiredRun(steps, {name: ScenarioVersion(1, title, "", ("pytest",), 11) for name in names})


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


def test_a_fire_carries_the_steps_it_lacks_of_the_run_due_with_their_versions_then() -> None:
    confirming = fire_of("confirming", "S1")

    merged = merge_due_fire((FIRST, SECOND), confirming, SECOND.steps)

    assert merged.steps == (*confirming.steps, SECOND.steps[1])
    assert merged.steps[1] is SECOND.steps[1]
    assert merged.versions == {"S1": confirming.versions["S1"], "S2": SECOND.versions["S2"]}


@pytest.mark.parametrize(
    "due",
    [None, fire_of("second", "S1", "S2").steps],
    ids=["no run due", "the run due isn't held"],
)
def test_a_fire_is_left_as_it_is_without_a_held_run_due(
    due: tuple[VerificationStep, ...] | None,
) -> None:
    assert merge_due_fire((FIRST, SECOND), THIRD, due) is THIRD


def test_a_fire_holding_every_step_of_the_run_due_keeps_its_own_versions() -> None:
    assert merge_due_fire((FIRST, SECOND), fire_of("third", "S2", "S1"), SECOND.steps) == (
        fire_of("third", "S2", "S1")
    )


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


APPROVED = replace(SCENARIO, approval="approved")


@pytest.mark.parametrize(
    ("scenario", "verdict", "confirming", "decided"),
    [
        (APPROVED, "passed", False, Record("passed")),
        (replace(APPROVED, status="failing"), "passed", True, Record("passed")),
        (APPROVED, "failed", False, Confirm()),
        (replace(APPROVED, status="passing"), "failed", False, Confirm()),
        (SCENARIO, "failed", False, Confirm()),
        (APPROVED, "failed", True, Record("failed")),
        (replace(APPROVED, status="failing"), "failed", False, Record("failed")),
        (APPROVED, "unstarted", False, Repair()),
        (APPROVED, "unstarted", True, Repair()),
        (SCENARIO, "unstarted", False, Ignore()),
        (APPROVED, "killed", False, Ignore()),
        (APPROVED, "killed", True, Ignore()),
        (APPROVED, "unprepared", False, Ignore()),
        (APPROVED, "unprepared", True, Ignore()),
        (replace(APPROVED, status="retired"), "unstarted", False, Ignore()),
        (replace(APPROVED, status="retired"), "passed", False, Ignore()),
        (replace(APPROVED, status="retired"), "failed", True, Ignore()),
        (replace(APPROVED, status="disputed"), "failed", True, Ignore()),
        (replace(APPROVED, writing="unwritten"), "unstarted", False, Ignore()),
    ],
    ids=[
        "passed",
        "passed while confirming",
        "first failure of a waiting scenario",
        "first failure of a passing scenario",
        "first failure of a draft",
        "failure while confirming",
        "failure of a failing scenario",
        "unstarted and approved",
        "unstarted while confirming",
        "unstarted draft",
        "killed",
        "killed while confirming",
        "unprepared by orbit",
        "unprepared by orbit while confirming",
        "unstarted and retired since",
        "passed and retired since",
        "failure while confirming of a scenario retired since",
        "failure while confirming of a scenario disputed since",
        "unstarted and being rewritten",
    ],
)
def test_a_failure_counts_once_confirmed_and_an_unstarted_approved_step_is_repaired(
    scenario: Scenario, verdict: RunVerdict, confirming: bool, decided: RunNext
) -> None:
    assert decide_run(StoredScenario(7, scenario), verdict, confirming) == decided


def test_the_output_of_each_scenario_step_failed_or_unstarted_is_kept_trimmed() -> None:
    failed = VerificationStep("S1", ("pytest",), SCENARIO_SET)
    unstarted = VerificationStep("S2", ("pytest",), SCENARIO_SET)
    killed = VerificationStep("S3", ("pytest",), SCENARIO_SET)
    other = VerificationStep("lint", ("ruff",))
    long_output = "x" * 100_000

    outputs = read_scenario_outputs(
        (
            StepFailure(failed, "  assert 1 == 2\n"),
            StepFailure(unstarted, long_output),
            Killed(killed),
            StepFailure(other, "E501"),
        )
    )

    assert outputs == {1: "assert 1 == 2", 2: trim_output(long_output)}
    assert len(outputs[2]) < len(long_output)


def test_scenario_steps_are_read_by_id_in_order_whatever_their_verdict() -> None:
    verdicts: tuple[tuple[str, StepVerdict], ...] = (
        ("S2", "killed"),
        ("lint", "passed"),
        ("S1", "unstarted"),
    )
    assert read_scenario_steps(verdicts, ()) == ((2, "killed"), (1, "unstarted"))


def test_an_unstarted_step_orbit_couldnt_prepare_is_read_unprepared() -> None:
    verdicts: tuple[tuple[str, StepVerdict], ...] = (
        ("S1", "unstarted"),
        ("S2", "unstarted"),
        ("S3", "passed"),
    )
    assert read_scenario_steps(verdicts, {"S2", "S3"}) == (
        (1, "unstarted"),
        (2, "unprepared"),
        (3, "passed"),
    )


@pytest.mark.parametrize(
    ("scenario", "result", "confirmed"),
    [(APPROVED, "failed", True), (APPROVED, "passed", False), (SCENARIO, "failed", False)],
    ids=["approved failure", "passed", "draft"],
)
def test_only_a_recorded_failure_of_an_approved_scenario_is_a_confirmed_failure(
    scenario: Scenario, result: ScenarioRunResult, confirmed: bool
) -> None:
    assert is_confirmed_failure(StoredScenario(7, scenario), result) is confirmed


S1_FIRST = FIRST.versions["S1"]
S1_SECOND = SECOND.versions["S1"]
S2_SECOND = SECOND.versions["S2"]
HELD_IN_FIRST: Confirmations = {1: Confirmation(S1_FIRST, FIRST.steps)}
HELD_IN_SECOND: Confirmations = {1: Confirmation(S1_SECOND, SECOND.steps)}


@pytest.mark.parametrize(
    ("asked", "run", "taken"),
    [
        (
            {1: S1_SECOND, 2: S2_SECOND},
            SECOND,
            {1: Confirmation(S1_SECOND, SECOND.steps), 2: Confirmation(S2_SECOND, SECOND.steps)},
        ),
        ({1: S1_FIRST}, SECOND, {}),
        ({2: S2_SECOND}, FIRST, {}),
        ({}, SECOND, {}),
    ],
    ids=["the versions fired", "rewritten since", "not fired", "none asked"],
)
def test_a_run_takes_on_only_the_confirmations_of_the_versions_it_fired(
    asked: dict[int, ScenarioVersion], run: FiredRun, taken: Confirmations
) -> None:
    assert ask_confirmations(asked, run) == taken


@pytest.mark.parametrize(
    ("held", "heard", "asked", "fired", "kept"),
    [
        (HELD_IN_FIRST, (), {}, (FIRST, THIRD), HELD_IN_FIRST),
        (HELD_IN_FIRST, (1,), {}, (FIRST,), {}),
        (HELD_IN_FIRST, (2,), {}, (FIRST,), HELD_IN_FIRST),
        (HELD_IN_FIRST, (), {}, (THIRD,), {}),
        (HELD_IN_FIRST, (), {}, (fire_of("first", "S1"),), {}),
        ({}, (), HELD_IN_SECOND, (FIRST, SECOND), HELD_IN_SECOND),
        (HELD_IN_FIRST, (), HELD_IN_SECOND, (FIRST, SECOND), HELD_IN_SECOND),
        ({}, (), HELD_IN_SECOND, (FIRST,), {}),
    ],
    ids=[
        "its run still held",
        "heard",
        "another scenario heard",
        "its run replaced or cancelled",
        "a like run in its place",
        "asked of a run held",
        "asked again of a later run",
        "asked of a run not held",
    ],
)
def test_a_confirmation_is_held_only_while_its_own_run_is_held_and_unheard(
    held: Confirmations,
    heard: tuple[int, ...],
    asked: Confirmations,
    fired: tuple[FiredRun, ...],
    kept: Confirmations,
) -> None:
    assert hold_confirmations(held, heard, asked, fired) == kept


FIRED_AT_11 = capture_version(FIRED_COMMAND, 11)
HELD_FIRED: Confirmations = {7: Confirmation(FIRED_AT_11, FIRST.steps)}
REWRITTEN_COMMAND = ScenarioCommand(StoredScenario(7, replace(SCENARIO, write_attempts=2)), ())


@pytest.mark.parametrize(
    ("held", "due", "ready", "asked"),
    [
        (HELD_FIRED, FIRST.steps, (FIRED_COMMAND,), {7: FIRED_AT_11}),
        (HELD_FIRED, FIRST.steps, (), {7: FIRED_AT_11}),
        (HELD_FIRED, FIRST.steps, (REWRITTEN_COMMAND,), {}),
        (HELD_FIRED, SECOND.steps, (FIRED_COMMAND,), {}),
        (HELD_FIRED, fire_of("first", "S1").steps, (FIRED_COMMAND,), {}),
        (HELD_FIRED, None, (FIRED_COMMAND,), {}),
        ({}, FIRST.steps, (FIRED_COMMAND,), {}),
    ],
    ids=[
        "held of the run due",
        "carried from the run due",
        "rewritten since",
        "held of another run",
        "held of a like run",
        "no run due",
        "none held",
    ],
)
def test_a_fire_taking_on_the_run_due_asks_its_unchanged_confirmations_with_their_seeds(
    held: Confirmations,
    due: tuple[VerificationStep, ...] | None,
    ready: tuple[ScenarioCommand, ...],
    asked: dict[int, ScenarioVersion],
) -> None:
    assert ask_due_confirmations(held, due, ready) == asked


@pytest.mark.parametrize(
    ("scenario_id", "snapshot", "confirming"),
    [(1, S1_FIRST, True), (1, S1_SECOND, False), (2, S1_FIRST, False)],
    ids=["the version asked for", "another version", "not held"],
)
def test_only_a_run_of_the_version_asked_for_confirms(
    scenario_id: int, snapshot: ScenarioVersion, confirming: bool
) -> None:
    assert is_confirming(HELD_IN_FIRST, {}, scenario_id, snapshot) is confirming


S1_FIRST_RESEEDED = replace(S1_FIRST, seed=12)
S1_REWRITTEN = replace(S1_FIRST, write_attempts=2)
ASKED_FIRST: AskedVersions = {1: (S1_FIRST,)}
NONE_ASKED: AskedVersions = {}


@pytest.mark.parametrize(
    ("held", "asked", "snapshot", "verdict", "decided"),
    [
        ({}, ASKED_FIRST, S1_FIRST, "failed", Record("failed")),
        (HELD_IN_FIRST, ASKED_FIRST, S1_FIRST, "failed", Record("failed")),
        ({}, ASKED_FIRST, S1_FIRST_RESEEDED, "failed", Confirm()),
        ({}, ASKED_FIRST, S1_REWRITTEN, "failed", Confirm()),
        ({}, {}, S1_FIRST, "failed", Confirm()),
        ({}, ASKED_FIRST, S1_FIRST, "passed", Record("passed")),
    ],
    ids=[
        "asked once, failing again with its hold lost",
        "asked once, failing again with its hold kept",
        "another seed failing",
        "a rewrite failing",
        "a first failure",
        "a pass after a confirm",
    ],
)
def test_a_version_already_asked_to_confirm_is_recorded_when_it_fails_again(
    held: Confirmations,
    asked: AskedVersions,
    snapshot: ScenarioVersion,
    verdict: RunVerdict,
    decided: RunNext,
) -> None:
    confirming = is_confirming(held, asked, 1, snapshot)
    assert decide_run(StoredScenario(1, APPROVED), verdict, confirming) == decided


@pytest.mark.parametrize(
    ("asked", "versions", "kept"),
    [
        ({}, {1: S1_FIRST}, {1: (S1_FIRST,)}),
        (ASKED_FIRST, {1: S1_FIRST_RESEEDED}, {1: (S1_FIRST, S1_FIRST_RESEEDED)}),
        (ASKED_FIRST, {1: S1_REWRITTEN}, {1: (S1_REWRITTEN,)}),
        (ASKED_FIRST, {2: S2_SECOND}, {1: (S1_FIRST,), 2: (S2_SECOND,)}),
    ],
    ids=["a first ask", "another seed", "a rewrite starts afresh", "another scenario"],
)
def test_a_version_asked_to_confirm_is_kept_with_its_scenarios_others_of_the_same_writing(
    asked: AskedVersions, versions: dict[int, ScenarioVersion], kept: AskedVersions
) -> None:
    assert ask_versions(asked, versions) == kept


def ask_seed(asked: AskedVersions, seed: int) -> AskedVersions:
    return ask_versions(asked, {1: replace(S1_FIRST, seed=seed)})


def test_only_the_latest_versions_asked_of_a_scenario_are_kept() -> None:
    seeds = range(MAX_ASKED_VERSIONS + 2)

    asked = reduce(ask_seed, seeds, NONE_ASKED)

    assert [version.seed for version in asked[1]] == list(seeds)[-MAX_ASKED_VERSIONS:]


def test_a_scenario_recorded_has_its_asked_versions_cleared() -> None:
    asked: AskedVersions = {1: (S1_FIRST,), 2: (S2_SECOND,)}

    assert drop_asked_versions(asked, [1]) == {2: (S2_SECOND,)}


@pytest.mark.parametrize(
    ("result", "confirming", "recorded"),
    [
        ("failed", False, RecordedRun("E   no", "steady")),
        ("failed", True, RecordedRun("E   no", "steady")),
        ("passed", False, RecordedRun(None, "steady")),
        ("passed", True, RecordedRun(None, "flaky")),
    ],
    ids=["first failure", "confirmed failure", "pass", "pass while confirming"],
)
def test_a_failure_keeps_its_output_and_only_a_confirming_pass_is_flaky(
    result: ScenarioRunResult, confirming: bool, recorded: RecordedRun
) -> None:
    assert read_recorded_run(result, "E   no", confirming) == recorded
