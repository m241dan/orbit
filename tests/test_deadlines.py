from datetime import UTC, datetime, timedelta

import pytest

from orbit.agent.domain.deadlines import (
    NO_DEADLINE,
    Deadline,
    DeadlinePaused,
    DeadlineRunning,
    find_running_time_left,
    pause_deadline,
    resume_deadline,
    start_deadline,
)

NOW = datetime(2026, 12, 31, 4, 26, tzinfo=UTC)
TWO_MINUTES = timedelta(minutes=2)


@pytest.mark.parametrize(
    ("minutes", "deadline"),
    [
        (2, DeadlinePaused(TWO_MINUTES)),
        (0.5, DeadlinePaused(timedelta(seconds=30))),
        (None, NO_DEADLINE),
    ],
)
def test_a_deadline_starts_paused_with_the_roles_minutes_or_as_none(
    minutes: float | None, deadline: Deadline
) -> None:
    assert start_deadline(minutes) == deadline


@pytest.mark.parametrize(
    ("deadline", "resumed"),
    [
        (DeadlinePaused(TWO_MINUTES), DeadlineRunning(NOW + TWO_MINUTES)),
        (DeadlineRunning(NOW + timedelta(seconds=5)), DeadlineRunning(NOW + timedelta(seconds=5))),
        (NO_DEADLINE, NO_DEADLINE),
    ],
)
def test_resuming_a_paused_deadline_runs_it_for_the_time_it_had_left(
    deadline: Deadline, resumed: Deadline
) -> None:
    assert resume_deadline(deadline, NOW) == resumed


@pytest.mark.parametrize(
    ("deadline", "paused"),
    [
        (DeadlineRunning(NOW + TWO_MINUTES), DeadlinePaused(TWO_MINUTES)),
        (DeadlineRunning(NOW - TWO_MINUTES), DeadlinePaused(timedelta())),
        (DeadlinePaused(TWO_MINUTES), DeadlinePaused(TWO_MINUTES)),
        (NO_DEADLINE, NO_DEADLINE),
    ],
)
def test_pausing_a_running_deadline_keeps_the_time_it_has_left(
    deadline: Deadline, paused: Deadline
) -> None:
    assert pause_deadline(deadline, NOW) == paused


@pytest.mark.parametrize(
    ("deadline", "left"),
    [
        (DeadlineRunning(NOW + TWO_MINUTES), TWO_MINUTES),
        (DeadlineRunning(NOW - TWO_MINUTES), timedelta()),
        (DeadlinePaused(TWO_MINUTES), None),
        (NO_DEADLINE, None),
    ],
)
def test_only_a_running_deadline_has_time_left_running_out(
    deadline: Deadline, left: timedelta | None
) -> None:
    assert find_running_time_left(deadline, NOW) == left


def test_time_spent_paused_never_uses_up_a_deadline() -> None:
    running = resume_deadline(start_deadline(2), NOW)
    paused = pause_deadline(running, NOW + timedelta(minutes=1))
    resumed = resume_deadline(paused, NOW + timedelta(hours=1))
    assert find_running_time_left(resumed, NOW + timedelta(hours=1)) == timedelta(minutes=1)
