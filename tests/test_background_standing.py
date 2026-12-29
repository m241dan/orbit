from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from orbit.agent.domain.background_tests import (
    RoundCancelled,
    RoundClosing,
    RoundEnded,
    RoundEnding,
    RoundOutcome,
    RoundRaised,
    Settled,
    Standing,
    close_round,
    end_round,
    settle_cancelled,
)

NOW = datetime(2026, 12, 29, 12, 0, tzinfo=UTC)


def test_a_cancelled_round_settles_its_test_at_the_commit_it_ran_on() -> None:
    standing = Standing(since=None, last_started_at=NOW)
    assert settle_cancelled(standing, "A") == replace(standing, settled=Settled("A", "cancelled"))


WAITING = Standing(since=NOW - timedelta(hours=1), last_started_at=NOW - timedelta(minutes=5))

LATER = NOW + timedelta(minutes=10)


@pytest.mark.parametrize(
    ("ending", "expected"),
    [
        ("finished", replace(WAITING, since=None, settled=Settled("A", "finished"))),
        ("broken", replace(WAITING, since=None, settled=Settled("A", "broken"))),
        ("more", replace(WAITING, since=LATER)),
        ("overtime", replace(WAITING, since=LATER)),
        ("stopped", WAITING),
    ],
)
def test_a_rounds_ending_settles_the_test_or_has_it_wait_again(
    ending: RoundEnding, expected: Standing
) -> None:
    assert end_round(WAITING, ending, "A", LATER) == expected


BROKEN_NOTE = "Background test fuzz is broken: fuzz exited 2. It waits until the branch moves."

CANCELLED_NOTE = "Background test fuzz cancelled; it waits until the branch moves."


@pytest.mark.parametrize(
    ("outcome", "started_on", "expected"),
    [
        (
            RoundEnded("finished", "B", ""),
            "A",
            RoundClosing(
                replace(WAITING, since=None, settled=Settled("B", "finished")), "finished", None
            ),
        ),
        (
            RoundEnded("more", "B", ""),
            "A",
            RoundClosing(replace(WAITING, since=LATER), "finished", None),
        ),
        (
            RoundEnded("overtime", "B", ""),
            "A",
            RoundClosing(replace(WAITING, since=LATER), "finished", None),
        ),
        (
            RoundEnded("broken", "B", "fuzz exited 2."),
            "A",
            RoundClosing(
                replace(WAITING, since=None, settled=Settled("B", "broken")), "crashed", BROKEN_NOTE
            ),
        ),
        (RoundEnded("stopped", "B", ""), "A", RoundClosing(WAITING, "killed", None)),
        (
            RoundEnded("finished", "B", ""),
            None,
            RoundClosing(
                replace(WAITING, since=None, settled=Settled("B", "finished")), None, None
            ),
        ),
        (
            RoundCancelled("user"),
            "A",
            RoundClosing(
                replace(WAITING, settled=Settled("A", "cancelled")), "killed", CANCELLED_NOTE
            ),
        ),
        (RoundCancelled("user"), None, RoundClosing(WAITING, None, None)),
        (RoundCancelled("orbit"), "A", RoundClosing(WAITING, "killed", None)),
        (RoundCancelled("orbit"), None, RoundClosing(WAITING, None, None)),
        (RoundRaised(), "A", RoundClosing(WAITING, "crashed", None)),
        (RoundRaised(), None, RoundClosing(WAITING, None, None)),
    ],
)
def test_a_round_leaves_its_tests_standing_agent_exit_and_note_as_it_came_out(
    outcome: RoundOutcome, started_on: str | None, expected: RoundClosing
) -> None:
    assert close_round(WAITING, outcome, started_on, "fuzz", LATER) == expected
