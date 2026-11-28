"""The auto depth's carried turns: how the drafts and the summary of planner turns a usage limit
or an outage cut off are remembered while they carry on, and whether a carry-on is pending."""

from collections.abc import Callable

import pytest

from orbit.agent.domain.autopilot import (
    NO_CARRIED,
    AcceptDrafts,
    AutoDecision,
    CarriedTurns,
    CarryOn,
    CarryOnStage,
    EndedTurn,
    LeaveDrafts,
    cancel_carried,
    drop_carried,
    is_carrying_on,
    queue_carried,
    settle_carried,
    wait_carried,
)
from orbit.agent.domain.runtimes import Failure
from orbit.agent.domain.usage_limits import RuntimeStop
from orbit.protocol import PLANNER

LIMITED = RuntimeStop("claude", Failure("usage_limit"))

CARRIED = CarriedTurns(("1",), "Built.", "waiting")


@pytest.mark.parametrize(
    ("carried", "turn", "decision", "settled"),
    [
        (
            NO_CARRIED,
            EndedTurn(PLANNER, "error", ("1",), stop=LIMITED, done="Built."),
            CarryOn(LIMITED, ("1",)),
            CarriedTurns(("1",), "Built."),
        ),
        (
            CARRIED,
            EndedTurn(PLANNER, "error", ("2",), stop=LIMITED),
            CarryOn(LIMITED, ("1", "2")),
            CarriedTurns(("1", "2"), "Built.", "waiting"),
        ),
        (
            CARRIED,
            EndedTurn(PLANNER, "error", (), stop=LIMITED, done="Rebuilt."),
            CarryOn(LIMITED, ("1",)),
            CarriedTurns(("1",), "Rebuilt.", "waiting"),
        ),
        (CARRIED, EndedTurn(PLANNER, "completed", ()), AcceptDrafts(("1",)), NO_CARRIED),
        (CARRIED, EndedTurn(PLANNER, "cancelled", ()), LeaveDrafts("Not accepted."), NO_CARRIED),
        (CARRIED, EndedTurn(PLANNER, "completed", ()), LeaveDrafts(), NO_CARRIED),
    ],
)
def test_a_turn_carrying_on_keeps_drafts_and_summary_and_any_other_clears_both(
    carried: CarriedTurns, turn: EndedTurn, decision: AutoDecision, settled: CarriedTurns
) -> None:
    assert settle_carried(carried, turn, decision) == settled


@pytest.mark.parametrize(
    ("transition", "after"),
    [
        (cancel_carried, CarriedTurns(("1",), "Built.", "none")),
        (drop_carried, NO_CARRIED),
        (wait_carried, CarriedTurns(("1",), "Built.", "waiting")),
        (queue_carried, CarriedTurns(("1",), "Built.", "queued")),
    ],
)
def test_message_hold_drop_and_the_wait_treat_drafts_and_summary_alike(
    transition: Callable[[CarriedTurns], CarriedTurns], after: CarriedTurns
) -> None:
    assert transition(CarriedTurns(("1",), "Built.", "queued")) == after


@pytest.mark.parametrize(
    ("stage", "pending"), [("none", False), ("waiting", True), ("queued", True)]
)
def test_a_carry_on_is_pending_exactly_while_its_wait_or_its_turn_has_not_ended(
    stage: CarryOnStage, pending: bool
) -> None:
    assert is_carrying_on(CarriedTurns(("1",), "Built.", stage)) == pending
