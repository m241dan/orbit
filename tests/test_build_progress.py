"""Throttling a habitat build's progress: at most one line each 500 ms, the latest held back
meanwhile, and a phase's last line sent as it ends."""

from datetime import UTC, datetime, timedelta

from orbit.agent.domain.build_progress import (
    PROGRESS_INTERVAL,
    ProgressThrottle,
    Throttled,
    end_phase,
    find_flush_time,
    flush_held,
    pass_line,
)
from orbit.protocol import HabitatProgress

NOW = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)


def line(text: str) -> HabitatProgress:
    return HabitatProgress(workspace_id="w1", phase="build", line=text)


def test_the_first_line_is_sent() -> None:
    assert pass_line(ProgressThrottle(), line("one"), NOW) == Throttled(
        ProgressThrottle(NOW), line("one")
    )


def test_a_line_within_the_interval_is_held_back_in_its_predecessors_place() -> None:
    held = ProgressThrottle(NOW, line("two"))
    soon = NOW + timedelta(milliseconds=100)
    assert pass_line(held, line("three"), soon) == Throttled(
        ProgressThrottle(NOW, line("three")), None
    )


def test_a_line_once_the_interval_passed_is_sent_dropping_the_one_held() -> None:
    held = ProgressThrottle(NOW, line("two"))
    later = NOW + PROGRESS_INTERVAL
    assert pass_line(held, line("three"), later) == Throttled(
        ProgressThrottle(later), line("three")
    )


def test_ending_a_phase_sends_the_line_held_back() -> None:
    held = ProgressThrottle(NOW, line("last"))
    assert end_phase(held) == Throttled(ProgressThrottle(NOW), line("last"))


def test_ending_a_phase_whose_last_line_was_sent_sends_nothing() -> None:
    assert end_phase(ProgressThrottle(NOW)) == Throttled(ProgressThrottle(NOW), None)


def test_a_held_line_is_due_once_the_interval_since_the_last_send_ends() -> None:
    assert find_flush_time(ProgressThrottle(NOW, line("two"))) == NOW + PROGRESS_INTERVAL


def test_nothing_is_due_without_a_held_line() -> None:
    assert find_flush_time(ProgressThrottle(NOW)) is None
    assert find_flush_time(ProgressThrottle()) is None


def test_flushing_a_held_line_once_due_sends_it_and_clears_the_hold() -> None:
    due = NOW + PROGRESS_INTERVAL
    assert flush_held(ProgressThrottle(NOW, line("two")), due) == Throttled(
        ProgressThrottle(due), line("two")
    )


def test_flushing_a_held_line_before_it_is_due_sends_nothing() -> None:
    held = ProgressThrottle(NOW, line("two"))
    soon = NOW + timedelta(milliseconds=499)
    assert flush_held(held, soon) == Throttled(held, None)


def test_flushing_with_nothing_held_sends_nothing() -> None:
    assert flush_held(ProgressThrottle(NOW), NOW + PROGRESS_INTERVAL) == Throttled(
        ProgressThrottle(NOW), None
    )
