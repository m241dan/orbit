"""A project's own trigger fired by hand in a session: one with ``manual = true`` queues its
task, raising ``manual`` for it, and is among the triggers a refusal names; one without it is
refused as unknown."""

from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.triggers import Trigger
from orbit.protocol import (
    UNKNOWN,
    CommandAccepted,
    CommandRefused,
    Event,
    FireTrigger,
)
from tests.agent_fakes import TRIGGERS, board_of, events_until, refused, send, session_for

BROWSER = Trigger(
    on="manual", role="coder", prompt="Run the browser tests", manual=True, label="Browser tests"
)
"""A project's trigger the user fires by hand, as ``Browser tests``."""


async def fire(session: WorkspaceHost, name: str) -> list[Event]:
    """Fire the trigger ``name`` in ``session``; the events until it's answered."""
    await send(session, FireTrigger(trigger=name))
    return await events_until(
        session, lambda event: isinstance(event, CommandAccepted | CommandRefused)
    )


async def test_firing_a_projects_manual_trigger_queues_its_task() -> None:
    session, _, _ = session_for(triggers={**TRIGGERS, "browser": BROWSER})
    events = await fire(session, "browser")
    await session.close()
    assert isinstance(events[-1], CommandAccepted)
    tasks = [
        (state.task.role, state.origin, state.task.prompt) for state in board_of(session).tasks
    ]
    assert tasks == [("coder", "browser", "Run the browser tests")]


async def test_firing_a_projects_trigger_without_manual_is_refused_as_unknown() -> None:
    plain = BROWSER.model_copy(update={"manual": False})
    session, _, _ = session_for(triggers={**TRIGGERS, "browser": plain})
    events = await fire(session, "browser")
    await session.close()
    message = (
        "No trigger 'browser'; the triggers are super-review, knowledge-review, knowledge-sweep"
        " and overview."
    )
    assert events[-1] == refused(UNKNOWN, message)
    assert board_of(session).tasks == ()


async def test_a_refusal_names_a_projects_manual_trigger_among_the_triggers() -> None:
    session, _, _ = session_for(triggers={**TRIGGERS, "browser": BROWSER})
    events = await fire(session, "tidy")
    await session.close()
    message = (
        "No trigger 'tidy'; the triggers are super-review, knowledge-review, knowledge-sweep,"
        " overview and browser."
    )
    assert events[-1] == refused(UNKNOWN, message)
