"""A seat per conversational role: a project's own conversational role, beside the planner,
answers in its own lane, keeps its own conversation and settings across saves and resets, and is
messaged, reset and stopped by name."""

import asyncio

import pytest

from orbit.agent import ControlPlane, HostParts, WorkspaceHost
from orbit.agent.application.conversation_seats import ConversationSeats
from orbit.agent.application.desk import AgentDesk
from orbit.agent.application.planner_seat import SeatHooks
from orbit.agent.application.tasks import Tasks
from orbit.agent.domain.board import TaskBoard
from orbit.agent.domain.refusals import Refused
from orbit.agent.domain.roles import Role
from orbit.agent.domain.sessions import SavedConversation
from orbit.protocol import (
    BUSY,
    EXPERIMENTER,
    INVALID,
    NOT_CONFIGURED,
    PLANNER,
    UNKNOWN,
    ActivateSession,
    AgentStarted,
    BusyChanged,
    CancelAgent,
    CancelTurn,
    Catalog,
    Command,
    CommandRefused,
    ConversationReset,
    Event,
    NewSession,
    ResetConversation,
    SendMessage,
    Settings,
    SettingsChanged,
    TurnFinished,
    UpdateSettings,
)
from tests.agent_fakes import (
    HELLO,
    ROLES,
    FakeHost,
    FakeStore,
    ScriptedLauncher,
    Ticks,
    agents_for,
    chats,
    events_until,
    gated_planner,
    hangs,
    idle,
    of_type,
    refused,
    send,
    snapshot_of,
)
from tests.connection_helpers import say, taken
from tests.plane_fakes import payloads
from tests.session_builders import on_claude, opened, saved, store_with
from tests.waiting import eventually

ARCHITECT = "architect"
DESIGN = "design"
"""A project's own conversational role, and the lane it answers in."""

ARCHITECT_ROLE = ROLES[PLANNER].model_copy(update={"instructions": "You design.", "lane": DESIGN})

TALKING = {**ROLES, ARCHITECT: ARCHITECT_ROLE}
"""The built-in roles and the architect."""

CRITIC = "critic"
CRITIC_ROLE = ARCHITECT_ROLE.model_copy(update={"instructions": "You critique."})

SHARING = {**TALKING, CRITIC: CRITIC_ROLE}
"""The built-in roles, the architect and a critic answering in the architect's lane."""

IN_THE_MUTED_PLANNERS_LANE = {
    **ROLES,
    PLANNER: ROLES[PLANNER].model_copy(update={"enabled": False}),
    ARCHITECT: ARCHITECT_ROLE.model_copy(update={"lane": "planner"}),
}
"""The built-in roles with the planner disabled, and the architect answering in its lane."""

ARCHITECT_ANSWERING = "The architect is already answering."
"""What a message is refused with while the architect answers in its lane."""


def talking(
    store: FakeStore | None = None, roles: dict[str, Role] | None = None
) -> tuple[WorkspaceHost, ScriptedLauncher]:
    """A session whose agents have ``roles``, :data:`TALKING` unless given, saved in ``store``,
    if given, as ``session-1`` then ``session-2`` and so on."""
    agents, launcher = agents_for(roles=TALKING if roles is None else roles)
    ids = iter(f"session-{n}" for n in range(1, 100))
    host = WorkspaceHost(
        HostParts(agents=agents, store=store, clock=Ticks(), new_id=lambda: next(ids))
    )
    return host, launcher


async def talk(session: WorkspaceHost, agent: str, lane: str) -> list[Event]:
    """The events from messaging ``agent`` until its ``lane`` goes idle."""
    await send(session, SendMessage(agent=agent, text="Hello."))
    return await events_until(session, idle(lane))


async def refusal_of(session: WorkspaceHost, command: Command) -> Event:
    """What ``command``, sent to ``session``, is refused with."""
    await send(session, command)
    return (await events_until(session, of_type(CommandRefused)))[-1]


async def catalog_of(host: WorkspaceHost) -> Catalog:
    """The catalog a connection to a control plane serving ``host`` gets after its Hello."""
    plane = ControlPlane([host])
    connection = plane.connect()
    await say(connection, "hello", HELLO)
    _, listed = payloads(taken(connection))
    await plane.close()
    assert isinstance(listed, Catalog)
    return listed


async def test_the_architect_answers_in_its_lane_while_the_planner_answers_in_its_own() -> None:
    gate = asyncio.Event()
    session, launcher = talking()
    launcher.planner_turns = [gated_planner(gate), chats]
    await send(session, SendMessage(agent=PLANNER, text="Plan."))
    await eventually(lambda: launcher.launches, poll=0)
    events = await talk(session, ARCHITECT, DESIGN)
    assert BusyChanged(busy=True, lane="planner") in events
    assert BusyChanged(busy=True, lane=DESIGN) in events
    assert BusyChanged(busy=False, lane="planner") not in events
    started = [e for e in events if isinstance(e, AgentStarted)]
    assert [(e.agent_id, e.role) for e in started] == [("agent-1", PLANNER), ("agent-2", ARCHITECT)]
    assert launcher.launches[-1].instructions == "You design."
    gate.set()
    await events_until(session, idle("planner"))
    await session.close()


async def test_each_keeps_its_own_conversation_across_a_save_and_a_reload() -> None:
    store = FakeStore()
    session, launcher = talking(store)
    launcher.planner_turns = [chats, chats, chats, chats]
    await talk(session, PLANNER, "planner")
    await talk(session, ARCHITECT, DESIGN)
    conversations = {
        PLANNER: on_claude("conversation-agent-1"),
        ARCHITECT: on_claude("conversation-agent-2"),
    }
    assert store.last.conversations == conversations
    await opened(session, NewSession())
    await opened(session, ActivateSession(session="session-1"))
    await talk(session, ARCHITECT, DESIGN)
    await talk(session, PLANNER, "planner")
    assert launcher.resumed == [None, None, "conversation-agent-2", "conversation-agent-1"]
    await session.close()


async def test_resetting_the_architect_resets_only_its_conversation() -> None:
    store = FakeStore()
    session, launcher = talking(store)
    launcher.planner_turns = [chats, chats, chats, chats]
    await talk(session, PLANNER, "planner")
    await talk(session, ARCHITECT, DESIGN)
    await send(session, ResetConversation(agent=ARCHITECT))
    await events_until(session, lambda e: e == ConversationReset(agent=ARCHITECT))
    assert store.last.conversations == {PLANNER: on_claude("conversation-agent-1")}
    await talk(session, ARCHITECT, DESIGN)
    await talk(session, PLANNER, "planner")
    assert launcher.resumed[2:] == [None, "conversation-agent-1"]
    await session.close()


async def test_the_architects_settings_change_alone_and_its_turns_use_them() -> None:
    store = FakeStore()
    session, launcher = talking(store)
    launcher.planner_turns = [chats, chats]
    await talk(session, PLANNER, "planner")
    architects = Settings(model="haiku", effort="max")
    await send(session, UpdateSettings(role=ARCHITECT, settings=architects))
    changed = await events_until(session, of_type(SettingsChanged))
    assert changed[-1] == SettingsChanged(role=ARCHITECT, settings=architects)
    assert session.settings == Settings()
    assert store.last.role_settings == {
        PLANNER: Settings(),
        ARCHITECT: architects,
    }
    await talk(session, ARCHITECT, DESIGN)
    launched = launcher.launches[-1].settings
    assert (launched.model, launched.effort) == ("haiku", "max")
    await session.close()


async def test_the_snapshot_carries_each_conversational_roles_settings() -> None:
    session, _ = talking()
    architects = Settings(model="haiku", effort="max")
    await send(session, UpdateSettings(role=ARCHITECT, settings=architects))
    await events_until(session, of_type(SettingsChanged))
    snapshot = await snapshot_of(session)
    assert snapshot.role_settings == {
        PLANNER: Settings(),
        EXPERIMENTER: Settings(),
        ARCHITECT: architects,
    }
    await session.close()


async def test_settings_for_a_role_that_isnt_conversational_are_refused() -> None:
    session, _ = talking()
    refusal = await refusal_of(session, UpdateSettings(role="coder", settings=Settings()))
    message = "Role 'coder' has no settings of its own; the roles with them are"
    assert refusal == refused(UNKNOWN, f"{message} planner, experimenter and architect.")
    await session.close()


async def test_messaging_a_role_that_isnt_conversational_lists_those_that_are() -> None:
    session, _ = talking()
    refusal = await refusal_of(session, SendMessage(agent="coder", text="Hi."))
    message = "Agent 'coder' can't be messaged; the agents you can message are"
    assert refusal == refused(UNKNOWN, f"{message} planner, experimenter and architect.")
    await session.close()


async def test_a_disabled_conversational_role_is_refused_as_not_configured() -> None:
    muted = ARCHITECT_ROLE.model_copy(update={"enabled": False})
    session, _ = talking(roles={**ROLES, ARCHITECT: muted})
    disabled = refused(NOT_CONFIGURED, "architect is disabled in this project's configuration.")
    assert await refusal_of(session, SendMessage(agent=ARCHITECT, text="Hi.")) == disabled
    assert await refusal_of(session, ResetConversation(agent=ARCHITECT)) == disabled
    assert (await snapshot_of(session)).busy == {
        "work": False,
        "planner": False,
        "experimenter": False,
        "review": False,
        "habitat": False,
    }
    await session.close()


async def test_resetting_the_architect_while_it_answers_is_refused_naming_it() -> None:
    session, launcher = talking()
    launcher.planner_turns = [hangs]
    await send(session, SendMessage(agent=ARCHITECT, text="Design."))
    await eventually(lambda: launcher.launches, poll=0)
    refusal = await refusal_of(session, ResetConversation(agent=ARCHITECT))
    message = "The architect is answering; press ctrl+x to stop it first."
    assert refusal == refused(BUSY, message)
    await session.close()


async def test_switching_while_the_architect_answers_is_refused_naming_it() -> None:
    store = FakeStore()
    store.saved = [saved("auth")]
    session, launcher = talking(store)
    launcher.planner_turns = [hangs]
    await send(session, SendMessage(agent=ARCHITECT, text="Design."))
    await eventually(lambda: launcher.launches, poll=0)
    message = "Can't switch: the architect is answering. Press ctrl+x to stop it."
    assert await refusal_of(session, ActivateSession(session="auth")) == refused(BUSY, message)
    assert await refusal_of(session, NewSession(name="other")) == refused(BUSY, message)
    assert session.saved_session.name != "other"
    await session.close()


async def test_cancelling_the_architects_lane_stops_its_turn_alone() -> None:
    gate = asyncio.Event()
    session, launcher = talking()
    launcher.planner_turns = [gated_planner(gate), hangs]
    await send(session, SendMessage(agent=PLANNER, text="Plan."))
    await eventually(lambda: launcher.launches, poll=0)
    await send(session, SendMessage(agent=ARCHITECT, text="Design."))
    await eventually(lambda: len(launcher.launches) == 2, poll=0)
    await send(session, CancelTurn(lane=DESIGN))
    events = await events_until(session, idle(DESIGN))
    assert any(isinstance(e, TurnFinished) and e.reason == "cancelled" for e in events)
    assert (await snapshot_of(session)).busy["planner"]
    gate.set()
    await events_until(session, idle("planner"))
    await session.close()


async def test_cancelling_the_architects_agent_stops_its_turn() -> None:
    session, launcher = talking()
    launcher.planner_turns = [hangs]
    await send(session, SendMessage(agent=ARCHITECT, text="Design."))
    await eventually(lambda: launcher.launches, poll=0)
    await send(session, CancelAgent(agent_id="agent-1"))
    events = await events_until(session, idle(DESIGN))
    assert any(isinstance(e, TurnFinished) and e.reason == "cancelled" for e in events)
    await session.close()


async def test_a_message_while_another_role_answers_in_its_lane_is_refused_naming_it() -> None:
    gate = asyncio.Event()
    session, launcher = talking(roles=SHARING)
    launcher.planner_turns = [gated_planner(gate), chats]
    await send(session, SendMessage(agent=ARCHITECT, text="Design."))
    await eventually(lambda: launcher.launches, poll=0)
    await send(session, SendMessage(agent=CRITIC, text="Critique."))
    events = await events_until(session, of_type(CommandRefused))
    assert events[-1] == refused(BUSY, ARCHITECT_ANSWERING)
    assert BusyChanged(busy=False, lane=DESIGN) not in events
    assert len(launcher.launches) == 1
    gate.set()
    ended = await events_until(session, idle(DESIGN))
    assert [e for e in ended if isinstance(e, BusyChanged)] == [
        BusyChanged(busy=False, lane=DESIGN)
    ]
    await talk(session, CRITIC, DESIGN)
    assert launcher.launches[-1].instructions == "You critique."
    await session.close()


async def test_a_message_to_a_disabled_role_leaves_its_lane_busy_while_another_answers() -> None:
    session, launcher = talking(roles=IN_THE_MUTED_PLANNERS_LANE)
    launcher.planner_turns = [hangs]
    await send(session, SendMessage(agent=ARCHITECT, text="Design."))
    await eventually(lambda: launcher.launches, poll=0)
    await send(session, SendMessage(agent=PLANNER, text="Plan."))
    events = await events_until(session, of_type(CommandRefused))
    disabled = "planner is disabled in this project's configuration."
    assert events[-1] == refused(NOT_CONFIGURED, disabled)
    assert BusyChanged(busy=False, lane="planner") not in events
    await send(session, CancelTurn(lane="planner"))
    await events_until(session, idle("planner"))
    await session.close()


async def test_a_lane_a_disabled_planner_shares_with_an_enabled_role_stays_listed() -> None:
    session, _ = talking(roles=IN_THE_MUTED_PLANNERS_LANE)
    busy = {
        "work": False,
        "planner": False,
        "experimenter": False,
        "review": False,
        "habitat": False,
    }
    assert (await snapshot_of(session)).busy == busy
    lanes = ("work", "experimenter", "planner", "review", "habitat")
    assert session.lanes == lanes
    assert (await catalog_of(session)).lanes == lanes


async def test_cancelling_a_lane_a_disabled_planner_shares_stops_the_roles_turn() -> None:
    session, launcher = talking(roles=IN_THE_MUTED_PLANNERS_LANE)
    launcher.planner_turns = [hangs]
    await send(session, SendMessage(agent=ARCHITECT, text="Design."))
    await eventually(lambda: launcher.launches, poll=0)
    await send(session, CancelTurn(lane="planner"))
    events = await events_until(session, idle("planner"))
    await session.close()
    assert any(isinstance(e, TurnFinished) and e.reason == "cancelled" for e in events)
    assert not any(isinstance(e, CommandRefused) for e in events)


async def test_the_architects_lane_shows_in_the_snapshot_and_the_catalog() -> None:
    session, _ = talking()
    busy = {
        "work": False,
        "planner": False,
        "experimenter": False,
        DESIGN: False,
        "review": False,
        "habitat": False,
    }
    assert (await snapshot_of(session)).busy == busy
    listed = await catalog_of(session)
    assert [(a.name, a.conversational) for a in listed.agents if a.conversational] == [
        (PLANNER, True),
        (EXPERIMENTER, True),
        (ARCHITECT, True),
    ]
    assert listed.lanes == ("work", "planner", "experimenter", DESIGN, "review", "habitat")


async def test_the_conversations_of_roles_without_a_seat_are_saved_back() -> None:
    store = FakeStore()
    session, launcher = talking(store, roles=ROLES)
    launcher.planner_turns = [chats]
    await talk(session, PLANNER, "planner")
    record = store.last.model_copy(
        update={
            "id": "talks",
            "conversations": {PLANNER: on_claude("c1"), ARCHITECT: on_claude("c2")},
        }
    )
    store.saved.append(record)
    await opened(session, ActivateSession(session="talks"))
    await send(session, UpdateSettings(settings=Settings(model="opus")))
    await events_until(session, of_type(SettingsChanged))
    assert store.last.id == "talks"
    assert store.last.conversations == {PLANNER: on_claude("c1"), ARCHITECT: on_claude("c2")}
    await session.close()


FAKE = "fake"
"""A second runtime, which the architect moves to."""

MOVED_ARCHITECT = (
    "The architect's saved conversation is from claude, and it now runs on fake; "
    "reset it (ctrl+n on its tab) to start one on fake."
)
"""What a message to the architect is refused with while its saved conversation is Claude's."""


def moved(store: FakeStore) -> tuple[WorkspaceHost, ScriptedLauncher, ScriptedLauncher]:
    """A session saved in ``store`` whose architect runs on :data:`FAKE`, with the launchers of
    Claude and of :data:`FAKE`."""
    host = FakeHost()
    fake = ScriptedLauncher(host)
    roles = {**TALKING, ARCHITECT: ARCHITECT_ROLE.model_copy(update={"runtime": FAKE})}
    agents, claude = agents_for(roles=roles, host=host, launchers={FAKE: fake})
    session = WorkspaceHost(
        HostParts(agents=agents, store=store, clock=Ticks(), new_id=lambda: "session-1")
    )
    return session, claude, fake


async def test_a_role_whose_runtime_changed_is_refused_until_its_conversation_is_reset() -> None:
    claudes = {PLANNER: on_claude("c1"), ARCHITECT: on_claude("c2")}
    store = store_with(saved("talks", conversations=claudes))
    session, claude, fake = moved(store)
    await opened(session, ActivateSession(session="talks"))
    message = SendMessage(agent=ARCHITECT, text="Hello.")
    assert await refusal_of(session, message) == refused(INVALID, MOVED_ARCHITECT)
    claude.planner_turns = [chats]
    await talk(session, PLANNER, "planner")
    assert claude.resumed == ["c1"]
    assert store.last.conversations == claudes
    await send(session, ResetConversation(agent=ARCHITECT))
    await events_until(session, lambda e: e == ConversationReset(agent=ARCHITECT))
    assert store.last.conversations == {PLANNER: on_claude("c1")}
    fake.planner_turns = [chats]
    await talk(session, ARCHITECT, DESIGN)
    assert (fake.resumed, claude.resumed) == ([None], ["c1"])
    architects = SavedConversation(runtime=FAKE, handle="conversation-agent-2")
    assert store.last.conversations == {PLANNER: on_claude("c1"), ARCHITECT: architects}
    await session.close()


async def test_a_session_opened_on_matching_runtimes_carries_each_conversation_on() -> None:
    store = store_with(
        saved("talks", conversations={ARCHITECT: SavedConversation(runtime=FAKE, handle="f1")})
    )
    session, _, fake = moved(store)
    await opened(session, ActivateSession(session="talks"))
    fake.planner_turns = [chats]
    await talk(session, ARCHITECT, DESIGN)
    assert fake.resumed == ["f1"]
    await session.close()


async def nothing() -> None:
    return None


async def test_roles_sharing_a_lane_take_turns_in_it_each_keeping_its_own_turn_and_reset() -> None:
    agents, launcher = agents_for(roles=SHARING)
    events: asyncio.Queue[Event] = asyncio.Queue()
    hooks = SeatHooks(nothing, lambda: None, tuple)
    tasks = Tasks(TaskBoard(), events.put)
    seats = ConversationSeats(AgentDesk(agents, events.put), tasks, events, hooks)
    assert (seats.names, seats.lanes) == (
        (PLANNER, EXPERIMENTER, ARCHITECT, CRITIC),
        ("planner", "experimenter", DESIGN),
    )
    launcher.planner_turns = [hangs, chats]
    designing, critiquing = seats.seat(ARCHITECT, "", ""), seats.seat(CRITIC, "", "")
    await designing.submit("Design.", Settings())
    await eventually(lambda: launcher.planner_turns == [chats], poll=0)
    with pytest.raises(Refused) as refusal:
        await critiquing.submit("Critique.", Settings())
    assert (refusal.value.code, str(refusal.value)) == (BUSY, ARCHITECT_ANSWERING)
    assert (designing.running, critiquing.running, critiquing.turn) == (True, False, None)
    assert (seats.busy(), seats.answering) == (
        {"planner": False, "experimenter": False, DESIGN: True},
        (ARCHITECT,),
    )
    await critiquing.reset()  # Its conversation isn't the one answering, so it isn't busy.
    critiquing.cancel()
    assert designing.turn is not None and not designing.turn.cancelling()
    seats.cancel(DESIGN)
    await eventually(lambda: not seats.answering)
    assert seats.busy() == {"planner": False, "experimenter": False, DESIGN: False}
    await critiquing.submit("Critique.", Settings())
    await eventually(lambda: not seats.answering)
    assert launcher.launches[-1].instructions == "You critique."
    await seats.close()


async def test_cancelling_a_lane_returns_the_roles_whose_turns_run_in_it() -> None:
    agents, _ = agents_for(roles=SHARING)
    events: asyncio.Queue[Event] = asyncio.Queue()
    hooks = SeatHooks(nothing, lambda: None, tuple)
    tasks = Tasks(TaskBoard(), events.put)
    seats = ConversationSeats(AgentDesk(agents, events.put), tasks, events, hooks)
    assert seats.cancel(DESIGN) == (ARCHITECT, CRITIC)
    assert seats.cancel("planner") == (PLANNER,)
    await seats.close()


async def test_a_message_delivered_while_halted_starts_its_turn_once_the_halt_lifts() -> None:
    agents, launcher = agents_for(roles=ROLES)
    events: asyncio.Queue[Event] = asyncio.Queue()
    lifted = asyncio.Event()
    hooks = SeatHooks(nothing, lambda: None, tuple, halted=lambda: not lifted.is_set())
    tasks = Tasks(TaskBoard(), events.put)
    seats = ConversationSeats(AgentDesk(agents, events.put), tasks, events, hooks)
    launcher.planner_turns = [chats]
    seats.planner.deliver("Heard.", None)
    seats.start_waiting()  # Still halted.
    assert (seats.planner.turn, seats.answering) == (None, ())
    lifted.set()
    seats.start_waiting()
    assert seats.answering == (PLANNER,)
    await eventually(lambda: not seats.answering)
    await seats.close()

    [launch] = launcher.launches
    assert launch.prompt.endswith("Heard.")
