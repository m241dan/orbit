import asyncio
from collections.abc import AsyncIterator, Sequence

import pytest

from orbit.headless.batch_progress import CHANGE_ID, HELLO_ID, START_ID, Changed, Finished, Started
from orbit.headless.batch_run import (
    change_batch,
    read_and_follow,
    read_batches,
    start_and_follow,
    start_batch,
)
from orbit.headless.exchange import Channel, Greeting
from orbit.headless.exchange_progress import CLOSED, Failed
from orbit.protocol import (
    BUSY,
    INCOMPATIBLE,
    PROTOCOL_VERSION,
    BatchChanged,
    BatchDeleted,
    CommandAccepted,
    CommandRefused,
    DeleteBatch,
    Event,
    EventEnvelope,
    Hello,
    NotConnected,
    ProtocolError,
    Reconnecting,
    ResumeBatch,
    StartBatch,
    StopBatch,
    TokenRefused,
    Welcome,
)
from orbit.protocol.batches import BatchSummary, BatchUpdate
from tests.batch_fakes import progress, spec, summary
from tests.overview_fakes import FakeConnection, catalog, refusing

CLIENT = "orbit-batch test"
GREETING = Greeting(CLIENT, HELLO_ID)
KEPT = summary("bug-sweep", progress("/code/one"))


def greeting_with_batches(command_id: str) -> Sequence[Event]:
    return (
        Welcome(command_id=command_id, server_version="1.0"),
        catalog().model_copy(update={"batches": (KEPT,)}),
    )


async def test_a_batch_accepted_is_started_after_the_greeting() -> None:
    connection = FakeConnection()
    outcome = await start_batch(Channel(connection, connection, GREETING), spec())
    assert outcome == Started()
    assert [envelope.command_id for envelope in connection.sent] == [HELLO_ID, START_ID]
    assert isinstance(connection.commands[0], Hello)
    assert connection.commands[1] == StartBatch(spec=spec())


async def test_a_batch_job_greets_with_its_channels_greeting_as_given() -> None:
    connection = FakeConnection()
    greeting = Greeting("orbit-batch elsewhere", "elsewhere-hello")

    await read_batches(Channel(connection, None, greeting))

    assert [envelope.command_id for envelope in connection.sent] == ["elsewhere-hello"]
    assert connection.commands == [
        Hello(client="orbit-batch elsewhere", protocol_version=PROTOCOL_VERSION)
    ]


async def test_a_batch_refused_fails_with_the_message_without_control_characters() -> None:
    connection = FakeConnection({StartBatch: refusing(BUSY, "A batch named \x1b[1mx exists.")})
    outcome = await start_batch(Channel(connection, None, GREETING), spec())
    assert outcome == Failed("A batch named [1mx exists.")


async def test_a_refused_greeting_fails_sending_nothing_more() -> None:
    connection = FakeConnection({Hello: refusing(INCOMPATIBLE, "Speak version 3.")})
    outcome = await start_batch(Channel(connection, connection, GREETING), spec())
    assert outcome == Failed("Speak version 3.")
    assert len(connection.sent) == 1


async def test_a_refused_greeting_fails_a_command_about_a_batch_sending_nothing_more() -> None:
    connection = FakeConnection({Hello: refusing(INCOMPATIBLE, "Speak version 3.")})
    outcome = await change_batch(
        Channel(connection, connection, GREETING), StopBatch(name="bug-sweep")
    )
    assert outcome == Failed("Speak version 3.")
    assert len(connection.sent) == 1


@pytest.mark.parametrize(
    "command",
    [StopBatch(name="bug-sweep"), ResumeBatch(name="bug-sweep"), DeleteBatch(name="bug-sweep")],
)
async def test_a_change_is_sent_under_the_change_id_and_accepted_by_it(
    command: StopBatch | ResumeBatch | DeleteBatch,
) -> None:
    connection = FakeConnection()
    outcome = await change_batch(Channel(connection, connection, GREETING), command)
    assert outcome == Changed()
    assert [envelope.command_id for envelope in connection.sent] == [HELLO_ID, CHANGE_ID]
    assert connection.commands[1] == command


async def test_a_change_refused_fails_with_the_message() -> None:
    connection = FakeConnection({StopBatch: refusing(BUSY, "No batch named bug-sweep.")})
    outcome = await change_batch(Channel(connection, None, GREETING), StopBatch(name="bug-sweep"))
    assert outcome == Failed("No batch named bug-sweep.")


async def test_a_start_acceptance_doesnt_answer_a_change() -> None:
    connection = FakeConnection()
    connection.answers[StopBatch] = lambda command_id: (
        CommandAccepted(command_id=START_ID),
        CommandRefused(command_id=command_id, code=BUSY, message="Busy."),
    )
    outcome = await change_batch(Channel(connection, None, GREETING), StopBatch(name="bug-sweep"))
    assert outcome == Failed("Busy.")


async def test_the_events_ending_before_an_answer_fails_it() -> None:
    connection = FakeConnection()

    def end(command_id: str) -> Sequence[Event]:
        connection.end()
        return ()

    connection.answers[StartBatch] = end
    outcome = await start_batch(Channel(connection, connection, GREETING), spec())
    assert outcome == Failed(CLOSED)


async def test_a_link_failing_for_good_fails_it_and_one_retried_doesnt() -> None:
    connection = FakeConnection()

    def fail_link(command_id: str) -> Sequence[Event]:
        connection.move_link(Reconnecting(url="wss://orbit", since=0.0))
        connection.move_link(TokenRefused(message="The token was turned away."))
        return ()

    connection.answers[StartBatch] = fail_link
    outcome = await start_batch(Channel(connection, connection, GREETING), spec())
    assert outcome == Failed("The token was turned away.")


async def test_answers_to_other_commands_are_passed_over() -> None:
    connection = FakeConnection()
    connection.answers[StartBatch] = lambda command_id: (
        CommandRefused(command_id="other", code=BUSY, message="Not this one."),
        CommandAccepted(command_id=command_id),
    )
    outcome = await start_batch(Channel(connection, connection, GREETING), spec())
    assert outcome == Started()


async def test_an_acceptance_of_another_command_is_passed_over() -> None:
    connection = FakeConnection()
    connection.answers[StartBatch] = lambda command_id: (
        CommandAccepted(command_id="other"),
        CommandRefused(command_id=command_id, code=BUSY, message="Busy."),
    )
    outcome = await start_batch(Channel(connection, connection, GREETING), spec())
    assert outcome == Failed("Busy.")


async def test_a_command_that_cant_be_sent_fails_it() -> None:
    class Down(FakeConnection):
        async def send(self, envelope: object, /) -> None:
            raise NotConnected()

    outcome = await start_batch(Channel(Down(), None, GREETING), spec())
    assert isinstance(outcome, Failed)
    assert outcome.message == str(NotConnected())


async def test_the_batches_read_are_those_the_catalog_lists() -> None:
    connection = FakeConnection({Hello: greeting_with_batches})
    assert await read_batches(Channel(connection, connection, GREETING)) == (KEPT,)


async def test_an_event_that_cant_be_read_ends_the_reading() -> None:
    class Garbled(FakeConnection):
        async def events(self) -> AsyncIterator[EventEnvelope]:
            raise ProtocolError("not JSON")
            yield

    assert await read_batches(Channel(Garbled(), None, GREETING)) == Failed(CLOSED)


def changed(batch: BatchSummary) -> BatchChanged:
    return BatchChanged(batch=batch)


RUNNING = summary("bug-sweep", progress("/code/one", "running"))
FINISHED = KEPT.model_copy(
    update={"state": "finished", "repos": (progress("/code/one", "done", stage=1),)}
)


async def test_a_batch_started_and_followed_says_each_change_until_it_finishes() -> None:
    def accept_then_change(command_id: str) -> Sequence[Event]:
        return (
            CommandAccepted(command_id=command_id),
            changed(RUNNING),
            changed(RUNNING),
            changed(FINISHED),
        )

    connection = FakeConnection({StartBatch: accept_then_change})
    lines: list[str] = []
    outcome = await start_and_follow(
        Channel(connection, connection, GREETING), spec(), lines.append
    )
    assert outcome == Finished()
    assert lines == [
        "Started batch bug-sweep: 2 repositories.",
        "/code/one · stage 1/2 Analyse · running",
        "/code/one · stage 2/2 Find bugs · done",
        "Batch bug-sweep finished: 1 done, 0 stuck, 0 failed.",
    ]


async def test_a_batch_kept_already_is_updated_as_the_server_counted() -> None:
    updated = summary("bug-sweep", progress("/code/one"), progress("/code/two"))
    counts = BatchUpdate(added=1, dropped=0, kept=0)
    connection = FakeConnection({Hello: greeting_with_batches})
    connection.answers[StartBatch] = lambda command_id: (
        changed(updated),
        CommandAccepted(command_id=command_id, batch_update=counts),
    )
    outcome = await start_batch(Channel(connection, connection, GREETING), spec())
    assert outcome == counts


async def test_a_batch_kept_already_and_followed_says_it_was_updated() -> None:
    connection = FakeConnection({Hello: greeting_with_batches})
    connection.answers[StartBatch] = lambda command_id: (
        changed(RUNNING),
        CommandAccepted(
            command_id=command_id, batch_update=BatchUpdate(added=0, dropped=0, kept=0)
        ),
        changed(FINISHED),
    )
    lines: list[str] = []
    outcome = await start_and_follow(
        Channel(connection, connection, GREETING), spec(), lines.append
    )
    assert outcome == Finished()
    assert lines[0] == (
        "Updated batch bug-sweep: 0 added, 0 dropped, 0 kept though removed (already started)."
    )


async def test_a_batch_changed_between_greeting_and_start_says_the_counts_the_server_sent() -> None:
    meanwhile = summary("bug-sweep", progress("/code/one"), progress("/code/three"))
    updated = summary("bug-sweep", progress("/code/one"), progress("/code/three"), progress("/x"))
    counts = BatchUpdate(added=1, dropped=0, kept=1)
    connection = FakeConnection({Hello: greeting_with_batches})
    connection.answers[StartBatch] = lambda command_id: (
        changed(meanwhile),
        changed(updated),
        CommandAccepted(command_id=command_id, batch_update=counts),
        changed(FINISHED),
    )
    lines: list[str] = []
    outcome = await start_and_follow(
        Channel(connection, connection, GREETING), spec(), lines.append
    )
    assert outcome == Finished()
    assert lines[0] == (
        "Updated batch bug-sweep: 1 added, 0 dropped, 1 kept though removed (already started)."
    )


async def test_a_batch_refused_or_greeting_refused_is_not_followed() -> None:
    refusing_start = FakeConnection({StartBatch: refusing(BUSY, "Exists.")})
    refusing_hello = FakeConnection({Hello: refusing(INCOMPATIBLE, "Speak version 3.")})
    lines: list[str] = []
    started = await start_and_follow(Channel(refusing_start, None, GREETING), spec(), lines.append)
    greeted = await start_and_follow(Channel(refusing_hello, None, GREETING), spec(), lines.append)
    read = await read_and_follow(Channel(refusing_hello, None, GREETING), "bug-sweep", lines.append)
    assert (started, greeted, read) == (
        Failed("Exists."),
        Failed("Speak version 3."),
        Failed("Speak version 3."),
    )
    assert lines == []


async def test_a_batch_followed_from_the_catalog_says_it_first_then_its_changes() -> None:
    def greet_then_change(command_id: str) -> Sequence[Event]:
        return (*greeting_with_batches(command_id), changed(RUNNING), changed(FINISHED))

    connection = FakeConnection({Hello: greet_then_change})
    lines: list[str] = []
    outcome = await read_and_follow(Channel(connection, None, GREETING), "bug-sweep", lines.append)
    assert outcome == Finished()
    assert lines[:2] == ["bug-sweep · running · 0/1 done", "/code/one · stage 1/2 Analyse · queued"]
    assert lines[2:] == [
        "/code/one · stage 1/2 Analyse · running",
        "/code/one · stage 2/2 Find bugs · done",
        "Batch bug-sweep finished: 1 done, 0 stuck, 0 failed.",
    ]


async def test_a_batch_finished_already_is_said_finished_at_once() -> None:
    def greet_finished(command_id: str) -> Sequence[Event]:
        return (
            Welcome(command_id=command_id, server_version="1.0"),
            catalog().model_copy(update={"batches": (FINISHED,)}),
        )

    lines: list[str] = []
    connection = FakeConnection({Hello: greet_finished})
    outcome = await read_and_follow(Channel(connection, None, GREETING), "bug-sweep", lines.append)
    assert outcome == Finished()
    assert lines[-1] == "Batch bug-sweep finished: 1 done, 0 stuck, 0 failed."


async def test_a_batch_unknown_or_gone_cant_be_followed() -> None:
    def greet_then_gone(command_id: str) -> Sequence[Event]:
        return (*greeting_with_batches(command_id), BatchDeleted(name="bug-sweep"))

    connection = FakeConnection({Hello: greet_then_gone})
    gone = await read_and_follow(
        Channel(connection, None, GREETING), "bug-sweep", list[str]().append
    )
    unknown = await read_and_follow(
        Channel(FakeConnection({Hello: greeting_with_batches}), None, GREETING),
        "nope",
        list[str]().append,
    )
    assert (gone, unknown) == (Failed("No batch named bug-sweep."), Failed("No batch named nope."))


async def test_a_followed_batch_whose_events_end_fails_saying_so() -> None:
    connection = FakeConnection()

    def accept_then_end(command_id: str) -> Sequence[Event]:
        connection.end()
        return (CommandAccepted(command_id=command_id),)

    connection.answers[StartBatch] = accept_then_end
    outcome = await start_and_follow(
        Channel(connection, None, GREETING), spec(), list[str]().append
    )
    assert outcome == Failed(CLOSED)


async def test_a_batch_finished_as_it_starts_and_followed_is_said_finished_at_once() -> None:
    other = summary("other", progress("/code/two"))
    finished_at_start = FINISHED.model_copy(
        update={"repos": (progress("/code/one", "failed", "in batch first"),)}
    )

    def change_then_accept(command_id: str) -> Sequence[Event]:
        return (
            changed(other),
            changed(RUNNING),
            changed(finished_at_start),
            changed(other),
            CommandAccepted(command_id=command_id),
        )

    connection = FakeConnection({StartBatch: change_then_accept})
    lines: list[str] = []
    outcome = await asyncio.wait_for(
        start_and_follow(Channel(connection, connection, GREETING), spec(), lines.append), timeout=5
    )
    assert outcome == Finished()
    assert lines == [
        "Started batch bug-sweep: 2 repositories.",
        "Batch bug-sweep finished: 0 done, 0 stuck, 1 failed.",
    ]


async def test_a_batch_running_as_it_starts_says_only_the_changes_after_it() -> None:
    def change_then_accept(command_id: str) -> Sequence[Event]:
        return (
            changed(RUNNING),
            CommandAccepted(command_id=command_id),
            changed(RUNNING),
            changed(FINISHED),
        )

    connection = FakeConnection({StartBatch: change_then_accept})
    lines: list[str] = []
    outcome = await start_and_follow(
        Channel(connection, connection, GREETING), spec(), lines.append
    )
    assert outcome == Finished()
    assert lines == [
        "Started batch bug-sweep: 2 repositories.",
        "/code/one · stage 2/2 Find bugs · done",
        "Batch bug-sweep finished: 1 done, 0 stuck, 0 failed.",
    ]
