from datetime import timedelta

from orbit.agent.domain.background_tests import IN_USE_WINDOW, NotInUse, RecentlyUsed
from orbit.protocol import (
    MANUAL_ORIGIN,
    PLANNER,
    CommandRefused,
    MessageSent,
    SendMessage,
    TaskSpec,
    TaskState,
)
from tests.agent_fakes import START, board_of, events_until, of_type, send, session_for
from tests.session_builders import saved, store_with


async def test_an_accepted_message_puts_the_workspace_in_use_for_the_window() -> None:
    session, _, _ = session_for(clock=lambda: START)
    await session.open_latest()
    await send(session, SendMessage(agent=PLANNER, text="Plan a flag."))
    await events_until(session, of_type(MessageSent))
    use = session.find_use_state()
    await session.close()

    assert use == RecentlyUsed(START + IN_USE_WINDOW)


async def test_a_refused_message_leaves_the_workspace_not_in_use() -> None:
    session, _, _ = session_for(clock=lambda: START)
    await session.open_latest()
    await send(session, SendMessage(agent="nobody", text="Plan a flag."))
    await events_until(session, of_type(CommandRefused))
    use = session.find_use_state()
    await session.close()

    assert use == NotInUse()


async def test_a_workspace_not_yet_opened_is_not_in_use() -> None:
    session, _, _ = session_for(clock=lambda: START)
    use = session.find_use_state()
    await session.close()

    assert use == NotInUse()


async def test_a_counted_task_that_ended_before_the_workspace_opened_doesnt_count() -> None:
    task = TaskState(
        id="t1",
        task=TaskSpec(prompt="Add a flag."),
        origin=MANUAL_ORIGIN,
        status="completed",
        ended_at=START - timedelta(minutes=10),
    )
    session, _, _ = session_for(store=store_with(saved("old", task)), clock=lambda: START)
    await session.open_latest()
    tasks = board_of(session).tasks
    use = session.find_use_state()
    await session.close()

    assert [state.id for state in tasks] == ["t1"]
    assert use == NotInUse()


async def test_a_counted_task_ending_after_the_workspace_opened_keeps_it_in_use() -> None:
    ended_at = START + timedelta(minutes=5)
    task = TaskState(
        id="t1",
        task=TaskSpec(prompt="Add a flag."),
        origin=MANUAL_ORIGIN,
        status="completed",
        ended_at=ended_at,
    )
    session, _, _ = session_for(store=store_with(saved("old", task)), clock=lambda: START)
    await session.open_latest()
    tasks = board_of(session).tasks
    use = session.find_use_state()
    await session.close()

    assert [state.id for state in tasks] == ["t1"]
    assert use == RecentlyUsed(ended_at + IN_USE_WINDOW)
