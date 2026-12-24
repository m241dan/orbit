import asyncio
from collections.abc import AsyncIterator, Sequence

from orbit.headless.exchange_progress import Failed
from orbit.headless.overview_progress import (
    CLOSED,
    ExitCode,
    Interrupted,
    Landed,
    Written,
    exit_code,
)
from orbit.protocol import (
    INCOMPATIBLE,
    NOT_CONFIGURED,
    NOT_CONNECTED,
    OVERVIEW,
    OVERVIEW_WRITER,
    PAUSED_FOR_USAGE_LIMIT,
    PROTOCOL_VERSION,
    AgentStarted,
    Attach,
    CancelAgent,
    CommandEnvelope,
    Event,
    EventEnvelope,
    FireTrigger,
    Hello,
    NotConnected,
    ProtocolError,
    Reconnecting,
    RemoveTask,
    RunTasks,
    TokenRefused,
)
from tests.overview_fakes import (
    AGENT,
    CLIENT,
    COMMIT,
    SESSION,
    TASK,
    WORKSPACE,
    FakeConnection,
    Ran,
    accept,
    answering,
    changed,
    merged,
    paused,
    refusing,
)
from tests.waiting import eventually

STARTED = AgentStarted(agent_id=AGENT, role=OVERVIEW_WRITER, task_id=TASK)

QUEUED = answering(changed("pending"))


async def test_work_that_lands_says_each_step_and_where_it_landed_and_exits_0() -> None:
    run = answering(
        STARTED, changed("running"), changed("verifying"), merged(), changed("completed")
    )
    ran = Ran(FakeConnection({FireTrigger: QUEUED, RunTasks: run}))
    outcome = await ran.outcome()
    assert outcome == Landed(COMMIT)
    assert exit_code(outcome) == ExitCode.DONE
    assert ran.lines == [
        "Writing the overview…",
        "Verifying…",
        "Landing…",
        "Landed docs/overview.html in 0123456.",
    ]


async def test_it_greets_attaches_to_the_open_session_fires_the_trigger_and_starts_the_run() -> (
    None
):
    connection = FakeConnection({FireTrigger: QUEUED, RunTasks: answering(changed("completed"))})
    await Ran(connection).outcome()
    assert connection.commands == [
        Hello(client=CLIENT, protocol_version=PROTOCOL_VERSION),
        Attach(workspace=WORKSPACE, session=SESSION),
        FireTrigger(trigger=OVERVIEW),
        RunTasks(),
    ]
    assert len({envelope.command_id for envelope in connection.sent}) == 4
    assert all(envelope.command_id.startswith("overview-") for envelope in connection.sent)


async def test_work_written_in_place_says_it_was_written_and_exits_0() -> None:
    run = answering(changed("running"), changed("verifying"), changed("completed"))
    ran = Ran(FakeConnection({FireTrigger: QUEUED, RunTasks: run}))
    outcome = await ran.outcome()
    assert outcome == Written()
    assert ran.lines == ["Writing the overview…", "Verifying…", "Wrote docs/overview.html."]


async def test_a_task_that_gives_up_says_why_and_exits_1() -> None:
    run = answering(changed("running"), changed("gave_up", "No doc tool can be added."))
    ran = Ran(FakeConnection({FireTrigger: QUEUED, RunTasks: run}))
    outcome = await ran.outcome()
    assert exit_code(outcome) == ExitCode.FAILED
    assert ran.lines[-1] == "The overview writer gave up: No doc tool can be added."


async def test_work_that_conflicts_says_the_conflict_and_exits_1() -> None:
    conflict = "The work on orbit/coder conflicts with main: docs/overview.html."
    run = answering(changed("verifying"), merged("conflict", conflict), changed("completed"))
    ran = Ran(FakeConnection({FireTrigger: QUEUED, RunTasks: run}))
    outcome = await ran.outcome()
    assert outcome == Failed(conflict)
    assert ran.lines == ["Verifying…", "Landing…", conflict]


async def test_a_pause_is_said_once_and_the_run_carries_on_once_it_lifts() -> None:
    pause = paused(PAUSED_FOR_USAGE_LIMIT)
    run = answering(changed("running"), pause, pause, paused(None), changed("completed"))
    ran = Ran(FakeConnection({FireTrigger: QUEUED, RunTasks: run}))
    outcome = await ran.outcome()
    assert outcome == Written()
    assert ran.lines == [
        "Writing the overview…",
        "Paused: usage limit on claude; waiting.",
        "Wrote docs/overview.html.",
    ]


async def test_an_interrupt_stops_the_writers_agent_and_exits_130() -> None:
    connection = FakeConnection(
        {FireTrigger: QUEUED, RunTasks: answering(STARTED, changed("running"))}
    )
    ran = Ran(connection)
    running = asyncio.create_task(ran.outcome())
    await eventually(lambda: "Writing the overview…" in ran.lines)
    ran.interrupted.set()
    outcome = await running
    assert outcome == Interrupted(AGENT)
    assert exit_code(outcome) == ExitCode.INTERRUPTED
    assert connection.commands[-1] == CancelAgent(agent_id=AGENT)


def queue_and_pause(command_id: str) -> Sequence[Event]:
    return (changed("pending"), *accept(command_id), paused(PAUSED_FOR_USAGE_LIMIT))


async def test_an_interrupt_before_the_writer_starts_takes_its_task_off_the_list() -> None:
    connection = FakeConnection({FireTrigger: queue_and_pause})
    ran = Ran(connection, "leave")
    running = asyncio.create_task(ran.outcome())
    await eventually(lambda: "Paused: usage limit on claude; waiting." in ran.lines)
    ran.interrupted.set()
    outcome = await running
    assert exit_code(outcome) == ExitCode.INTERRUPTED
    assert connection.commands[-1] == RemoveTask(task_id=TASK)
    assert ran.lines[-1] == (
        "Interrupted before the overview writer started; its task was taken off the list."
    )


async def test_a_refused_trigger_says_the_refusal_and_exits_1_starting_nothing() -> None:
    message = "The overview-writer role is disabled in this project's config."
    connection = FakeConnection({FireTrigger: refusing(NOT_CONFIGURED, message)})
    ran = Ran(connection)
    outcome = await ran.outcome()
    assert outcome == Failed(message)
    assert ran.lines == [message]
    assert RunTasks() not in connection.commands


async def test_handed_off_it_leaves_the_run_to_the_orbit_running_and_waits() -> None:
    fired = answering(changed("pending"))
    connection = FakeConnection({FireTrigger: lambda cid: (*fired(cid), changed("completed"))})
    outcome = await Ran(connection, "leave").outcome()
    assert outcome == Written()
    assert RunTasks() not in connection.commands


async def test_a_link_being_retried_carries_on_and_one_failed_for_good_fails() -> None:
    connection = FakeConnection({FireTrigger: QUEUED})
    ran = Ran(connection)
    running = asyncio.create_task(ran.outcome())
    await eventually(lambda: RunTasks() in connection.commands)
    connection.move_link(Reconnecting(url="ws://here", since=0.0))
    connection.move_link(TokenRefused(message="The control plane refused the token."))
    assert await running == Failed("The control plane refused the token.")


async def test_the_events_ending_before_the_task_does_fails() -> None:
    connection = FakeConnection({FireTrigger: QUEUED})
    ran = Ran(connection)
    running = asyncio.create_task(ran.outcome())
    await eventually(lambda: RunTasks() in connection.commands)
    connection.end()
    assert await running == Failed(CLOSED)
    assert ran.lines[-1] == CLOSED


class UnreadableEvents:
    def __aiter__(self) -> UnreadableEvents:
        return self

    async def __anext__(self) -> EventEnvelope:
        raise ProtocolError("Not JSON.")


class UnreadableConnection(FakeConnection):
    def events(self) -> AsyncIterator[EventEnvelope]:
        return UnreadableEvents()


async def test_an_event_that_cant_be_read_ends_the_events_and_fails() -> None:
    assert await Ran(UnreadableConnection()).outcome() == Failed(CLOSED)


class DownConnection(FakeConnection):
    async def send(self, envelope: CommandEnvelope, /) -> None:
        if not isinstance(envelope.payload, Hello):
            raise NotConnected()
        await super().send(envelope)


async def test_a_command_that_cant_be_sent_as_the_link_is_down_fails() -> None:
    ran = Ran(DownConnection())
    assert await ran.outcome() == Failed(NOT_CONNECTED)
    assert ran.lines == [NOT_CONNECTED]


async def test_a_refused_hello_says_the_refusal_and_exits_1_sending_nothing_else() -> None:
    message = "Speak protocol version 3."
    connection = FakeConnection({Hello: refusing(INCOMPATIBLE, message)})
    ran = Ran(connection)
    outcome = await ran.outcome()
    assert outcome == Failed(message)
    assert exit_code(outcome) == ExitCode.FAILED
    assert ran.lines == [message]
    assert connection.commands == [Hello(client=CLIENT, protocol_version=PROTOCOL_VERSION)]


def greet_silently(command_id: str) -> Sequence[Event]:
    return ()


async def test_an_interrupt_before_the_catalog_exits_130_attaching_to_nothing() -> None:
    connection = FakeConnection({Hello: greet_silently})
    ran = Ran(connection)
    running = asyncio.create_task(ran.outcome())
    await eventually(lambda: len(connection.sent) == 1)
    ran.interrupted.set()
    outcome = await running
    assert outcome == Interrupted(None)
    assert connection.commands == [Hello(client=CLIENT, protocol_version=PROTOCOL_VERSION)]
    assert ran.lines == ["Interrupted before the overview writer started."]


async def test_the_events_ending_before_the_catalog_say_the_overview_wasnt_written() -> None:
    connection = FakeConnection({Hello: greet_silently})
    ran = Ran(connection)
    running = asyncio.create_task(ran.outcome())
    await eventually(lambda: len(connection.sent) == 1)
    connection.end()
    assert await running == Failed(CLOSED)
    assert ran.lines == [CLOSED]
