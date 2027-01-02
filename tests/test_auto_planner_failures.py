from orbit.protocol import (
    AUTO_PLANNER_FAILED,
    AutoEnded,
    PlannerDepth,
    SetPlannerDepth,
)
from tests.agent_fakes import (
    board_of,
    list_events_of,
    plan,
    proposes_two,
    read_notices,
    send,
    session_for,
)

CRASHED = "Claude Code crashed: Bearer made-up-token-0123456789 was refused."


async def test_a_failed_planner_turn_at_auto_ends_auto_with_its_error_and_accepts_nothing() -> None:
    session, _, launcher = session_for()
    launcher.planner_turns = [proposes_two]
    launcher.planner_errors = [CRASHED]
    await send(session, SetPlannerDepth(depth="auto"))
    events = await plan(session, "Add a fast flag.")
    await session.close()

    reason = "Claude Code crashed: Bearer [redacted:bearer-token] was refused."
    assert list_events_of(AutoEnded, events) == [
        AutoEnded(outcome=AUTO_PLANNER_FAILED, phases=0, summary="", reason=reason)
    ]
    assert "made-up-token-0123456789" not in repr(list_events_of(AutoEnded, events))
    assert {state.status for state in board_of(session).tasks} == {"draft"}
    assert read_notices(events)[-1] == (
        f"Auto stopped: the planner's turn failed ({reason}). Send a message to carry on."
    )


async def test_a_planner_turn_cut_off_by_the_usage_limit_at_auto_waits_without_ending_auto() -> (
    None
):
    session, _, launcher = session_for()
    launcher.planner_turns = [proposes_two]
    launcher.planner_errors = ["You've hit your limit · resets 7pm (UTC)"]
    await send(session, SetPlannerDepth(depth="auto"))
    events = await plan(session, "Add a fast flag.")
    await session.close()

    assert list_events_of(AutoEnded, events) == []
    assert any("carries on by itself" in notice for notice in read_notices(events))


async def test_a_planner_turn_cut_off_by_an_outage_at_auto_waits_without_ending_auto() -> None:
    session, _, launcher = session_for()
    launcher.planner_turns = [proposes_two]
    launcher.planner_errors = ["API Error: 529 overloaded_error"]
    await send(session, SetPlannerDepth(depth="auto"))
    events = await plan(session, "Add a fast flag.")
    await session.close()

    assert list_events_of(AutoEnded, events) == []
    assert any("carries on by itself" in notice for notice in read_notices(events))


async def test_a_failed_planner_turn_at_another_depth_ends_no_auto() -> None:
    session, _, launcher = session_for()
    launcher.planner_turns = [proposes_two]
    launcher.planner_errors = [CRASHED]
    depth: PlannerDepth = "behaviour"
    await send(session, SetPlannerDepth(depth=depth))
    events = await plan(session, "Add a fast flag.")
    await session.close()

    assert list_events_of(AutoEnded, events) == []
    assert not any("Auto stopped" in notice for notice in read_notices(events))
