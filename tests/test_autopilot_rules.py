"""The auto depth's rules: which drafts a turn that ended has accepted, and what's said of them."""

import pytest

from orbit.agent.domain.autopilot import (
    AcceptDrafts,
    AutoDecision,
    AutoStart,
    EndedTurn,
    LeaveDrafts,
    decide_drafts,
    word_accepted,
    word_unaccepted,
)
from orbit.protocol import PLANNER, PlannerDepth, TurnEndReason

ARCHITECT = "architect"
"""Another conversational role than the planner."""

DRAFTS = frozenset({"4", "5"})
"""The drafts on the board."""


@pytest.mark.parametrize(
    ("turn", "depth", "decision"),
    [
        (EndedTurn(PLANNER, "completed", ("4", "5")), "auto", AcceptDrafts(("4", "5"))),
        (EndedTurn(PLANNER, "completed", ("5", "4")), "auto", AcceptDrafts(("5", "4"))),
        (EndedTurn(PLANNER, "completed", ("3", "4")), "auto", AcceptDrafts(("4",))),
        (EndedTurn(PLANNER, "completed", ("3",)), "auto", LeaveDrafts()),
        (EndedTurn(PLANNER, "completed", ()), "auto", LeaveDrafts()),
        (EndedTurn(PLANNER, "completed", ("4", "5")), "behaviour", LeaveDrafts()),
        (EndedTurn(PLANNER, "completed", ("4", "5")), "autonomous", LeaveDrafts()),
        (EndedTurn(ARCHITECT, "completed", ("4", "5")), "auto", LeaveDrafts()),
        (EndedTurn(PLANNER, "error", ("4", "5")), "behaviour", LeaveDrafts()),
        (EndedTurn(PLANNER, "error", ()), "auto", LeaveDrafts()),
        (
            EndedTurn(PLANNER, "error", ("4", "5")),
            "auto",
            LeaveDrafts("The planner's turn ended (error), so its 2 drafts weren't accepted."),
        ),
        (
            EndedTurn(PLANNER, "cancelled", ("3", "4")),
            "auto",
            LeaveDrafts("The planner's turn ended (cancelled), so its draft wasn't accepted."),
        ),
    ],
)
def test_a_turn_ending_decides_which_of_its_drafts_still_drafts_are_accepted(
    turn: EndedTurn, depth: PlannerDepth, decision: AutoDecision
) -> None:
    assert decide_drafts(turn, depth, DRAFTS) == decision


@pytest.mark.parametrize("reason", ["error", "cancelled", "max_steps"])
def test_a_turn_that_didnt_complete_names_its_reason(reason: TurnEndReason) -> None:
    assert f"ended ({reason})" in word_unaccepted(reason, 2)


@pytest.mark.parametrize(
    ("count", "start", "notice"),
    [
        (2, "started", "Accepted 2 tasks and started the run."),
        (1, "started", "Accepted 1 task and started the run."),
        (2, "joined", "Accepted 2 tasks; they join the run going."),
        (1, "joined", "Accepted 1 task; it joins the run going."),
        (3, "paused", "Accepted 3 tasks; they run when the pause ends."),
        (1, "paused", "Accepted 1 task; it runs when the pause ends."),
        (2, "queued", "Accepted 2 tasks; they run once this orbit owns the repository."),
    ],
)
def test_accepted_drafts_are_counted_with_what_became_of_the_run(
    count: int, start: AutoStart, notice: str
) -> None:
    assert word_accepted(count, start) == notice
