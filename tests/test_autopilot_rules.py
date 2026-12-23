"""The auto depth's rules: which drafts a turn that ended has accepted, and what's said of them."""

from datetime import UTC, datetime

import pytest

from orbit.agent.domain.autopilot import (
    AcceptDrafts,
    AutoDecision,
    AutoStart,
    CarryOn,
    EndedTurn,
    LaneStart,
    LeaveDrafts,
    StartRefused,
    carry_on_note,
    decide_drafts,
    decide_start,
    decide_started,
    find_answering_runtime,
    word_accepted,
    word_unaccepted,
    word_waiting,
)
from orbit.agent.domain.runtimes import CLAUDE, KIRO, Failure
from orbit.agent.domain.usage_limits import RuntimeStop
from orbit.protocol import (
    HANDLED,
    PLANNER,
    QUEUED_UNTIL_OWNED,
    Disposition,
    PlannerDepth,
    TurnEndReason,
)

ARCHITECT = "architect"
"""Another conversational role than the planner."""

DRAFTS = frozenset({"4", "5"})
"""The drafts on the board."""

LIMITED = RuntimeStop(CLAUDE, Failure("usage_limit"), "Claude")
DOWN = RuntimeStop(KIRO, Failure("api_unavailable"), "Kiro")
AT = datetime(2026, 10, 21, 18, 1, tzinfo=UTC)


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


@pytest.mark.parametrize(
    ("count", "start", "refusal", "notice"),
    [
        (
            1,
            "started",
            "The coder role is disabled.",
            "Accepted 1 task and started the run. "
            "The others weren't accepted: The coder role is disabled.",
        ),
        (
            2,
            StartRefused("The coder role is disabled."),
            None,
            "Accepted 2 tasks, but the run didn't start: The coder role is disabled.",
        ),
        (
            1,
            StartRefused("The session is halted."),
            "The coder role is disabled.",
            "Accepted 1 task, but the run didn't start: The session is halted. "
            "The others weren't accepted: The coder role is disabled.",
        ),
    ],
)
def test_a_refusal_partway_is_said_with_the_drafts_accepted_before_it(
    count: int, start: AutoStart | StartRefused, refusal: str | None, notice: str
) -> None:
    assert word_accepted(count, start, refusal) == notice


@pytest.mark.parametrize(
    ("running", "paused", "start"),
    [
        (False, False, "to_start"),
        (True, False, "joined"),
        (False, True, "paused"),
        (True, True, "joined"),
    ],
)
def test_the_lane_decides_whether_the_run_is_started(
    running: bool, paused: bool, start: LaneStart
) -> None:
    assert decide_start(running, paused) == start


@pytest.mark.parametrize(
    ("disposition", "start"), [(HANDLED, "started"), (QUEUED_UNTIL_OWNED, "queued")]
)
def test_the_run_tasks_disposition_says_what_became_of_the_run(
    disposition: Disposition, start: AutoStart
) -> None:
    assert decide_started(disposition) == start


@pytest.mark.parametrize(
    ("turn", "depth", "carried", "decision"),
    [
        (EndedTurn(PLANNER, "error", ("4",), LIMITED), "auto", (), CarryOn(LIMITED, ("4",))),
        (EndedTurn(PLANNER, "error", (), DOWN), "auto", (), CarryOn(DOWN, ())),
        (EndedTurn(PLANNER, "error", ("5",), DOWN), "auto", ("4", "3"), CarryOn(DOWN, ("4", "5"))),
        (EndedTurn(PLANNER, "error", ("4",), LIMITED), "behaviour", (), LeaveDrafts()),
        (EndedTurn(ARCHITECT, "error", ("4",), LIMITED), "auto", (), LeaveDrafts()),
        (EndedTurn(PLANNER, "completed", ("5",)), "auto", ("4", "5"), AcceptDrafts(("4", "5"))),
        (EndedTurn(PLANNER, "completed", ()), "auto", ("4",), AcceptDrafts(("4",))),
        (
            EndedTurn(PLANNER, "cancelled", ()),
            "auto",
            ("4", "5"),
            LeaveDrafts("The planner's turn ended (cancelled), so its 2 drafts weren't accepted."),
        ),
    ],
)
def test_a_cut_off_turn_carries_on_and_its_drafts_wait_for_a_turn_to_complete(
    turn: EndedTurn, depth: PlannerDepth, carried: tuple[str, ...], decision: AutoDecision
) -> None:
    assert decide_drafts(turn, depth, DRAFTS, carried) == decision


@pytest.mark.parametrize(
    ("stop", "notice"),
    [
        (
            LIMITED,
            "The planner hit Claude's usage limit; it carries on by itself at "
            "Wed 21 Oct 18:01 UTC.",
        ),
        (
            DOWN,
            "Kiro's API isn't answering; the planner carries on by itself at Wed 21 Oct 18:01 UTC.",
        ),
    ],
)
def test_waiting_to_carry_on_names_the_runtime_and_the_time(stop: RuntimeStop, notice: str) -> None:
    assert word_waiting(stop, AT) == notice


@pytest.mark.parametrize(("stop", "cause"), [(LIMITED, "the usage limit"), (DOWN, "an API outage")])
def test_the_planner_hears_what_cut_its_turn_off(stop: RuntimeStop, cause: str) -> None:
    expected = f"Your last turn was cut off by {cause}; carry on from where you stopped."
    assert carry_on_note(stop) == expected


@pytest.mark.parametrize(
    ("turn", "expected"),
    [
        (EndedTurn(PLANNER, "completed", (), runtime=CLAUDE), CLAUDE),
        (EndedTurn(PLANNER, "completed", (), runtime=KIRO), KIRO),
        (EndedTurn(PLANNER, "completed", ()), None),
        (EndedTurn(PLANNER, "error", (), runtime=CLAUDE), None),
        (EndedTurn(PLANNER, "max_steps", (), runtime=CLAUDE), None),
        (EndedTurn(PLANNER, "cancelled", (), runtime=CLAUDE), None),
        (EndedTurn(PLANNER, "error", (), LIMITED, "limit", CLAUDE), None),
    ],
)
def test_only_a_completed_turn_names_the_runtime_that_answered_it(
    turn: EndedTurn, expected: str | None
) -> None:
    assert find_answering_runtime(turn) == expected
