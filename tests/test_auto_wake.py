"""The auto depth's phases in a whole session: once the tasks an auto turn accepted have landed
and the session is idle, the planner hears what landed and what failed, once, and a planner that
marks the goal done with ``finish_goal`` ends it with a notice and ``AutoEnded``."""

import asyncio

from orbit.agent.application.ports import Reply
from orbit.agent.domain.autopilot import FINISH_GOAL_REFUSAL
from orbit.protocol import (
    PLANNER,
    AutoEnded,
    Event,
    Notice,
    SendMessage,
    SetPlannerDepth,
    TurnEndReason,
)
from tests.agent_fakes import (
    Call,
    Script,
    ScriptedLauncher,
    chats,
    claims_done,
    events_until,
    gated_planner,
    gives_up,
    idle,
    of_type,
    proposes_two,
    send,
    session_for,
    settled,
)
from tests.waiting import eventually

PHASE_1 = "Phase 1 has finished. Landed: Add the flag; Document it."
"""The start of the note waking the planner once both drafts of :func:`proposes_two` landed."""


def planner_prompts(launcher: ScriptedLauncher) -> list[str]:
    """The prompts of ``launcher``'s planner turns, in order."""
    return [launch.prompt for launch in launcher.launches if launch.agent.role == PLANNER]


def woken(launcher: ScriptedLauncher) -> list[str]:
    """The prompts of ``launcher``'s planner turns that woke it for a phase."""
    return [prompt for prompt in planner_prompts(launcher) if "has finished." in prompt]


def finishes(replies: list[Reply], summary: str = "The flag works.") -> Script:
    """A planner turn that marks the goal done with ``summary``, noting orbit's reply in
    ``replies``."""

    async def script(call: Call) -> TurnEndReason:
        replies.append(await call("finish_goal", summary=summary))
        return "completed"

    return script


async def test_the_planner_hears_once_that_the_phase_landed() -> None:
    session, _, launcher = session_for(claims_done, claims_done)
    launcher.planner_turns = [proposes_two, chats, chats]
    await send(session, SetPlannerDepth(depth="auto"))
    await send(session, SendMessage(agent=PLANNER, text="Add a fast flag."))
    await eventually(lambda: len(planner_prompts(launcher)) == 2)
    await settled()
    assert len(woken(launcher)) == 1
    assert PHASE_1 in woken(launcher)[0]
    assert len(planner_prompts(launcher)) == 2
    await session.close()


async def test_a_task_that_gave_up_is_listed_as_failed_with_its_reason() -> None:
    session, _, launcher = session_for(claims_done, gives_up)
    launcher.planner_turns = [proposes_two, chats]
    await send(session, SetPlannerDepth(depth="auto"))
    await send(session, SendMessage(agent=PLANNER, text="Add a fast flag."))
    await eventually(lambda: len(woken(launcher)) == 1)
    note = "Landed: Add the flag. Failed: Document it (Gave up: blocked)."
    assert note in woken(launcher)[0]
    await session.close()


async def test_the_wake_up_waits_for_a_planner_turn_running() -> None:
    coding, pondering = asyncio.Event(), asyncio.Event()

    async def codes_slowly(call: Call) -> TurnEndReason:
        await coding.wait()
        return await claims_done(call)

    session, _, launcher = session_for(claims_done, codes_slowly)
    launcher.planner_turns = [proposes_two, gated_planner(pondering), chats]
    await send(session, SetPlannerDepth(depth="auto"))
    await send(session, SendMessage(agent=PLANNER, text="Add a fast flag."))
    await eventually(lambda: len(launcher.launches) == 3)  # The planner, then both coders.
    await send(session, SendMessage(agent=PLANNER, text="How is it going?"))
    coding.set()
    await events_until(session, idle())
    await settled()
    assert woken(launcher) == []
    pondering.set()
    await eventually(lambda: len(woken(launcher)) == 1)
    assert PHASE_1 in planner_prompts(launcher)[2]
    await session.close()


async def test_finish_goal_ends_the_goal_with_a_notice_and_auto_ended_once_idle() -> None:
    replies: list[Reply] = []
    session, _, launcher = session_for(claims_done, claims_done)
    launcher.planner_turns = [proposes_two, finishes(replies), chats]
    await send(session, SetPlannerDepth(depth="auto"))
    await send(session, SendMessage(agent=PLANNER, text="Add a fast flag."))
    events: list[Event] = await events_until(session, of_type(AutoEnded))
    await settled()
    assert replies == [Reply("Marked the goal done.")]
    assert [e for e in events if isinstance(e, AutoEnded)] == [
        AutoEnded(outcome="done", phases=1, summary="The flag works.")
    ]
    done = "Auto: the goal is done after 1 phase. The flag works."
    assert done in [e.message for e in events if isinstance(e, Notice)]
    assert len(planner_prompts(launcher)) == 2
    await session.close()


async def test_finish_goal_at_another_depth_is_refused() -> None:
    replies: list[Reply] = []
    session, _, launcher = session_for()
    launcher.planner_turns = [finishes(replies)]
    await send(session, SendMessage(agent=PLANNER, text="Add a fast flag."))
    await events_until(session, idle(PLANNER))
    assert replies == [Reply(FINISH_GOAL_REFUSAL, is_error=True)]
    await session.close()
