"""An auto planner turn cut off by a usage limit carries on by itself in a whole session: it
waits until the reset, carries on in the same conversation, and its drafts are accepted and run
once the turn carrying on completes, unless the planner's conversation is reset meanwhile."""

import asyncio
from datetime import UTC, datetime, timedelta

from orbit.agent import WorkspaceHost
from orbit.agent.application.limit_pause import LimitPause
from orbit.agent.domain.autopilot import CARRYING_ON_NOTE
from orbit.agent.domain.runtimes import Failure
from orbit.protocol import (
    EXPERIMENTER,
    PLANNER,
    Event,
    Notice,
    ResetConversation,
    SendMessage,
    SetPlannerDepth,
)
from tests.agent_fakes import (
    ScriptedLauncher,
    board_of,
    chats,
    claims_done,
    events_until,
    idle,
    proposes_two,
    send,
    session_for,
    settled,
)

START = datetime(2026, 10, 21, 17, 0, tzinfo=UTC)
RESET = datetime(2026, 10, 21, 18, 0, tzinfo=UTC)
LIMIT = "You've hit your session limit · resets 6pm (UTC)"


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


async def cut_off(clock: Clock) -> tuple[WorkspaceHost, ScriptedLauncher, list[Event]]:
    """A session whose auto planner turn proposed two drafts and was cut off by the usage
    limit, waiting to carry on at :data:`RESET` on ``clock``, its launcher and its events."""
    session, _, launcher = session_for(claims_done, claims_done, pause=clock.pause)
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
