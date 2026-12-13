"""Which containers the real-Podman tests prune: only those a crashed run left."""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from tests.real_podman import CRASHED_RUN_AGE, TEST_LABEL, choose_crashed

NOW = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)
"""The time pruning runs at in these tests."""

RUN_ID = "this-run"
"""The id of the run doing the pruning."""


def make_container(labels: dict[str, str] | None, age: timedelta) -> dict[str, Any]:
    """A ``podman ps`` JSON entry with ``labels``, created ``age`` before ``NOW``."""
    return {"Id": "c1", "Labels": labels, "Created": int((NOW - age).timestamp())}


@pytest.mark.parametrize(
    ("labels", "age", "pruned"),
    [
        ({TEST_LABEL: "other-run"}, timedelta(minutes=5), False),
        ({TEST_LABEL: "other-run"}, CRASHED_RUN_AGE + timedelta(minutes=1), True),
        ({TEST_LABEL: RUN_ID}, timedelta(minutes=5), False),
        ({TEST_LABEL: RUN_ID}, CRASHED_RUN_AGE * 10, False),
        ({"other": "label"}, CRASHED_RUN_AGE * 10, False),
        ({}, CRASHED_RUN_AGE * 10, False),
        (None, CRASHED_RUN_AGE * 10, False),
    ],
    ids=[
        "another run's recent container is kept",
        "another run's container from before the cutoff is pruned",
        "this run's recent container is kept",
        "this run's old container is kept",
        "an old container with other labels is ignored",
        "an old container without labels is ignored",
        "an old container with null labels is ignored",
    ],
)
def test_only_old_containers_of_other_runs_are_chosen(
    labels: dict[str, str] | None, age: timedelta, pruned: bool
) -> None:
    chosen = choose_crashed([make_container(labels, age)], RUN_ID, NOW)
    assert chosen == (["c1"] if pruned else [])
