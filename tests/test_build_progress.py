"""Throttling a habitat build's progress: at most one line each 500 ms, the latest held back
meanwhile, and a phase's last line sent as it ends."""

from datetime import UTC, datetime, timedelta

from orbit.agent.domain.build_progress import (
    PROGRESS_INTERVAL,
    ProgressThrottle,
    Throttled,
    end_phase,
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
