"""The session's own business: settings, prompts to the planner, and the task list."""

import sys
from collections.abc import Sequence

import pytest

from orbit.agent.api import (
    ContainerSpawner,
    HostParts,
    VerificationStep,
    Workspace,
    WorkspaceHost,
    build_step_runner,
)
from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.planner import PlannerChat
from orbit.agent.application.ports import (
    ContainerPlace,
)
from orbit.agent.application.review_lane import ReviewLane
from orbit.agent.application.usage_monitor import UsageMonitor
from orbit.agent.application.work_turns import WorkTurns
from orbit.agent.application.workspace_host import NO_STEP_RUNNER
from orbit.agent.domain.verification import MAX_FALLBACK_FIXES, StepFailed
from orbit.protocol import (
    AGENT_FAILED,
    NOT_CONFIGURED,
    PLANNER,
    UNKNOWN,
    AddTask,
    BusyChanged,
    CancelTurn,
    CommandRefused,
    EditTask,
    ErrorOccurred,
    Event,
    HabitatChanged,
    Notice,
    SendMessage,
    Settings,
    SettingsChanged,
    Snapshot,
    StepState,
    TaskChanged,
    TaskSpec,
    TaskState,
    TurnEndReason,
    TurnFinished,
    TurnStarted,
    UpdateSettings,
    VerificationChanged,
    VerificationFinished,
)
from orbit.wording import NO_STEPS_NOTE
from tests.agent_fakes import (
    ACCEPTED,
    STEP,
    Call,
    Checking,
    FakeTree,
    Steps,
    build_host,
    chats,
    checking,
    close,
    events_until,
    greeting_only,
    idle,
    no_usage,
    of_type,
    payloads,
    planner_turn,
    queued,
    refused,
    send,
    session_for,
)
from tests.local_runtime import LocalRuntime
from tests.loop_quiet import quiet_within
from tests.waiting import eventually

PLANNER_IDLE = BusyChanged(busy=False, lane="planner")


async def fails(call: Call) -> TurnEndReason:
    raise RuntimeError("boom")


async def collect_run(session: WorkspaceHost) -> list[Event]:
    """Events until the planner goes idle, ignoring settings announcements and snapshots."""
    return await events_until(session, idle("planner"), skip=(SettingsChanged, Snapshot))


def turns(events: list[Event]) -> list[Event]:
    """The turns' starts and ends, and the busy notices around them."""
    kinds = TurnStarted | TurnFinished | BusyChanged | ErrorOccurred
    return [e for e in events if isinstance(e, kinds)]


async def test_a_prompt_starts_a_turn_of_the_planner() -> None:
    session, _, launcher = session_for()
    launcher.planner_turns = [chats]
    await send(session, SendMessage(agent=PLANNER, text="hello"))
    events = await collect_run(session)

    [launch] = launcher.launches  # The planner's launcher was asked to converse.
    assert launch.agent.role == "planner" and launch.prompt.endswith("\n\nhello")
    assert [e.type for e in turns(events)] == [
        "busy_changed",
        "turn_started",
        "turn_finished",
        "busy_changed",
    ]
    assert turns(events)[0] == BusyChanged(busy=True, lane="planner")
    assert any(isinstance(e, TurnFinished) and e.reason == "completed" for e in events)


async def test_agents_are_launched_for_the_hosts_workspace_in_its_open_session() -> None:
    parts = {"workspace_id": "workspace-1", "new_id": lambda: "session-7"}
    session, launcher = build_host(parts=parts)
    launcher.planner_turns = [chats]
    await send(session, SendMessage(agent=PLANNER, text="hello"))
    await collect_run(session)

    [launch] = launcher.launches
    assert (launch.workspace_id, launch.session_id) == ("workspace-1", "session-7")


def only_state_queued(session: WorkspaceHost) -> bool:
    """Whether the session has nothing but changes of its state and what else answers its
    greeting queued for its frontend."""
    return all(greeting_only(event) for event in queued(session))


async def test_a_prompt_without_a_planner_is_refused() -> None:
    session = WorkspaceHost()
    await send(session, SendMessage(agent=PLANNER, text="hello"))
    events = await events_until(session, of_type(CommandRefused), skip=(HabitatChanged,))
    assert isinstance(events[0], Snapshot)
    assert events[1:] == [
        Notice(message=NO_STEPS_NOTE),
        PLANNER_IDLE,
        refused(NOT_CONFIGURED, "Planning needs agents and a planner role."),
    ]


async def test_session_reports_the_planners_errors() -> None:
    session, _, launcher = session_for()
    launcher.planner_turns = [fails]
    await send(session, SendMessage(agent=PLANNER, text="hello"))
    events = turns(await collect_run(session))

    started = events[1]
    assert isinstance(started, TurnStarted)
    turn_id = started.turn_id
    assert started.agent_id == "agent-1"  # The planner's, from its AgentStarted.
    assert events[2:] == [
        ErrorOccurred(turn_id=turn_id, agent_id="agent-1", code=AGENT_FAILED, message="boom"),
        TurnFinished(turn_id=turn_id, agent_id="agent-1", reason="error"),
        PLANNER_IDLE,
    ]


async def test_cancel_without_a_turn_is_a_noop() -> None:
    session, _, launcher = session_for()
    launcher.planner_turns = [chats]
    await send(session, CancelTurn(lane="planner"))
    await send(session, SendMessage(agent=PLANNER, text="hello"))
    events = await collect_run(session)
    assert any(isinstance(e, TurnFinished) and e.reason == "completed" for e in events)


async def test_session_snapshots_its_initial_settings() -> None:
    settings = Settings(model="opus", tool_access="off")
    session = WorkspaceHost(HostParts(settings=settings))
    assert session.settings == settings
    stream = payloads(session)
    snapshot = await anext(stream)
    assert isinstance(snapshot, Snapshot)
    assert (snapshot.settings, snapshot.model_choices, snapshot.model_ids) == (settings, (), {})
    assert await anext(stream) == Notice(message=NO_STEPS_NOTE)
    assert only_state_queued(session)


async def test_the_planner_takes_the_model_from_updated_settings() -> None:
    session, _, launcher = session_for()
    launcher.planner_turns = [chats, chats]
    stream = payloads(session)
    assert isinstance(await anext(stream), Snapshot)

    await send(session, SendMessage(agent=PLANNER, text="one"))
    await collect_run(session)
    new = Settings(model="opus", tool_access="full")
    await send(session, UpdateSettings(settings=new))
    assert await anext(stream) == SettingsChanged(settings=new)
    await send(session, SendMessage(agent=PLANNER, text="two"))
    await collect_run(session)

    assert [launch.settings.model for launch in launcher.launches] == [None, "opus"]
    # Tool access sets new tasks' default; the planner keeps its role's.
    assert len({launch.settings.tool_access for launch in launcher.launches}) == 1
    assert session.settings == new


async def test_adding_a_task_publishes_the_board_and_editing_it_publishes_the_task() -> None:
    session = WorkspaceHost()
    # Every workspace's habitat is detected as it opens, apart from what's asked here.
    stream = (e async for e in payloads(session) if not isinstance(e, HabitatChanged))
    assert isinstance(await anext(stream), Snapshot)
    assert await anext(stream) == Notice(message=NO_STEPS_NOTE)

    await send(session, AddTask(task=TaskSpec(prompt="one")))
    [added] = (await anext(stream)).tasks  # type: ignore[union-attr]
    assert added == TaskState(id=added.id, task=TaskSpec(prompt="one"))
    assert await anext(stream) == ACCEPTED

    edited = TaskSpec(prompt="one!", settings=Settings(tool_access="off"))
    await send(session, EditTask(task_id=added.id, task=edited))
    assert await anext(stream) == TaskChanged(task=TaskState(id=added.id, task=edited))
    assert await anext(stream) == ACCEPTED

    await send(session, EditTask(task_id="nope", task=edited))
    assert await anext(stream) == refused(UNKNOWN, "No task with id 'nope'.")


async def test_a_turn_started_as_the_last_ends_is_not_reported_idle() -> None:
    session, _, launcher = session_for()
    launcher.planner_turns = [chats, chats]
    await send(session, SendMessage(agent=PLANNER, text="one"))
    # The race sits between the task ending and its done-callback reporting idle, which no
    # event marks: TurnFinished comes before the end, BusyChanged after the callback.
    turn = planner_turn(session)
    assert turn is not None
    await eventually(turn.done, poll=0)
    # The first turn is done but hasn't reported idle yet when the second starts.
    await send(session, SendMessage(agent=PLANNER, text="two"))
    events = await collect_run(session)
    assert [e for e in events if isinstance(e, BusyChanged)] == [
        BusyChanged(busy=True, lane="planner"),
        BusyChanged(busy=True, lane="planner"),
        PLANNER_IDLE,
    ]
    assert [e.type for e in events].count("turn_finished") == 2


RUN_IN_CONTAINERS = build_step_runner(ContainerSpawner(LocalRuntime()))
"""Runs verification steps in the containers a local stand-in runtime starts."""


def verified(
    steps: Sequence[VerificationStep],
    fallback_fixes: int = MAX_FALLBACK_FIXES,
    workspace: Workspace | None = None,
) -> Checking:
    """The task checks ``steps``, run in containers."""
    return checking(tuple(steps), RUN_IN_CONTAINERS, workspace, fallback_fixes)


FAILING_STEP = VerificationStep(
    name="always fails", command=(sys.executable, "-c", "print('nope'); raise SystemExit(1)")
)


async def test_session_snapshots_its_verification_steps() -> None:
    session, _, _ = session_for(verification=verified((FAILING_STEP,)))
    assert session.verification == verified((FAILING_STEP,)).verification
    snapshot = await anext(payloads(session))
    assert isinstance(snapshot, Snapshot)
    assert snapshot.steps == (StepState(name="always fails"),)
    assert only_state_queued(session)
    await session.close()


async def test_verification_without_steps_notes_that_nothing_is_verified() -> None:
    session = WorkspaceHost(HostParts(verification=verified(()).verification))
    assert session.verification == verified(()).verification
    stream = payloads(session)
    snapshot = await anext(stream)
    assert isinstance(snapshot, Snapshot) and snapshot.steps == ()
    assert await anext(stream) == Notice(message=NO_STEPS_NOTE)
    assert only_state_queued(session)


async def test_a_host_given_no_verification_has_no_steps_and_fails_a_step_it_is_asked_to_run() -> (
    None
):
    host = WorkspaceHost()
    snapshot = await anext(payloads(host))
    assert isinstance(snapshot, Snapshot) and snapshot.steps == ()
    assert await host.verification.run_step(
        STEP, "/work", ContainerPlace("c", "/work")
    ) == StepFailed(NO_STEP_RUNNER)


async def test_session_notes_its_workspace_at_startup() -> None:
    session = WorkspaceHost(HostParts(workspace="/code/project"))
    stream = payloads(session)
    assert isinstance(await anext(stream), Snapshot)
    assert await anext(stream) == Notice(message="Workspace: /code/project")
    assert await anext(stream) == Notice(message=NO_STEPS_NOTE)
    assert only_state_queued(session)


async def test_planner_turns_are_not_verified() -> None:
    session, _, launcher = session_for(verification=verified((FAILING_STEP,)))
    launcher.planner_turns = [chats]
    await send(session, SendMessage(agent=PLANNER, text="hello"))
    events = await collect_run(session)

    assert not any(isinstance(e, VerificationChanged | VerificationFinished) for e in events[1:])
    await quiet_within(0.01)
    assert only_state_queued(session)


def record_stops(monkeypatch: pytest.MonkeyPatch, failing: str = "") -> list[str]:
    """The parts of a session in the order closing stops them; ``failing`` raises as it stops."""
    stopped: list[str] = []
    parts: dict[str, type] = {
        "usage": UsageMonitor,
        "review": ReviewLane,
        "turns": WorkTurns,
        "planner": PlannerChat,
        "host": AgentDesk,
    }
    for name, part in parts.items():
        method = "stop" if part is AgentDesk else "close"

        async def stop(self: object, name: str = name) -> None:
            stopped.append(name)
            if name == failing:
                raise ValueError(f"{name} broke")

        monkeypatch.setattr(part, method, stop)
    return stopped


def full_session() -> WorkspaceHost:
    """A session with every part closing stops: usage, reviews and a planner."""
    session, _, _ = session_for(
        verification=checking((STEP,), Steps()),
        tree=FakeTree(),
        opens_session=True,
        usage=no_usage,
        review=True,
    )
    return session


async def test_closing_stops_the_turns_even_if_the_review_lane_fails_then_raises_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stopped = record_stops(monkeypatch, failing="review")

    with pytest.raises(ValueError, match="review broke"):
        await close(full_session())

    assert stopped == ["usage", "review", "turns", "planner", "planner", "host"]


async def test_closing_stops_the_background_then_the_turns_then_the_planner_then_the_host(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stopped = record_stops(monkeypatch)

    await close(full_session())

    assert stopped == ["usage", "review", "turns", "planner", "planner", "host"]


async def test_closing_stops_every_part_even_if_one_fails_then_raises_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stopped = record_stops(monkeypatch, failing="turns")

    with pytest.raises(ValueError, match="turns broke"):
        await close(full_session())

    assert stopped == ["usage", "review", "turns", "planner", "planner", "host"]


async def test_closing_closes_the_host_even_if_the_usage_monitor_fails_then_raises_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stopped = record_stops(monkeypatch, failing="usage")

    with pytest.raises(ValueError, match="usage broke"):
        await close(full_session())

    assert stopped == ["usage", "review", "turns", "planner", "planner", "host"]
