import pytest

from orbit.agent.domain.activity import (
    LANE_TASK_RUNNING,
    PLANNER_ANSWERING,
    REVIEW_RUNNING,
    TASKS_RUNNING,
    Activity,
    CheckPlace,
    Running,
    doing,
    first_running,
    reported,
    switch_refusal,
)
from orbit.agent.domain.memory import Memory, MemoryWait
from orbit.protocol import COMMAND_WORK, PLANNER
from orbit.protocol import Activity as Reported

PLANNING = (PLANNER,)


@pytest.mark.parametrize(
    ("activity", "refusal"),
    [
        (Activity(tasks=True), TASKS_RUNNING),
        (Activity(lane_tasks=("4",)), LANE_TASK_RUNNING),
        (Activity(review=True), REVIEW_RUNNING),
        (Activity(answering=PLANNING), PLANNER_ANSWERING),
    ],
)
def test_each_activity_alone_refuses_a_switch_saying_so_and_is_running(
    activity: Activity, refusal: str
) -> None:
    assert (switch_refusal(activity), activity.running) == (refusal, True)


@pytest.mark.parametrize(
    ("activity", "refusal"),
    [
        (Activity(tasks=True, review=True, answering=PLANNING), TASKS_RUNNING),
        (Activity(review=True, answering=PLANNING), REVIEW_RUNNING),
        (Activity(tasks=True, answering=PLANNING), TASKS_RUNNING),
        (Activity(tasks=True, lane_tasks=("4",)), TASKS_RUNNING),
        (Activity(lane_tasks=("4",), review=True), LANE_TASK_RUNNING),
    ],
)
def test_several_at_once_refuse_with_the_first_in_order(activity: Activity, refusal: str) -> None:
    assert switch_refusal(activity) == refusal


@pytest.mark.parametrize(
    ("activity", "kind"),
    [
        (Activity(tasks=True), Running.TASKS),
        (Activity(review=True), Running.REVIEW),
        (Activity(answering=PLANNING), Running.PLANNER),
        (Activity(tasks=True, review=True, answering=PLANNING), Running.TASKS),
        (Activity(tasks=True, answering=PLANNING), Running.TASKS),
        (Activity(review=True, answering=PLANNING), Running.REVIEW),
        (Activity(lane_tasks=("4",), answering=PLANNING), Running.LANES),
        (Activity(), None),
    ],
)
def test_the_first_running_kind_is_in_order_and_none_when_idle(
    activity: Activity, kind: Running | None
) -> None:
    assert first_running(activity) is kind


@pytest.mark.parametrize(
    ("activity", "work"),
    [
        (Activity(tasks=True), "tasks are running"),
        (Activity(review=True), "a review is running"),
        (Activity(answering=PLANNING), "the planner is answering"),
        (Activity(tasks=True, review=True, answering=PLANNING), "tasks are running"),
        (Activity(review=True, answering=PLANNING), "a review is running"),
        (Activity(lane_tasks=("4",)), "a task is running in its own lane"),
        (Activity(), None),
    ],
)
def test_what_runs_first_is_called_by_its_kind_and_nothing_when_idle(
    activity: Activity, work: str | None
) -> None:
    assert doing(activity) == work


@pytest.mark.parametrize(
    ("answering", "refusal"),
    [
        (("architect",), "Can't switch: the architect is answering. Press ctrl+x to stop it."),
        (
            (PLANNER, "architect"),
            "Can't switch: the planner and the architect are answering. Press ctrl+x to stop them.",
        ),
    ],
)
def test_conversational_roles_answering_refuse_a_switch_naming_them(
    answering: tuple[str, ...], refusal: str
) -> None:
    assert switch_refusal(Activity(answering=answering)) == refusal


def test_the_planner_answering_alone_refuses_a_switch_naming_the_planner() -> None:
    refusal = "Can't switch: the planner is answering. Press ctrl+x to stop it."

    assert switch_refusal(Activity(answering=PLANNING)) == refusal == PLANNER_ANSWERING


@pytest.mark.parametrize(
    ("answering", "work"),
    [
        (("architect",), "the architect is answering"),
        (
            (PLANNER, "architect", "critic"),
            "the planner, the architect and the critic are answering",
        ),
    ],
)
def test_conversational_roles_answering_are_named_by_what_runs(
    answering: tuple[str, ...], work: str
) -> None:
    assert doing(Activity(answering=answering)) == work


def test_a_conversational_role_answering_is_reported_as_a_planner_turn() -> None:
    assert reported(Activity(answering=("architect", "critic"))) == (Reported(kind="planner"),)


def test_nothing_in_progress_refuses_nothing_and_is_idle() -> None:
    assert (switch_refusal(Activity()), Activity().running) == (None, False)


def test_everything_in_progress_is_reported_in_order_with_its_task() -> None:
    activity = Activity(
        tasks=True,
        review=True,
        answering=PLANNING,
        task_id="t1",
        reviewing=("t2",),
        waiting_for_coder=2,
        coders_busy=3,
        waiting_for_checks=(CheckPlace("t1", 1),),
        checks_busy=2,
        lane_tasks=("t4",),
        waiting_for_memory=(MemoryWait("t1", Memory(bytes=1), Memory(bytes=2)),),
    )

    assert reported(activity) == (
        Reported(kind="task_run", task_id="t1"),
        Reported(kind="waiting_for_coder", position=2, busy=3),
        Reported(kind="waiting_for_checks", task_id="t1", position=1, busy=2),
        Reported(kind="waiting_for_memory", task_id="t1", free_bytes=1, needed_bytes=2),
        Reported(kind="task_run", task_id="t4"),
        Reported(kind="review", task_id="t2"),
        Reported(kind="planner"),
    )


def test_only_what_is_in_progress_is_reported() -> None:
    activity = Activity(answering=PLANNING, task_id="t1", reviewing=("t2",))

    assert reported(activity) == (Reported(kind="planner"),)


def test_nothing_in_progress_reports_nothing() -> None:
    assert reported(Activity()) == ()


def test_the_tasks_running_in_their_own_lanes_are_each_reported_as_a_task_run() -> None:
    assert reported(Activity(lane_tasks=("4", "6"))) == (
        Reported(kind="task_run", task_id="4"),
        Reported(kind="task_run", task_id="6"),
    )


def test_a_task_run_or_review_whose_task_is_not_known_yet_is_not_reported() -> None:
    assert reported(Activity(tasks=True, review=True)) == ()


def test_a_review_of_several_tasks_is_reported_once_per_task_in_order() -> None:
    activity = Activity(review=True, reviewing=("3", "5"))

    assert reported(activity) == (
        Reported(kind="review", task_id="3"),
        Reported(kind="review", task_id="5"),
    )


def test_a_review_of_no_particular_task_is_reported_once_without_one() -> None:
    assert reported(Activity(review=True, reviewing=())) == (Reported(kind="review"),)


def test_a_task_run_waiting_for_a_coder_is_reported_with_its_position() -> None:
    activity = Activity(tasks=True, task_id="t1", waiting_for_coder=1, coders_busy=4)

    assert reported(activity) == (
        Reported(kind="task_run", task_id="t1"),
        Reported(kind="waiting_for_coder", position=1, busy=4),
    )


def test_a_task_run_whose_checks_wait_for_a_slot_is_reported_with_their_position() -> None:
    places = (CheckPlace("t1", 2),)
    activity = Activity(tasks=True, task_id="t1", waiting_for_checks=places, checks_busy=2)

    assert reported(activity) == (
        Reported(kind="task_run", task_id="t1"),
        Reported(kind="waiting_for_checks", task_id="t1", position=2, busy=2),
    )


def test_checks_waiting_for_a_lane_task_are_reported_for_it_not_the_work_lanes() -> None:
    places = (CheckPlace("t4", 1),)
    activity = Activity(
        tasks=True, task_id="t1", waiting_for_checks=places, checks_busy=2, lane_tasks=("t4",)
    )

    assert reported(activity) == (
        Reported(kind="task_run", task_id="t1"),
        Reported(kind="waiting_for_checks", task_id="t4", position=1, busy=2),
        Reported(kind="task_run", task_id="t4"),
    )


def test_each_waiting_task_is_reported_once_at_its_first_place_in_line_order() -> None:
    places = (CheckPlace("t4", 2), CheckPlace("t1", 3), CheckPlace("t4", 5))
    activity = Activity(waiting_for_checks=places, checks_busy=1)

    assert reported(activity) == (
        Reported(kind="waiting_for_checks", task_id="t4", position=2, busy=1),
        Reported(kind="waiting_for_checks", task_id="t1", position=3, busy=1),
    )


def test_each_run_waiting_for_memory_is_reported_with_what_is_free_and_needed() -> None:
    waits = (
        MemoryWait("t1", Memory(bytes=1), Memory(bytes=2)),
        MemoryWait(None, Memory(bytes=1), Memory(bytes=2)),
    )
    activity = Activity(tasks=True, task_id="t1", waiting_for_memory=waits)

    assert reported(activity) == (
        Reported(kind="task_run", task_id="t1"),
        Reported(kind="waiting_for_memory", task_id="t1", free_bytes=1, needed_bytes=2),
        Reported(kind="waiting_for_memory", free_bytes=1, needed_bytes=2),
    )


def test_a_command_waiting_for_memory_is_reported_as_a_command() -> None:
    wait = MemoryWait("t1", Memory(bytes=1), Memory(bytes=2), COMMAND_WORK)

    assert reported(Activity(waiting_for_memory=(wait,))) == (
        Reported(
            kind="waiting_for_memory",
            task_id="t1",
            free_bytes=1,
            needed_bytes=2,
            work=COMMAND_WORK,
        ),
    )


def test_a_run_waiting_for_a_pod_place_is_reported_with_the_places_it_waits_for() -> None:
    wait = MemoryWait("t1", Memory(bytes=1), Memory(bytes=2), pod_places=1)

    assert reported(Activity(waiting_for_memory=(wait,))) == (
        Reported(
            kind="waiting_for_memory", task_id="t1", free_bytes=1, needed_bytes=2, pod_places=1
        ),
    )
