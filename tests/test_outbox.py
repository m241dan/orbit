"""The outbox the session publishes into, stamping each event as it's put in."""

import pytest

from orbit.agent.application.outbox import SEQ_BLOCK, HistoryRead, Outbox, Seqs
from orbit.agent.application.ports import ReadFailed
from orbit.agent.domain.storage import StorageSettings
from orbit.protocol import EventEnvelope, Notice, ToolCallFinished, UsageChanged, Welcome
from orbit.tracing import NoTelemetry
from tests.agent_fakes import FakeStore, close, delivered, greeted, publish, session_for
from tests.telemetry_helpers import Traced, traceparent_of

ONE = Notice(message="one")
TWO = Notice(message="two")


class Open:
    """The session an outbox reads as open, changed by setting ``id``."""

    def __init__(self) -> None:
        self.id = "a"

    def __call__(self) -> str:
        return self.id


async def test_envelopes_count_from_one_in_put_order() -> None:
    sent: list[EventEnvelope] = []
    outbox = Outbox(Open())
    outbox.deliver = sent.append
    await outbox.put(ONE)
    outbox.put_nowait(TWO)

    assert sent == [
        EventEnvelope(seq=1, session="a", payload=ONE),
        EventEnvelope(seq=2, session="a", payload=TWO),
    ]


async def test_an_event_keeps_the_session_open_when_it_was_put() -> None:
    session = Open()
    sent: list[EventEnvelope] = []
    outbox = Outbox(session)
    outbox.deliver = sent.append
    await outbox.put(ONE)
    session.id = "b"
    await outbox.put(TWO)

    assert [envelope.session for envelope in sent] == ["a", "b"]


async def test_a_sessionless_event_belongs_to_no_session() -> None:
    sent: list[EventEnvelope] = []
    outbox = Outbox(Open())
    outbox.deliver = sent.append
    await outbox.put(UsageChanged())

    assert sent[0].session is None


async def test_an_event_names_the_workspace_but_for_the_control_planes_own() -> None:
    sent: list[EventEnvelope] = []
    outbox = Outbox(Open())
    outbox.workspace = "w1"
    outbox.deliver = sent.append
    await outbox.put(ONE)
    await outbox.put(UsageChanged())
    await outbox.put(Welcome(command_id="hello", server_version="1"))

    assert [envelope.workspace for envelope in sent] == ["w1", None, None]


async def test_an_event_published_in_a_span_carries_its_trace_context() -> None:
    traced = Traced()
    sent: list[EventEnvelope] = []
    outbox = Outbox(Open())
    outbox.telemetry = traced.telemetry
    outbox.deliver = sent.append
    with traced.telemetry.span("orbit.command"):
        await outbox.put(ONE)

    [command] = traced.spans("orbit.command")
    assert sent[0].traceparent == traceparent_of(command)


async def test_without_telemetry_an_event_published_in_a_span_carries_no_trace_context() -> None:
    sent: list[EventEnvelope] = []
    outbox = Outbox(Open())
    outbox.deliver = sent.append
    with NoTelemetry().span("orbit.command"):
        await outbox.put(ONE)

    assert sent == [EventEnvelope(seq=1, session="a", payload=ONE)]
    assert sent[0].traceparent is None


async def test_the_events_a_host_publishes_in_a_span_carry_its_trace_context() -> None:
    traced = Traced()
    host, _, _ = session_for(telemetry=traced.telemetry)
    await greeted(host)
    with traced.telemetry.span("orbit.command"):
        await publish(host, ONE)

    [published] = [envelope for envelope in delivered(host) if envelope.payload == ONE]
    [command] = traced.spans("orbit.command")
    assert published.traceparent == traceparent_of(command)
    await close(host)


async def test_a_stamped_event_is_logged_but_not_delivered() -> None:
    log = FakeStore()
    sent: list[EventEnvelope] = []
    outbox = Outbox(Open(), log)
    outbox.deliver = sent.append
    stamped = outbox.stamp(ONE)
    outbox.put_nowait(TWO)
    await outbox.close()

    assert stamped == EventEnvelope(seq=1, session="a", payload=ONE)
    assert sent == [EventEnvelope(seq=2, session="a", payload=TWO)]
    assert [envelope.seq for envelope in log.logged] == [1, 2]


def test_until_told_where_an_outbox_delivers_nothing_but_still_stamps() -> None:
    outbox = Outbox(Open())
    outbox.put_nowait(ONE)

    assert outbox.stamp(TWO) == EventEnvelope(seq=2, session="a", payload=TWO)


def test_an_outbox_delivers_events_only_in_their_envelopes() -> None:
    public = {name for name in dir(Outbox) if not name.startswith("_")}

    assert public == {
        "put",
        "put_nowait",
        "stamp",
        "last_seq",
        "catch_up",
        "transcript",
        "history",
        "missed",
        "forget",
        "reserve",
        "stop_log",
        "resume_log",
        "close",
    }


async def test_with_a_log_envelopes_count_on_from_its_highest_seq() -> None:
    log = FakeStore()
    log.seq = 41
    sent: list[EventEnvelope] = []
    outbox = Outbox(Open(), log)
    outbox.deliver = sent.append
    outbox.put_nowait(ONE)

    assert sent[0] == EventEnvelope(seq=42, session="a", payload=ONE)
    await outbox.close()


async def test_catching_up_counts_on_from_the_highest_seq_logged_since() -> None:
    log = FakeStore()
    sent: list[EventEnvelope] = []
    outbox = Outbox(Open(), log)
    outbox.deliver = sent.append
    log.seq = 50
    await outbox.catch_up()
    outbox.put_nowait(ONE)

    assert sent[0].seq == 51
    await outbox.close()


async def test_catching_up_never_counts_down() -> None:
    log = FakeStore()
    log.seq = 50
    sent: list[EventEnvelope] = []
    outbox = Outbox(Open(), log)
    outbox.deliver = sent.append
    log.seq = 10
    await outbox.catch_up()
    outbox.put_nowait(ONE)

    assert sent[0].seq == 51
    await outbox.close()


class Unread(FakeStore):
    """A log whose highest ``seq`` can't be read now."""

    async def latest_seq(self) -> int:
        raise ReadFailed("database is locked")


async def test_catching_up_on_a_log_that_cant_be_read_raises() -> None:
    outbox = Outbox(Open(), Unread())

    with pytest.raises(ReadFailed, match="database is locked"):
        await outbox.catch_up()
    await outbox.close()


@pytest.mark.parametrize("read", ["after", "bounds"])
async def test_a_frontend_whose_catch_up_cant_be_read_misses_nothing_it_can_replay(
    read: str,
) -> None:
    log = FakeStore()
    outbox = Outbox(Open(), log)
    outbox.put_nowait(ONE)
    outbox.put_nowait(TWO)
    assert await outbox.missed("a", 1) == (EventEnvelope(seq=2, session="a", payload=TWO),)
    setattr(log, f"{read}_failure", "database is locked")

    assert await outbox.missed("a", 1) is None
    await outbox.close()


async def test_catching_up_without_a_log_counts_on() -> None:
    sent: list[EventEnvelope] = []
    outbox = Outbox(Open())
    outbox.deliver = sent.append
    outbox.put_nowait(ONE)
    await outbox.catch_up()
    outbox.put_nowait(TWO)

    assert [envelope.seq for envelope in sent] == [1, 2]


async def test_the_log_gets_a_sessions_events_but_for_those_answering_one_connection() -> None:
    log = FakeStore()
    sent: list[EventEnvelope] = []
    outbox = Outbox(Open(), log)
    outbox.deliver = sent.append
    outbox.put_nowait(Welcome(command_id="hello", server_version="1"))
    outbox.put_nowait(UsageChanged())
    outbox.put_nowait(ONE)
    await outbox.close()

    assert log.logged == [EventEnvelope(seq=3, session="a", payload=ONE)]


async def test_closing_an_outbox_without_a_log_does_nothing() -> None:
    sent: list[EventEnvelope] = []
    outbox = Outbox(Open())
    outbox.deliver = sent.append
    outbox.put_nowait(ONE)
    await outbox.close()

    assert sent[0] == EventEnvelope(seq=1, session="a", payload=ONE)


async def test_the_logged_copy_has_its_long_fields_cut_while_the_live_one_is_whole() -> None:
    log = FakeStore()
    sent: list[EventEnvelope] = []
    outbox = Outbox(Open(), log, StorageSettings(tool_output_kb=1, session_log_mb=0))
    outbox.deliver = sent.append
    output = "a" * 2500 + "b" * 2500
    outbox.put_nowait(ToolCallFinished(turn_id="t", call_id="c", output=output))
    await outbox.close()

    live = sent[0].payload
    [logged] = log.logged
    assert isinstance(live, ToolCallFinished) and live.output == output
    assert logged.seq == 1
    assert logged.payload == ToolCallFinished(
        turn_id="t",
        call_id="c",
        output="a" * 512 + "\n… 4 KB cut by orbit's tool_output_kb …\n" + "b" * 512,
    )


async def test_by_default_the_logged_copy_is_whole() -> None:
    log = FakeStore()
    sent: list[EventEnvelope] = []
    outbox = Outbox(Open(), log)
    outbox.deliver = sent.append
    event = ToolCallFinished(turn_id="t", call_id="c", output="x" * 100_000)
    outbox.put_nowait(event)
    await outbox.close()

    assert log.logged == [EventEnvelope(seq=1, session="a", payload=event)]


# Reserving seqs


def test_seqs_reserve_the_next_block_as_the_count_passes_those_reserved() -> None:
    reserved: list[int] = []
    seqs = Seqs(41, reserved.append)
    stamped = [seqs.next() for _ in range(SEQ_BLOCK)]

    assert stamped == list(range(42, 42 + SEQ_BLOCK))
    assert reserved == [41 + SEQ_BLOCK]
    assert seqs.next() == 42 + SEQ_BLOCK
    assert reserved == [41 + SEQ_BLOCK, 41 + 2 * SEQ_BLOCK]


def test_seqs_caught_up_past_those_reserved_reserve_on_from_there() -> None:
    reserved: list[int] = []
    seqs = Seqs(0, reserved.append)
    seqs.next()
    seqs.catch_up(500)

    assert seqs.next() == 501
    assert reserved == [SEQ_BLOCK, 500 + SEQ_BLOCK]


async def test_an_outbox_reserves_the_seqs_it_stamps_in_its_log_though_none_is_logged() -> None:
    log = FakeStore()
    log.seq = 41
    outbox = Outbox(Open(), log)
    outbox.stamp(UsageChanged())
    outbox.stamp(ONE, logged=False)
    await outbox.close()

    assert log.logged == []
    assert log.reservations == [41 + SEQ_BLOCK]


async def test_an_outbox_reopened_on_a_log_counts_on_past_the_seqs_reserved() -> None:
    log = FakeStore()
    log.seq = 41
    first = Outbox(Open(), log)
    first.stamp(UsageChanged())
    await first.close()
    reopened = Outbox(Open(), log)

    assert reopened.stamp(ONE).seq == 42 + SEQ_BLOCK
    await reopened.close()


def test_an_outbox_without_a_log_reserves_nowhere() -> None:
    outbox = Outbox(Open())
    outbox.reserve(SEQ_BLOCK)

    assert outbox.stamp(ONE).seq == 1


class CountedTrims(FakeStore):
    """A log that counts how often it's asked whether a session's log was trimmed."""

    def __init__(self) -> None:
        super().__init__()
        self.trimmed_asked = 0

    async def trimmed(self, session_id: str) -> bool:
        self.trimmed_asked += 1
        return await super().trimmed(session_id)


def logged(*seqs: int) -> tuple[EventEnvelope, ...]:
    """The notices with ``seqs`` logged in the session ``a``."""
    return tuple(EventEnvelope(seq=seq, session="a", payload=ONE) for seq in seqs)


async def test_a_history_read_with_earlier_events_left_ends_with_more_without_asking_of_trims() -> (
    None
):
    log = CountedTrims()
    log.logged = list(logged(1, 2, 3))
    log.trimmed_logs = {"a"}
    outbox = Outbox(Open(), log)

    read = await outbox.history("a", before_seq=4, limit=2)
    await outbox.close()

    assert read == HistoryRead(logged(2, 3), "more")
    assert log.trimmed_asked == 0


async def test_a_history_read_reaching_an_untrimmed_logs_start_ends_at_the_start() -> None:
    log = FakeStore()
    log.logged = list(logged(1, 2))
    outbox = Outbox(Open(), log)

    read = await outbox.history("a", before_seq=3, limit=2)
    await outbox.close()

    assert read == HistoryRead(logged(1, 2), "start")


async def test_a_history_read_reaching_a_trimmed_logs_start_ends_trimmed() -> None:
    log = FakeStore()
    log.logged = list(logged(5, 6))
    log.trimmed_logs = {"a"}
    outbox = Outbox(Open(), log)

    read = await outbox.history("a", before_seq=7, limit=2)
    await outbox.close()

    assert read == HistoryRead(logged(5, 6), "trimmed")


async def test_a_history_read_without_a_log_is_empty_and_ends_at_the_start() -> None:
    outbox = Outbox(Open())

    assert await outbox.history("a", before_seq=3, limit=2) == HistoryRead((), "start")
