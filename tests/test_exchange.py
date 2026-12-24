import asyncio
from collections.abc import AsyncIterator, Callable, Sequence

import pytest

from orbit.headless.batch_progress import HELLO_ID as BATCH_HELLO_ID
from orbit.headless.exchange import (
    Channel,
    Greeting,
    converse,
    exchange,
    listen,
    say_lines,
    send_command,
    wait_for,
)
from orbit.headless.exchange_progress import CLOSED, Failed, Item
from orbit.headless.habitat_progress import HELLO_ID as HABITAT_HELLO_ID
from orbit.protocol import (
    INCOMPATIBLE,
    PROTOCOL_VERSION,
    Catalog,
    CommandEnvelope,
    Event,
    EventEnvelope,
    Hello,
    NotConnected,
    StopBatch,
    TokenRefused,
    Welcome,
)
from tests.overview_fakes import FakeConnection, catalog, refusing

CLIENT = "orbit-exchange test"
WAIT = 5.0
HELLO_IDS = pytest.mark.parametrize("hello_id", [BATCH_HELLO_ID, HABITAT_HELLO_ID])


class PumpedConnection(FakeConnection):
    def __init__(self) -> None:
        super().__init__()
        self.pumping = asyncio.Event()
        self.pumped_out = False

    async def events(self) -> AsyncIterator[EventEnvelope]:
        self.pumping.set()
        try:
            async for envelope in super().events():
                yield envelope
        finally:
            self.pumped_out = True


class UnsendableConnection(PumpedConnection):
    async def send(self, envelope: CommandEnvelope, /) -> None:
        await asyncio.wait_for(self.pumping.wait(), WAIT)
        raise NotConnected()


class Source:
    def __init__(self, item: str) -> None:
        self.item = item
        self.stopped = False

    async def __call__(self, put: Callable[[str], None]) -> None:
        put(self.item)
        try:
            await asyncio.Event().wait()
        finally:
            self.stopped = True


async def take_sourced(items: asyncio.Queue[Item | str]) -> str | Failed:
    while True:
        item = await items.get()
        if isinstance(item, str):
            return item


class AskFailed(Exception):
    pass


class Asked:
    def __init__(self) -> None:
        self.catalogs: list[Catalog] = []

    async def __call__(self, catalog: Catalog, items: asyncio.Queue[Item]) -> str | Failed:
        self.catalogs.append(catalog)
        return "answered"


@HELLO_IDS
async def test_the_hello_is_sent_first_with_the_given_id_and_client(hello_id: str) -> None:
    connection = PumpedConnection()

    outcome = await exchange(Channel(connection, connection, Greeting(CLIENT, hello_id)), Asked())

    assert outcome == "answered"
    assert [envelope.command_id for envelope in connection.sent] == [hello_id]
    assert connection.commands == [Hello(client=CLIENT, protocol_version=PROTOCOL_VERSION)]


async def test_the_ask_is_handed_the_catalog_that_follows_the_hello() -> None:
    connection = PumpedConnection()
    asked = Asked()

    await exchange(Channel(connection, connection, Greeting(CLIENT, BATCH_HELLO_ID)), asked)

    assert asked.catalogs == [catalog()]


@HELLO_IDS
async def test_a_refused_hello_fails_with_its_message_without_asking(hello_id: str) -> None:
    connection = FakeConnection({Hello: refusing(INCOMPATIBLE, "Speak version 3.")})
    asked = Asked()

    outcome = await exchange(Channel(connection, connection, Greeting(CLIENT, hello_id)), asked)

    assert outcome == Failed("Speak version 3.")
    assert asked.catalogs == []


async def test_the_link_closing_before_the_catalog_fails_with_closed_without_asking() -> None:
    connection = FakeConnection()

    def end(command_id: str) -> Sequence[Event]:
        connection.end()
        return ()

    connection.answers[Hello] = end
    asked = Asked()

    outcome = await exchange(
        Channel(connection, connection, Greeting(CLIENT, BATCH_HELLO_ID)), asked
    )

    assert outcome == Failed(CLOSED)
    assert asked.catalogs == []


async def test_the_link_closing_before_the_catalog_fails_with_the_closed_wording_given() -> None:
    connection = FakeConnection()

    def end(command_id: str) -> Sequence[Event]:
        connection.end()
        return ()

    connection.answers[Hello] = end
    greeting = Greeting(CLIENT, BATCH_HELLO_ID, "Gone early.")

    outcome = await exchange(Channel(connection, connection, greeting), Asked())

    assert outcome == Failed("Gone early.")


async def test_the_link_failing_before_the_catalog_fails_with_its_message_without_asking() -> None:
    connection = FakeConnection()

    def fail_link(command_id: str) -> Sequence[Event]:
        connection.move_link(TokenRefused(message="Turned away."))
        return ()

    connection.answers[Hello] = fail_link
    asked = Asked()

    outcome = await exchange(
        Channel(connection, connection, Greeting(CLIENT, HABITAT_HELLO_ID)), asked
    )

    assert outcome == Failed("Turned away.")
    assert asked.catalogs == []


async def test_the_pump_is_stopped_once_the_ask_is_answered() -> None:
    connection = PumpedConnection()

    assert (
        await exchange(Channel(connection, None, Greeting(CLIENT, BATCH_HELLO_ID)), Asked())
        == "answered"
    )
    assert connection.pumped_out


async def test_a_lost_link_fails_with_its_message_and_stops_the_pump() -> None:
    connection = UnsendableConnection()
    asked = Asked()

    outcome = await exchange(
        Channel(connection, connection, Greeting(CLIENT, HABITAT_HELLO_ID)), asked
    )

    assert outcome == Failed(str(NotConnected()))
    assert asked.catalogs == []
    assert connection.pumped_out


async def test_an_ask_that_raises_still_stops_the_pump() -> None:
    connection = PumpedConnection()

    async def ask(_: Catalog, items: asyncio.Queue[Item]) -> str | Failed:
        raise AskFailed

    with pytest.raises(AskFailed):
        await exchange(Channel(connection, connection, Greeting(CLIENT, BATCH_HELLO_ID)), ask)
    assert connection.pumped_out


async def test_the_link_moving_reaches_the_ask() -> None:
    connection = PumpedConnection()

    async def ask(_: Catalog, items: asyncio.Queue[Item]) -> Catalog | Failed:
        connection.move_link(TokenRefused(message="Turned away."))
        return await wait_for(items, lambda event: None)

    outcome = await exchange(Channel(connection, connection, Greeting(CLIENT, BATCH_HELLO_ID)), ask)

    assert outcome == Failed("Turned away.")


async def test_a_command_is_sent_in_an_envelope_under_its_id() -> None:
    connection = FakeConnection()

    await send_command(connection, "batch-change", StopBatch(name="bug-sweep"))

    assert connection.sent == [
        CommandEnvelope(command_id="batch-change", payload=StopBatch(name="bug-sweep"))
    ]


async def test_the_events_ending_fail_the_wait_with_closed() -> None:
    items: asyncio.Queue[Item] = asyncio.Queue()
    items.put_nowait(None)

    assert await wait_for(items, lambda event: None) == Failed(CLOSED)


async def test_the_events_ending_fail_the_wait_with_the_closed_wording_given() -> None:
    items: asyncio.Queue[Item] = asyncio.Queue()
    items.put_nowait(None)

    assert await wait_for(items, lambda event: None, "Gone early.") == Failed("Gone early.")


async def test_a_source_item_put_before_the_picked_event_ends_the_wait_as_itself() -> None:
    items: asyncio.Queue[Item | str] = asyncio.Queue()
    items.put_nowait("interrupted")
    items.put_nowait(EventEnvelope(seq=1, payload=catalog()))

    def pick(event: Event) -> Event:
        return event

    assert await wait_for(items, pick) == "interrupted"


async def test_a_conversation_hands_the_answer_the_greetings_own_answers() -> None:
    connection = PumpedConnection()

    async def answer(items: asyncio.Queue[Item]) -> Event | Failed:
        item = await items.get()
        return item.payload if isinstance(item, EventEnvelope) else Failed("not an event")

    outcome = await converse(
        Channel(connection, connection, Greeting(CLIENT, BATCH_HELLO_ID)), answer
    )

    assert isinstance(outcome, Welcome)
    assert connection.pumped_out


async def test_an_extra_source_is_drained_and_stopped_once_the_answer_is_made() -> None:
    connection = PumpedConnection()
    source = Source("interrupted")

    outcome = await listen(connection, connection, take_sourced, (source,))

    assert outcome == "interrupted"
    assert source.stopped
    assert connection.pumped_out


async def test_an_extra_source_is_stopped_when_a_command_cant_be_sent() -> None:
    connection = UnsendableConnection()
    source = Source("interrupted")

    async def send_then_take(items: asyncio.Queue[Item | str]) -> str | Failed:
        await send_command(connection, "batch-change", StopBatch(name="bug-sweep"))
        return await take_sourced(items)

    outcome = await listen(connection, None, send_then_take, (source,))

    assert outcome == Failed(str(NotConnected()))
    assert source.stopped
    assert connection.pumped_out


async def test_an_extra_source_is_stopped_when_the_exchange_is_cancelled() -> None:
    connection = PumpedConnection()
    source = Source("interrupted")
    answering = asyncio.Event()

    async def hang(items: asyncio.Queue[Item | str]) -> str | Failed:
        await take_sourced(items)
        await asyncio.wait_for(connection.pumping.wait(), WAIT)
        answering.set()
        await asyncio.Event().wait()
        return "never"

    listening = asyncio.create_task(listen(connection, None, hang, (source,)))
    await asyncio.wait_for(answering.wait(), WAIT)
    listening.cancel()

    with pytest.raises(asyncio.CancelledError):
        await listening
    assert source.stopped
    assert connection.pumped_out


async def test_a_conversation_hands_the_answer_what_its_sources_put() -> None:
    connection = PumpedConnection()
    source = Source("interrupted")

    outcome = await converse(
        Channel(connection, connection, Greeting(CLIENT, BATCH_HELLO_ID)), take_sourced, (source,)
    )

    assert outcome == "interrupted"
    assert connection.commands == [Hello(client=CLIENT, protocol_version=PROTOCOL_VERSION)]
    assert source.stopped


async def test_an_item_a_source_puts_after_the_catalog_reaches_the_ask() -> None:
    connection = PumpedConnection()
    asking = asyncio.Event()

    async def source(put: Callable[[str], None]) -> None:
        await asking.wait()
        put("interrupted")

    async def ask(_: Catalog, items: asyncio.Queue[Item | str]) -> str | Failed:
        asking.set()
        return await take_sourced(items)

    outcome = await exchange(
        Channel(connection, connection, Greeting(CLIENT, BATCH_HELLO_ID)), ask, (source,)
    )

    assert outcome == "interrupted"


async def test_an_item_a_source_puts_before_the_catalog_ends_the_exchange_without_asking() -> None:
    connection = PumpedConnection()
    connection.answers[Hello] = lambda command_id: ()
    source = Source("interrupted")
    catalogs: list[Catalog] = []

    async def ask(catalog: Catalog, _: asyncio.Queue[Item | str]) -> str | Failed:
        catalogs.append(catalog)
        return "answered"

    outcome = await exchange(
        Channel(connection, connection, Greeting(CLIENT, BATCH_HELLO_ID)), ask, (source,)
    )

    assert outcome == "interrupted"
    assert catalogs == []
    assert source.stopped


def test_saying_lines_says_each_in_order() -> None:
    said: list[str] = []

    say_lines(said.append, ("first", "second"))

    assert said == ["first", "second"]
