from orbit.agent.application.connection import SessionConnection
from orbit.agent.application.control_plane import ControlPlane, PlaneParts
from orbit.agent.application.workspace_host import WorkspaceHost
from orbit.agent.domain.previous_version import (
    ProtocolSupport,
    convert_for_previous_version,
    keep_event,
)
from orbit.protocol import (
    PROTOCOL_VERSION,
    AgentReply,
    CommandEnvelope,
    CommandRefused,
    Event,
    EventEnvelope,
    Hello,
    History,
    HistoryPage,
    Notice,
    Snapshot,
    TaskSpec,
    TaskState,
    Welcome,
)
from tests.agent_fakes import (
    ATTACH_ID,
    HELLO_ID,
    PLANE_PARTS,
    ROOMY_HABITAT,
    FakeStore,
    Ticks,
    attach_to,
    host_for,
    notice,
    publish,
    served,
)
from tests.attach_fakes import EARLIER, stored, workspace
from tests.connection_helpers import taken
from tests.overview_fakes import snapshot
from tests.session_builders import OPEN

NEW_VERSION = PROTOCOL_VERSION + 1


def reply(text: str) -> AgentReply:
    return AgentReply(agent_id="planner", request_id="request", text=text)


def replied(seq: int, session: str | None) -> EventEnvelope:
    return EventEnvelope(seq=seq, workspace="w1", session=session, payload=reply(f"r{seq}"))


def make_old(event: Event) -> Event:
    match event:
        case AgentReply(text=text):
            return Notice(message=f"old {text}")
        case _:
            return event


def test_a_plain_event_goes_through_the_conversion() -> None:
    assert convert_for_previous_version(reply("r"), make_old) == (Notice(message="old r"))


def test_each_envelope_of_a_snapshots_transcript_is_converted_keeping_its_seq() -> None:
    viewed = snapshot().model_copy(update={"transcript": (replied(3, OPEN), notice(4, OPEN))})

    converted = convert_for_previous_version(viewed, make_old)

    assert converted == viewed.model_copy(
        update={
            "transcript": (
                EventEnvelope(
                    seq=3, workspace="w1", session=OPEN, payload=Notice(message="old r3")
                ),
                notice(4, OPEN),
            )
        }
    )


def test_each_envelope_of_a_history_page_is_converted_keeping_its_seq() -> None:
    page = HistoryPage(session=OPEN, events=(notice(1, OPEN), replied(2, None)), more=True)

    converted = convert_for_previous_version(page, make_old)

    assert converted == page.model_copy(
        update={
            "events": (
                notice(1, OPEN),
                EventEnvelope(
                    seq=2, workspace="w1", session=None, payload=Notice(message="old r2")
                ),
            )
        }
    )


def test_the_event_holding_envelopes_goes_through_the_conversion_too() -> None:
    page = HistoryPage(session=OPEN, events=(), more=False)

    converted = convert_for_previous_version(page, lambda event: Notice(message=event.type))

    assert converted == Notice(message="history_page")


def test_keeping_an_event_changes_nothing() -> None:
    page = HistoryPage(session=OPEN, events=(replied(2, OPEN),), more=False)

    assert convert_for_previous_version(page, keep_event) == page


def test_a_server_speaks_this_protocol_version_and_converts_nothing_by_default() -> None:
    assert ProtocolSupport() == ProtocolSupport(PROTOCOL_VERSION, keep_event)


def pretend_new_server(parts: PlaneParts) -> tuple[WorkspaceHost, ControlPlane]:
    host = host_for(store=FakeStore(), clock=Ticks(), new_id=lambda: OPEN, workspace="/work")
    return host, served(host, parts=parts)


NEW_SERVER = PlaneParts(
    habitat=ROOMY_HABITAT, protocol=ProtocolSupport(current_version=NEW_VERSION, convert=make_old)
)


async def attached(plane: ControlPlane, host: WorkspaceHost, hello: Hello) -> SessionConnection:
    connection = plane.connect()
    await connection.send(CommandEnvelope(command_id=HELLO_ID, payload=hello))
    await connection.send(CommandEnvelope(command_id=ATTACH_ID, payload=attach_to(host)))
    return connection


def hello_on(version: int, since: int | None = None) -> Hello:
    return Hello(client="orbit-tests", protocol_version=version, since=since)


def find_replies(sent: list[EventEnvelope]) -> list[tuple[int, Event]]:
    return [
        (envelope.seq, envelope.payload)
        for envelope in sent
        if isinstance(envelope.payload, AgentReply)
        or (isinstance(envelope.payload, Notice) and envelope.payload.message.startswith("old "))
    ]


def find_transcript(sent: list[EventEnvelope]) -> list[EventEnvelope]:
    [snapshot] = [envelope.payload for envelope in sent if isinstance(envelope.payload, Snapshot)]
    return list(snapshot.transcript)


def find_page(sent: list[EventEnvelope]) -> list[EventEnvelope]:
    [page] = [envelope.payload for envelope in sent if isinstance(envelope.payload, HistoryPage)]
    return list(page.events)


async def followed(version: int) -> list[list[tuple[int, Event]]]:
    """What an app on ``version`` of a pretend newer server sees of its replies: in the
    Snapshot's transcript, live, in a history page and replayed after reconnecting."""
    host, plane = pretend_new_server(NEW_SERVER)
    await publish(host, reply("logged"))
    connection = await attached(plane, host, hello_on(version))
    on_attach = taken(connection)
    since = on_attach[-1].seq
    await publish(host, reply("live"))
    live = taken(connection)
    history = History(session=OPEN, before_seq=since + 10)
    await connection.send(CommandEnvelope(command_id="history", payload=history))
    paged = taken(connection)
    await connection.close()
    again = await attached(plane, host, hello_on(version, since))
    replayed = taken(again)
    await plane.close()
    return [
        find_replies(find_transcript(on_attach)),
        find_replies(live),
        find_replies(find_page(paged)),
        find_replies(replayed),
    ]


async def test_an_app_on_the_previous_version_gets_only_the_old_event_with_its_seq() -> None:
    new = await followed(NEW_VERSION)
    old = await followed(PROTOCOL_VERSION)

    assert old == [[(seq, make_old(event)) for seq, event in where] for where in new]
    assert all(isinstance(event, Notice) for where in old for _, event in where)


async def test_an_app_on_the_new_version_gets_the_new_event_everywhere() -> None:
    [transcript, live, page, replayed] = await followed(NEW_VERSION)

    assert [event for _, event in transcript] == [reply("logged")]
    assert [event for _, event in live] == [reply("live")]
    assert [event for _, event in page] == [
        reply("logged"),
        reply("live"),
    ]
    assert [event for _, event in replayed] == [reply("live")]


async def test_an_app_on_this_version_gets_events_unchanged_from_a_default_server() -> None:
    host, plane = pretend_new_server(PLANE_PARTS)
    connection = await attached(plane, host, hello_on(PROTOCOL_VERSION))
    taken(connection)
    await publish(host, reply("live"))
    live = taken(connection)
    await plane.close()

    assert [envelope.payload for envelope in live] == [reply("live")]


def mark_greeting_and_answer(event: Event) -> Event:
    match event:
        case Welcome(command_id=command_id):
            return Notice(message=f"old welcome {command_id}")
        case CommandRefused(command_id=command_id):
            return Notice(message=f"old refused {command_id}")
        case _:
            return event


MARKING_SERVER = PlaneParts(
    habitat=ROOMY_HABITAT,
    protocol=ProtocolSupport(current_version=NEW_VERSION, convert=mark_greeting_and_answer),
)


async def greeted_and_answered(version: int) -> list[Event]:
    host, plane = pretend_new_server(MARKING_SERVER)
    connection = await attached(plane, host, hello_on(version))
    await connection.send(CommandEnvelope(command_id="again", payload=hello_on(version)))
    sent = taken(connection)
    await plane.close()
    return [envelope.payload for envelope in sent]


def find_greeting_and_answer(sent: list[Event]) -> list[Event]:
    return [
        event
        for event in sent
        if isinstance(event, Welcome | CommandRefused)
        or (isinstance(event, Notice) and event.message.startswith("old "))
    ]


async def test_an_app_on_the_previous_version_gets_the_old_welcome_and_command_answer() -> None:
    sent = await greeted_and_answered(PROTOCOL_VERSION)

    assert find_greeting_and_answer(sent) == [
        Notice(message=f"old welcome {HELLO_ID}"),
        Notice(message="old refused again"),
    ]


async def test_an_app_on_the_new_version_gets_the_welcome_and_command_answer_unchanged() -> None:
    sent = await greeted_and_answered(NEW_VERSION)

    [welcome, refused] = find_greeting_and_answer(sent)

    assert isinstance(welcome, Welcome) and welcome.command_id == HELLO_ID
    assert isinstance(refused, CommandRefused) and refused.command_id == "again"


ENDED_TASK = TaskState(
    id="t1", task=TaskSpec(prompt="Add a flag\n\nIt says how fast to go."), status="completed"
)


def list_prompts(event: Event) -> Event:
    match event:
        case Snapshot(tasks=tasks):
            prompts = [(state.task.prompt, state.brief) for state in tasks]
            return Notice(message=f"old snapshot {prompts}")
        case _:
            return event


async def test_an_old_app_asking_for_brief_tasks_gets_the_old_form_of_the_brief_snapshot() -> None:
    store = stored()
    store.saved[0] = store.saved[0].model_copy(update={"tasks": (ENDED_TASK,)})
    host = workspace(store)
    parts = PlaneParts(
        habitat=ROOMY_HABITAT,
        protocol=ProtocolSupport(current_version=NEW_VERSION, convert=list_prompts),
    )
    plane = served(host, parts=parts)
    connection = plane.connect()
    hello = Hello(client="orbit-tests", protocol_version=PROTOCOL_VERSION, brief_tasks=True)
    await connection.send(CommandEnvelope(command_id=HELLO_ID, payload=hello))
    await connection.send(CommandEnvelope(command_id=ATTACH_ID, payload=attach_to(host, EARLIER)))
    sent = [envelope.payload for envelope in taken(connection)]
    await plane.close()

    assert not any(isinstance(event, Snapshot) for event in sent)
    assert Notice(message=f"old snapshot {[('Add a flag', True)]}") in sent
