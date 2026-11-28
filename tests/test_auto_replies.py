"""At the auto depth, drafts the planner proposes as it hears the replies to its consultations
are accepted and run, as a message turn's are, in a whole session; at another depth they stay
drafts."""

from collections.abc import Callable

from orbit.protocol import (
    PLANNER,
    Event,
    Notice,
    PlannerDepth,
    SendMessage,
    SetPlannerDepth,
    TurnEndReason,
    TurnFinished,
)
from tests.agent_fakes import (
    ROLES,
    Call,
    board_of,
    chats,
    claims_done,
    events_until,
    idle,
    proposes_two,
    send,
    session_for,
)

EXPERIMENTER = "experimenter"
EXPERIMENTER_ROLE = ROLES[PLANNER].model_copy(
    update={"instructions": "You experiment.", "lane": EXPERIMENTER}
)
CONSULTING = {
    **ROLES,
    PLANNER: ROLES[PLANNER].model_copy(update={"consults": (EXPERIMENTER,)}),
    EXPERIMENTER: EXPERIMENTER_ROLE,
}
"""The built-in roles, with a planner consulting an experimenter in its own lane."""


async def consults(call: Call) -> TurnEndReason:
    await call("consult", role=EXPERIMENTER, message="Check X")
    return "completed"


def planner_finished(count: int) -> Callable[[Event], bool]:
    """Stops at the planner's ``count``-th TurnFinished."""
    seen: list[Event] = []

    def done(event: Event) -> bool:
        if isinstance(event, TurnFinished) and event.agent_id == "agent-1":
            seen.append(event)
        return len(seen) == count

    return done


def notes(events: list[Event]) -> list[str]:
    return [event.message for event in events if isinstance(event, Notice)]


async def test_at_auto_drafts_proposed_hearing_a_reply_are_accepted_and_run() -> None:
    session, _, launcher = session_for(claims_done, claims_done, roles=CONSULTING)
    launcher.planner_turns = [consults, chats, proposes_two]
    await send(session, SetPlannerDepth(depth="auto"))
    await send(session, SendMessage(agent=PLANNER, text="Add a fast flag."))
    events = await events_until(session, idle())
    await session.close()

    assert "Accepted 2 tasks and started the run." in notes(events)
    assert {state.status for state in board_of(session).tasks} == {"completed"}


async def test_at_another_depth_drafts_proposed_hearing_a_reply_stay_drafts() -> None:
    session, _, launcher = session_for(roles=CONSULTING)
    launcher.planner_turns = [consults, chats, proposes_two]
    depth: PlannerDepth = "behaviour"
    await send(session, SetPlannerDepth(depth=depth))
    await send(session, SendMessage(agent=PLANNER, text="Add a fast flag."))
    events = await events_until(session, planner_finished(2))
    await session.close()

    assert not [note for note in notes(events) if note.startswith("Accepted")]
    assert {state.status for state in board_of(session).tasks} == {"draft"}
