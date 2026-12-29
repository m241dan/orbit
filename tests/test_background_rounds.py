from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from orbit.agent.domain.background_tests import (
    RESTART_GAP,
    BackgroundTest,
    Due,
    DueChange,
    DueInputs,
    HabitatProof,
    NotInUse,
    Readiness,
    RecentlyUsed,
    RoundEnding,
    RoundJudgement,
    RoundProgress,
    RoundSetup,
    Running,
    Settled,
    SettledWhy,
    Standing,
    StorageState,
    TaskMark,
    UseState,
    Waiting,
    Working,
    Writability,
    can_be_due,
    choose_starts,
    end_round,
    find_background_sets,
    find_due_change,
    find_exit_reason,
    find_readiness,
    find_restart_at,
    find_round_variables,
    find_task_change,
    find_waiting,
    find_wake_at,
    has_any_review_settled,
    has_review_settled,
    is_due,
    is_look_stale,
    is_round_unwanted,
    judge_round,
    mark_task,
    name_background_agent,
    note_due,
    start_round,
    word_round_broken,
    word_round_cancelled,
)
from orbit.agent.domain.verification import (
    BackgroundSwitch,
    StepFailed,
    StepKilled,
    StepOutcome,
    StepPassed,
)
from orbit.protocol import (
    INTERNAL,
    STORAGE_FAILED,
    AgentExitReason,
    ErrorOccurred,
    Event,
    HabitatChanged,
    MessageSent,
    Notice,
    OwnershipDeclined,
    OwnershipTaken,
    TaskChanged,
    TaskListChanged,
    TaskMerged,
    TaskSpec,
    TaskState,
    TurnFinished,
    Usage,
)
from tests.background_fakes import background_set

NOW = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)

PASSED = StepPassed("ok")

MORE = StepFailed("more", 75)


@pytest.mark.parametrize(
    ("outcomes", "setup", "expected"),
    [
        ((), "no_setup", RoundJudgement("finished", "")),
        ((PASSED, PASSED), "first_is_setup", RoundJudgement("finished", "")),
        ((MORE,), "no_setup", RoundJudgement("more", "")),
        ((StepFailed("bad", 1),), "no_setup", RoundJudgement("broken", "bad")),
        ((StepKilled("killed"),), "no_setup", RoundJudgement("broken", "killed")),
        ((MORE,), "first_is_setup", RoundJudgement("broken", "more")),
        ((StepFailed("no setup"),), "first_is_setup", RoundJudgement("broken", "no setup")),
        ((PASSED, MORE), "no_setup", RoundJudgement("more", "")),
        ((MORE, StepFailed("bad", 1)), "no_setup", RoundJudgement("more", "")),
        ((StepFailed("bad", 1), MORE), "no_setup", RoundJudgement("broken", "bad")),
        ((PASSED, MORE), "first_is_setup", RoundJudgement("more", "")),
        ((PASSED, StepFailed("3 failed", 2)), "no_setup", RoundJudgement("broken", "3 failed")),
        (
            (PASSED, StepFailed("3 failed", 2)),
            "first_is_setup",
            RoundJudgement("broken", "3 failed"),
        ),
    ],
)
def test_a_round_ends_by_its_first_unpassed_outcome_with_a_reason_only_when_broken(
    outcomes: Sequence[StepOutcome], setup: RoundSetup, expected: RoundJudgement
) -> None:
    assert judge_round(outcomes, setup) == expected


@pytest.mark.parametrize(
    ("length", "expected"),
    [(timedelta(minutes=30), "1800"), (timedelta(seconds=90.7), "90")],
)
def test_a_rounds_length_reaches_its_steps_in_whole_seconds(
    length: timedelta, expected: str
) -> None:
    assert find_round_variables(length) == {"ORBIT_BACKGROUND_SECONDS": expected}


READINESSES: tuple[Readiness | None, ...] = ("ready", "read_only", "halted", "no_habitat", None)

DUE = DueInputs(
    switch="on",
    asked="not_asked",
    readiness="ready",
    use=Working(),
    settled=None,
    commit="new",
    enabled="on",
)


@pytest.mark.parametrize(
    ("inputs", "expected"),
    [
        (DUE, True),
        (replace(DUE, use=RecentlyUsed(NOW)), True),
        (replace(DUE, use=NotInUse()), False),
        (replace(DUE, switch="off"), False),
        (replace(DUE, switch="none"), False),
        (replace(DUE, switch="off", asked="asked", use=NotInUse()), True),
        (replace(DUE, switch="on", asked="asked", use=NotInUse()), True),
        (replace(DUE, switch="none", asked="asked"), False),
        (replace(DUE, settled=Settled("old", "broken")), True),
        (replace(DUE, enabled="off"), False),
        (replace(DUE, enabled="off", asked="asked"), False),
    ],
)
def test_a_test_is_due_by_its_switch_ask_and_use(inputs: DueInputs, expected: bool) -> None:
    assert is_due(inputs) is expected


@pytest.mark.parametrize("why", ["finished", "broken", "cancelled"])
def test_a_test_settled_at_the_current_commit_is_not_due_even_when_asked(why: SettledWhy) -> None:
    assert not is_due(replace(DUE, asked="asked", settled=Settled("new", why)))


@pytest.mark.parametrize("readiness", ["read_only", "halted", "no_habitat"])
def test_a_workspace_that_is_not_ready_has_nothing_due_even_when_asked(
    readiness: Readiness,
) -> None:
    assert not is_due(replace(DUE, asked="asked", readiness=readiness))


def can_be_due_at_all(inputs: DueInputs) -> bool:
    return can_be_due(inputs.switch, inputs.asked, inputs.readiness, inputs.use, inputs.enabled)


@pytest.mark.parametrize(
    ("inputs", "expected"),
    [
        (DUE, True),
        (replace(DUE, use=RecentlyUsed(NOW)), True),
        (replace(DUE, use=NotInUse()), False),
        (replace(DUE, switch="off"), False),
        (replace(DUE, switch="none"), False),
        (replace(DUE, switch="off", asked="asked", use=NotInUse()), True),
        (replace(DUE, switch="none", asked="asked"), False),
        (replace(DUE, readiness="read_only"), False),
        (replace(DUE, readiness="halted"), False),
        (replace(DUE, asked="asked", readiness="no_habitat"), False),
        (replace(DUE, asked="asked", enabled="off"), False),
    ],
)
def test_a_test_can_be_due_by_its_switch_ask_readiness_use_and_the_servers_setting(
    inputs: DueInputs, expected: bool
) -> None:
    assert can_be_due_at_all(inputs) is expected


@pytest.mark.parametrize("why", ["finished", "broken", "cancelled"])
def test_a_test_settled_at_the_current_commit_can_still_be_due_at_another(
    why: SettledWhy,
) -> None:
    settled = replace(DUE, settled=Settled("new", why))
    assert not is_due(settled)
    assert can_be_due_at_all(settled)


@pytest.mark.parametrize(
    ("progress", "due", "readiness", "expected"),
    [
        *(("waiting", "due", readiness, False) for readiness in READINESSES),
        *(("waiting", "not_due", readiness, True) for readiness in READINESSES),
        *(
            ("started", due, readiness, readiness in ("halted", "read_only"))
            for due in ("due", "not_due")
            for readiness in READINESSES
        ),
    ],
)
def test_a_waiting_round_is_cancelled_once_not_due_and_a_started_one_once_halted_or_read_only(
    progress: RoundProgress, due: Due, readiness: Readiness | None, expected: bool
) -> None:
    assert is_round_unwanted(progress, due, readiness) is expected


@pytest.mark.parametrize(
    ("writability", "storage", "habitat", "expected"),
    [
        ("read_only", "halted", "unproven", "read_only"),
        ("read_only", "running", "proven", "read_only"),
        ("writable", "halted", "unproven", "halted"),
        ("writable", "halted", "proven", "halted"),
        ("writable", "running", "unproven", "no_habitat"),
        ("writable", "running", "proven", "ready"),
    ],
)
def test_a_workspace_is_read_only_before_halted_before_without_a_habitat_before_ready(
    writability: Writability, storage: StorageState, habitat: HabitatProof, expected: Readiness
) -> None:
    assert find_readiness(writability, storage, habitat) == expected


@pytest.mark.parametrize(
    ("switches", "expected"),
    [
        ((), ()),
        (("none",), ()),
        (("on",), ("set-0",)),
        (("off",), ("set-0",)),
        (("on", "none", "off"), ("set-0", "set-2")),
    ],
)
def test_the_background_sets_are_those_switched_on_or_off(
    switches: tuple[BackgroundSwitch, ...], expected: tuple[str, ...]
) -> None:
    sets = tuple(background_set(f"set-{index}", each) for index, each in enumerate(switches))

    assert tuple(each.name for each in find_background_sets(sets)) == expected


FUZZ = BackgroundTest("one", "fuzz")

MUTATION = BackgroundTest("one", "mutation")

SANITIZERS = BackgroundTest("one", "sanitizers")


def waiting(test: BackgroundTest, minutes: int, started: int | None = None) -> Waiting:
    started_at = None if started is None else NOW - timedelta(seconds=started)
    return Waiting(test, NOW - timedelta(minutes=minutes), started_at)


def test_the_two_longest_waiting_start_within_a_limit_of_two() -> None:
    tests = (waiting(FUZZ, 5), waiting(MUTATION, 20), waiting(SANITIZERS, 10))

    assert choose_starts(tests, (), 2, NOW) == (MUTATION, SANITIZERS)


def test_only_the_longest_waiting_starts_beside_one_running_within_two() -> None:
    tests = (waiting(FUZZ, 5), waiting(MUTATION, 20))

    assert choose_starts(tests, (SANITIZERS,), 2, NOW) == (MUTATION,)


def test_nothing_starts_when_more_run_than_the_limit() -> None:
    assert choose_starts((waiting(FUZZ, 5),), (MUTATION, SANITIZERS), 1, NOW) == ()


def test_every_waiting_test_starts_with_no_limit() -> None:
    tests = tuple(waiting(BackgroundTest(f"w{index}", "fuzz"), index) for index in range(5))

    assert choose_starts(tests, (), 0, NOW) == tuple(
        BackgroundTest(f"w{index}", "fuzz") for index in reversed(range(5))
    )


def test_a_running_test_never_starts_again() -> None:
    assert choose_starts((waiting(FUZZ, 5), waiting(MUTATION, 1)), (FUZZ,), 0, NOW) == (MUTATION,)


def test_a_test_inside_its_restart_gap_leaves_its_place_to_the_next_waiting() -> None:
    tests = (waiting(FUZZ, 20, 30), waiting(MUTATION, 5))

    assert choose_starts(tests, (), 1, NOW) == (MUTATION,)


def test_a_running_test_leaves_its_place_to_the_next_waiting() -> None:
    tests = (waiting(FUZZ, 20), waiting(MUTATION, 5))

    assert choose_starts(tests, (FUZZ,), 2, NOW) == (MUTATION,)


@pytest.mark.parametrize(("started", "expected"), [(30, ()), (61, (FUZZ,)), (60, (FUZZ,))])
def test_a_test_starts_again_only_after_the_restart_gap(
    started: int, expected: tuple[BackgroundTest, ...]
) -> None:
    assert choose_starts((waiting(FUZZ, 0, started),), (), 1, NOW) == expected


def test_a_test_waiting_alone_after_its_round_starts_again_past_the_gap() -> None:
    assert choose_starts((waiting(FUZZ, 0, 1800),), (), 1, NOW) == (FUZZ,)


def test_tests_of_two_projects_interleave_by_how_long_they_waited() -> None:
    other_fuzz = BackgroundTest("two", "fuzz")
    other_sanitizers = BackgroundTest("two", "sanitizers")
    tests = (
        waiting(FUZZ, 40),
        waiting(MUTATION, 10),
        waiting(other_fuzz, 30),
        waiting(other_sanitizers, 20),
    )

    assert choose_starts(tests, (), 0, NOW) == (FUZZ, other_fuzz, other_sanitizers, MUTATION)


def test_tests_that_waited_as_long_start_by_workspace_then_set() -> None:
    other_fuzz = BackgroundTest("two", "fuzz")
    tests = (waiting(other_fuzz, 5), waiting(MUTATION, 5), waiting(FUZZ, 5))

    assert choose_starts(tests, (), 0, NOW) == (FUZZ, MUTATION, other_fuzz)


def test_the_restart_is_the_gap_after_the_last_start() -> None:
    assert find_restart_at(NOW) == NOW + RESTART_GAP


def test_a_test_never_started_has_no_restart_time() -> None:
    assert find_restart_at(None) is None


def test_a_background_agent_is_named_for_its_set() -> None:
    assert name_background_agent("fuzz") == "background-fuzz"


def test_a_broken_round_says_why_and_that_it_waits_for_the_branch() -> None:
    assert word_round_broken("fuzz", "fuzz exited 2.") == (
        "Background test fuzz is broken: fuzz exited 2. It waits until the branch moves."
    )


def test_a_cancelled_round_says_it_waits_for_the_branch() -> None:
    assert word_round_cancelled("fuzz") == (
        "Background test fuzz cancelled; it waits until the branch moves."
    )


@pytest.mark.parametrize(
    ("ending", "expected"),
    [
        ("finished", "finished"),
        ("more", "finished"),
        ("overtime", "finished"),
        ("broken", "crashed"),
        ("stopped", "killed"),
    ],
)
def test_a_rounds_agent_exits_as_its_ending_says(
    ending: RoundEnding, expected: AgentExitReason
) -> None:
    assert find_exit_reason(ending) == expected


WAITING = Standing(since=NOW - timedelta(hours=1), last_started_at=NOW - timedelta(minutes=5))

LATER = NOW + timedelta(minutes=10)

IDLE = Standing(since=None, last_started_at=NOW - timedelta(minutes=5))


@pytest.mark.parametrize(
    ("standing", "running", "due", "expected"),
    [
        (IDLE, "not_running", "due", replace(IDLE, since=LATER)),
        (WAITING, "not_running", "due", WAITING),
        (WAITING, "not_running", "not_due", replace(WAITING, since=None)),
        (IDLE, "not_running", "not_due", IDLE),
        (WAITING, "running", "not_due", WAITING),
        (IDLE, "running", "due", IDLE),
    ],
)
def test_a_test_waits_from_when_it_first_became_due_while_no_round_of_it_runs(
    standing: Standing, running: Running, due: Due, expected: Standing
) -> None:
    assert note_due(standing, running, due, LATER) == expected


@pytest.mark.parametrize(
    ("standing", "expected"),
    [
        (WAITING, Waiting(FUZZ, NOW - timedelta(hours=1), NOW - timedelta(minutes=5))),
        (IDLE, None),
    ],
)
def test_only_a_test_waiting_since_some_moment_waits_for_a_start(
    standing: Standing, expected: Waiting | None
) -> None:
    assert find_waiting(FUZZ, standing) == expected


def test_a_started_round_stops_its_test_waiting_and_records_when_it_started() -> None:
    assert start_round(WAITING, LATER) == replace(WAITING, since=None, last_started_at=LATER)


@pytest.mark.parametrize("ending", ["finished", "broken", "more", "overtime", "stopped"])
def test_a_test_due_again_after_its_round_waits_from_no_earlier_than_the_rounds_end(
    ending: RoundEnding,
) -> None:
    started = start_round(WAITING, NOW)
    ended = end_round(started, ending, "A", LATER)
    later_still = LATER + timedelta(minutes=1)

    waiting = note_due(ended, "not_running", "due", later_still)

    assert waiting.since is not None
    assert waiting.since >= LATER


@pytest.mark.parametrize(
    ("restarts", "uses", "expected"),
    [
        ((), (), None),
        ((None,), (Working(), NotInUse()), None),
        ((NOW + timedelta(seconds=30),), (), NOW + timedelta(seconds=30)),
        ((NOW - timedelta(seconds=30), NOW), (), None),
        (
            (NOW + timedelta(minutes=5),),
            (RecentlyUsed(NOW + timedelta(minutes=2)),),
            NOW + timedelta(minutes=2),
        ),
        ((), (RecentlyUsed(NOW),), None),
    ],
)
def test_the_wake_up_is_the_earliest_restart_or_end_of_use_still_to_come(
    restarts: Sequence[datetime | None], uses: Sequence[UseState], expected: datetime | None
) -> None:
    assert find_wake_at(NOW, restarts, uses) == expected


TASK = TaskState(id="t1", task=TaskSpec(prompt="Do it."))

RUNNING = TaskState(id="t1", task=TaskSpec(prompt="Do it."), status="running")


@pytest.mark.parametrize(
    ("event", "expected"),
    [
        (TaskChanged(task=TASK), "branch"),
        (
            TaskChanged(task=TASK.model_copy(update={"status": "completed", "commit": "c1"})),
            "branch",
        ),
        (TaskChanged(task=TASK.model_copy(update={"status": "cancelled"})), "branch"),
        (TaskChanged(task=RUNNING.model_copy(update={"usage": Usage(input_tokens=5)})), "due"),
        (TaskChanged(task=TASK.model_copy(update={"status": "verifying"})), "due"),
        (TaskListChanged(changed=(TASK,), order=("t1",)), "branch"),
        (TaskMerged(task_id="t1", result="merged", commit="c1"), "branch"),
        (MessageSent(command_id="c1", agent="planner", text="Go on."), "due"),
        (HabitatChanged(workspace_id="ws", state="none", source="repository"), "branch"),
        (OwnershipTaken(), "due"),
        (OwnershipDeclined(), "due"),
        (ErrorOccurred(code=STORAGE_FAILED, message="disk full"), "due"),
        (ErrorOccurred(code=INTERNAL, message="oops"), "none"),
        (Notice(message="Verification steps updated: Tests."), "none"),
        (TurnFinished(turn_id="turn-1", reason="completed"), "none"),
    ],
)
def test_only_events_that_may_move_the_branch_have_its_commit_read_again(
    event: Event, expected: DueChange
) -> None:
    assert find_due_change(event) == expected


ENDED = NOW - timedelta(minutes=5)


@pytest.mark.parametrize(
    ("previous", "task", "expected"),
    [
        (None, RUNNING, "due"),
        (None, TASK, "branch"),
        (
            TaskMark("running", None, "other"),
            RUNNING.model_copy(update={"usage": Usage(input_tokens=5)}),
            "none",
        ),
        (
            TaskMark("running", None, "other"),
            RUNNING.model_copy(update={"status": "verifying"}),
            "due",
        ),
        (
            TaskMark("running", None, "other"),
            RUNNING.model_copy(update={"status": "completed", "ended_at": ENDED}),
            "branch",
        ),
        (
            TaskMark("completed", ENDED, "other"),
            RUNNING.model_copy(update={"status": "completed", "ended_at": ENDED}),
            "none",
        ),
        (
            TaskMark("completed", ENDED - timedelta(minutes=1), "other"),
            RUNNING.model_copy(update={"status": "completed", "ended_at": ENDED}),
            "branch",
        ),
    ],
)
def test_a_task_change_keeping_its_status_and_end_changes_no_test(
    previous: TaskMark | None, task: TaskState, expected: DueChange
) -> None:
    assert find_task_change(previous, task) == expected


REVIEW_TASK = TASK.model_copy(update={"queued_as": "review", "status": "running"})
BATCH_TASK = TASK.model_copy(update={"batch": "batch-1", "status": "running"})


@pytest.mark.parametrize(
    ("previous", "task", "expected"),
    [
        (
            TaskMark("running", None, "other"),
            REVIEW_TASK.model_copy(update={"status": "completed"}),
            True,
        ),
        (
            TaskMark("pending", None, "other"),
            BATCH_TASK.model_copy(update={"status": "cancelled"}),
            True,
        ),
        (None, REVIEW_TASK.model_copy(update={"status": "gave_up"}), True),
        (
            TaskMark("completed", ENDED, "other"),
            REVIEW_TASK.model_copy(update={"status": "error"}),
            False,
        ),
        (TaskMark("pending", None, "other"), REVIEW_TASK, False),
        (
            TaskMark("running", None, "other"),
            TASK.model_copy(update={"status": "completed"}),
            False,
        ),
    ],
)
def test_a_review_settles_when_its_task_first_reaches_a_final_status(
    previous: TaskMark | None, task: TaskState, expected: bool
) -> None:
    assert has_review_settled(previous, task) is expected


def test_a_task_is_marked_by_its_status_and_end() -> None:
    ended = TASK.model_copy(update={"status": "completed", "ended_at": ENDED})

    assert mark_task(ended) == TaskMark("completed", ENDED, "other")


def test_a_review_task_is_marked_as_a_reviews() -> None:
    assert mark_task(REVIEW_TASK) == TaskMark("running", None, "review")


PENDING_REVIEW = TaskMark("pending", None, "review")


@pytest.mark.parametrize(
    ("marks", "changed", "removed", "expected"),
    [
        ({"t1": PENDING_REVIEW}, (), ("t1",), True),
        ({"t1": TaskMark("running", None, "review")}, (), ("t1",), True),
        ({"t1": TaskMark("completed", ENDED, "review")}, (), ("t1",), False),
        ({"t1": TaskMark("running", None, "other")}, (), ("t1",), False),
        ({}, (), ("t1",), False),
        ({"t1": PENDING_REVIEW}, (), ("t2",), False),
        (
            {"t1": PENDING_REVIEW},
            (REVIEW_TASK.model_copy(update={"status": "completed"}),),
            (),
            True,
        ),
        ({"t1": PENDING_REVIEW}, (REVIEW_TASK,), (), False),
        ({}, (), (), False),
    ],
)
def test_a_review_settles_when_its_task_ends_or_is_removed_before_it_ends(
    marks: dict[str, TaskMark],
    changed: tuple[TaskState, ...],
    removed: tuple[str, ...],
    expected: bool,
) -> None:
    assert has_any_review_settled(marks, changed, removed) is expected


LOOKED_AT = NOW - timedelta(minutes=10)


@pytest.mark.parametrize(
    ("use", "times", "expected"),
    [
        (Working(), (), False),
        (NotInUse(), (None,), False),
        (RecentlyUsed(NOW), (), True),
        (RecentlyUsed(NOW + timedelta(seconds=1)), (), False),
        (Working(), (NOW - timedelta(minutes=1),), True),
        (Working(), (LOOKED_AT,), False),
        (Working(), (LOOKED_AT - timedelta(minutes=1),), False),
        (Working(), (NOW + timedelta(minutes=1),), False),
    ],
)
def test_a_look_is_taken_again_once_its_use_runs_out_or_a_time_comes_since(
    use: UseState, times: Sequence[datetime | None], expected: bool
) -> None:
    assert is_look_stale(LOOKED_AT, NOW, use, times) is expected
