"""Starting a batch and reading the batches through a control plane, as ``orbit batch`` does:
greeting it, then sending ``StartBatch`` or reading the Catalog, and failing with the reason when
it refuses, its link fails or its events end."""

from collections.abc import AsyncIterator, Sequence

from orbit.headless.batch_progress import CLOSED, HELLO_ID, START_ID, Failed, Started
from orbit.headless.batch_run import read_batches, start_batch
from orbit.protocol import (
    BUSY,
    INCOMPATIBLE,
    CommandAccepted,
    CommandRefused,
    Event,
    EventEnvelope,
    Hello,
    NotConnected,
    ProtocolError,
    Reconnecting,
    StartBatch,
    TokenRefused,
    Welcome,
)
from tests.batch_fakes import progress, spec, summary
from tests.overview_fakes import FakeConnection, catalog, refusing

CLIENT = "orbit-batch test"
KEPT = summary("bug-sweep", progress("/code/one"))


def greeting_with_batches(command_id: str) -> Sequence[Event]:
    """Welcome, then a catalog listing :data:`KEPT`."""
    return (
        Welcome(command_id=command_id, server_version="1.0"),
        catalog().model_copy(update={"batches": (KEPT,)}),
    )


async def test_a_batch_accepted_is_started_after_the_greeting() -> None:
    connection = FakeConnection()
    outcome = await start_batch(connection, connection, CLIENT, spec())
    assert outcome == Started()
    assert [envelope.command_id for envelope in connection.sent] == [HELLO_ID, START_ID]
    assert isinstance(connection.commands[0], Hello)
    assert connection.commands[1] == StartBatch(spec=spec())


async def test_a_batch_refused_fails_with_the_message_without_control_characters() -> None:
    connection = FakeConnection({StartBatch: refusing(BUSY, "A batch named \x1b[1mx exists.")})
    outcome = await start_batch(connection, None, CLIENT, spec())
    assert outcome == Failed("A batch named [1mx exists.")


async def test_a_refused_greeting_fails_sending_nothing_more() -> None:
    connection = FakeConnection({Hello: refusing(INCOMPATIBLE, "Speak version 3.")})
    outcome = await start_batch(connection, connection, CLIENT, spec())
    assert outcome == Failed("Speak version 3.")
    assert len(connection.sent) == 1


async def test_the_events_ending_before_an_answer_fails_it() -> None:
    connection = FakeConnection()

    def end(command_id: str) -> Sequence[Event]:
        connection.end()
        return ()

    connection.answers[StartBatch] = end
    outcome = await start_batch(connection, connection, CLIENT, spec())
    assert outcome == Failed(CLOSED)


async def test_a_link_failing_for_good_fails_it_and_one_retried_doesnt() -> None:
    connection = FakeConnection()

    def fail_link(command_id: str) -> Sequence[Event]:
        connection.move_link(Reconnecting(url="wss://orbit", since=0.0))
        connection.move_link(TokenRefused(message="The token was turned away."))
        return ()

    connection.answers[StartBatch] = fail_link
    outcome = await start_batch(connection, connection, CLIENT, spec())
    assert outcome == Failed("The token was turned away.")


async def test_answers_to_other_commands_are_passed_over() -> None:
    connection = FakeConnection()
    connection.answers[StartBatch] = lambda command_id: (
        CommandRefused(command_id="other", code=BUSY, message="Not this one."),
        CommandAccepted(command_id=command_id),
    )
    outcome = await start_batch(connection, connection, CLIENT, spec())
    assert outcome == Started()


async def test_an_acceptance_of_another_command_is_passed_over() -> None:
    connection = FakeConnection()
    connection.answers[StartBatch] = lambda command_id: (
        CommandAccepted(command_id="other"),
        CommandRefused(command_id=command_id, code=BUSY, message="Busy."),
    )
    outcome = await start_batch(connection, connection, CLIENT, spec())
    assert outcome == Failed("Busy.")


async def test_a_command_that_cant_be_sent_fails_it() -> None:
    class Down(FakeConnection):
        async def send(self, envelope: object, /) -> None:
            raise NotConnected()

    outcome = await start_batch(Down(), None, CLIENT, spec())
    assert isinstance(outcome, Failed)
    assert outcome.message == str(NotConnected())


async def test_the_batches_read_are_those_the_catalog_lists() -> None:
    connection = FakeConnection({Hello: greeting_with_batches})
    assert await read_batches(connection, connection, CLIENT) == (KEPT,)


async def test_an_event_that_cant_be_read_ends_the_reading() -> None:
    class Garbled(FakeConnection):
        async def events(self) -> AsyncIterator[EventEnvelope]:
            raise ProtocolError("not JSON")
            yield  # Unreached: it makes this a generator.

    assert await read_batches(Garbled(), None, CLIENT) == Failed(CLOSED)
