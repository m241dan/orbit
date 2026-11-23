"""Tasks without verification steps: a workspace opening with no steps queues nothing and
greets saying so, and the tasks a trigger queues run in their lanes, with no note that they
wait; a host given no verification runs them too. (A run the user asks for without steps lands
its task unverified, in ``test_task_runs``.)"""

import asyncio

from orbit.agent import NO_STEPS_NOTE
from orbit.protocol import (
    CODER,
    SUPER_LENS_REVIEWERS,
    SUPER_REVIEW,
    Event,
    FireTrigger,
    Notice,
    TaskSpec,
)
from tests.agent_fakes import (
    FakeTree,
    Steps,
    agent_exited,
    board_of,
    checked,
    claims_done,
    events_until,
    no_steps,
    payloads,
    run,
    send,
    session_for,
    settle,
    settled,
    statuses,
)
from tests.connection_helpers import quiet

CODE = TaskSpec(prompt="Add a flag.")


def notes(events: list[Event]) -> list[str]:
    """What the notices among ``events`` say."""
    return [event.message for event in events if isinstance(event, Notice)]


async def test_opening_without_steps_queues_nothing_and_says_how_to_set_them_up() -> None:
    session, _, launcher = session_for(
        claims_done, verification=no_steps(), tree=FakeTree(), check_at_startup=True
    )
    events = await quiet(payloads(session))
    await session.close()

    assert Notice(message=NO_STEPS_NOTE) in events
    assert board_of(session).tasks == ()
    assert launcher.launches == []


async def test_opening_with_steps_queues_nothing() -> None:
    session, _, launcher = session_for(
        claims_done,
        verification=checked(Steps(True, True)),
        tree=FakeTree(),
        check_at_startup=True,
    )
    await events_until(session, agent_exited("startup-check"))
    await settled()
    await session.close()

    assert board_of(session).tasks == ()
    assert launcher.launches == []


async def test_without_steps_a_triggered_super_review_runs_in_its_lane_with_no_waiting_note() -> (
    None
):
    session, _, _ = session_for(
        *(claims_done,) * len(SUPER_LENS_REVIEWERS),
        tree=FakeTree(),
        review=True,
        verification=no_steps(),
    )
    await send(session, FireTrigger(trigger=SUPER_REVIEW))
    events = await asyncio.wait_for(settle(session), 10)
    await session.close()

    assert statuses(events) == ["completed"] * len(SUPER_LENS_REVIEWERS)
    assert not [note for note in notes(events) if "waits" in note]


async def test_given_no_verification_opening_starts_nothing_and_runs_run() -> None:
    session, _, launcher = session_for(claims_done, check_at_startup=True)
    events = await run(session, CODE)
    await session.close()

    assert statuses(events) == ["completed"]
    assert [launch.agent.role for launch in launcher.launches] == [CODER]


def test_the_startup_note_says_to_set_steps_up_with_the_planner() -> None:
    assert NO_STEPS_NOTE == "No verification steps — work with the planner to set them up."
