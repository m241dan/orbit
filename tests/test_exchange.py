import asyncio
from collections.abc import AsyncIterator

import pytest

from orbit.headless.batch_progress import HELLO_ID as BATCH_HELLO_ID
from orbit.headless.exchange import exchange, wait_for
from orbit.headless.exchange_progress import CLOSED, Failed, Item, pick_catalog
from orbit.headless.habitat_progress import HELLO_ID as HABITAT_HELLO_ID
from orbit.protocol import (
    PROTOCOL_VERSION,
    Catalog,
    CommandEnvelope,
    EventEnvelope,
    Hello,
    NotConnected,
    TokenRefused,
)
from tests.overview_fakes import FakeConnection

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


class AskFailed(Exception):
    pass


@HELLO_IDS
async def test_the_hello_is_sent_first_with_the_given_id_and_client(hello_id: str) -> None:
    connection = PumpedConnection()

    async def ask(items: asyncio.Queue[Item]) -> Catalog | Failed:
        return await wait_for(items, lambda event: pick_catalog(event, hello_id))

    outcome = await exchange(connection, connection, CLIENT, hello_id, ask)

    assert isinstance(outcome, Catalog)
    assert [envelope.command_id for envelope in connection.sent] == [hello_id]
    assert connection.commands == [Hello(client=CLIENT, protocol_version=PROTOCOL_VERSION)]


async def test_the_pump_is_stopped_once_the_ask_is_answered() -> None:
    connection = PumpedConnection()

    async def ask(items: asyncio.Queue[Item]) -> str | Failed:
        await asyncio.wait_for(connection.pumping.wait(), WAIT)
        return "answered"

    assert await exchange(connection, None, CLIENT, BATCH_HELLO_ID, ask) == "answered"
    assert connection.pumped_out


async def test_a_lost_link_fails_with_its_message_and_stops_the_pump() -> None:
    connection = UnsendableConnection()

    async def ask(items: asyncio.Queue[Item]) -> str | Failed:
        return "answered"

    outcome = await exchange(connection, connection, CLIENT, HABITAT_HELLO_ID, ask)

    assert outcome == Failed(str(NotConnected()))
    assert connection.pumped_out


async def test_an_ask_that_raises_still_stops_the_pump() -> None:
    connection = PumpedConnection()

    async def ask(items: asyncio.Queue[Item]) -> str | Failed:
        await asyncio.wait_for(connection.pumping.wait(), WAIT)
        raise AskFailed

    with pytest.raises(AskFailed):
        await exchange(connection, connection, CLIENT, BATCH_HELLO_ID, ask)
    assert connection.pumped_out


async def test_the_link_moving_reaches_the_ask() -> None:
    connection = PumpedConnection()

    async def ask(items: asyncio.Queue[Item]) -> Catalog | Failed:
        connection.move_link(TokenRefused(message="Turned away."))
        return await wait_for(items, lambda event: None)

    outcome = await exchange(connection, connection, CLIENT, BATCH_HELLO_ID, ask)

    assert outcome == Failed("Turned away.")


async def test_the_events_ending_fail_the_wait_with_closed() -> None:
    items: asyncio.Queue[Item] = asyncio.Queue()
    items.put_nowait(None)

    assert await wait_for(items, lambda event: None) == Failed(CLOSED)
