"""The groupings of task statuses, as the board, batches, reviews and task times use them."""

from collections.abc import Set

import pytest

from orbit.agent.domain.batches import _FAILED
from orbit.agent.domain.board import SETTLED
from orbit.agent.domain.reviews import _DONE
from orbit.protocol import CUT_SHORT_STATUSES, FINAL_STATUSES, TaskStatus


@pytest.mark.parametrize(
    ("statuses", "members"),
    [
        (CUT_SHORT_STATUSES, {"error", "cancelled"}),
        (FINAL_STATUSES, {"completed", "unverified", "gave_up", "error", "cancelled"}),
        (SETTLED, {"running", "verifying", "draft", "completed", "unverified", "gave_up"}),
        (_FAILED, {"gave_up", "unverified", "error", "cancelled"}),
        (_DONE, {"completed", "unverified", "gave_up"}),
    ],
    ids=["cut_short", "final", "settled", "failed", "done"],
)
def test_status_grouping_holds_exactly_its_members(
    statuses: Set[TaskStatus], members: set[TaskStatus]
) -> None:
    assert statuses == members
