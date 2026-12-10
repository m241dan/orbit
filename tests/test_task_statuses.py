"""The groupings of task statuses, as the board, batches, reviews and task times use them."""

from collections.abc import Set

import pytest

from orbit.agent.domain.batches import FAILED_STATUSES
from orbit.agent.domain.board import SETTLED
from orbit.protocol import (
    ACTIVE_STATUSES,
    CUT_SHORT_STATUSES,
    ENDED_FOR_GOOD_STATUSES,
    FINAL_STATUSES,
    QUEUED_STATUSES,
    UNSETTLED_STATUSES,
    TaskStatus,
)
from orbit.tui.view.common import WAITS_FOR_CHECKS, WAITS_FOR_CODER


@pytest.mark.parametrize(
    ("statuses", "members"),
    [
        (ACTIVE_STATUSES, {"running", "verifying"}),
        (UNSETTLED_STATUSES, {"pending", "running", "verifying"}),
        (QUEUED_STATUSES, {"pending", "draft"}),
        (CUT_SHORT_STATUSES, {"error", "cancelled"}),
        (FINAL_STATUSES, {"completed", "unverified", "gave_up", "error", "cancelled"}),
        (ENDED_FOR_GOOD_STATUSES, {"completed", "unverified", "gave_up"}),
        (SETTLED, {"running", "verifying", "draft", "completed", "unverified", "gave_up"}),
        (FAILED_STATUSES, {"gave_up", "unverified", "error", "cancelled"}),
        (WAITS_FOR_CODER, {"pending"}),
        (WAITS_FOR_CHECKS, {"running", "verifying"}),
    ],
    ids=[
        "active",
        "unsettled",
        "queued",
        "cut_short",
        "final",
        "ended_for_good",
        "settled",
        "failed",
        "waits_for_coder",
        "waits_for_checks",
    ],
)
def test_status_grouping_holds_exactly_its_members(
    statuses: Set[TaskStatus], members: set[TaskStatus]
) -> None:
    assert statuses == members
