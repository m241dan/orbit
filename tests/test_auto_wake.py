"""The auto depth's phases in a whole session: once the tasks an auto turn accepted have landed
and the session is idle, the planner hears what landed and what failed, once, and a planner that
marks the goal done with ``finish_goal`` ends it with a notice and ``AutoEnded``."""

import asyncio

from orbit.agent.application.ports import Reply
from orbit.agent.domain.autopilot import FINISH_GOAL_REFUSAL
from orbit.agent.domain.sessions import SavedAutopilot
from orbit.protocol import (
    PLANNER,
    ActivateSession,
    AutoEnded,
    CancelTurn,
    Event,
    NewSession,
    Notice,
    RunTasks,
    SendMessage,
    SetPlannerDepth,
    TaskSpec,
    TaskState,
    TurnEndReason,
)
from tests.agent_fakes import (
    Call,
    FakeStore,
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
    queued,
    send,
    session_for,
    settled,
)
from tests.session_builders import opened, saved, store_with, switching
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


def armed_session(**autopilot: object) -> FakeStore:
    """A store holding the session ``auth``, saved at the auto depth with tasks 3 and 4 pending
    and the auto state ``autopilot``."""
    tasks = [
        TaskState(id=task_id, task=TaskSpec(prompt=f"Task {task_id}\n\nDo it."), status="pending")
        for task_id in ("3", "4")
    ]
    saved_auto = SavedAutopilot.model_validate(autopilot)
    return store_with(saved("auth", *tasks, planner_depth="auto", autopilot=saved_auto))


async def test_a_reopened_phase_starts_nothing_and_wakes_once_its_run_lands() -> None:
    store = armed_session(finished=1, in_a_row=1, armed=["3", "4"])
    session, launcher = switching(store, claims_done, claims_done, reviews=False)
    launcher.planner_turns = [chats]
    await opened(session, ActivateSession(session="auth"))
    await settled()
    assert launcher.launches == []
    await send(session, RunTasks())
    await eventually(lambda: len(woken(launcher)) == 1)
    assert "Phase 2 has finished. Landed: Task 3; Task 4." in woken(launcher)[0]
    await session.close()


async def test_a_session_reopened_after_finish_goal_doesnt_wake() -> None:
    store = armed_session(finished=1, in_a_row=1, summary="Built.")
    session, launcher = switching(store, reviews=False)
    events = await opened(session, ActivateSession(session="auth"))
    await settled()
    assert launcher.launches == []
    assert [e for e in events if isinstance(e, AutoEnded)] == []
    await session.close()


async def test_switching_away_saves_the_phase_count_and_the_armed_tasks() -> None:
    store = armed_session(finished=1, in_a_row=1, armed=["3", "4"])
    session, _ = switching(store, reviews=False)
    await opened(session, ActivateSession(session="auth"))
    await opened(session, NewSession())
    left = next(record for record in store.saved if record.id == "auth")
    assert left.autopilot == SavedAutopilot(finished=1, in_a_row=1, armed=("3", "4"))
    await session.close()


def saved_goal(store: FakeStore) -> SavedAutopilot | None:
    """The auto state the session ``auth`` was last saved with in ``store``."""
    return [record for record in store.saved if record.id == "auth"][-1].autopilot


async def test_quitting_mid_phase_saves_the_goal_as_it_is() -> None:
    store = armed_session(finished=1, in_a_row=1, armed=["3", "4"])
    session, launcher = switching(store, reviews=False)
    launcher.planner_turns = [gated_planner(asyncio.Event())]
    await opened(session, ActivateSession(session="auth"))
    await send(session, SendMessage(agent=PLANNER, text="Carry on."))
    await eventually(lambda: len(planner_prompts(launcher)) == 1)
    await session.close()
    assert saved_goal(store) == SavedAutopilot(finished=1, armed=("3", "4"))


async def ended_on_idle(store: FakeStore, *scripts: Script) -> None:
    """Open the session ``auth`` in ``store``, run its tasks through agents playing
    ``scripts`` until auto ends as the session goes idle, and close it with nothing else
    happening."""
    session, _ = switching(store, *scripts, reviews=False)
    await opened(session, ActivateSession(session="auth"))
    await send(session, RunTasks())
    await events_until(session, of_type(AutoEnded))
    await session.close()


async def auto_ends_after_reopening(store: FakeStore) -> list[AutoEnded]:
    """The ``AutoEnded`` events once the session ``auth`` in ``store`` reopens and runs."""
    session, _ = switching(store, reviews=False)
    await opened(session, ActivateSession(session="auth"))
    await send(session, RunTasks())
    await settled()
    ended = [event for event in queued(session) if isinstance(event, AutoEnded)]
    await session.close()
    return ended


async def test_a_goal_done_as_the_session_went_idle_doesnt_end_again_once_reopened() -> None:
    store = armed_session(finished=1, in_a_row=1, armed=["3", "4"], summary="Built.")
    await ended_on_idle(store, claims_done, claims_done)
    assert saved_goal(store) is None
    assert await auto_ends_after_reopening(store) == []


async def test_auto_stopped_as_the_session_went_idle_doesnt_stop_again_once_reopened() -> None:
    store = armed_session(finished=1, in_a_row=1, armed=["3", "4"])
    await ended_on_idle(store, gives_up, gives_up)
    assert await auto_ends_after_reopening(store) == []


async def test_stopping_the_work_saves_the_wake_up_disarmed() -> None:
    store = armed_session(finished=1, in_a_row=1, armed=["3", "4"])
    session, _ = switching(store, reviews=False)
    await opened(session, ActivateSession(session="auth"))
    await send(session, CancelTurn())
    await eventually(lambda: saved_goal(store) == SavedAutopilot(finished=1, in_a_row=1))
    await session.close()
