"""An auto planner turn cut off by a usage limit carries on by itself in a whole session: it
waits until the reset, carries on in the same conversation, and its drafts are accepted and run
once the turn carrying on completes, unless the planner's conversation is reset, its turn or the
work is cancelled, it's messaged, its depth leaves ``auto`` or the session is switched meanwhile.
An outage it's cut off by waits on the backoff the runs share."""

import asyncio
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta

from orbit.agent.api import Role, WorkspaceHost
from orbit.agent.application.limit_pause import LimitPause
from orbit.agent.domain.autopilot import CARRY_ON_CANCELLED_NOTE, CARRYING_ON_NOTE
from orbit.agent.domain.runtimes import Failure
from orbit.agent.domain.usage_limits import outage_delay, word_time
from orbit.protocol import (
    EXPERIMENTER,
    PLANNER,
    CancelTurn,
    Event,
    NewSession,
    Notice,
    ResetConversation,
    SendMessage,
    SetPlannerDepth,
    TaskSpec,
    TurnEndReason,
)
from tests.agent_fakes import (
    ROLES,
    Call,
    Script,
    ScriptedLauncher,
    board_of,
    chats,
    claims_done,
    events_until,
    gated_planner,
    idle,
    proposes_two,
    run,
    send,
    session_for,
    settled,
)

START = datetime(2026, 10, 21, 17, 0, tzinfo=UTC)
RESET = datetime(2026, 10, 21, 18, 0, tzinfo=UTC)
LIMIT = "You've hit your session limit · resets 6pm (UTC)"
ACCEPTED = "Accepted 2 tasks and started the run."
CARRY_ON_TEXT = "carry on from where you stopped"
SHARING = {
    **ROLES,
    EXPERIMENTER: ROLES[PLANNER].model_copy(update={"instructions": "You experiment."}),
}
"""The built-in roles, with an experimenter taking its turns in the planner's lane."""
OVERLOADED = 'API Error: 529 {"type":"error","error":{"type":"overloaded_error"}}'


class Clock:
    """A clock standing at :data:`START` until moved, whose sleeps last until it's moved past
    their end."""

    def __init__(self) -> None:
        self.now = START
        self._moved = asyncio.Event()

    async def sleep(self, duration: timedelta) -> None:
        end = self.now + duration
        while self.now < end:
            await self._moved.wait()

    def move_to(self, at: datetime) -> None:
        self.now = at
        moved, self._moved = self._moved, asyncio.Event()
        moved.set()

    @property
    def pause(self) -> LimitPause:
        return LimitPause(now=lambda: self.now, sleep=self.sleep)


def notes(events: list[Event]) -> list[str]:
    return [event.message for event in events if isinstance(event, Notice)]


def said(message: str) -> Callable[[Event], bool]:
    """Whether an event is the notice ``message``."""
    return lambda event: isinstance(event, Notice) and event.message == message


def planner_launches(launcher: ScriptedLauncher) -> int:
    """How many of ``launcher``'s launches were the planner's turns."""
    return sum(launch.agent.role == PLANNER for launch in launcher.launches)


def fails(launcher: ScriptedLauncher, message: str) -> Script:
    """A script whose turn ends in error with ``message``, as the CLI reports it."""

    async def script(call: Call) -> TurnEndReason:
        launcher.turn_errors.append(message)
        return "error"

    return script


async def cut_off(
    clock: Clock, roles: Mapping[str, Role] = ROLES
) -> tuple[WorkspaceHost, ScriptedLauncher, list[Event]]:
    """A session with agents in ``roles`` whose auto planner turn proposed two drafts and was
    cut off by the usage limit, waiting to carry on at :data:`RESET` on ``clock``, its launcher
    and its events."""
    session, _, launcher = session_for(claims_done, claims_done, pause=clock.pause, roles=roles)
    launcher.failures[LIMIT] = Failure("usage_limit", resets_at=RESET)
    launcher.planner_turns = [proposes_two, chats]
    launcher.planner_errors = [LIMIT]
    await send(session, SetPlannerDepth(depth="auto"))
    await send(session, SendMessage(agent=PLANNER, text="Add a fast flag."))
    events = await events_until(session, idle(PLANNER))
    await settled()
    return session, launcher, events


async def test_a_limited_auto_turn_carries_on_at_the_reset_and_its_drafts_then_run() -> None:
    clock = Clock()
    session, launcher, events = await cut_off(clock)
    waiting = (
        "The planner hit Claude's usage limit; it carries on by itself at Wed 21 Oct 18:00 UTC."
    )
    assert waiting in notes(events)
    assert {state.status for state in board_of(session).tasks} == {"draft"}
    clock.move_to(RESET)
    events = await events_until(session, idle())
    assert CARRYING_ON_NOTE in notes(events)
    assert "Accepted 2 tasks and started the run." in notes(events)
    assert {state.status for state in board_of(session).tasks} == {"completed"}
    assert launcher.launches[-3].prompt.endswith(
        "Your last turn was cut off by the usage limit; carry on from where you stopped."
    )
    await session.close()


async def test_resetting_the_planners_conversation_drops_the_wait_and_its_drafts() -> None:
    clock = Clock()
    session, launcher, _ = await cut_off(clock)
    launches = len(launcher.launches)
    await send(session, ResetConversation(agent=PLANNER))
    clock.move_to(RESET)
    await settled()
    assert len(launcher.launches) == launches
    assert {state.status for state in board_of(session).tasks} == {"draft"}
    await send(session, SendMessage(agent=PLANNER, text="Anything else?"))
    events = await events_until(session, idle(PLANNER))
    assert ACCEPTED not in notes(events)
    assert {state.status for state in board_of(session).tasks} == {"draft"}
    await session.close()


async def test_resetting_the_planner_drops_a_carry_on_waiting_for_its_lane() -> None:
    clock = Clock()
    session, launcher, _ = await cut_off(clock, roles=SHARING)
    gate = asyncio.Event()
    launcher.planner_turns = [gated_planner(gate), chats]  # The second if it carried on.
    await send(session, SendMessage(agent=EXPERIMENTER, text="Try X."))
    clock.move_to(RESET)
    await events_until(session, said(CARRYING_ON_NOTE))
    await send(session, ResetConversation(agent=PLANNER))
    gate.set()
    events = await events_until(session, idle(PLANNER))
    await settled()
    assert not any(CARRY_ON_TEXT in launch.prompt for launch in launcher.launches)
    assert ACCEPTED not in notes(events)
    assert {state.status for state in board_of(session).tasks} == {"draft"}
    await session.close()


async def test_resetting_another_roles_conversation_leaves_the_wait() -> None:
    clock = Clock()
    session, _, _ = await cut_off(clock)
    await send(session, ResetConversation(agent=EXPERIMENTER))
    clock.move_to(RESET)
    events = await events_until(session, idle())
    assert CARRYING_ON_NOTE in notes(events)
    assert "Accepted 2 tasks and started the run." in notes(events)
    await session.close()


async def test_cancelling_the_work_says_the_planner_wont_carry_on_and_it_doesnt() -> None:
    clock = Clock()
    session, launcher, _ = await cut_off(clock)
    launches = planner_launches(launcher)
    await send(session, CancelTurn())
    await events_until(session, said(CARRY_ON_CANCELLED_NOTE))
    clock.move_to(RESET)
    await settled()
    assert planner_launches(launcher) == launches
    await session.close()


async def test_cancelling_the_planners_lane_ends_the_wait_as_a_cancelled_turn() -> None:
    clock = Clock()
    session, launcher, _ = await cut_off(clock)
    launches = planner_launches(launcher)
    await send(session, CancelTurn(lane=PLANNER))
    unaccepted = "The planner's turn ended (cancelled), so its 2 drafts weren't accepted."
    await events_until(session, said(unaccepted))
    clock.move_to(RESET)
    await settled()
    assert planner_launches(launcher) == launches
    assert {state.status for state in board_of(session).tasks} == {"draft"}
    await session.close()


async def test_a_message_to_the_planner_runs_in_place_of_carrying_on() -> None:
    clock = Clock()
    session, launcher, _ = await cut_off(clock)
    launcher.planner_turns += [chats, chats]  # The phase's wake-up, and carrying on as well.
    await send(session, SendMessage(agent=PLANNER, text="Also a slow flag."))
    await events_until(session, idle())
    clock.move_to(RESET)
    await settled()
    assert not any(CARRY_ON_TEXT in launch.prompt for launch in launcher.launches)
    await session.close()


async def test_a_depth_changed_away_from_auto_drops_the_wait() -> None:
    clock = Clock()
    session, launcher, _ = await cut_off(clock)
    launches = planner_launches(launcher)
    await send(session, SetPlannerDepth(depth="product"))
    clock.move_to(RESET)
    await settled()
    assert planner_launches(launcher) == launches
    await session.close()


async def test_switching_the_session_drops_the_wait() -> None:
    clock = Clock()
    session, launcher, _ = await cut_off(clock)
    launches = planner_launches(launcher)
    await send(session, NewSession(name="other"))
    clock.move_to(RESET)
    await settled()
    assert planner_launches(launcher) == launches
    await session.close()


async def test_a_planner_outage_after_a_runs_on_its_runtime_waits_on_the_shared_backoff() -> None:
    clock = Clock()
    session, _, launcher = session_for(pause=clock.pause)
    launcher.scripts.append(fails(launcher, OVERLOADED))
    await run(session, TaskSpec(prompt="Code it."))
    launcher.planner_turns = [proposes_two]
    launcher.planner_errors = [OVERLOADED]
    await send(session, SetPlannerDepth(depth="auto"))
    await send(session, SendMessage(agent=PLANNER, text="Add a fast flag."))
    events = await events_until(session, idle(PLANNER))
    at = word_time(START + outage_delay(1))
    waiting = f"Claude's API isn't answering; the planner carries on by itself at {at}."
    assert waiting in notes(events)
    await session.close()
