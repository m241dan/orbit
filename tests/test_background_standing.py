from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from orbit.agent.domain.background_tests import (
    RoundEnding,
    Settled,
    Standing,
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
