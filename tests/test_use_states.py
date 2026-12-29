from datetime import UTC, datetime, timedelta

import pytest

from orbit.agent.domain.background_tests import (
    IN_USE_WINDOW,
    NotInUse,
    RecentlyUsed,
    UseState,
    Working,
    find_use_state,
)
from orbit.protocol import (
    HABITAT_ORIGIN,
    MANUAL_ORIGIN,
    PLANNER_ORIGIN,
    REVIEW_ORIGIN,
    SCENARIO_FIX_ORIGIN,
    SCENARIO_ORIGIN,
    TaskSpec,
    TaskState,
    TaskStatus,
)

NOW = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)

OPENED = NOW - timedelta(hours=3)


def ago(minutes: int) -> datetime:
    return NOW - timedelta(minutes=minutes)


def running(origin: str, status: TaskStatus = "running") -> TaskState:
    return TaskState(id=origin, task=TaskSpec(prompt="Do it."), origin=origin, status=status)


def ended(origin: str, at: datetime) -> TaskState:
    return TaskState(
        id=origin, task=TaskSpec(prompt="Do it."), origin=origin, status="completed", ended_at=at
    )


@pytest.mark.parametrize(
    ("last_message_at", "tasks", "expected"),
    [
        (None, (running(MANUAL_ORIGIN),), Working()),
        (None, (running(PLANNER_ORIGIN),), Working()),
        (None, (running(MANUAL_ORIGIN, "verifying"),), Working()),
        (None, (running(REVIEW_ORIGIN),), NotInUse()),
        (None, (running(HABITAT_ORIGIN),), NotInUse()),
        (None, (ended(MANUAL_ORIGIN, ago(30)),), RecentlyUsed(ago(30) + IN_USE_WINDOW)),
        (None, (ended(MANUAL_ORIGIN, ago(61)),), NotInUse()),
        (None, (ended(MANUAL_ORIGIN, ago(60)),), NotInUse()),
        (ago(10), (ended(PLANNER_ORIGIN, ago(50)),), RecentlyUsed(ago(10) + IN_USE_WINDOW)),
        (ago(50), (ended(PLANNER_ORIGIN, ago(10)),), RecentlyUsed(ago(10) + IN_USE_WINDOW)),
        (ago(70), (ended(SCENARIO_FIX_ORIGIN, ago(5)),), NotInUse()),
        (ago(70), (ended(SCENARIO_ORIGIN, ago(5)),), NotInUse()),
        (ago(70), (ended(REVIEW_ORIGIN, ago(5)),), NotInUse()),
        (ago(20), (), RecentlyUsed(ago(20) + IN_USE_WINDOW)),
        (None, (), NotInUse()),
    ],
    ids=[
        "running-manual",
        "running-planner",
        "verifying-manual",
        "running-review-only",
        "running-habitat-only",
        "manual-ended-30-minutes-ago",
        "manual-ended-61-minutes-ago",
        "manual-ended-exactly-an-hour-ago",
        "later-message-wins",
        "later-task-end-wins",
        "scenario-fix-doesnt-extend",
        "scenarios-dont-extend",
        "review-doesnt-extend",
        "message-only",
        "nothing",
    ],
)
def test_a_workspace_is_in_use_by_its_counted_tasks_and_messages(
    last_message_at: datetime | None, tasks: tuple[TaskState, ...], expected: UseState
) -> None:
    assert find_use_state(NOW, OPENED, last_message_at, tasks) == expected


def test_a_counted_task_ended_as_the_workspace_opened_counts() -> None:
    tasks = (ended(MANUAL_ORIGIN, OPENED),)
    assert find_use_state(OPENED, OPENED, None, tasks) == RecentlyUsed(OPENED + IN_USE_WINDOW)


def test_a_counted_task_that_ended_before_the_workspace_opened_doesnt_count() -> None:
    tasks = (ended(MANUAL_ORIGIN, ago(30)),)
    assert find_use_state(NOW, ago(20), None, tasks) == NotInUse()
