import asyncio
from collections.abc import Callable

import pytest

from orbit.protocol import (
    AUTO_DONE,
    AUTO_PLANNED_NOTHING,
    PLANNER,
    AutoEnded,
    ConsultationAnswered,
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
    Script,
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


async def consults(call: Call) -> TurnEndReason:
    await call("consult", role=EXPERIMENTER, message="Check X")
    return "completed"


async def finishes(call: Call) -> TurnEndReason:
    await call("finish_goal", summary="Built.")
    return "completed"


def consults_until(gate: asyncio.Event) -> Script:
    async def turn(call: Call) -> TurnEndReason:
        await consults(call)
        await gate.wait()
        return "completed"

    return turn


def planner_finished(count: int) -> Callable[[Event], bool]:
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


def ended(events: list[Event]) -> list[AutoEnded]:
    return [event for event in events if isinstance(event, AutoEnded)]


@pytest.mark.parametrize(
    ("hearing", "outcome", "summary"),
    [(finishes, AUTO_DONE, "Built."), (chats, AUTO_PLANNED_NOTHING, "")],
    ids=["finishes", "plans-nothing"],
)
@pytest.mark.parametrize("answered_first", [False, True], ids=["later", "mid-turn"])
async def test_a_wake_up_turn_that_consults_is_judged_by_the_turn_hearing_the_reply(
    hearing: Script, outcome: str, summary: str, answered_first: bool
) -> None:
    session, _, launcher = session_for(claims_done, claims_done, roles=CONSULTING)
    gate = asyncio.Event()
    wake_up = consults_until(gate) if answered_first else consults
    launcher.planner_turns = [proposes_two, wake_up, chats, hearing]
    await send(session, SetPlannerDepth(depth="auto"))
    await send(session, SendMessage(agent=PLANNER, text="Add a fast flag."))
    events = await events_until(session, lambda event: isinstance(event, ConsultationAnswered))
    gate.set()
    events += await events_until(session, lambda event: isinstance(event, AutoEnded))
    await session.close()

    assert ended(events) == [AutoEnded(outcome=outcome, phases=1, summary=summary)]
    assert len(launcher.planner_turns) == 0
